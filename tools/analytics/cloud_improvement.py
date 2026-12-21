#!/usr/bin/env python3
"""Macが停止中でも確定集計を保全し、契約済みAIが読める本人宛の非公開判断資料を作る。"""
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from base64 import urlsafe_b64encode
import json
import math
import os
import re
from pathlib import Path
import subprocess
import sys
from urllib.parse import quote

from hourly_remote import ROOT, ORIGIN, JST, SCOPES, ERRORS, query, verify_storage, Cloudflare, DATABASE, required
from hourly_measurements import request_api
from 日次レポート import ga_daily
from 週次レポート import search_report
from knowledge import archive_ga, archive_search, daily_report, analyze
from monitor_common import write_json
from insights import improvement_targets, rank
from search_rounds import ranking_goals, QUESTION_FIXED, questions, web_catalog
from analytics_mail import OWNER, SCOPES as MAIL_SCOPES
from integration_http import google_gmail_headers, request_json
from indexnow import notify as notify_indexnow
from search_practices import snapshot as practice_snapshot

HISTORY = ROOT / 'knowledge/local'
KIND = 'cloud_improvement'
SUBJECT = '[senpai-lab] クラウド改善判断資料'
SCOPES_DAILY = ('ga4', 'overall', 'generativeAi', 'queries')


def restore_daily(client, database, history, first, last):
    for offset in range((last - first).days + 1):
        day = first + timedelta(days=offset)
        rows = query(client, database, 'SELECT scope,payload_json FROM daily_aggregates WHERE day=? AND origin=?', day.isoformat(), ORIGIN)
        for row in rows:
            scope = row['scope']
            data = json.loads(row['payload_json'])
            if scope not in SCOPES_DAILY or data['origin'] != ORIGIN or data['date'] != day.isoformat():
                raise ValueError('履歴の対象日・媒体が不正です')
            path = history / 'daily' / day.isoformat() / f'{scope}.json'
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            write_json(path, data)


def valid_daily(history, day, scope):
    try:
        old = daily_report(history, day, ORIGIN, scope)
        if scope == 'ga4' and not any(keys[0] == day.strftime('%Y%m%d') for keys, _ in old['totals']):
            return False
        return True
    except ERRORS:
        return False


def collection_dates(history, end, scope, start):
    # 確定遅延のある最新日は毎回再確認する。それ以前の欠測も1日ずつ補う。
    recent = [end, end - timedelta(days=1)] if scope == 'ga4' else [end]
    candidates = [end - timedelta(days=i) for i in range(2 if scope == 'ga4' else 1, 14)]
    missing = next((day for day in candidates if day >= start and not valid_daily(history, day, scope)), None)
    return [day for day in [*recent, *([missing] if missing else [])] if day >= start]


def upload_daily(client, database, history, day, scope):
    record = daily_report(history, day, ORIGIN, scope)
    if scope == 'ga4' and not any(keys[0] == day.strftime('%Y%m%d') for keys, _ in record['totals']):
        raise ValueError('GA4の対象日が未集計です')
    payload = json.dumps(record, ensure_ascii=False, allow_nan=False)
    if len(payload.encode()) > 1_500_000:
        raise ValueError('日次集計が保存上限を超えました')
    query(client, database, '''INSERT INTO daily_aggregates(day,origin,scope,payload_json,updated_at) VALUES(?,?,?,?,?)
         ON CONFLICT(day,origin,scope) DO UPDATE SET payload_json=excluded.payload_json,updated_at=excluded.updated_at
         WHERE excluded.updated_at > daily_aggregates.updated_at''', day.isoformat(), ORIGIN, scope,
          payload, datetime.now(timezone.utc).isoformat())


def collect_confirmed(client, database, history, config, now, fetch, catalog):
    from measurements import ends
    ga_end, search_end = ends(now, config)
    start = date.fromisoformat(config.get('measurement_started_on', '2026-12-19'))
    restore_daily(client, database, history, min(ga_end, search_end) - timedelta(days=13), max(ga_end, search_end))
    success = {}
    for scope in SCOPES_DAILY:
        end = ga_end if scope == 'ga4' else search_end
        for day in collection_dates(history, end, scope, start):
            path = history / 'daily' / day.isoformat() / f'{scope}.json'
            old = path.read_bytes() if path.is_file() else None
            try:
                if scope == 'ga4':
                    data = ga_daily(fetch, str(config['ga_property']), 'senpai-lab.com', day, catalog)
                    if data['timezones'] and data['timezones'] != {config.get('timezone', 'Asia/Tokyo')}:
                        raise ValueError('GA4の集計タイムゾーンが一致しません')
                    archive_ga(day, ORIGIN, data)
                else:
                    data = search_report(fetch, config['search_property'], ORIGIN, day.isoformat(), day.isoformat(), scope)
                    archive_search(day, ORIGIN, scope, data)
                upload_daily(client, database, history, day, scope)
                success[f'{scope}:{day}'] = 'ok'
            except ERRORS:
                # API制限や速報中の空データによって確定済みの原本を上書きしない。
                if old is not None:
                    write_json(path, json.loads(old))
                else:
                    path.unlink(missing_ok=True)
                success[f'{scope}:{day}'] = 'unavailable'
    return ga_end, search_end, success


