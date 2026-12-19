from datetime import datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import unittest
from unittest.mock import patch

from monitor_common import JST
from watchdog import watchdog


class WatchdogRecoveryTest(unittest.TestCase):
    def test_running_job_gets_grace_then_alert_and_recovery(self):
        now = datetime(2026, 12, 19, 10, tzinfo=JST)
        with TemporaryDirectory() as tmp, patch('watchdog.notify') as notify, \
             patch('watchdog.launch_job', return_value=('running', 0)), patch('watchdog.subprocess.run') as launch:
            folder = Path(tmp)
            (folder / 'heartbeat.json').write_text('{"checked_at": "invalid"}')
            self.assertEqual(watchdog(folder, now), 0)
            notify.assert_not_called()
            watchdog(folder, now + timedelta(minutes=15))
            notify.assert_called_once()
            launch.assert_not_called()
            watchdog(folder, now + timedelta(minutes=30))
            self.assertEqual(notify.call_count, 1)
            (folder / 'heartbeat.json').write_text(json.dumps({'checked_at': now.isoformat()}))
            watchdog(folder, now + timedelta(minutes=45))
            self.assertEqual(notify.call_count, 2)
            self.assertFalse(json.loads((folder / 'watchdog.json').read_text())['alerted'])

    def test_launch_query_or_restart_error_preserves_failure_record(self):
        now = datetime(2026, 12, 19, 10, tzinfo=JST)
        for job in (OSError('launchctl unavailable'), ('not running', 1)):
            with self.subTest(job=job), TemporaryDirectory() as tmp, patch('watchdog.notify'), \
                 patch('watchdog.subprocess.run', side_effect=subprocess.TimeoutExpired('launchctl', 10)), \
                 patch('watchdog.launch_job', side_effect=job if isinstance(job, Exception) else None, return_value=job):
                self.assertEqual(watchdog(Path(tmp), now), 0)
                self.assertTrue(json.loads((Path(tmp) / 'watchdog.json').read_text())['alerted'])


if __name__ == '__main__':
    unittest.main()
