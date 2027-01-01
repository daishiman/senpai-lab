"""本番Pagesの実行エラーを管理画面と独立に回収する。生ログは収集しない。"""
from datetime import datetime, timedelta, timezone
import json
import os
import re
import sys
from urllib.error import URLError

from cloudflare import DATABASE, PROJECT_NAME, Cloudflare, required, verify_database

LIMIT = 40
MAX_BYTES = 32768
RETENTION = timedelta(days=30)
QUERY = """
query PagesHealth($account: String!, $name: String!, $start: Time!, $end: Time!) {
  viewer { accounts(filter: {accountTag: $account}) {
    total: pagesFunctionsInvocationsAdaptiveGroups(limit: 1,
      filter: {scriptName: $name, datetime_geq: $start, datetime_lt: $end}) {
      sum { requests errors }
      quantiles { cpuTimeP99 }
    }
    faults: pagesFunctionsInvocationsAdaptiveGroups(limit: 41, orderBy: [datetimeMinute_DESC],
      filter: {scriptName: $name, datetime_geq: $start, datetime_lt: $end,
               status_notin: ["success", "clientDisconnected"]}) {
      dimensions { datetimeMinute status }
      sum { requests errors }
      quantiles { cpuTimeP99 }
    }
  }}
}
"""
READ = "SELECT payload_json FROM monitor_snapshots WHERE kind='pages_health' AND record_key='production'"
SCREENS = """SELECT updated_at,payload_json FROM monitor_snapshots
    WHERE kind='admin_screen' AND updated_at>=? AND updated_at<? ORDER BY updated_at DESC LIMIT 360"""
SAVE = """INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at)
    VALUES('pages_health','production',?,?)
    ON CONFLICT(kind,record_key) DO UPDATE SET payload_json=excluded.payload_json,updated_at=excluded.updated_at
    WHERE excluded.updated_at>=monitor_snapshots.updated_at"""
CLEAN = "DELETE FROM monitor_snapshots WHERE kind='admin_screen' AND updated_at<?"
VIEWS = frozenset('overview actions trend traffic reach destinations search aio audience contacts people essence journey youtube improvements system'.split())
RAY = re.compile(r'[0-9a-f]{16}(?:-[A-Z]{3})?')


def iso(value):
    return value.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def metrics(row):
    counts = row['sum']
    requests, errors = counts['requests'], counts['errors']
    cpu = row['quantiles']['cpuTimeP99']
    if (not all(type(v) is int and 0 <= v <= 2**53-1 for v in (requests, errors)) or errors > requests
            or (cpu is not None and (type(cpu) not in (float, int) or not 0 <= cpu <= 10**12))):
        raise ValueError('異常な計測値')
    return {'requests': requests, 'errors': errors, 'cpu_us': None if cpu is None else round(cpu)}


def screen_hints(rows):
    # URL・本文・ヘッダー全体を受け渡さず、許可した画面の代表値だけを残す。
    result = {}
    for row in rows:
        try:
            values = json.loads(row['payload_json'])
            result[row['updated_at']] = {key: ray for key, ray in values.items()
                                         if key in VIEWS and isinstance(ray, str) and (not ray or RAY.fullmatch(ray))}
        except (ValueError, TypeError, AttributeError):
            continue
    return result


def snapshot(account, previous, hints, end):
    total, = account['total']
    faults = account['faults']
    if not isinstance(faults, list) or len(faults) > LIMIT + 1:
        raise ValueError('エラー集計の形式が不正です')
    start = end - timedelta(hours=6)
    cutoff = iso(end - RETENTION)
    # 取得時間を重ねて遅延を回収する。同じ分・状態を再加算しない。
    items = {(entry['at'], entry['status']): entry for entry in previous.get('incidents', [])
             if entry['at'] >= cutoff}
    for row in faults:
        minute = row['dimensions']['datetimeMinute']
        status = row['dimensions']['status']
        if (not re.fullmatch(r'[a-zA-Z]{1,32}', status) or not iso(start) <= minute < iso(end)
                or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:00Z', minute)):
            raise ValueError('発生時刻またはエラー種別が不正です')
        item = metrics(row)
        if item['errors']:
            key = (minute, status)
            screens = hints.get(minute) or items.get(key, {}).get('screens', {})
            items[key] = {'at': minute, 'status': status, **item, 'screens': screens}
    recent = sorted(items.values(), key=lambda x: (x['at'], x['status']), reverse=True)
    return {'start': iso(start), 'end': iso(end), **metrics(total),
            'limited': len(faults) > LIMIT or len(recent) > LIMIT, 'incidents': recent[:LIMIT]}


def collect(client, database, now):
    verify_database(client, 'ANALYTICS_HISTORY_DB', database)
    project = client.request('GET', f'pages/projects/{PROJECT_NAME}')
    name = project['production_script_name']
    if project['name'] != PROJECT_NAME or not re.fullmatch('pages-worker--[0-9]+-production', name):
        raise ValueError('本番Pagesを特定できません')
    end = (now - timedelta(minutes=10)).replace(second=0, microsecond=0)
    start = end - timedelta(hours=6)
    variables = {'account': client.account, 'name': name, 'start': iso(start), 'end': iso(end)}
    raw = client.graphql(QUERY, variables)
    if raw.get('errors'):
        raise ValueError('Cloudflareの計測値を取得できません')
    account, = raw['data']['viewer']['accounts']
    path = f'd1/database/{database}/query'
    previous = client.request('POST', path, {'sql': READ})[0]['results']
    old = json.loads(previous[0]['payload_json']) if previous else {}
    hints = {}
    if account['faults']:
        rows = client.request('POST', path, {'sql': SCREENS, 'params': [iso(start), iso(end)]})[0]['results']
        hints = screen_hints(rows)
    data = snapshot(account, old, hints, end)
    body = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
    if len(body) > MAX_BYTES:
        raise ValueError('保存上限を超えています')
    client.query(database, SAVE, [body, iso(now)])
    client.query(database, CLEAN, [iso(now - timedelta(hours=6))])
    return data


def main():
    try:
        result = collect(Cloudflare(), required(os.environ, 'HISTORY_DATABASE_ID', DATABASE), datetime.now(timezone.utc))
    except (OSError, URLError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        print('Pagesの実行状況を取得・保存できません。分析の読み取り権限と非公開D1を確認してください。', file=sys.stderr)
        return 1
    print(f'本番Pagesのリソース記録を更新しました。保存中の障害集計 {len(result["incidents"])}行')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
