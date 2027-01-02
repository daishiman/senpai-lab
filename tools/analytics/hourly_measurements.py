#!/usr/bin/env python3
"""既存の無料計測APIから時間帯別の速報を蓄積する。日次の確定集計とは独立して実行する。"""
from datetime import datetime, timedelta
import fcntl
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

from 日次レポート import google_token
from 週次レポート import FORM_CLICK_EVENT, PAGE_EVENTS, ga_limited, request_api
from knowledge import form_referral_path, safe_destination
from monitor_common import JST, PRIVATE, write_json

ROOT = Path(__file__).resolve().parents[2]
PACIFIC = ZoneInfo('America/Los_Angeles')
LIMIT = 5000
GA_REPORTS = {
    'traffic': (['dateHour'], ['sessions', 'engagedSessions', 'activeUsers', 'screenPageViews', 'userEngagementDuration']),
    'pages': (['dateHour', 'pagePath'], ['screenPageViews', 'userEngagementDuration', 'scrolledUsers']),
    'landings': (['dateHour', 'landingPage'], ['sessions', 'engagedSessions']),
    'channels_devices': (['dateHour', 'sessionDefaultChannelGroup', 'deviceCategory'], ['sessions', 'engagedSessions']),
    'actions': (['dateHour', 'pagePath', 'eventName'], ['eventCount']),
    'form_referrals': (['dateHour', 'pagePath', 'pageReferrer'], ['eventCount']),
}
SEARCH_REPORTS = {'search_hours': ('overall', ['hour']), 'search_pages': ('overall', ['hour', 'page']),
                  'search_ai_hours': ('generativeAi', ['hour'])}
ERRORS = (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError, IndexError)


def range_for(now, zone):
    # 遅れて集計された時間も回収する。過去の観測記録を上書きしない。
    today = now.astimezone(zone).date()
    return (today - timedelta(days=2)).isoformat(), today.isoformat()


def clean_path(value, origin):
    path = safe_destination(value, origin)
    if path and path.startswith('/') and not path.startswith('//'):
        if path.split('/')[1] not in ('admin', 'api'):
            return path
    return '(対象外)'


def numeric(value):
    result = float(value)
    if not math.isfinite(result) or result < 0:
        raise ValueError('指標の値が不正です')
    return result


def report_result(dimensions, metrics, rows, *, limited=False, **extra):
    return {'status': 'limited' if limited else 'ok' if rows else 'no_rows',
            'dimensions': dimensions, 'metrics': metrics, 'rows': rows, **extra}


