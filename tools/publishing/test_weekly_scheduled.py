import importlib.util
import json
import subprocess
import sys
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

    def test_sync_fast_forwards_clean_main_and_refreshes_dependencies(self):
        base = Path(self.temp.name)
        site = base / 'site'
        site.mkdir()
        (site / 'package-lock.json').write_text('lock')
        (site / 'package.json').write_text(json.dumps({'volta': {'node': '24', 'npm': '10'}}))
        for use_volta in (True, False):
            with patch.object(weekly, 'ROOT', base), patch.object(weekly.shutil, 'which', return_value=use_volta), \
                 patch.object(weekly, 'command', side_effect=['main', '', f'https://github.com/{weekly.REPO}.git', '', '', '']) as cmd:
                weekly.synchronize()
                self.assertEqual(cmd.call_args_list[4].args, ('git', 'merge', '--ff-only', 'origin/main'))
                self.assertIn('ci', cmd.call_args_list[5].args)
        (site / 'node_modules').mkdir()
        with patch.object(weekly, 'ROOT', base), \
             patch.object(weekly, 'command', side_effect=['main', '', f'https://github.com/{weekly.REPO}', '', '']) as cmd:
            weekly.synchronize()
            self.assertEqual(cmd.call_count, 5)

    def test_sync_rejects_wrong_remote_and_branch(self):
        for responses in (['other'], ['main', '', 'https://example.com/unknown']):
            with patch.object(weekly, 'command', side_effect=responses) as cmd:
                with self.assertRaises(ValueError):
                    weekly.synchronize()
                self.assertEqual(cmd.call_count, len(responses))

    def test_merge_resume_already_merged_and_closed(self):
        merged = {**self.info, 'state': 'MERGED', 'mergedAt': '2026-12-20T00:00:00Z'}
        with patch.object(weekly, 'command', return_value=json.dumps(merged)) as cmd, \
             patch.object(weekly, 'synchronize') as sync:
            weekly.merge_article_pr(self.path)
            sync.assert_called_once()
            cmd.assert_called_once()
        self.path.write_text(json.dumps(self.record))
        with patch.object(weekly, 'command', return_value=json.dumps({**self.info, 'state': 'CLOSED'})):
            with self.assertRaises(ValueError):
                weekly.merge_article_pr(self.path)
        self.path.write_text(json.dumps({**self.record, 'branch': 'not-weekly'}))
        with patch.object(weekly, 'command') as cmd:
            weekly.merge_article_pr(self.path)
            cmd.assert_not_called()

    def test_scheduled_main_runs_pending_and_current_release(self):
        base = Path(self.temp.name)
        history = base / 'knowledge/local/releases'
        history.mkdir(parents=True)
        today = history / f'{weekly.datetime.now(weekly.JST).date().isoformat()}.json'
        today.write_text('{}')
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'synchronize'), \
             patch.object(weekly, 'merge_article_pr') as merge, patch.object(weekly.subprocess, 'run') as run, \
             patch.object(sys, 'argv', ['scheduled', '--vault', str(base)]):
            self.assertEqual(weekly.main(), 0)
            self.assertEqual(merge.call_count, 2)
            self.assertIn('weekly', run.call_args.args[0])
        today.unlink()
        with patch.object(weekly, 'ROOT', base), patch.object(weekly, 'synchronize'), \
             patch.object(weekly, 'merge_article_pr') as merge, patch.object(weekly.subprocess, 'run'), \
             patch.object(sys, 'argv', ['scheduled', '--vault', str(base)]):
            self.assertEqual(weekly.main(), 0)
            merge.assert_not_called()
        with patch.object(weekly, 'synchronize', side_effect=ValueError('not clean')), \
             patch.object(sys, 'argv', ['scheduled', '--vault', str(base)]):
            self.assertEqual(weekly.main(), 1)

    def test_command_returns_stripped_output(self):
        with patch.object(weekly.subprocess, 'check_output', return_value=' ok\n') as command:
            self.assertEqual(weekly.command('example'), 'ok')
            self.assertEqual(command.call_args.kwargs['cwd'], weekly.ROOT)

if __name__ == '__main__':
    unittest.main()
