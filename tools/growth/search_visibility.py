"""検索の公開前提と、通常の分析集計とは別日時の検索観測を統合する。"""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

from aio_observations import QUESTION_ROUTES, evidence, questions
from knowledge import ROOT
from monitor_common import write_json
from public_checks import MAX_ROUTES, fetch
from 公開前チェック import Page, public_sitemap_routes, required_routes, robots_issues, sitemap_urls
from verify_deployed import BLOCKED_ROBOTS

PROVIDERS = ('claude', 'codex', 'grok')
VERDICTS = {'PASS', 'FAIL', 'NEUTRAL'}


def read(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def records_for(files, origin, today, key='date'):
    records = [read(path) for path in sorted(files)]
    matching = [row for row in records if row.get('origin') == origin
                and isinstance(row.get(key), str) and row[key][:10] <= today.isoformat()]
    return sorted(matching, key=lambda row: (row[key], row.get('checked_at', '')))


def latest_record(files, origin, today, key='date'):
    records = records_for(files, origin, today, key)
    return records[-1] if records else {}


def inspect_public(origin, routes):
    checks = []
    for path in ('/', '/robots.txt', '/sitemap.xml'):
        try:
            body, mime, headers = fetch(origin + path)
            extra = {}
            if path == '/':
                page = Page(body.decode('utf-8'))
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
                parser = RobotFileParser()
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
                    'user_canonical': result.get('userCanonical'), 'last_crawl': result.get('lastCrawlTime')}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {'url': url, 'verdict': None, 'coverage': 'URL検査を取得できません'}
    with ThreadPoolExecutor(max_workers=4) as pool:
        checks = list(pool.map(inspect, sorted(routes)))
    try:
        sitemaps = list_sitemaps()
        registered = any(row['path'] == origin + '/sitemap.xml' for row in sitemaps.get('sitemap', []))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        registered = None
    return checks, registered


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
    blockers = any(row['status'] == 'fail' for row in public) or registered is False or judged > indexed
    status = 'warning' if blockers else 'ok' if judged == len(routes) and registered is True and all(row['status'] == 'ok' for row in public) else 'unknown'
    result = {'date': now.date().isoformat(), 'checked_at': now.isoformat(), 'origin': origin,
              'status': status, 'public_checks': public, 'checks': checks, 'indexed_count': indexed if judged else None,
              'judged_count': judged, 'total': len(routes), 'sitemap_registered': registered,
              'detail': f'Google登録 {indexed}/{judged}件・検査対象 {len(routes)}ページ' if judged else 'Google登録状態未取得'}
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_json(folder / (now.strftime('%Y-%m-%dT%H%M%S') + '.json'), result)
    return result


def independent_summary(history, origin, today, root=ROOT):
    """同一質問・AIごとの最新観測を採用。週次Codexの時系列とは独立する。"""
    try:
        catalog = questions(root)
    except (OSError, ValueError, KeyError):
        return []
    paths = list((history / 'aio/service-search').glob('*/status.json'))
    paths += list((history / 'aio/independent').glob('*/status.json'))
    latest = {}
    for path in sorted(paths):
        status = read(path)
        day = status.get('date', '')
        if status.get('origin') != origin or not isinstance(day, str) or not day or day > today.isoformat():
            continue
        for identifier in status.get('questions', []):
            if identifier not in catalog or identifier not in QUESTION_ROUTES:
                continue
            for provider in PROVIDERS:
                record = read(path.parent / f'{provider}-{identifier}.json')
                observed = evidence(record, catalog[identifier], origin) if record.get('AI') == provider else None
                time = record.get('取得終了') or day
                row = {'provider': provider, 'date': time, 'cited': observed['target_cited'] if observed else None,
                       'official_urls': len(observed['official_urls']) if observed else None,
                       'mentioned': bool(re.search(r'senpai[- ]lab|万[壽寿]本', record.get('回答', ''), re.I)) if observed else None}
                example = status.get('leading_examples', {}).get(f'{provider}-{identifier}', {})
                if observed and isinstance(example, dict) and isinstance(example.get('name'), str):
                    row['leading_example'] = example['name'][:100]
                position = status.get('candidate_positions', {}).get(f'{provider}-{identifier}')
                if observed and type(position) is int and 1 <= position <= 3:
                    row['candidate_position'] = position
                key = (identifier, provider)
                if key not in latest or time >= latest[key]['date']:
                    latest[key] = row
    result = []
    for identifier in sorted({key[0] for key in latest}):
        result.append({'id': identifier, 'question': catalog[identifier]['質問'], 'category': catalog[identifier]['観点'],
                       'target': QUESTION_ROUTES[identifier], 'providers': [latest[(identifier, provider)] for provider in PROVIDERS]})
    return result


def summary(history, origin, today, root=ROOT):
    index_records = records_for((history / 'search-visibility').glob('*.json'), origin, today)
    index = index_records[-1] if index_records else {}
    if index:
        # 旧記録には判定数がない。実際のURL検査の配列から復元する。
        checks = index.get('checks', [])
        judged = sum(row.get('verdict') in VERDICTS for row in checks)
        index = {**index, 'judged_count': judged, 'indexed_count': sum(row.get('verdict') == 'PASS' for row in checks) if judged else None}
        # ページごとの公開・登録確認時点を残す。新規記事の登録待ちで既存ページの改善まで止めない。
        ready_since = {}
        for record in index_records:
            public = record.get('public_checks', [])
            passed = {row['url'] for row in record.get('checks', [])
                      if row.get('verdict') == 'PASS' and isinstance(row.get('url'), str)
                      and row.get('google_canonical') == row['url']}
            if not public:
                passed = set()
            for row in public:
                if row.get('status') != 'ok':
                    # 未公開の追加ページがあるだけなら、公開サイトマップで確認できた登録済みURLを保持する。
                    if row.get('path') == '/sitemap.xml' and row.get('published_urls'):
                        passed.intersection_update(row['published_urls'])
                    else:
                        passed = set()
            observed_at = record.get('checked_at') or record['date']
            ready_since = {url: ready_since.get(url, observed_at) for url in passed}
        index['ready_since'] = ready_since
    google = latest_record((history / 'aio/google-overviews').glob('*.json'), origin, today, 'observed_at')
    web = latest_record((history / 'aio/web-search').glob('*.json'), origin, today, 'observed_at')
    google_mode = latest_record((history / 'aio/google-ai-mode').glob('*.json'), origin, today, 'observed_at')
    google_results = latest_record((history / 'aio/google-search').glob('*.json'), origin, today, 'observed_at')
    chatgpt = latest_record((history / 'aio/chatgpt-search').glob('*.json'), origin, today, 'observed_at')
    findings = latest_record((history / 'search-visibility/findings').glob('*.json'), origin, today)
    return {'index': index, 'independent': independent_summary(history, origin, today, root),
            'google_overviews': google, 'web_search': web, 'google_ai_mode': google_mode,
            'google_results': google_results, 'chatgpt_search': chatgpt, 'findings': findings}
