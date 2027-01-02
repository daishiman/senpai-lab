"""検索の公開前提と、通常の分析集計とは別日時の検索観測を統合する。"""

from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.parse import quote, urljoin, urlsplit
from urllib.request import Request, build_opener, urlopen
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

import external_profiles
from knowledge import ROOT
from monitor_common import read_json, write_json
from public_checks import MAX_ROUTES, fetch
from 公開前チェック import SITE_FAVICON, Page, public_sitemap_routes, required_routes, robots_issues, sitemap_urls
from verify_deployed import BLOCKED_ROBOTS, NoRedirect, read_response

sys.path.insert(0, str(ROOT / 'tools/deployment'))
from cloudflare import PROJECT_NAME

VERDICTS = {'PASS', 'FAIL', 'NEUTRAL'}
INSPECTION_ERRORS = (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError)
WAITING_COVERAGE = {
    'URL が Google に認識されていません', '検出 - インデックス未登録', 'クロール済み - インデックス未登録',
    'URL is unknown to Google', 'Discovered - currently not indexed', 'Crawled - currently not indexed',
}


def confirmed_public_urls(public, origin, *, allow_missing=False):
    """公開の必須3経路を照合し、有効なサイトマップで確認したURLを返す。"""
    rows = {row.get('path'): row for row in public}
    if len(public) != 3 or set(rows) != {'/', '/robots.txt', '/sitemap.xml'}:
        return set()
    sitemap = rows['/sitemap.xml']
    if any(rows[path].get('status') != 'ok' for path in ('/', '/robots.txt')) or sitemap.get('status') not in (('ok', 'fail') if allow_missing else ('ok',)):
        return set()
    urls = sitemap.get('published_urls')
    if not isinstance(urls, list) or not urls or not all(isinstance(url, str) for url in urls) or len(set(urls)) != len(urls):
        return set()
    try:
        return {origin + route for route in public_sitemap_routes(urls, origin)}
    except ValueError:
        return set()


def registration_waiting(index):
    """公開が正常で、実際に判定された未登録URLがクロール・登録待ちの状態に限られる場合。"""
    checks = index.get('checks') or []
    public = index.get('public_checks') or []
    published = confirmed_public_urls(public, index.get('origin', ''))
    if (not checks or len(checks) != index.get('total') or index.get('sitemap_registered') is not True
            or len(published) != len(checks) or published != {row.get('url') for row in checks}):
        return False
    if any(row.get('google_canonical') and row['google_canonical'] != row.get('url') for row in checks):
        return False
    pending = [row for row in checks if row.get('verdict') != 'PASS']
    return bool(pending) and all(
        row.get('verdict') == 'NEUTRAL' and row.get('coverage') in WAITING_COVERAGE
        and row.get('indexing_state') in (None, 'INDEXING_ALLOWED', 'INDEXING_STATE_UNSPECIFIED')
        and row.get('robots_txt_state') in (None, 'ALLOWED', 'ROBOTS_TXT_STATE_UNSPECIFIED')
        and row.get('page_fetch_state') in (None, 'SUCCESSFUL', 'PAGE_FETCH_STATE_UNSPECIFIED')
        for row in pending)


def records_for(files, origin, today, key='date'):
    records = [read_json(path, {}) for path in sorted(files)]
    matching = [row for row in records if row.get('origin') == origin
                and isinstance(row.get(key), str) and row[key][:10] <= today.isoformat()]
    for record in matching:
        if 'checks' in record:
            # 読めない検査は判定から外し、検査対象の総数は変えない。
            checks = record['checks'] if isinstance(record['checks'], list) else []
            valid = [row for row in checks if isinstance(row, dict) and 'verdict' in row
                     and isinstance(row.get('url', ''), str) and row['verdict'] in (*VERDICTS, None)
                     and (row.get('coverage') is None or isinstance(row['coverage'], str))]
            if valid != record['checks']:
                record.update(checks=valid, detail='読み取れないURL検査があります。')
    return sorted(matching, key=lambda row: (row[key], row.get('checked_at', '')))


def latest_record(files, origin, today, key='date'):
    records = records_for(files, origin, today, key)
    return records[-1] if records else {}


