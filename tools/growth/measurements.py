"""日次収集・検索の定期観測・手動診断で共有するGoogle計測の取得処理。"""

from datetime import date, timedelta
import json
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from knowledge import daily_report, save
from official_signals import unsettled

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/analytics'))
from bing_webmaster import load_summary as load_bing_summary, refresh as refresh_bing_summary
from bing_pages import LIMIT as BING_PAGE_LIMIT


def started_on(settings, history=None, origin=None):
    """開始日の指定がなければ、対象サイトの最初の正常な収集記録を比較の基準にする。"""
    try:
        return date.fromisoformat(settings.get('measurement_started_on', ''))
    except (ValueError, TypeError):
        pass
    if history is not None:
        for path in sorted((history / 'collection').glob('????-??-??.json')):
            try:
                record = json.loads(path.read_text())
                if record.get('origin') == origin and record.get('configured') and record.get('exit_code') == 0 and record.get('date') == path.stem:
                    return date.fromisoformat(path.stem)
            except (OSError, ValueError, TypeError, AttributeError):
                continue
    return None


def ends(now, settings):
    ga = now.astimezone(ZoneInfo(settings.get('timezone', 'Asia/Tokyo'))).date() - timedelta(days=1)
    search = now.astimezone(ZoneInfo('America/Los_Angeles')).date() - timedelta(days=3)
    return ga, search


def unavailable(history, day, origin, scope):
    try:
        daily_report(history, day, origin, scope)
    except (OSError, ValueError, KeyError, TypeError):
        return True
    return False


def backfill_plan(history, origin, settings, ga_end, search_end, *, search_only=False):
    """同じ日を複数回収集せず、取得対象・日付・制限の不整合も再取得する。"""
    start = max(search_end - timedelta(days=13), started_on(settings, history, origin) or date.min)
    if search_only:
        # 開始日が検索の確定対象日より新しくても、定期観測の対象日は通常どおり取得する。
        start = min(start, search_end)
    day = search_end if search_only else ga_end - timedelta(days=1)
    rechecks = []
    while day >= start:
        ga = (not search_only and settings.get('ga_property') and
              (day >= ga_end - timedelta(days=2) or unavailable(history, day, origin, 'ga4')))
        search = (settings.get('search_property') and day <= search_end and
                  any(unavailable(history, day, origin, scope) for scope in ('overall', 'generativeAi', 'queries')))
        if ga or search:
            yield day, None if ga and search else 'ga4' if ga else 'search'
        if settings.get('search_property') and day <= search_end and not search and unsettled(history, origin, day, search_end):
            rechecks.append(day)
        day -= timedelta(days=1)
    # 取得済みの空の日は、欠けている日を補った後で確かめ直す。
    for day in rechecks:
        yield day, 'search'


def backfill(root, history, origin, settings, now, daily_cmd, *, search_only=False):
    ga_end, search_end = ends(now, settings)
    attempts = []
    codes = []
    for day, source in backfill_plan(history, origin, settings, ga_end, search_end, search_only=search_only):
        cmd = [*daily_cmd, '--date', day.isoformat()]
        if source:
            cmd.extend(['--source', source])
        code = subprocess.call(cmd, cwd=root)
        codes.append(code)
        attempts.append({'date': day.isoformat(), 'source': source or 'all', 'exit_code': code})
        # 1日分の失敗で他の欠損日の復旧を止めない。2回の失敗は接続側の問題とみなし、残りは次の実行で続ける。
        if codes.count(0) >= 3 or len(codes) - codes.count(0) >= 2:
            break
    return next((code for code in codes if code), 0), attempts


def daily_command(root, config):
    return [sys.executable, str(root / 'tools/analytics/日次レポート.py'), '--config', str(config), '--skip-unconfigured', '--archive']


def refresh_bing(history, private, origin, now, *, force=False):
    """公式Bing計測はGoogleとは別の状態で、日次に取得する。"""
    if origin != 'https://senpai-lab.com':
        return None
    prior = load_bing_summary(history, origin)
    collected = prior.get('api_connection', {}).get('checked_at') or ''
    pages = prior.get('url_info', {})
    today = now.astimezone(ZoneInfo('Asia/Tokyo')).date().isoformat()
    # 接続に成功していてもページの途中で止まった回は、当日の残りを確認する。
    resume = pages.get('resume') and 0 < pages.get('attempts', 0) < BING_PAGE_LIMIT
    if not force and not resume and pages.get('day', collected[:10]) == today and prior['api_connection']['status'] != 'error':
        return prior
    try:
        return refresh_bing_summary(history, private, origin, now)
    except (OSError, ValueError, TypeError):
        print('Bing公式計測の保存を確認できません。既存の検索計測は続けます。', flush=True)
        return prior


def refresh_search(root, history, private, origin, now):
    """米国西海岸の日付が切り替わった後の検索観測でも、新しい確定対象日を収集する。"""
    refresh_bing(history, private, origin, now)
    config = private / 'analytics.json'
    if not config.is_file():
        return 0
    try:
        settings = json.loads(config.read_text())
        if not settings.get('search_property') or not settings.get('output_dir'):
            return 0
        if settings.get('origin') != origin:
            raise ValueError('対象ドメイン不一致')
        code, attempts = backfill(root, history, origin, settings, now, daily_command(root, config), search_only=True)
    except (OSError, ValueError, TypeError, AttributeError):
        print('検索の追加日次集計に失敗しました。保存済みの記録から分析を継続します。', flush=True)
        return 1
    if attempts:
        save(history / 'measurement-checks' / (now.strftime('%Y-%m-%dT%H%M%S') + '-search.json'),
             {'origin': origin, 'checked_at': now.isoformat(), 'backfill': attempts, 'exit_code': code})
    return code


