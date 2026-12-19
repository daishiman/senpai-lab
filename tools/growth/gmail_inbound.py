"""業務Gmailの問い合わせ関連だけを読み取り、管理画面の受信APIへ同期する。"""

import base64
from datetime import datetime, timezone
from email.header import decode_header, make_header
from email.utils import getaddresses
import fcntl
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, HTTPRedirectHandler, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'monitoring'))
from monitor_common import PRIVATE, write_json


OWNER = 'manjumoto.daishi@senpai-lab.com'
API = 'https://senpai-lab.com/api/contact/gmail-inbound'
GMAIL = 'https://gmail.googleapis.com/gmail/v1/users/me/'
LABEL_NAME = 'senpai-lab/お問い合わせ'
SCOPES = ('https://www.googleapis.com/auth/gmail.readonly', 'https://www.googleapis.com/auth/userinfo.email')
EXCLUDED = {'SENT', 'DRAFT', 'TRASH', 'SPAM'}
ID = re.compile(r'[A-Za-z0-9_-]{1,300}')
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
RFC_ID = re.compile(r'<[^<>\s\x00-\x1f\x7f]{1,500}>')
AUTOMATED = re.compile(r'(?:^|[-_.+])no[-_.]?reply(?:[@+._-])|^(?:mailer-daemon|postmaster|notifications?)[@+]', re.I)
METADATA_HEADERS = ('From', 'To', 'Cc', 'Bcc', 'Delivered-To', 'X-Original-To', 'Subject', 'Auto-Submitted', 'Message-ID')
BACKFILL = 30 * 86400
OVERLAP = 300


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # 共有秘密やOAuthトークンを別の接続先に転送しない。
        return None


def request_json(url, headers, data=None):
    opener = build_opener(NoRedirect())
    with opener.open(Request(url, headers=headers, data=data), timeout=25) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise ValueError('API応答形式が不正')
    return result


def authenticate(private):
    credentials = json.loads((private / 'google-contact-gmail-reader-user.json').read_text())
    if credentials.get('type') != 'authorized_user' or set(credentials.get('scopes', ())) != set(SCOPES):
        raise ValueError('Gmail読み取り専用認証が必要')
    fields = {key: credentials[key] for key in ('client_id', 'client_secret', 'refresh_token')}
    fields.update(grant_type='refresh_token', scope=' '.join(SCOPES))
    token = request_json('https://oauth2.googleapis.com/token', {'Content-Type': 'application/x-www-form-urlencoded'},
                         urlencode(fields).encode())['access_token']
    if not isinstance(token, str) or not token:
        raise ValueError('読み取り認証に失敗')
    headers = {'Authorization': 'Bearer ' + token}
    identity = request_json('https://www.googleapis.com/oauth2/v2/userinfo', headers)
    if identity.get('email', '').lower() != OWNER or identity.get('verified_email') is not True:
        raise ValueError('業務Gmailの確認に失敗')
    return headers


def gmail_get(headers, resource, params=()):
    query = urlencode(params, doseq=True)
    return request_json(GMAIL + resource + ('?' + query if query else ''), headers)


def optional_get(headers, resource, params=()):
    try:
        return gmail_get(headers, resource, params)
    except HTTPError as error:
        if error.code != 404:
            raise
        # メールやスレッドが削除された場合。他の同期対象の確認は継続する。
        return None


def post(secret, data):
    headers = {'Content-Type': 'application/json', 'X-Contact-Gmail-Inbound-Secret': secret}
    result = request_json(API, headers, json.dumps(data, ensure_ascii=False).encode())
    if result.get('ok') is not True:
        raise ValueError('問い合わせ受信APIが受付を確認できない')
    return result


def valid_id(value):
    return isinstance(value, str) and bool(ID.fullmatch(value))


def valid_email(value):
    return isinstance(value, str) and len(value) <= 254 and bool(EMAIL.fullmatch(value))


def get_targets(secret):
    result = post(secret, {'action': 'targets'})
    threads, sent, emails = (result[key] for key in ('threadIds', 'messageIds', 'emails'))
    if not all(isinstance(values, list) for values in (threads, sent, emails)):
        raise ValueError('連携対象の応答形式が不正')
    return ({value for value in threads if valid_id(value)},
            {value for value in sent if valid_id(value)},
            {value.lower() for value in emails if valid_email(value) and value.lower() != OWNER})


def get_state(path, now):
    if not path.exists():
        return {'since': now - BACKFILL, 'done': [], 'old': [], 'emails': {}, 'sent_threads': {}}
    state = json.loads(path.read_text())
    if (type(state.get('since')) is not int or state['since'] > now
            or not all(isinstance(state.get(key), list) for key in ('done', 'old'))
            or not all(isinstance(state.get(key), dict) for key in ('emails', 'sent_threads'))):
        raise ValueError('Gmail同期状態の形式が不正')
    return state


