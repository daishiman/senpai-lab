import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('install_daily_review',Path(__file__).with_name('install-daily-review.py'))
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class InstallerTest(unittest.TestCase):
    def install(self, private, copy):
        with patch.object(mod,'PRIVATE',private),patch.object(mod.install,'publication_root',return_value=copy) as root,patch.object(mod.install,'register') as register, \
                patch.object(mod.install,'unregister') as unregister,patch.object(sys,'argv',['install-daily-review','--subscription-only','--publication-repo',str(copy)]):
            mod.main()
        root.assert_called_once_with(copy)
        return register.call_args_list,[call.args[0] for call in unregister.call_args_list]

    def test_one_daily_job_replaces_the_search_jobs_and_preserves_settings(self):
        with TemporaryDirectory() as temp:
            private=Path(temp);copy=private/'daily-site'
            config=private/mod.CONFIG
            config.write_text('{"preserve":"yes"}')
            jobs,removed=self.install(private,copy)
            self.assertEqual([call.args[0] for call in jobs],['jp.senpai-lab.daily-review'])
            # 専用コピーの処理を呼ぶ。このフォルダのブランチには影響されない。
            self.assertEqual(jobs[0].args[1],['/usr/bin/caffeinate','-i',sys.executable,str(copy/'tools/publishing/run-daily-review.py')])
            self.assertEqual(jobs[0].kwargs['workdir'],copy)
            # 集計が終わる10時30分より後の11時と、終わらなかった日の予備の時刻。
            self.assertEqual(jobs[0].args[2],[{'Hour':11,'Minute':0},*({'Hour':hour,'Minute':30} for hour in (12,15,18,21))])
            # 止めた自動検索のジョブは、登録し直しても残さない。
            self.assertEqual(removed,['jp.senpai-lab.search-round','jp.senpai-lab.search-retry','jp.senpai-lab.search-improve'])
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
            agents=home/'Library/LaunchAgents'
            agents.mkdir(parents=True)
            for name in ('search-round','search-retry','search-improve'):
                (agents/f'jp.senpai-lab.{name}.plist').touch()
            def command(args,**kwargs):
                return subprocess.CompletedProcess(args,int(args[1]=='print'),'main\n' if 'branch' in args else '')
            with patch.object(monitor_common,'PRIVATE',private),patch('pathlib.Path.home',return_value=home), \
                    patch.object(sys,'argv',['install-daily-review','--subscription-only']),patch('subprocess.run',side_effect=command) as run:
                runpy.run_path(str(Path(__file__).with_name('install-daily-review.py')),run_name='__main__')
            self.assertEqual([path.name for path in agents.iterdir()],['jp.senpai-lab.daily-review.plist'])
            self.assertIn(['git','merge','--ff-only','origin/main'],[call.args[0] for call in run.call_args_list])

if __name__=='__main__':
    unittest.main()
