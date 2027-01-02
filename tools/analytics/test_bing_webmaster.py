import io
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
import sys
from urllib.parse import parse_qs, urlsplit
from urllib.error import HTTPError
import os

import bing_webmaster as bing
import bing_pages


NOW = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)
ORIGIN = bing.ORIGIN
NEVER = '/Date(-62135596800000)/'
HOME = {'DiscoveryDate': '/Date(1775199600000)/', 'LastCrawledDate': '/Date(1794943549000)/',
        'DocumentSize': 3160, 'HttpStatus': 0}


def sitemap(*paths):
    entries = ''.join(f'<url><loc>{ORIGIN}{path}</loc></url>' for path in paths)
    return f'<urlset>{entries}</urlset>'.encode(), 'application/xml', []


class BingWebmasterTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.history = self.root / 'history'
        self.private = self.root / 'private'
        self.private.mkdir()
        self.fetch = self.enterContext(patch.object(bing_pages, 'fetch', return_value=sitemap('/')))
        self.clock = self.enterContext(patch.object(bing_pages, 'datetime'))
        self.clock.now.return_value = NOW
        self.sleep = self.enterContext(patch.object(bing_pages, 'sleep'))

    def test_utc_milliseconds_and_independent_search_failure(self):
        self.assertEqual(bing.api_day('/Date(1797724800000)/'), '2026-12-20')
        records = {'GetUserSites': [{'Url': ORIGIN, 'IsVerified': True}],
                   'GetUrlInfo': HOME,
                   'GetFeeds': [{'Url': ORIGIN + '/sitemap.xml', 'Status': 'Success'}],
                   'GetRankAndTrafficStats': [{'Date': 'invalid', 'Clicks': 2, 'Impressions': 5}]}
        def opener(request, timeout):
            method = urlsplit(request.full_url).path.rsplit('/', 1)[-1]
            return io.BytesIO(json.dumps({'d': records[method]}).encode())
        with patch.object(bing, 'credential', return_value=('key', 'synthetic')):
            result = bing.refresh(self.history, self.private, ORIGIN, NOW, opener)
            self.assertEqual(result['api_connection']['status'], 'observed')
            self.assertEqual(result['registration']['status'], 'verified')
            self.assertEqual(result['sitemap']['status'], 'observed')
            self.assertEqual(result['search']['status'], 'error')
            self.assertIsNone(result['search']['clicks'])
            records['GetRankAndTrafficStats'][0]['Date'] = '/Date(1797724800000)/'
            result = bing.refresh(self.history, self.private, ORIGIN, NOW, opener)
            self.assertEqual(result['search']['clicks'], 2)
            records['GetFeeds'] = None
            result = bing.refresh(self.history, self.private, ORIGIN, NOW, opener)
            self.assertEqual(result['sitemap']['status'], 'error')
            self.assertEqual(result['search']['status'], 'observed')

    def test_legacy_search_failure_is_recovered_from_same_attempt_proof(self):
        record = bing.empty_summary(ORIGIN)
        at = NOW.isoformat()
        record['api_connection'].update(status='error', checked_at=at, detail='公式取得または応答確認に失敗')
        record['registration'].update(status='verified', checked_at=at, site_url=ORIGIN)
        record['sitemap'].update(status='observed', checked_at=at, url=ORIGIN + '/sitemap.xml')
        bing.save_result(self.history, record, NOW)
        loaded = bing.load_summary(self.history, ORIGIN)
        self.assertEqual(loaded['api_connection']['status'], 'observed')
        self.assertEqual(loaded['search']['status'], 'error')
        self.assertEqual(loaded['search']['checked_at'], at)
        self.assertIsNone(loaded['search']['impressions'])
        path = self.history / 'bing-webmaster/latest.json'
        self.assertEqual(json.loads(path.read_text())['api_connection']['status'], 'error')
        record['sitemap']['checked_at'] = '2026-12-19T00:00:00+00:00'
        bing.save_result(self.history, record, NOW)
        self.assertEqual(bing.load_summary(self.history, ORIGIN)['api_connection']['status'], 'error')

    def test_disconnected_api_preserves_verified_ui_observation(self):
        self.assertEqual(bing.load_summary(self.history, ORIGIN)['search']['impressions'], None)
        data = bing.record_ui(self.history, ORIGIN, {'registration': {'status': 'verified', 'site_url': ORIGIN,
                                                                   'detail': '合成の確認'}}, NOW)
        self.assertEqual(data['registration']['status'], 'verified')
        with patch.dict(os.environ, {'BING_WEBMASTER_API_KEY': '', 'BING_WEBMASTER_ACCESS_TOKEN': ''}):
            record = bing.refresh(self.history, self.private, ORIGIN, NOW)
        self.assertEqual(record['registration']['status'], 'verified')
        self.assertEqual(record['api_connection']['status'], 'not_connected')
        self.assertIsNone(record['search']['clicks'])
        self.assertGreaterEqual(len(list((self.history / 'bing-webmaster/snapshots').glob('*.json'))), 2)

    def test_api_day_accepts_official_date_with_or_without_offset(self):
        for value, expected in (('/Date(1797724800000)/', '2026-12-20'), ('/Date(1316156400000-0700)/', '2011-09-16'),
                                ('/Date(1797692400000+0900)/', '2026-12-20'), ('2011-09-18', '2011-09-18')):
            with self.subTest(value=value):
                self.assertEqual(bing.api_day(value), expected)
        for value in ('/Date()/', '/Date(1797724800000+09)/', '/Date(1797724800000+)/', '/Date(1797724800000)', '', None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                bing.api_day(value)

    def test_official_api_only_persists_target_property_and_separate_traffic(self):
        (self.private / 'bing-webmaster-api-key').write_text('SYNTHETIC_KEY')
        calls = []
        records = {'GetUserSites': [{'Url': 'https://other.invalid/', 'IsVerified': True, 'AuthenticationCode': 'PRIVATE_CODE'},
                                    {'Url': ORIGIN + '/', 'IsVerified': True, 'AuthenticationCode': 'PRIVATE_CODE'}],
                   'GetUrlInfo': HOME,
                   'GetFeeds': [{'Url': ORIGIN + '/sitemap.xml', 'Status': 'Success'}],
                   'GetRankAndTrafficStats': [{'Date': '/Date(1316156400000-0700)/', 'Clicks': 1, 'Impressions': 9},
                                              {'Date': '2011-09-18', 'Clicks': 0, 'Impressions': 2}]}

        def opener(request, timeout):
            parts = urlsplit(request.full_url)
            method = parts.path.rsplit('/', 1)[-1]
            params = parse_qs(parts.query)
            self.assertEqual(parts.netloc, 'ssl.bing.com')
            self.assertEqual(params['apikey'], ['SYNTHETIC_KEY'])
            if method != 'GetUserSites': self.assertEqual(params['siteUrl'], [ORIGIN + '/'])
            calls.append(method)
            return io.BytesIO(json.dumps({'d': records[method]}).encode())

        with patch.dict(os.environ, {'BING_WEBMASTER_API_KEY': '', 'BING_WEBMASTER_ACCESS_TOKEN': ''}):
            result = bing.refresh(self.history, self.private, ORIGIN, NOW, opener)
        # 所有権を確認した後、公開サイトマップの1ページも読み取る。
        self.assertEqual(calls, ['GetUserSites', 'GetFeeds', 'GetRankAndTrafficStats', 'GetUrlInfo'])
        self.assertEqual(result['sitemap']['status'], 'observed')
        self.assertEqual(result['search']['scope'], 'all_verticals')
        self.assertEqual(result['search']['start'], '2011-09-16')
        self.assertEqual(result['search']['end'], '2011-09-18')
        self.assertEqual(result['search']['observed_days'], 2)
        self.assertEqual(result['search']['impressions'], 11)
        self.assertIsNone(result['ai_performance']['citations'])
        stored = (self.history / 'bing-webmaster/latest.json').read_text()
        self.assertNotIn('PRIVATE_CODE', stored)
        self.assertNotIn('other.invalid', stored)
        self.assertNotIn('SYNTHETIC_KEY', stored)

    def pages(self, responses, now=NOW):
        calls = []

        def opener(request, timeout):
            parts = urlsplit(request.full_url)
            method = parts.path.rsplit('/', 1)[-1]
            self.assertEqual(request.get_method(), 'GET')
            if method == 'GetUrlInfo':
                params = parse_qs(parts.query)
                self.assertEqual(params['siteUrl'], [ORIGIN])
                url = params['url'][0]
                path = url.removeprefix(ORIGIN)
                calls.append(path)
                data = responses[path]
                if isinstance(data, KeyboardInterrupt):
                    raise data
                if isinstance(data, dict):
                    data = {'Url': url, **data}
                if data == 429:
                    raise HTTPError(request.full_url, 429, request.full_url, {}, None)
                if data == 'timeout':
                    raise TimeoutError(request.full_url)
            else:
                data = {'GetUserSites': [{'Url': ORIGIN, 'IsVerified': True}], 'GetFeeds': [],
                        'GetRankAndTrafficStats': [{'Date': '2026-12-20', 'Impressions': 0, 'Clicks': 0}]}[method]
            return io.BytesIO(json.dumps({'d': data}).encode())

        self.clock.now.return_value = now.astimezone(bing_pages.JST)
        with patch.object(bing, 'credential', return_value=('key', 'SYNTHETIC_KEY')):
            record = bing.refresh(self.history, self.private, ORIGIN, now, opener)
        self.assertEqual(record['search']['impressions'], 0)
        self.assertEqual(record['api_connection']['status'], 'observed')
        return record['url_info'], calls

    def test_page_dates_and_same_day_resume_after_limit(self):
        self.fetch.return_value = sitemap('/', '/a/', '/b/', '/c/', '/d/')
        responses = {'/': HOME, '/a/': {**HOME, 'LastCrawledDate': NEVER},
                     '/b/': {'DiscoveryDate': NEVER, 'LastCrawledDate': NEVER}, '/c/': 429,
                     '/d/': {'DiscoveryDate': '/Date(1798790400000)/', 'LastCrawledDate': '/Date(1798822999000)/',
                             'HttpStatus': 0, 'DocumentSize': 0}}
        report, calls = self.pages(responses)
        self.fetch.assert_called_once_with(ORIGIN + '/sitemap.xml')
        self.assertEqual(calls, ['/', '/a/', '/b/', '/c/'])
        self.assertEqual(self.sleep.call_count, 3)
        self.assertTrue(all(call.args == (1,) for call in self.sleep.call_args_list))
        self.assertEqual(report['counts'], {'crawled': 1, 'discovered': 1, 'unseen': 1, 'unavailable': 2})
        self.assertEqual(report['pages']['/']['last'], {'day': '2026-12-21', 'status': 'crawled',
                                                      'discovered': '2026-04-03', 'crawled': '2026-11-17'})
        self.assertIsNone(report['pages']['/b/']['last']['discovered'])
        self.assertIsNone(report['pages']['/d/']['last'])
        self.assertEqual(report['resume'], '/c/')
        bing.record_ui(self.history, ORIGIN, {'ai_performance': {'status': 'unavailable', 'detail': '集計待ち'}}, NOW)
        responses['/c/'] = HOME
        report, calls = self.pages(responses)
        # 同日は未送信のページを再試行より先にする。
        self.assertEqual(calls, ['/d/', '/c/'])
        self.assertEqual(report['counts'], {'crawled': 3, 'discovered': 1, 'unseen': 1, 'unavailable': 0})
        self.assertIsNone(report['resume'])
        self.assertEqual(self.pages(responses)[1], [])
        for path in self.history.rglob('*.json'):
            self.assertNotRegex(path.read_text(), 'SYNTHETIC_KEY|ssl.bing.com|apikey|siteUrl=')

    def test_interrupted_request_keeps_results_and_retries_after_unsent_pages(self):
        paths = ['/', *[f'/p{i:02}/' for i in range(37)]]
        self.fetch.return_value = sitemap(*paths)
        responses = dict.fromkeys(paths, HOME)
        with self.assertRaises(KeyboardInterrupt):
            self.pages({**responses, paths[30]: KeyboardInterrupt()})
        report, calls = self.pages(responses)
        self.assertEqual(calls, paths[31:] + [paths[30]])
        self.assertEqual((report['attempts'], report['counts']['crawled']), (39, 38))

    def test_next_day_restarts_at_interruption_and_preserves_last_success(self):
        self.fetch.return_value = sitemap('/', '/a/', '/b/')
        responses = {'/': HOME, '/a/': HOME, '/b/': HOME}
        prior, _ = self.pages(responses, NOW.replace(hour=14, minute=59))
        report, calls = self.pages({**responses, '/a/': 'timeout'}, NOW.replace(hour=15))
        self.assertEqual(calls, ['/', '/a/'])
        self.assertEqual(report['checked_on'], '2026-12-22')
        self.assertEqual(report['counts']['unavailable'], 2)
        for path in ('/a/', '/b/'):
            self.assertEqual(report['pages'][path]['last'], prior['pages'][path]['last'])
            self.assertEqual(report['pages'][path]['status'], 'unavailable')
        report, calls = self.pages(responses, NOW + timedelta(days=2))
        self.assertEqual(calls, ['/a/', '/b/', '/'])
        self.assertEqual(report['counts']['crawled'], 3)

    def test_midnight_during_wait_or_reservation_stops_before_sending(self):
        self.fetch.return_value = sitemap('/', '/a/')
        now = NOW.replace(hour=14, minute=59, second=59)
        def midnight(*_):
            self.clock.now.return_value = (now + timedelta(seconds=1)).astimezone(bing_pages.JST)
        self.sleep.side_effect = midnight
        report, calls = self.pages({'/': HOME, '/a/': HOME}, now)
        self.assertEqual((calls, report['resume'], report['attempts']), (['/'], '/a/', 1))
        self.sleep.side_effect = None
        with patch.object(bing_pages, 'store_json', side_effect=midnight):
            self.assertEqual(self.pages({'/a/': HOME}, now)[1], [])

    def test_broken_quota_does_not_restart_from_zero(self):
        for i, data in enumerate(('{', '{"day":"不明","attempts":59}')):
            with self.subTest(data=data):
                self.history = self.root / str(i)
                quota = self.history / 'bing-webmaster/page-attempts.json'
                quota.parent.mkdir(parents=True)
                quota.write_text(data)
                self.assertEqual(self.pages({'/': HOME})[1], [])
                self.assertEqual(quota.read_text(), data)

    def test_daily_limit_keeps_every_public_page_in_counts(self):
        paths = ['/', *[f'/p{i:02}/' for i in range(61)]]
        self.fetch.return_value = sitemap(*paths)
        responses = dict.fromkeys(paths, HOME)
        report, calls = self.pages(responses)
        self.assertEqual(calls, paths[:60])
        self.assertEqual(sum(report['counts'].values()), len(paths))
        self.assertEqual(report['counts']['unavailable'], 2)
        self.assertEqual(self.pages(responses)[1], [])
        self.assertEqual(self.pages(responses, NOW + timedelta(days=1))[1], paths[60:] + paths[:58])

    def test_invalid_page_data_or_sitemap_is_not_an_unseen_page(self):
        for data in ([], {}, {**HOME, 'DiscoveryDate': None}, {**HOME, 'Url': 'https://other.invalid/'},
                     {**HOME, 'DiscoveryDate': NEVER}):
            with self.subTest(data=data):
                report, _ = self.pages({'/': data})
                self.assertEqual(report['counts']['unavailable'], 1)
                self.assertIsNone(report['checked_on'])
        self.pages({'/': HOME})
        for invalid in (sitemap('/admin/'), sitemap('/a/'), (b'<', 'application/xml', [])):
            self.fetch.return_value = invalid
            report, calls = self.pages({}, NOW + timedelta(days=1))
            self.assertEqual(calls, [])
            self.assertFalse(report['sitemap_current'])
            self.assertEqual(report['counts']['unavailable'], 1)
            self.assertEqual(report['checked_on'], '2026-12-21')

    def test_one_unreadable_page_does_not_stop_the_rest(self):
        self.fetch.return_value = sitemap('/', '/a/', '/b/', '/c/')
        report, calls = self.pages({'/': [], '/a/': {**HOME, 'DiscoveryDate': None}, '/b/': HOME, '/c/': HOME})
        self.assertEqual(calls, ['/', '/a/', '/b/', '/c/'])
        self.assertEqual(report['counts'], {'crawled': 2, 'discovered': 0, 'unseen': 0, 'unavailable': 2})

    def test_attempts_are_counted_even_when_results_could_not_be_saved(self):
        paths = ['/', *[f'/p{i:02}/' for i in range(61)]]
        self.fetch.return_value = sitemap(*paths)
        responses = dict.fromkeys(paths, HOME)
        with patch.object(bing, 'save_result', side_effect=lambda history, record, now: record):
            self.assertEqual(len(self.pages(responses)[1]), 60)
        self.assertEqual(self.pages(responses)[1], [])
        # 送った回数を残せないときは、送らない。
        with patch.object(bing_pages, 'store_json', side_effect=OSError('保存できない')):
            self.assertEqual(self.pages(responses, NOW + timedelta(days=1))[1], [])

    def test_broken_saved_pages_become_unconfirmed_and_are_read_again(self):
        self.fetch.return_value = sitemap('/', '/a/', '/b/')
        responses = dict.fromkeys(('/', '/a/', '/b/'), HOME)
        good, _ = self.pages(responses)
        path = self.history / 'bing-webmaster/latest.json'

        def damage(**change):
            record = json.loads(path.read_text())
            record['url_info'] = {**good, **change}
            path.write_text(json.dumps(record))
        last = good['pages']['/a/']['last']
        for broken in ({'status': 'unseen', 'last': {**last, 'status': 'unseen'}},
                       {'status': 'crawled', 'last': {**last, 'day': '2026-12-20'}},
                       {'status': 'crawled', 'last': {**last, 'discovered': None, 'crawled': None}},
                       None, '不正', {'status': 'crawled', 'last': None},
                       {'status': 'unseen', 'last': {**good['pages']['/a/']['last'], 'day': '不明'}},
                       {'status': 'crawled', 'last': {**good['pages']['/a/']['last'], 'crawled': 5}}):
            with self.subTest(broken=broken):
                damage(pages={**good['pages'], '/a/': broken})
                loaded = bing.load_summary(self.history, ORIGIN)['url_info']
                self.assertEqual(loaded['counts'], {'crawled': 2, 'discovered': 0, 'unseen': 0, 'unavailable': 1})
                self.assertEqual(loaded['checked_on'], '2026-12-21')
                report, calls = self.pages(responses)
                self.assertEqual((calls, report['counts']['crawled']), (['/a/'], 3))
        damage(pages=None, attempts='不明', resume=3)
        self.assertEqual(self.pages(responses)[1], [])
        self.assertEqual(self.pages(responses, NOW + timedelta(days=1))[1], ['/', '/a/', '/b/'])

    def test_unknown_sitemap_encoding_keeps_the_search_results(self):
        self.fetch.return_value = (b'<?xml version="1.0" encoding="no-such"?><urlset/>', 'application/xml', [])
        report, calls = self.pages({})
        self.assertEqual((calls, report['sitemap_current']), ([], False))

    def test_url_info_rejects_other_methods_and_hides_request_on_failure(self):
        for method in ('GetCrawlStats', 'GetCrawlIssues', 'GetUrlInfo'):
            with self.assertRaises(ValueError):
                bing.api_get(method, ('key', 'synthetic'), ORIGIN, self.fail, url='https://other.invalid/')
        def error(request, timeout):
            raise HTTPError(request.full_url, 429, request.full_url, {}, None)
        with self.assertRaises(HTTPError) as caught:
            bing.api_get('GetUrlInfo', ('key', 'synthetic'), ORIGIN, error, url=ORIGIN + '/')
        self.assertNotRegex(str(caught.exception), 'synthetic|ssl.bing.com|siteUrl')

    def test_api_failure_never_exposes_request_or_secret_and_empty_rows_are_missing(self):
        def error(request, timeout):
            raise HTTPError(request.full_url, 403, 'secret in URL', {}, None)
        with patch.dict(os.environ, {'BING_WEBMASTER_ACCESS_TOKEN': 'SYNTHETIC_SECRET'}):
            result = bing.refresh(self.history, self.private, ORIGIN, NOW, error)
        self.assertEqual(result['api_connection']['status'], 'error')
        self.assertEqual(result['api_connection']['detail'], 'HTTP 403')
        self.assertNotIn('SYNTHETIC_SECRET', json.dumps(result))
        self.assertEqual(bing.traffic_summary([], NOW.isoformat())['status'], 'unavailable')
        with self.assertRaises(ValueError):
            bing.api_get('SubmitUrl', ('bearer', 'synthetic'))
        with self.assertRaises(ValueError):
            bing.traffic_summary([{'Date': '2026-12-01', 'Clicks': 2, 'Impressions': 3}] * 2, NOW.isoformat())

    def test_unverified_missing_and_duplicate_properties_have_no_fabricated_traffic(self):
        def refresh_rows(rows):
            def opener(request, timeout):
                self.assertEqual(request.headers['Authorization'], 'Bearer SYNTHETIC')
                return io.BytesIO(json.dumps({'d': rows}).encode())
            with patch.dict(os.environ, {'BING_WEBMASTER_ACCESS_TOKEN': 'SYNTHETIC'}):
                return bing.refresh(self.history, self.private, ORIGIN, NOW, opener)
        self.assertEqual(refresh_rows([])['registration']['status'], 'not_registered')
        self.assertEqual(refresh_rows([{'Url': ORIGIN, 'IsVerified': False}])['registration']['status'], 'unverified')
        duplicate = refresh_rows([{'Url': ORIGIN, 'IsVerified': True}] * 2)
        self.assertEqual(duplicate['api_connection']['status'], 'observed')
        self.assertEqual(duplicate['registration']['status'], 'error')
        with self.assertRaises(ValueError):
            bing.refresh(self.history, self.private, 'https://other.invalid', NOW)
        self.assertIsNone(bing.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://other.invalid'))
        with self.assertRaises(ValueError):
            bing.api_get('GetUserSites', ('key', 'synthetic'), opener=lambda *args, **kwargs: io.BytesIO(b'{}'))
        with self.assertRaises(ValueError):
            bing.nonnegative(True)

    def test_empty_sitemap_and_traffic_api_results_are_not_zero(self):
        def opener(request, timeout):
            method = urlsplit(request.full_url).path.rsplit('/', 1)[-1]
            data = [{'Url': ORIGIN, 'IsVerified': True}] if method == 'GetUserSites' else []
            return io.BytesIO(json.dumps({'d': data}).encode())
        with patch.dict(os.environ, {'BING_WEBMASTER_API_KEY': 'SYNTHETIC', 'BING_WEBMASTER_ACCESS_TOKEN': ''}):
            result = bing.refresh(self.history, self.private, ORIGIN, NOW, opener)
        self.assertEqual(result['registration']['status'], 'verified')
        self.assertEqual(result['sitemap']['status'], 'unavailable')
        self.assertEqual(result['search']['status'], 'unavailable')
        self.assertIsNone(result['search']['impressions'])

    def test_ai_csv_preserves_periods_dimensions_and_original(self):
        source = self.root / 'original.csv'
        source.write_bytes(b'\xef\xbb\xbfDate,Citations\r\n2026-12-18,0\r\n2026-12-19,3\r\n')
        result = bing.import_ai_csv(self.history, ORIGIN, 'time_series', source, '2026-12-18', '2026-12-20', 'Date', 'Citations', NOW)
        ai = result['ai_performance']
        self.assertEqual(ai['citations'], 3)
        self.assertEqual(ai['observed_days'], 2)
        self.assertEqual((self.history / ai['exports']['time_series']['file']).read_bytes(), source.read_bytes())
        source.write_text('Phrase,References\n相談,3\nAI,4\n')
        result = bing.import_ai_csv(self.history, ORIGIN, 'grounding_queries', source, '2026-12-18', '2026-12-20', 'Phrase', 'References', NOW)
        self.assertEqual(result['ai_performance']['citations'], 3)
        self.assertEqual(result['ai_performance']['grounding_queries'][0]['citations'], 3)
        result = bing.import_ai_csv(self.history, ORIGIN, 'grounding_queries', source, '2026-12-01', '2026-12-07', 'Phrase', 'References', NOW)
        self.assertIsNone(result['ai_performance']['citations'])
        self.assertIsNone(result['search']['clicks'])
        with self.assertRaises(ValueError):
            bing.import_ai_csv(self.history, ORIGIN, 'topics', source, '2026-12-01', '2026-12-07', 'missing', 'References', NOW)

    def test_ui_rejects_other_properties_and_unobserved_values(self):
        for observation in ({'registration': {'status': 'verified', 'site_url': 'https://other.invalid/', 'detail': '合成'}},
                            {'sitemap': {'status': 'observed', 'detail': '合成'}},
                            {'ai_performance': {'status': 'observed', 'detail': '合成', 'start': '2026-12-20', 'end': '2026-12-19', 'citations': 5}}):
            with self.assertRaises(ValueError):
                bing.record_ui(self.history, ORIGIN, observation, NOW)
        result = bing.record_ui(self.history, ORIGIN, {'search': {'status': 'unavailable', 'detail': '取得行なし', 'clicks': 0}}, NOW)
        self.assertIsNone(result['search']['clicks'])

    def test_ui_and_csv_validated_inputs_and_non_destructive_loading(self):
        observation = {'registration': {'status': 'verified', 'site_url': ORIGIN, 'detail': '合成'},
                       'sitemap': {'status': 'observed', 'url': ORIGIN + '/sitemap.xml', 'detail': '合成'},
                       'search': {'status': 'observed', 'scope': 'web', 'start': '2026-12-01', 'end': '2026-12-20', 'clicks': 0, 'impressions': 5, 'detail': '合成'},
                       'ai_performance': {'status': 'observed', 'start': '2026-12-01', 'end': '2026-12-20', 'citations': 2, 'detail': '合成'}}
        result = bing.record_ui(self.history, ORIGIN, observation, NOW)
        self.assertEqual(result['search']['clicks'], 0)
        self.assertEqual(result['ai_performance']['citations'], 2)
        self.assertEqual(result['search']['source'], 'bing_webmaster_ui')
        for invalid in ({}, {'wrong': {}}, {'registration': {'status': 'verified', 'detail': '合成'}},
                        {'sitemap': {'status': 'observed', 'url': 'https://other.invalid/sitemap.xml', 'detail': '合成'}},
                        {'search': {**observation['search'], 'scope': 'other'}}, {'search': {**observation['search'], 'secret': 'value'}},
                        {'search': {'status': 'invalid', 'detail': '合成'}}):
            with self.assertRaises(ValueError): bing.record_ui(self.history, ORIGIN, invalid, NOW)
        source = self.root / 'source.csv'
        for content in ('Label,Count\nA,1\nA,2\n', 'Label,Count\nA,unknown\n', 'Label,Count\n2026-12-21,1\n'):
            source.write_text(content)
            with self.assertRaises(ValueError): bing.import_ai_csv(self.history, ORIGIN, 'time_series', source, '2026-12-01', '2026-12-20', 'Label', 'Count', NOW)
        source.write_text('Label,Count\n')
        result = bing.import_ai_csv(self.history, ORIGIN, 'pages', source, '2026-12-21', '2026-12-21', 'Label', 'Count', NOW)
        self.assertEqual(result['ai_performance']['status'], 'unavailable')
        with self.assertRaises(ValueError): bing.import_ai_csv(self.history, ORIGIN, 'pages', source, '2026-12-25', '2026-12-21', 'Label', 'Count', NOW)
        latest = self.history / 'bing-webmaster/latest.json'
        for invalid in ('{', json.dumps({'origin': 'https://other.invalid', 'version': 1}), json.dumps({'origin': ORIGIN, 'version': 1})):
            latest.write_text(invalid)
            self.assertEqual(bing.load_summary(self.history, ORIGIN)['api_connection']['status'], 'error')

    def test_cli_reads_and_records_without_any_network(self):
        base = ['bing_webmaster.py', '--history', str(self.history), '--private', str(self.private)]
        ui = self.root / 'ui.json'
        ui.write_text(json.dumps({'registration': {'status': 'verified', 'site_url': ORIGIN, 'detail': '合成'}}))
        csv_file = self.root / 'ai.csv'
        csv_file.write_text('Label,Count\nAI,4\n')
        for args in (['status'], ['refresh'], ['record-ui', '--file', str(ui)],
                     ['import-ai-csv', '--kind', 'topics', '--file', str(csv_file), '--start', '2026-12-01', '--end', '2026-12-20', '--label-column', 'Label', '--citation-column', 'Count']):
            with patch.object(sys, 'argv', base + args), patch.dict(os.environ, {'BING_WEBMASTER_API_KEY': '', 'BING_WEBMASTER_ACCESS_TOKEN': ''}), redirect_stdout(io.StringIO()) as output:
                bing.main()
                self.assertIn('registration', json.loads(output.getvalue()))


if __name__ == '__main__':
    unittest.main()
