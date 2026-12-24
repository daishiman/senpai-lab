import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('install_search_cycle',Path(__file__).with_name('install-search-cycle.py'))
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class InstallerTest(unittest.TestCase):
    def test_rounds_evening_and_retry_jobs_preserve_settings(self):
        with TemporaryDirectory() as temp:
            private=Path(temp)
            config=private/mod.CONFIG
            config.write_text('{"preserve":"yes"}')
            with patch.object(mod,'PRIVATE',private),patch.object(mod,'publication_root',return_value=private/'daily-site'),patch.object(mod.install,'register') as register,patch.object(sys,'argv',['install-search-cycle','--subscription-only']):
                mod.main()
            self.assertEqual([call.args[0] for call in register.call_args_list],['jp.senpai-lab.search-round','jp.senpai-lab.search-improve','jp.senpai-lab.search-retry'])
            for call in register.call_args_list:
                self.assertIn(str(mod.ROOT/'tools/publishing/run-search-slot.py'),call.args[1])
            # 再試行は定点と重ならない毎時30分。夜の実行だけが旧版の公開用コピーへの対応を持つ。
            self.assertEqual(register.call_args_list[2].args[2],[{'Hour':hour,'Minute':30} for hour in range(7,21)])
            self.assertNotIn('--evening',register.call_args_list[2].args[1])
            self.assertEqual(register.call_args_list[0].args[1][:2], ['/usr/bin/caffeinate','-i'])
            self.assertEqual(register.call_args_list[0].args[2],[{'Hour':7,'Minute':0},{'Hour':13,'Minute':0},{'Hour':19,'Minute':0}])
            self.assertEqual(register.call_args_list[1].args[2],{'Hour':21,'Minute':30})
            self.assertEqual(register.call_args_list[1].args[1][-1], '--evening')
            self.assertEqual(register.call_args_list[1].kwargs['workdir'],private/'daily-site')
            self.assertTrue(json.loads(config.read_text())['subscription_only'])
            self.assertEqual(json.loads(config.read_text())['preserve'],'yes')
            config.unlink()
            with patch.object(mod,'PRIVATE',private),patch.object(mod,'publication_root',return_value=private/'daily-site'),patch.object(mod.install,'register'),patch.object(sys,'argv',['install-search-cycle','--subscription-only']):
                mod.main()
            self.assertTrue(json.loads(config.read_text())['enabled'])

    def test_publication_root_creates_shared_history_and_refuses_wrong_copy(self):
        with TemporaryDirectory() as temp:
            base=Path(temp);source=base/'root';source.mkdir(); target=base/'daily'
            with patch.object(mod,'ROOT',source), self.assertRaises(ValueError):
                mod.publication_root(source)
            def clone(*args,**kwargs):
                target.mkdir();(target/'.git').mkdir(); file=target/'tools/publishing/run-weekly-scheduled.py';file.parent.mkdir(parents=True);file.touch()
            with patch.object(mod,'ROOT',source),patch.object(mod.subprocess,'run',side_effect=clone) as git:
                self.assertEqual(mod.publication_root(target),target.resolve());git.assert_called_once()
                self.assertEqual((target/'knowledge/local').resolve(),(source/'knowledge/local').resolve())
                self.assertEqual(mod.publication_root(target),target.resolve())
                (target/'knowledge/local').unlink();(target/'knowledge/local').mkdir()
                with self.assertRaises(ValueError):mod.publication_root(target)

    def test_publication_shared_link_is_git_ignored(self):
        import subprocess
        with TemporaryDirectory() as temp:
            base = Path(temp)
            source = base / 'root'
            source.mkdir()
            target = base / 'daily'
            target.mkdir()
            def git(*args):
                return subprocess.check_output(['git', *args], cwd=target, text=True).strip()
            git('init', '-b', 'main')
            git('config', 'user.name', 'Test')
            git('config', 'user.email', 'test@example.com')
            script = target / 'tools/publishing/run-weekly-scheduled.py'
            script.parent.mkdir(parents=True)
            script.touch()
            (target / '.gitignore').write_text('/knowledge/local/\n')
            git('add', '.')
            git('commit', '-m', 'Base')
            with patch.object(mod, 'ROOT', source):
                mod.publication_root(target)
                mod.publication_root(target)
            self.assertEqual(git('check-ignore', 'knowledge/local'), 'knowledge/local')
            self.assertEqual(git('status', '--porcelain'), '')
            self.assertEqual((target / '.git/info/exclude').read_text().splitlines().count('/knowledge/local'), 1)

    def test_script_entry_with_fake_launchctl(self):
        import runpy
        import subprocess
        import monitor_common
        with TemporaryDirectory() as temp:
            directory=Path(temp);private=directory/'private'; target=private/'daily-site'; target.mkdir(parents=True); (target/'.git').mkdir(); script=target/'tools/publishing/run-weekly-scheduled.py';script.parent.mkdir(parents=True);script.touch(); link=target/'knowledge/local';link.parent.mkdir();link.symlink_to(mod.ROOT/'knowledge/local',target_is_directory=True)
            with patch.object(monitor_common,'PRIVATE',private),patch('pathlib.Path.home',return_value=directory),                  patch.object(sys,'argv',['install-search-cycle','--subscription-only']),                  patch('subprocess.run',return_value=subprocess.CompletedProcess([],1)) as launch:
                # launchctl print may fail for a new job; lint and bootstrap succeed.
                launch.side_effect=[subprocess.CompletedProcess([],1),subprocess.CompletedProcess([],0),subprocess.CompletedProcess([],0)]*3
                runpy.run_path(str(Path(__file__).with_name('install-search-cycle.py')),run_name='__main__')
            for name in ('round','improve','retry'):
                self.assertTrue((directory/f'Library/LaunchAgents/jp.senpai-lab.search-{name}.plist').exists())

if __name__=='__main__':
    unittest.main()
