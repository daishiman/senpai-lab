"""SerpApiの専用無料枠で、同じ重点語を明石と東京で繰り返し観測する。ブラウザー検索、追加購入、URL先の取得は行わない。"""

from datetime import date, datetime, timedelta
import fcntl
import json
from http.client import HTTPException
from math import ceil
from pathlib import Path
import re
import sys
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from zoneinfo import ZoneInfo

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'monitoring'))

from monitor_common import PRIVATE, atomic_write, store_json

ORIGIN = 'https://senpai-lab.com'
KEY_NAME = 'serpapi-free-key'
JAPAN = ZoneInfo('Asia/Tokyo')
MAX_MONTH, RESERVE = 250, 1
PARAMETERS = {'engine': 'google', 'google_domain': 'google.co.jp', 'device': 'mobile',
              'hl': 'ja', 'gl': 'jp'}
LOCATIONS = {'明石': 'Akashi,Hyogo,Japan', '東京': 'Tokyo,Tokyo,Japan'}
# 検索語中の地域名と、検索する人の現在地を独立に扱う。
DAILY = ('明石 AI 業務効率化', '兵庫 AI 業務効率化')
REPEAT = ('明石 AI 業務自動化', '兵庫 AI 業務改善', '兵庫 AI 業務自動化', '明石 AI 業務改善')
EXTRA = ('明石 AI 事務 自動化', '兵庫 AI 事務 自動化')
TERMS = DAILY + REPEAT + EXTRA
MESSAGES = {
    'unset': '他社順位の取得は未接続です。SerpApiの専用無料キーを接続すると翌朝から調べます。',
    'blocked': '無料プランと残り枠を確認できないため、検索を止めました。',
    'paused': '通信または取得結果を確認できず、本日の検索を止めました。',
    'limit': '無料枠の残りか時間あたりの上限に達したため、本日の検索を止めました。',
    'ok': '本日分の取得を完了しました。',
}


class RejectRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError('接続先の変更')


def request_json(endpoint, key, **params):
    # URLと例外にはキーが入る。応答の原文、URL、例外文はログや保存先に渡さない。
    url = 'https://serpapi.com/' + endpoint + '?' + urlencode({**params, 'api_key': key})
    with build_opener(RejectRedirect()).open(url, timeout=14) as stream:
        result = json.loads(stream.read(4_000_000))
    if not isinstance(result, dict) or 'error' in result:
        raise ValueError('APIの応答を確認してください')
    return result


def budget(account, today):
    """次回更新日を含めず残日数を数える。無料の最後の1回と追加クレジットは使わない。"""
    keys = ('searches_per_month', 'plan_searches_left', 'total_searches_left', 'this_month_usage',
            'this_hour_searches', 'account_rate_limit_per_hour')
    if (not isinstance(account, dict) or account.get('account_status') != 'Active'
            or account.get('plan_name') not in ('Free', 'Free Plan')
            or account.get('plan_monthly_price') != 0 or account.get('extra_credits') != 0
            or any(type(account.get(k)) is not int or account[k] < 0 for k in keys)):
        raise ValueError('専用の無料プランであることを確認できません')
    cap, left, total, used, hourly, limit = (account[k] for k in keys)
    renewal = date.fromisoformat(account['plan_renewal_date'])
    days = (renewal - today).days
    if not 1 <= days <= 31 or not 0 < cap <= MAX_MONTH or left != total or left + used != cap:
        raise ValueError('無料枠の内訳を確認できません')
    quota = min(ceil(max(0, left - RESERVE) / days), max(0, min(limit, 50) - hourly))
    return {'left': left, 'renewal': renewal.isoformat(), 'cap': cap, 'quota': quota}


def queue(last):
    """同じ語を両地点で取得。通常の8回は毎日2語と隔日2語、端数は事務自動化へ。"""
    def observed(term, city):
        return last.get(city, {}).get(term, {}).get('day', '')

    def by_age(terms):
        return sorted(terms, key=lambda term: sorted(observed(term, city) for city in LOCATIONS))

    regular = by_age(REPEAT)
    for term in (*DAILY, *regular[:2], *by_age(EXTRA), *regular[2:]):
        for city in sorted(LOCATIONS, key=lambda c: observed(term, c)):
            yield term, city


def position(links):
    own = urlsplit(ORIGIN).hostname
    return next((i for i, link in enumerate(links, 1) if link['host'] in (own, 'www.' + own)), None)


def by_city(state):
    # 旧版は明石のスマホだけ。東京の実績を補完しない。
    if 'locations' not in state:
        state['locations'] = {'明石': state.pop('last', {})}
    return state['locations']


def extract(result):
    """自然検索の先頭10枠。取得失敗や欠損を圏外として記録しない。"""
    if result['search_metadata']['status'] != 'Success':
        raise ValueError('取得に失敗')
    items = result.get('organic_results')
    if items in ([], None) and result.get('search_information', {}).get('organic_results_state') == 'Fully empty':
        return []
    if not isinstance(items, list) or not items:
        raise ValueError('掲載情報なし')
    links = []
    for rank, row in enumerate(items[:10], 1):
        url = urlsplit(row['link'])
        site = url.hostname or ''
        if (row.get('position') != rank or url.scheme not in ('http', 'https') or url.username is not None
                or not re.fullmatch(r'[a-zA-Z0-9.-]+', site) or not isinstance(row['title'], str)):
            raise ValueError('結果形式の不一致')
        links.append({'host': site, 'page': (url.path or '/')[:240], 'title': row['title'][:90]})
    return links


