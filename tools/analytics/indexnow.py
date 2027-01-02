#!/usr/bin/env python3
"""公開済みの新規・変更ページだけをIndexNowに通知する。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from hashlib import sha256
import json
import os
import re
import sys
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener
from xml.etree.ElementTree import ParseError

from hourly_remote import ORIGIN, ERRORS, JST, DATABASE, Cloudflare, query, required, verify_storage
from public_checks import fetch, public_page, public_sitemap_routes, sitemap_urls, MAX_ROUTES
from verify_deployed import NoRedirect

KIND = 'indexnow'
ENDPOINT = 'https://api.indexnow.org/indexnow'


def signature(page):
    # ビルド日時・CSSや計測スクリプトだけの差分では再通知しない。
    content = [page.titles, page.descriptions, page.heading_texts, page.main_text,
               page.public_attributes, page.links, page.entities]
    return sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def current_pages(key, reader=fetch, inspect=public_page):
    proof, mime, robots = reader(f'{ORIGIN}/{key}.txt')
    if (mime != 'text/plain' or proof.decode('utf-8').strip() != key
            or not any('noindex' in header.lower().replace(',', ' ').split() for header in robots)):
        raise ValueError('IndexNow所有確認ファイルが不一致')
    build = reader(ORIGIN + '/build-info.json')[0]
    sitemap, mime, _ = reader(ORIGIN + '/sitemap.xml')
    routes = public_sitemap_routes(sitemap_urls(sitemap), ORIGIN)
    if mime not in {'application/xml', 'text/xml'} or '/' not in routes or len(routes) > MAX_ROUTES:
        raise ValueError('公開サイトマップが不正')
    with ThreadPoolExecutor(max_workers=8) as pool:
        pages = dict(zip(sorted(routes), pool.map(lambda path: signature(inspect(ORIGIN, path)), sorted(routes))))
    if reader(ORIGIN + '/build-info.json')[0] != build:
        raise ValueError('確認中に配信版が変更された')
    return pages


def submit(key, paths, opener=None):
    body = {'host': urlsplit(ORIGIN).hostname, 'key': key,
            'urlList': [ORIGIN + path for path in paths]}
    request = Request(ENDPOINT, data=json.dumps(body).encode(),
                      headers={'Content-Type': 'application/json; charset=utf-8'}, method='POST')
    try:
        with (opener or build_opener(NoRedirect()).open)(request, timeout=20) as response:
            return response.status
    except HTTPError as error:
        return error.code


def notify(client, database, key, now, inspect=current_pages, sender=submit):
    result = {'checked_at': now.isoformat(), 'status': 'unavailable', 'count': 0}
    if not re.fullmatch(r'[a-f0-9]{32}', key):
        return result
    try:
        rows = query(client, database, 'SELECT payload_json FROM monitor_snapshots WHERE kind=? AND record_key=?', KIND, 'accepted')
        previous = json.loads(rows[0]['payload_json']) if rows else {'pages': {}, 'http_status': None}
        # キーをローテーションした場合は現行ページを新しい所有確認で通知する。
        key_digest = sha256(key.encode()).hexdigest()
        if previous.get('key_digest') != key_digest:
            previous = {'pages': {}, 'http_status': None}
        current = inspect(key)
        changed = sorted(path for path, digest in current.items() if previous['pages'].get(path) != digest)
        # APIの応答を確認した時点でのみ履歴を更新する。失敗時は次回に再試行できる。
        status = sender(key, changed) if changed else previous['http_status']
        result.update(http_status=status, count=len(changed))
        if changed and status not in (200, 202):
            return result
        # 変更がない日は所有確認の進捗も最終通知の日時・件数も更新しない。
        result['status'] = 'pending-validation' if status == 202 else 'received' if changed else 'unchanged'
        last = {'last_notified_at': now.isoformat() if changed else previous.get('last_notified_at'),
                'last_notified_count': len(changed) if changed else previous.get('last_notified_count')}
        result.update(last)
        accepted = {'pages': current, 'http_status': status, 'key_digest': key_digest, **last}
        query(client, database, '''INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at) VALUES(?,?,?,?)
            ON CONFLICT(kind,record_key) DO UPDATE SET payload_json=excluded.payload_json,updated_at=excluded.updated_at''',
              KIND, 'accepted', json.dumps(accepted), now.isoformat())
    except (*ERRORS, ParseError):
        result['status'] = 'unavailable'
    return result


def run(env):
    database = required(env, 'HISTORY_DATABASE_ID', DATABASE)
    client = Cloudflare(env)
    verify_storage(client, database, writing=True)
    result = notify(client, database, env.get('SENPAI_INDEXNOW_KEY', ''), datetime.now(JST))
    print(f'IndexNow 更新通知 {result["status"]}、対象 {result["count"]} 件。')
    if result['status'] == 'pending-validation':
        print('所有確認待ちです。')
    if result.get('last_notified_at'):
        print(f'最終通知 {result["last_notified_at"]}、{result["last_notified_count"]} 件。')
    return int(result['status'] == 'unavailable')


def main():
    try:
        return run(os.environ)
    except Exception as error:
        # 公開ログには接続情報を含みうる例外の本文を出さない。
        print(f'IndexNow 更新通知の処理失敗（{type(error).__name__}）。', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
