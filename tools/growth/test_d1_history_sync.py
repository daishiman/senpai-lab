import io
import fcntl
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from analytics_history import HISTORY_SCHEMA, upsert_daily, upsert_analysis, upsert_monitor
from d1_history_sync import main, sync_history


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

    def run_sync(self, database=None, **kwargs):
        sync_history(self.history, 'a' * 32, database or self.database, 'fake-token', self.remote, **kwargs)

    def test_syncs_three_types_then_replays_boundary_safely(self):
        self.run_sync()
        self.assertEqual(self.remote.call_count, 3)
        recorded = json.loads((self.history / 'd1-sync.json').read_text())
        self.assertEqual(recorded['database_id'], self.database)
        self.assertEqual(set(recorded['tables']), {'daily_aggregates', 'analyses', 'monitor_snapshots'})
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

    def test_restore_same_database_replays_local_rows_and_preserves_cloud_only_history(self):
        remote_db = self.remote_sqlite()
        with sqlite3.connect(self.history / 'analytics-history.sqlite3') as local:
            for table in ('daily_aggregates', 'analyses', 'monitor_snapshots'):
                local.execute(f'UPDATE {table} SET updated_at=?', ('2025-01-01T00:00:00+00:00',))
            # MacのDBにクラウド専用レコードがあっても、クラウド側専用の履歴は書き戻さない。
            local.execute('INSERT INTO monitor_snapshots VALUES (?,?,?,?)', ('cloudflare_health', 'cf-1', '{"status":"local"}', '2025-01-01T00:00:00+00:00'))
            local.execute('INSERT INTO monitor_snapshots VALUES (?,?,?,?)', ('deployment_restore', 'd-1', '{"status":"local"}', '2025-01-01T00:00:00+00:00'))
            local.execute('INSERT INTO monitor_snapshots VALUES (?,?,?,?)', ('cloudflare_official', 'obs-1', '{"status":"local"}', '2025-01-01T00:00:00+00:00'))
        remote_db.executemany('INSERT INTO monitor_snapshots VALUES (?,?,?,?)', [
            ('cloudflare_health', 'cf-1', '{"status":"cloud"}', '2025-01-01T00:00:00+00:00'),
            ('deployment_restore', 'd-1', '{"status":"cloud"}', '2025-01-01T00:00:00+00:00'),
            ('cloudflare_official', 'obs-1', '{"status":"cloud"}', '2025-01-01T00:00:00+00:00'),
        ])
        # 同じD1を過去の地点に復元した状態を模擬する。現在のチェックポイントは新しい。
        (self.history / 'd1-sync.json').write_text(json.dumps({'database_id': self.database, 'updated_at': '2026-01-01T00:00:00+00:00'}))
        self.run_sync()
        self.assertEqual(remote_db.execute('SELECT COUNT(*) FROM daily_aggregates').fetchone()[0], 0)
        self.run_sync(full=True)
        self.assertEqual(remote_db.execute('SELECT COUNT(*) FROM daily_aggregates').fetchone()[0], 1)
        self.assertEqual(remote_db.execute('SELECT COUNT(*) FROM analyses').fetchone()[0], 1)
        self.assertEqual(remote_db.execute('SELECT COUNT(*) FROM monitor_snapshots').fetchone()[0], 4)
        self.assertEqual(remote_db.execute("SELECT payload_json FROM monitor_snapshots WHERE kind='cloudflare_health'").fetchone()[0], '{"status":"cloud"}')
        self.assertEqual(remote_db.execute("SELECT payload_json FROM monitor_snapshots WHERE kind='deployment_restore'").fetchone()[0], '{"status":"cloud"}')
        self.assertEqual(remote_db.execute("SELECT payload_json FROM monitor_snapshots WHERE kind='cloudflare_official'").fetchone()[0], '{"status":"cloud"}')

    def remote_sqlite(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript(HISTORY_SCHEMA.read_text())

        def execute(request, **kwargs):
            result = self.response(request, **kwargs)
            with db:
                for row in json.loads(request.data)['batch']:
                    db.execute(row['sql'], row['params'])
            return result

        self.remote.side_effect = execute
        return db

    def test_table_specific_checkpoint_and_writes_during_network_request(self):
        remote_db = self.remote_sqlite()
        with sqlite3.connect(self.history / 'analytics-history.sqlite3') as local:
            local.execute('UPDATE daily_aggregates SET updated_at=?', ('2025-01-01T00:00:00+00:00',))
            local.execute('UPDATE analyses SET updated_at=?', ('2025-01-03T00:00:00+00:00',))
        execute = self.remote.side_effect

        def delayed_write(request, **kwargs):
            result = execute(request, **kwargs)
            if 'INSERT INTO analyses' in json.loads(request.data)['batch'][0]['sql']:
                with sqlite3.connect(self.history / 'analytics-history.sqlite3') as local:
                    local.execute('INSERT OR IGNORE INTO daily_aggregates VALUES (?,?,?,?,?)', ('2025-01-02', self.origin, 'ga4', '{"sessions":8}', '2025-01-02T00:00:00+00:00'))
            return result

        self.remote.side_effect = delayed_write
        self.run_sync()
        self.assertEqual(remote_db.execute('SELECT COUNT(*) FROM daily_aggregates').fetchone()[0], 1)
        checkpoint = json.loads((self.history / 'd1-sync.json').read_text())
        self.assertEqual(checkpoint['tables']['daily_aggregates'], '2025-01-01T00:00:00+00:00')
        self.assertEqual(checkpoint['tables']['analyses'], '2025-01-03T00:00:00+00:00')
        self.run_sync()
        self.assertEqual(remote_db.execute('SELECT COUNT(*) FROM daily_aggregates').fetchone()[0], 2)

    def test_full_sync_interruption_leaves_reset_checkpoint_for_regular_sync(self):
        self.run_sync()
        self.remote.side_effect = lambda *args, **kwargs: io.BytesIO(b'{"success":false}')
        with self.assertRaises(ValueError):
            self.run_sync(full=True)
        reset = json.loads((self.history / 'd1-sync.json').read_text())
        self.assertEqual(set(reset['tables'].values()), {''})
        self.remote.reset_mock()
        self.remote.side_effect = self.response
        self.run_sync()
        self.assertEqual(self.remote.call_count, 3)

    def test_batches_preserve_rows_with_same_timestamp(self):
        remote_db = self.remote_sqlite()
        with sqlite3.connect(self.history / 'analytics-history.sqlite3') as local:
            local.executemany('INSERT INTO daily_aggregates VALUES (?,?,?,?,?)', [
                (f'2025-01-{day:02d}', self.origin, 'ga4', '{"sessions":1}', '2025-01-01T00:00:00+00:00') for day in range(1, 30)
            ])
        self.run_sync()
        self.assertEqual(remote_db.execute('SELECT COUNT(*) FROM daily_aggregates').fetchone()[0], 30)

    def test_overlapping_sync_cannot_reset_checkpoint(self):
        self.run_sync()
        checkpoint = (self.history / 'd1-sync.json').read_text()
        with (self.history / 'd1-sync.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                self.run_sync(full=True)
        self.assertEqual((self.history / 'd1-sync.json').read_text(), checkpoint)

    def test_cli_requires_full_resync_and_nonpublic_config(self):
        root = self.history / 'repo'
        root.mkdir()
        token = self.history / 'token'
        token.write_text('fake-token')
        token.chmod(0o600)
        config = self.history / 'config.json'
        config.write_text(json.dumps({'origin': self.origin, 'account_id': 'a' * 32, 'namespace_id': 'b' * 32,
                                      'history_database_id': self.database, 'token_file': str(token)}))
        config.chmod(0o600)
        with patch('sys.argv', ['d1_history_sync.py', '--full-resync', '--config', str(config), '--repo-root', str(root)]), patch('d1_history_sync.sync_history') as sync:
            self.assertEqual(main(), 0)
            self.assertTrue(sync.call_args.kwargs['full'])
            sync.reset_mock()
            config.chmod(0o644)
            self.assertEqual(main(), 1)
            sync.assert_not_called()
        with patch('sys.argv', ['d1_history_sync.py']), self.assertRaises(SystemExit):
            main()
