#!/usr/bin/env python3
"""Macが停止中でも確定集計を保全し、契約済みAIが読める本人宛の非公開判断資料を作る。"""
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from base64 import urlsafe_b64encode
from hashlib import sha256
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
from insights import daily_trend, form_journey_candidate, improvement_targets, rank
from review_events import candidates as review_candidates
from search_rounds import ranking_goals, QUESTION_FIXED, questions, web_catalog, clean_web_context, tokyo_context, local_context, hyogo_local_context
import brand_service_review
from analytics_mail import OWNER, SCOPES as MAIL_SCOPES
from integration_http import google_gmail_headers, request_json
from indexnow import notify as notify_indexnow
from search_practices import snapshot as practice_snapshot, weekly_snapshot
sys.path.insert(0, str(ROOT / 'tools/publishing'))
from daily_sources import collect_latest, merge_verified_videos
from analytics_history import _publication_editorial_payload

HISTORY = ROOT / 'knowledge/local'
KIND = 'cloud_improvement'
SUBJECT = '[senpai-lab] クラウド改善判断資料'
SCOPES_DAILY = ('ga4', 'overall', 'generativeAi', 'queries')


def editorial_source_confirmation(candidate, snapshot):
    """候補作成時の原典が、今回の確認済み発信と同じ版であるかを照合する。"""
    current = {row['key']: row for row in snapshot['sources'] if row.get('status') == 'confirmed'}
    if snapshot['status'] == 'unavailable':
        current = {}
    missing = []
    for proof in candidate['evidence']:
        key = proof['key']
        source = current.get(key)
        if source is None:
            reason = '今回の公開原典の本文未確認'
        elif (any(source.get(field) != proof[field] for field in ('medium', 'title', 'url', 'publishedAt', 'textHash'))
              or not isinstance(source.get('text'), str)
              or sha256(source['text'].encode('utf-8')).hexdigest() != proof['textHash']):
            reason = '取得した原典の版が候補と異なる'
        else:
            source_quote = re.sub(r'\s+', '', proof['quote'])
            if 12 <= len(source_quote) <= 200 and source_quote in re.sub(r'\s+', '', source['text']):
                continue
            reason = '候補の原文抜粋が今回の本文と一致しない'
        missing.append({'key': key, 'reason': reason})
    return missing


def editorial_queue(rows, snapshot, now):
    candidates, queue = [], []
    status = 'complete'
    for row in rows:
        try:
            raw = json.loads(row['payload_json'])
            key = re.fullmatch(r'search-cycle/(\d{4}-\d{2}-\d{2})/editorial/status\.json', row['record_key'])
            if not isinstance(raw, dict) or not key:
                raise ValueError('編集候補の履歴識別情報が不正')
            observed_day = date.fromisoformat(key[1])
            observed_at = datetime.fromisoformat(raw['observed_at'])
            if (observed_at.utcoffset() is None or observed_at > now
                    or observed_at.astimezone(JST).date() != observed_day):
                raise ValueError('編集候補の観測日が不正')
            candidate = _publication_editorial_payload(raw)
            if candidate.get('status') not in ('ready', 'pending', 'skipped', 'failed', 'rejected', 'published'):
                raise ValueError('編集候補の状態未確認')
            item = {'date': observed_day.isoformat(), **{field: candidate[field] for field in (
                'status', 'source_status', 'detail', 'input_version', 'published_path', 'verified_at') if field in candidate}}
            if candidate['status'] == 'ready':
                if raw.get('reviewed_by') != ['codex', 'claude']:
                    raise ValueError('同一候補の独立検収が未確認')
                for proof in candidate['evidence']:
                    published_at = datetime.fromisoformat(proof['publishedAt'])
                    if published_at.utcoffset() is None or published_at > observed_at:
                        raise ValueError('編集候補より後の発信を根拠にできません')
                from public_language import validate_public_copy
                validate_public_copy(*(candidate['proposal'][field] for field in ('proposal', 'heading', 'question', 'gap')))
                missing = editorial_source_confirmation(candidate, snapshot)
                item['source_confirmation'] = 'pending' if missing else 'confirmed'
                item['missing_sources'] = missing
                if not missing:
                    candidates.append(candidate)
            queue.append(item)
        except (*ERRORS, UnicodeError):
            status = 'partial'
            queue.append({'status': 'invalid', 'detail': '編集候補の履歴・原典・独立検収を確認できません'})
    return {'editorial_candidates': candidates, 'editorial_queue': queue, 'editorial_queue_status': status}


