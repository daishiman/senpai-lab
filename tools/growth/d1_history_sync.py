"""ローカル履歴DBの差分を非公開のCloudflare D1へ再送可能な形で同期する。"""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import fcntl
from http.client import HTTPException
import json
from pathlib import Path
import re
import sqlite3
import sys
from urllib.request import Request, urlopen


TABLES = {
    'daily_aggregates': ('day', 'origin', 'scope'),
    'analyses': ('end', 'origin', 'kind'),
    'monitor_snapshots': ('kind', 'record_key'),
}
DATABASE_ID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')


def save_checkpoint(checkpoint, database_id, progress):
    # 同期中のプロセスはロックで直列化し、完了した進捗をまとめて置き換える。
    temporary = checkpoint.with_suffix('.tmp')
    temporary.touch(mode=0o600, exist_ok=True)
    temporary.chmod(0o600)
    temporary.write_text(json.dumps({'database_id': database_id, 'updated_at': max(progress.values()), 'tables': progress}) + '\n')
    temporary.replace(checkpoint)


def sync_history(history, account, database_id, token, opener, *, full=False):
    """差分を再送可能にする。復元後は full=True でMacの既知行を全件再送する。"""
    if not isinstance(database_id, str) or not DATABASE_ID.fullmatch(database_id):
        raise ValueError('分析D1のIDが不正です')
    history = Path(history)
    checkpoint = history / 'd1-sync.json'
    # 定期同期と手動の復元後同期が同時に進捗を書かないようにする。
    with (history / 'd1-sync.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        progress = dict.fromkeys(TABLES, '')
        if full:
            # 中断しても次の日次同期で全件再送を再開できる。
            save_checkpoint(checkpoint, database_id, progress)
        elif checkpoint.is_file():
            state = json.loads(checkpoint.read_text())
            if state.get('database_id') == database_id:
                progress = {table: state.get('tables', {}).get(table, state['updated_at']) for table in TABLES}
        endpoint = f'https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{database_id}/query'
        path = history / 'analytics-history.sqlite3'
        sync_tables(path, endpoint, token, opener, progress)
        save_checkpoint(checkpoint, database_id, progress)


def sync_tables(path, endpoint, token, opener, progress):
    # 同期開始以降の新規行は次回の対象とし、終了が書き込み量に依存しないようにする。
    cutoff = datetime.now(timezone.utc).isoformat()
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        for table, keys in TABLES.items():
            last_sync = progress[table]
            since = (datetime.fromisoformat(last_sync) - timedelta(hours=1)).isoformat() if last_sync else ''
            columns = (*keys, 'payload_json', 'updated_at')
            names = ','.join(columns)
            placeholders = ','.join('?' for _ in columns)
            sql = f'INSERT INTO {table}({names}) VALUES({placeholders}) ON CONFLICT({",".join(keys)}) DO UPDATE SET payload_json=excluded.payload_json,updated_at=excluded.updated_at WHERE excluded.updated_at > {table}.updated_at OR (excluded.updated_at = {table}.updated_at AND excluded.payload_json != {table}.payload_json)'
            # Cloudflare側専用の記録は、Macへの取り込みがあっても書き戻さない。
            where = 'updated_at > ? AND updated_at <= ?'
            if table == 'monitor_snapshots':
                where += " AND kind NOT IN ('cloudflare_health','deployment_restore','cloudflare_official')"
            order = ','.join(('updated_at', *keys))
            after = (since, *('' for _ in keys))
            placeholders_after = ','.join('?' for _ in after)
            select = f'SELECT {names} FROM {table} WHERE {where} AND ({order}) > ({placeholders_after}) ORDER BY {order} LIMIT 25'
            # 1バッチの読取りを完了してから送信するため、ネットワーク待ちの間SQLiteをロックしない。
            while batch := db.execute(select, (since, cutoff, *after)).fetchall():
                payload = [{'sql': sql, 'params': list(row)} for row in batch]
                request = Request(endpoint, data=json.dumps({'batch': payload}, ensure_ascii=False).encode(), method='POST', headers={
                    'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
                })
                with opener(request, timeout=30) as response:
                    result = json.load(response)
                if not result.get('success') or len(result.get('result', [])) != len(batch) or not all(item.get('success') for item in result['result']):
                    raise ValueError('分析D1への同期に失敗しました')
                after = (batch[-1][-1], *batch[-1][:-2])
                progress[table] = max(progress[table], batch[-1][-1])


def main():
    """分析D1を復元した後にだけ、非公開の既存設定で履歴を全件再同期する。"""
    from admin_analytics import load_sync_credentials

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument('--full-resync', action='store_true', required=True)
    parser.add_argument('--config', type=Path, default=Path.home() / '.senpai-lab/admin-analytics.json')
    parser.add_argument('--repo-root', type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    try:
        root = args.repo_root.resolve()
        config, token = load_sync_credentials(args.config, root, 'https://senpai-lab.com')
        sync_history(root / 'knowledge/local', config['account_id'], config['history_database_id'], token, urlopen, full=True)
    except (OSError, HTTPException, ValueError, KeyError, TypeError, sqlite3.Error):
        print('分析履歴の全件再同期に失敗しました。設定と同期状況を確認してください。', file=sys.stderr)
        return 1
    print('分析履歴の全件再同期を完了しました。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
