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


def git(cwd, *args):
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class PublicationRootTest(unittest.TestCase):
    """定期ジョブを動かす専用コピー。GitHubの代わりに、手元のリポジトリを取得元にする。"""

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root, self.target = self.base / 'root', self.base / 'daily'
        self.root.mkdir()
        git(self.root, 'init', '-b', 'main')
        self.commit({**{name: 'v1' for name in install.ENTRIES}, '.gitignore': '/knowledge/local/\n'})
        for name, value in (('ROOT', self.root), ('PRIVATE', self.base / 'private')):
            patcher = patch.object(install, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def commit(self, files):
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        git(self.root, 'add', '.')
        git(self.root, '-c', 'user.name=Test', '-c', 'user.email=test@example.com', 'commit', '-m', 'Test')

    def prepare(self):
        actual = subprocess.run
        def local(command, **kwargs):
            return actual([str(self.root) if part.startswith('https://') else part for part in command], **kwargs)
        with patch.object(install.subprocess, 'run', side_effect=local):
            return install.publication_root(self.target)

    def test_copy_shares_the_history_and_stays_clean(self):
        self.assertEqual(self.prepare(), self.target)
        self.assertEqual((self.target / 'knowledge/local').resolve(), self.root / 'knowledge/local')
        self.prepare()
        self.assertEqual(git(self.target, 'status', '--porcelain'), '')
        self.assertEqual((self.target / '.git/info/exclude').read_text().splitlines().count('/knowledge/local'), 1)

    def test_copy_moves_to_the_latest_main_even_when_this_folder_is_on_another_branch(self):
        self.prepare()
        self.commit({install.ENTRIES[0]: 'v2'})
        git(self.root, 'switch', '-c', 'work')
        self.commit({'other.txt': '作業中'})
        self.prepare()
        self.assertEqual((self.target / install.ENTRIES[0]).read_text(), 'v2')
        self.assertFalse((self.target / 'other.txt').exists())

    def test_copy_made_before_a_start_file_was_added_still_moves_forward(self):
        git(self.root, 'rm', install.ENTRIES[0])
        self.commit({'other.txt': '起動ファイルを追加する前の版'})
        git(self.base, 'clone', str(self.root), str(self.target))
        self.commit({install.ENTRIES[0]: 'v2'})
        self.prepare()
        self.assertEqual((self.target / install.ENTRIES[0]).read_text(), 'v2')

    def test_start_file_missing_from_main_is_not_registered(self):
        git(self.root, 'rm', install.ENTRIES[0])
        self.commit({'other.txt': '起動ファイルを追加する前の版'})
        git(self.root, 'switch', '-c', 'work')
        self.commit({install.ENTRIES[0]: 'v2'})
        with self.assertRaisesRegex(ValueError, 'mainへ統合'):
            self.prepare()

    def test_unmerged_start_method_is_not_registered(self):
        git(self.root, 'switch', '-c', 'work')
        self.commit({install.ENTRIES[0]: 'v2'})
        with self.assertRaisesRegex(ValueError, 'mainへ統合'):
            self.prepare()

    def test_running_job_and_unfinished_publication_stop_the_registration(self):
        self.prepare()
        with install.acquire(install.PRIVATE), self.assertRaisesRegex(ValueError, '実行中'):
            self.prepare()
        (self.target / install.ENTRIES[0]).write_text('公開途中')
        with self.assertRaisesRegex(ValueError, '公開途中'):
            self.prepare()
        self.assertEqual((self.target / install.ENTRIES[0]).read_text(), '公開途中')

    def test_wrong_copies_are_refused(self):
        with self.assertRaises(ValueError):
            install.publication_root(self.root)
        self.prepare()
        (self.target / 'knowledge/local').unlink()
        (self.target / 'knowledge/local').mkdir()
        with self.assertRaisesRegex(ValueError, '共有先'):
            self.prepare()


class InstallWeeklyTest(unittest.TestCase):
    def test_register_does_not_remove_missing_job(self):
        with TemporaryDirectory() as tmp, patch('pathlib.Path.home', return_value=Path(tmp)), \
             patch('subprocess.run', side_effect=[subprocess.CompletedProcess([], 1), subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 0)]) as commands:
            install.register('test.analytics', ['fixture'], {'Hour': 10}, Path(tmp) / 'log')
            self.assertFalse(any('bootout' in call.args[0] for call in commands.call_args_list))
            self.assertTrue(any('bootstrap' in call.args[0] for call in commands.call_args_list))

    def test_unregister_removes_the_job_and_its_file(self):
        with TemporaryDirectory() as tmp, patch('pathlib.Path.home', return_value=Path(tmp)), \
             patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0)) as commands:
            agent = Path(tmp) / 'Library/LaunchAgents/test.old.plist'
            agent.parent.mkdir(parents=True)
            agent.touch()
            install.unregister('test.old')
            self.assertFalse(agent.exists())
            self.assertIn('bootout', commands.call_args.args[0])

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
                 patch.object(install, 'publication_root', return_value=home / 'daily') as copy, \
                 patch.object(sys, 'argv', ['install', '--vault', tmp, '--enable-ai', '--publication-repo', str(home / 'daily')]):
                install.main()
            copy.assert_called_once_with(home / 'daily')
            # 集計は、検索・評価・公開と同じ専用コピーから動かす。
            plist = plistlib.loads((home / 'Library/LaunchAgents/jp.senpai-lab.analytics.plist').read_bytes())
            self.assertEqual(plist['ProgramArguments'], [str(python), str(home / 'daily/plugins/senpai-lab-growth/scripts/run.py'), '--repo-root', str(home / 'daily'), 'collect'])
            self.assertEqual(plist['WorkingDirectory'], str(home / 'daily'))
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
                 patch.object(install, 'publication_root', return_value=repo), \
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