def ga_report(fetch, property_id, origin, zone, start, end, name, catalog):
    dimensions, metrics = GA_REPORTS[name]
    hostname = urlsplit(origin).hostname
    host_filter = {'filter': {'fieldName': 'hostName', 'stringFilter': {'matchType': 'EXACT', 'value': hostname}}}
    events = {*PAGE_EVENTS, 'scroll', 'site_link_click', 'file_download', 'form_start', 'form_submit',
              *(f'interest_{action}_{key}' for key in catalog['links'] for action in ('view', 'click')),
              *(f'interest_{action}_{key}' for key in catalog['sections'] for action in ('section_view', '20s'))}
    filters = host_filter
    if name in ('actions', 'form_referrals'):
        if name == 'form_referrals':
            events = {FORM_CLICK_EVENT}
        filters = {'andGroup': {'expressions': [host_filter, {'filter': {'fieldName': 'eventName',
                   'inListFilter': {'values': sorted(events)}}}]}}
    response = fetch(f'https://analyticsdata.googleapis.com/v1beta/properties/{property_id}:runReport', {
        'dateRanges': [{'startDate': start, 'endDate': end}],
        'dimensions': [{'name': key} for key in dimensions], 'metrics': [{'name': key} for key in metrics],
        'dimensionFilter': filters, 'limit': str(LIMIT), 'returnPropertyQuota': True,
    })
    timezone = response.get('metadata', {}).get('timeZone')
    if timezone != zone.key or [h['name'] for h in response['dimensionHeaders']] != dimensions or [h['name'] for h in response['metricHeaders']] != metrics:
        raise ValueError('GA4の日付範囲・項目を確認できません')
    rows = []
    for row in response.get('rows', []):
        keys = [entry['value'] for entry in row['dimensionValues']]
        values = [numeric(entry['value']) for entry in row['metricValues']]
        if len(keys) != len(dimensions) or len(values) != len(metrics):
            raise ValueError('GA4の列数が一致しません')
        hour = datetime.strptime(keys[0], '%Y%m%d%H')
        if not start <= hour.date().isoformat() <= end:
            raise ValueError('GA4の集計日が指定範囲外です')
        keys[0] = hour.replace(tzinfo=zone).isoformat()
        if name in ('pages', 'landings', 'actions'):
            keys[1] = clean_path(keys[1], origin)
        if name == 'form_referrals':
            keys[1], keys[2] = clean_path(keys[1], origin), form_referral_path(keys[1], keys[2], origin)
        if name == 'actions' and keys[2] not in events:
            raise ValueError('未指定のイベントが含まれています')
        rows.append([keys, values])
    quota = {key: {field: value[field] for field in ('consumed', 'remaining') if field in value}
             for key, value in response.get('propertyQuota', {}).items() if isinstance(value, dict)}
    stored_dimensions = ['dateHour', 'pagePath', 'formSourcePath'] if name == 'form_referrals' else dimensions
    return report_result(stored_dimensions, metrics, rows, limited=ga_limited(response), timezone=timezone,
                         state='provisional', quota=quota)


def search_report(fetch, config, start, end, name):
    scope, dimensions = SEARCH_REPORTS[name]
    origin = config['origin']
    response = fetch('https://www.googleapis.com/webmasters/v3/sites/' + quote(config['search_property'], safe='') + '/searchAnalytics/query', {
        'startDate': start, 'endDate': end, 'type': 'web', 'scope': scope,
        'dataState': 'hourly_all', 'dimensions': dimensions, 'aggregationType': 'byPage',
        'dimensionFilterGroups': [{'filters': [{'dimension': 'page', 'operator': 'includingRegex',
                                              'expression': '^' + re.escape(origin) + '/'}]}], 'rowLimit': LIMIT,
    })
    metrics = ['impressions', 'clicks'] + (['position'] if scope == 'overall' else [])
    rows = []
    for row in response.get('rows', []):
        keys = list(row['keys'])
        if len(keys) != len(dimensions):
            raise ValueError('Search Consoleの列数が一致しません')
        hour = datetime.fromisoformat(keys[0])
        if hour.utcoffset() is None or not start <= hour.astimezone(PACIFIC).date().isoformat() <= end:
            raise ValueError('Search Consoleの集計時刻が不正です')
        if 'page' in dimensions:
            if not keys[1].startswith(origin + '/'):
                raise ValueError('他サイトの検索値が混入しています')
            keys[1] = clean_path(urlsplit(keys[1]).path, origin)
        rows.append([keys, [numeric(row[key]) for key in metrics]])
    return report_result(dimensions, metrics, rows, limited=len(rows) >= LIMIT,
                         timezone=PACIFIC.key, state='provisional', scope=scope,
                         first_incomplete_hour=response.get('metadata', {}).get('first_incomplete_hour'),
                         aggregation=response.get('responseAggregationType'))


