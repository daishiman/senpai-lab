#!/usr/bin/env python3
"""Mac停止中も、無料の定期CIから時間別計測を既存の非公開D1へ保管する。"""
import argparse
import base64
from datetime import datetime
import fcntl
import gzip
import io
import json
import os
from pathlib import Path
import sys

from hourly_measurements import ROOT, JST, ERRORS, collect, summarize, request_api
from monitor_common import PRIVATE, write_json

sys.path.insert(0, str(ROOT / 'tools/deployment'))
from cloudflare import Cloudflare, DATABASE, DATABASES, required

KIND = 'hourly_analytics'
ORIGIN = 'https://senpai-lab.com'
SCOPES = ['https://www.googleapis.com/auth/analytics.readonly', 'https://www.googleapis.com/auth/webmasters.readonly']
MAX_BODY = 2_000_000
MAX_ENCODED = 250_000
DB_BUDGET = 400_000_000
ACCOUNT_BUDGET = 4_000_000_000
PAGE = 100


def encode(record):
    data = json.dumps(record, ensure_ascii=False, allow_nan=False).encode()
    if len(data) > MAX_BODY:
        raise ValueError('観測の保存上限を超えました')
    body = base64.b64encode(gzip.compress(data, mtime=0)).decode('ascii')
    if len(body) > MAX_ENCODED:
        raise ValueError('圧縮した観測の保存上限を超えました')
    return json.dumps({'encoding': 'gzip+base64', 'body': body}, separators=(',', ':'))


def decode(payload):
    packet = json.loads(payload)
    if packet['encoding'] != 'gzip+base64' or len(packet['body']) > MAX_ENCODED:
        raise ValueError('観測の保存形式が不正です')
    with gzip.GzipFile(fileobj=io.BytesIO(base64.b64decode(packet['body'], validate=True))) as stream:
        data = stream.read(MAX_BODY + 1)
    if len(data) > MAX_BODY:
        raise ValueError('観測の展開上限を超えました')
    return json.loads(data)


def query(client, database, sql, *params):
    rows = client.request('POST', f'd1/database/{database}/query', {'sql': sql, 'params': list(params)})
    if len(rows) != 1 or rows[0].get('success') is not True:
        raise ValueError('時間別計測D1の応答を確認できません')
    return rows[0].get('results', [])


def verify_storage(client, database, *, writing):
    info = client.request('GET', f'd1/database/{database}')
    if info.get('uuid') != database or info.get('name') != DATABASES['ANALYTICS_HISTORY_DB'][2]:
        raise ValueError('既存の履歴DBを確認できません')
    if writing:
        databases = client.request('GET', 'd1/database?per_page=100')
        if (not isinstance(databases, list) or len(databases) >= 100
                or type(info.get('file_size')) is not int or info['file_size'] >= DB_BUDGET
                or any(type(item.get('file_size')) is not int for item in databases)
                or not any(item.get('uuid') == database for item in databases)
                or sum(item['file_size'] for item in databases) >= ACCOUNT_BUDGET):
            raise ValueError('無料枠を保全するため新規保存を停止します')


def save_remote(client, database, record):
    verify_storage(client, database, writing=True)
    key = record['checked_at']
    if record['origin'] != ORIGIN or datetime.fromisoformat(key).utcoffset() != datetime.now(JST).utcoffset():
        raise ValueError('観測対象または取得時刻が不正です')
    payload = encode(record)
    query(client, database, 'INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at) VALUES(?,?,?,?) ON CONFLICT(kind,record_key) DO NOTHING', KIND, key, payload, key)
    rows = query(client, database, 'SELECT payload_json FROM monitor_snapshots WHERE kind=? AND record_key=?', KIND, key)
    if len(rows) != 1 or decode(rows[0]['payload_json']) != record:
        raise ValueError('D1の保存結果が一致しません')
    return len(payload)


def import_remote(client, database, history):
    verify_storage(client, database, writing=False)
    folder = history / 'hourly-analytics'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    cursor_path = folder / 'remote-cursor.json'
    count = 0
    with (folder / 'run.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cursor = json.loads(cursor_path.read_text())['key'] if cursor_path.exists() else ''
        while True:
            rows = query(client, database, 'SELECT record_key,payload_json FROM monitor_snapshots WHERE kind=? AND record_key>? ORDER BY record_key LIMIT ?', KIND, cursor, PAGE)
            for row in rows:
                record = decode(row['payload_json'])
                key = row['record_key']
                at = datetime.fromisoformat(key)
                if record['origin'] != ORIGIN or record['checked_at'] != key or at.utcoffset() is None or key <= cursor:
                    raise ValueError('クラウド観測の識別情報が一致しません')
                stamp = at.astimezone(JST).strftime('%Y-%m-%d/%H%M%S-remote.json')
                path = folder / stamp
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                write_json(path, record)
                latest = folder / 'latest.json'
                if not latest.exists() or json.loads(latest.read_text())['checked_at'] <= key:
                    write_json(latest, summarize(record, path.relative_to(history)))
                cursor = key
                write_json(cursor_path, {'key': cursor})
                count += 1
            if len(rows) < PAGE:
                break
    return count


def sync_from_d1(history, config_path):
    if not config_path.is_file():
        return None
    from admin_analytics import load_sync_credentials
    try:
        config, token = load_sync_credentials(config_path, ROOT, ORIGIN)
        client = Cloudflare({'CLOUDFLARE_ACCOUNT_ID': config['account_id'], 'CLOUDFLARE_API_TOKEN': token})
        count = import_remote(client, config['history_database_id'], history)
        print(f'クラウド時間別計測を{count}件取り込みました。', flush=True)
        return count
    except (*ERRORS, EOFError):
        print('クラウド時間別計測の取り込みに失敗しました。次回再取得します。', file=sys.stderr, flush=True)
        return None


def cloud_run(env):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    payload = json.loads(env['SENPAI_HOURLY_GOOGLE'])
    info, config = payload['credentials'], payload['config']
    if config['origin'] != ORIGIN or set(info['scopes']) != set(SCOPES) or info['type'] != 'authorized_user':
        raise ValueError('読み取り専用のGoogle計測認証を確認してください')
    credentials = Credentials.from_authorized_user_info(info, scopes=SCOPES)
    credentials.refresh(Request())
    if not credentials.token:
        raise ValueError('Googleの読み取り認証を確認できません')
    catalog = json.loads((ROOT / 'site/src/data/interest.json').read_text(encoding='utf-8'))
    record = collect(config, datetime.now(JST), catalog, lambda _: lambda url, body: request_api(url, body, credentials.token))
    database = required(env, 'HISTORY_DATABASE_ID', DATABASE)
    size = save_remote(Cloudflare(env), database, record)
    summary = summarize(record, '')
    # 公開リポジトリのログには成否だけを出す。アクセス数や認証情報は表示しない。
    print(f'時間別計測D1: {summary["status"]}・保存 {size}バイト・報告 {len(summary["reports"])}種')
    return int(summary['status'] != 'ok')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--import-local', action='store_true')
    args = cli.parse_args()
    try:
        if args.import_local:
            return int(sync_from_d1(ROOT / 'knowledge/local', PRIVATE / 'admin-analytics.json') is None)
        return cloud_run(os.environ)
    except Exception as error:
        # 認証SDKの例外本文に接続情報が含まれる場合があるため例外型だけを記録する。
        print(f'時間別計測クラウド実行失敗（{type(error).__name__}）。', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
