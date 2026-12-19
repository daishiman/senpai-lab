"""Googleの読み取りAPIと公開状態の日次履歴を実データや認証なしで検査する。"""

from datetime import date
from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import call, patch
from urllib.error import HTTPError

import search_visibility as visibility

ORIGIN = 'https://senpai-lab.com'
PROPERTY = 'sc-domain:senpai-lab.com'
DAY = date(2026, 12, 19)
SETTINGS = {'origin': ORIGIN, 'search_property': PROPERTY}
TOKEN = 'synthetic-reader-token'
ROUTES = {'/', '/services/'}


def inspection(verdict='NEUTRAL', **fields):
    return {'inspectionResult': {'indexStatusResult': {'verdict': verdict, 'coverageState': 'fixture', **fields}}}


class SearchVisibilityTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.routes = stack.enter_context(patch.object(visibility, 'required_routes', return_value=ROUTES))
        self.token = stack.enter_context(patch.object(visibility, 'search_token', return_value=TOKEN))
        self.inspect = stack.enter_context(patch.object(visibility, 'request_api', return_value=inspection()))
        self.sitemaps = stack.enter_context(patch.object(visibility, 'get', return_value={}))

    def test_unrecognized_urls_are_measured_zero_and_sitemap_absent(self):
        result = visibility.observe(SETTINGS, DAY)
        self.assertEqual(result, {'date': DAY.isoformat(), 'origin': ORIGIN, 'status': 'warning',
            'detail': 'Google登録 0/2ページ・サイトマップ未登録', 'indexed_count': 0, 'total': 2,
            'sitemap_registered': False, 'checks': [{'url': ORIGIN + route, 'verdict': 'NEUTRAL', 'coverage': 'fixture',
                'google_canonical': None, 'user_canonical': None, 'last_crawl': None} for route in sorted(ROUTES)]})
        self.token.assert_called_once_with(SETTINGS)
        self.assertCountEqual(self.inspect.call_args_list, [call(visibility.INSPECTION, {
            'inspectionUrl': ORIGIN + route, 'siteUrl': PROPERTY, 'languageCode': 'ja-JP'}, TOKEN) for route in sorted(ROUTES)])
        self.sitemaps.assert_called_once_with(visibility.SITEMAPS + 'sc-domain%3Asenpai-lab.com/sitemaps', TOKEN)

    def test_indexed_canonical_and_sitemap_details(self):
        self.inspect.side_effect = lambda endpoint, payload, token: inspection('PASS',
            googleCanonical=payload['inspectionUrl'], userCanonical=payload['inspectionUrl'], lastCrawlTime='2026-12-18T01:30:00Z')
        self.sitemaps.return_value = {'sitemap': [{'path': ORIGIN + '/sitemap.xml'}]}
        result = visibility.observe({**SETTINGS, 'search_property': ORIGIN + '/'}, DAY)
        self.assertEqual((result['status'], result['indexed_count'], result['sitemap_registered']), ('ok', 2, True))
        self.assertEqual(result['checks'][0]['google_canonical'], ORIGIN + '/')
        self.assertEqual(result['checks'][0]['last_crawl'], '2026-12-18T01:30:00Z')
        self.sitemaps.assert_called_once_with(visibility.SITEMAPS + 'https%3A%2F%2Fsenpai-lab.com%2F/sitemaps', TOKEN)

    def test_indexed_but_wrong_canonical_is_warning(self):
        self.inspect.return_value = inspection('PASS', googleCanonical='https://another.example/')
        self.sitemaps.return_value = {'sitemap': [{'path': ORIGIN + '/sitemap.xml'}]}
        result = visibility.observe(SETTINGS, DAY)
        self.assertEqual(result['indexed_count'], 2)
        self.assertEqual(result['status'], 'warning')
        self.assertIn('Google選択canonical', result['detail'])

    def test_partial_inspection_failure_is_unknown_and_keeps_successful_checks(self):
        self.routes.return_value = ROUTES | {'/works/'}
        def inspect_route(endpoint, payload, token):
            if payload['inspectionUrl'] == ORIGIN + '/services/':
                raise HTTPError(visibility.INSPECTION, 503, 'secret fixture', {}, None)
            return inspection()
        self.inspect.side_effect = inspect_route
        result = visibility.observe(SETTINGS, DAY)
        self.assertEqual(result['status'], 'failed')
        self.assertIsNone(result['indexed_count'])
        self.assertFalse(result['sitemap_registered'])
        self.assertEqual(len(result['checks']), 3)
        self.assertIsNone(result['checks'][1]['verdict'])
        self.assertEqual(result['checks'][2]['verdict'], 'NEUTRAL')
        self.assertIn('HTTP 503', result['detail'])
        self.assertNotIn('secret fixture', result['detail'])
        self.sitemaps.assert_called_once()

    def test_sitemap_failure_is_unknown_and_does_not_fabricate_total(self):
        self.sitemaps.side_effect = OSError('secret fixture')
        result = visibility.observe(SETTINGS, DAY)
        self.assertEqual(result['status'], 'failed')
        self.assertIsNone(result['indexed_count'])
        self.assertIsNone(result['sitemap_registered'])
        self.assertEqual(len(result['checks']), 2)
        self.assertNotIn('secret fixture', result['detail'])

    def test_unknown_or_malformed_inspection_is_not_zero(self):
        for response in ({}, inspection('VERDICT_UNSPECIFIED'), inspection('PARTIAL'), inspection('PASS', googleCanonical=5)):
            with self.subTest(response=response):
                self.inspect.return_value = response
                result = visibility.observe(SETTINGS, DAY)
                self.assertEqual(result['status'], 'failed')
                self.assertIsNone(result['indexed_count'])

    def test_missing_or_wrong_property_and_invalid_origin_do_not_call_api(self):
        for settings, expected in (({}, 'not_configured'), ({**SETTINGS, 'search_property': 'sc-domain:other.example'}, 'failed'),
                                   ({**SETTINGS, 'origin': 'http://senpai-lab.com'}, 'failed'),
                                   ({**SETTINGS, 'origin': 'https://p@senpai-lab.com'}, 'failed')):
            with self.subTest(settings=settings):
                result = visibility.observe(settings, DAY)
                self.assertEqual(result['status'], expected)
                self.assertIsNone(result['indexed_count'])
                self.assertIsNone(result['sitemap_registered'])
        self.routes.return_value = {f'/page{i}/' for i in range(2001)}
        self.assertEqual(visibility.observe(SETTINGS, DAY)['status'], 'failed')
        self.token.assert_not_called()
        self.inspect.assert_not_called()
        self.sitemaps.assert_not_called()

    def test_credentials_failure_is_recorded_without_sensitive_message(self):
        self.token.side_effect = ImportError('secret fixture')
        record = visibility.observe(SETTINGS, DAY)
        self.assertEqual(record['status'], 'failed')
        self.assertIsNone(record['indexed_count'])
        self.assertNotIn('secret fixture', record['detail'])
        self.inspect.assert_not_called()

    def test_sitemap_matching_and_malformed_response(self):
        self.sitemaps.return_value = {'sitemap': [{'path': 'https://other.example/sitemap.xml'}]}
        self.assertFalse(visibility.sitemap_registered(ORIGIN, PROPERTY, TOKEN))
        for invalid in ([], {'error': {}}, {'sitemap': None}, {'sitemap': [4]}, {'sitemap': [{}]}):
            with self.subTest(invalid=invalid):
                self.sitemaps.return_value = invalid
                with self.assertRaises(ValueError):
                    visibility.sitemap_registered(ORIGIN, PROPERTY, TOKEN)

    def test_collect_keeps_private_original_and_sqlite_summary(self):
        with TemporaryDirectory() as folder:
            history = Path(folder) / 'local'
            original = visibility.collect(SETTINGS, DAY, history=history)
            file = history / 'search-visibility' / f'{DAY}.json'
            self.assertEqual(history.stat().st_mode & 0o777, 0o700)
            self.assertEqual(file.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(file.read_text()), original)
            with sqlite3.connect(history / 'analytics-history.sqlite3') as db:
                kind, payload = db.execute('SELECT kind,payload_json FROM monitor_snapshots').fetchone()
            self.assertEqual(kind, 'search-visibility')
            self.assertEqual(json.loads(payload)['indexed_count'], 0)
            self.assertNotIn('checks', json.loads(payload))


