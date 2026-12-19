#!/usr/bin/env python3
"""公式情報だけを非公開D1に保管し、Macの既存差分台帳に読み込む。"""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import fcntl
import gzip
import io
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from xml.etree import ElementTree
from zoneinfo import ZoneInfo
import zlib

import cloudflare_updates as updates

KIND = 'cloudflare_official'
MAX_ENCODED = 750_000  # D1の2 MB行制限とHTTP要求に十分な余裕を持たせる。
JST = ZoneInfo('Asia/Tokyo')
PAGE = 100
OBSERVATION_KEY = re.compile(r'observation:\d{4}-\d{2}-\d{2}:[a-z0-9-]+')


def pack_body(data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True).encode()
    if len(raw) > updates.MAX_BYTES:
        raise ValueError('公式本文が保存上限を超えた')
    encoded = base64.b64encode(gzip.compress(raw, mtime=0)).decode('ascii')
    if len(encoded) > MAX_ENCODED:
        raise ValueError('圧縮後の公式本文が保存上限を超えた')
    return {'encoding': 'gzip+base64', 'digest': updates.digest(data), 'size': len(raw), 'body': encoded}


def unpack_body(payload, expected):
    encoded = payload['body']
    if (payload.get('encoding') != 'gzip+base64' or payload.get('digest') != expected
            or not isinstance(encoded, str) or len(encoded) > MAX_ENCODED):
        raise ValueError('公式本文の保存形式が不正')
    with gzip.GzipFile(fileobj=io.BytesIO(base64.b64decode(encoded, validate=True))) as stream:
        raw = stream.read(updates.MAX_BYTES + 1)
    if len(raw) > updates.MAX_BYTES or len(raw) != payload['size']:
        raise ValueError('公式本文の展開サイズが不正')
    data = json.loads(raw)
    if updates.digest(data) != expected:
        raise ValueError('公式本文の識別値が一致しない')
    return data


class D1Store:
    def __init__(self, client, database):
        self.client = client
        self.path = f'd1/database/{database}/query'

    def request(self, statements):
        result = self.client.request('POST', self.path, {'batch': statements})
        if (not isinstance(result, list) or len(result) != len(statements)
                or not all(item.get('success') is True for item in result)):
            raise ValueError('公式情報D1の応答が不正')
        return result

    def select(self, sql, *params):
        return self.request([{'sql': sql, 'params': list(params)}])[0]['results']

    @staticmethod
    def body_key(source_id, digest):
        return f'body:{source_id}:{digest}'

    def observe(self, source, now, data, headers, error=None, *, verify=False):
        source_id = source['id']
        key = f'observation:{now.date()}:{source_id}'
        payload = {'id': source_id, 'url': source['url'], 'kind': source['kind'], 'checked_at': now.isoformat(),
                   'status': 'error' if error else 'ok', 'error': error}
        statements = []
        if not error:
            body = pack_body(data)
            payload.update({'digest': body['digest'], 'headers': headers})
            statements.append({'sql': "INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at) SELECT ?,?,?,strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE NOT EXISTS(SELECT 1 FROM monitor_snapshots WHERE kind=? AND record_key=? AND json_extract(payload_json,'$.status')='ok') ON CONFLICT(kind,record_key) DO NOTHING",
                               'params': [KIND, self.body_key(source_id, body['digest']), json.dumps(body, ensure_ascii=False), KIND, key]})
        statements.append({'sql': "INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at) VALUES(?,?,?,strftime('%Y-%m-%dT%H:%M:%fZ','now')) ON CONFLICT(kind,record_key) DO UPDATE SET payload_json=excluded.payload_json,updated_at=excluded.updated_at WHERE json_extract(monitor_snapshots.payload_json,'$.status')='error' OR (?=1 AND json_extract(excluded.payload_json,'$.status')='ok' AND json_extract(monitor_snapshots.payload_json,'$.digest')=json_extract(excluded.payload_json,'$.digest') AND json_extract(monitor_snapshots.payload_json,'$.url')=json_extract(excluded.payload_json,'$.url'))",
                           'params': [KIND, key, json.dumps(payload, ensure_ascii=False), int(verify)]})
        self.request(statements)

    def day(self, date):
        prefix = f'observation:{date}'
        rows = self.select('SELECT payload_json FROM monitor_snapshots WHERE kind=? AND record_key>=? AND record_key<?', KIND, prefix + ':', prefix + ';')
        return {json.loads(row['payload_json'])['id']: json.loads(row['payload_json']) for row in rows}

    def page(self, after):
        return self.select("SELECT record_key,payload_json,updated_at FROM monitor_snapshots WHERE kind=? AND record_key>='observation:' AND record_key<'observation;' AND (updated_at,record_key)>(?,?) ORDER BY updated_at,record_key LIMIT ?", KIND, *after, PAGE)

    def observation(self, key):
        rows = self.select('SELECT record_key,payload_json,updated_at FROM monitor_snapshots WHERE kind=? AND record_key=?', KIND, key)
        return rows[0] if rows else None

    def body(self, source_id, digest):
        rows = self.select('SELECT payload_json FROM monitor_snapshots WHERE kind=? AND record_key=?', KIND, self.body_key(source_id, digest))
        if len(rows) != 1:
            raise ValueError('公式本文がD1にありません')
        return unpack_body(json.loads(rows[0]['payload_json']), digest)

    def stats(self):
        return self.select('SELECT COUNT(*) AS records,COALESCE(SUM(LENGTH(payload_json)),0) AS bytes FROM monitor_snapshots WHERE kind=?', KIND)[0]


