from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError
import json
import fcntl

import hourly_measurements as hourly

NOW = datetime(2026, 12, 21, 22, 5, tzinfo=hourly.JST)
CONFIG = {'origin': 'https://senpai-lab.com', 'ga_property': '123', 'search_property': 'sc-domain:senpai-lab.com'}
CATALOG = {'links': {'home_contact': {}}, 'sections': {'intro': {}}}


def fake_response(url, payload):
    if 'analyticsdata.googleapis.com' in url:
        dims = payload['dimensions']
        metrics = payload['metrics']
        values = {'dateHour': '2026122023', 'pagePath': '/services/?private=email', 'landingPage': '/services/',
                  'sessionDefaultChannelGroup': 'Organic Search', 'deviceCategory': 'mobile', 'eventName': 'interest_click_home_contact', 'pageReferrer': CONFIG['origin'] + '/services/?private=1'}
        return {'metadata': {'timeZone': 'Asia/Tokyo'}, 'dimensionHeaders': dims, 'metricHeaders': metrics,
                'rows': [{'dimensionValues': [{'value': values[d['name']]} for d in dims],
                          'metricValues': [{'value': '1'} for _ in metrics]}], 'rowCount': 1,
                'propertyQuota': {'tokensPerDay': {'remaining': 199999, 'consumed': 1}}}
    keys = ['2026-12-20T12:00:00-08:00'] + ([CONFIG['origin'] + '/services/?private=email'] if 'page' in payload['dimensions'] else [])
    row = {'keys': keys, 'impressions': 5, 'clicks': 1}
    if payload['scope'] == 'overall':
        row['position'] = 2.0
    return {'rows': [row], 'responseAggregationType': 'byPage', 'metadata': {'first_incomplete_hour': keys[0]}}


