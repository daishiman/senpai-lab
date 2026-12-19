"""非公開設定、定期実行と二重起動防止のテスト。"""

import json
from pathlib import Path
import plistlib
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock

import contact_integrations as integrations


class IntegrationsTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.private = Path(tmp.name) / 'private'
        self.agents = Path(tmp.name) / 'agents'

    def test_configure_keeps_secrets_and_requires_actual_confirmation(self):
        first = integrations.configure(self.private)
        self.assertFalse(first['codex_enabled'])
        self.assertFalse(first['gmail_enabled'])
        self.assertEqual(first['gmail_label_id'], 'Label_45')
        secret = Path(first['codex_worker_secret_file'])
        value = secret.read_text()
        self.assertGreater(len(value),32)
        self.assertEqual(secret.stat().st_mode & 0o777,0o600)
        with self.assertRaises(ValueError): integrations.configure(self.private,True)
        activated = integrations.configure(self.private,True,True)
        self.assertTrue(activated['gmail_enabled'])
        self.assertTrue(activated['codex_enabled'])
        self.assertTrue(activated['codex_auto_reload_off_confirmed'])
        self.assertEqual(secret.read_text(),value)
        disabled = integrations.configure(self.private,False)
        self.assertFalse(disabled['codex_enabled'])
        (self.private / integrations.CONFIG_NAME).write_text('[]')
        with self.assertRaises(ValueError): integrations.configure(self.private)

    def test_run_is_disabled_and_uses_each_worker_once(self):
        self.assertEqual(integrations.run_job('gmail',self.private),0)
        integrations.configure(self.private)
        self.assertEqual(integrations.run_job('codex',self.private),0)
        self.assertFalse((self.private / 'contact-codex-heartbeat.json').exists())
        integrations.configure(self.private,True,True)
        with patch('contact_codex.run',return_value=0) as codex, patch('gmail_inbound.run',return_value=1) as gmail:
            self.assertEqual(integrations.run_job('codex',self.private),0)
            self.assertEqual(integrations.run_job('gmail',self.private),1)
            codex.assert_called_once()
            gmail.assert_called_once()
        for mode, code in (('codex', 0), ('gmail', 1)):
            heartbeat = self.private / f'contact-{mode}-heartbeat.json'
            result = json.loads(heartbeat.read_text())
            self.assertEqual(result['exit_code'], code)
            self.assertEqual(result['config_version'], (self.private / integrations.CONFIG_NAME).stat().st_mtime_ns)
            self.assertEqual(heartbeat.stat().st_mode & 0o777, 0o600)
        heartbeat = self.private / 'contact-codex-heartbeat.json'
        previous = heartbeat.read_bytes()
        with patch.object(integrations.fcntl,'flock',side_effect=BlockingIOError),patch('contact_codex.run') as codex:
            self.assertEqual(integrations.run_job('codex',self.private),0)
            codex.assert_not_called()
        self.assertEqual(heartbeat.read_bytes(), previous)
        config = self.private / integrations.CONFIG_NAME
        settings = json.loads(config.read_text())
        config.write_text(json.dumps({**settings, 'codex_auto_reload_off_confirmed': False}))
        with patch('contact_codex.run') as codex:
            self.assertEqual(integrations.run_job('codex',self.private),1)
            codex.assert_not_called()
        config = self.private / integrations.CONFIG_NAME
        for malformed in ('[]','not json'):
            config.write_text(malformed)
            self.assertEqual(integrations.run_job('codex',self.private),1)

    def test_launchd_registrations_separate_and_private(self):
        integrations.configure(self.private)
        def launchctl(command,**kwargs):
            return subprocess.CompletedProcess(command,0)
        with patch.object(integrations.subprocess,'run',side_effect=launchctl) as run:
            integrations.register(self.private,self.agents)
            self.assertEqual(sum(call.args[0][1]=='bootout' for call in run.call_args_list),2)
        for mode,seconds in integrations.MODES.items():
            path = self.agents / f'jp.senpai-lab.contact-{mode}.plist'
            plist = plistlib.loads(path.read_bytes())
            self.assertEqual(plist['StartInterval'],seconds)
            self.assertEqual(plist['ProgramArguments'][-2:],['run',mode])
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
        with patch.object(integrations.subprocess,'run',side_effect=lambda cmd,**kw:subprocess.CompletedProcess(cmd,1 if cmd[1]=='print' else 0)) as run:
            integrations.register(self.private,self.agents)
            self.assertFalse(any(call.args[0][1]=='bootout' for call in run.call_args_list))

    def test_main_install_and_run(self):
        with patch.object(integrations,'run_job',return_value=1) as run:
            self.assertEqual(integrations.main(['run','gmail'],self.private),1)
            run.assert_called_once_with('gmail',self.private)
        with patch.object(integrations,'register') as register:
            self.assertEqual(integrations.main(['install','--auto-reload-off-confirmed'],self.private),0)
            self.assertEqual(integrations.main(['install','--activate'],self.private),0)
            self.assertEqual(integrations.main(['install','--deactivate'],self.private),0)
            self.assertEqual(register.call_count,3)
        with patch.object(integrations,'register',side_effect=OSError):
            self.assertEqual(integrations.main(['install'],self.private),1)