def safe_error(error):
    return f'HTTP {error.code}' if isinstance(error, HTTPError) else type(error).__name__


def collect(store, now, fetcher=updates.fetch, *, verify=False):
    sources = updates.read_json(updates.SOURCES, {})['sources']
    existing = store.day(now.date())
    todo = [source for source in sources if verify or existing.get(source['id'], {}).get('status') != 'ok']
    failures = 0
    with ThreadPoolExecutor(max_workers=4) as executor:
        tasks = {source['id']: executor.submit(fetcher, source, {}) for source in todo}
        for source in todo:
            try:
                data, headers = tasks[source['id']].result()
                if data is None:
                    raise ValueError('本文未取得')
                previous = existing.get(source['id'], {})
                if verify and previous.get('status') == 'ok' and (previous['digest'] != updates.digest(data) or previous['url'] != source['url']):
                    raise ValueError('既存の日別成功観測と確認時点の版が異なる')
                store.observe(source, now, data, headers, verify=verify)
            except (OSError, ValueError, ElementTree.ParseError) as error:
                failures += 1
                # 取得・保存の失敗も独立記録する。D1自体の障害時はジョブを失敗にして次回再試行する。
                store.observe(source, now, None, {}, safe_error(error))
    return {'sources': len(sources), 'reused': len(sources) - len(todo), 'errors': failures, **store.stats()}


def remote_snapshot(folder, source, area, previous, observed, data, now, writer):
    identifier = source['id']
    current_digest = updates.digest(data)
    if previous.get('checked_at') and datetime.fromisoformat(previous['checked_at']) >= now:
        # 回線障害後に過去のD1観測が到着した場合も保存する。現行状態を巻き戻さない。
        snapshot = f'sources/{identifier}/{current_digest}.json'
        target = folder / snapshot
        if not target.exists():
            # 差分の保存後に原本を書き、途中終了時も次回の再処理で両方の記録が揃う。
            updates.record_change(folder, source, area, {'type': 'historical-observation', 'snapshot': snapshot,
                                  'previous_snapshot': None, 'diff': [], 'diff_truncated': False}, now, writer)
            updates.put_json(target, {'id': identifier, 'url': source['url'], 'kind': source['kind'],
                                      'checked_at': now.isoformat(), 'digest': current_digest, 'data': data}, writer)
        return previous, {'status': 'historical', 'snapshot': snapshot, 'digest': current_digest}
    return updates.capture_source(folder, source, area, previous, now, writer, (data, observed['headers']))