def inspect_favicon(origin, home, robots):
    """公開ロゴの取得条件を確認する。Google検索結果での表示は別の観測。"""
    path, mime, size = SITE_FAVICON
    def result(status, detail):
        return {'status': status, 'detail': detail}

    if home is None or robots is None:
        return result('unknown', 'トップまたはrobots.txtを取得できません。')
    if home.favicons != [SITE_FAVICON]:
        return result('fail', 'トップの共通ファビコン指定が一致しません。')
    if not robots.can_fetch('Googlebot', origin + '/') or not robots.can_fetch('Googlebot-Image', origin + path):
        return result('fail', 'GooglebotまたはGooglebot-Imageの取得がrobots.txtで制限されています。')
    try:
        body, actual_mime, headers = read_response(origin + path, 1_000_000, user_agent='Googlebot-Image/1.0')
    except (OSError, ValueError) as error:
        detail = str(error)[:180]
        return result('fail' if re.search(r'HTTP [345]\d\d', detail) else 'unknown', detail)
    if actual_mime != mime or body[:16] != b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR' or len(body) < 24:
        return result('fail', 'ロゴの応答が有効なPNG形式と一致しません。')
    dimensions = f'{int.from_bytes(body[16:20], "big")}x{int.from_bytes(body[20:24], "big")}'
    if dimensions != size or any(BLOCKED_ROBOTS.search(header) for header in headers):
        return result('fail', 'ロゴの画像サイズまたは検索掲載の応答ヘッダーに不備があります。')
    return result('ok', '180×180 PNG・Googlebot-ImageのUAでHTTP 200・robots許可。Google検索結果への反映は未確認です。')


# 値をコロンでつなぐ指定。クローラー名と区別する。
# https://developers.google.com/search/docs/crawling-indexing/robots-meta-tag
VALUED_RULES = {'max-snippet', 'max-image-preview', 'max-video-preview', 'unavailable_after'}


def blocks_google(value):
    """X-Robots-Tagのnoindexが、全クローラーかGooglebotに向けたものか。"""
    rules = value.lower()
    agent, colon, rest = rules.partition(':')
    agent = agent.strip()
    if colon and re.fullmatch(r'[\w-]+', agent) and agent not in VALUED_RULES:
        if agent != 'googlebot':
            return False
        rules = rest
    return not {'noindex', 'none'}.isdisjoint(rule.strip() for rule in rules.split(','))


def inspect_responses(origin):
    """転送先をたどると、最初の応答とトップの200を区別できない。"""
    opener = build_opener(NoRedirect())

    def direct_response(url):
        try:
            return opener.open(Request(url, headers={'User-Agent': 'senpai-lab-health-check/1.0'}), timeout=8)
        except HTTPError as error:
            # 転送と404も点検対象の応答。
            return error

    def inspect(key, label, url):
        row = {'key': key, 'path': label, 'status': 'unknown', 'detail': '応答を取得できません。'}
        try:
            with direct_response(url) as response:
                code, headers = response.status, response.headers
            row['detail'] = f'HTTP {code}'
            if key == 'missing':
                if code in (404, 410):
                    row['status'] = 'ok'
                elif code == 200:
                    row.update(status='fail', detail='HTTP 200（ソフト404）')
            elif code in (301, 302, 303, 307, 308):
                target = urlsplit(urljoin(url, headers.get('Location', '')))
                # 別のアドレスのトップは、正規のトップへの恒久的な転送だけを正しいとみなす。
                valid = (code in (301, 308) and target.scheme == 'https'
                         and target.netloc.lower() == urlsplit(origin).netloc.lower()
                         and (target.path or '/') == urlsplit(url).path and not target.query)
                row.update(status='ok' if valid else 'fail', detail=f'HTTP {code}・' + ('転送を確認' if valid else '転送設定に不備'))
            elif code == 200 and key == 'pages' and any(blocks_google(value) for name, value in headers.items()
                                                        if name.lower() == 'x-robots-tag'):
                row.update(status='ok', detail='HTTP 200・noindex')
            elif code == 200:
                row.update(status='fail', detail='HTTP 200・転送なし' if key == 'www' else 'HTTP 200・転送もnoindexもなし')
        except (OSError, HTTPException, ValueError):
            pass
        return row

    return [inspect('missing', '存在しないURL', origin + '/__missing-page-check__/'),
            inspect('www', 'www', f'https://www.{urlsplit(origin).hostname}/'),
            inspect('pages', f'{PROJECT_NAME}.pages.dev', f'https://{PROJECT_NAME}.pages.dev/')]