class SearchVisibilityCredentialAndCliTest(unittest.TestCase):
    def test_search_token_reuses_reader_and_restores_environment(self):
        with TemporaryDirectory() as folder:
            credential = Path(folder) / 'credential.json'
            credential.touch()
            env_name = 'GOOGLE_APPLICATION_CREDENTIALS'
            for original in (None, '/original'):
                with self.subTest(original=original), patch.dict(os.environ, {}, clear=True), \
                        patch.object(visibility, 'google_token', side_effect=lambda scope: os.environ[env_name]) as google:
                    if original is not None:
                        os.environ[env_name] = original
                    self.assertEqual(visibility.search_token({'credentials_file': str(credential)}), str(credential.resolve()))
                    google.assert_called_once_with('search')
                    self.assertEqual(os.environ.get(env_name), original)
            with patch.object(visibility, 'ROOT', Path(folder).resolve()), self.assertRaises(ValueError):
                visibility.search_token({'credentials_file': str(credential)})
            with patch.object(visibility, 'google_token', return_value=TOKEN) as google:
                self.assertEqual(visibility.search_token({}), TOKEN)
                google.assert_called_once_with('search')

    def test_cli_missing_config_valid_config_and_failure_are_safe(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'analytics.json'
            with patch.object(sys, 'argv', ['search_visibility.py', '--config', str(path)]), \
                    patch('sys.stdout', new_callable=io.StringIO), patch('sys.stderr', new_callable=io.StringIO) as stderr, \
                    patch.object(visibility, 'collect', return_value={'status': 'not_configured', 'detail': '設定待ち'}) as collect:
                self.assertEqual(visibility.main(), 0)
                self.assertEqual(collect.call_args.args[0], {})
                path.write_text(json.dumps(SETTINGS))
                collect.return_value = {'status': 'failed', 'detail': '取得失敗'}
                self.assertEqual(visibility.main(), 1)
                self.assertEqual(collect.call_args.args[0], SETTINGS)
                collect.side_effect = OSError('secret fixture')
                self.assertEqual(visibility.main(), 1)
                path.write_text('[]')
                self.assertEqual(visibility.main(), 1)
                self.assertNotIn('secret fixture', stderr.getvalue())


if __name__ == '__main__':
    unittest.main()
