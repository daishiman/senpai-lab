import importlib.util
import json
from pathlib import Path
import plistlib
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location('install_monitor', Path(__file__).with_name('install-local.py'))
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)


class InstallMonitorTest(unittest.TestCase):
    def test_registers_and_replaces_jobs_without_losing_settings(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            private = home / '.senpai-lab'
            private.mkdir()
            config = private / 'monitoring.json'
            config.write_text(json.dumps({'ai_enabled': True, 'auto_reload_off_confirmed': True}))
            with patch.object(install, 'PRIVATE', private), patch('pathlib.Path.home', return_value=home), \
                 patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0)) as commands, \
                 patch.object(sys, 'argv', ['install', '--origin', 'https://example.com', '--repo', 'owner/repo',
                                            '--knowledge-dir', tmp, '--disable-ai']):
                install.main()
            settings = json.loads(config.read_text())
            self.assertFalse(settings['ai_enabled'])
            self.assertEqual(settings['knowledge_dir'], str(home.resolve()))
            for label, interval in ((install.LABEL, 1800), (install.WATCHDOG_LABEL, 900)):
                path = home / 'Library/LaunchAgents' / f'{label}.plist'
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                plist = plistlib.loads(path.read_bytes())
                self.assertEqual(plist['StartInterval'], interval)
                self.assertEqual(plist['Label'], label)
            self.assertEqual(sum('bootout' in call.args[0] for call in commands.call_args_list), 2)

    def test_new_registration_does_not_bootout_nonexistent_job(self):
        with TemporaryDirectory() as tmp, patch('pathlib.Path.home', return_value=Path(tmp)), \
             patch('subprocess.run', return_value=subprocess.CompletedProcess([], 1)) as commands:
            install.install_agent(install.LABEL, Path(tmp), [], 1800)
            self.assertFalse(any('bootout' in call.args[0] for call in commands.call_args_list))
            self.assertTrue(any('bootstrap' in call.args[0] for call in commands.call_args_list))

    def test_enable_ai_requires_explicit_flag_and_keeps_previous_directory(self):
        with TemporaryDirectory() as tmp:
            private = Path(tmp) / 'private'
            private.mkdir()
            config = private / 'monitoring.json'
            config.write_text(json.dumps({'knowledge_dir': tmp}))
            with patch.object(install, 'PRIVATE', private), patch.object(install, 'install_agent'), \
                 patch.object(sys, 'argv', ['install', '--origin', 'https://example.com', '--repo', 'owner/repo', '--enable-ai']):
                install.main()
            settings = json.loads(config.read_text())
            self.assertTrue(settings['ai_enabled'])
            self.assertEqual(settings['knowledge_dir'], tmp)
            with patch.object(install, 'PRIVATE', private), patch.object(install, 'install_agent'), \
                 patch.object(sys, 'argv', ['install', '--origin', 'https://example.com', '--repo', 'owner/repo']):
                install.main()
            self.assertTrue(json.loads(config.read_text())['ai_enabled'])


if __name__ == '__main__':
    unittest.main()
