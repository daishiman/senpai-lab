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
    def test_two_jobs_three_rounds_one_improvement_and_preserve_settings(self):
        with TemporaryDirectory() as temp:
            private=Path(temp)
            config=private/mod.CONFIG
            config.write_text('{"preserve":"yes"}')
            with patch.object(mod,'PRIVATE',private),patch.object(mod.install,'register') as register,patch.object(sys,'argv',['install-search-cycle','--subscription-only']):
                mod.main()
            self.assertEqual(register.call_count,2)
            self.assertEqual(register.call_args_list[0].args[1][:2], ['/usr/bin/caffeinate','-i'])
            self.assertEqual(register.call_args_list[0].args[2],[{'Hour':7,'Minute':0},{'Hour':13,'Minute':0},{'Hour':19,'Minute':0}])
            self.assertEqual(register.call_args_list[1].args[2],{'Hour':21,'Minute':30})
            self.assertTrue(json.loads(config.read_text())['subscription_only'])
            self.assertEqual(json.loads(config.read_text())['preserve'],'yes')
            config.unlink()
            with patch.object(mod,'PRIVATE',private),patch.object(mod.install,'register'),patch.object(sys,'argv',['install-search-cycle','--subscription-only']):
                mod.main()
            self.assertTrue(json.loads(config.read_text())['enabled'])

    def test_script_entry_with_fake_launchctl(self):
        import runpy
        import subprocess
        import monitor_common
        with TemporaryDirectory() as temp:
            directory=Path(temp);private=directory/'private'
            with patch.object(monitor_common,'PRIVATE',private),patch('pathlib.Path.home',return_value=directory),                  patch.object(sys,'argv',['install-search-cycle','--subscription-only']),                  patch('subprocess.run',return_value=subprocess.CompletedProcess([],1)) as launch:
                # launchctl print may fail for a new job; lint and bootstrap succeed.
                launch.side_effect=[subprocess.CompletedProcess([],1),subprocess.CompletedProcess([],0),subprocess.CompletedProcess([],0)]*2
                runpy.run_path(str(Path(__file__).with_name('install-search-cycle.py')),run_name='__main__')
            self.assertTrue((directory/'Library/LaunchAgents/jp.senpai-lab.search-round.plist').exists())

if __name__=='__main__':
    unittest.main()
