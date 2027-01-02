"""匿名の日次集計から、訪問者の地域・利用環境・時間・関心を把握する。"""
from datetime import timedelta
from http.client import HTTPException
import json
import math
import re
from urllib.error import HTTPError


GA_REPORTS = {
    'countries': ('country',),
    'regions': ('country', 'region'),
    'cities': ('country', 'region', 'city'),
    'browsers': ('browser',),
    'operating_systems': ('operatingSystem',),
    'channels': ('sessionDefaultChannelGroup',),
    'sources': ('sessionSource', 'sessionMedium'),
    'landings': ('landingPage',),
    'hours': ('hour',),
    'referrals': ('pageReferrer', 'pagePath'),
    'region_landings': ('country', 'region', 'landingPage'),
    'channel_landings': ('sessionDefaultChannelGroup', 'landingPage'),
    'source_landings': ('sessionSource', 'sessionMedium', 'landingPage'),
}
SEARCH_REPORTS = {
    'country_devices': ('country', 'device'),
    'country_device_queries': ('country', 'device', 'query'),
}
GA_METRICS = ['sessions', 'engagedSessions']
# hours と referrals はイベント件数を取得する。画面上の単位は訪問開始と閲覧に分ける。
EVENT_METRICS = {'hours': ('session_start', 'sessions'), 'referrals': ('page_view', 'views')}


def profile_metrics(name):
    return (EVENT_METRICS[name][1],) if name in EVENT_METRICS else ('sessions', 'engaged_sessions')


def normalize_hours(rows):
    """新規取得と保存済みの時刻を共通の2桁に揃え、同じ時刻の訪問開始を合算する。"""
    if not isinstance(rows, list):
        return []
    totals = {}
    for row in rows:
        if not valid_ga_row(row, GA_REPORTS['hours'], 1):
            return []
        (hour,), (count,) = row
        if not re.fullmatch(r'[01]?[0-9]|2[0-3]', hour):
            return []
        key = hour.zfill(2)
        totals[key] = totals.get(key, 0) + count
        if not math.isfinite(totals[key]):
            return []
    return [[[key], [count]] for key, count in totals.items()]


def collect_optional_ga_report(report, limited, dimensions, metrics, *, limit=5000, **options):
    """任意の日次内訳を取得する。取得制限と失敗を他の集計へ波及させない。"""
    before = len(limited)
    try:
        rows = report(list(dimensions), metrics, limit=limit, **options)
        if dimensions == GA_REPORTS['hours']:
            raw = list(rows)
            values = normalize_hours(raw)
            if raw and not values:
                return {'status': 'invalid', 'rows': []}
        else:
            values = []
            for keys, counts in rows:
                row = [list(keys), list(counts)]
                if not valid_ga_row(row, dimensions, len(metrics)):
                    raise ValueError('GA4の内訳の集計形式不一致')
                if dimensions[-1] == 'landingPage':
                    row[0][-1] = row[0][-1].split('?', 1)[0].split('#', 1)[0]
                values.append(row)
        status = 'limited' if len(limited) > before else 'ok' if values else 'no_rows'
        return {'status': status, 'rows': values if status == 'ok' else []}
    except (HTTPError, OSError, HTTPException, ValueError, KeyError, TypeError, IndexError) as error:
        return {'status': 'unavailable', 'rows': [], 'detail': type(error).__name__}
    finally:
        del limited[before:]


def collect_ga_profile(report, limited):
    """任意の内訳は個別に取得し、他のGA4集計の取得可否に影響させない。"""
    result = {}
    for name, dimensions in GA_REPORTS.items():
        if name in EVENT_METRICS:
            result[name] = collect_optional_ga_report(report, limited, dimensions, ['eventCount'],
                events=(EVENT_METRICS[name][0],), article_sections=False, limit=24 if name == 'hours' else 5000)
        else:
            result[name] = collect_optional_ga_report(report, limited, dimensions, GA_METRICS)
    return result


def retain_measurement(old, new):
    """同じ確定対象日の内訳が取得できなかった場合、前回の実測を保持する。"""
    if (isinstance(old, dict) and old.get('status') == 'ok' and not old.get('limited') and old.get('rows')
            and (new.get('status') != 'ok' or new.get('limited'))):
        return {**old, 'latest_status': 'limited' if new.get('limited') else new.get('status')}
    return new


def profile_record(history, day, origin, scope):
    try:
        value = json.loads((history / 'daily' / day.isoformat() / f'{scope}.json').read_text())
        if isinstance(value, dict) and value.get('date') == day.isoformat() and value.get('origin') == origin:
            return value
    except (OSError, ValueError):
        pass
    return {}


def calendar(end, length):
    return [end - timedelta(days=offset) for offset in range(length - 1, -1, -1)]


def keys_valid(keys, dimensions):
    return (isinstance(keys, (list, tuple)) and len(keys) == len(dimensions)
            and all(isinstance(value, str) for value in keys))


def numbers_valid(values, length=2):
    return (isinstance(values, (list, tuple)) and len(values) == length
            and all(type(value) in (float, int) and math.isfinite(value) and value >= 0 for value in values))


def valid_ga_row(row, dimensions, metric_count):
    return (isinstance(row, (list, tuple)) and len(row) == 2
            and keys_valid(row[0], dimensions) and numbers_valid(row[1], metric_count)
            and (metric_count == 1 or row[1][1] <= row[1][0]))


