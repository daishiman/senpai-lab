import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock

from analytics_history import upsert_daily, upsert_analysis, upsert_monitor
from d1_history_sync import sync_history


class D1HistoryTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.history = Path(self.temp.name)
        self.database = '12345678-1234-1234-1234-123456789012'
        self.origin = 'https://senpai-lab.com'
        upsert_daily(self.history, '2026-12-19', self.origin, 'ga4', {'sessions': 3})
        upsert_analysis(self.history, '2026-12-19', self.origin, 'period', {'origin': self.origin})
        upsert_monitor(self.history, 'monitor', 'monitor/record.json', {'status': 'ok'})
        self.remote = MagicMock(side_effect=self.response)

    def response(self, request, **kwargs):
        body = json.loads(request.data)['batch']
        self.assertEqual(request.get_header('Authorization'), 'Bearer fake-token')
        self.assertIn(self.database, request.full_url)
        self.assertTrue(all('ON CONFLICT' in row['sql'] for row in body))
        return io.BytesIO(json.dumps({'success': True, 'result': [{'success': True} for _ in body]}).encode())

    def run_sync(self, database=None):
        sync_history(self.history, 'a' * 32, database or self.database, 'fake-token', self.remote)

    def test_syncs_three_types_then_replays_boundary_safely(self):
        self.run_sync()
        self.assertEqual(self.remote.call_count, 3)
        recorded = json.loads((self.history / 'd1-sync.json').read_text())
        self.assertEqual(recorded['database_id'], self.database)
        self.run_sync()
        self.assertEqual(self.remote.call_count, 6)
        (self.history / 'd1-sync.json').write_text(json.dumps({'database_id': self.database, 'updated_at': '2099-01-01T00:00:00+00:00'}))
        self.run_sync()
        self.assertEqual(self.remote.call_count, 6)

    def test_failure_does_not_advance_checkpoint(self):
        self.remote.side_effect = lambda *args, **kwargs: io.BytesIO(b'{"success":true,"result":[{"success":false}]}')
        with self.assertRaises(ValueError):
            self.run_sync()
        self.assertFalse((self.history / 'd1-sync.json').exists())
        self.remote.side_effect = self.response
        self.run_sync()
        self.assertTrue((self.history / 'd1-sync.json').is_file())

    def test_reject_invalid_id(self):
        with self.assertRaises(ValueError):
            self.run_sync('wrong')
        self.remote.assert_not_called()
