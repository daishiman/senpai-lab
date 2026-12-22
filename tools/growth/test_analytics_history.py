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
    def test_publication_snapshots_transfer_only_confirmed_public_evidence(self):
        with TemporaryDirectory() as folder:
            history = Path(folder) / 'local'
            editorial = history / 'search-cycle' / '2026-12-23' / 'editorial'
            editorial.mkdir(parents=True)
            source = {'key': 'youtube:abcdefghijk', 'medium': 'youtube', 'title': '公開題名',
                      'url': 'https://www.youtube.com/watch?v=abcdefghijk', 'publishedAt': '2026-12-23T00:00:00+09:00',
                      'text': '公開動画の原文', 'textHash': 'hash', 'status': 'confirmed',
                      'sourceKind': 'transcript', 'confirmed_at': '2026-12-23T08:00:00+09:00', 'vaultPath': '非公開パス'}
            snapshot = {'origin': 'https://senpai-lab.com', 'date': '2026-12-23', 'observed_at': '2026-12-23T08:00:00+09:00',
                        'status': 'partial', 'window_days': 30, 'media': {'youtube': {'status': 'ok', 'confirmed_count': 1, 'private': '秘密'}},
                        'sources': [source], 'missing': [{'medium': 'note', 'reason': '未取得', 'private': '秘密'}],
                        'excluded': [{'text': '公開対象外'}], 'private': '秘密'}
            sources_file = editorial / 'cloud-sources.json'
            sources_file.write_text(json.dumps(snapshot))
            evidence = {key: source[key] for key in ('key','medium','title','url','publishedAt','textHash')}
            evidence.update(quote='原文の抜粋', extra='秘密')
            proposal = {key: '説明' for key in ('decision', 'recommendation_id', 'path', 'gap', 'proposal', 'heading',
                                                'question', 'faq_id', 'faq_reason', 'reason')}
            proposal['evidence'] = [{'key': source['key'], 'quote': '原文の抜粋'}]
            checks = dict.fromkeys(('source_alignment', 'daily_relevance', 'target_alignment', 'novelty',
                                    'faq_granularity', 'business_alignment', 'public_scope'), True)
            status = {'status': 'ready', 'observed_at': snapshot['observed_at'], 'detail': '独立検収済み', 'reviewed_by':['codex','claude'],
                      'proposal': {**proposal, 'private': '秘密'}, 'evidence': [evidence],
                      'review': {'passed': True, 'reason': '合格', 'checks': checks, 'private': '秘密'},
                      'excluded': [{'text': '公開対象外'}], 'private': '秘密'}
            status_file = editorial / 'status.json'
            status_file.write_text(json.dumps(status))
            self.assertEqual(analytics_history.ingest_monitor_files(history), 2)
            with sqlite3.connect(history / 'analytics-history.sqlite3') as db:
                stored = {kind: (key,json.loads(value)) for kind,key,value in db.execute(
                    'SELECT kind,record_key,payload_json FROM monitor_snapshots')}
            key, projected = stored['publication-sources']
            self.assertEqual(key, 'search-cycle/2026-12-23/editorial/cloud-sources.json')
            self.assertEqual(projected['sources'][0]['text'], source['text'])
            self.assertEqual(projected['sources'][0]['confirmed_at'], source['confirmed_at'])
            key, projected_editorial = stored['publication-editorial']
            self.assertEqual(key, 'search-cycle/2026-12-23/editorial/status.json')
            self.assertEqual(projected_editorial['status'], 'ready')
            self.assertEqual(projected_editorial['reviewed_by'], ['codex','claude'])
            self.assertEqual(projected_editorial['evidence'][0]['quote'], '原文の抜粋')
            for _, row in stored.values():
                exported = json.dumps(row, ensure_ascii=False)
                for secret in ('vaultPath','非公開パス','公開対象外','秘密'):
                    self.assertNotIn(secret, exported)
            self.assertEqual(json.loads(sources_file.read_text()), snapshot)
            # 検収が成立しない候補の提案本文は公開可能な引継ぎ記録に含めない。
            status['review']['checks']['public_scope'] = False
            self.assertTrue(analytics_history.record_file(history, status_file, status))
            with sqlite3.connect(history / 'analytics-history.sqlite3') as db:
                failed = json.loads(db.execute("SELECT payload_json FROM monitor_snapshots WHERE kind='publication-editorial'").fetchone()[0])
            self.assertEqual(failed['status'], 'invalid')
            self.assertNotIn('proposal', failed)
            status['review']['checks']['public_scope'] = True
            status['reviewed_by'] = ['claude']
            analytics_history.record_file(history, status_file, status)
            with sqlite3.connect(history / 'analytics-history.sqlite3') as db:
                failed = json.loads(db.execute("SELECT payload_json FROM monitor_snapshots WHERE kind='publication-editorial'").fetchone()[0])
            self.assertEqual(failed['status'], 'invalid')
            self.assertNotIn('proposal', failed)
            snapshot['sources'][0].update(status='unconfirmed',text='公開確認前の原稿')
            analytics_history.record_file(history, sources_file, snapshot)
            with sqlite3.connect(history / 'analytics-history.sqlite3') as db:
                unconfirmed = json.loads(db.execute("SELECT payload_json FROM monitor_snapshots WHERE kind='publication-sources'").fetchone()[0])
            self.assertEqual(unconfirmed['status'], 'invalid')
            self.assertEqual(unconfirmed['sources'], [])

            status['reviewed_by'] = ['codex', 'claude']
            status['evidence'][0].pop('textHash')
            invalid_evidence = analytics_history._monitor_payload('publication-editorial', status)
            self.assertEqual(invalid_evidence['status'], 'invalid')
            self.assertNotIn('proposal', invalid_evidence)
            status['evidence'][0]['textHash'] = source['textHash']
            status['evidence'][0]['quote'] = '違う抜粋'
            mismatch = analytics_history._monitor_payload('publication-editorial', status)
            self.assertEqual(mismatch['status'], 'invalid')
            self.assertNotIn('proposal', mismatch)

    def test_publication_snapshots_keep_failure_and_skip_without_leaking_candidates(self):
        for kind in ('publication-editorial', 'publication-sources'):
            self.assertEqual(analytics_history._monitor_payload(kind, None), {'status': 'invalid'})
        malformed = {'media': [], 'sources': [], 'missing': [], 'private': 'secret'}
        self.assertEqual(analytics_history._monitor_payload('publication-sources', malformed), {'status': 'invalid'})
        skipped = {'status': 'skipped', 'source_count': 2, 'eligible_count': 0, 'proposal': {'raw': 'secret'}}
        without_review = analytics_history._monitor_payload('publication-editorial', skipped)
        self.assertEqual(without_review, {'status':'skipped','source_count':2,'eligible_count':0})
        checks = dict.fromkeys(('source_alignment', 'daily_relevance', 'target_alignment', 'novelty',
                               'faq_granularity', 'business_alignment', 'public_scope'), True)
        skipped['reviewed_by'] = ['claude', 'unknown', 'codex']
        skipped['review'] = {'passed': True, 'reason': '重複を確認', 'checks': checks}
        confirmed = analytics_history._monitor_payload('publication-editorial', skipped)
        self.assertEqual(confirmed['reviewed_by'], ['codex', 'claude'])
        self.assertEqual(confirmed['review'], skipped['review'])
        self.assertNotIn('proposal', confirmed)
        skipped['status'] = 'failed'
        failed = analytics_history._monitor_payload('publication-editorial', skipped)
        self.assertEqual(failed['status'], 'failed')
        self.assertNotIn('proposal', failed)
        self.assertNotIn('review', failed)
        published = analytics_history._monitor_payload('publication-editorial', {**skipped, 'status':'published',
            'verified_at':'2026-12-23T10:00:00+09:00','published_path':'/articles/example/'})
        self.assertEqual(published['verified_at'], '2026-12-23T10:00:00+09:00')
        self.assertEqual(published['published_path'], '/articles/example/')
        self.assertNotIn('proposal', published)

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