def publication_evidence(client, database, now):
    """最新の公式フィードと公開note、Macで本文照合済みの動画を非公開資料へ追加する。"""
    try:
        snapshot = collect_latest(None, now)
        if (not isinstance(snapshot, dict) or snapshot.get('status') not in ('complete', 'partial', 'unavailable')
                or not all(name in snapshot for name in ('observed_at', 'window_days', 'media', 'sources', 'missing'))
                or not isinstance(snapshot['media'], dict) or not isinstance(snapshot['sources'], list)
                or not isinstance(snapshot['missing'], list)
                or not all(isinstance(row, dict) for row in [*snapshot['sources'], *snapshot['missing']])):
            raise ValueError('最新発信の取得状態が不正')
        fresh_at = datetime.fromisoformat(snapshot['observed_at'])
        if fresh_at.utcoffset() is None or fresh_at > now or fresh_at.astimezone(JST).date() != now.astimezone(JST).date():
            raise ValueError('最新発信の取得時刻が未確認')
    except ERRORS:
        snapshot = {'observed_at': now.isoformat(), 'window_days': 30, 'status': 'unavailable',
                    'media': {medium: {'status': 'unavailable'} for medium in ('youtube', 'note')},
                    'sources': [], 'missing': [{'reason': '公開発信の取得未確認'}]}
    history_status = 'complete'
    try:
        for row in query(client, database, '''SELECT record_key,payload_json FROM monitor_snapshots
                WHERE kind=? AND record_key BETWEEN ? AND ? ORDER BY record_key DESC LIMIT 3''',
                         'publication-sources', f'search-cycle/{(now.date()-timedelta(days=2)).isoformat()}/',
                         f'search-cycle/{now.date().isoformat()}/z'):
            try:
                prior = json.loads(row['payload_json'])
                key = re.fullmatch(r'search-cycle/(\d{4}-\d{2}-\d{2})/editorial/cloud-sources\.json', row['record_key'])
                if not key or prior.get('origin') != ORIGIN or prior.get('date') != key[1]:
                    raise ValueError('過去の発信取得記録の識別情報を確認できません')
                timestamp = datetime.fromisoformat(prior['observed_at'])
                if (timestamp.utcoffset() is None or timestamp > now or timestamp.astimezone(JST).date().isoformat() != key[1]
                        or prior.get('status') not in ('complete', 'partial', 'unavailable')):
                    raise ValueError('過去の発信取得時刻・状態が未確認')
                if snapshot['status'] != 'unavailable':
                    snapshot = merge_verified_videos(snapshot, prior, now)
            except ERRORS:
                history_status = 'partial'
    except ERRORS:
        history_status = 'unavailable'  # 取得済みのnote・公式フィードは保つ。
    result = {key: snapshot[key] for key in ('observed_at', 'window_days', 'status', 'media', 'sources', 'missing')}
    result['video_history_status'] = history_status
    try:
        pending = query(client, database, '''SELECT record_key,payload_json FROM monitor_snapshots
                WHERE kind=? AND record_key BETWEEN ? AND ? ORDER BY record_key DESC LIMIT 7''',
                        'publication-editorial', f'search-cycle/{(now.date()-timedelta(days=7)).isoformat()}/',
                        f'search-cycle/{now.date().isoformat()}/z')
        result.update(editorial_queue(pending, snapshot, now))
    except ERRORS:
        result.update(editorial_candidates=[], editorial_queue=[], editorial_queue_status='unavailable')
    return result


