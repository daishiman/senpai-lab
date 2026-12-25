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
    def install(self, private, copy):
        with patch.object(mod,'PRIVATE',private),patch.object(mod.install,'publication_root',return_value=copy) as root,patch.object(mod.install,'register') as register, \
                patch.object(mod.install,'unregister') as unregister,patch.object(sys,'argv',['install-search-cycle','--subscription-only','--publication-repo',str(copy)]):
            mod.main()
        root.assert_called_once_with(copy)
        return register.call_args_list,[call.args[0] for call in unregister.call_args_list]

    def test_rounds_and_retries_run_from_the_copy_and_preserve_settings(self):
        with TemporaryDirectory() as temp:
            private=Path(temp);copy=private/'daily-site'
            config=private/mod.CONFIG
            config.write_text('{"preserve":"yes"}')
            jobs,removed=self.install(private,copy)
            self.assertEqual([call.args[0] for call in jobs],['jp.senpai-lab.search-round','jp.senpai-lab.search-retry'])
            # どちらも専用コピーの同じ処理を呼ぶ。このフォルダのブランチには影響されない。
            for call in jobs:
                self.assertEqual(call.args[1],['/usr/bin/caffeinate','-i',sys.executable,str(copy/'tools/publishing/run-search-slot.py')])
                self.assertEqual(call.kwargs['workdir'],copy)
            self.assertEqual(jobs[0].args[2],[{'Hour':7,'Minute':0},{'Hour':13,'Minute':0},{'Hour':19,'Minute':0}])
            # 再試行は定点と重ならない毎時30分。21時30分も同じ登録に含む。
            self.assertEqual(jobs[1].args[2],[{'Hour':hour,'Minute':30} for hour in range(7,22)])
            self.assertEqual(removed,['jp.senpai-lab.search-improve'])
            self.assertTrue(json.loads(config.read_text())['subscription_only'])
            self.assertEqual(json.loads(config.read_text())['preserve'],'yes')
            config.unlink()
            self.install(private,copy)
            self.assertTrue(json.loads(config.read_text())['enabled'])

    def test_script_entry_with_fake_launchctl(self):
        import runpy
        import subprocess
        import monitor_common
        entries=mod.install.ENTRIES
        with TemporaryDirectory() as temp:
            home=Path(temp).resolve();private=home/'private';target=private/'daily-site'
            (target/'.git/info').mkdir(parents=True)
            for name in entries:
                (target/name).parent.mkdir(parents=True,exist_ok=True)
                (target/name).write_bytes((mod.ROOT/name).read_bytes())
            link=target/'knowledge/local';link.parent.mkdir();link.symlink_to(mod.ROOT/'knowledge/local',target_is_directory=True)
            old=home/'Library/LaunchAgents/jp.senpai-lab.search-improve.plist'
            old.parent.mkdir(parents=True);old.touch()
            def command(args,**kwargs):
                return subprocess.CompletedProcess(args,int(args[1]=='print'),'main\n' if 'branch' in args else '')
            with patch.object(monitor_common,'PRIVATE',private),patch('pathlib.Path.home',return_value=home), \
                    patch.object(sys,'argv',['install-search-cycle','--subscription-only']),patch('subprocess.run',side_effect=command) as run:
                runpy.run_path(str(Path(__file__).with_name('install-search-cycle.py')),run_name='__main__')
            self.assertEqual(sorted(path.name for path in old.parent.iterdir()),['jp.senpai-lab.search-retry.plist','jp.senpai-lab.search-round.plist'])
            self.assertIn(['git','merge','--ff-only','origin/main'],[call.args[0] for call in run.call_args_list])

if __name__=='__main__':
    unittest.main()
