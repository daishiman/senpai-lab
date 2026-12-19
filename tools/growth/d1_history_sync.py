"""ローカル履歴DBの差分を非公開のCloudflare D1へ再送可能な形で同期する。"""
import json
from datetime import datetime, timedelta
from pathlib import Path
import re
import sqlite3
from urllib.request import Request


TABLES = {
    'daily_aggregates': ('day', 'origin', 'scope'),
    'analyses': ('end', 'origin', 'kind'),
    'monitor_snapshots': ('kind', 'record_key'),
}
DATABASE_ID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')


def sync_history(history, account, database_id, token, opener):
    """同じキーは最新の内容に更新する。通信途中の失敗時は次回同じ差分を再送する。"""
    if not isinstance(database_id, str) or not DATABASE_ID.fullmatch(database_id):
        raise ValueError('分析D1のIDが不正です')
    history = Path(history)
    path = history / 'analytics-history.sqlite3'
    checkpoint = history / 'd1-sync.json'
    last_sync = ''
    if checkpoint.is_file():
        state = json.loads(checkpoint.read_text())
        if state.get('database_id') == database_id:
            last_sync = state['updated_at']
    # 日次収集と監視の書き込みが並行しても拾えるよう、前回の境界付近を再同期する。
    since = (datetime.fromisoformat(last_sync) - timedelta(hours=1)).isoformat() if last_sync else ''
    endpoint = f'https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{database_id}/query'
    newest = last_sync
    with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True) as db:
        for table, keys in TABLES.items():
            columns = (*keys, 'payload_json', 'updated_at')
            names = ','.join(columns)
            placeholders = ','.join('?' for _ in columns)
            sql = f'INSERT INTO {table}({names}) VALUES({placeholders}) ON CONFLICT({",".join(keys)}) DO UPDATE SET payload_json=excluded.payload_json,updated_at=excluded.updated_at WHERE excluded.updated_at >= {table}.updated_at'
            records = db.execute(f'SELECT {names} FROM {table} WHERE updated_at > ? ORDER BY updated_at', (since,))
            while batch := records.fetchmany(25):
                payload = [{'sql': sql, 'params': list(row)} for row in batch]
                request = Request(endpoint, data=json.dumps({'batch': payload}, ensure_ascii=False).encode(), method='POST', headers={
                    'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
                })
                with opener(request, timeout=30) as response:
                    result = json.load(response)
                if not result.get('success') or len(result.get('result', [])) != len(batch) or not all(item.get('success') for item in result['result']):
                    raise ValueError('分析D1への同期に失敗しました')
                newest = max(newest, batch[-1][-1])
    temporary = checkpoint.with_suffix('.tmp')
    temporary.write_text(json.dumps({'database_id': database_id, 'updated_at': newest}) + '\n')
    temporary.chmod(0o600)
    temporary.replace(checkpoint)
