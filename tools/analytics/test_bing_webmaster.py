import io
import json
from datetime import datetime, timezone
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


NOW = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)
ORIGIN = bing.ORIGIN


class BingWebmasterTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.history = self.root / 'history'
        self.private = self.root / 'private'
        self.private.mkdir()

    def test_utc_milliseconds_and_independent_search_failure(self):
        self.assertEqual(bing.api_day('/Date(1797724800000)/'), '2026-12-20')
        records = {'GetUserSites': [{'Url': ORIGIN, 'IsVerified': True}],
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
        self.assertEqual(calls, ['GetUserSites', 'GetFeeds', 'GetRankAndTrafficStats'])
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
