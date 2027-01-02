"""Bingが公開ページを見つけた日と、最後に読みに来た日を確かめる。"""

from datetime import date, datetime
import re
from time import sleep

from monitor_common import JST, moment, read_json, store_json
from public_checks import fetch, published_paths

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


def page_status(discovered, crawled):
    if not discovered:
        return None if crawled else 'unseen'
    return 'crawled' if crawled else 'discovered'


def saved_last(last):
    if (isinstance(last, dict) and saved_day(last.get('day')) and last.get('status') in STATES[:3]
            and all(key in last and (last[key] is None or saved_day(last[key])) for key in ('discovered', 'crawled'))
            and last['status'] == page_status(last['discovered'], last['crawled'])):
        return last


def summarize(pages, **state):
    counts = {name: sum(row['status'] == name for row in pages.values()) for name in STATES}
    return {**state, 'checked_on': max((row['last']['day'] for row in pages.values() if row['last']), default=None),
            'pages': pages, 'counts': counts if pages else None}


def saved_report(report):
    """保存済みの確認結果。読めないページだけを未確認へ戻し、残りは続きに使う。"""
    if not isinstance(report, dict) or not report:
        return {}
    day = saved_day(report.get('day'))
    pages, rows = {}, report.get('pages')
    for path, row in rows.items() if isinstance(rows, dict) else ():
        row = row if isinstance(row, dict) else {}
        last = saved_last(row.get('last'))
        current = last and last['day'] == day and row.get('status') == last['status']
        pages[path] = {'status': last['status'] if current else 'unavailable', 'last': last}
    resume = report.get('resume')
    return summarize(pages, day=day, attempts=saved_attempts(report.get('attempts')),
                     resume=resume if isinstance(resume, str) else None, sitemap_current=report.get('sitemap_current') is True)


def refresh_due(prior, now):
    connection, pages = prior['api_connection'], prior.get('url_info', {})
    checked = moment(connection.get('checked_at'))
    if not checked or checked.astimezone(JST).date() != now.astimezone(JST).date() or connection['status'] == 'error':
        return True
    # サイトマップの取得失敗や、1ページだけ読めなかった場合も補う。
    pending = not pages.get('sitemap_current') or not pages.get('counts') or pages['counts']['unavailable'] > 0
    return (connection['status'] == 'observed' and prior.get('registration', {}).get('status') == 'verified'
            and pages.get('attempts', 0) < LIMIT and pending)


def page_day(value, api_day):
    # 西暦1年の未記録値は、端末の日付変換に渡す前に除く。
    if re.fullmatch(r'/Date\(-62135596800000(?:[+-]\d{4})?\)/', str(value)):
        return None
    day = api_day(value)
    return None if day.startswith('0001-') else day


def observation(row, url, day, api_day):
    discovered = page_day(row['DiscoveryDate'], api_day)
    crawled = page_day(row['LastCrawledDate'], api_day)
    status = page_status(discovered, crawled)
    if row.get('Url', url) != url or not status:
        raise ValueError('ページの確認結果が一致しません')
    # 正常なページでもHttpStatusやDocumentSizeが0になる。
    return {'day': day, 'status': status, 'discovered': discovered, 'crawled': crawled}


def refresh_pages(previous, origin, now, api_day, get_info, quota):
    day = now.astimezone(JST).date().isoformat()
    attempts = previous['attempts'] if previous.get('day') == day else 0
    sent = []
    if quota.exists():
        used = read_json(quota, {})
        recorded = saved_day(used.get('day'))
        if not recorded or recorded > day:
            attempts = LIMIT
        elif recorded == day:
            sent = used.get('sent', [])
            reserved = saved_attempts(used.get('attempts'))
            # 最終結果より送信予約が新しければ、直前までの取得結果を引き継ぐ。
            if reserved > attempts and used.get('pages'):
                previous = saved_report(used)
            attempts = max(attempts, reserved)
    prior = previous.get('pages', {})
    try:
        paths = sorted(published_paths(origin, fetch)) if get_info else None
    except (OSError, ValueError):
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
    # 同日は中断や応答不備で再試行するページを後に回す。
    pending.sort(key=lambda path: path in sent)
    for resume in pending:
        if not paths or attempts >= LIMIT:
            break
        if attempts:
            sleep(1)
        if datetime.now(JST).date().isoformat() != day:
            break
        attempts += 1
        url = origin + resume
        try:
            sent.append(resume)
            store_json(quota, {'day': day, 'attempts': attempts, 'sent': sent, 'resume': resume, 'pages': pages})
            if datetime.now(JST).date().isoformat() != day:
                break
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