def recent_changes(client, database, day):
    rows = query(client, database, 'SELECT record_key,payload_json FROM monitor_snapshots WHERE kind=? AND record_key>=? AND record_key<?',
                 'improvements', f'improvements/{(day-timedelta(days=21)).isoformat()}', f'improvements/{(day+timedelta(days=1)).isoformat()}')
    return [{**json.loads(row['payload_json']), 'period_end': row['record_key'].split('/')[1]} for row in rows]


def priority_search(fetch, property_id, end):
    """確定済みSearch Consoleの指定語別平均掲載順位。実際の自然検索の順位は別に観測する。"""
    goals = ranking_goals()
    start = end - timedelta(days=goals['stableDays'] - 1)
    targets = goals['web']
    secondary = [{'id': identifier, 'query': web_catalog()[identifier]['検索語']} for identifier in goals['secondaryWeb']]
    all_targets = targets + secondary
    result = {'source': 'search-console-overall-web', 'metric': 'average_position',
              'start': start.isoformat(), 'end': end.isoformat(), 'targets': targets, 'secondary_targets': secondary,
              'aggregation': 'page-filtered', 'search_scope': 'overall-includes-generative-ai',
              'country_scope': 'all', 'date_timezone': 'America/Los_Angeles',
              'stable_days': goals['stableDays'], 'status': 'unavailable', 'rows': []}
    normalized = {''.join(target['query'].split()).casefold(): target['id'] for target in all_targets}
    expression = '(?i)^(?:' + '|'.join(r'\s*'.join(re.escape(word) for word in target['query'].split()) for target in all_targets) + ')$'
    endpoint = 'https://www.googleapis.com/webmasters/v3/sites/' + quote(property_id, safe='') + '/searchAnalytics/query'
    try:
        response = fetch(endpoint, {'startDate': start.isoformat(), 'endDate': end.isoformat(),
            'type': 'web', 'scope': 'overall', 'dataState': 'final', 'dimensions': ['date', 'query'],
            'rowLimit': 1000, 'aggregationType': 'auto', 'dimensionFilterGroups': [{'filters': [
                {'dimension': 'page', 'operator': 'includingRegex', 'expression': '^' + re.escape(ORIGIN) + '/'},
                {'dimension': 'query', 'operator': 'includingRegex', 'expression': expression}]}]})
        result['response_aggregation_type'] = response.get('responseAggregationType')
        rows = response.get('rows', [])
        if not isinstance(rows, list) or len(rows) >= 1000:
            return result
        observed = []
        seen = set()
        for row in rows:
            observed_day, observed_query = row['keys']
            day = date.fromisoformat(observed_day)
            identifier = normalized.get(''.join(observed_query.split()).casefold())
            values = [row[key] for key in ('impressions', 'clicks', 'position')]
            if (identifier is None or not start <= day <= end or (observed_day, observed_query) in seen
                    or not all(type(value) in (int, float) and math.isfinite(value) and value >= 0 for value in values)
                    or values[0] <= 0 or values[2] < 1):
                raise ValueError('重点検索語の確定集計が不正です')
            seen.add((observed_day, observed_query))
            observed.append({'id': identifier, 'date': observed_day, 'query': observed_query,
                             'impressions': values[0], 'clicks': values[1], 'average_position': values[2],
                             'primary_goal': identifier in {target['id'] for target in targets}})
        result.update(status='ok' if observed else 'no_rows', rows=sorted(observed, key=lambda row: (row['date'], row['id'], row['query'])))
    except ERRORS:
        # 取得不能は順位や表示回数ゼロに変換せず、他の判断資料は届ける。
        pass
    return result



