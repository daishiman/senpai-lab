import contextlib
import io
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest

import monitoring_db as mdb

ROOT = Path(__file__).resolve().parents[2]


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False), encoding='utf-8')
    return path


class MonitoringDbTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        shutil.copytree(ROOT / 'knowledge/monitoring', self.root / 'knowledge/monitoring')
        self.local = self.root / 'knowledge/local'
        self.monitor = self.root / 'history.jsonl'

    def tearDown(self):
        self.tmp.cleanup()

    def query(self, sql, *params):
        db = sqlite3.connect(self.local / 'analytics-history.sqlite3')
        try:
            return db.execute(sql, params).fetchall()
        finally:
            db.close()

    def seed(self):
        day = self.local / 'daily/2026-12-01'
        write(day / 'ga4.json', {'date': '2026-12-01', 'origin': 'https://senpai-lab.com', 'limited': False,
                                 'totals': [[['20261201'], [12]], [['20261130'], [99]]],
                                 'pages': [[['/'], [20, 300]], [['/about'], [5, 30]]],
                                 'sources': [[['google', 'organic'], [7]], [['google', 'organic'], [1]], [['direct'], [4]]]})
        write(day / 'overall.json', {'date': '2026-12-01', 'limited': False, 'rows': {'/': [100, 4], '/about': [10, 0]}})
        write(day / 'generativeAi.json', {'date': '2026-12-01', 'limited': True, 'rows': {'/': [3, 1]}})
        write(day / 'queries.json', {'date': '2026-12-01', 'limited': False,
                                     'rows': {'/': {'senpai lab': [40, 3], 'AI 相談': [8, 0]}}})
        other = self.local / 'daily/2026-12-02'
        write(other / 'ga4.json', {'date': '2026-12-03', 'pages': [], 'sources': []})
        write(other / 'overall.json', {'date': '2026-12-02', 'rows': ['壊れた形式']})
        write(self.local / 'collection/2026-12-01.json', {'exit_code': 0, 'detail': '集計・期間比較完了'})
        write(self.local / 'collection/2026-12-02.json', {'exit_code': 1, 'detail': '取得失敗'})
        write(self.local / 'readings/2026-12-06/status.json', {'status': 'updated', 'detail': '本質メッセージ1つ'})
        write(self.local / 'improvements/2026-12-06/status.json', {'status': 'pending'})
        write(self.local / 'aio/2026-12-06/status.json', {'detail': '状態なし'})
        write(self.local / 'releases/2026-12-06.json', {'status': 'submitted', 'detail': '送信済み'})
        write(self.local / 'insights/2026-12-01.json', {'recommendations': [
            {'id': 'search-1', 'area': 'search', 'title': 'タイトルを直す', 'priority': 80, 'effort': 'small',
             'automation': 'auto'},
            {'id': 'aio-1', 'area': 'aio', 'title': '引用されない質問に答える', 'effort': 'medium', 'automation': 'semi'}]})
        run = self.local / 'cross-review/20261201-090000'
        write(run / 'run.json', {'stamp': '20261201-090000', 'created': '2026-12-01T09:00:00+09:00', 'files': 10})
        write(run / 'review/codex/result.json', {'summary': '要約', 'findings': [
            {'id': 'R1', 'severity': 'high', 'category': 'bug', 'file': 'a.py', 'line': 3, 'problem': '止まる',
             'evidence': '読んだ', 'fix': '直す'}]})
        write(run / 'tasks.json', [{'id': 'T1', 'title': '止まるのを直す', 'severity': 'high', 'decision': 'accept',
                                    'assignee': 'codex', 'files': ['a.py'], 'sources': ['codex']}])
        write(run / 'verify/checks.json', {'tests_ok': True, 'gaps': {'verdict': 'pass', 'missing': []}})
        write(self.local / 'cross-review/20261202-090000/run.json', {'stamp': '20261202-090000'})
        write(self.local / 'monitor/2026-12-01T09-00-00.json', {'date': '2026-12-01T09:00:00+09:00', 'checks': [
            {'key': 'public', 'label': '独自ドメイン', 'status': 'ok', 'detail': '正常'}]})
        write(self.local / 'monitor/2026-12-01T09-30-00.json', {'date': '2026-12-01T09:30:00+09:00', 'checks': [
            {'key': 'browser', 'label': 'ブラウザー検査', 'status': 'fail', 'detail': '表示崩れ'}]})
        write(self.monitor, '\n'.join([
            json.dumps({'checked_at': '2026-12-01T09:00:00+09:00',
                        'checks': [{'key': 'public', 'label': '独自ドメイン', 'status': 'ok', 'detail': '正常'}]}),
            '{壊れた行', json.dumps({'checked_at': '2026-12-01T09:30:00+09:00', 'checks': [{'key': 'public'}]})]) + '\n')

    def test_ingest_stores_each_source_without_turning_missing_days_into_zero(self):
        self.seed()
        counts = mdb.ingest(self.root, self.monitor)
        self.assertEqual(counts['skipped'], ['daily/2026-12-02/overall.json', 'aio/2026-12-06/status.json',
                                             'cross-review/20261202-090000'])
        self.assertEqual(self.query('SELECT source, metric, value FROM daily_metrics ORDER BY source, metric'), [
            ('ga4', 'sessions', 12.0), ('ga4', 'views', 25.0), ('search', 'clicks', 4.0), ('search', 'impressions', 110.0)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM daily_metrics WHERE day = '2026-12-02'"), [(0,)])
        self.assertEqual(self.query('SELECT source, medium, sessions FROM traffic_sources ORDER BY source'),
                         [('direct', '', 4), ('google', 'organic', 8)])
        self.assertEqual(self.query('SELECT COUNT(*) FROM search_pages'), [(2,)])
        self.assertEqual(self.query('SELECT query, impressions FROM search_queries ORDER BY query'),
                         [('AI 相談', 8), ('senpai lab', 40)])
        self.assertEqual(self.query('SELECT kind, run_key, status FROM job_runs ORDER BY kind, run_key'), [
            ('collection', '2026-12-01', 'ok'), ('collection', '2026-12-02', 'failed'), ('improvement', '2026-12-06', 'pending'),
            ('reading', '2026-12-06', 'updated'), ('release', '2026-12-06', 'submitted')])
        self.assertEqual(self.query('SELECT rank, rec_id, priority FROM recommendations ORDER BY rank'),
                         [(1, 'search-1', 80), (2, 'aio-1', None)])
        self.assertEqual(self.query('SELECT tests_ok, gap_verdict, missing FROM review_runs'), [(1, 'pass', 0)])
        self.assertEqual(self.query('SELECT agent, finding_id, line FROM review_findings'), [('codex', 'R1', 3)])
        self.assertEqual(self.query('SELECT task_id, files FROM review_tasks'), [('T1', '["a.py"]')])
        self.assertEqual(self.query('SELECT checked_at, check_key, status FROM monitor_checks ORDER BY checked_at'), [
            ('2026-12-01T09:00:00+09:00', 'public', 'ok'), ('2026-12-01T09:30:00+09:00', 'browser', 'fail')])
        self.assertEqual(counts['partial'], [{'label': 'monitoring/history.jsonl', 'lines': [2, 3]}])
        self.assertEqual(oct((self.local / 'analytics-history.sqlite3').stat().st_mode & 0o777), '0o600')

    def test_ingest_is_idempotent_and_replaces_changed_days(self):
        self.seed()
        mdb.ingest(self.root, self.monitor)
        again = mdb.ingest(self.root, self.monitor)
        self.assertEqual(again['imported'], 0)
        self.assertGreater(again['unchanged'], 5)
        write(self.local / 'daily/2026-12-01/overall.json', {'date': '2026-12-01', 'limited': True, 'rows': {}})
        write(self.local / 'insights/2026-12-01.json', {'recommendations': []})
        changed = mdb.ingest(self.root, self.monitor)
        self.assertEqual(changed['imported'], 2)
        self.assertEqual(self.query("SELECT COUNT(*) FROM daily_metrics WHERE source = 'search'"), [(0,)])
        self.assertEqual(self.query('SELECT COUNT(*) FROM search_pages'), [(0,)])
        self.assertEqual(self.query('SELECT COUNT(*) FROM recommendations'), [(0,)])

    def test_ingest_combines_historical_duplicate_recommendation_ids(self):
        base = {'id': 'aio-Q267', 'area': 'aio', 'title': '地域の支援先情報', 'priority': 18,
                'effort': 'medium', 'automation': 'auto', 'evidence': ['同じ質問で公式URL 0件']}
        file = write(self.local / 'insights/2026-12-16.json', {'recommendations': [
            {**base, 'why': 'codexの探索結果', 'priority_rank': 1},
            {**base, 'why': 'claudeの探索結果', 'priority_rank': 2},
            {**base, 'why': 'grokの探索結果', 'priority_rank': 3},
            {**base, 'id': 'aio-Q287', 'why': '別の質問', 'priority_rank': 4},
        ]})
        original = file.read_bytes()
        first = mdb.ingest(self.root, self.monitor)
        self.assertEqual(first['imported'], 1)
        self.assertEqual(first['skipped'], [])
        rows = self.query('SELECT rank, rec_id, priority, payload FROM recommendations ORDER BY rank')
        self.assertEqual([row[:3] for row in rows], [(1, 'aio-Q267', 18), (2, 'aio-Q287', 18)])
        merged, other = (json.loads(row[3]) for row in rows)
        self.assertEqual(merged['why_details'], ['codexの探索結果', 'claudeの探索結果', 'grokの探索結果'])
        self.assertEqual(merged['why'], 'codexの探索結果 claudeの探索結果 grokの探索結果')
        self.assertEqual(merged['evidence'], ['同じ質問で公式URL 0件'])
        self.assertEqual(other['priority_rank'], 2)
        self.assertEqual(file.read_bytes(), original)
        self.assertEqual(mdb.ingest(self.root, self.monitor)['unchanged'], 1)

    def test_review_without_verification_keeps_unknowns(self):
        run = self.local / 'cross-review/20261203-090000'
        write(run / 'run.json', {'stamp': '20261203-090000', 'created': '2026-12-03T09:00:00+09:00', 'files': 3})
        write(run / 'verify/checks.json', {'tests_ok': False})
        mdb.ingest(self.root, self.root / 'none.jsonl')
        self.assertEqual(self.query('SELECT tests_ok, gap_verdict, missing FROM review_runs'), [(0, None, None)])

    def test_summary_reads_only_catalog_items_and_main_prints_table(self):
        self.seed()
        mdb.ingest(self.root, self.monitor)
        rows = {row['key']: row for row in mdb.summary(self.root)}
        self.assertEqual((rows['ga4_sessions']['latest'], rows['ga4_sessions']['value']), ('2026-12-01', 12.0))
        self.assertEqual((rows['ai_impressions']['latest'], rows['ai_impressions']['count']), (None, 0))
        self.assertEqual(rows['site_health']['count'], 2)
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(mdb.main(['ingest'], self.root, self.monitor), 1)
            self.assertEqual(mdb.main(['summary'], self.root), 0)
        text = output.getvalue()
        self.assertIn('取り込み 0件', text)
        self.assertIn('読めない記録 3件', text)
        self.assertIn('読めない行 2件: monitoring/history.jsonl（2, 3行目）', text)
        self.assertIn('| アクセス | セッション数 | 毎日 | 2026-12-01 | 1 | 12 |', text)
        self.assertIn('| AI検索 | 生成AI面の表示回数 | 毎日 | 記録なし | 0 |  |', text)
        catalog = self.root / 'knowledge/monitoring/catalog.json'
        data = json.loads(catalog.read_text())
        data['items'][0]['table'] = 'daily_metrics; DROP TABLE job_runs'
        catalog.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            mdb.summary(self.root)

    def test_catalog_matches_schema(self):
        catalog = json.loads((ROOT / 'knowledge/monitoring/catalog.json').read_text())
        db = sqlite3.connect(':memory:')
        db.executescript((ROOT / 'knowledge/monitoring/schema.sql').read_text())
        keys = set()
        for item in catalog['items']:
            columns = {row[1] for row in db.execute(f"PRAGMA table_info({item['table']})")}
            self.assertTrue(columns, item['key'])
            self.assertLessEqual({item['time'], *item['filter']}, columns, item['key'])
            self.assertNotIn(item['key'], keys)
            keys.add(item['key'])
        self.assertTrue(catalog['database'].startswith('knowledge/local/'))

    def test_shares_file_with_raw_history_without_touching_its_tables(self):
        import analytics_history
        analytics_history.upsert_daily(self.local, '2026-12-01', 'https://senpai-lab.com', 'ga4', {'sessions': 12})
        self.seed()
        mdb.ingest(self.root, self.monitor)
        self.assertEqual(self.query('SELECT day, scope FROM daily_aggregates'), [('2026-12-01', 'ga4')])
        self.assertEqual(self.query("SELECT value FROM daily_metrics WHERE metric = 'sessions'"), [(12.0,)])
        self.assertEqual(analytics_history.summary(self.local)['daily_rows'], 1)

    def test_default_monitor_history_path_is_private_folder(self):
        seen = []
        original = mdb.units

        def spy(history, monitor_file):
            seen.append(monitor_file)
            return original(history, None)

        mdb.units = spy
        try:
            mdb.ingest(self.root)
        finally:
            mdb.units = original
        self.assertEqual(seen, [Path.home() / '.senpai-lab/monitoring/history.jsonl'])

    def test_skipped_units_fail_and_only_those_units_are_imported_again(self):
        self.seed()
        self.assertEqual(mdb.main(['ingest'], self.root, self.monitor), 1)
        self.assertEqual(self.query("SELECT value FROM daily_metrics WHERE metric = 'sessions'"), [(12.0,)])
        write(self.local / 'daily/2026-12-02/overall.json', {'date': '2026-12-02', 'limited': False, 'rows': {'/': [2, 1]}})
        write(self.local / 'aio/2026-12-06/status.json', {'status': 'ok', 'detail': '確認'})
        run = self.local / 'cross-review/20261202-090000'
        write(run / 'run.json', {'stamp': '20261202-090000', 'created': '2026-12-02T09:00:00+09:00', 'files': 1})
        write(run / 'verify/checks.json', {'tests_ok': True, 'gaps': {'verdict': 'pass', 'missing': []}})
        write(run / 'tasks.json', [])
        write(self.monitor, json.dumps({'checked_at': '2026-12-01T09:00:00+09:00', 'checks': [
            {'key': 'public', 'label': '独自ドメイン', 'status': 'ok', 'detail': '正常'}]}) + '\n')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(mdb.main(['ingest'], self.root, self.monitor), 0)
        self.assertIn('取り込み 4件', output.getvalue())
        self.assertNotIn('読めない記録', output.getvalue())
        self.assertNotIn('読めない行', output.getvalue())
        self.assertEqual(self.query("SELECT value FROM daily_metrics WHERE metric = 'sessions'"), [(12.0,)])
        self.assertEqual(self.query("SELECT status FROM job_runs WHERE kind = 'aio'"), [('ok',)])

    def test_broken_monitor_lines_keep_good_rows_and_stay_for_retry(self):
        good = {'checked_at': '2026-12-01T09:00:00+09:00',
                'checks': [{'key': 'public', 'label': '独自ドメイン', 'status': 'ok', 'detail': '正常'}]}
        later = {'checked_at': '2026-12-01T10:00:00+09:00',
                 'checks': [{'key': 'public', 'label': '独自ドメイン', 'status': 'fail', 'detail': '応答なし'}]}
        write(self.monitor, '\n'.join([json.dumps(good), '', '{途中で切れた行', json.dumps(later)]) + '\n')
        counts = mdb.ingest(self.root, self.monitor)
        self.assertEqual(counts['partial'], [{'label': 'monitoring/history.jsonl', 'lines': [3]}])
        self.assertEqual(counts['imported'], 0)
        self.assertEqual(self.query('SELECT checked_at, status FROM monitor_checks ORDER BY checked_at'),
                         [('2026-12-01T09:00:00+09:00', 'ok'), ('2026-12-01T10:00:00+09:00', 'fail')])
        self.assertEqual(self.query("SELECT COUNT(*) FROM ingested_files WHERE path = 'monitoring/history.jsonl'"), [(0,)])
        again = mdb.ingest(self.root, self.monitor)
        self.assertEqual(again['partial'], counts['partial'])
        self.assertEqual(again['unchanged'], 0)
        self.assertEqual(self.query('SELECT COUNT(*) FROM monitor_checks'), [(2,)])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(mdb.main(['ingest'], self.root, self.monitor), 1)
        self.assertIn('読めない行 1件: monitoring/history.jsonl（3行目）', output.getvalue())
        write(self.monitor, '\n'.join([json.dumps(good), json.dumps(later)]) + '\n')
        fixed = mdb.ingest(self.root, self.monitor)
        self.assertEqual((fixed['partial'], fixed['imported']), ([], 1))
        self.assertEqual(self.query("SELECT COUNT(*) FROM ingested_files WHERE path = 'monitoring/history.jsonl'"), [(1,)])


if __name__ == '__main__':
    unittest.main()
