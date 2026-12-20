import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('weekly_scheduled', Path(__file__).with_name('run-weekly-scheduled.py'))
weekly = importlib.util.module_from_spec(spec)
spec.loader.exec_module(weekly)


class WeeklyScheduledTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'release.json'
        self.record = {'status': 'submitted', 'branch': 'feat/weekly-2026-12-20', 'commit': 'abcd',
                       'pr': 'https://github.com/daishiman/senpai-lab/pull/99'}
        self.path.write_text(json.dumps(self.record))
        self.info = {'state': 'OPEN', 'baseRefName': 'main', 'headRefName': self.record['branch'],
                     'headRefOid': 'abcd', 'files': [{'path': 'site/src/data/weekly-readings.json'}], 'mergedAt': None}

    def test_merge_requires_exact_head_and_required_checks(self):
        merged = {**self.info, 'state': 'MERGED', 'mergedAt': '2026-12-20T00:00:00Z'}
        with patch.object(weekly, 'command', side_effect=[json.dumps(self.info), '', '', json.dumps(merged)]) as cmd, \
             patch.object(weekly, 'synchronize') as sync:
            weekly.merge_article_pr(self.path)
        self.assertIn('--required', cmd.call_args_list[1].args)
        self.assertIn('--match-head-commit', cmd.call_args_list[2].args)
        self.assertEqual(json.loads(self.path.read_text())['mergedAt'], merged['mergedAt'])
        sync.assert_called_once()

    def test_refuses_unrelated_files_and_wrong_head(self):
        for change in ({'headRefOid': 'other'}, {'files': [{'path': 'site/src/data/site.json'}]}):
            with patch.object(weekly, 'command', return_value=json.dumps({**self.info, **change})) as cmd:
                with self.assertRaises(ValueError):
                    weekly.merge_article_pr(self.path)
                cmd.assert_called_once()

    def test_skips_older_records_and_non_article_improvements(self):
        self.path.write_text(json.dumps({'status': 'submitted'}))
        with patch.object(weekly, 'command') as cmd:
            weekly.merge_article_pr(self.path)
            cmd.assert_not_called()
        self.path.write_text(json.dumps(self.record))
        self.info['files'] = [{'path': 'site/src/data/seo-overrides.json'}]
        with patch.object(weekly, 'command', return_value=json.dumps(self.info)) as cmd:
            weekly.merge_article_pr(self.path)
            cmd.assert_called_once()

    def test_sync_does_not_overwrite_dirty_workspace(self):
        with patch.object(weekly, 'command', side_effect=['main', ' M file']) as cmd:
            with self.assertRaises(ValueError):
                weekly.synchronize()
            self.assertEqual(cmd.call_count, 2)

if __name__ == '__main__':
    unittest.main()
