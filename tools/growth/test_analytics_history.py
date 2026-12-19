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


    def test_recommendation_id_preserved_in_monitor_snapshot(self):
        """T17: recommendation_id が monitor_snapshots に保存される。"""
        with TemporaryDirectory() as folder:
            history = Path(folder) / 'local'
            payload = {'status': 'updated', 'path': '/services/', 'recommendation_id': 'ctr-abc12345'}
            analytics_history.upsert_monitor(history, 'improvements', 'improvements/2026-12-19/status.json', payload)
            with sqlite3.connect(history / 'analytics-history.sqlite3') as connection:
                row = connection.execute('SELECT payload_json FROM monitor_snapshots').fetchone()
                stored = json.loads(row[0])
            self.assertEqual(stored['recommendation_id'], 'ctr-abc12345')

    def test_summary_idempotent_with_same_day_rerun(self):
        """T17: 同日再実行でDB件数が変わらない。"""
        with TemporaryDirectory() as folder:
            history = Path(folder) / 'local'
            day = history / 'daily' / '2026-12-19'
            day.mkdir(parents=True)
            (day / 'ga4.json').write_text(json.dumps({'date': '2026-12-19', 'origin': 'https://example.com', 'totals': [], 'limited': []}))
            first = analytics_history.summary(history)
            second = analytics_history.summary(history)
            self.assertEqual(first['daily_rows'], second['daily_rows'])
            self.assertEqual(first['analysis_rows'], second['analysis_rows'])


class SavingAnalysisTest(unittest.TestCase):
    """T17: 分析の保存は1つのトランザクションで、当日分を含む件数を保証する。"""

    ORIGIN = 'https://example.com'

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.history = Path(folder.name) / 'local'
        day = self.history / 'daily' / '2026-12-19'
        day.mkdir(parents=True)
        (day / 'overall.json').write_text(json.dumps({'date': '2026-12-19', 'origin': self.ORIGIN, 'limited': False, 'rows': {}}))
        self.database = self.history / 'analytics-history.sqlite3'

    def stored(self):
        if not self.database.exists():
            return {'daily': 0, 'analyses': []}
        with sqlite3.connect(self.database) as connection:
            return {'daily': connection.execute('SELECT count(*) FROM daily_aggregates').fetchone()[0],
                    'analyses': connection.execute('SELECT end, kind, payload_json FROM analyses ORDER BY end, kind').fetchall()}

    def test_first_save_counts_today_before_registering_and_rerun_overwrites(self):
        with analytics_history.saving_analysis(self.history, '2026-12-19', self.ORIGIN, 'insights') as (counts, store):
            # 当日分はまだDBに無いが、これから登録する1行を件数に含める。
            self.assertEqual((counts['daily_rows'], counts['analysis_rows']), (1, 1))
            store({'result': '初回'})
        self.assertEqual(self.stored(), {'daily': 1, 'analyses': [('2026-12-19', 'insights', '{"result":"初回"}')]})
        with analytics_history.saving_analysis(self.history, '2026-12-19', self.ORIGIN, 'insights') as (counts, store):
            self.assertEqual(counts['analysis_rows'], 1)
            store({'result': '再実行'})
        self.assertEqual(self.stored()['analyses'], [('2026-12-19', 'insights', '{"result":"再実行"}')])
        self.assertEqual(self.database.stat().st_mode & 0o777, 0o600)

    def test_invalid_kind_is_rejected_before_opening_the_database(self):
        with self.assertRaisesRegex(ValueError, 'kind'):
            with analytics_history.saving_analysis(self.history, '2026-12-19', self.ORIGIN, 'daily'):
                self.fail('不正なkindで保存を始めた')
        self.assertFalse(self.database.exists())

    def test_misuse_or_failure_rolls_back_ingest_and_registration(self):
        def twice(store):
            store({'result': '1回目'})
            store({'result': '2回目'})

        def fail_after_store(store):
            store({'result': '登録後の失敗'})
            raise OSError('ファイルの書き込みに失敗')

        cases = {'store-twice': (twice, ValueError, '2回'),
                 'store-missing': (lambda store: None, ValueError, '登録しない'),
                 'failure-after-store': (fail_after_store, OSError, 'ファイル')}
        for name, (body, error, message) in cases.items():
            with self.subTest(case=name):
                with self.assertRaisesRegex(error, message):
                    with analytics_history.saving_analysis(self.history, '2026-12-19', self.ORIGIN, 'period') as (_, store):
                        body(store)
                # 取り込みも登録も取り消す。
                self.assertEqual(self.stored(), {'daily': 0, 'analyses': []})

    def test_count_mismatch_after_registration_is_rolled_back(self):
        with patch.object(analytics_history, '_upsert_analysis'):
            with self.assertRaisesRegex(ValueError, '件数'):
                with analytics_history.saving_analysis(self.history, '2026-12-19', self.ORIGIN, 'period') as (_, store):
                    store({'result': '登録されない'})
        self.assertEqual(self.stored(), {'daily': 0, 'analyses': []})

    def test_summary_ingests_and_counts_in_one_transaction(self):
        with patch.object(analytics_history, '_counts', side_effect=sqlite3.OperationalError('集計に失敗')):
            with self.assertRaises(sqlite3.OperationalError):
                analytics_history.summary(self.history)
        self.assertEqual(self.stored(), {'daily': 0, 'analyses': []})
        self.assertEqual(analytics_history.summary(self.history)['daily_rows'], 1)

if __name__ == '__main__':
    unittest.main()
