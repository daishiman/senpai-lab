from datetime import date, datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

import measurements as m


ORIGIN = 'https://senpai-lab.com'
NOW = datetime(2026, 12, 20, 19, tzinfo=ZoneInfo('Asia/Tokyo'))
ROOT = Path(__file__).resolve().parents[2]


class MeasurementsTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.history = Path(temporary.name) / 'history'
        self.private = Path(temporary.name) / 'private'
        self.private.mkdir()
        self.config = {'origin': ORIGIN, 'ga_property': '123', 'measurement_id': 'G-ABC', 'search_property': 'sc-domain:senpai-lab.com', 'output_dir': '/fixture'}

    def write(self, name, value):
        path = self.history / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def report(self, day, scope, **extra):
        self.write(f'daily/{day}/{scope}.json', {'date': day, 'origin': ORIGIN, 'limited': False, **({'totals': []} if scope == 'ga4' else {'rows': {}}), **extra})

    def test_start_uses_first_confirmed_collection_and_override(self):
        self.assertIsNone(m.started_on({}, self.history, ORIGIN))
        self.write('collection/2026-12-16.json', ['broken'])
        self.write('collection/2026-12-17.json', {'date': '2026-12-17', 'origin': ORIGIN, 'configured': ['GA4'], 'exit_code': 1})
        self.write('collection/2026-12-18.json', {'date': '2026-12-18', 'origin': 'https://other.invalid', 'configured': ['GA4'], 'exit_code': 0})
        self.write('collection/2026-12-19.json', {'date': '2026-12-19', 'origin': ORIGIN, 'configured': ['GA4'], 'exit_code': 0})
        self.assertEqual(m.started_on({'measurement_started_on': '不明'}, self.history, ORIGIN), date(2026, 12, 19))
        self.assertEqual(m.started_on({'measurement_started_on': '2026-12-17'}, self.history, ORIGIN), date(2026, 12, 17))
        self.assertEqual(m.ends(NOW, self.config), (date(2026, 12, 19), date(2026, 12, 17)))
        self.assertEqual(m.ends(NOW - timedelta(hours=9), self.config)[1], date(2026, 12, 16))

    def test_empty_results_are_saved_and_bad_files_are_retried(self):
        self.report('2026-12-17', 'overall')
        self.report('2026-12-17', 'generativeAi')
        self.report('2026-12-17', 'queries', limited=True)
        self.assertFalse(m.unavailable(self.history, date(2026, 12, 17), ORIGIN, 'overall'))
        self.assertTrue(m.unavailable(self.history, date(2026, 12, 17), ORIGIN, 'queries'))
        self.report('2026-12-17', 'queries', rows=[])
        self.assertTrue(m.unavailable(self.history, date(2026, 12, 17), ORIGIN, 'queries'))
        self.report('2026-12-17', 'queries', rows={'/': {'語': [-1, 0]}})
        self.assertTrue(m.unavailable(self.history, date(2026, 12, 17), ORIGIN, 'queries'))
        self.report('2026-12-17', 'queries')
        self.report('2026-12-17', 'ga4', totals=None)
        self.assertTrue(m.unavailable(self.history, date(2026, 12, 17), ORIGIN, 'ga4'))
        self.report('2026-12-17', 'ga4')
        self.assertFalse(m.unavailable(self.history, date(2026, 12, 17), ORIGIN, 'ga4'))
        self.report('2026-12-17', 'overall', origin='https://other.invalid')
        self.assertTrue(m.unavailable(self.history, date(2026, 12, 17), ORIGIN, 'overall'))
        self.report('2026-12-17', 'overall', rows={'/': '壊れた行'})
        self.assertTrue(m.unavailable(self.history, date(2026, 12, 17), ORIGIN, 'overall'))
        self.report('2026-12-17', 'ga4', totals=[[['20261217'], [1]]])
        self.assertTrue(m.unavailable(self.history, date(2026, 12, 17), ORIGIN, 'ga4'))

    def test_backfill_is_bounded_and_source_specific(self):
        with patch.object(m.subprocess, 'call', return_value=0) as call:
            code, attempts = m.backfill(ROOT, self.history, ORIGIN, self.config, NOW, ['daily'])
        self.assertEqual(code, 0)
        self.assertEqual([row['date'] for row in attempts], ['2026-12-18', '2026-12-17', '2026-12-16'])
        self.assertEqual(call.call_args_list[0].args[0], ['daily', '--date', '2026-12-18', '--source', 'ga4'])
        self.assertEqual(call.call_args_list[1].args[0], ['daily', '--date', '2026-12-17'])
        with patch.object(m.subprocess, 'call', side_effect=[0, 3, 0, 4, 0]) as call:
            code, attempts = m.backfill(ROOT, self.history, ORIGIN, self.config, NOW, ['daily'], search_only=True)
        # 途中の失敗を越えて残りの日を復旧し、2回目の失敗で次の実行に回す。
        self.assertEqual((code, [row['exit_code'] for row in attempts]), (3, [0, 3, 0, 4]))
        self.assertEqual(call.call_args_list[0].args[0][-2:], ['--source', 'search'])
        config = {**self.config, 'measurement_started_on': '2026-12-19'}
        with patch.object(m.subprocess, 'call', return_value=0) as call:
            self.assertEqual(m.backfill(ROOT, self.history, ORIGIN, config, NOW, ['daily']), (0, []))
            call.assert_not_called()
            self.assertEqual(len(m.backfill(ROOT, self.history, ORIGIN, config, NOW, ['daily'], search_only=True)[1]), 1)

    def test_bing_daily_refresh_is_independent_and_retries_explicitly(self):
        self.assertIsNone(m.refresh_bing(self.history, self.private, 'https://other.invalid', NOW))
        with patch.object(m, 'load_bing_summary', return_value={'api_connection': {'status':'observed','checked_at': NOW.isoformat()}}), patch.object(m, 'refresh_bing_summary', return_value={'ok':True}) as refresh:
            result = m.refresh_bing(self.history, self.private, ORIGIN, NOW)
            self.assertEqual(result['api_connection']['status'], 'observed')
            refresh.assert_not_called()
            self.assertEqual(m.refresh_bing(self.history, self.private, ORIGIN, NOW, force=True), {'ok':True})
            refresh.side_effect = OSError('test failure')
            self.assertEqual(m.refresh_bing(self.history, self.private, ORIGIN, NOW, force=True), result)

    def test_bing_resumes_interrupted_pages_but_respects_the_daily_limit(self):
        pages = {'day': NOW.date().isoformat(), 'resume': '/a/', 'attempts': 2}
        prior = {'api_connection': {'status': 'observed', 'checked_at': NOW.isoformat()},
                 'registration': {'status': 'verified'}, 'url_info': pages}
        with patch.object(m, 'load_bing_summary', return_value=prior), patch.object(m, 'refresh_bing_summary') as refresh:
            m.refresh_bing(self.history, self.private, ORIGIN, NOW)
            refresh.assert_called_once_with(self.history, self.private, ORIGIN, NOW)
            pages['attempts'] = 60
            self.assertEqual(m.refresh_bing(self.history, self.private, ORIGIN, NOW), prior)
            self.assertEqual(refresh.call_count, 1)
            m.refresh_bing(self.history, self.private, ORIGIN, NOW + timedelta(days=1))
            self.assertEqual(refresh.call_count, 2)
            pages.update(resume=None, attempts=0, sitemap_current=False)
            m.refresh_bing(self.history, self.private, ORIGIN, NOW)
            pages.update(attempts=2, sitemap_current=True, counts={'unavailable': 1})
            m.refresh_bing(self.history, self.private, ORIGIN, NOW)
            self.assertEqual(refresh.call_count, 4)

    def test_search_refresh_only_when_configured_and_new_day_missing(self):
        config = self.private / 'analytics.json'
        self.assertEqual(m.refresh_search(ROOT, self.history, self.private, ORIGIN, NOW), 0)
        config.write_text('{}')
        self.assertEqual(m.refresh_search(ROOT, self.history, self.private, ORIGIN, NOW), 0)
        config.write_text(json.dumps({**self.config, 'origin': 'https://other.invalid'}))
        self.assertEqual(m.refresh_search(ROOT, self.history, self.private, ORIGIN, NOW), 1)
        config.write_text(json.dumps({**self.config, 'measurement_started_on': '2026-12-19'}))
        with patch.object(m.subprocess, 'call', return_value=0) as call:
            self.assertEqual(m.refresh_search(ROOT, self.history, self.private, ORIGIN, NOW), 0)
            self.assertEqual(call.call_count, 1)
            for scope in ('overall', 'generativeAi', 'queries'):
                self.report('2026-12-17', scope, rows={'/': [3, 0]} if scope == 'overall' else {})
            self.assertEqual(m.refresh_search(ROOT, self.history, self.private, ORIGIN, NOW), 0)
            self.assertEqual(call.call_count, 1)
        self.assertEqual(len(list((self.history / 'measurement-checks').glob('*.json'))), 1)

    def test_empty_search_days_are_rechecked_only_while_recent_and_after_missing_days(self):
        end = date(2026, 12, 17)
        for day in ('2026-12-13', '2026-12-14', '2026-12-16', '2026-12-17'):
            for scope in ('overall', 'generativeAi', 'queries'):
                self.report(day, scope, rows={'/': [3, 0]} if (day, scope) == ('2026-12-16', 'overall') else {})
        settings = {'measurement_started_on': '2026-12-13', 'search_property': self.config['search_property']}
        plan = lambda: list(m.backfill_plan(self.history, ORIGIN, settings, date(2026, 12, 19), end))
        with patch.object(Path, 'read_text', autospec=True, side_effect=Path.read_text) as read:
            plan()
        self.assertEqual(sum(call.args[0].parent.name == str(end) for call in read.call_args_list), 3)
        # 12-15は欠けているので先に補う。12-17は空なので確かめ直し、3日たった12-14と12-13は0件で確定する。
        self.assertEqual(plan(), [(date(2026, 12, 15), 'search'), (end, 'search')])
        for scope in ('overall', 'generativeAi', 'queries'):
            self.report('2026-12-15', scope)
        self.assertEqual(plan(), [(end, 'search'), (date(2026, 12, 15), 'search')])
        self.report('2026-12-17', 'queries', rows={'/': {'語': [1, 0]}})
        # 検索語に表示があるのに全体が空なら、3日たっても補完を続ける。
        self.assertEqual(plan(), [(end, 'search'), (date(2026, 12, 15), 'search')])
        self.report('2026-12-17', 'overall', rows={'/': [1, 0]})
        self.assertEqual(plan(), [(date(2026, 12, 15), 'search')])
        self.report('2026-12-14', 'queries', rows={'/': {'語': [30, 3]}})
        self.assertEqual(plan(), [(date(2026, 12, 15), 'search'), (date(2026, 12, 14), 'search')])

    def test_diagnosis_checks_api_identity_and_keeps_aggregate_rows_only(self):
        import sys
        sys.path.insert(0, str(ROOT / 'tools/analytics'))
        with patch('connect.ga_match', return_value={'ga_property': '123', 'measurement_id': 'G-ABC'}), \
                patch('connect.search_match', return_value=self.config['search_property']), \
                patch('connect.pages', return_value=[{'parameterName': 'link_destination', 'scope': 'EVENT'}]), \
                patch('public_checks.fetch', return_value=(b'<details data-analytics="G-ABC">', 'text/html', [])), \
                patch('日次レポート.google_token', return_value='fixture'), \
                patch('週次レポート.request_api', side_effect=[
                    {'rows': [{'dimensionValues': [{'value': '20261220'}], 'metricValues': [{'value': '1'}, {'value': '4'}]}]},
                    {'rows': [{'dimensionValues': [{'value': 'page_view'}], 'metricValues': [{'value': '2'}]},
                              {'dimensionValues': [{'value': 'private_event'}], 'metricValues': [{'value': '3'}]}]}]):
            result = m.diagnose(ROOT, ORIGIN, self.config, NOW)
        checks = result['checks']
        self.assertTrue(checks['ga_stream_match']['value'])
        self.assertTrue(checks['public_measurement_match']['value'])
        self.assertTrue(checks['click_dimension_registered']['value'])
        self.assertEqual(checks['recent_visits']['value'], [{'date': '20261220', 'sessions': 1, 'events': 4}])
        self.assertEqual(checks['property_realtime_events']['value'], [{'event': 'page_view', 'count': 2}])
        self.assertTrue(checks['search_property_match']['value'])
        self.assertEqual(m.diagnose(ROOT, ORIGIN, {}, NOW)['checks'], {})
        with patch('connect.search_match', side_effect=HTTPError('private', 403, '', {}, None)):
            result = m.diagnose(ROOT, ORIGIN, {'search_property': self.config['search_property']}, NOW)
        self.assertEqual(result['checks']['search_property_match'], {'status': 'unknown', 'reason': 'HTTPError', 'http_code': 403})
        with self.assertRaises(FileNotFoundError):
            m.diagnose(ROOT, ORIGIN, {'credentials_file': '/nonexistent/fixture'}, NOW)


if __name__ == '__main__':
    unittest.main()