def message_refs(headers, params):
    """検索結果の全ページを取得する。メール本文はまだ取得しない。"""
    seen_pages = set()
    page_token = None
    while True:
        page = dict(params, maxResults=500)
        if page_token:
            page['pageToken'] = page_token
        reply = gmail_get(headers, 'messages', page)
        if not isinstance(reply.get('messages', []), list):
            raise ValueError('検索結果の形式が不正')
        yield from reply.get('messages', [])
        page_token = reply.get('nextPageToken')
        if not page_token:
            return
        if page_token in seen_pages or not isinstance(page_token, str):
            raise ValueError('検索結果のページが循環')
        seen_pages.add(page_token)


def email_key(email):
    return hashlib.sha256(email.encode()).hexdigest()


def discover(headers, label_id, threads, sent, emails, state, now):
    """ラベル、既知メールアドレス、既知スレッドだけを検索する。"""
    candidates = {}
    # 明示ラベルは後から過去のメールに付けても同期できるよう、日時を限定しない。
    for item in message_refs(headers, {'labelIds': [label_id]}):
        if valid_id(item.get('id')):
            candidates[item['id']] = True

    resolved = state['sent_threads']
    related = {}
    for message_id in sorted(sent):
        if not valid_id(resolved.get(message_id)):
            sent_message = optional_get(headers, 'messages/' + message_id, {'format': 'minimal'})
            if sent_message and valid_id(sent_message.get('threadId')):
                resolved[message_id] = sent_message['threadId']
        if valid_id(resolved.get(message_id)):
            related[resolved[message_id]] = message_id
    state['sent_threads'] = {key: value for key, value in resolved.items() if key in sent}
    for thread_id in sorted(threads | related.keys()):
        thread = optional_get(headers, 'threads/' + thread_id, {'format': 'minimal'})
        if thread:
            for item in thread.get('messages', []):
                if valid_id(item.get('id')) and not EXCLUDED.intersection(item.get('labelIds', [])):
                    candidates.setdefault(item['id'], False)

    # 既知のフォーム連絡者を20件ずつ検索する。業務宛の受信のみで、全メール検索はしない。
    addresses = sorted(emails)
    for offset in range(0, len(addresses), 20):
        group = addresses[offset:offset + 20]
        sender_query = ' '.join(f'from:"{address}"' for address in group)
        start = min(state['emails'].get(email_key(address), max(state['since'], now - BACKFILL)) for address in group)
        query = (f'after:{start - OVERLAP} {{{sender_query}}} '
                 f'{{to:{OWNER} deliveredto:{OWNER}}} -in:sent -in:drafts -in:spam -in:trash')
        for item in message_refs(headers, {'q': query}):
            if valid_id(item.get('id')):
                candidates.setdefault(item['id'], False)
    return candidates, related


def header_values(payload):
    return {header['name'].lower(): header['value'] for header in payload.get('headers', [])
            if isinstance(header.get('name'), str) and isinstance(header.get('value'), str)}


def addresses(value):
    return [(name, address.lower()) for name, address in getaddresses([value]) if valid_email(address)]


def decoded_header(value):
    try:
        return str(make_header(decode_header(value)))
    except (ValueError, UnicodeError, LookupError):
        return value


def limit_text(value, length):
    # D1側はJavaScriptのUTF-16単位で検査する。絵文字の途中では切断しない。
    return value.encode('utf-16-le', errors='replace')[:length * 2].decode('utf-16-le', errors='ignore')


class HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text = []
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'head'):
            self.ignored += 1
        elif not self.ignored and tag in ('br', 'p', 'div', 'li', 'tr', 'blockquote'):
            self.text.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'head') and self.ignored:
            self.ignored -= 1

    def handle_data(self, data):
        if not self.ignored:
            self.text.append(data)


def text_parts(payload):
    content_type = payload.get('mimeType', '')
    headers = header_values(payload)
    body = payload.get('body', {})
    # 添付部分および転送メッセージは取り込まず、添付取得APIも呼び出さない。
    if (payload.get('filename') or headers.get('content-disposition', '').strip().lower().startswith('attachment')
            or body.get('attachmentId') or content_type.startswith('message/')):
        return '', ''
    if content_type.startswith('multipart/'):
        parts = [text_parts(part) for part in payload.get('parts', [])]
        if content_type == 'multipart/alternative':
            return (next((plain for plain, _ in parts if plain), ''), next((html for _, html in parts if html), ''))
        # mixed/relatedの独立部分を欠落させず、alternativeの重複表現だけを除く。
        if any(plain for plain, _ in parts):
            return '\n'.join(plain or html for plain, html in parts if plain or html), ''
        return '', '\n'.join(html for _, html in parts if html)
    if content_type not in ('text/plain', 'text/html') or not body.get('data'):
        return '', ''
    value = body['data']
    binary = base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))
    charset = re.search(r'charset\s*=\s*["\']?([^;"\'\s]+)', headers.get('content-type', ''), re.I)
    try:
        text = binary.decode(charset.group(1) if charset else 'utf-8', errors='replace')
    except LookupError:
        text = binary.decode('utf-8', errors='replace')
    if content_type == 'text/plain':
        return text, ''
    parser = HTMLText()
    parser.feed(text)
    parser.close()
    return '', ''.join(parser.text)