def restore_daily(client, database, history, first, last):
    for offset in range((last - first).days + 1):
        day = first + timedelta(days=offset)
        rows = query(client, database, 'SELECT scope,payload_json FROM daily_aggregates WHERE day=? AND origin=?', day.isoformat(), ORIGIN)
        for row in rows:
            scope = row['scope']
            data = json.loads(row['payload_json'])
            if scope not in SCOPES_DAILY or data['origin'] != ORIGIN or data['date'] != day.isoformat():
                raise ValueError('履歴の対象日・媒体が不正です')
            # 同じ実行環境に有効な集計がある場合、その原本を復元で上書きしない。
            if valid_daily(history, day, scope):
                continue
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


def collection_dates(history, end, scope, start, *, older_available=(), cursor=None):
    # 直近の確定遅延は従来どおり再取得し、追加の取得は最大1日。前回の欠損試行位置から巡回する。
    recent = [end, end - timedelta(days=1)] if scope == 'ga4' else [end]
    first_older = recent[-1] - timedelta(days=1)
    known = set(older_available)
    missing = [day for offset in range(max(0, (first_older - start).days + 1))
               if (day := first_older - timedelta(days=offset)) not in known
               and not valid_daily(history, day, scope)]
    next_day = next((day for day in missing if cursor is None or day < cursor), None)
    if next_day is None and missing:
        next_day = missing[0]
    return [day for day in [*recent, *([next_day] if next_day else [])] if day >= start]


def older_history(client, database, scope, start, end):
    """比較窓外の取得済み日付だけを照会し、集計の再取得や大きな本文の転送を避ける。"""
    rows = query(client, database, """SELECT day FROM daily_aggregates
        WHERE origin=? AND scope=? AND day>=? AND day<?
        AND json_valid(payload_json)
        AND json_extract(payload_json,'$.origin')=origin AND json_extract(payload_json,'$.date')=day
        AND (json_extract(payload_json,'$.limited')=0 OR json_extract(payload_json,'$.limited')='[]')
        AND (scope!='ga4' OR json_array_length(json_extract(payload_json,'$.totals'))>0)""",
        ORIGIN, scope, start.isoformat(), (end - timedelta(days=13)).isoformat())
    return {date.fromisoformat(row['day']) for row in rows}


def previous_backfill(client, database, scope):
    rows = query(client, database, 'SELECT payload_json FROM monitor_snapshots WHERE kind=? AND record_key=?',
                 KIND, 'backfill:' + scope)
    try:
        return date.fromisoformat(json.loads(rows[0]['payload_json'])['day']) if rows else None
    except ERRORS:
        return None


def remember_backfill(client, database, scope, day, now):
    query(client, database, """INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at) VALUES(?,?,?,?)
        ON CONFLICT(kind,record_key) DO UPDATE SET payload_json=excluded.payload_json,updated_at=excluded.updated_at""",
        KIND, 'backfill:' + scope, json.dumps({'day': day.isoformat()}), now.isoformat())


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
        older_available = older_history(client, database, scope, start, end)
        cursor = previous_backfill(client, database, scope)
        recent_count = 2 if scope == 'ga4' else 1
        for day in collection_dates(history, end, scope, start, older_available=older_available, cursor=cursor):
            if day < end - timedelta(days=recent_count - 1):
                # API障害でも次回は次の欠損を試す。確定集計本体は成功した時だけ更新する。
                remember_backfill(client, database, scope, day, now)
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
    # 時間帯ごとの改善は「日付-時間帯」の記録名になる。待ち日数の計算には日付だけを使う。
    return [{**json.loads(row['payload_json']), 'period_end': row['record_key'].split('/')[1][:10]} for row in rows]


