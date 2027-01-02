"""日次集計の要約を管理者の業務Gmailへ送る。"""

from base64 import urlsafe_b64encode
from email.message import EmailMessage
from http.client import HTTPException
import json
import os
from pathlib import Path
import sys
from urllib.error import URLError
from integration_http import google_gmail_headers, request_json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'monitoring'))
from monitor_common import write_json


OWNER = 'manjumoto.daishi@senpai-lab.com'
SCOPES = ('https://www.googleapis.com/auth/gmail.send', 'https://www.googleapis.com/auth/userinfo.email')


def summary(day, detail, insights):
    lines = [f'senpai-lab 日次集計 {day}', '', detail, '']
    if insights:
        trend = insights['trend']
        for date_key, title, metrics in (
            ('ga_end', 'GA4', (('sessions', 'セッション'), ('active_users', 'アクティブユーザー'), ('views', '閲覧数'))),
            ('search_end', 'Search Console', (('impressions', '表示回数'), ('clicks', 'クリック数'))),
        ):
            end = trend[date_key]
            lines.append(f'{title}（{end}）')
            for key, label in metrics:
                value = trend[key][trend['days'].index(end)] if end in trend['days'] else None
                lines.append(f'{label} {int(value):,}' if value is not None else f'{label} 取得行なし')
            lines.append('')
        waiting = insights.get('owner_interviews', [])
        if waiting:
            lines.extend([f'本人ヒアリング（回答・公開確認待ち） {len(waiting)}件',
                          'https://senpai-lab.com/admin/analytics/?view=actions#owner-interviews', ''])
    lines.extend(['管理者画面', 'https://senpai-lab.com/admin/analytics/'])
    return '\n'.join(lines)


def authenticate(private):
    credentials = json.loads((private / 'google-contact-gmail-user.json').read_text())
    return google_gmail_headers(credentials, SCOPES, OWNER, request_json)


def deliver(headers, day, body):
    message = EmailMessage()
    message['From'] = OWNER
    message['To'] = OWNER
    message['Subject'] = f'[senpai-lab] 日次アクセス集計 {day}'
    message.set_content(body)
    raw = urlsafe_b64encode(message.as_bytes()).decode('ascii')
    response = request_json('https://gmail.googleapis.com/gmail/v1/users/me/messages/send',
                            {**headers, 'Content-Type': 'application/json'}, json.dumps({'raw': raw}).encode())
    message_id = response.get('id')
    if not message_id:
        raise ValueError('Gmail受付IDなし')
    return message_id


def marker_status(marker):
    try:
        data = json.loads(marker.read_text())
    except (OSError, ValueError):
        return None
    return data.get('status') if isinstance(data, dict) else None


def notify(private, day, detail, insights):
    """同日の再集計で重複送信しない。結果不明なら管理者が送信済みを確認する。

    戻り値は次の3つ。
    'sent': 送信済み。
    'pending': 送信結果の確認待ち。再送しない。管理者が送信済みを確認する。
    'failed': 送信前に失敗した。目印を作っていないので再試行できる。
    """
    marker = private / f'analytics-mail-{day}.json'
    if marker.exists():
        return 'sent' if marker_status(marker) == '送信済み' else 'pending'
    claimed = False
    try:
        body = summary(day, detail, insights)
        headers = authenticate(private)
        # 複数のプロセスが同日に実行されても1件だけ送信する。
        try:
            fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            return 'pending'
        claimed = True
        with os.fdopen(fd, 'w') as claim:
            claim.write('{"status":"送信確認待ち"}\n')
        message_id = deliver(headers, day, body)
        write_json(marker, {'status': '送信済み', 'message_id': message_id})
        print('日次集計のGmail通知を送信しました。', flush=True)
        return 'sent'
    except (OSError, HTTPException, ValueError, URLError, KeyError, TypeError, IndexError):
        print('日次集計のGmail通知に失敗しました。送信状況と認証を確認してください。', flush=True)
        return 'pending' if claimed else 'failed'
