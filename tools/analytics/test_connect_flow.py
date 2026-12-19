import io
import json
import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock

import connect


class ConnectFlowTest(unittest.TestCase):
    def test_http_and_pagination(self):
        with patch('connect.urlopen', return_value=io.BytesIO(b'{"ok": true}')) as opened:
            self.assertEqual(connect.get('https://example.invalid', 'fixture'), {'ok': True})
            self.assertEqual(opened.call_args.args[0].get_header('Authorization'), 'Bearer fixture')
        with patch('connect.get', side_effect=[{'items': [1], 'nextPageToken': 'next'}, {'items': [2]}]) as get:
            self.assertEqual(list(connect.pages('https://example.invalid', 'fixture', 'items')), [1, 2])
            self.assertIn('pageToken=next', get.call_args.args[0])

    def test_ambiguous_ga_property_is_never_guessed(self):
        accounts = [{'propertySummaries': [{'property': 'properties/invalid'}, {'property': 'properties/1'}]}]
        streams = [{'webStreamData': {'defaultUri': 'https://senpai-lab.com', 'measurementId': f'G-{key}'}} for key in ('ONE', 'TWO')]
        with patch('connect.google_token', return_value='fixture'), patch('connect.pages', side_effect=[accounts, streams]):
            with self.assertRaisesRegex(ValueError, '複数'):
                connect.ga_match('https://senpai-lab.com')
        with patch('connect.google_token', return_value='fixture'), patch('connect.pages', return_value=[]):
            self.assertEqual(connect.ga_match('https://senpai-lab.com'), {})

    def test_search_domain_preferred_and_unverified_excluded(self):
        with patch('connect.google_token', return_value='fixture'), patch('connect.get', return_value={'siteEntry': [
            {'siteUrl': 'sc-domain:senpai-lab.com', 'permissionLevel': 'siteFullUser'},
        ]}):
            self.assertEqual(connect.search_match('https://senpai-lab.com'), 'sc-domain:senpai-lab.com')
            self.assertIsNone(connect.search_match('https://other.invalid'))

    def test_ci_sets_only_missing_id_on_matching_origin(self):
        def result(code=0, out='', err=''):
            return subprocess.CompletedProcess([], code, out, err)
        origin = 'https://senpai-lab.com'
        cases = [
            ([result(out='https://other.invalid')], '対象ドメイン確認待ち'),
            ([result(out=origin), result(1, err='403')], '測定ID確認待ち'),
            ([result(out=origin), result(1, err='404'), result(), result(out='G-OWN')], '測定ID一致'),
            ([result(out=origin), result(1, err='404'), result(), result(out='G-OTHER')], '再確認待ち'),
            ([OSError('offline')], '設定待ち'),
        ]
        for replies, expected in cases:
            with self.subTest(expected=expected), patch('connect.subprocess.run', side_effect=replies) as run:
                self.assertIn(expected, connect.sync_measurement(origin, 'G-OWN'))
                writes = [call for call in run.call_args_list if 'POST' in call.args[0]]
                self.assertEqual(len(writes), int(len(replies) == 4))
                self.assertEqual(run.call_args_list[0].args[0], [
                    'gh', 'api', 'repos/daishiman/senpai-lab/actions/variables/SENPAI_SITE_ORIGIN', '--jq', '.value',
                ])
                if writes:
                    self.assertEqual(writes[0].args[0], [
                        'gh', 'api', '--method', 'POST', 'repos/daishiman/senpai-lab/actions/variables',
                        '-f', 'name=GA4_MEASUREMENT_ID', '-f', 'value=G-OWN',
                    ])

    def test_cli_persists_verified_properties_and_keeps_partial_result(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            private, output = base / 'private', base / 'output'
            output.mkdir()
            key = base / 'fixture.json'
            key.write_text('{}')
            argv = ['connect', '--origin', 'https://senpai-lab.com', '--output-dir', str(output), '--credentials', str(key), '--configure-ci']
            with patch.object(connect, 'PRIVATE', private), patch('sys.argv', argv), patch.dict(os.environ, {}, clear=False), \
                 patch('connect.ga_match', return_value={'ga_property': '123', 'measurement_id': 'G-OWN'}), \
                 patch('connect.search_match', return_value='sc-domain:senpai-lab.com'), patch('connect.sync_measurement', return_value='公開CIの測定ID一致'):
                self.assertEqual(connect.main(), 0)
                data = json.loads((private / 'analytics.json').read_text())
                self.assertEqual(data['measurement_id'], 'G-OWN')
                self.assertEqual(data['search_property'], 'sc-domain:senpai-lab.com')
            with patch.object(connect, 'PRIVATE', private), patch('sys.argv', argv), patch.dict(os.environ, {}, clear=False), \
                 patch('connect.ga_match', side_effect=ConnectionError()), patch('connect.search_match', return_value=None), \
                 patch('connect.sync_measurement', return_value='公開CIの測定ID一致'):
                self.assertEqual(connect.main(), 1)
                self.assertEqual(json.loads((private / 'analytics.json').read_text())['ga_property'], '123')
            for invalid in ('http://senpai-lab.com', 'https://senpai-lab.com/path'):
                with patch.object(connect, 'PRIVATE', private), patch('sys.argv', [*argv[:2], invalid, *argv[3:]]):
                    with self.assertRaises(SystemExit):
                        connect.main()
            with patch.object(connect, 'PRIVATE', private), patch('sys.argv', [*argv[:2], 'https://other.invalid', *argv[3:]]):
                with self.assertRaises(SystemExit):
                    connect.main()


if __name__ == '__main__':
    unittest.main()