def priority_search(fetch, property_id, end):
    """確定済みSearch Consoleの指定語別平均掲載順位。実際の自然検索の順位は別に観測する。"""
    goals = ranking_goals()
    start = end - timedelta(days=goals['stableDays'] - 1)
    targets = goals['web']
    catalog = web_catalog()
    secondary = [{'id': identifier, 'query': catalog[identifier]['検索語']} for identifier in goals['evaluationWeb']]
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
    result = {'status': 'unavailable', 'date': None, 'updated_at': None, 'runs': [], 'google': [], 'ai': [], 'brand_service': {'status': 'unavailable'}}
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
        web_catalog_rows = web_catalog()
        web.update({identifier: web_catalog_rows[identifier]['検索語'] for identifier in goals['evaluationWeb']})
        catalog = questions()
        ai = {identifier: catalog[identifier]['質問'] for identifier in (*QUESTION_FIXED, brand_service_review.QUESTION_ID)}
        runs = [{key: row.get(key) for key in ('date', 'slot', 'status', 'finished_at', 'active')}
                for row in cycle['runs'] if row.get('date') == cycle['date']]
        google, ai_rows = [], []
        for row in cycle['latest']:
            identifier = row.get('id')
            is_google = row.get('provider') in ('google', 'google-local') and row.get('kind') == 'web' and identifier in web
            is_ai = row.get('kind') == 'ai' and identifier in ai
            if not (is_google or is_ai):
                continue
            if row.get('query') != (web if is_google else ai)[identifier] or date.fromisoformat(row['date']) > cycle_day:
                continue
            observed = {key: row.get(key) for key in ('id', 'query', 'provider', 'date', 'slot', 'at', 'hit', 'position',
                'result_count', 'position_kind', 'overview_seen', 'overview_hit', 'candidate_position', 'citation_position', 'mentioned',
                'search_context')}
            observed['observation_status'] = 'current' if row['date'] == day.isoformat() else 'prior'
            requires_local = is_google and row['provider'] == 'google-local'
            requires_tokyo = is_google and row['provider'] == 'google' and cycle.get('google_search_city') == '東京'
            def location_valid(context):
                if requires_local:
                    return local_context(context)
                if requires_tokyo:
                    return tokyo_context(context)
                return True
            observed['history'] = [{key: item.get(key) for key in ('date', 'slot', 'hit', 'position', 'candidate_position', 'search_context', 'plan_version')}
                                   for item in row.get('history', []) if location_valid(item.get('search_context'))]
            if is_google:
                if not clean_web_context(observed.get('search_context'), row['provider']) or not location_valid(observed.get('search_context')):
                    continue
                if requires_local:
                    observed['local_hyogo_confirmed'] = hyogo_local_context(observed['search_context'])
                    for item in observed['history']:
                        item['local_hyogo_confirmed'] = hyogo_local_context(item['search_context'])
                observed['primary_goal'] = identifier in primary and (not requires_local or observed['local_hyogo_confirmed'])
                observed['position_kind'] = 'retrieved-link-order'
                google.append(observed)
            else:
                observed['quality'] = {key: row.get('quality', {}).get(key) for key in
                                       ('citation', 'mention', 'coverage', 'recommendation', 'candidate',
                                        'accuracy', 'comparison_review', 'confounded', 'observation_id',
                                        'model', 'instruction_version', 'reviewed_at')}
                ai_rows.append(observed)
        result.update(status='current' if cycle_day == day else 'prior', date=cycle['date'], updated_at=records[0]['updated_at'],
                      runs=runs, google=google, ai=ai_rows, google_search_city=cycle.get('google_search_city'),
                      google_location_conditions=cycle.get('google_location_conditions'))
        brand = cycle.get('brand_service_review') or {}
        if brand.get('date'):
            brand_day = date.fromisoformat(brand['date'])
            if brand_day <= cycle_day:
                valid_basis = brand.get('basis_version') == brand_service_review.basis_version(ROOT)
                status = brand.get('status')
                result['brand_service'] = {'date': brand['date'], 'status': status if status in ('pending', 'reviewed') and (status != 'reviewed' or valid_basis) else 'unavailable',
                      'observation_status': 'current' if brand_day == day else 'prior',
                      'basis_matches': valid_basis, 'observed': brand.get('observed'), 'reviewed_at': brand.get('reviewed_at'),
                      'rows': brand.get('rows', []) if status == 'reviewed' and valid_basis else []}
    except ERRORS:
        # 同期なし・形式不一致は未確認とし、確定集計の作成は継続する。
        pass
    return result


