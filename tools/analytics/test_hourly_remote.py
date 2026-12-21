from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, MagicMock
import json
import sqlite3
import sys

import hourly_remote as remote
from test_hourly_measurements import CONFIG, CATALOG, NOW, fake_response
from hourly_measurements import collect

DB = '00000000-0000-0000-0000-000000000001'


class Store:
    def __init__(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.execute('CREATE TABLE monitor_snapshots(kind TEXT,record_key TEXT,payload_json TEXT,updated_at TEXT,PRIMARY KEY(kind,record_key))')
        self.info = {'uuid': DB, 'name': 'senpai-lab-analytics-history', 'file_size': 4000000}
        self.databases = [dict(self.info)]

    def request(self, method, path, payload=None):
        if method == 'GET':
            return self.databases if '?' in path else self.info
        result = self.db.execute(payload['sql'], payload['params'])
        return [{'success': True, 'results': [dict(row) for row in result.fetchall()]}]


class RemoteTests(TestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.db.close)
        self.record = collect(CONFIG, NOW, CATALOG, lambda _: fake_response)

    def test_save_and_import_exact_records_no_duplicate(self):
        self.assertGreater(remote.save_remote(self.store, DB, self.record), 0)
        remote.save_remote(self.store, DB, self.record)
        with TemporaryDirectory() as t:
            history = Path(t)
            self.assertEqual(remote.import_remote(self.store, DB, history), 1)
            latest = json.loads((history / 'hourly-analytics/latest.json').read_text())
            self.assertEqual(json.loads((history / latest['record']).read_text()), self.record)
            self.assertEqual(remote.import_remote(self.store, DB, history), 0)
            newer = dict(self.record, checked_at=NOW.replace(hour=23).isoformat())
            remote.save_remote(self.store, DB, newer)
            self.assertEqual(remote.import_remote(self.store, DB, history), 1)
            self.assertTrue((history / latest['record']).exists())
            self.assertEqual(json.loads((history / 'hourly-analytics/latest.json').read_text())['checked_at'], newer['checked_at'])

    def test_storage_and_integrity_fail_closed(self):
        for invalid in [{'file_size': remote.DB_BUDGET}, {'uuid': 'wrong'}, {'name': 'wrong'}, {'file_size': None}]:
            with self.subTest(invalid=invalid), patch.dict(self.store.info, invalid):
                with self.assertRaises(ValueError):
                    remote.save_remote(self.store, DB, self.record)
        for databases in [[{'file_size': remote.ACCOUNT_BUDGET}], [{'file_size': None}], [], [{}] * 100, None]:
            with self.subTest(databases=databases), patch.object(self.store, 'databases', databases):
                with self.assertRaises(ValueError):
                    remote.save_remote(self.store, DB, self.record)
        for record in [dict(self.record, origin='https://other.invalid'), dict(self.record, checked_at='2026-12-21T00:00:00+00:00')]:
            with self.assertRaises(ValueError):
                remote.save_remote(self.store, DB, record)
        remote.save_remote(self.store, DB, self.record)
        with self.assertRaises(ValueError):
            remote.save_remote(self.store, DB, dict(self.record, reports={}))
        with patch.object(self.store, 'request', return_value=[{'success': False}]):
            with self.assertRaises(ValueError):
                remote.query(self.store, DB, 'SELECT 1')

    def test_pack_and_decode_limits(self):
        packed = remote.encode(self.record)
        self.assertEqual(remote.decode(packed), self.record)
        with patch.object(remote, 'MAX_BODY', 1):
            with self.assertRaises(ValueError):
                remote.encode(self.record)
            with self.assertRaises(ValueError):
                remote.decode(packed)
        with patch.object(remote, 'MAX_ENCODED', 1):
            with self.assertRaises(ValueError):
                remote.encode(self.record)
            with self.assertRaises(ValueError):
                remote.decode(packed)
        with self.assertRaises(ValueError):
            remote.decode('{"encoding":"other","body":"x"}')

    def test_read_pages_and_preserves_newer_local_summary(self):
        remote.save_remote(self.store, DB, self.record)
        with TemporaryDirectory() as t, patch.object(remote, 'PAGE', 1):
            history = Path(t)
            folder = history / 'hourly-analytics'
            folder.mkdir()
            (folder / 'latest.json').write_text(json.dumps({'checked_at': NOW.replace(hour=23).isoformat()}))
            self.assertEqual(remote.import_remote(self.store, DB, history), 1)
            self.assertEqual(json.loads((folder / 'latest.json').read_text())['checked_at'], NOW.replace(hour=23).isoformat())
        with TemporaryDirectory() as t:
            self.store.db.execute('UPDATE monitor_snapshots SET record_key=?', ('2026-12-21T23:05:00+09:00',))
            with self.assertRaises(ValueError):
                remote.import_remote(self.store, DB, Path(t))

    def test_sync_and_entrypoint(self):
        with TemporaryDirectory() as t:
            private = Path(t) / 'admin.json'
            self.assertIsNone(remote.sync_from_d1(Path(t), private))
            private.touch()
            with patch('admin_analytics.load_sync_credentials', return_value=({'account_id':'fixture','history_database_id': DB},'secret')), \
                 patch.object(remote, 'Cloudflare', return_value=self.store):
                self.assertEqual(remote.sync_from_d1(Path(t), private), 0)
            with patch('admin_analytics.load_sync_credentials', side_effect=ValueError('fixture')):
                self.assertIsNone(remote.sync_from_d1(Path(t), private))
        with patch.object(sys, 'argv', ['fixture', '--import-local']), patch.object(remote, 'sync_from_d1', return_value=0):
            self.assertEqual(remote.main(), 0)
        with patch.object(sys, 'argv', ['fixture']), patch.object(remote, 'cloud_run', return_value=0):
            self.assertEqual(remote.main(), 0)
        with patch.object(sys, 'argv', ['fixture']), patch.object(remote, 'cloud_run', side_effect=ValueError()):
            self.assertEqual(remote.main(), 1)

    def test_cloud_exec_uses_only_readonly_scope(self):
        token = MagicMock()
        token.token = 'fixture'
        credentials = MagicMock()
        credentials.from_authorized_user_info.return_value = token
        modules = {'google.auth.transport.requests': SimpleNamespace(Request=MagicMock()),
                   'google.oauth2.credentials': SimpleNamespace(Credentials=credentials)}
        payload = {'config': CONFIG, 'credentials': {'type':'authorized_user','scopes': list(remote.SCOPES)}}
        env = {'SENPAI_HOURLY_GOOGLE': json.dumps(payload), 'HISTORY_DATABASE_ID': DB}
        with patch.dict(sys.modules, modules), patch.object(remote, 'Cloudflare', return_value=self.store), \
             patch.object(remote, 'request_api', side_effect=lambda url, data, token: fake_response(url, data)), \
             patch.object(remote, 'collect', return_value=self.record):
            self.assertEqual(remote.cloud_run(env), 0)
            credentials.from_authorized_user_info.assert_called_with(payload['credentials'], scopes=remote.SCOPES)
            payload['credentials']['scopes'].append('write')
            env['SENPAI_HOURLY_GOOGLE'] = json.dumps(payload)
            with self.assertRaises(ValueError):
                remote.cloud_run(env)