def inspect_public(origin, routes):
    checks = []
    home = None
    robots = None
    for path in ('/', '/robots.txt', '/sitemap.xml'):
        try:
            body, mime, headers = fetch(origin + path)
            extra = {}
            if path == '/':
                page = home = Page(body.decode('utf-8'))
                problems = []
                if mime != 'text/html' or not page.titles:
                    problems.append('HTMLまたはタイトルを確認できません')
                if BLOCKED_ROBOTS.search(' '.join([*page.robots, *headers])):
                    problems.append('noindex等の検索掲載・スニペット制限')
                if page.canonicals != [origin + '/']:
                    problems.append('正規URL不一致')
                if problems and page.titles:
                    problems.append('タイトル ' + page.titles[0])
            elif path == '/robots.txt':
                content = body.decode('utf-8')
                problems = robots_issues(content, origin)
                parser = robots = RobotFileParser()
                parser.parse(content.splitlines())
                if not parser.can_fetch('Googlebot', origin + '/'):
                    problems.append('Googlebotのトップページ取得禁止')
                if mime != 'text/plain':
                    problems.append('応答がテキスト形式ではありません')
            else:
                urls = set(sitemap_urls(body))
                expected = {origin + route for route in routes}
                problems = []
                if mime not in ('application/xml', 'text/xml'):
                    problems.append('サイトマップがXML形式ではありません')
                else:
                    try:
                        published = public_sitemap_routes(urls, origin)
                        if len(published) > MAX_ROUTES:
                            raise ValueError('サイトマップの確認対象が上限を超えています')
                    except ValueError as error:
                        problems.append(str(error))
                    else:
                        if published:
                            extra['published_urls'] = sorted(urls)
                        if expected - urls:
                            problems.append(f'公開サイトマップ {len(urls)}ページ／公開予定 {len(expected)}ページ・未収録 {len(expected - urls)}件')
            checks.append({'path': path, 'status': 'fail' if problems else 'ok', 'detail': '・'.join(problems) or '確認済み', **extra})
        except (OSError, ValueError, ElementTree.ParseError) as error:
            # 明示的なHTTPエラー等をそのまま表示し、取得不能も欠測として扱う。
            detail = str(error)[:200]
            checks.append({'path': path, 'status': 'fail' if re.search(r'HTTP [345]\d\d', detail) else 'unknown', 'detail': detail})
    checks[0]['favicon'] = inspect_favicon(origin, home, robots)
    checks[0]['response_checks'] = inspect_responses(origin)
    return checks


def inspect_index(origin, property_url, routes, request, list_sitemaps):
    def inspect(route):
        url = origin + route
        try:
            payload = request({'inspectionUrl': url, 'siteUrl': property_url, 'languageCode': 'ja-JP'})
            result = payload['inspectionResult']['indexStatusResult']
            verdict = result.get('verdict')
            return {'url': url, 'verdict': verdict if verdict in VERDICTS else None,
                    'coverage': result.get('coverageState'), 'google_canonical': result.get('googleCanonical'),
                    'user_canonical': result.get('userCanonical'), 'last_crawl': result.get('lastCrawlTime'),
                    'indexing_state': result.get('indexingState'), 'robots_txt_state': result.get('robotsTxtState'),
                    'page_fetch_state': result.get('pageFetchState')}
        except INSPECTION_ERRORS:
            return {'url': url, 'verdict': None, 'coverage': 'URL検査を取得できません'}
    with ThreadPoolExecutor(max_workers=4) as pool:
        checks = list(pool.map(inspect, sorted(routes)))
    try:
        sitemaps = list_sitemaps()
        registered = any(row['path'] == origin + '/sitemap.xml' for row in sitemaps.get('sitemap', []))
    except INSPECTION_ERRORS:
        registered = None
    return checks, registered


def registration_detail(indexed, judged, total):
    if not judged:
        return 'Google登録状態未取得'
    if judged < total:
        return f'Google登録 {indexed}件・判定未取得 {total - judged}件・検査対象 {total}ページ'
    return f'Google登録 {indexed}/{judged}件・検査対象 {total}ページ'


