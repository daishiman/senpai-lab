from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
import sys
import unittest
from history_view import monitor_timeline
from monitor import archive_monitor_report


class MonitorHistoryTest(unittest.TestCase):
    def test_unconfigured(self):
        with TemporaryDirectory() as folder:
            self.assertEqual(monitor_timeline(Path(folder))['status'], 'not_configured')

    def test_archives_and_updates_same_run_then_summarizes(self):
        with TemporaryDirectory() as folder:
            history = Path(folder)
            report = {'checked_at': '2026-12-19T10:00:00+09:00', 'checks': [{'key':'test','label':'動作','status':'fail','detail':'点検失敗'}], 'repair':'再実行なし','review':'記録'}
            path = archive_monitor_report(report, history)
            self.assertTrue(path.is_file())
            report['checks'][0]['status'] = 'warning'
            self.assertEqual(archive_monitor_report(report, history), path)
            report['checked_at'] = '2026-12-19T10:30:00+09:00'
            report['checks'][0]['status'] = 'ok'
            archive_monitor_report(report, history)
            report['checked_at'] = '2026-12-20T10:30:00+09:00'
            report['checks'][0]['status'] = 'fail'
            archive_monitor_report(report, history)
            result = monitor_timeline(history)
            self.assertEqual(result['status'], 'ready')
            self.assertEqual(result['days'][0]['runs'], 2)
            self.assertEqual(result['days'][0]['warning_runs'], 1)
            self.assertEqual(result['days'][1]['failed_runs'], 1)
            self.assertEqual(result['latest']['checks'][0]['status'], 'fail')
            with sqlite3.connect(history/'analytics-history.sqlite3') as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM monitor_snapshots WHERE kind='monitor'").fetchone()[0],3)

    def test_invalid_db_is_unavailable(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'analytics-history.sqlite3'
            path.write_text('not a database')
            self.assertEqual(monitor_timeline(path.parent)['status'],'unavailable')

    def test_skips_invalid_records_and_uses_latest_timestamp(self):
        with TemporaryDirectory() as folder:
            history = Path(folder)
            report = {'checked_at': '2026-12-19T10:00:00+09:00', 'checks': []}
            archive_monitor_report(report, history)
            with sqlite3.connect(history/'analytics-history.sqlite3') as connection:
                records = [
                    ('z1', {'date': '2026-12-19T09:00:00+09:00', 'checks': [None, {'status': 'pending'}]}),
                    ('z2', {'date': '2026-12-20T10:00:00+09:00', 'checks': None}),
                    ('z3', {'date': 'invalid', 'checks': []}),
                ]
                for key, record in records:
                    connection.execute('INSERT INTO monitor_snapshots (kind, record_key, payload_json, updated_at) VALUES (?, ?, ?, ?)', ('monitor', key, json.dumps(record), report['checked_at']))
            result = monitor_timeline(history)
            self.assertEqual(result['latest']['checked_at'], report['checked_at'])
            self.assertEqual(len(result['days']), 1)
            self.assertEqual(result['days'][0]['runs'], 2)
            self.assertEqual(result['days'][0]['pending_runs'], 1)
