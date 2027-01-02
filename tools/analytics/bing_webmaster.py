#!/usr/bin/env python3
"""Bing公式計測の読み取りと、AI Performanceの公式CSVの非公開保存。"""

import argparse
import csv
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
import fcntl
import hashlib
from http.client import HTTPException
import io
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/monitoring'))
from monitor_common import PRIVATE, write_json, atomic_write
from bing_pages import PageDataError, refresh_pages, saved_report

ORIGIN = 'https://senpai-lab.com'
API = 'https://ssl.bing.com/webmaster/api.svc/json/'
HISTORY = ROOT / 'knowledge/local'
REGISTRATION_STATES = {'verified', 'unverified', 'not_registered', 'not_connected', 'error'}
METRIC_STATES = {'observed', 'unavailable', 'not_connected', 'error'}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def official_open(request, timeout):
    return build_opener(NoRedirect()).open(request, timeout=timeout)


@contextmanager
def locked(history):
    folder = Path(history) / 'bing-webmaster'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder.chmod(0o700)
    with (folder / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def empty_summary(origin):
    return {'version': 1, 'origin': origin, 'collected_at': None, 'url_info': {},
            'api_connection': {'status': 'not_connected', 'detail': 'Bing公式APIの接続未確認'},
            'registration': {'status': 'not_connected', 'site_url': None, 'detail': '登録状態未確認', 'checked_at': None},
            'sitemap': {'status': 'not_connected', 'url': None, 'detail': 'Bingでの登録状態未確認', 'checked_at': None},
            'search': {'status': 'not_connected', 'source': 'bing_webmaster', 'scope': 'all_verticals',
                       'start': None, 'end': None, 'clicks': None, 'impressions': None, 'observed_days': None,
                       'detail': '公式データ未取得', 'checked_at': None},
            'ai_performance': {'status': 'not_connected', 'source': 'bing_ai_performance', 'start': None, 'end': None,
                               'citations': None, 'average_cited_pages': None, 'grounding_queries': None,
                               'topics': None, 'pages': None, 'detail': '公式データ未取得', 'checked_at': None}}


def load_summary(history, origin):
    result = empty_summary(origin)
    path = Path(history) / 'bing-webmaster/latest.json'
    if not path.is_file():
        return result
    try:
        row = json.loads(path.read_text(encoding='utf-8'))
        if row.get('version') != 1 or row.get('origin') != origin:
            raise ValueError('対象オリジン不一致')
        for section in ('registration', 'sitemap', 'search', 'ai_performance', 'api_connection'):
            if not isinstance(row.get(section), dict):
                raise ValueError('集計形式不正')
            result[section].update(row[section])
        result['collected_at'] = row.get('collected_at')
        result['url_info'] = saved_report(row.get('url_info'))
        # 旧版は検索統計の失敗も接続失敗として保存していた。
        # 同一試行でサイト所有権とサイトマップ取得まで成立した記録だけを表示時に補正する。
        connection, registration, sitemap, search = (result[key] for key in ('api_connection', 'registration', 'sitemap', 'search'))
        checked = connection.get('checked_at')
        if (connection['status'] == 'error' and checked
                and registration['status'] == 'verified' and registration.get('site_url') in (origin, origin + '/')
                and sitemap['status'] in ('observed', 'unavailable')
                and checked == registration.get('checked_at') == sitemap.get('checked_at') == result['collected_at']
                and checked != search.get('checked_at')):
            result['api_connection'] = {'status': 'observed', 'detail': '同一試行の公式サイト・サイトマップ取得で接続を確認', 'checked_at': checked}
            result['search'] = {**empty_summary(origin)['search'], 'status': 'error', 'checked_at': checked,
                                'detail': '検索統計の公式取得または応答確認に失敗'}
    except (OSError, ValueError, TypeError, AttributeError):
        result = empty_summary(origin)
        result['api_connection'] = {'status': 'error', 'detail': '保存済みBing記録の確認が必要'}
    return result


def save_result(history, record, now):
    folder = Path(history) / 'bing-webmaster'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder.chmod(0o700)
    snapshots = folder / 'snapshots'
    snapshots.mkdir(exist_ok=True, mode=0o700)
    record['collected_at'] = now.isoformat()
    digest = hashlib.sha256(json.dumps(record, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]
    name = now.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '-' + digest + '.json'
    # 取得が失敗しても過去の観測は履歴に残す。
    write_json(snapshots / name, record)
    write_json(folder / 'latest.json', record)
    return record


def credential(private):
    # アカウントのキー値や照会URLを記録しない。既存のファイル/環境変数を読み取るだけ。
    access = os.environ.get('BING_WEBMASTER_ACCESS_TOKEN', '').strip()
    if access:
        return 'bearer', access
    key = os.environ.get('BING_WEBMASTER_API_KEY', '').strip()
    path = Path(private) / 'bing-webmaster-api-key'
    if not key and path.is_file():
        key = path.read_text(encoding='utf-8').strip()
    return ('key', key) if key else (None, None)


def api_get(method, authorization, site_url=None, opener=official_open, *, url=None):
    if method not in {'GetUserSites', 'GetFeeds', 'GetRankAndTrafficStats', 'GetUrlInfo'}:
        raise ValueError('読み取り専用APIだけを使用')
    kind, secret = authorization
    params = {'siteUrl': site_url} if site_url else {}
    if method == 'GetUrlInfo':
        if site_url not in (ORIGIN, ORIGIN + '/') or not isinstance(url, str) or not url.startswith(ORIGIN + '/'):
            raise ValueError('自社のページを指定してください')
        params['url'] = url
    headers = {'Accept': 'application/json'}
    if kind == 'bearer':
        headers['Authorization'] = 'Bearer ' + secret
    else:
        params['apikey'] = secret
    # 公式APIのGETのみ。資格情報を含む例外文・リクエストURLは呼出先へ返さない。
    try:
        request = Request(API + method + ('?' + urlencode(params) if params else ''), headers=headers)
        with opener(request, timeout=20) as response:
            result = json.load(response)
    except HTTPError as error:
        raise HTTPError('', error.code, '公式APIの取得に失敗', {}, None) from None
    except (HTTPException, OSError, ValueError):
        raise ValueError('公式APIの取得に失敗') from None
    rows = result.get('d') if isinstance(result, dict) else None
    if method == 'GetUrlInfo':
        if not isinstance(rows, dict):
            raise PageDataError('ページの応答形式を確認できません')
        return rows
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError('公式APIの応答形式を確認できません')
    return rows


def api_day(value):
    # 時差は付く場合と付かない場合がある。付かない日付はUTCの0時を指す。
    match = re.fullmatch(r'/Date\((-?\d+)(?:([+-])(\d{2})(\d{2}))?\)/', str(value))
    if match:
        offset = timedelta(hours=int(match[3] or 0), minutes=int(match[4] or 0)) * (-1 if match[2] == '-' else 1)
        return datetime.fromtimestamp(int(match[1]) / 1000, timezone(offset)).date().isoformat()
    return date.fromisoformat(str(value)).isoformat()


def nonnegative(value):
    if type(value) is not int or value < 0:
        raise ValueError('公式指標の値が不正です')
    return value


def traffic_summary(rows, checked_at):
    daily = {}
    for row in rows:
        day = api_day(row['Date'])
        if day in daily:
            raise ValueError('同じ日付の公式データが重複しています')
        daily[day] = {'clicks': nonnegative(row['Clicks']), 'impressions': nonnegative(row['Impressions'])}
    if not daily:
        return {**empty_summary(ORIGIN)['search'], 'status': 'unavailable', 'checked_at': checked_at,
                'detail': '公式APIの取得行なし。ゼロ件とは判定しない。'}
    return {'status': 'observed', 'source': 'bing_webmaster_api', 'scope': 'all_verticals',
            'start': min(daily), 'end': max(daily), 'clicks': sum(row['clicks'] for row in daily.values()),
            'impressions': sum(row['impressions'] for row in daily.values()), 'observed_days': len(daily),
            'checked_at': checked_at, 'detail': 'BingのWeb・Chat等の合算。取得した日別行から集計。', 'daily': daily}


def refresh(history, private, origin, now=None, opener=official_open):
    """公式APIに接続していればサイト・サイトマップ・合算検索統計・ページの発見状況を読み取る。"""
    if origin != ORIGIN:
        raise ValueError('自社サイトのオリジンだけを取得できます')
    with locked(history):
        return refresh_locked(history, private, origin, now, opener)


def refresh_locked(history, private, origin, now, opener):
    now = now or datetime.now(timezone.utc)
    at = now.isoformat()
    record = load_summary(history, origin)

    def finish(get_info=None):
        record['url_info'] = refresh_pages(record['url_info'], origin, now, api_day, get_info,
                                           Path(history) / 'bing-webmaster/page-attempts.json')
        return save_result(history, record, now)

    try:
        credentials = credential(private)
        if not credentials[0]:
            record['api_connection'] = {'status': 'not_connected', 'detail': 'Bing公式APIの認証が未設定', 'checked_at': at}
            return finish()
        sites = api_get('GetUserSites', credentials, opener=opener)
        own = [row for row in sites if row.get('Url') in (origin, origin + '/')]
        record['api_connection'] = {'status': 'observed', 'detail': 'Bing公式APIに接続', 'checked_at': at}
        if len(own) > 1:
            record['registration'] = {'status': 'error', 'site_url': None,
                                      'detail': '同じサイトの登録が複数あります', 'checked_at': at}
            return finish()
        if not own or own[0].get('IsVerified') is not True:
            state = 'unverified' if own else 'not_registered'
            record['registration'] = {'status': state, 'site_url': own[0]['Url'] if own else None,
                                      'detail': '対象サイトの認証を確認できない', 'checked_at': at}
            return finish()
        site_url = own[0]['Url']
        record['registration'] = {'status': 'verified', 'site_url': site_url, 'detail': '自社サイトの所有権確認済み', 'checked_at': at}
    except (HTTPError, URLError, OSError, TypeError, ValueError, OverflowError, KeyError) as error:
        detail = f'HTTP {error.code}' if isinstance(error, HTTPError) else '公式取得または応答確認に失敗'
        record['api_connection'] = {'status': 'error', 'detail': detail, 'checked_at': at}
        return finish()
    try:
        feeds = api_get('GetFeeds', credentials, site_url, opener)
        sitemap = next((row for row in feeds if row.get('Url') == origin + '/sitemap.xml'), None)
        record['sitemap'] = {'status': 'observed' if sitemap else 'unavailable', 'url': origin + '/sitemap.xml' if sitemap else None,
                             'checked_at': at, 'detail': str(sitemap.get('Status', '状態未確認')) if sitemap else 'Bingに対象サイトマップの登録を確認できない'}
    except (HTTPError, URLError, OSError, TypeError, ValueError, OverflowError, KeyError):
        record['sitemap'] = {**empty_summary(origin)['sitemap'], 'status': 'error', 'checked_at': at,
                             'detail': 'サイトマップの公式取得または応答確認に失敗'}
    try:
        record['search'] = traffic_summary(api_get('GetRankAndTrafficStats', credentials, site_url, opener), at)
    except (HTTPError, URLError, OSError, TypeError, ValueError, OverflowError, KeyError):
        record['search'] = {**empty_summary(origin)['search'], 'status': 'error', 'checked_at': at,
                            'detail': '検索統計の公式取得または応答確認に失敗'}
    return finish(lambda url: api_get('GetUrlInfo', credentials, site_url, opener, url=url))


def import_ai_csv(history, origin, kind, source, start, end, label_column, citation_column, now=None):
    """画面で選択した実期間の公式CSVだけを、列の明示指定で取り込む。別の期間と合算しない。"""
    if origin != ORIGIN or kind not in {'time_series', 'pages', 'grounding_queries', 'topics'}:
        raise ValueError('自社の公式レポート種別を確認してください')
    with locked(history):
        return import_ai_csv_locked(history, origin, kind, source, start, end, label_column, citation_column, now)


def import_ai_csv_locked(history, origin, kind, source, start, end, label_column, citation_column, now):
    if date.fromisoformat(start) > date.fromisoformat(end):
        raise ValueError('レポート期間を確認してください')
    now = now or datetime.now(timezone.utc)
    contents = Path(source).read_bytes()
    reader = csv.DictReader(io.StringIO(contents.decode('utf-8-sig')))
    if not reader.fieldnames or not {label_column, citation_column} <= set(reader.fieldnames):
        raise ValueError('公式CSVの実際の列名を明示してください')
    rows, seen = [], set()
    for row in reader:
        label = (row[label_column] or '').strip()
        count = (row[citation_column] or '').strip().replace(',', '')
        if not label or label in seen or not re.fullmatch(r'[0-9]+', count):
            raise ValueError('公式CSVの行・重複・数値を確認してください')
        if kind == 'time_series' and not start <= date.fromisoformat(label).isoformat() <= end:
            raise ValueError('公式CSVの期間が一致しません')
        seen.add(label)
        rows.append({'label': label, 'citations': int(count)})
    record = load_summary(history, origin)
    ai = record['ai_performance']
    if (ai['start'], ai['end']) != (start, end):
        ai = empty_summary(origin)['ai_performance']
    ai.update(source='bing_ai_performance_csv', start=start, end=end,
              checked_at=now.isoformat(), detail='公式CSVの観測行。データが少ない場合の非表示はゼロとしない。')
    if kind == 'time_series':
        ai['citations'] = sum(row['citations'] for row in rows) if rows else None
        ai['observed_days'] = len(rows)
        ai['time_series'] = rows
    else:
        ai[kind] = rows if rows else None
    ai['status'] = 'observed' if ai['citations'] is not None or any(ai[key] for key in ('pages', 'grounding_queries', 'topics')) else 'unavailable'
    # 検索語・URLの集計元CSVは非公開に保全し、ハッシュで照合する。
    folder = Path(history) / 'bing-webmaster/exports'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    digest = hashlib.sha256(contents).hexdigest()
    raw = folder / f'{kind}-{digest}.csv'
    atomic_write(raw, contents.decode('utf-8'))
    ai.setdefault('exports', {})[kind] = {'file': str(raw.relative_to(Path(history))), 'sha256': digest, 'checked_at': now.isoformat(),
                                        'status': 'observed' if rows else 'unavailable', 'rows': len(rows)}
    record['ai_performance'] = ai
    return save_result(history, record, now)


def record_ui(history, origin, observation, now=None):
    """実際に確認したUIの登録・サイトマップ・公式指標の値を記録する。"""
    if origin != ORIGIN or not isinstance(observation, dict) or not observation or set(observation) - {'registration', 'sitemap', 'search', 'ai_performance'}:
        raise ValueError('自社の公式画面の確認結果を指定してください')
    now = now or datetime.now(timezone.utc)
    with locked(history):
        record = load_summary(history, origin)
        for section, data in observation.items():
            states = REGISTRATION_STATES if section == 'registration' else METRIC_STATES
            if not isinstance(data, dict) or data.get('status') not in states or not isinstance(data.get('detail'), str) or not data['detail'].strip():
                raise ValueError('観測状態と画面の確認内容を記録してください')
            if section == 'registration' and data.get('site_url') not in (None, origin, origin + '/'):
                raise ValueError('登録先が自社サイトではありません')
            if section == 'registration' and data['status'] == 'verified' and not data.get('site_url'):
                raise ValueError('認証済みの自社サイトURLを指定してください')
            if section == 'sitemap' and data.get('url') not in (None, origin + '/sitemap.xml'):
                raise ValueError('サイトマップが自社の正規URLではありません')
            if section == 'sitemap' and data['status'] == 'observed' and not data.get('url'):
                raise ValueError('観測したサイトマップURLを指定してください')
            if section in ('search', 'ai_performance') and data['status'] == 'observed':
                if date.fromisoformat(data['start']) > date.fromisoformat(data['end']):
                    raise ValueError('画面で確認した期間を入力してください')
                count_names = ('clicks', 'impressions') if section == 'search' else ('citations',)
                for key in count_names:
                    nonnegative(data[key])
                if section == 'search' and data.get('scope') not in ('web', 'all_verticals'):
                    raise ValueError('Bingの検索範囲を記録してください')
            result = empty_summary(origin)[section]
            permitted = set(result) - {'checked_at', 'source'}
            if set(data) - permitted:
                raise ValueError('画面から取得する項目が不正です')
            if data['status'] != 'observed' and section in ('search', 'ai_performance'):
                data = {key: value for key, value in data.items() if key in ('status', 'detail', 'scope')}
            result.update(data, checked_at=now.isoformat())
            if section in ('search', 'ai_performance'):
                result['source'] = 'bing_webmaster_ui' if section == 'search' else 'bing_ai_performance_ui'
            record[section] = result
        return save_result(history, record, now)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--history', type=Path, default=HISTORY)
    parser.add_argument('--private', type=Path, default=PRIVATE)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('refresh')
    commands.add_parser('status')
    ui_cli = commands.add_parser('record-ui')
    ui_cli.add_argument('--file', type=Path, required=True)
    csv_cli = commands.add_parser('import-ai-csv')
    csv_cli.add_argument('--kind', choices=('time_series', 'pages', 'grounding_queries', 'topics'), required=True)
    csv_cli.add_argument('--file', type=Path, required=True)
    csv_cli.add_argument('--start', required=True)
    csv_cli.add_argument('--end', required=True)
    csv_cli.add_argument('--label-column', required=True)
    csv_cli.add_argument('--citation-column', required=True)
    args = parser.parse_args()
    if args.command == 'refresh':
        result = refresh(args.history, args.private, ORIGIN)
    elif args.command == 'record-ui':
        result = record_ui(args.history, ORIGIN, json.loads(args.file.read_text(encoding='utf-8')))
    elif args.command == 'import-ai-csv':
        result = import_ai_csv(args.history, ORIGIN, args.kind, args.file, args.start, args.end, args.label_column, args.citation_column)
    else:
        result = load_summary(args.history, ORIGIN)
    print(json.dumps({key: result[key]['status'] for key in ('api_connection', 'registration', 'sitemap', 'search', 'ai_performance')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
