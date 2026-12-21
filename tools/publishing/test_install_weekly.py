import importlib.util
import json
from pathlib import Path
import plistlib
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location('install_weekly', Path(__file__).with_name('install-weekly.py'))
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)


class InstallWeeklyTest(unittest.TestCase):
    def test_register_does_not_remove_missing_job(self):
        with TemporaryDirectory() as tmp, patch('pathlib.Path.home', return_value=Path(tmp)), \
             patch('subprocess.run', side_effect=[subprocess.CompletedProcess([], 1), subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 0)]) as commands:
            install.register('test.analytics', ['fixture'], {'Hour': 10}, Path(tmp) / 'log')
            self.assertFalse(any('bootout' in call.args[0] for call in commands.call_args_list))
            self.assertTrue(any('bootstrap' in call.args[0] for call in commands.call_args_list))

    def test_registers_daily_and_weekly_jobs_and_preserves_config(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            private = home / '.senpai-lab'
            python = private / 'analytics-venv/bin/python3'
            python.parent.mkdir(parents=True)
            python.touch()
            config = private / 'weekly-readings.json'
            config.write_text(json.dumps({'other_setting': 'preserved'}))
            with patch.object(install, 'PRIVATE', private), patch('pathlib.Path.home', return_value=home), \
                 patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0)) as commands, \
                 patch.object(sys, 'argv', ['install', '--vault', tmp, '--enable-ai']):
                install.main()
            settings = json.loads(config.read_text())
            self.assertEqual(settings['other_setting'], 'preserved')
            self.assertTrue(settings['ai_enabled'])
            for label, hour, minute in (('jp.senpai-lab.analytics', 10, 30), ('jp.senpai-lab.weekly-readings', 8, 0)):
                path = home / 'Library/LaunchAgents' / f'{label}.plist'
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                plist = plistlib.loads(path.read_bytes())
                self.assertEqual(plist['StartCalendarInterval']['Hour'], hour)
                self.assertEqual(plist['StartCalendarInterval']['Minute'], minute)
                self.assertNotIn('Weekday', plist['StartCalendarInterval'])
                self.assertEqual(plist['EnvironmentVariables']['PATH'].split(':')[:4], [str(home / '.grok/bin'), str(home / '.local/bin'), '/usr/local/bin', str(home / '.volta/bin')])
            self.assertEqual(sum('bootout' in call.args[0] for call in commands.call_args_list), 2)

    def test_dedicated_weekly_repository_registers_without_immediate_ai_run(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            private = home / '.senpai-lab'
            python = private / 'analytics-venv/bin/python3'
            python.parent.mkdir(parents=True)
            python.touch()
            repo = home / 'runtime'
            entry = repo / 'tools/publishing/run-weekly-scheduled.py'
            entry.parent.mkdir(parents=True)
            (repo / '.git').mkdir()
            entry.touch()
            with patch.object(install, 'PRIVATE', private), patch.object(install, 'register') as register, \
                 patch.object(sys, 'argv', ['install', '--vault', tmp, '--weekly-repo', str(repo)]):
                install.main()
                self.assertEqual(register.call_args_list[0].args[1][1], str(entry.resolve()))
                self.assertEqual(register.call_args_list[0].kwargs['workdir'], repo.resolve())
                self.assertFalse(register.call_args_list[0].kwargs['at_load'])
            entry.unlink()
            with patch.object(install, 'PRIVATE', private), patch.object(install, 'register') as register, \
                 patch.object(sys, 'argv', ['install', '--vault', tmp, '--weekly-repo', str(repo)]):
                with self.assertRaises(SystemExit):
                    install.main()
                register.assert_not_called()

    def test_rejects_public_vault_and_missing_analytics_environment(self):
        with patch.object(sys, 'argv', ['install', '--vault', str(install.ROOT)]), self.assertRaises(SystemExit):
            install.main()
        with TemporaryDirectory() as tmp, patch.object(install, 'PRIVATE', Path(tmp) / 'private'), \
             patch.object(install, 'register') as register, \
             patch.object(sys, 'argv', ['install', '--vault', tmp, '--disable-ai']):
            with self.assertRaises(SystemExit):
                install.main()
            self.assertEqual(register.call_count, 1)


if __name__ == '__main__':
    unittest.main()