def collect(path, day, state, key, fetch):
    last = by_city(state)
    current = {'day': day.isoformat(), 'status': 'blocked', 'used': 0, 'checked': 0}
    state['current'] = current
    try:
        first = budget(fetch('account.json', key), day)
        plan = list(queue(last))[:first['quota']]
        current.update(first, quota=len(plan))
        for term, city in plan:
            if current['used']:
                # 他の利用や更新日の切替、反映遅延があればさらに送信しない。
                live = budget(fetch('account.json', key), day)
                if live['renewal'] != first['renewal'] or live['left'] != current['left'] or not live['quota']:
                    return
            current.update(status='paused', used=current['used'] + 1, left=current['left'] - 1)
            # 通信が途中で終わっても、同日の再起動で二重に送信しない。
            store_json(path, state)
            links = extract(fetch('search.json', key, q=term, location=LOCATIONS[city], **PARAMETERS))
            records = last.setdefault(city, {})
            previous = records.get(term, {})
            samples = previous.get('samples', [])
            samples.append({'day': current['day'], 'position': position(links), 'depth': len(links)})
            records[term] = {'day': current['day'], 'links': links, 'samples': samples[-30:]}
            current.update(checked=current['checked'] + 1, status='blocked')
        current['status'] = 'ok' if current['checked'] else 'limit'
    finally:
        store_json(path, state)


def refresh(history, private, origin, now, *, fetch=request_json):
    """日次の収集ロック内で呼ぶ。同日中はプロセスの重複・復旧でも検索を追加しない。"""
    if origin != ORIGIN:
        return
    day = now.astimezone(JAPAN).date()
    path = Path(history) / 'organic-ranks' / 'latest.json'
    key_path = Path(private) / KEY_NAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (path.parent / 'run.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            state = json.loads(path.read_text()) if path.exists() else {'last': {}}
            current = state.get('current', {})
            if current.get('day', '') >= day.isoformat() and current.get('status') != 'unset':
                return
            if not key_path.exists():
                if current.get('status') == 'unset':
                    return
                state['current'] = {'day': day.isoformat(), 'status': 'unset'}
                store_json(path, state)
                return
            if not key_path.is_file() or key_path.is_symlink() or key_path.stat().st_mode & 0o077:
                key = ''
            else:
                key = key_path.read_text().strip()
            if not re.fullmatch(r'[a-fA-F0-9]{64}', key):
                state['current'] = {'day': day.isoformat(), 'status': 'blocked'}
                store_json(path, state)
                return
            collect(path, day, state, key, fetch)
    except (OSError, ValueError, KeyError, AttributeError, TypeError, IndexError, OverflowError, HTTPException):
        print('順位APIの確認を停止しました。無料枠・接続・保存記録を確認してください。')


def summary(history):
    """検索先の応答全体と接続設定はローカルの履歴にも管理画面にも送らない。"""
    path = Path(history) / 'organic-ranks' / 'latest.json'
    plan = {'daily': DAILY, 'repeat': REPEAT, 'extra': EXTRA, 'cities': list(LOCATIONS)}
    if not path.exists():
        return {**plan, 'status': 'unset', 'message': MESSAGES['unset'], 'rows': []}
    try:
        state = json.loads(path.read_text())
        today = state['current']
        rows = []
        last = by_city(state)
        for term in TERMS:
            for city in LOCATIONS:
                record = last.get(city, {}).get(term)
                if not record:
                    continue
                hits = record['links']
                pos = position(hits)
                samples = record.get('samples', [{'day': record['day'], 'position': pos, 'depth': len(hits)}])
                rows.append({'term': term, 'city': city, 'day': record['day'], 'position': pos, 'depth': len(hits),
                             'page': hits[pos-1]['page'] if pos else '', 'results': hits, 'samples': samples})
        return {**plan, **{k: today[k] for k in ('day', 'status', 'cap', 'renewal', 'left', 'checked', 'quota') if k in today},
                'message': MESSAGES[today['status']], 'rows': rows}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {**plan, 'status': 'blocked', 'message': MESSAGES['blocked'], 'rows': []}


def setup(private=PRIVATE, *, fetch=request_json):
    """Mac上で専用の無料アカウントを接続する。キーは端末から非表示で入力する。"""
    from getpass import getpass
    if not sys.stdin.isatty():
        raise ValueError('ターミナルから実行してください')
    secret = getpass('SerpApi 専用無料アカウントのAPIキー（非表示）: ').strip()
    if not re.fullmatch(r'[a-fA-F0-9]{64}', secret):
        raise ValueError('キーを確認してください')
    info = budget(fetch('account.json', secret), datetime.now(JAPAN).date())
    private.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not info['quota']:
        raise ValueError('本日の検索枠がありません')
    atomic_write(private / KEY_NAME, secret + '\n')
    print(f"無料枠を確認しました。残り{info['left']}回、更新日{info['renewal']}。次の朝の収集時に開始します。")


if __name__ == '__main__':
    if sys.argv[1:] != ['--enable-free']:
        raise SystemExit('接続する場合は --enable-free を指定してください。')
    try:
        setup()
    except (OSError, ValueError, KeyError, TypeError, HTTPException, EOFError):
        raise SystemExit('接続を中止しました。専用の無料プラン、APIキー、通信状態を確認してください。') from None
