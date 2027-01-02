"""公開サイトの検索・回答時取得の前提を実配信で検査する。掲載・引用の観測は別途行う。"""
from http.client import HTTPException
from xml.etree import ElementTree

from monitor_common import read_json, store_json
from public_checks import MAX_ROUTES
from cloudflare_aio_check import CANONICAL_ORIGIN, content_signals_ok, fetch
from 公開前チェック import (Page, SEARCH_CRAWLERS, llms_issues, public_sitemap_routes, required_routes, robots_issues, sitemap_urls)
from verify_deployed import BLOCKED_ROBOTS


def required_services():
    """公開ソースにあるサービスのページ。サイトマップから消えた場合も、異常として気づけるようにする。"""
    return {path for path in required_routes() if path.startswith('/services/') and path != '/services/'}


def inspect(origin, day, fetcher=fetch, *, retry_articles=()):
    """一般公開の実応答と各UAに適用される規則を確認する。実際のbotの来訪証明には使わない。"""
    if origin != CANONICAL_ORIGIN:
        raise ValueError('公式サイトのみ検査できます')
    issues, unavailable = [], []

    def get(path, mime):
        try:
            response = fetcher(origin, path, mime)
        except (OSError, HTTPException, ValueError) as error:
            unavailable.append(f'{path} 通信失敗（{type(error).__name__}）')
            return ''
        if response.status != 200 or response.mime != mime or not response.body.strip():
            issues.append(f'{path} HTTP {response.status}・配信形式を確認してください')
            return ''
        if any(BLOCKED_ROBOTS.search(value) for value in response.headers.get_all('X-Robots-Tag', [])):
            issues.append(f'{path} X-Robots-Tagに掲載制限あり')
        if not content_signals_ok(response.headers.get_all('Content-Signal', [])):
            issues.append(f'{path} 検索・回答利用のContent-Signalに差異')
        return response.body

    rules = get('/robots.txt', 'text/plain')
    if not rules:
        return {'issues': issues + unavailable, 'unavailable': bool(unavailable)}
    if failures := robots_issues(rules, origin):
        return {'issues': issues + failures}
    sitemap = get('/sitemap.xml', 'application/xml')
    if not sitemap:
        return {'issues': issues + unavailable, 'unavailable': bool(unavailable)}
    try:
        routes = public_sitemap_routes(sitemap_urls(sitemap.encode()), origin)
    except (ValueError, ElementTree.ParseError):
        return {'issues': [*issues, '/sitemap.xml 公開URLとXML形式を確認してください']}
    articles = sorted(route for route in routes if route.startswith('/articles/') and route != '/articles/')
    if not articles or not 0 < len(routes) <= MAX_ROUTES:
        raise ValueError('サイトマップの読みものと件数を確認してください')
    if index := get('/llms.txt', 'text/plain'):
        issues.extend(llms_issues(index, origin, routes))

    # robots_issues は全UA共通の規則1組・公開許可・管理とAPIの除外を要求する。
    # ここでは配信後のHTMLの検索制限も検査する。実在のエージェントのUAは名乗らない。
    selected = articles[day.toordinal() % len(articles)]
    # 以前の記録と同じキーで、記事以外の異常も復旧まで追う。
    outstanding = {path for path in retry_articles if isinstance(path, str) and path.startswith('/')
                   and '?' not in path and '#' not in path}
    required = required_services()
    services = sorted(required.union(path for path in routes if path.startswith('/services/')),
                      key=lambda path: (path not in outstanding, path not in required, path))
    sample = ['/', *sorted(services[:10]), selected]
    sample.extend(sorted(outstanding.intersection(routes).difference(sample, services)))
    # 消えたURLは再取得せず、復旧か廃止を確認するまで記録を残す。
    retry = sorted(outstanding.difference(sample))
    for path in retry:
        if path in routes:
            issues.append(f'{path} サービスの確認が上限に達したため、次回に再確認します')
        else:
            issues.append(f'{path} 前回異常があったページがサイトマップにありません。復旧か廃止を確認してください')
    for path in sample:
        count = len(issues) + len(unavailable)
        if path not in routes:
            issues.append(f'{path} サイトマップ未掲載')
            retry.append(path)
            continue
        content = get(path, 'text/html')
        page = None
        if content:
            try:
                page = Page(content)
            except (ValueError, RecursionError):
                issues.append(f'{path} HTML・構造化データを読み取れません')
        if page:
            if page.canonicals != [origin + path] or page.headings != 1 or not ''.join(page.main_text).strip():
                issues.append(f'{path} 正規URL・見出し・本文を確認してください')
            if page.main_nosnippet:
                issues.append(f'{path} 本文に抜粋の制限あり')
            if BLOCKED_ROBOTS.search(' '.join(page.robots)):
                issues.append(f'{path} 検索掲載・抜粋の制限あり')
            for name, value in page.crawler_robots:
                if BLOCKED_ROBOTS.search(value):
                    issues.append(f'{path} {name}の掲載・抜粋の制限あり')
        if len(issues) + len(unavailable) > count:
            retry.append(path)
    return {'unavailable': bool(unavailable), 'retry_articles': retry, 'routes': len(routes),
            'samples': sample, 'issues': issues + unavailable, 'agents': ['Googlebot', *SEARCH_CRAWLERS.values()]}


def refresh(history, origin, now, *, fetcher=fetch):
    """日次判断と同じ時刻で呼ぶ。成功済みは再利用し、欠測・異常は次の機会に再照合する。"""
    location = history / 'agent-access.json'
    previous = read_json(location, {})

    stamp = now.isoformat()
    if (previous.get('origin') != origin or not isinstance(previous.get('retry_articles', []), list)
            or not isinstance(previous.get('attempts', 0), int)):
        previous = {}
    if previous.get('checked_at') == stamp or (previous.get('status') == 'ok' and previous.get('date') == now.date().isoformat()):
        return previous
    result = {'origin': origin, 'date': now.date().isoformat(), 'checked_at': stamp}
    try:
        result.update(inspect(origin, now.date(), fetcher, retry_articles=previous.get('retry_articles', [])))
        result['status'] = 'fail' if result['issues'] else 'ok'
        if result.pop('unavailable', False):
            result['status'] = 'unknown'
    except (OSError, ValueError, ElementTree.ParseError, HTTPException) as error:
        # 外部の応答本文・URL・例外メッセージを台帳へ転送しない。
        result.update(status='unknown', issues=[f'公開配信を確認できません（{type(error).__name__}）'])
    if result['status'] != 'ok':
        result['attempts'] = previous.get('attempts', 0) + 1
        result.setdefault('retry_articles', previous.get('retry_articles', []))
        result['last_ok'] = previous.get('checked_at') if previous.get('status') == 'ok' else previous.get('last_ok')
    store_json(location, result)
    return result