def eligible(meta, message_id, label_id, threads, emails, related):
    if meta.get('id') != message_id or not valid_id(meta.get('threadId')):
        raise ValueError('メール識別子の照合に失敗')
    labels = meta.get('labelIds', [])
    if not isinstance(labels, list) or not all(isinstance(label, str) for label in labels):
        raise ValueError('メールラベルの形式が不正')
    if EXCLUDED.intersection(labels):
        return None
    fields = header_values(meta.get('payload', {}))
    senders = addresses(fields.get('from', ''))
    if len(senders) != 1:
        return None
    name, sender = senders[0]
    automatic = fields.get('auto-submitted', '').strip().lower()
    if sender == OWNER or AUTOMATED.search(sender) or automatic not in ('', 'no'):
        return None
    recipients = {address for key in ('to', 'cc', 'bcc', 'delivered-to', 'x-original-to')
                  for _, address in addresses(fields.get(key, ''))}
    thread_id = meta['threadId']
    if label_id not in labels and thread_id not in threads and thread_id not in related and not (sender in emails and OWNER in recipients):
        return None
    received = datetime.fromtimestamp(int(meta['internalDate']) / 1000, tz=timezone.utc)
    message = {'id': message_id, 'threadId': thread_id, 'fromEmail': sender,
               'fromName': limit_text(decoded_header(name), 200), 'subject': limit_text(decoded_header(fields.get('subject', '')), 500),
               'receivedAt': received.isoformat(timespec='milliseconds').replace('+00:00', 'Z'), 'labels': labels}
    if automatic:
        message['autoSubmitted'] = automatic
    reference = fields.get('message-id', '').strip()
    if RFC_ID.fullmatch(reference):
        message['rfcMessageId'] = reference
    if thread_id in related:
        message['relatedMessageId'] = related[thread_id]
    return message, int(received.timestamp())


def sync(private, settings, secret, path, state, now):
    label_id = settings['gmail_label_id']
    if not isinstance(label_id, str) or not re.fullmatch(r'Label_\d+', label_id):
        raise ValueError('問い合わせ用ラベルIDが不正')
    threads, sent, emails = get_targets(secret)
    headers = authenticate(private)
    if gmail_get(headers, 'labels/' + label_id).get('name') != LABEL_NAME:
        raise ValueError('問い合わせ用ラベルが一致しない')
    candidates, related = discover(headers, label_id, threads, sent, emails, state, now)
    done, old = set(state['done']), set(state['old'])
    count = 0
    try:
        for message_id, selected_by_label in candidates.items():
            if message_id in done or (message_id in old and not selected_by_label):
                continue
            meta = optional_get(headers, 'messages/' + message_id,
                                {'format': 'metadata', 'metadataHeaders': METADATA_HEADERS})
            if not meta:
                continue
            allowed = eligible(meta, message_id, label_id, threads, emails, related)
            if not allowed:
                continue
            message, received = allowed
            if received < state['since'] and label_id not in message['labels']:
                old.add(message_id)
                continue
            full = optional_get(headers, 'messages/' + message_id, {'format': 'full'})
            if not full:
                continue
            # 取得中にラベルや送信元などが変わっても、本文を送る直前に再確認する。
            allowed = eligible(full, message_id, label_id, threads, emails, related)
            if not allowed:
                continue
            message, received = allowed
            if received < state['since'] and label_id not in message['labels']:
                old.add(message_id)
                continue
            plain, html = text_parts(full.get('payload', {}))
            message['body'] = limit_text((plain or html).strip(), 10000)
            receipt = post(secret, {'action': 'ingest', 'message': message})
            if receipt.get('ignored') is True:
                continue
            if not valid_id(receipt.get('id')) or type(receipt.get('created')) is not bool:
                raise ValueError('Gmail受信の受付IDが不正')
            done.add(message_id)
            count += int(receipt['created'])
        # 完了した検索だけカーソルを進める。処理中の新着も重複時間幅で次回確認する。
        state['emails'] = {email_key(email): now for email in emails}
    finally:
        state['done'], state['old'] = sorted(done), sorted(old - done)
        write_json(path, state)
    if count:
        print(f'Gmail問い合わせ受信 {count} 件を同期しました。', flush=True)


def run(private, settings) -> int:
    """定期実行。失敗時に本文や認証情報をログへ出さず次回補完する。"""
    if settings.get('gmail_enabled') is not True:
        return 0
    try:
        path = Path(settings['gmail_inbound_secret_file']).expanduser().resolve(strict=True)
        if not path.is_relative_to(private.resolve()) or path.stat().st_mode & 0o077:
            raise ValueError('非公開の共有秘密ファイルが必要')
        secret = path.read_text().strip()
        if not re.fullmatch(r'[!-~]{32,256}', secret):
            raise ValueError('共有秘密の形式が不正')
        # 手動起動と定期実行の競合も排除する。
        fd = os.open(private / 'gmail-inbound.lock', os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(fd, 'w') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 0
            state_path = private / 'gmail-inbound-state.json'
            now = int(time.time())
            sync(private, settings, secret, state_path, get_state(state_path, now), now)
        return 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        print('Gmail受信同期に失敗しました。接続・認証と設定を確認し、次回に再試行します。', flush=True)
        return 1
