from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, MagicMock
from urllib.error import HTTPError
from xml.etree.ElementTree import ParseError
import json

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
