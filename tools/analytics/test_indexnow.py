from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, MagicMock, patch
from urllib.error import HTTPError
from xml.etree.ElementTree import ParseError
import json
import os
import re

import indexnow
from test_hourly_remote import Store, DB

KEY = 'a' * 32
NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)
ORIGIN = indexnow.ORIGIN
SITEMAP = b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://senpai-lab.com/</loc></url></urlset>'


def page(text='本文'):
    return SimpleNamespace(titles=['題名'], descriptions=['説明'], heading_texts=['見出し'],
                           main_text=[text], public_attributes=[], links=[], entities=[])


class IndexNowTests(TestCase):
    def setUp(self):
        self.store = Store()
        self.addCleanup(self.store.db.close)

    def test_public_snapshot_checks_proof_and_version(self):
        records = {f'{ORIGIN}/{KEY}.txt': (KEY.encode(), 'text/plain', ['noindex']),
                   ORIGIN + '/sitemap.xml': (SITEMAP, 'application/xml', []),
                   ORIGIN + '/build-info.json': (b'build', 'application/json', [])}
        inspect = Mock(return_value=page())
        snapshot = indexnow.current_pages(KEY, records.__getitem__, inspect)
        self.assertEqual(snapshot, {'/': indexnow.signature(page())})
        inspect.assert_called_once_with(ORIGIN, '/')
        self.assertNotEqual(indexnow.signature(page()), indexnow.signature(page('変更')))
        for url, replacement in [
            (f'{ORIGIN}/{KEY}.txt', (b'wrong', 'text/plain', [])),
            (f'{ORIGIN}/{KEY}.txt', (KEY.encode(), 'text/html', ['noindex'])),
            (f'{ORIGIN}/{KEY}.txt', (KEY.encode(), 'text/plain', [])),
            (ORIGIN + '/sitemap.xml', (SITEMAP.replace(b'senpai-lab.com/', b'example.org/'), 'application/xml', [])),
            (ORIGIN + '/sitemap.xml', (SITEMAP.replace(b'senpai-lab.com/', b'senpai-lab.com/admin/'), 'application/xml', [])),
            (ORIGIN + '/sitemap.xml', (SITEMAP, 'text/html', [])),
        ]:
            with self.subTest(url=url, replacement=replacement), self.assertRaises(ValueError):
                indexnow.current_pages(KEY, (records | {url: replacement}).__getitem__, inspect)
        def changing(url):
            if url.endswith('build-info.json'):
                return (str(changing.calls.pop()).encode(), 'application/json', [])
            return records[url]
        changing.calls = [1, 2]
        with self.assertRaises(ValueError):
            indexnow.current_pages(KEY, changing, inspect)

    def test_notify_only_new_or_changed_after_receipt_and_retry_failure(self):
        inspect = Mock(return_value={'/': 'a', '/works/': 'b'})
        send = Mock(return_value=200)
        result = indexnow.notify(self.store, DB, KEY, NOW, inspect, send)
        self.assertEqual((result['status'], result['count']), ('received', 2))
        send.assert_called_once_with(KEY, ['/', '/works/'])
        send.reset_mock()
        self.assertEqual(indexnow.notify(self.store, DB, KEY, NOW, inspect, send)['status'], 'unchanged')
        send.assert_not_called()
        inspect.return_value = {'/': 'updated', '/works/': 'b'}
        send.return_value = 429
        self.assertEqual(indexnow.notify(self.store, DB, KEY, NOW, inspect, send)['status'], 'unavailable')
        send.return_value = 202
        self.assertEqual(indexnow.notify(self.store, DB, KEY, NOW, inspect, send)['status'], 'pending-validation')
        send.assert_called_with(KEY, ['/'])
        self.assertEqual(indexnow.notify(self.store, DB, KEY, NOW, inspect, send)['http_status'], 202)
        new_key = 'b' * 32
        self.assertEqual(indexnow.notify(self.store, DB, new_key, NOW, inspect, send)['count'], 2)
        send.assert_called_with(new_key, ['/', '/works/'])
        saved = self.store.db.execute('SELECT payload_json FROM monitor_snapshots').fetchone()[0]
        self.assertNotIn(new_key, saved)
        inspect.side_effect = OSError('unavailable')
        self.assertEqual(indexnow.notify(self.store, DB, KEY, NOW, inspect, send)['status'], 'unavailable')
        self.assertEqual(indexnow.notify(self.store, DB, 'invalid', NOW, inspect, send)['status'], 'unavailable')
        inspect.side_effect = ParseError('invalid sitemap XML')
        self.assertEqual(indexnow.notify(self.store, DB, KEY, NOW, inspect, send)['status'], 'unavailable')

    def test_pending_receipt_survives_unchanged_days_until_next_notification(self):
        inspect = Mock(return_value={'/': 'a', '/works/': 'b'})
        send = Mock(return_value=202)
        indexnow.notify(self.store, DB, KEY, NOW, inspect, send)
        for offset in (1, 2):
            result = indexnow.notify(self.store, DB, KEY, NOW + timedelta(days=offset), inspect, send)
            self.assertEqual((result['status'], result['http_status'], result['count']), ('pending-validation', 202, 0))
            self.assertEqual((result['last_notified_at'], result['last_notified_count']), (NOW.isoformat(), 2))
        send.assert_called_once_with(KEY, ['/', '/works/'])
        inspect.return_value['/'] = 'changed'
        send.return_value = 200
        later = NOW + timedelta(days=3)
        result = indexnow.notify(self.store, DB, KEY, later, inspect, send)
        send.assert_called_with(KEY, ['/'])
        self.assertEqual(result['status'], 'received')
        saved = json.loads(self.store.db.execute('SELECT payload_json FROM monitor_snapshots').fetchone()[0])
        self.assertEqual((saved['http_status'], saved['last_notified_at'], saved['last_notified_count']), (200, later.isoformat(), 1))

    def test_legacy_pending_receipt_does_not_guess_last_notification(self):
        previous = {'pages': {'/': 'a'}, 'http_status': 202, 'key_digest': indexnow.sha256(KEY.encode()).hexdigest()}
        self.store.db.execute('INSERT INTO monitor_snapshots VALUES(?,?,?,?)',
                              ('indexnow', 'accepted', json.dumps(previous), NOW.isoformat()))
        send = Mock()
        result = indexnow.notify(self.store, DB, KEY, NOW, lambda _: previous['pages'], send)
        self.assertEqual(result['status'], 'pending-validation')
        self.assertIsNone(result['last_notified_at'])
        self.assertIsNone(result['last_notified_count'])
        send.assert_not_called()

    def test_request_no_success_inference(self):
        opener = MagicMock()
        opener.return_value.__enter__.return_value.status = 202
        self.assertEqual(indexnow.submit(KEY, ['/'], opener), 202)
        request = opener.call_args.args[0]
        self.assertEqual(request.full_url, indexnow.ENDPOINT)
        self.assertEqual(json.loads(request.data), {'host': 'senpai-lab.com', 'key': KEY,
                                                    'urlList': [ORIGIN + '/']})
        opener.side_effect = HTTPError(indexnow.ENDPOINT, 429, 'rate limit', {}, None)
        self.assertEqual(indexnow.submit(KEY, ['/'], opener), 429)

    def run_main(self, env, status=200):
        records = {f'{ORIGIN}/{KEY}.txt': (KEY.encode(), 'text/plain', ['noindex']),
                   ORIGIN + '/sitemap.xml': (SITEMAP, 'application/xml', []),
                   ORIGIN + '/build-info.json': (b'build', 'application/json', [])}
        inspect = lambda key: indexnow.current_pages(key, records.__getitem__, lambda *_: page())
        output, error, send = StringIO(), StringIO(), Mock(return_value=status)
        with patch.dict(os.environ, env, clear=True), patch.object(indexnow, 'Cloudflare', return_value=self.store), \
                patch.object(indexnow.notify, '__defaults__', (inspect, send)), \
                redirect_stdout(output), redirect_stderr(error):
            code = indexnow.main()
        return code, output.getvalue(), error.getvalue(), send

    def test_main_notifies_and_records_only_the_receipt(self):
        env = {'HISTORY_DATABASE_ID': DB, 'SENPAI_INDEXNOW_KEY': KEY}
        code, output, _, send = self.run_main(env)
        self.assertEqual(code, 0)
        self.assertIn('received、対象 1 件', output)
        send.assert_called_once_with(KEY, ['/'])
        rows = [tuple(row) for row in self.store.db.execute('SELECT kind,record_key FROM monitor_snapshots')]
        self.assertEqual(rows, [('indexnow', 'accepted')])
        code, output, _, send = self.run_main(env)
        self.assertEqual(code, 0)
        self.assertIn('unchanged、対象 0 件', output)
        send.assert_not_called()

    def test_main_reports_pending_on_unchanged_day_without_resending(self):
        env = {'HISTORY_DATABASE_ID': DB, 'SENPAI_INDEXNOW_KEY': KEY}
        self.run_main(env, status=202)
        code, output, _, send = self.run_main(env)
        self.assertEqual(code, 0)
        self.assertIn('pending-validation、対象 0 件', output)
        self.assertIn('所有確認待ち', output)
        self.assertRegex(output, r'最終通知 .*、1 件')
        send.assert_not_called()

    def test_main_reports_failure_without_exposing_details(self):
        env = {'HISTORY_DATABASE_ID': DB, 'SENPAI_INDEXNOW_KEY': KEY}
        code, output, _, _ = self.run_main(env, status=429)
        self.assertEqual(code, 1)
        self.assertIn('unavailable', output)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM monitor_snapshots').fetchone()[0], 0)
        self.assertEqual(self.run_main({'HISTORY_DATABASE_ID': DB})[0], 1)
        code, _, error, send = self.run_main({**env, 'HISTORY_DATABASE_ID': 'private-value'})
        self.assertEqual(code, 1)
        self.assertIn('ValueError', error)
        self.assertNotIn('private-value', error)
        with patch.dict(self.store.info, {'file_size': indexnow.verify_storage.__globals__['DB_BUDGET']}):
            code, _, _, send = self.run_main(env)
        self.assertEqual(code, 1)
        send.assert_not_called()


class WorkflowTests(TestCase):
    def test_scheduled_workflow_only_notifies_once_a_day(self):
        folder = Path(__file__).resolve().parents[2] / '.github/workflows'
        flows = [text for path in folder.glob('*.yml') if 'tools/analytics/indexnow.py' in (text := path.read_text(encoding='utf-8'))]
        self.assertEqual(len(flows), 1)
        self.assertEqual(re.findall(r"cron: '([^']+)'", flows[0]), ['15 10 * * *'])
        self.assertIn('workflow_dispatch:', flows[0])
        self.assertEqual(re.findall(r'[\w./-]+\.py', flows[0]), ['tools/analytics/indexnow.py'])
        self.assertEqual(set(re.findall(r'secrets\.(\w+)', flows[0])),
                         {'SENPAI_INDEXNOW_KEY', 'CLOUDFLARE_ACCOUNT_ID', 'CLOUDFLARE_API_TOKEN', 'SENPAI_HISTORY_DATABASE_ID'})
        self.assertNotIn('continue-on-error', flows[0])
