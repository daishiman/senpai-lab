"""非公開D1の公式取得・再送・Mac取込を、既存のSQLite定義で検証する。"""

from datetime import datetime, timedelta
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'plugins/senpai-lab-growth/scripts'))
import cloudflare_official_d1 as remote
import cloudflare_updates as updates


class SQLiteClient:
    def __init__(self):
        self.database = sqlite3.connect(':memory:')
        self.database.row_factory = sqlite3.Row
        self.database.executescript((ROOT / 'migrations/analytics/0001_analytics_history.sql').read_text())

    def request(self, method, path, payload):
        result = []
        with self.database:
            for statement in payload['batch']:
                cursor = self.database.execute(statement['sql'], statement['params'])
                result.append({'success': True, 'results': [dict(row) for row in cursor.fetchall()]})
        return result


class OfficialD1Test(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.history = Path(temporary.name)
        self.client = SQLiteClient()
        self.addCleanup(self.client.database.close)
        self.store = remote.D1Store(self.client, 'test-database')
        self.sources = [
            {'id': 'docs', 'kind': 'document', 'url': 'https://developers.cloudflare.com/test/', 'area': 'test'},
            {'id': 'feed', 'kind': 'rss', 'url': 'https://developers.cloudflare.com/changelog/rss/test.xml', 'area': 'test'},
        ]
        self.configuration = self.history / 'test-sources.json'
        self.write(self.configuration, {'sources': self.sources, 'areas': {'test': {'cost_access': '費用・権限', 'verification': ['existing-test.py']}}})
        patcher = patch.object(updates, 'SOURCES', self.configuration)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.now = datetime(2026, 12, 19, 10, tzinfo=remote.JST)
        self.data = {'docs': '# 現行の料金案内', 'feed': {}}
        self.folder = self.history / 'cloudflare-updates'
        self.calls = []

    @staticmethod
    def write(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False))

    def fetch(self, source, previous):
        self.calls.append(source['id'])
        data = self.data[source['id']]
        if isinstance(data, Exception):
            raise data
        return data, {'etag': 'tag'}

    def capture(self, day=0, verify=False):
        return remote.collect(self.store, self.now + timedelta(days=day), self.fetch, verify=verify)

    def ingest(self, day=0):
        return remote.import_observations(self.history, self.store, self.now + timedelta(days=day, hours=2), self.write)

    def test_remote_dedupe_and_local_chronological_import(self):
        baseline = updates.capture(self.history, self.now - timedelta(hours=1), self.write, fetcher=self.fetch)
        self.assertEqual(len(baseline['pending']), 1)
        self.assertEqual(self.capture()['records'], 4)
        first_import = self.ingest()
        self.assertEqual(first_import['imported'], 2)
        self.assertEqual(first_import['source_errors'], 0)
        self.assertEqual(len(updates.pending_changes(self.folder)), 1)
        self.assertEqual(self.ingest()['imported'], 0)
        self.assertEqual(self.capture()['reused'], 2)
        self.assertEqual(self.capture(1)['records'], 6)  # 翌日も同じ本文は共有する。
        self.assertEqual(self.ingest(1)['imported'], 2)
        self.data['docs'] = '# 変更後の料金案内'
        self.data['feed'] = {'entry': {'url': 'https://developers.cloudflare.com/changelog/post/id/', 'title': 'new', 'description': '新着'}}
        self.assertEqual(self.capture(2)['records'], 10)
        self.assertEqual(self.ingest(2)['imported'], 2)
        self.assertEqual(len(updates.pending_changes(self.folder)), 3)
        saved = updates.read_json(self.folder / 'state.json', {})
        self.assertEqual(saved['docs']['digest'], updates.digest(self.data['docs']))
        self.assertEqual(self.ingest(2)['errors'], 0)

    def test_error_retry_and_manual_same_version_verification(self):
        self.data['docs'] = HTTPError(self.sources[0]['url'], 503, 'unavailable', {}, None)
        self.assertEqual(self.capture()['errors'], 1)
        self.assertEqual(self.store.day(self.now.date())['docs']['error'], 'HTTP 503')
        first_import = self.ingest()
        self.assertEqual(first_import['imported'], 2)
        self.assertEqual(first_import['source_errors'], 1)
        self.data['docs'] = '# 復旧した仕様'
        self.assertEqual(self.capture()['reused'], 1)
        self.assertEqual(self.ingest()['imported'], 1)
        self.assertEqual(len(updates.pending_changes(self.folder)), 1)
        later = self.now + timedelta(hours=1)
        self.assertEqual(remote.collect(self.store, later, self.fetch, verify=True)['errors'], 0)
        self.assertEqual(self.store.day(self.now.date())['docs']['checked_at'], later.isoformat())
        self.assertEqual(self.ingest()['imported'], 2)
        self.assertEqual(len(updates.pending_changes(self.folder)), 1)
        self.data['docs'] = '# 別の版'
        self.assertEqual(remote.collect(self.store, later, self.fetch, verify=True)['errors'], 1)
        self.assertEqual(self.store.day(self.now.date())['docs']['digest'], updates.digest('# 復旧した仕様'))
        self.assertEqual(self.store.stats()['records'], 4)

    def test_corruption_retries_and_late_observation_does_not_regress(self):
        updates.capture(self.history, self.now + timedelta(days=2), self.write, fetcher=self.fetch)
        self.data['docs'] = '# 遡及観測した仕様'
        self.capture()
        key = self.store.body_key('docs', updates.digest(self.data['docs']))
        conn = self.client.database
        body = conn.execute('SELECT payload_json FROM monitor_snapshots WHERE kind=? AND record_key=?', (remote.KIND, key)).fetchone()[0]
        with conn:
            conn.execute('UPDATE monitor_snapshots SET payload_json=? WHERE kind=? AND record_key=?', ('{}', remote.KIND, key))
        failed = self.ingest(2)
        self.assertEqual(failed['status'], 'partial')
        self.assertIn('observation:2026-12-19:docs', failed['failed'])
        self.assertEqual(failed['imported'], 1)
        with conn:
            conn.execute('UPDATE monitor_snapshots SET payload_json=? WHERE kind=? AND record_key=?', (body, remote.KIND, key))
        self.assertEqual(self.ingest(2)['status'], 'ok')
        self.assertEqual(len(updates.pending_changes(self.folder)), 2)
        self.assertIn('historical-observation', [x['type'] for x in updates.pending_changes(self.folder)])
        self.assertIn('遡及観測した仕様', json.dumps(updates.review_context(self.history), ensure_ascii=False))
        self.assertEqual(updates.read_json(self.folder / 'state.json', {})['docs']['digest'], updates.digest('# 現行の料金案内'))
        self.assertEqual(self.ingest(2)['imported'], 0)

    def test_original_limits_and_checksum(self):
        payload = remote.pack_body('仕様')
        self.assertEqual(remote.unpack_body(payload, payload['digest']), '仕様')
        self.assertRaises(ValueError, remote.unpack_body, payload, 'bad-digest')
        self.assertRaises(ValueError, remote.unpack_body, {**payload, 'size': 0}, payload['digest'])
        with patch.object(remote, 'MAX_ENCODED', 1):
            self.assertRaises(ValueError, remote.pack_body, '仕様')
            self.assertRaises(ValueError, remote.unpack_body, payload, payload['digest'])
        with patch.object(updates, 'MAX_BYTES', 1):
            self.assertRaises(ValueError, remote.pack_body, '仕様')
            self.assertRaises(ValueError, remote.unpack_body, payload, payload['digest'])
        wrong = {**payload, 'digest': updates.digest('別の本文')}
        self.assertRaises(ValueError, remote.unpack_body, wrong, wrong['digest'])

    def test_historical_rss_excerpt_has_latest_official_description(self):
        updates.capture(self.history, self.now + timedelta(days=2), self.write, fetcher=self.fetch)
        self.data['feed'] = {
            'a-old': {'title': '古い項目', 'description': '古い本文', 'published_at': 'Fri, 18 Dec 2026 00:00:00 GMT'},
            'z-latest': {'title': '最新項目', 'description': '最新の公式変更内容', 'published_at': 'Sat, 19 Dec 2026 00:00:00 GMT'},
            'undated': {'title': '日時不明', 'description': '別の説明', 'published_at': ''},
        }
        self.capture()
        self.assertEqual(self.ingest(2)['errors'], 0)
        item = next(x for x in updates.review_context(self.history)['changes'] if x['type'] == 'historical-observation')
        self.assertTrue(item['official_excerpt'].startswith('最新項目｜最新の公式変更内容'))
        self.assertIn('古い項目｜古い本文', item['official_excerpt'])
        self.assertEqual(updates.read_json(self.folder / 'state.json', {})['feed']['digest'], updates.digest({}))

    def test_connection_errors_and_unconfigured_local(self):
        config = self.history / 'config.json'
        self.assertIsNone(remote.sync_from_d1(ROOT, self.history, config, self.now, self.write))
        config.write_text('{}')
        with patch.object(remote, 'store_for', side_effect=OSError('offline')):
            result = remote.sync_from_d1(ROOT, self.history, config, self.now, self.write)
        self.assertEqual(result['status'], 'error')
        with patch.object(remote, 'store_for', return_value=self.store):
            self.assertEqual(remote.sync_from_d1(ROOT, self.history, config, self.now, self.write)['status'], 'ok')
        with patch.object(sys, 'argv', ['script', '--repo-root', str(ROOT), '--local-credentials', '--verify-fetch']), patch.object(remote,'store_for',return_value=self.store), patch.object(remote,'collect',return_value={'sources':1,'reused':0,'errors':0,'records':2,'bytes':10}) as collect:
            self.assertEqual(remote.main(), 0)
        self.assertTrue(collect.call_args.kwargs['verify'])
        with patch.object(sys,'argv',['script','--repo-root',str(ROOT)]), patch.object(remote,'store_for',side_effect=ValueError('bad settings')):
            self.assertEqual(remote.main(), 1)
        with patch.object(self.client, 'request', return_value=[{'success': False}]):
            self.assertRaises(ValueError, self.store.stats)

    def test_credentials_select_existing_history_database(self):
        sys.path.insert(0, str(ROOT / 'tools/deployment'))
        from cloudflare import Cloudflare
        database = '11111111-1111-1111-1111-111111111111'
        fake_env = {'CLOUDFLARE_ACCOUNT_ID': 'a' * 32, 'CLOUDFLARE_API_TOKEN': 'test-token', 'HISTORY_DATABASE_ID': database}
        with patch('cloudflare.Cloudflare', autospec=Cloudflare) as client, patch('cloudflare.verify_database') as verify:
            store = remote.store_for(ROOT, env=fake_env)
            self.assertIs(store.client, client.return_value)
            verify.assert_called_once_with(client.return_value, 'ANALYTICS_HISTORY_DB', database)
        with patch('admin_analytics.load_sync_credentials', return_value=({'account_id': 'a'*32, 'history_database_id': database}, 'test-token')), patch('cloudflare.Cloudflare'), patch('cloudflare.verify_database'):
            self.assertIsInstance(remote.store_for(ROOT, self.history / 'config.json'), remote.D1Store)


if __name__ == '__main__':
    unittest.main()
