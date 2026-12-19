"""問い合わせ定期処理の設定・状態・更新時刻を合成データで確認する。"""

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import monitor


class ContactHealthTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.private = Path(temporary.name)
        self.now = datetime.now(monitor.JST)
        self.config = self.private / monitor.CONTACT_CONFIG_NAME
        self.heartbeat = self.private / 'contact-gmail-heartbeat.json'
        private = patch.object(monitor, 'PRIVATE', self.private)
        self.addCleanup(private.stop)
        private.start()
        launch = patch.object(monitor, 'launch_job', return_value=('not running', 0))
        self.addCleanup(launch.stop)
        self.launch = launch.start()

    def check(self, expected, mode='gmail', now=None):
        status = monitor.contact_job_check(mode, now or self.now)
        self.assertEqual(status.status, expected, status.detail)
        self.assertEqual(status.key, f'contact-{mode}')

    def test_configuration_and_registration(self):
        self.check('pending')
        self.config.write_text('[]')
        self.check('fail')
        self.config.write_text('{}')
        self.check('pending')
        self.config.write_text('{"codex_enabled":true}')
        self.check('fail', mode='codex')
        self.config.write_text('{"gmail_enabled":true}')
        self.launch.return_value = (None, None)
        self.check('fail')
        self.launch.return_value = ('not running', 2)
        self.check('pending')
        self.launch.return_value = ('not running', 0)
        self.check('pending')
        past = (self.now - timedelta(minutes=12)).timestamp()
        os.utime(self.config, (past, past))
        self.check('fail')

    def test_last_execution_and_freshness(self):
        self.config.write_text('{"gmail_enabled":true}')
        config_version = self.config.stat().st_mtime_ns
        for value, expected in (({'checked_at': self.now.isoformat(), 'exit_code': 0}, 'ok'),
                                ({'checked_at': self.now.isoformat(), 'exit_code': 1}, 'fail'),
                                ({'checked_at': 'invalid'}, 'fail'),
                                ({'checked_at': (self.now + timedelta(minutes=2)).isoformat(), 'exit_code': 0}, 'fail')):
            self.heartbeat.write_text(json.dumps({**value, 'config_version': config_version}))
            self.check(expected)
        self.heartbeat.write_text(json.dumps({'checked_at': self.now.isoformat(), 'exit_code': 0, 'config_version': config_version}))
        self.check('fail', now=self.now + timedelta(minutes=11))
        self.launch.return_value = ('not running', 2)
        self.check('fail')
        self.launch.return_value = ('running', 1)
        self.check('running')
        self.launch.return_value = ('not running', 0)
        # 古い設定で成功していても、現行設定の成功には相当しない。
        new_time = self.now.timestamp() + 1
        os.utime(self.config, (new_time, new_time))
        self.check('pending', now=self.now + timedelta(seconds=2))
        self.check('fail', now=self.now + timedelta(minutes=12))