def capture(history, origin, property_url, now, *, force=False, credentials_file=None):
    """既存の読み取り認証のみを使用して、公開検査とGoogle登録状態を保存する。"""
    folder = history / 'search-visibility'
    previous = latest_record(folder.glob('*.json'), origin, now.date())
    routes = required_routes()
    public = inspect_public(origin, routes)
    # 実行元のコピーより本番公開が新しい場合も、新設ページを検査対象に加える。
    sitemap = next((row for row in public if row['path'] == '/sitemap.xml'), {})
    routes = set(routes) | {url.removeprefix(origin) for url in sitemap.get('published_urls', [])}
    observed_urls = {row.get('url') for row in previous.get('checks', [])}
    if (not force and previous.get('date') == now.date().isoformat() and previous.get('public_checks')
            and previous.get('judged_count') == previous.get('total') and previous.get('sitemap_registered') is not None
            and previous['public_checks'] == public
            and observed_urls == {origin + route for route in routes}):
        return previous
    checks, registered = [], None
    if property_url in (f'sc-domain:{urlsplit(origin).hostname}', origin + '/'):
        sys.path.insert(0, str(ROOT / 'tools/analytics'))
        from 日次レポート import google_token
        from 週次レポート import request_api
        try:
            if credentials_file:
                credential_path = Path(credentials_file).expanduser().resolve(strict=True)
                if not credential_path.is_file() or credential_path.is_relative_to(ROOT):
                    raise ValueError('検索用の読み取り認証ファイルを確認してください')
                os.environ['GOOGLE_APPLICATION_CREDENTIALS'] = str(credential_path)
            token = google_token('search')
            def list_sitemaps():
                url = f'https://www.googleapis.com/webmasters/v3/sites/{quote(property_url, safe="")}/sitemaps'
                with urlopen(Request(url, headers={'Authorization': f'Bearer {token}'}), timeout=15) as response:
                    return json.load(response)
            checks, registered = inspect_index(origin, property_url, routes,
                lambda payload: request_api('https://searchconsole.googleapis.com/v1/urlInspection/index:inspect', payload, token), list_sitemaps)
        except (OSError, ValueError, ImportError):
            pass
    judged = sum(row['verdict'] in VERDICTS for row in checks)
    indexed = sum(row['verdict'] == 'PASS' for row in checks)
    public_statuses = {row['status'] for row in public + public[0].get('response_checks', [])}
    blockers = 'fail' in public_statuses or registered is False or judged > indexed
    status = 'warning' if blockers else 'ok' if judged == len(routes) and registered is True and public_statuses == {'ok'} else 'unknown'
    result = {'date': now.date().isoformat(), 'checked_at': now.isoformat(), 'origin': origin,
              'status': status, 'public_checks': public, 'checks': checks, 'indexed_count': indexed if judged else None,
              'judged_count': judged, 'total': len(routes), 'sitemap_registered': registered,
              'detail': registration_detail(indexed, judged, len(routes))}
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_json(folder / (now.strftime('%Y-%m-%dT%H%M%S') + '.json'), result)
    return result


def summary(history, origin, today):
    index_records = records_for((history / 'search-visibility').glob('*.json'), origin, today)
    index = index_records[-1] if index_records else {}
    if index:
        # 旧記録には判定数がない。実際のURL検査の配列から復元する。
        checks = index.get('checks', [])
        judged = sum(row.get('verdict') in VERDICTS for row in checks)
        index = {**index, 'judged_count': judged, 'indexed_count': sum(row.get('verdict') == 'PASS' for row in checks) if judged else None}
        # 旧集計の分母には判定未取得のページが含まれていない。
        if len(checks) == index.get('total') and 0 < judged < len(checks):
            index['detail'] = registration_detail(index['indexed_count'], judged, len(checks))
        published = confirmed_public_urls(index.get('public_checks', []), origin)
        index['public_ready'] = bool(published) and len(published) == index.get('total')
        if (not index['public_ready'] or judged != index.get('total')) and index.get('status') == 'ok':
            index['status'] = 'unknown'
        index['registration_waiting'] = registration_waiting(index)
        # ページごとの公開・登録確認時点を残す。新規記事の登録待ちで既存ページの改善まで止めない。
        ready_since = {}
        passed = set()
        for record in index_records:
            public = record.get('public_checks', [])
            inspected = record.get('checks', [])
            passed = {row['url'] for row in inspected
                      if row.get('verdict') == 'PASS' and row.get('url')
                      and row.get('google_canonical') == row['url']}
            verified = confirmed_public_urls(public, origin, allow_missing=True)
            passed.intersection_update(verified)
            # 未取得は以前の登録確認日を取り消す証拠にならない。未登録やcanonical相違で取り消す。
            for row in inspected:
                if row.get('verdict') in ('FAIL', 'NEUTRAL') or (row.get('google_canonical') and row['google_canonical'] != row.get('url')):
                    ready_since.pop(row.get('url'), None)
            for row in public:
                if row.get('status') == 'fail' and (row.get('path') != '/sitemap.xml' or not verified):
                    ready_since.clear()
            if verified:
                # 未公開の追加ページがあるだけなら、公開サイトマップで確認できた登録済みURLを保持する。
                ready_since = {url: since for url, since in ready_since.items() if url in verified}
            observed_at = record.get('checked_at') or record['date']
            for url in passed:
                ready_since.setdefault(url, observed_at)
        # 最新の実測で確認できたURLだけを改善判定に渡す。
        index['ready_since'] = {url: ready_since[url] for url in passed}
    findings = latest_record((history / 'search-visibility/findings').glob('*.json'), origin, today)
    profiles = external_profiles.latest(history, origin, today)
    checks = [{key: item.get(key) for key in ('label', 'url', 'status', 'presence')} for item in profiles.get('items', [])]
    return {'index': index, 'findings': findings, 'external_profiles': external_profiles.problems(profiles),
            'profile_checks': {'date': profiles.get('date'), 'items': checks}}