def rank_observations(client, database, day):
    """Macの定点観測が同期済みなら、目標語と重点AI質問の記録だけを私的な資料へ渡す。"""
    result = {'status': 'unavailable', 'date': None, 'updated_at': None, 'runs': [], 'google': [], 'ai': []}
    try:
        records = query(client, database, "SELECT payload_json,updated_at FROM analyses WHERE origin=? AND kind='insights' ORDER BY updated_at DESC LIMIT 1", ORIGIN)
        if not records:
            return result
        payload = json.loads(records[0]['payload_json'])
        cycle = payload['aio']['cycle']
        cycle_day = date.fromisoformat(cycle['date'])
        if payload['origin'] != ORIGIN or cycle_day > day:
            return result
        goals = ranking_goals()
        primary = {row['id'] for row in goals['web']}
        web = {row['id']: row['query'] for row in goals['web']}
        web.update({identifier: web_catalog()[identifier]['検索語'] for identifier in goals['secondaryWeb']})
        catalog = questions()
        ai = {identifier: catalog[identifier]['質問'] for identifier in QUESTION_FIXED}
        runs = [{key: row.get(key) for key in ('date', 'slot', 'status', 'finished_at', 'active')}
                for row in cycle['runs'] if row.get('date') == cycle['date']]
        google, ai_rows = [], []
        for row in cycle['latest']:
            identifier = row.get('id')
            is_google = row.get('provider') == 'google' and row.get('kind') == 'web' and identifier in web
            is_ai = row.get('kind') == 'ai' and identifier in ai
            if not (is_google or is_ai):
                continue
            if row.get('query') != (web if is_google else ai)[identifier] or date.fromisoformat(row['date']) > cycle_day:
                continue
            observed = {key: row.get(key) for key in ('id', 'query', 'provider', 'date', 'slot', 'at', 'hit', 'position',
                'result_count', 'position_kind', 'overview_seen', 'overview_hit', 'candidate_position', 'citation_position', 'mentioned',
                'search_context')}
            observed['observation_status'] = 'current' if row['date'] == day.isoformat() else 'prior'
            observed['history'] = [{key: item.get(key) for key in ('date', 'slot', 'hit', 'position', 'candidate_position')}
                                   for item in row.get('history', [])]
            if is_google:
                observed['primary_goal'] = identifier in primary
                # 旧記録も実画面の範囲に限る。検索条件が確認できない記録を地域全体の順位と解釈しない。
                observed['position_kind'] = 'retrieved-link-order'
                observed['search_context'] = observed['search_context'] or {
                    'session': 'unknown', 'account': 'unconfirmed', 'query_confirmed': False,
                    'personalization': 'unconfirmed', 'scope': 'observed-results-only'}
                google.append(observed)
            else:
                observed['quality'] = {key: row.get('quality', {}).get(key) for key in
                                       ('citation', 'mention', 'coverage', 'recommendation', 'candidate',
                                        'accuracy', 'comparison_review', 'confounded', 'observation_id',
                                        'model', 'instruction_version', 'reviewed_at')}
                ai_rows.append(observed)
        result.update(status='current' if cycle_day == day else 'prior', date=cycle['date'], updated_at=records[0]['updated_at'],
                      runs=runs, google=google, ai=ai_rows)
    except ERRORS:
        # 同期なし・形式不一致は未確認とし、確定集計の作成は継続する。
        pass
    return result


def packet(client, database, now, analysis, results, commit):
    targets = improvement_targets(analysis['opportunities'], [], recent_changes(client, database, now.date()), now.date())
    executable = {target['id']: target for target in targets if target['executable']}
    ordered = rank([target['recommendation'] for target in targets])
    candidates = [{key: executable[row['id']][key] for key in ('id','path','scope','change')} | {
        'evidence': row['evidence'], 'why': row['why'], 'method': row['how']} for row in ordered if row['id'] in executable][:3]
    completeness = {scope: {'end': value['end'], 'missing': len(value['missing']), 'previous_missing': len(value['previous_missing'])}
                    for scope, value in analysis['scopes'].items()}
    return {'origin': ORIGIN, 'date': now.date().isoformat(), 'checked_at': now.isoformat(), 'commit': commit,
            'status': 'candidates' if candidates else 'observation', 'coverage': completeness,
            'collection': results, 'candidates': candidates,
            'note': '確定集計に基づく候補だけです。AIOは実際の検索・出典と公式ページを別途照合します。本人確認・独立検収の既存条件を適用します。'}