ADMIN_ACTIONS = {
    'search-availability': '検索登録の状態を確認',
    'search-observation-recovery': '一次媒体の観測を確認',
    'search-observation-plan-update': '改版後の定点検索を確認',
    'monitor-failure': '監視失敗を確認',
    'measurement-warmup': '計測の蓄積を確認',
    'measurement-diagnosis': '計測の診断を確認',
    **{f'gap-{scope}': f'{name}の欠損を補完' for scope, name in (('ga4','GA4'), ('overall','検索全体'), ('generativeAi','生成AI面'), ('queries','検索語'))},
    'ga4-empty-days': 'GA4の欠測を確認',
    'cloudflare-review': 'Cloudflare公式更新を確認',
    'search-evidence-review': '比較調査の根拠を確認',
    'competitor-source-review': '他社の出典を確認',
    'connect-destinations': '遷移先の計測を確認',
    'form-journey-observe': 'Googleフォームへの誘導元を蓄積',
    'form-journey-review': 'Googleフォームへの誘導を点検',
}


def admin_observations(client, database, now):
    """自由文を転記せず、同期済み管理画面の既知の運用課題を示す。"""
    result = {'status': 'unavailable', 'updated_at': None, 'analysis_end': None,
              'actions': [], 'owner_confirmation_pending': None, 'index': {}, 'monitor': {}, 'measurement_days': {},
              'primary_observations': {}, 'official_pending': None, 'competitor_pending': None, 'competitor_prioritized': None, 'competitor_reviewed_sources': None}
    try:
        rows = query(client, database, "SELECT payload_json,updated_at FROM analyses WHERE origin=? AND kind='insights' ORDER BY updated_at DESC LIMIT 1", ORIGIN)
        if not rows:
            return result
        payload = json.loads(rows[0]['payload_json'])
        updated = datetime.fromisoformat(rows[0]['updated_at'].replace('Z', '+00:00'))
        end = date.fromisoformat(payload['end'])
        if (payload['origin'] != ORIGIN or updated.tzinfo is None or updated > now
                or end > now.date() or not isinstance(payload['recommendations'], list)
                or not isinstance(payload['owner_interviews'], list)):
            return result
        actions = [ADMIN_ACTIONS[row['id']] for row in payload['recommendations']
                   if isinstance(row, dict) and row.get('id') in ADMIN_ACTIONS]
        def count(value):
            return value if type(value) is int and value >= 0 else None

        aio = payload.get('aio') or {}
        index = (aio.get('visibility') or {}).get('index') or {}
        monitor = ((payload.get('history') or {}).get('monitoring') or {}).get('latest') or {}
        days = (payload.get('system') or {}).get('days') or {}
        cycle = aio.get('cycle') or {}
        runs = [row for row in cycle.get('runs', []) if row.get('date') == cycle.get('date')]
        latest_run = max(runs, key=lambda row: row.get('slot', 0), default={})
        providers = latest_run.get('providers', [])
        result.update(status='current' if updated.astimezone(JST).date() == now.astimezone(JST).date() else 'prior',
                      updated_at=rows[0]['updated_at'], analysis_end=end.isoformat(),
                      actions=actions, owner_confirmation_pending=sum(row.get('status') == 'pending' for row in payload['owner_interviews'] if isinstance(row, dict)),
                      index={**{key: count(index.get(key)) for key in ('indexed_count','judged_count','total')},
                             'date': index.get('date'), 'status': index.get('status')},
                      monitor={'checked_at': monitor.get('checked_at'),
                               'failed': sum(row.get('status') == 'fail' for row in monitor.get('checks', [])) if monitor else None},
                      measurement_days={key: count(days.get(key)) for key in SCOPES_DAILY},
                      primary_observations={'date': latest_run.get('date'), 'slot': latest_run.get('slot'),
                            'active': latest_run.get('active'), 'incomplete_providers': sum(
                                count(row.get('observed')) is not None and count(row.get('planned')) is not None
                                and row['observed'] < row['planned'] for row in providers if row.get('role') == 'primary') if latest_run else None},
                      official_pending=count((payload.get('cloudflare') or {}).get('pending_count')),
                      competitor_pending=count(cycle.get('competitor_pending_total')),
                      competitor_prioritized=len(cycle['competitor_review_queue']) if isinstance(cycle.get('competitor_review_queue'), list) else None,
                      competitor_reviewed_sources=(count(cycle['competitor_reviewed_total']) if 'competitor_reviewed_total' in cycle else
                                                   sum((count(row.get('reviewed_observations')) or 0) > 0 for row in cycle['competitor_candidates'] if isinstance(row, dict)) if isinstance(cycle.get('competitor_candidates'), list) else None))
    except (*ERRORS, TypeError, AttributeError):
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
    ga = analysis['scopes'].get('ga4', {})
    form_fields = ('form_clicks', 'form_referrals', 'form_via_contact', 'form_via_contact_clicks',
                   'form_referral_days', 'form_referral_full_days')
    form_journey = {'end': ga.get('end'), 'current': {}, 'previous': {}}
    if ga.get('comparison_start'):
        form_journey['comparison_start'] = ga['comparison_start']
    for period in ('current', 'previous'):
        measured = ga.get(period, {})
        form_journey[period] = {key: measured.get(key) for key in form_fields}
        form_journey[period]['guide_clicks'] = {name.split(' / ')[0]: count for name, count in measured.get('events', {}).items()
                                               if name.endswith(' / contact_guide_click')}
    form_journey['recommendation'] = form_journey_candidate(analysis, now.date())
    return {'origin': ORIGIN, 'date': now.date().isoformat(), 'checked_at': now.isoformat(), 'commit': commit,
            'status': 'candidates' if candidates else 'observation', 'coverage': completeness,
            'collection': results, 'candidates': candidates, 'form_journey': form_journey,
            'note': '確定集計に基づく候補だけです。AIOは実際の検索・出典と公式ページを別途照合します。本人確認・独立検収の既存条件を適用します。'}