def stored_ga_rows(record, name, dimensions, metric_count):
    profile = record.get('visitor_profile')
    data = profile.get(name, {}) if isinstance(profile, dict) else {}
    if not isinstance(data, dict):
        return 'unavailable', []
    status = data.get('status', 'missing')
    if status != 'ok':
        return status, []
    rows = data.get('rows', [])
    if name == 'hours':
        rows = normalize_hours(rows)
        if not rows:
            return 'invalid', []
    elif not isinstance(rows, list) or not rows or not all(valid_ga_row(row, dimensions, metric_count) for row in rows):
        return 'unavailable', []
    return ('retained' if data.get('latest_status') else 'ok'), rows


def ga_rows(record, name):
    return stored_ga_rows(record, name, GA_REPORTS[name], len(profile_metrics(name)))


def search_rows(record, name):
    dimensions = SEARCH_REPORTS[name]
    candidates = record.get('extended', [])
    if not isinstance(candidates, list):
        return 'unavailable', []
    data = next((row for row in candidates if isinstance(row, dict) and row.get('property') == 'website'
                 and row.get('searchType') == 'web' and row.get('scope') == 'overall'
                 and row.get('dimensions') == list(dimensions)), {})
    status = data.get('status', 'missing')
    if data.get('limited'):
        return 'limited', []
    if status != 'ok':
        return status, []
    rows = data.get('rows', [])
    if not isinstance(rows, list) or not rows:
        return 'unavailable', []
    result = []
    for row in rows:
        if not isinstance(row, dict) or not keys_valid(row.get('keys'), dimensions):
            return 'unavailable', []
        values = [row.get('impressions'), row.get('clicks')]
        if not numbers_valid(values) or values[1] > values[0]:
            return 'unavailable', []
        result.append([row['keys'], values])
    return ('retained' if data.get('latest_status') else 'ok'), result


def summarize_rows(daily, name, extract, metrics, *, row_limit=100):
    """集計の母数は常に全区分。画面用の表示件数だけを制限する。"""
    counts = {'ok': 0, 'no_rows': 0, 'limited': 0, 'unavailable': 0, 'missing': 0, 'retained': 0,
              'excluded': 0, 'invalid': 0}
    totals = {}
    for _, record in daily:
        # 比較開始前は None。比較対象日の記録欠損（空の辞書）とは分ける。
        if record is None:
            counts['excluded'] += 1
            continue
        status, rows = extract(record, name)
        if status not in ('ok', 'retained') or not rows:
            counts[status if status in ('no_rows', 'limited', 'missing', 'invalid') else 'unavailable'] += 1
            continue
        counts['ok'] += 1
        if status == 'retained':
            counts['retained'] += 1
        for dimensions, values in rows:
            key = tuple(dimensions)
            total = totals.setdefault(key, [0] * len(metrics))
            for index, value in enumerate(values):
                total[index] += value
    sorted_rows = sorted(totals.items(), key=lambda item: (-item[1][0], item[0]))
    return {'days': counts, 'total': sum(values[0] for values in totals.values()),
            'rows': [{'keys': list(keys), **dict(zip(metrics, values))}
                     for keys, values in sorted_rows[:row_limit]],
            'row_count': len(totals)}


def weekday_hours(daily):
    """曜日ごとに、計測行が得られた日数と4つの時間帯のセッションを保持する。"""
    groups = [{'weekday': index, 'days': 0, 'slots': [0, 0, 0, 0]} for index in range(7)]
    zones = set()
    for day, record in daily:
        if record is None:
            continue
        status, rows = ga_rows(record, 'hours')
        if status not in ('ok', 'retained'):
            continue
        timezones = record.get('timezones', [])
        if not isinstance(timezones, list) or len(timezones) != 1 or not isinstance(timezones[0], str):
            zones.add('未確認')
            continue
        zones.add(timezones[0])
        group = groups[day.weekday()]
        group['days'] += 1
        for keys, metrics in rows:
            group['slots'][int(keys[0]) // 6] += metrics[0]
    # プロパティのタイムゾーンが混在する期間の曜日・時間帯は比較しない。
    if len(zones) != 1 or '未確認' in zones:
        return {'timezone': None, 'weekdays': [{'weekday': index, 'days': 0, 'slots': [0, 0, 0, 0]} for index in range(7)]}
    return {'timezone': next(iter(zones)), 'weekdays': groups}


def build_profile(history, origin, ga_end, search_end):
    """全日を保存しながら、画面には直近7日・28日の集計を送る。"""
    from measurement_policy import ga4_comparison_start, search_comparison_start
    from traffic_quality import build_quality
    comparison_start = ga4_comparison_start(history, origin)
    ga_daily = [(day, profile_record(history, day, origin, 'ga4') if not comparison_start or day >= comparison_start else None)
                for day in calendar(ga_end, 28)]
    search_start = search_comparison_start(history, origin)
    search_daily = [(day, profile_record(history, day, origin, 'overall') if not search_start or day >= search_start else None)
                    for day in calendar(search_end, 28)]
    periods = {}
    for length in (7, 28):
        ga = {key: summarize_rows(ga_daily[-length:], key, ga_rows,
                                  profile_metrics(key)) for key in GA_REPORTS}
        search = {key: summarize_rows(search_daily[-length:], key, search_rows, ('impressions', 'clicks')) for key in SEARCH_REPORTS}
        timing = weekday_hours(ga_daily[-length:])
        periods[str(length)] = {
            'length': length, 'ga_start': ga_daily[-length][0].isoformat(), 'ga_end': ga_end.isoformat(),
            'search_start': search_daily[-length][0].isoformat(), 'search_end': search_end.isoformat(),
            'ga_comparison_start': comparison_start.isoformat() if comparison_start else None,
            'search_comparison_start': search_start.isoformat() if search_start else None,
            'ga': ga, 'search': search, 'timing': timing, 'quality': build_quality(ga_daily, length),
        }
    return {'periods': periods}
