"""管理者宛て通知の宛先、取得行の区別、重複防止を検証する。"""

from base64 import urlsafe_b64decode
from email import message_from_bytes, policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch, Mock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs

import analytics_mail as mail
import integration_http


class AnalyticsMailTest(unittest.TestCase):
    day = '2026-12-19'

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.private = Path(tmp.name)
        (self.private / 'google-contact-gmail-user.json').write_text(json.dumps({
            'client_id': 'test', 'client_secret': 'test', 'refresh_token': 'test',
        }))
        self.marker = self.private / f'analytics-mail-{self.day}.json'
        self.identity = {'email': mail.OWNER, 'verified_email': True}

    def test_summary_preserves_missing_and_zero(self):
        insights = {'trend': {'days': ['2026-12-18'], 'ga_end': '2026-12-18', 'search_end': '2026-12-15',
                              'sessions': [0], 'active_users': [None], 'views': [8], 'impressions': [], 'clicks': []}}
        body = mail.summary(self.day, '集計完了', insights)
        self.assertIn('セッション 0', body)
        self.assertIn('アクティブユーザー 取得行なし', body)
        self.assertIn('閲覧数 8', body)
        self.assertIn('クリック数 取得行なし', body)
        insights['owner_interviews'] = [{'id': 'example', 'answers': {'intent': '非公開の回答'}}]
        self.assertIn('本人ヒアリング（回答・公開確認待ち） 1件', mail.summary(self.day, '集計完了', insights))
        self.assertNotIn('非公開の回答', mail.summary(self.day, '集計完了', insights))
        self.assertIn('集計失敗', mail.summary(self.day, '集計失敗', None))

    def test_send_is_to_verified_business_account_and_only_once(self):
        with patch.object(mail, 'request_json', side_effect=[{'access_token': 'test'}, self.identity, {'id': 'sent-id'}]) as request:
            self.assertEqual(mail.notify(self.private, self.day, '集計完了', None), 'sent')
            self.assertEqual(mail.notify(self.private, self.day, '集計完了', None), 'sent')
        self.assertEqual(request.call_count, 3)
        scopes = parse_qs(request.call_args_list[0].args[2].decode())['scope'][0]
        self.assertIn('gmail.send', scopes)
        self.assertNotIn('gmail.readonly', scopes)
        self.assertEqual(json.loads(self.marker.read_text()), {'status': '送信済み', 'message_id': 'sent-id'})
        self.assertEqual(self.marker.stat().st_mode & 0o777, 0o600)
        url, headers, data = request.call_args.args
        self.assertTrue(url.endswith('/messages/send'))
        message = message_from_bytes(urlsafe_b64decode(json.loads(data)['raw']), policy=policy.default)
        self.assertEqual(message['To'], mail.OWNER)
        self.assertEqual(message['From'], mail.OWNER)
        self.assertIn('集計完了', message.get_content())

    def test_wrong_or_unverified_account_fails_before_send(self):
        for identity in ({'email': 'other@example.com', 'verified_email': True}, {'email': mail.OWNER, 'verified_email': False}):
            with patch.object(mail, 'request_json', side_effect=[{'access_token': 'test'}, identity]) as request:
                self.assertEqual(mail.notify(self.private, self.day, '集計完了', None), 'failed')
            self.assertEqual(request.call_count, 2)
            self.assertFalse(self.marker.exists())

    def test_missing_credential_is_retriable(self):
        (self.private / 'google-contact-gmail-user.json').unlink()
        self.assertEqual(mail.notify(self.private, self.day, '集計完了', None), 'failed')
        self.assertFalse(self.marker.exists())

    def test_unknown_delivery_does_not_resend(self):
        with patch.object(mail, 'request_json', side_effect=[{'access_token': 'test'}, self.identity, URLError('timeout')]) as request:
            self.assertEqual(mail.notify(self.private, self.day, '集計完了', None), 'pending')
            self.assertEqual(mail.notify(self.private, self.day, '集計完了', None), 'pending')
        self.assertEqual(request.call_count, 3)
        self.assertEqual(json.loads(self.marker.read_text())['status'], '送信確認待ち')

    def test_missing_message_id_and_concurrent_claim(self):
        with patch.object(mail, 'request_json', side_effect=[{'access_token': 'test'}, self.identity, {}]):
            self.assertEqual(mail.notify(self.private, self.day, '集計完了', None), 'pending')
        self.assertEqual(json.loads(self.marker.read_text())['status'], '送信確認待ち')
        self.marker.unlink()
        with patch.object(mail, 'authenticate', return_value={}), patch.object(mail.os, 'open', side_effect=FileExistsError):
            self.assertEqual(mail.notify(self.private, self.day, '集計完了', None), 'pending')
        self.assertFalse(self.marker.exists())

    def test_unreadable_marker_waits_for_owner_without_resend(self):
        self.marker.write_text('{壊れた目印')
        with patch.object(mail, 'request_json') as request:
            self.assertEqual(mail.notify(self.private, self.day, '集計完了', None), 'pending')
        request.assert_not_called()

    def test_request_json_uses_network_response(self):
        from io import BytesIO
        opener = Mock()
        opener.open.return_value = BytesIO(b'{"id":"mock"}')
        with patch.object(integration_http, 'build_opener', return_value=opener) as make:
            self.assertEqual(mail.request_json('https://example.com/', {}, b'{}'), {'id': 'mock'})
        self.assertEqual(opener.open.call_args.args[0].get_method(), 'POST')
        self.assertEqual(opener.open.call_args.kwargs['timeout'], 25)
        self.assertIsInstance(make.call_args.args[0], integration_http.NoRedirect)

    def test_redirect_does_not_forward_bearer_to_another_origin(self):
        source_requests, redirected_requests = [], []

        class Destination(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                redirected_requests.append(self.headers.get('Authorization'))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

        class Source(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                source_requests.append(self.headers.get('Authorization'))
                self.send_response(int(self.path.strip('/')))
                self.send_header('Location', f'http://127.0.0.1:{destination.server_port}/received')
                self.end_headers()

        with ThreadingHTTPServer(('127.0.0.1', 0), Destination) as destination, \
             ThreadingHTTPServer(('127.0.0.1', 0), Source) as source:
            threads = [Thread(target=server.serve_forever, daemon=True) for server in (source, destination)]
            for thread in threads:
                thread.start()
            try:
                for status in (301, 302, 303, 307, 308):
                    with self.assertRaises(HTTPError) as error:
                        mail.request_json(f'http://127.0.0.1:{source.server_port}/{status}',
                                          {'Authorization': 'Bearer synthetic-test-token'})
                    self.assertEqual(error.exception.code, status)
                self.assertEqual(source_requests, ['Bearer synthetic-test-token'] * 5)
                self.assertEqual(redirected_requests, [])
            finally:
                for server in (source, destination):
                    server.shutdown()
                for thread in threads:
                    thread.join()
