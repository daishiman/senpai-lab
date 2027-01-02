"""Bingが公開ページを見つけた日と、最後に読みに来た日を確かめる。"""

import re
from time import sleep
from xml.etree.ElementTree import ParseError

from monitor_common import JST
from public_checks import fetch, public_sitemap_routes, sitemap_urls, MAX_ROUTES

LIMIT = 60
STATES = ('crawled', 'discovered', 'unseen', 'unavailable')


def published_paths(origin):
    body, mime, _ = fetch(origin + '/sitemap.xml')
    paths = public_sitemap_routes(sitemap_urls(body), origin)
    if mime not in {'application/xml', 'text/xml'} or '/' not in paths or len(paths) > MAX_ROUTES:
        raise ValueError('公開サイトマップを確認できません')
    return sorted(paths)


def page_day(value, api_day):
    # 西暦1年の未記録値は、端末の日付変換に渡す前に除く。
    if re.fullmatch(r'/Date\(-62135596800000(?:[+-]\d{4})?\)/', str(value)):
        return None
    day = api_day(value)
    return None if day.startswith('0001-') else day


def observation(row, url, day, api_day):
    discovered = page_day(row['DiscoveryDate'], api_day)
    crawled = page_day(row['LastCrawledDate'], api_day)
    if row.get('Url', url) != url or (crawled and not discovered):
        raise ValueError('ページの確認結果が一致しません')
    # 正常なページでもHttpStatusやDocumentSizeが0になる。
    status = 'crawled' if crawled else 'discovered' if discovered else 'unseen'
    return {'day': day, 'status': status, 'discovered': discovered, 'crawled': crawled}


def refresh_pages(previous, origin, now, api_day, get_info):
    day = now.astimezone(JST).date().isoformat()
    prior = previous.get('pages', {})
    try:
        paths = published_paths(origin) if get_info else None
    except (OSError, ValueError, ParseError):
        paths = None

    # 日をまたいでも中断したページから再開する。前回の成功は今回の件数に混ぜない。
    pages = {}
    for path in paths or sorted(prior):
        last = prior.get(path, {}).get('last')
        status = last['status'] if last and last['day'] == day else 'unavailable'
        pages[path] = {'status': status, 'last': last}
    pending = [path for path, row in pages.items() if row['status'] == 'unavailable']
    resume = previous.get('resume')
    if resume in pending:
        start = pending.index(resume)
        pending = pending[start:] + pending[:start]
    attempts = previous.get('attempts', 0) if previous.get('day') == day else 0
    for resume in pending:
        if not paths or attempts >= LIMIT:
            break
        if attempts:
            sleep(1)
        attempts += 1
        try:
            url = origin + resume
            last = observation(get_info(url), url, day, api_day)
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            break
        pages[resume] = {'status': last['status'], 'last': last}
    else:
        resume = None
    counts = {state: sum(row['status'] == state for row in pages.values()) for state in STATES}
    return {'day': day, 'checked_on': max((row['last']['day'] for row in pages.values() if row['last']), default=None),
            'pages': pages, 'counts': counts if pages else None, 'attempts': attempts,
            'resume': resume, 'sitemap_current': bool(paths)}


def discovery_candidate(report, item):
    paths = sorted(path for path, row in report.get('pages', {}).items() if row['status'] == 'unseen')
    if paths:
        return item('bing-discovery', 'search', 'Bingがまだ見つけていないページを確認する',
                    f'公開ページのうち{len(paths)}件をBingがまだ見つけていません。',
                    '対象ページがサイトマップにあるか、IndexNowの通知が受け付けられたかを確かめます。',
                    'Bingがページを見つけた日', [f'確認日 {report["checked_on"]}', *paths],
                    impact=0.6, confidence=1, urgency=0.6, effort='small', automation='manual', review_basis=paths)
