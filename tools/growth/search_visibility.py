"""Search Consoleの現在のインデックス・サイトマップ状態を日付別に記録する。"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.client import HTTPException
import json
import os
from pathlib import Path
import sqlite3
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/analytics'))
sys.path.insert(0, str(ROOT / 'tools/aio'))
sys.path.insert(0, str(ROOT / 'tools/monitoring'))

from 日次レポート import google_token
from 週次レポート import request_api
from connect import get
from 公開前チェック import required_routes
from monitor_common import PRIVATE, JST, write_json
from analytics_history import record_file

HISTORY = ROOT / 'knowledge/local'
DEFAULT_ORIGIN = 'https://senpai-lab.com'
INSPECTION = 'https://searchconsole.googleapis.com/v1/urlInspection/index:inspect'
SITEMAPS = 'https://www.googleapis.com/webmasters/v3/sites/'
API_ERRORS = (OSError, URLError, HTTPException, ValueError, TypeError, KeyError, AttributeError, ImportError)
KNOWN_VERDICTS = {'PASS', 'FAIL', 'NEUTRAL'}
INSPECTION_FIELDS = {'verdict': 'verdict', 'coverage': 'coverageState', 'google_canonical': 'googleCanonical',
                     'user_canonical': 'userCanonical', 'last_crawl': 'lastCrawlTime'}


def error_kind(error):
    return f'HTTP {error.code}' if isinstance(error, HTTPError) else type(error).__name__


def search_token(settings):
    """日次分析と同じ読み取り認証を使い、呼び出し元の認証環境を保持する。"""
    if not settings.get('credentials_file'):
        return google_token('search')
    path = Path(settings['credentials_file']).expanduser().resolve(strict=True)
    if not path.is_file() or path.is_relative_to(ROOT):
        raise ValueError('リポジトリ外のGoogle認証ファイルを確認してください')
    previous = os.environ.get('GOOGLE_APPLICATION_CREDENTIALS')
    try:
        os.environ['GOOGLE_APPLICATION_CREDENTIALS'] = str(path)
        return google_token('search')
    finally:
        if previous is None:
            os.environ.pop('GOOGLE_APPLICATION_CREDENTIALS', None)
        else:
            os.environ['GOOGLE_APPLICATION_CREDENTIALS'] = previous


def inspect(url, property_url, token):
    result = request_api(INSPECTION, {'inspectionUrl': url, 'siteUrl': property_url, 'languageCode': 'ja-JP'}, token)
    state = result['inspectionResult']['indexStatusResult']
    check = {'url': url, **{name: state.get(key) for name, key in INSPECTION_FIELDS.items()}}
    if check['verdict'] not in KNOWN_VERDICTS or any(value is not None and not isinstance(value, str) for value in check.values()):
        raise ValueError('Googleのインデックス判定を確認できません')
    return check


def inspection_check(url, property_url, token):
    try:
        return inspect(url, property_url, token), None
    except API_ERRORS as error:
        return {'url': url, **dict.fromkeys(INSPECTION_FIELDS)}, error_kind(error)


def sitemap_registered(origin, property_url, token):
    result = get(SITEMAPS + quote(property_url, safe='') + '/sitemaps', token)
    if not isinstance(result, dict) or 'error' in result:
        raise ValueError('サイトマップの取得結果を確認できません')
    # Googleは登録がない場合、sitemapフィールドを返さないことがある。
    rows = result.get('sitemap', [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get('path'), str) for row in rows):
        raise ValueError('サイトマップの登録一覧を確認できません')
    return any(row['path'] == origin + '/sitemap.xml' for row in rows)


def observe(settings, day):
    """判定に失敗した数値をゼロに変換せず、Googleが返す現在の状態を観測する。"""
    origin = settings.get('origin', DEFAULT_ORIGIN)
    record = {'date': day.isoformat(), 'origin': None, 'status': 'failed', 'detail': '',
              'indexed_count': None, 'total': None, 'sitemap_registered': None, 'checks': []}
    try:
        parsed = urlsplit(origin)
        if not parsed.hostname or parsed.username is not None or origin != f'https://{parsed.netloc}':
            raise ValueError('本番オリジンが不正です')
        record['origin'] = origin
        routes = sorted(required_routes())
        record['total'] = len(routes)
        if not routes or len(routes) > 2000:
            raise ValueError('URL Inspectionの日次割当に収まる公開URL件数を確認してください')
        property_url = settings.get('search_property')
        if not property_url:
            record.update(status='not_configured', detail='Search Consoleの接続待ち')
            return record
        if property_url not in ('sc-domain:' + parsed.hostname, origin + '/'):
            raise ValueError('Search Consoleの対象ドメインが一致しません')
        token = search_token(settings)
    except API_ERRORS as error:
        record['detail'] = f'公開状態の点検設定を確認してください（{error_kind(error)}）'
        return record

    errors = []
    inspection_errors = []
    # 公式のサイト単位600回/分・2000回/日の割当内で独立したURLの待ち時間を重ねる。
    with ThreadPoolExecutor(max_workers=4) as pool:
        for check, error in pool.map(lambda route: inspection_check(origin + route, property_url, token), routes):
            record['checks'].append(check)
            if error is not None:
                inspection_errors.append(error)
    if inspection_errors:
        errors.append(f"URL Inspection取得失敗 {len(inspection_errors)}/{len(routes)}ページ（{'・'.join(sorted(set(inspection_errors)))}）")
    try:
        record['sitemap_registered'] = sitemap_registered(origin, property_url, token)
    except API_ERRORS as error:
        errors.append(f'サイトマップ取得失敗（{error_kind(error)}）')
    if errors:
        record['detail'] = '・'.join(errors)
        return record

    indexed = sum(check['verdict'] == 'PASS' for check in record['checks'])
    mismatched = sum(check['verdict'] == 'PASS' and check['google_canonical'] != check['url'] for check in record['checks'])
    record['indexed_count'] = indexed
    record['status'] = 'ok' if indexed == len(routes) and record['sitemap_registered'] and not mismatched else 'warning'
    record['detail'] = f"Google登録 {indexed}/{len(routes)}ページ・サイトマップ{'登録済み' if record['sitemap_registered'] else '未登録'}"
    if mismatched:
        record['detail'] += f'・Google選択canonicalの不一致または未確認 {mismatched}ページ'
    return record


def collect(settings, day, *, history=HISTORY):
    """実測原本を非公開JSONに保存し、同期対象の履歴DBに要約を追加する。"""
    result = observe(settings, day)
    history = Path(history)
    folder = history / 'search-visibility'
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    history.chmod(0o700)
    folder.chmod(0o700)
    path = folder / f'{day.isoformat()}.json'
    write_json(path, result)
    record_file(history, path, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=PRIVATE / 'analytics.json')
    args = parser.parse_args()
    try:
        config = args.config.expanduser()
        settings = json.loads(config.read_text(encoding='utf-8')) if config.is_file() else {}
        if not isinstance(settings, dict):
            raise ValueError('計測設定の形式が不正です')
        result = collect(settings, datetime.now(JST).date(), history=HISTORY)
        print(result['detail'])
        return int(result['status'] == 'failed')
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
        print('公開状態の点検記録に失敗しました。設定と保存先を確認してください。', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