def import_observations(history, store, now, writer):
    folder = history / 'cloudflare-updates'
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    checkpoint = folder / 'remote-import.json'
    with (folder / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        configuration = updates.read_json(updates.SOURCES, {})
        sources = {source['id']: source for source in configuration['sources']}
        progress = updates.read_json(checkpoint, {})
        cursor = progress.get('cursor', ['', ''])
        failed = dict(progress.get('failed', {}))
        state = updates.read_json(folder / 'state.json', {})
        count = failures = source_errors = 0
        # 最新タイムスタンプ前後を再確認し、D1同ミリ秒の書き込みも取りこぼさない。
        after = [(datetime.fromisoformat(cursor[0]) - timedelta(minutes=1)).isoformat(timespec='milliseconds').replace('+00:00', 'Z'), ''] if cursor[0] else cursor

        def process(row):
            nonlocal count, failures, source_errors, cursor
            key, stamp = row['record_key'], row['updated_at']
            try:
                if not OBSERVATION_KEY.fullmatch(key):
                    raise ValueError('公式観測の保存キーが不正')
                receipt = folder / 'remote-observations' / f'{key.replace(":", "_")}.json'
                observation_digest = updates.digest(row['payload_json'])
                previous_receipt = updates.read_json(receipt, {})
                if (previous_receipt.get('updated_at') == stamp and previous_receipt.get('observation_digest') == observation_digest
                        and key not in failed):
                    return
                observed = json.loads(row['payload_json'])
                source = sources.get(observed['id'])
                if not source or source['url'] != observed['url'] or source['kind'] != observed['kind']:
                    raise ValueError('登録済み公式ソースと一致しない')
                observed_at = datetime.fromisoformat(observed['checked_at'])
                if observed_at.tzinfo is None or key != f'observation:{observed_at.astimezone(JST).date()}:{source["id"]}':
                    raise ValueError('公式観測の日時が不正')
                if observed['status'] == 'ok':
                    data = store.body(source['id'], observed['digest'])
                    if not isinstance(data, dict if source['kind'] == 'rss' else str):
                        raise ValueError('公式本文の種類が不正')
                    previous = state.get(source['id'], {})
                    current, report = remote_snapshot(folder, source, configuration['areas'][source['area']], previous,
                                                      observed, data, observed_at, writer)
                    state[source['id']] = current
                    updates.put_json(folder / 'state.json', state, writer)
                elif observed['status'] == 'error':
                    report = {'status': 'error', 'detail': observed.get('error')}
                    source_errors += 1
                else:
                    raise ValueError('公式観測の成否が不正')
                updates.put_json(receipt, {'record_key': key, 'updated_at': stamp, 'observation_digest': observation_digest, 'source_id': source['id'],
                                           'checked_at': observed['checked_at'], 'url': observed['url'], **report}, writer)
                failed.pop(key, None)
                count += 1
            except (OSError, ValueError, KeyError, TypeError, EOFError, zlib.error) as error:
                failed[key] = safe_error(error)
                failures += 1
            cursor = list(max(tuple(cursor), (stamp, key)))
            updates.put_json(checkpoint, {'cursor': cursor, 'failed': failed, 'checked_at': now.isoformat(),
                                         'imported': count, 'errors': failures, 'source_errors': source_errors,
                                         'status': 'partial' if failed else 'ok'}, writer)

        for key in list(failed):
            row = store.observation(key)
            if row:
                process(row)
        while True:
            rows = store.page(after)
            for row in rows:
                process(row)
            if len(rows) < PAGE:
                break
            after = [rows[-1]['updated_at'], rows[-1]['record_key']]
        result = {'cursor': cursor, 'failed': failed, 'checked_at': now.isoformat(), 'imported': count,
                  'errors': failures, 'source_errors': source_errors, 'status': 'partial' if failed else 'ok'}
        updates.put_json(checkpoint, result, writer)
        return result


def store_for(root, config_path=None, env=None):
    sys.path.insert(0, str(root / 'tools/deployment'))
    from cloudflare import Cloudflare, required, DATABASE, verify_database
    if config_path is not None:
        sys.path.insert(0, str(root / 'tools/growth'))
        from admin_analytics import load_sync_credentials
        config, token = load_sync_credentials(config_path, root, 'https://senpai-lab.com')
        env = {'CLOUDFLARE_ACCOUNT_ID': config['account_id'], 'CLOUDFLARE_API_TOKEN': token,
               'HISTORY_DATABASE_ID': config['history_database_id']}
    env = os.environ if env is None else env
    database = required(env, 'HISTORY_DATABASE_ID', DATABASE)
    client = Cloudflare(env)
    verify_database(client, 'ANALYTICS_HISTORY_DB', database)
    return D1Store(client, database)


def sync_from_d1(root, history, config_path, now, writer):
    if not config_path.is_file():
        return None
    try:
        return import_observations(history, store_for(root, config_path), now, writer)
    except (OSError, ValueError, KeyError, TypeError) as error:
        folder = history / 'cloudflare-updates'
        checkpoint = folder / 'remote-import.json'
        progress = updates.read_json(checkpoint, {})
        current_run = progress.get('checked_at') == now.isoformat()
        result = {**progress, 'checked_at': now.isoformat(), 'status': 'error',
                  'imported': progress.get('imported', 0) if current_run else 0,
                  'errors': 1, 'source_errors': progress.get('source_errors', 0) if current_run else 0,
                  'error': safe_error(error)}
        updates.put_json(checkpoint, result, writer)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo-root', type=Path, required=True)
    parser.add_argument('--local-credentials', action='store_true', help='検収専用。既存Mac用同期資格情報で同じ非公開D1に保存する')
    parser.add_argument('--verify-fetch', action='store_true', help='手動検収用。同日成功済みでも取得し、同一版の成功確認時刻を更新する')
    args = parser.parse_args()
    try:
        root = args.repo_root.resolve()
        config = Path.home() / '.senpai-lab/admin-analytics.json' if args.local_credentials else None
        result = collect(store_for(root, config), datetime.now(JST), verify=args.verify_fetch)
    except (OSError, ValueError, KeyError, TypeError):
        print('Cloudflare公式情報のD1取得・保存に失敗しました（接続・権限・設定を確認）', file=sys.stderr)
        return 1
    print(f'Cloudflare公式情報 D1: 対象{result["sources"]}件・正常再利用{result["reused"]}件・失敗{result["errors"]}件・専用記録{result["records"]}件・本文保存量{result["bytes"]}バイト')
    return int(bool(result['errors']))


if __name__ == '__main__':
    raise SystemExit(main())
