"""非公開SQLite履歴のスキーマ・冪等性・原本保護を検証する。"""

import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import analytics_history
import knowledge


class AnalyticsHistoryTest(unittest.TestCase):
    def test_daily_and_analysis_rows_upsert_idempotently_with_private_modes(self):
        with TemporaryDirectory() as folder:
            history = Path(folder) / 'knowledge' / 'local'
            analytics_history.upsert_daily(history, '2026-12-18', 'https://example.com', 'ga4', {'sessions': 5})
            analytics_history.upsert_daily(history, '2026-12-18', 'https://example.com', 'ga4', {'sessions': 7})
            analytics_history.upsert_analysis(history, '2026-12-18', 'https://example.com', 'period', {'sessions': 7})
            analytics_history.upsert_analysis(history, '2026-12-18', 'https://example.com', 'insights', {'trend': []})
            self.assertEqual(history.stat().st_mode & 0o777, 0o700)
            database = history / 'analytics-history.sqlite3'
            self.assertEqual(database.stat().st_mode & 0o777, 0o600)
            with sqlite3.connect(database) as connection:
                self.assertEqual(connection.execute('SELECT count(*) FROM daily_aggregates').fetchone()[0], 1)
                self.assertEqual(json.loads(connection.execute('SELECT payload_json FROM daily_aggregates').fetchone()[0]),
                                 {'sessions': 7})
                self.assertEqual(connection.execute('SELECT count(*) FROM analyses').fetchone()[0], 2)

    def test_monitor_ingest_records_status_projection_without_replacing_json_original(self):
        with TemporaryDirectory() as folder:
            history = Path(folder) / 'knowledge' / 'local'
            history.mkdir(parents=True)
            original = history / 'collection' / '2026-12-19.json'
            original.parent.mkdir()
            payload = {'date': '2026-12-19', 'status': 'complete', 'detail': '集計完了', 'exit_code': 0,
                       'configured': ['GA4'], 'credential': 'do not store'}
            original.write_text(json.dumps(payload, ensure_ascii=False))
            summary = analytics_history.summary(history)
            self.assertEqual(summary['schema_version'], analytics_history.SCHEMA_VERSION)
            self.assertEqual(summary['d1_status'], 'not_configured')
            self.assertEqual(summary['d1_binding'], 'ANALYTICS_HISTORY_DB')
            self.assertEqual(json.loads(original.read_text()), payload)
            with sqlite3.connect(history / 'analytics-history.sqlite3') as connection:
                row = connection.execute('SELECT payload_json FROM monitor_snapshots').fetchone()
                stored = json.loads(row[0])
            self.assertEqual(stored['detail'], '集計完了')
            self.assertNotIn('credential', stored)
            analytics_history.summary(history)
            with sqlite3.connect(history / 'analytics-history.sqlite3') as connection:
                self.assertEqual(connection.execute('SELECT count(*) FROM monitor_snapshots').fetchone()[0], 1)

    def test_knowledge_save_writes_monitor_json_and_sqlite_snapshot(self):
        with TemporaryDirectory() as folder:
            history = Path(folder) / 'local'
            with patch.object(knowledge, 'HISTORY', history):
                path = history / 'improvements' / '2026-12-19' / 'status.json'
                knowledge.save(path, {'status': 'updated', 'path': '/services/', 'detail': '完了'})
            self.assertTrue(path.is_file())
            with sqlite3.connect(history / 'analytics-history.sqlite3') as connection:
                row = connection.execute('SELECT kind, record_key, payload_json FROM monitor_snapshots').fetchone()
            self.assertEqual(row[:2], ('improvements', 'improvements/2026-12-19/status.json'))
            self.assertEqual(json.loads(row[2])['status'], 'updated')

    def test_search_visibility_summary_is_idempotent_and_excludes_page_details(self):
        with TemporaryDirectory() as folder:
            history = Path(folder) / 'local'
            path = history / 'search-visibility' / '2026-12-19.json'
            path.parent.mkdir(parents=True)
            payload = {'date': '2026-12-19', 'origin': 'https://example.com', 'status': 'warning',
                       'detail': 'Google登録0/24', 'indexed_count': 0, 'total': 24, 'sitemap_registered': False,
                       'checks': [{'url': 'https://example.com/', 'google_canonical': None}]}
            path.write_text(json.dumps(payload, ensure_ascii=False))
            self.assertTrue(analytics_history.record_file(history, path, payload))
            self.assertEqual(analytics_history.summary(history)['monitor_rows'], 1)
            self.assertEqual(analytics_history.summary(history)['monitor_rows'], 1)
            with sqlite3.connect(history / 'analytics-history.sqlite3') as connection:
                kind, key, stored = connection.execute('SELECT kind, record_key, payload_json FROM monitor_snapshots').fetchone()
            self.assertEqual((kind, key), ('search-visibility', 'search-visibility/2026-12-19.json'))
            self.assertEqual(json.loads(stored), {name: value for name, value in payload.items() if name != 'checks'})
            self.assertEqual(json.loads(path.read_text()), payload)

    def test_d1_schema_matches_local_history_tables_without_configuring_a_binding(self):
        schema = analytics_history.HISTORY_SCHEMA.read_text(encoding='utf-8')
        with sqlite3.connect(':memory:') as connection:
            connection.executescript(schema)
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({'daily_aggregates', 'analyses', 'monitor_snapshots'} <= tables)
        self.assertEqual(analytics_history.D1_BINDING, 'ANALYTICS_HISTORY_DB')

    def test_first_summary_backfills_saved_daily_analysis_and_insight_json_idempotently(self):
        with TemporaryDirectory() as folder:
            history = Path(folder) / 'local'
            day = history / 'daily' / '2026-12-19'
            day.mkdir(parents=True)
            ga = {'date': '2026-12-19', 'origin': 'https://example.com', 'totals': [], 'limited': []}
            search = {'date': '2026-12-19', 'origin': 'https://example.com', 'limited': False, 'rows': {}}
            original = day / 'ga4.json'
            original.write_text(json.dumps(ga))
            (day / 'overall.json').write_text(json.dumps(search))
            for category in ('analysis', 'insights'):
                target = history / category / '2026-12-19.json'
                target.parent.mkdir(parents=True)
                target.write_text(json.dumps({'end': '2026-12-19', 'origin': 'https://example.com', 'result': category}))
            first = analytics_history.summary(history)
            second = analytics_history.summary(history)
            self.assertEqual(first['daily_rows'], 2)
            self.assertEqual(first['analysis_rows'], 2)
            self.assertEqual(second['daily_rows'], 2)
            self.assertEqual(second['analysis_rows'], 2)
            self.assertEqual(json.loads(original.read_text()), ga)
            with sqlite3.connect(history / 'analytics-history.sqlite3') as connection:
                self.assertEqual(connection.execute('SELECT count(*) FROM daily_aggregates').fetchone()[0], 2)
                self.assertEqual(connection.execute('SELECT count(*) FROM analyses').fetchone()[0], 2)


if __name__ == '__main__':
    unittest.main()
