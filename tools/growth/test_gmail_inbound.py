"""実メールを使わずにGmail関連受信の限定・差分・再試行を確認する。"""

from base64 import urlsafe_b64encode
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError
from urllib.parse import urlsplit, parse_qs

import gmail_inbound as inbound
import integration_http


NOW = int(datetime(2026, 12, 19, tzinfo=timezone.utc).timestamp())
LABEL = 'Label_45'
CUSTOMER = 'customer@example.invalid'
AUTH = {'Authorization': 'Bearer mock'}
SECRET = 'test-secret-' + 'x' * 40


def body_part(text, mime='text/plain', **extra):
    return {'mimeType': mime, 'body': {'data': urlsafe_b64encode(text.encode()).decode().rstrip('=')}, **extra}


def fixture(message_id, thread_id='thread1', sender=CUSTOMER, recipient=inbound.OWNER,
            labels=None, at=NOW - 60, content=None, extra_headers=None):
    headers = {'From': f'テスト連絡者 <{sender}>', 'To': recipient, 'Subject': 'テストのお問い合わせ',
               'Message-ID': '<mock@example.invalid>', **(extra_headers or {})}
    payload = content or body_part('問い合わせ本文（合成データ）')
    payload = {**payload, 'headers': [{'name': name, 'value': value} for name, value in headers.items()] + payload.get('headers', [])}
    return {'id': message_id, 'threadId': thread_id, 'labelIds': labels if labels is not None else ['INBOX'],
            'internalDate': str(at * 1000), 'payload': payload}


def not_found():
    return HTTPError('https://example.invalid', 404, 'not found', {}, None)