class HourlyTests(TestCase):
    def test_live_shaped_responses_and_scope(self):
        payloads = []
        def fetch(url, payload):
            payloads.append((url, payload))
            return fake_response(url, payload)
        record = hourly.collect(CONFIG, NOW, CATALOG, lambda source: fetch)
        self.assertEqual(set(record['reports']), {*hourly.GA_REPORTS, *hourly.SEARCH_REPORTS})
        self.assertTrue(all(r['status'] == 'ok' for r in record['reports'].values()))
        self.assertEqual(len(payloads), 9)
        self.assertEqual(record['reports']['pages']['rows'][0][0], ['2026-12-20T23:00:00+09:00', '/services/'])
        self.assertEqual(record['reports']['search_pages']['rows'][0][0][1], '/services/')
        self.assertEqual(record['reports']['form_referrals']['rows'][0][0][2], '/services/')
        self.assertEqual(record['reports']['search_ai_hours']['metrics'], ['impressions', 'clicks'])
        for url, payload in payloads:
            if 'analyticsdata' in url:
                self.assertTrue(payload['returnPropertyQuota'])
                self.assertIn('hostName', json.dumps(payload['dimensionFilter']))
            else:
                self.assertEqual(payload['dataState'], 'hourly_all')
                self.assertIn('senpai', json.dumps(payload['dimensionFilterGroups']))

    def test_missing_config_and_errors_do_not_become_zeros(self):
        missing = hourly.collect({'origin': CONFIG['origin']}, NOW, CATALOG, lambda _: self.fail('no call'))
        self.assertTrue(all(r['status'] == 'not_configured' for r in missing['reports'].values()))
        def fail(_):
            raise ConnectionError('token')
        bad = hourly.collect(CONFIG, NOW, CATALOG, fail)
        self.assertTrue(all(r['status'] == 'unavailable' for r in bad['reports'].values()))
        invalid = hourly.collect({**CONFIG, 'ga_property': 'abc'}, NOW, CATALOG, lambda _: fake_response)
        self.assertEqual(invalid['reports']['traffic']['status'], 'unavailable')
        self.assertEqual(invalid['reports']['search_hours']['status'], 'ok')
        for invalid_origin in ['http://senpai-lab.com', 'https://user@senpai-lab.com', 'https://senpai-lab.com/path']:
            with self.assertRaises(ValueError):
                hourly.collect({**CONFIG, 'origin': invalid_origin}, NOW, CATALOG, lambda _: fake_response)

    def test_quota_stop_and_independent_sources(self):
        def quota(url, payload):
            if 'analyticsdata' in url:
                raise HTTPError(url, 429, 'quota', {}, None)
            return fake_response(url, payload)
        record = hourly.collect(CONFIG, NOW, CATALOG, lambda _: quota)
        self.assertEqual(record['reports']['traffic']['detail'], 'HTTP 429')
        self.assertEqual(record['reports']['actions']['status'], 'quota_wait')
        self.assertEqual(record['reports']['search_pages']['status'], 'ok')
        def low(url, payload):
            data = fake_response(url, payload)
            if 'analyticsdata' in url:
                data['propertyQuota']['tokensPerDay']['remaining'] = 50
            return data
        self.assertEqual(hourly.collect(CONFIG, NOW, CATALOG, lambda _: low)['reports']['pages']['status'], 'quota_wait')
        def forbidden(url, payload):
            if 'analyticsdata' in url:
                raise HTTPError(url, 403, 'forbidden', {}, None)
            return fake_response(url, payload)
        self.assertEqual(hourly.collect(CONFIG, NOW, CATALOG, lambda _: forbidden)['reports']['pages']['detail'], 'HTTP 403')

    def test_empty_limited_invalid_rows(self):
        def empty(url, payload):
            return {**fake_response(url, payload), 'rows': [], 'rowCount': 0}
        record = hourly.collect(CONFIG, NOW, CATALOG, lambda _: empty)
        self.assertTrue(all(r['status'] == 'no_rows' for r in record['reports'].values()))
        def limited(url, payload):
            return {**fake_response(url, payload), 'rowCount': 5001}
        self.assertEqual(hourly.collect(CONFIG, NOW, CATALOG, lambda _: limited)['reports']['pages']['status'], 'limited')
        for value in [-1, 'NaN', 'inf']:
            with self.assertRaises(ValueError):
                hourly.numeric(value)
        def outside(url, payload):
            data = fake_response(url, payload)
            if 'analyticsdata' in url:
                data['rows'][0]['dimensionValues'][0]['value'] = '2000010100'
            else:
                data['rows'][0]['keys'][0] = '2000-01-01T00:00:00-08:00'
            return data
        result = hourly.collect(CONFIG, NOW, CATALOG, lambda _: outside)
        self.assertTrue(all(r['status'] == 'unavailable' for r in result['reports'].values()))
        def invalid(url, payload):
            data = fake_response(url, payload)
            if 'analyticsdata' in url:
                data['metadata']['timeZone'] = 'UTC'
            else:
                data['rows'][0]['keys'].append('extra')
            return data
        self.assertTrue(all(r['status'] == 'unavailable' for r in hourly.collect(CONFIG, NOW, CATALOG, lambda _: invalid)['reports'].values()))
        self.assertEqual(hourly.clean_path('/admin/record', CONFIG['origin']), '(対象外)')
        self.assertEqual(hourly.clean_path('https://other.invalid/a', CONFIG['origin']), '(対象外)')

    def test_long_public_pages_stay_distinct_but_unknown_long_values_are_hidden(self):
        origin = CONFIG['origin']
        public = ['/articles/ai-business-efficiency-examples/', '/articles/parent-child-ai-game-workshop/',
                  '/articles/weekly-workflows-2026-12-21/', '/anti-social-forces-policy/', '/customer-harassment-policy/']
        for path in public:
            self.assertEqual(hourly.clean_path(path, origin), path)
            self.assertEqual(hourly.clean_path(origin + path + '?email=private', origin), path)
            self.assertEqual(hourly.clean_path(path.rstrip('/'), origin), path.rstrip('/'))
        token = 'abcdefghijklmnopqrstuvwxyz'
        self.assertEqual(hourly.clean_path(f'/articles/{token}/', origin), '/articles/:redacted/')
        self.assertEqual(hourly.clean_path(f'{public[0]}{token}/', origin), '/articles/:redacted/:redacted/')
        self.assertEqual(hourly.safe_destination('https://other.invalid' + public[0], origin),
                         'https://other.invalid/articles/:redacted/')

    def test_invalid_columns_and_other_site(self):
        def bad(url, payload):
            result = fake_response(url, payload)
            if 'analyticsdata' in url:
                result['rows'][0]['metricValues'].pop()
            elif 'page' in payload['dimensions']:
                result['rows'][0]['keys'][1] = 'https://other.invalid/'
            return result
        record = hourly.collect(CONFIG, NOW, CATALOG, lambda _: bad)
        self.assertEqual(record['reports']['pages']['status'], 'unavailable')
        self.assertEqual(record['reports']['search_pages']['status'], 'unavailable')
        self.assertEqual(record['reports']['search_hours']['status'], 'ok')
        def event(url, payload):
            result = fake_response(url, payload)
            if 'analyticsdata' in url and 'eventName' in [k['name'] for k in payload['dimensions']]:
                result['rows'][0]['dimensionValues'][2]['value'] = 'unknown_event'
            return result
        self.assertEqual(hourly.collect(CONFIG, NOW, CATALOG, lambda _: event)['reports']['actions']['status'], 'unavailable')

    def test_archives_each_run_and_serializes(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            config = folder / 'analytics.json'
            config.write_text(json.dumps(CONFIG))
            history = folder / 'local'
            self.assertEqual(hourly.run(config, history, NOW, CATALOG, lambda _: fake_response), 0)
            latest = history / 'hourly-analytics/latest.json'
            first = json.loads(latest.read_text())
            self.assertEqual(hourly.read_summary(history, CONFIG['origin']), first)
            self.assertIsNone(hourly.read_summary(history, 'https://other.invalid'))
            self.assertIsNone(hourly.read_summary(history / 'absent', CONFIG['origin']))
            path = history / first['record']
            self.assertTrue(path.is_file())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with (history / 'hourly-analytics/run.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertEqual(hourly.run(config, history, NOW, CATALOG, lambda _: self.fail('locked')), 0)
            self.assertEqual(hourly.run(config, history, NOW.replace(hour=23), CATALOG, lambda _: fake_response), 0)
            self.assertNotEqual(first, json.loads(latest.read_text()))
            self.assertTrue(path.is_file())

    def test_main_error_and_success(self):
        with patch.object(hourly, 'run', return_value=0):
            self.assertEqual(hourly.main(), 0)
        with patch.object(hourly, 'run', side_effect=ValueError('fixture')):
            self.assertEqual(hourly.main(), 1)
