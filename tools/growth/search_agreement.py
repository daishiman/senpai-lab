"""許可済みの検索APIから出力されたリンクを、同時刻帯のGoogle画面記録と照合する。通信や順位への加算はしない。"""
from collections import Counter
from datetime import datetime, timedelta
import re
from urllib.parse import urlsplit

import search_rounds as rounds


def compare(screen, sample, origin):
    """広告等を除いた同じ深さの先頭3リンクだけを照合。比較不能な場合は欠測とする。"""
    if (not isinstance(sample, dict) or not sample.get('query') or sample['query'] != screen['query']
            or screen.get('provider') not in ('google','google-local')):
        return None
    context = screen.get('search_context') or {}
    city = re.split(r'\s+-', context.get('location_text') or '', maxsplit=1)[0].strip()
    if (not city or sample.get('location') != city or sample.get('category') != 'organic'
            or sample.get('personalized') is not False or sample.get('complete') is not True):
        return None
    if not all(sample.get(k) and sample[k] == context.get(field)
               for k, field in [('device', 'device'), ('language', 'language_requested'), ('country', 'region_requested')]):
        return None
    try:
        first, second = (datetime.fromisoformat(value) for value in (screen['at'], sample.get('at')))
        if not first.tzinfo or not second.tzinfo or abs((first - second).total_seconds()) > 900:
            return None
    except (ValueError, TypeError, OverflowError):
        return None
    links, sources = sample.get('urls'), screen.get('web_sources') or []
    if (not isinstance(links, list) or len(links) < 3 or len(sources) < 3
            or not all(isinstance(url, str) for url in links[:3]) or len(set(links[:3])) < 3):
        return None

    def inspect(items):
        urls = [item.get('url') for item in items]
        if any(not rounds.web_address(url) or rounds.unresolved_link(url) for url in urls):
            return None
        own = [item for item in items if rounds.official(item['url'], origin)]
        placement = any(row.get('page_confirmed') is not False and
                        urlsplit(row['url']).path.rstrip('/') == screen['path'].rstrip('/') for row in own)
        if not placement and any(row.get('page_confirmed') is False for row in own):
            placement = None
        return bool(own), placement

    google = inspect(sources[:3])
    other = inspect([{'url': url} for url in links[:3]])
    if not google or not other:
        return None
    known = google[1] is not None
    return {'target_known': known, 'target_same': known and google[1] == other[1],
            'google_only': google[0] and not other[0], 'api_only': other[0] and not google[0]}


def summarize(history, rows, origin, day, days):
    """1日1ファイル。APIの設定版と比較地域を分け、同一回の重複行を除外する。"""
    folder = history / 'aio/search-api'
    if not folder.is_dir():
        return None
    totals = {}
    for offset in range(days):
        stamp = (day - timedelta(days=offset)).isoformat()
        samples = rounds.read_json(folder / f'{stamp}.json', [])
        if not isinstance(samples, list):
            continue
        matched = {}
        for item in samples:
            if not isinstance(item, dict) or not isinstance(item.get('profile'), str) or not re.fullmatch('[a-z0-9_-]{1,40}', item['profile']):
                continue
            if type(item.get('slot')) is not int or not isinstance(item.get('id'), str) or item.get('provider') not in ('google', 'google-local'):
                continue
            key = item['provider'], item['id'], item['slot'], item['profile']
            matched[key] = None if key in matched else item
        if not matched:
            continue
        profiles = {key[-1] for key in matched}
        for row in rows:
            if row['date'] != stamp or row['provider'] not in ('google', 'google-local') or not rounds.comparable(row, day) or not rounds.observation_condition(row):
                continue
            for profile in profiles:
                key = row['provider'], row['id'], row['slot'], profile
                if key not in matched:
                    continue
                stats = totals.setdefault((profile, row['provider']), Counter())
                result = compare(row, matched.pop(key), origin)
                if result is None:
                    stats['unmatched'] += 1
                else:
                    stats.update(result)
                    stats['paired'] += 1
        for source, _, _, profile in matched:
            totals.setdefault((profile, source), Counter())['unmatched'] += 1
    return [dict(profile=profile, provider=source, **counts) for (profile, source), counts in sorted(totals.items())]