def packet_version(evidence):
    """資料を組み立てた時刻だけを除き、個別観測の日時・内容を版に含める。"""
    content = {key: value for key, value in evidence.items() if key not in ('checked_at', 'packet_version')}
    return sha256(json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def send_packet(client, database, evidence, credentials, sender=request_json):
    key = 'mail:' + evidence['date']
    version = packet_version(evidence)
    previous = query(client, database, 'SELECT payload_json FROM monitor_snapshots WHERE kind=? AND record_key=?', KIND, key)
    if previous:
        record = json.loads(previous[0]['payload_json'])
        if record['status'] != 'sent' or record.get('version') == version:
            return record['status']
    if set(credentials['scopes']) != set(MAIL_SCOPES) or credentials['type'] != 'authorized_user':
        raise ValueError('本人宛通知用の既存Gmail認証を確認してください')
    headers = google_gmail_headers(credentials, MAIL_SCOPES, OWNER, sender)
    # 同じ版は1回だけ。結果不明の送信があれば、新しい版でも本人確認まで再送しない。
    claim = json.dumps({'status': 'pending', 'version': version})
    if previous:
        claimed = query(client, database, """UPDATE monitor_snapshots SET payload_json=?,updated_at=?
            WHERE kind=? AND record_key=? AND payload_json=? RETURNING record_key""",
            claim, evidence['checked_at'], KIND, key, previous[0]['payload_json'])
    else:
        claimed = query(client, database, """INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at) VALUES(?,?,?,?)
             ON CONFLICT(kind,record_key) DO NOTHING RETURNING record_key""",
            KIND, key, claim, evidence['checked_at'])
    if not claimed:
        return 'pending'
    message = EmailMessage()
    message['From'] = message['To'] = OWNER
    message['Subject'] = f'{SUBJECT} {evidence["date"]}'
    message.set_content(json.dumps({**evidence, 'packet_version': version}, ensure_ascii=False, indent=2))
    result = sender('https://gmail.googleapis.com/gmail/v1/users/me/messages/send', {**headers, 'Content-Type': 'application/json'},
                    json.dumps({'raw': urlsafe_b64encode(message.as_bytes()).decode()}).encode())
    if not result.get('id'):
        raise ValueError('通知の受付を確認できません')
    status = {'status': 'sent', 'message_id': result['id'], 'version': version}
    query(client, database, 'UPDATE monitor_snapshots SET payload_json=?,updated_at=? WHERE kind=? AND record_key=? AND payload_json=?',
          json.dumps(status), evidence['checked_at'], KIND, key, claim)
    return 'sent'


def publish_audience_reviews(client, database, history, now, ga_end, search_end):
    """クラウドの確定計測から訪問者の新しい確認対象を保存する。"""
    trend = daily_trend(ORIGIN, search_end, ga_end, days=28, history=history)
    for event in review_candidates({'trend': trend}, now.date().isoformat()):
        detail = {**event, 'fingerprint': event['revision'], 'active': True}
        query(client, database, """INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at)
             VALUES('admin_review_event',?,?,?) ON CONFLICT(kind,record_key) DO NOTHING""",
              f"audience:{event['key']}", json.dumps({'status': 'pending_review', 'detail': detail}, ensure_ascii=False),
              now.isoformat())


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
    audience_review_state = 'ready'
    try:
        publish_audience_reviews(client, database, HISTORY, now, ga_end, search_end)
    except ERRORS:
        audience_review_state = 'unavailable'
        print('訪問者の確認待ちの保存に失敗。判断資料の作成を継続します。')
    analysis = analyze(ORIGIN, search_end, ga_end)
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    evidence = packet(client, database, now, analysis, results, commit)
    evidence['audience_review_state'] = audience_review_state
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
    earlier = json.loads(previous[0]['payload_json']) if previous else {}
    evidence['official_practices'] = practice_snapshot(now, previous=earlier.get('official_practices', []))
    # 同日の再実行や日次資料の欠測があっても、直近の週次取得を再利用する。
    recent = query(client, database, 'SELECT payload_json FROM monitor_snapshots WHERE kind=? AND record_key BETWEEN ? AND ? ORDER BY record_key DESC LIMIT 1',
                   KIND, 'evidence:' + (now.date() - timedelta(days=7)).isoformat(), 'evidence:' + now.date().isoformat())
    weekly = json.loads(recent[0]['payload_json']).get('weekly_search_trends') if recent else None
    evidence['weekly_search_trends'] = weekly_snapshot(now, previous=weekly)
    evidence['priority_search'] = priority_search(fetch, config['search_property'], search_end)
    evidence['rank_observations'] = rank_observations(client, database, now.date())
    evidence['admin_observations'] = admin_observations(client, database, now)
    evidence['publication_sources'] = publication_evidence(client, database, now)
    evidence['packet_version'] = packet_version(evidence)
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