DIAGNOSIS_CHECKS = {
    'GA4': {'ga_stream_match': bool, 'public_measurement_match': bool, 'click_dimension_registered': bool,
            'recent_visits': list, 'property_realtime_events': list},
    'Search Console': {'search_property_match': bool},
}
DIAGNOSIS_FAILED, DIAGNOSIS_UNVERIFIED = '診断の実行失敗', '診断の鮮度または対象・設定が未確認'
DIAGNOSIS_LABELS = {
    'ga_stream_match': 'GA4ストリーム照合', 'public_measurement_match': '本番測定ID照合',
    'click_dimension_registered': 'クリック先の定義', 'recent_visits': '対象ドメインの訪問集計行',
    'property_realtime_events': 'プロパティのリアルタイムイベント種別',
    'search_property_match': 'Search Consoleのプロパティ照合',
}


def diagnosis_issues(configured, diagnosis, current):
    """設定済みの計測について、正常な値を確認できない診断項目の名前を返す。"""
    expected = {name: kind for source in configured for name, kind in DIAGNOSIS_CHECKS.get(source, {}).items()}
    checks = diagnosis.get('checks') or {}
    issues = []
    for name, kind in expected.items():
        check = checks.get(name)
        if not isinstance(check, dict) or check.get('status') != 'ok' or not isinstance(check.get('value'), kind) or check['value'] is False:
            issues.append(DIAGNOSIS_LABELS[name])
    if diagnosis.get('error'):
        issues.append(DIAGNOSIS_FAILED)
    if expected and not current:
        issues.append(DIAGNOSIS_UNVERIFIED)
    return issues


def diagnosis_configuration(settings):
    """診断時の設定変更を検出し、設定値そのものは診断に保存しない。"""
    values = [settings.get(key) for key in ('origin', 'ga_property', 'measurement_id', 'search_property')]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def diagnose(root, origin, settings, now):
    """認証・プロパティ・本番測定ID・カスタム定義・実測値を読み取り確認する。"""
    sys.path.insert(0, str(root / 'tools/analytics'))
    from connect import ADMIN, ga_match, pages, search_match
    from 日次レポート import google_token
    from 週次レポート import ga_limited, request_api
    from public_checks import fetch

    result = {'origin': origin, 'checked_at': now.isoformat(),
              'configuration': diagnosis_configuration(settings), 'checks': {}}
    checks = result['checks']

    def check(name, action):
        try:
            checks[name] = {'status': 'ok', 'value': action()}
        except (OSError, ValueError, KeyError, TypeError, ImportError, AttributeError) as error:
            checks[name] = {'status': 'unknown', 'reason': type(error).__name__, 'http_code': getattr(error, 'code', None)}

    if credentials := settings.get('credentials_file'):
        path = Path(credentials).expanduser().resolve(strict=True)
        if not path.is_file() or path.is_relative_to(root):
            raise ValueError('リポジトリ外の読み取り用認証を確認してください')
        os.environ['GOOGLE_APPLICATION_CREDENTIALS'] = str(path)
    if settings.get('ga_property'):
        expected = {key: settings.get(key) for key in ('ga_property', 'measurement_id')}
        check('ga_stream_match', lambda: ga_match(origin) == expected)
        check('public_measurement_match', lambda: bool(settings.get('measurement_id')) and
              re.findall(r'data-analytics="([^"]*)"', fetch(origin + '/')[0].decode('utf-8')) == [settings['measurement_id']])
        prop = str(settings['ga_property'])
        if not re.fullmatch(r'[0-9]+', prop):
            raise ValueError('GA4の数値プロパティIDを確認してください')

        def destinations():
            token = google_token('analytics')
            return any(row.get('parameterName') == 'link_destination' and row.get('scope') == 'EVENT'
                       for row in pages(ADMIN + f'properties/{prop}/customDimensions', token, 'customDimensions'))

        def daily_visits():
            token = google_token('analytics')
            endpoint = f'https://analyticsdata.googleapis.com/v1beta/properties/{prop}:runReport'
            payload = {'dateRanges': [{'startDate': '7daysAgo', 'endDate': 'today'}],
                       'dimensions': [{'name': 'date'}], 'metrics': [{'name': 'sessions'}, {'name': 'eventCount'}],
                       'dimensionFilter': {'filter': {'fieldName': 'hostName', 'stringFilter': {
                           'matchType': 'EXACT', 'value': urlsplit(origin).hostname}}}}
            data = request_api(endpoint, payload, token)
            if ga_limited(data):
                raise ValueError('取得制限')
            return [{'date': row['dimensionValues'][0]['value'], 'sessions': int(row['metricValues'][0]['value']),
                     'events': int(row['metricValues'][1]['value'])} for row in data.get('rows', [])]

        def realtime():
            token = google_token('analytics')
            endpoint = f'https://analyticsdata.googleapis.com/v1beta/properties/{prop}:runRealtimeReport'
            data = request_api(endpoint, {'dimensions': [{'name': 'eventName'}], 'metrics': [{'name': 'eventCount'}]}, token)
            # リアルタイムAPIはプロパティ単位。自社ホストの訪問と断定できないので代表イベントの件数だけ保持する。
            return [{'event': row['dimensionValues'][0]['value'], 'count': int(row['metricValues'][0]['value'])}
                    for row in data.get('rows', []) if row['dimensionValues'][0]['value'] in ('page_view', 'session_start', 'site_link_click')]

        check('click_dimension_registered', destinations)
        check('recent_visits', daily_visits)
        check('property_realtime_events', realtime)
    if settings.get('search_property'):
        check('search_property_match', lambda: search_match(origin) == settings['search_property'])
    return result
