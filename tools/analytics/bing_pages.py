"""Bingが公開ページを見つけた日と、最後に読みに来た日を確かめる。"""

from datetime import date
import re
from time import sleep
from xml.etree.ElementTree import ParseError

from monitor_common import JST, read_json, store_json
from public_checks import fetch, public_sitemap_routes, sitemap_urls, MAX_ROUTES

LIMIT = 60
STATES = ('crawled', 'discovered', 'unseen', 'unavailable')


class PageDataError(ValueError):
    """1ページの応答だけが読めない。通信や制限の障害と分け、次のページへ進む。"""


def saved_day(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        return None


def saved_attempts(value):
    # 送信した回数が分からない記録では、上限を超えないように使い切った扱いにする。
    return value if type(value) is int and value >= 0 else LIMIT


def saved_last(last):
    valid = (isinstance(last, dict) and saved_day(last.get('day')) and last.get('status') in STATES[:3]
             and all(last.get(key) is None or saved_day(last[key]) for key in ('discovered', 'crawled')))
    return last if valid else None


def summarize(pages, **state):
    counts = {name: sum(row['status'] == name for row in pages.values()) for name in STATES}
    return {**state, 'checked_on': max((row['last']['day'] for row in pages.values() if row['last']), default=None),
            'pages': pages, 'counts': counts if pages else None}


def saved_report(report):
    """保存済みの確認結果。読めないページだけを未確認へ戻し、残りは続きに使う。"""
    if not isinstance(report, dict) or not report:
        return {}
    pages, rows = {}, report.get('pages')
    for path, row in rows.items() if isinstance(rows, dict) else ():
        row = row if isinstance(row, dict) else {}
        last = saved_last(row.get('last'))
        pages[path] = {'status': last['status'] if last and row.get('status') == last['status'] else 'unavailable', 'last': last}
    resume = report.get('resume')
    return summarize(pages, day=saved_day(report.get('day')), attempts=saved_attempts(report.get('attempts')),
                     resume=resume if isinstance(resume, str) else None, sitemap_current=report.get('sitemap_current') is True)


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


def refresh_pages(previous, origin, now, api_day, get_info, quota):
    day = now.astimezone(JST).date().isoformat()
    prior = previous.get('pages', {})
    try:
        paths = published_paths(origin) if get_info else None
    except (OSError, ValueError, LookupError, ParseError):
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
    # 結果の保存に失敗した回も数えるため、送った回数は結果と別に残す。
    used = read_json(quota, {})
    attempts = max(saved_attempts(row.get('attempts')) if row.get('day') == day else 0 for row in (previous, used))
    for resume in pending:
        if not paths or attempts >= LIMIT:
            break
        if attempts:
            sleep(1)
        attempts += 1
        url = origin + resume
        try:
            store_json(quota, {'day': day, 'attempts': attempts})
            row = get_info(url)
        except PageDataError:
            continue
        except (OSError, ValueError):
            break
        try:
            last = observation(row, url, day, api_day)
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            continue
        pages[resume] = {'status': last['status'], 'last': last}
    else:
        resume = None
    return summarize(pages, day=day, attempts=attempts, resume=resume, sitemap_current=bool(paths))


def discovery_candidate(report, item):
    paths = sorted(path for path, row in report.get('pages', {}).items() if row['status'] == 'unseen')
    if paths:
        return item('bing-discovery', 'search', 'Bingがまだ見つけていないページを確認する',
                    f'公開ページのうち{len(paths)}件をBingがまだ見つけていません。',
                    '対象ページがサイトマップにあるか、IndexNowの通知が受け付けられたかを確かめます。',
                    'Bingがページを見つけた日', [f'確認日 {report["checked_on"]}', *paths],
                    impact=0.6, confidence=1, urgency=0.6, effort='small', automation='manual', review_basis=paths)
