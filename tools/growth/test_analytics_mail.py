"""管理者宛て通知の宛先、取得行の区別、重複防止を検証する。"""

from base64 import urlsafe_b64decode
from email import message_from_bytes, policy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import URLError

import analytics_mail as mail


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
        self.assertIn('集計失敗', mail.summary(self.day, '集計失敗', None))

    def test_send_is_to_verified_business_account_and_only_once(self):
        with patch.object(mail, 'request_json', side_effect=[{'access_token': 'test'}, self.identity, {'id': 'sent-id'}]) as request:
            mail.notify(self.private, self.day, '集計完了', None)
            mail.notify(self.private, self.day, '集計完了', None)
        self.assertEqual(request.call_count, 3)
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
                mail.notify(self.private, self.day, '集計完了', None)
            self.assertEqual(request.call_count, 2)
            self.assertFalse(self.marker.exists())

    def test_missing_credential_is_retriable(self):
        (self.private / 'google-contact-gmail-user.json').unlink()
        mail.notify(self.private, self.day, '集計完了', None)
        self.assertFalse(self.marker.exists())

    def test_unknown_delivery_does_not_resend(self):
        with patch.object(mail, 'request_json', side_effect=[{'access_token': 'test'}, self.identity, URLError('timeout')]) as request:
            mail.notify(self.private, self.day, '集計完了', None)
            mail.notify(self.private, self.day, '集計完了', None)
        self.assertEqual(request.call_count, 3)
        self.assertEqual(json.loads(self.marker.read_text())['status'], '送信確認待ち')

    def test_missing_message_id_and_concurrent_claim(self):
        with patch.object(mail, 'request_json', side_effect=[{'access_token': 'test'}, self.identity, {}]):
            mail.notify(self.private, self.day, '集計完了', None)
        self.assertEqual(json.loads(self.marker.read_text())['status'], '送信確認待ち')
        self.marker.unlink()
        with patch.object(mail, 'authenticate', return_value={}), patch.object(mail.os, 'open', side_effect=FileExistsError):
            mail.notify(self.private, self.day, '集計完了', None)
        self.assertFalse(self.marker.exists())

    def test_request_json_uses_network_response(self):
        from io import BytesIO
        with patch.object(mail, 'urlopen', return_value=BytesIO(b'{"id":"mock"}')) as open_url:
            self.assertEqual(mail.request_json('https://example.com/', {}, b'{}'), {'id': 'mock'})
        self.assertEqual(open_url.call_args.args[0].get_method(), 'POST')