def send_packet(client, database, evidence, credentials, sender=request_json):
    key = 'mail:' + evidence['date']
    previous = query(client, database, 'SELECT payload_json FROM monitor_snapshots WHERE kind=? AND record_key=?', KIND, key)
    if previous:
        return json.loads(previous[0]['payload_json'])['status']
    if set(credentials['scopes']) != set(MAIL_SCOPES) or credentials['type'] != 'authorized_user':
        raise ValueError('本人宛通知用の既存Gmail認証を確認してください')
    headers = google_gmail_headers(credentials, MAIL_SCOPES, OWNER, sender)
    # 結果不明の重複送信を防ぐ。claim後の異常は本人の確認待ちにする。
    claimed = query(client, database, '''INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at) VALUES(?,?,?,?)
         ON CONFLICT(kind,record_key) DO NOTHING RETURNING record_key''', KIND, key,
        json.dumps({'status': 'pending'}), evidence['checked_at'])
    if not claimed:
        return 'pending'
    message = EmailMessage()
    message['From'] = message['To'] = OWNER
    message['Subject'] = f'{SUBJECT} {evidence["date"]}'
    message.set_content(json.dumps(evidence, ensure_ascii=False, indent=2))
    result = sender('https://gmail.googleapis.com/gmail/v1/users/me/messages/send', {**headers, 'Content-Type': 'application/json'},
                    json.dumps({'raw': urlsafe_b64encode(message.as_bytes()).decode()}).encode())
    if not result.get('id'):
        raise ValueError('通知の受付を確認できません')
    status = {'status': 'sent', 'message_id': result['id']}
    query(client, database, 'UPDATE monitor_snapshots SET payload_json=?,updated_at=? WHERE kind=? AND record_key=?',
          json.dumps(status), evidence['checked_at'], KIND, key)
    return 'sent'


def run(env):
    database = required(env, 'HISTORY_DATABASE_ID', DATABASE)
    client = Cloudflare(env)
    verify_storage(client, database, writing=True)
    now = datetime.now(JST)
    if env.get('SENPAI_INDEXNOW_ONLY') == 'true':
        indexnow = notify_indexnow(client, database, env.get('SENPAI_INDEXNOW_KEY', ''), now)
        if env.get('GITHUB_OUTPUT'):
            with Path(env['GITHUB_OUTPUT']).open('a', encoding='utf-8') as output:
                output.write('result=' + json.dumps(indexnow) + '\n')
        print(f'IndexNow 更新通知 {indexnow["status"]}、対象 {indexnow["count"]} 件。')
        return int(indexnow['status'] == 'unavailable')
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    payload = json.loads(env['SENPAI_HOURLY_GOOGLE'])
    info, config = payload['credentials'], payload['config']
    if config['origin'] != ORIGIN or set(info['scopes']) != set(SCOPES) or info['type'] != 'authorized_user':
        raise ValueError('読み取り専用のGoogle認証を確認してください')
    credentials = Credentials.from_authorized_user_info(info, scopes=SCOPES)
    credentials.refresh(Request())
    if not credentials.token:
        raise ValueError('Googleの読み取り認証を確認できません')
    fetch = lambda url, body: request_api(url, body, credentials.token)
    catalog = json.loads((ROOT / 'site/src/data/interest.json').read_text())
    ga_end, search_end, results = collect_confirmed(client, database, HISTORY, config, now, fetch, catalog)
    analysis = analyze(ORIGIN, search_end, ga_end)
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    evidence = packet(client, database, now, analysis, results, commit)
    # 通知工程は独立したステップ。失敗・タイムアウト時も確定集計の保存を続ける。
    try:
        indexnow = json.loads(env.get('SENPAI_INDEXNOW_RESULT') or '{}')
        if indexnow.get('status') not in ('received', 'pending-validation', 'unchanged', 'unavailable'):
            raise ValueError('IndexNowの状態未確認')
    except (ValueError, AttributeError):
        indexnow = {'status': 'unavailable', 'count': 0}
    evidence['indexnow'] = indexnow
    previous = query(client, database, 'SELECT payload_json FROM monitor_snapshots WHERE kind=? AND record_key=?',
                     KIND, 'evidence:' + (now.date() - timedelta(days=1)).isoformat())
    earlier = json.loads(previous[0]['payload_json']).get('official_practices', []) if previous else []
    evidence['official_practices'] = practice_snapshot(now, previous=earlier)
    evidence['priority_search'] = priority_search(fetch, config['search_property'], search_end)
    evidence['rank_observations'] = rank_observations(client, database, now.date())
    # 全資料を非公開D1に保存。公開CIログには個別集計・提案を出さない。
    query(client, database, '''INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at) VALUES(?,?,?,?)
         ON CONFLICT(kind,record_key) DO UPDATE SET payload_json=excluded.payload_json,updated_at=excluded.updated_at''',
          KIND, 'evidence:' + evidence['date'], json.dumps(evidence, ensure_ascii=False), evidence['checked_at'])
    state = send_packet(client, database, evidence, json.loads(env['SENPAI_IMPROVEMENT_MAIL']))
    print(f'クラウド改善判断資料を非公開保存・本人通知 {state}。')
    return int(state != 'sent')


def main():
    try:
        return run(os.environ)
    except Exception as error:
        print(f'クラウド改善判断資料の処理失敗（{type(error).__name__}）。', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