def collect(config, now, catalog, fetcher):
    origin = config['origin']
    parsed = urlsplit(origin)
    if parsed.scheme != 'https' or not parsed.hostname or origin != f'https://{parsed.netloc}' or parsed.username:
        raise ValueError('計測対象のHTTPSオリジンを確認してください')
    zone = ZoneInfo(config.get('timezone', 'Asia/Tokyo'))
    reports = {}
    for source, property_key, names in (('analytics', 'ga_property', GA_REPORTS), ('search', 'search_property', SEARCH_REPORTS)):
        prop = config.get(property_key)
        if not prop:
            reports.update({name: {'status': 'not_configured'} for name in names})
            continue
        try:
            if source == 'analytics' and not re.fullmatch(r'[0-9]+', str(prop)):
                raise ValueError('GA4プロパティIDが不正です')
            fetch = fetcher(source)
        except ERRORS as error:
            reports.update({name: {'status': 'unavailable', 'detail': type(error).__name__} for name in names})
            continue
        start, end = range_for(now, zone if source == 'analytics' else PACIFIC)
        quota_wait = False
        for name in names:
            if quota_wait:
                reports[name] = {'status': 'quota_wait'}
                continue
            try:
                result = ga_report(fetch, prop, origin, zone, start, end, name, catalog) if source == 'analytics' else search_report(fetch, config, start, end, name)
                reports[name] = {**result, 'start': start, 'end': end}
                quota_wait = any(value.get('remaining', 100) < 100 for key, value in result.get('quota', {}).items()
                                 if key in ('tokensPerDay', 'tokensPerHour', 'tokensPerProjectPerHour'))
            except HTTPError as error:
                reports[name] = {'status': 'unavailable', 'detail': f'HTTP {error.code}'}
                quota_wait = error.code == 429
            except ERRORS as error:
                reports[name] = {'status': 'unavailable', 'detail': type(error).__name__}
    return {'origin': origin, 'checked_at': now.isoformat(timespec='seconds'), 'reports': reports}


def summarize(record, path):
    reports = {name: {'status': report['status'], 'rows': len(report.get('rows', []))}
               for name, report in record['reports'].items()}
    return {'origin': record['origin'], 'checked_at': record['checked_at'], 'record': str(path), 'reports': reports,
            'status': 'ok' if all(row['status'] in ('ok', 'no_rows') for row in reports.values()) else 'partial'}


def read_summary(history, origin):
    try:
        latest = json.loads((history / 'hourly-analytics/latest.json').read_text(encoding='utf-8'))
        target = history / latest['record']
        if (latest['origin'] != origin or latest['status'] not in ('ok', 'partial')
                or not isinstance(latest['reports'], dict) or not isinstance(latest['checked_at'], str)
                or not target.resolve().is_relative_to((history / 'hourly-analytics').resolve()) or not target.is_file()):
            return None
        datetime.fromisoformat(latest['checked_at'])
        return latest
    except (OSError, ValueError, KeyError, TypeError):
        return None


def run(config_path, history, now, catalog, fetcher=None):
    folder = history / 'hourly-analytics'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (folder / 'run.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('時間別計測は実行中です。')
            return 0
        config = json.loads(config_path.read_text(encoding='utf-8'))
        if fetcher is None:
            credential = Path(config['credentials_file']).expanduser().resolve(strict=True)
            if not credential.is_file() or credential.is_relative_to(ROOT):
                raise ValueError('認証ファイルは公開リポジトリ外に指定してください')
            os.environ['GOOGLE_APPLICATION_CREDENTIALS'] = str(credential)

            def fetcher(source):
                token = google_token(source)
                return lambda url, payload: request_api(url, payload, token)
        record = collect(config, now, catalog, fetcher)
        stamp = now.astimezone(JST).strftime('%Y-%m-%d/%H%M%S-%f.json')
        path = folder / stamp
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        write_json(path, record)
        summary = summarize(record, path.relative_to(history))
        write_json(folder / 'latest.json', summary)
        print(f'時間別計測 {summary["status"]}・' + '、'.join(f'{key} {value["status"]} ({value["rows"]}行)' for key, value in summary['reports'].items()))
        return int(summary['status'] != 'ok')


def main():
    catalog = json.loads((ROOT / 'site/src/data/interest.json').read_text(encoding='utf-8'))
    try:
        return run(PRIVATE / 'analytics.json', ROOT / 'knowledge/local', datetime.now(JST), catalog)
    except ERRORS as error:
        print(f'時間別計測の設定または保存先を確認してください（{type(error).__name__}）。', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