class CoreTest(unittest.TestCase):
    def test_request_uses_no_redirect_and_validates_json(self):
        self.assertIsNone(integration_http.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://unrelated.invalid'))
        opener = MagicMock()
        with patch.object(integration_http, 'build_opener', return_value=opener) as make:
            opener.open.return_value = BytesIO(b'{"ok":true}')
            self.assertEqual(inbound.request_json('https://example.invalid', {'X-secret': 'example'}, b'{}'), {'ok': True})
            self.assertIsInstance(make.call_args.args[0], integration_http.NoRedirect)
            self.assertEqual(opener.open.call_args.args[0].get_method(), 'POST')
            self.assertEqual(opener.open.call_args.kwargs['timeout'], 25)
            sent = opener.open.call_args.args[0]
            self.assertEqual(sent.get_header('User-agent'), integration_http.USER_AGENT)
            self.assertNotIn('urllib', sent.get_header('User-agent').lower())
            self.assertEqual(sent.get_header('X-secret'), 'example')
            opener.open.return_value = BytesIO(b'{"ok":true}')
            inbound.request_json('https://example.invalid', {'User-Agent': 'given/1.0'})
            self.assertEqual(opener.open.call_args.args[0].get_header('User-agent'), 'given/1.0')
            opener.open.return_value = BytesIO(b'[]')
            with self.assertRaises(ValueError):
                inbound.request_json('https://example.invalid', {})

    def test_authorize_only_readonly_and_confirm_account(self):
        with TemporaryDirectory() as tmp:
            private = Path(tmp)
            path = private / 'google-contact-gmail-reader-user.json'
            data = {'type': 'authorized_user', 'client_id': 'id', 'client_secret': 'secret', 'refresh_token': 'refresh', 'scopes': list(inbound.SCOPES)}
            path.write_text(json.dumps(data))
            with patch.object(inbound, 'request_json', side_effect=[{'access_token': 'mock'}, {'email': inbound.OWNER, 'verified_email': True}]) as request:
                self.assertEqual(inbound.authenticate(private), AUTH)
                params = parse_qs(request.call_args_list[0].args[2].decode())
                self.assertEqual(params['scope'], [' '.join(inbound.SCOPES)])
                self.assertNotIn('gmail.send', params['scope'][0])
            for identity in ({'email': 'other@example.invalid', 'verified_email': True}, {'email': inbound.OWNER, 'verified_email': False}):
                with patch.object(inbound, 'request_json', side_effect=[{'access_token': 'mock'}, identity]), self.assertRaises(ValueError):
                    inbound.authenticate(private)
            with patch.object(inbound, 'request_json', return_value={'access_token': ''}), self.assertRaises(ValueError):
                inbound.authenticate(private)
            with patch.object(inbound, 'request_json', return_value={'access_token': 123}), self.assertRaises(ValueError):
                inbound.authenticate(private)
            for bad in ({'type': 'service_account'}, {'scopes': ['https://www.googleapis.com/auth/gmail.send']}):
                path.write_text(json.dumps({**data, **bad}))
                with patch.object(inbound, 'request_json') as request, self.assertRaises(ValueError):
                    inbound.authenticate(private)
                request.assert_not_called()

    def test_server_receipt_and_target_filter(self):
        result = {'ok': True, 'threadIds': ['thread-1', 'not valid', None], 'messageIds': ['sent1', 'bad?'],
                  'emails': [CUSTOMER.upper(), 'no@example', inbound.OWNER, False]}
        with patch.object(inbound, 'request_json', return_value=result) as request:
            self.assertEqual(inbound.get_targets(SECRET), ({'thread-1'}, {'sent1'}, {CUSTOMER}))
            self.assertEqual(request.call_args.args[0], inbound.API)
            self.assertEqual(request.call_args.args[1]['X-Contact-Gmail-Inbound-Secret'], SECRET)
            self.assertEqual(json.loads(request.call_args.args[2]), {'action': 'targets'})
        for value in ({'ok': False}, {**result, 'emails': 'all'}):
            with patch.object(inbound, 'request_json', return_value=value), self.assertRaises(ValueError):
                inbound.get_targets(SECRET)

    def test_gmail_pagination_and_404(self):
        with patch.object(inbound, 'request_json', return_value={'name': 'x'}) as get:
            self.assertEqual(inbound.gmail_get(AUTH, 'labels/x'), {'name': 'x'})
            self.assertEqual(get.call_args.args[0], inbound.GMAIL + 'labels/x')
        with patch.object(inbound, 'gmail_get', side_effect=[{'messages': [{'id': 'x'}], 'nextPageToken': 'p'}, {'messages': [{'id': 'y'}]}]) as get:
            self.assertEqual(list(inbound.message_refs(AUTH, {'labelIds': [LABEL]})), [{'id': 'x'}, {'id': 'y'}])
            self.assertEqual(get.call_args.args[2]['pageToken'], 'p')
        with patch.object(inbound, 'gmail_get', return_value={}):
            self.assertEqual(list(inbound.message_refs(AUTH, {'q':'test'})), [])
        for pages in ([{'messages': 'bad'}], [{'nextPageToken': 8}], [{'nextPageToken': 'a'}, {'nextPageToken': 'a'}]):
            with patch.object(inbound, 'gmail_get', side_effect=pages), self.assertRaises(ValueError):
                list(inbound.message_refs(AUTH, {}))
        with patch.object(inbound, 'gmail_get', side_effect=not_found()):
            self.assertIsNone(inbound.optional_get(AUTH, 'messages/x'))
        with patch.object(inbound, 'gmail_get', side_effect=HTTPError('', 403, '', {}, None)), self.assertRaises(HTTPError):
            inbound.optional_get(AUTH, 'messages/x')

    def test_state_format_and_backfill(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'state.json'
            state = inbound.get_state(path, NOW)
            self.assertEqual(state['since'], NOW - inbound.BACKFILL)
            path.write_text(json.dumps(state))
            self.assertEqual(inbound.get_state(path, NOW), state)
            for invalid in ({'since': 'bad'}, {'since': NOW + 1}, {'done': 'bad'}, {'emails': []}):
                path.write_text(json.dumps({**state, **invalid}))
                with self.assertRaises(ValueError):
                    inbound.get_state(path, NOW)


class MessageTest(unittest.TestCase):
    def test_related_scope_and_rfc_header(self):
        msg = fixture('x', sender=CUSTOMER, extra_headers={'Auto-Submitted':'no'})
        data, timestamp = inbound.eligible(msg, 'x', LABEL, set(), {CUSTOMER}, {})
        self.assertEqual(data['fromEmail'], CUSTOMER)
        self.assertEqual(data['rfcMessageId'], '<mock@example.invalid>')
        self.assertEqual(data['autoSubmitted'], 'no')
        self.assertEqual(timestamp, NOW - 60)
        self.assertEqual(data['receivedAt'], '2026-12-18T23:59:00.000Z')
        self.assertIsNone(inbound.eligible(msg, 'x', LABEL, set(), set(), {}))
        self.assertIsNotNone(inbound.eligible(msg, 'x', LABEL, {'thread1'}, set(), {}))
        self.assertEqual(inbound.eligible(msg, 'x', LABEL, set(), set(), {'thread1':'sent1'})[0]['relatedMessageId'], 'sent1')
        labeled = fixture('x', sender='unknown@example.invalid', labels=[LABEL], recipient='other@example.invalid', extra_headers={'Message-ID':'unsafe ref'})
        self.assertNotIn('rfcMessageId', inbound.eligible(labeled, 'x', LABEL, set(), set(), {})[0])
        self.assertIsNone(inbound.eligible(fixture('x', recipient='other@example.invalid'), 'x', LABEL, set(), {CUSTOMER}, {}))
        delivered = fixture('x', recipient='other@example.invalid', extra_headers={'Delivered-To':inbound.OWNER})
        self.assertIsNotNone(inbound.eligible(delivered, 'x', LABEL, set(), {CUSTOMER}, {}))

    def test_excludes_own_automated_and_trash(self):
        fixtures = [fixture('x', sender=inbound.OWNER), fixture('x', sender='forms-receipts-noreply@google.com'),
                    fixture('x', sender='mailer-daemon@example.invalid'), fixture('x', extra_headers={'Auto-Submitted':'auto-generated'}),
                    fixture('x', extra_headers={'From':'invalid-address'}), fixture('x', labels=['SENT']), fixture('x', labels=['SPAM'])]
        for message in fixtures:
            self.assertIsNone(inbound.eligible(message, 'x', LABEL, {'thread1'}, {CUSTOMER}, {}))
        for message in ({**fixture('x'), 'id':'changed'}, {**fixture('x'), 'threadId':'bad id'}, {**fixture('x'), 'labelIds':'bad'}, {**fixture('x'), 'labelIds':[None]}):
            with self.assertRaises(ValueError):
                inbound.eligible(message, 'x', LABEL, {'thread1'}, {CUSTOMER}, {})

    def test_mime_text_html_and_attachments(self):
        plain = body_part('こんにちは')
        html = body_part('<head>秘密のヘッダ</head><div>ご相談<br>内容&amp;詳細</div><script>秘密のJS</script><style>秘密CSS</style>', 'text/html')
        attachment = body_part('添付内容', filename='example.txt')
        attached_body = {'mimeType':'text/plain','body':{'attachmentId':'internalAttachmentId'}}
        attached_disposition = body_part('添付内容', headers=[{'name':'Content-Disposition','value':'attachment; filename="abc"'}])
        for item in (attachment, attached_body, attached_disposition, {'mimeType':'message/rfc822'}, {'mimeType':'image/png'}, {'mimeType':'text/plain'}):
            self.assertEqual(inbound.text_parts(item), ('', ''))
        alternative = {'mimeType':'multipart/alternative', 'parts':[plain, html]}
        plain_text, html_text = inbound.text_parts(alternative)
        self.assertEqual(plain_text, 'こんにちは')
        self.assertIn('ご相談\n内容&詳細', html_text)
        self.assertNotIn('秘密', html_text)
        mixed = {'mimeType':'multipart/mixed','parts':[alternative,attachment,body_part('<p>別の段落</p>', 'text/html')]}
        combined, secondary = inbound.text_parts(mixed)
        self.assertIn('こんにちは', combined)
        self.assertIn('別の段落', combined)
        self.assertNotIn('添付内容', combined)
        self.assertNotIn('ご相談', combined)
        self.assertEqual(secondary, '')
        self.assertIn('ご相談', inbound.text_parts({'mimeType':'multipart/related','parts':[html, attachment]})[1])
        empty_alt = {'mimeType':'multipart/alternative','parts':[]}
        self.assertEqual(inbound.text_parts(empty_alt), ('', ''))
        wrong_charset = body_part('確認', headers=[{'name':'Content-Type','value':'text/plain; charset=invalid-charset'}])
        self.assertEqual(inbound.text_parts(wrong_charset), ('確認', ''))
        jp = {'mimeType':'text/plain', 'headers':[{'name':'Content-Type','value':'text/plain; charset="iso-2022-jp"'}],
              'body':{'data':urlsafe_b64encode('日本語'.encode('iso-2022-jp')).decode()}}
        self.assertEqual(inbound.text_parts(jp), ('日本語', ''))
        self.assertEqual(inbound.limit_text('😀😀', 3), '😀')
        self.assertEqual(inbound.decoded_header('=?utf-8?b?5pel5pys6Kqe?='), '日本語')
        self.assertEqual(inbound.decoded_header('=?bad-charset?b?5pel?='), '=?bad-charset?b?5pel?=')


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.private = Path(self.tmp.name)
        self.secret_file = self.private / 'gmail-inbound-secret'
        self.secret_file.write_text(SECRET)
        self.secret_file.chmod(0o600)
        self.settings = {'gmail_enabled': True, 'gmail_inbound_secret_file': str(self.secret_file), 'gmail_label_id': LABEL}
        self.state_path = self.private / 'gmail-inbound-state.json'
        self.receipts = []
        self.calls = []
        self.fail_on = None
        self.now = NOW
        self.messages = {
            'mlabel': fixture('mlabel', sender='new@example.invalid', labels=[LABEL], at=NOW-inbound.BACKFILL-60),
            'mthread': fixture('mthread', thread_id='known-thread', sender='known@example.invalid'),
            'mold': fixture('mold', thread_id='known-thread', at=NOW-inbound.BACKFILL-60),
            'mrelated': fixture('mrelated', thread_id='legacy-thread', sender='legacy@example.invalid'),
            'mfrom': fixture('mfrom'),
            'mspam': fixture('mspam', labels=['SPAM']),
            'mautomatic': fixture('mautomatic', sender='drive-shares-dm-noreply@google.com', labels=[LABEL]),
            'mwrongrecipient': fixture('mwrongrecipient', recipient='other@example.invalid'),
            'mchanged': fixture('mchanged', labels=[LABEL], sender='new@example.invalid'),
            'mignored': fixture('mignored', labels=[LABEL]),
            'mdeletedfull': fixture('mdeletedfull', labels=[LABEL]),
            'moldchanged': fixture('moldchanged', labels=[LABEL], at=NOW-inbound.BACKFILL-100),
        }

    def fake_gmail(self, headers, resource, params=()):
        self.assertEqual(headers, AUTH)
        self.calls.append((resource, dict(params)))
        if resource == 'labels/' + LABEL:
            return {'name': inbound.LABEL_NAME}
        if resource == 'messages/old-sent':
            self.assertEqual(params['format'], 'minimal')
            return {'id':'old-sent','threadId':'legacy-thread'}
        if resource == 'messages/deleted-sent':
            raise not_found()
        if resource == 'threads/known-thread':
            return {'messages': [{'id':'mthread'}, {'id':'mold'}, {'id':'outgoing','labelIds':['SENT']}, {'id':'bad id'}]}
        if resource == 'threads/legacy-thread':
            return {'messages': [{'id':'mrelated'}]}
        if resource == 'threads/deleted-thread':
            raise not_found()
        if resource == 'messages':
            if 'labelIds' in params:
                self.assertEqual(params['labelIds'], [LABEL])
                return {'messages':[{'id': key} for key in ['mlabel','mautomatic','mchanged','mignored','mdeletedfull','moldchanged','mdeleted','bad id']]}
            query = params['q']
            self.assertIn(f'from:"{CUSTOMER}"', query)
            self.assertIn(f'to:{inbound.OWNER}', query)
            if params.get('pageToken'):
                return {'messages':[{'id':'mfrom'}, {'id':'mwrongrecipient'}, {'id':'mspam'}, {'id':'bad%id'}]}
            return {'nextPageToken':'more','messages':[{'id':'mthread'}]}
        message_id = resource.split('/')[1]
        if message_id == 'mdeleted' or (message_id == 'mdeletedfull' and params['format']=='full'):
            raise not_found()
        if message_id == 'mchanged' and params['format']=='full':
            return {**self.messages[message_id], 'labelIds':['INBOX']}
        if message_id == 'moldchanged' and params['format']=='full':
            return {**self.messages[message_id], 'labelIds':['INBOX']}
        return self.messages[message_id]

    def fake_post(self, secret, data):
        self.assertEqual(secret, SECRET)
        if data['action'] == 'targets':
            return {'ok':True,'threadIds':['known-thread','deleted-thread'],'messageIds':['old-sent','deleted-sent'],'emails':[CUSTOMER]}
        message = data['message']
        if message['id'] == self.fail_on:
            raise OSError('接続エラー 本文をログに出さない')
        if message['id'] == 'mignored':
            return {'ok':True,'ignored':True}
        if message['id'] == 'moldchanged':
            self.fail('対象外の古い本文が送信されました')
        self.receipts.append(message)
        return {'ok':True,'id':'contact-' + message['id'],'created':True}

    def run_mocked(self):
        with patch.object(inbound, 'post', side_effect=self.fake_post), patch.object(inbound, 'authenticate', return_value=AUTH), \
                patch.object(inbound, 'gmail_get', side_effect=self.fake_gmail), patch.object(inbound.time, 'time', return_value=self.now):
            return inbound.run(self.private, self.settings)

    def test_only_selected_inquiries_and_retry_cursor(self):
        self.fail_on = 'mrelated'
        self.assertEqual(self.run_mocked(), 1)
        state = json.loads(self.state_path.read_text())
        self.assertEqual(state['emails'], {})  # 部分失敗で成功時刻カーソルは進まない
        self.assertEqual(state['sent_threads'], {'old-sent':'legacy-thread'})
        done = set(state['done'])
        self.assertIn('mlabel', done)
        self.assertIn('mold', state['old'])
        self.assertEqual(self.state_path.stat().st_mode & 0o777, 0o600)
        self.fail_on = None
        self.assertEqual(self.run_mocked(), 0)
        self.assertEqual({message['id'] for message in self.receipts}, {'mlabel','mthread','mrelated','mfrom'})
        self.assertEqual(len(self.receipts), 4)
        related = next(message for message in self.receipts if message['id']=='mrelated')
        self.assertEqual(related['relatedMessageId'], 'old-sent')
        self.assertEqual(related['body'], '問い合わせ本文（合成データ）')
        self.assertFalse(any(resource == 'messages/mold' and params['format']=='full' for resource, params in self.calls))
        self.assertFalse(any(resource == 'messages/outgoing' for resource, _ in self.calls))
        self.assertFalse(any(resource == 'messages/mwrongrecipient' and params['format']=='full' for resource, params in self.calls))
        self.assertNotIn(CUSTOMER, self.state_path.read_text())
        self.assertNotIn('問い合わせ本文', self.state_path.read_text())
        self.calls.clear()
        self.now += 86400 * 60  # 長期停止後も前回成功時刻から補完
        self.assertEqual(self.run_mocked(), 0)
        expected_after = NOW - inbound.OVERLAP
        self.assertTrue(any(resource=='messages' and f'after:{expected_after}' in params.get('q','') for resource, params in self.calls))
        self.assertFalse(any(resource=='messages/old-sent' for resource, _ in self.calls))
        self.assertEqual(len(self.receipts), 4)

    def test_labeled_old_can_be_selected_later(self):
        self.assertEqual(self.run_mocked(), 0)
        self.messages['mold']['labelIds'] = [LABEL]
        original = self.fake_gmail
        def label_old(headers, resource, params=()):
            result = original(headers, resource, params)
            if resource == 'messages' and 'labelIds' in params:
                result['messages'].append({'id':'mold'})
            return result
        with patch.object(self, 'fake_gmail', side_effect=label_old):
            self.assertEqual(self.run_mocked(), 0)
        self.assertIn('mold', {message['id'] for message in self.receipts})

    def test_private_configuration_and_concurrency(self):
        with patch.object(inbound, 'sync') as sync:
            self.assertEqual(inbound.run(self.private, {}), 0)
            self.assertEqual(inbound.run(self.private, {'gmail_enabled': True}), 1)
            self.secret_file.chmod(0o644)
            self.assertEqual(inbound.run(self.private, self.settings), 1)
            self.secret_file.chmod(0o600)
            self.secret_file.write_text('short')
            self.assertEqual(inbound.run(self.private, self.settings), 1)
            self.secret_file.write_text(SECRET)
            with TemporaryDirectory() as other:
                elsewhere = Path(other) / 'key'
                elsewhere.write_text(SECRET)
                elsewhere.chmod(0o600)
                self.assertEqual(inbound.run(self.private, {**self.settings,'gmail_inbound_secret_file':str(elsewhere)}), 1)
            with patch.object(inbound.fcntl, 'flock', side_effect=BlockingIOError):
                self.assertEqual(inbound.run(self.private, self.settings), 0)
            sync.assert_not_called()

    def test_invalid_server_receipts_and_label(self):
        def invalid_receipt(secret, data):
            if data['action'] == 'targets':
                return self.fake_post(secret, data)
            return {'ok':True,'id':'bad id','created':False}
        with patch.object(inbound, 'post', side_effect=invalid_receipt), patch.object(inbound, 'authenticate', return_value=AUTH), \
                patch.object(inbound, 'gmail_get', side_effect=self.fake_gmail), patch.object(inbound.time, 'time', return_value=NOW):
            self.assertEqual(inbound.run(self.private, self.settings), 1)
            self.assertEqual(json.loads(self.state_path.read_text())['done'], [])
        with patch.object(inbound, 'post', side_effect=self.fake_post), patch.object(inbound, 'authenticate', return_value=AUTH), \
                patch.object(inbound, 'gmail_get', return_value={'name':'他のラベル'}):
            self.assertEqual(inbound.run(self.private, self.settings), 1)
        self.assertEqual(inbound.run(self.private, {**self.settings,'gmail_label_id':'INBOX'}), 1)


if __name__ == '__main__':
    unittest.main()
