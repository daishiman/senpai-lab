"""Bright Dataの無料クレジットで、日本語のGoogle自然検索を毎朝2地点から観測する。"""

from calendar import monthrange
from datetime import datetime
import fcntl
from getpass import getpass
from http.client import HTTPException
from time import sleep
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'monitoring'))

from monitor_common import PRIVATE, atomic_write, store_json

ORIGIN = 'https://senpai-lab.com'
KEY_NAME = 'brightdata-serp.json'
JAPAN = ZoneInfo('Asia/Tokyo')
MAX_MONTH, RESERVE = 5000, 8
BILLING = 'https://api.brightdata.com/billing/autorecharge'
CREDITS = 'https://api.brightdata.com/trials/free_tier'
SEARCH = 'https://ub.api.brightdata.com/request'
LOCATIONS = {'明石': 'Akashi,Hyogo,Japan', '東京': 'Tokyo,Tokyo,Japan'}
REGIONS = ('明石', '兵庫')
# 同じ組み合わせを毎朝優先する。検索地点と検索語中の地名は別の条件。
PRIMARY = ('AI 業務効率化', 'AI 業務自動化', 'AI 業務改善', 'AI 事務 自動化')
RELATED = (
    '業務自動化', 'AI 自動化', 'AI 業務効率化 支援', 'AI 業務自動化 会社',
    'AI 業務効率化 導入支援', 'AI エージェント 構築', '問い合わせ AI 自動化', 'AI 問い合わせ対応',
    'AI 業務アプリ', 'AI 資料作成', 'AI システム開発', 'AI アプリ開発',
    'AI 業務効率', 'AI 社内ナレッジ', '競合AI', 'AI 活用支援',
    'AI 導入支援', '生成AI 導入支援', 'AI導入支援 中小企業', 'AI 中小企業',
    'AI コンサル', 'AI 相談', 'AI 伴走支援', 'AI 支援会社',
    'AI 導入', 'AI 無料相談', 'AI コンサルティング', 'AI 導入 費用',
    'AI 導入 料金', 'AI 開発 料金', 'AI 社内ルール 策定', '生成AI 研修 企業',
    'AI 研修 法人', 'AI 社員研修', 'AI 社内研修', '生成AI 研修',
)
# 優先する業務に絞り、既存の照合表にない意図も含める。
SUPPLEMENT = (
    'AI 業務改善 支援', 'AI 自動化 費用', 'AI 業務効率化 事例', 'AI 業務改善 相談',
    'AI 中小企業 業務自動化',
    # 欠測日などで残枠が多いときだけ、同じ重点業務の依頼・費用の条件まで確認する。
    'AI 自動化 相談', 'AI 業務効率化 費用', 'AI 業務効率化 会社', 'AI 業務自動化 事例', 'AI 業務改善 会社',
)
RELATED += SUPPLEMENT
TOPICS = PRIMARY + RELATED
COST = len(REGIONS) * len(LOCATIONS)
MESSAGES = {
    'unset': 'Bright Dataは未接続です。無料枠と接続設定の確認後、毎朝の調査が始まります。',
    'blocked': '接続設定・無料枠・自動入金オフを確認できないため、検索を停止しました。',
    'paused': '検索を一時停止しています。順位を確認できた条件だけを集計しました。',
    'limit': '両地点を調べる無料枠が足りないため、本日の検索を止めました。',
    'partial': '取得できた条件だけを集計しました。判定保留の条件は次回の観測で確認します。',
    'ok': '本日分の取得を完了しました。',
}


class RejectRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError('接続先の変更')


def request_json(endpoint, key, body=None):
    # 転送・例外表示を避け、認証情報は指定先のAuthorizationヘッダーだけに送る。
    payload = json.dumps(body).encode() if body is not None else None
    req = Request(endpoint, data=payload, headers={'Authorization': 'Bearer ' + key,
                                                  'Content-Type': 'application/json'})
    with build_opener(RejectRedirect()).open(req, timeout=80 if endpoint == SEARCH else 15) as stream:
        result = json.loads(stream.read(4_000_000))
    if not isinstance(result, dict) or 'error' in result or 'errors' in result:
        raise ValueError('APIの応答を確認してください')
    return result


def credits(account):
    cap, used, left = (account[k] for k in ('included_credits', 'used_credits', 'left_credits'))
    if (account.get('is_enabled') is not True
            or any(type(n) is not int or n < 0 for n in (cap, used, left))
            or not 0 < cap <= MAX_MONTH or used + left != cap):
        raise ValueError('無料枠の内訳を確認できません')
    return cap, left


def require_no_recharge(account):
    if not all(account.get(kind, {}).get('enabled') is False for kind in ('regular', 'dataset')):
        raise ValueError('自動入金がオフであることを確認できません')


def terms(topics):
    return [f'{region} {topic}' for topic in topics for region in REGIONS]


def plan(day, left):
    """残日数で配分し、検索語の地域2つ・検索地点2つを揃えて取得する。"""
    days = monthrange(day.year, day.month)[1] - day.day + 1
    remaining = max(0, left - RESERVE) // COST
    groups = (remaining + days - 1) // days
    return [(term, city) for term in terms(TOPICS[:groups]) for city in LOCATIONS]


def payload(term, city, zone):
    query = urlencode({'q': term, 'hl': 'ja', 'gl': 'jp', 'uule': LOCATIONS[city], 'brd_mobile': 1})
    return {'zone': zone, 'url': 'https://www.google.com/search?' + query,
            # スマホの3件目以降がGoogleの中継リンクのままだと自社も競合も判定できない。
            'format': 'raw', 'data_format': 'parsed_light', 'headers': {'x-unblock-resolve-links': '10'}}


def position(links):
    own = urlsplit(ORIGIN).hostname
    return next((i for i, link in enumerate(links, 1) if link['host'] in (own, 'www.' + own)), None)


def by_city(state):
    # 旧版は明石のスマホだけ。東京の実績を補完しない。
    if 'locations' not in state:
        state['locations'] = {'明石': state.pop('last', {})}
    return state['locations']


def extract(result, term):
    """広告等を含むglobal_rankと、自然検索の配列内での順位を区別する。"""
    items = result['organic']
    if not isinstance(items, list) or result.get('error'):
        raise ValueError('掲載情報なし')
    if result.get('spelling', {}).get('original_empty') is True:
        return []
    detected = result.get('general', {}).get('detected_query')
    if not items or (detected and ''.join(detected.casefold().split()) != ''.join(term.casefold().split())):
        raise ValueError('検索語または取得内容の不一致')
    links = []
    for row in items[:10]:
        url = urlsplit(row['link'])
        site = url.hostname or ''
        title = row.get('title', site)
        if (url.scheme not in ('http', 'https') or url.username is not None or
                not re.fullmatch(r'[a-zA-Z0-9.-]+', site) or not isinstance(title, str)):
            raise ValueError('結果形式の不一致')
        links.append({'host': site, 'page': (url.path or '/')[:240], 'title': title[:90]})
    return links


def collect(path, day, state, key, zone, fetch, *, extend=False):
    last = by_city(state)
    if extend:
        # 明示的な追加取得では、すでに観測した語と地点を残して日次予定の不足分だけ調べる。
        current = state['current']
        current['status'] = 'blocked'
        current.pop('can_resume', None)
    else:
        current = {'provider': 'brightdata', 'day': day.isoformat(), 'status': 'blocked', 'used': 0, 'checked': 0}
        state['current'] = current
    try:
        cap, left = credits(fetch(CREDITS, key))
        require_no_recharge(fetch(BILLING, key))
        prior = state.get('budget', {})
        if prior.get('month') == day.strftime('%Y-%m'):
            left = min(left, prior['left'])
        requests = plan(day, left + (current['used'] if extend else 0))
        if extend:
            # 同日の送信分も今日の配分に含める。足りない分だけが新規の対象。
            already = current.get('sent', [])
            requests = [(term, city) for term, city in requests if [term, city] not in already
                        and last.get(city, {}).get(term, {}).get('day') != current['day']]
            if not requests:
                current['status'] = 'partial' if current.get('unconfirmed') else 'ok'
                return
        current.update(cap=cap, left=left, quota=current['used'] + len(requests))
        # 検索会社側の反映待ちでも同じ無料枠を翌日に再利用しない。
        state['budget'] = {'month': day.strftime('%Y-%m'), 'left': left}
        streak = 0
        for term, city in requests:
            if current['used']:
                # 共用枠を毎回再確認。反映が遅い場合も送信済みの分を差し引く。
                total, available = credits(fetch(CREDITS, key))
                if total != cap:
                    return
                current['left'] = min(current['left'], available)
                if current['left'] <= RESERVE:
                    current['status'] = 'limit'
                    return
            current.update(status='paused', used=current['used'] + 1, left=current['left'] - 1)
            current.setdefault('sent', []).append([term, city])
            state['budget']['left'] = current['left']
            store_json(path, state)
            result = None
            try:
                result = fetch(SEARCH, key, payload(term, city, zone))
                links = extract(result, term)
            except (ValueError, KeyError, TypeError, AttributeError, TimeoutError, HTTPException) as error:
                # 取得済みでも順位が確定しない組は実績に含めず、同日の再課金も避ける。
                if result is None and not isinstance(error, (TimeoutError, HTTPException, json.JSONDecodeError)):
                    raise
                if result is not None and (not isinstance(result, dict) or not isinstance(result.get('organic'), list) or result.get('error') or result.get('errors')):
                    raise
                current['unconfirmed'] = current.get('unconfirmed', 0) + 1
                streak += 1
                if streak >= 3:
                    current['can_resume'] = True
                    return
                continue
            streak = 0
            records = last.setdefault(city, {})
            previous = records.get(term, {})
            samples = previous.get('samples', [])
            samples.append({'day': current['day'], 'position': position(links), 'depth': len(links)})
            records[term] = {'day': current['day'], 'links': links, 'samples': samples[-30:]}
            current.update(checked=current['checked'] + 1, status='blocked')
        if current.get('unconfirmed'):
            current['status'] = 'partial'
        else:
            current['status'] = 'ok' if current['checked'] else 'limit'
    finally:
        store_json(path, state)


def check(key, zone):
    if not re.fullmatch(r'[a-zA-Z0-9._~-]{16,512}', key) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', zone):
        raise ValueError('APIキーとゾーン名を確認してください')


def refresh(history, private, origin, now, *, fetch=request_json, extend=False):
    """日次の収集ロック内で呼ぶ。同日の未送信分は明示した場合だけ補う。"""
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
            if extend:
                if (current.get('day') != day.isoformat() or current.get('provider') != 'brightdata'
                        or not current.get('checked') or current['used'] >= len(TOPICS) * COST
                        or not ((current['status'] == 'ok' and current['checked'] == current.get('quota'))
                                or (current['status'] == 'paused' and current.get('can_resume') is True
                                    and len(current['sent']) == current['used'] < current['quota']))):
                    return
            elif current.get('day', '') >= day.isoformat() and current.get('status') != 'unset':
                return
            if not key_path.exists():
                if current.get('status') == 'unset':
                    return
                state['current'] = {'day': day.isoformat(), 'status': 'unset'}
                store_json(path, state)
                return
            try:
                if not key_path.is_file() or key_path.is_symlink() or key_path.stat().st_mode & 0o077:
                    raise ValueError('接続ファイルの権限')
                config = json.loads(key_path.read_text())
                key, zone = config['key'], config['zone']
                check(key, zone)
            except (OSError, ValueError, TypeError, KeyError):
                state['current'] = {'day': day.isoformat(), 'status': 'blocked'}
                store_json(path, state)
                return
            collect(path, day, state, key, zone, fetch, extend=extend)
    except (OSError, ValueError, KeyError, AttributeError, TypeError, IndexError, OverflowError, HTTPException):
        print('順位APIの確認を停止しました。無料枠・接続・保存記録を確認してください。')


def morning(history, private, origin, now, *, fetch=request_json, wait=sleep):
    # 通信や形式の不一致が続いた場合だけ間を置く。残高・課金設定エラーや進展のない回は再開しない。
    refresh(history, private, origin, now, fetch=fetch)
    checked = 0
    for delay in (30, 60):
        report = summary(history)
        if (report['status'] != 'paused' or not report.get('can_resume') or report.get('day') != now.astimezone(JAPAN).date().isoformat()
                or report.get('checked', 0) <= checked or report['used'] >= report['quota']):
            break
        checked = report['checked']
        wait(delay)
        refresh(history, private, origin, now, fetch=fetch, extend=True)


def summary(history):
    """検索先の応答全体と接続設定はローカルの履歴にも管理画面にも送らない。"""
    path = Path(history) / 'organic-ranks' / 'latest.json'
    plan = {'provider': 'brightdata', 'daily': terms(PRIMARY), 'related': terms(RELATED), 'cities': list(LOCATIONS)}
    if not path.exists():
        return {**plan, 'status': 'unset', 'message': MESSAGES['unset'], 'rows': []}
    try:
        state = json.loads(path.read_text())
        today = state['current']
        if 'renewal' in today:
            today = {'status': 'unset'}
        rows = []
        last = by_city(state)
        for term in terms(TOPICS):
            for city in LOCATIONS:
                record = last.get(city, {}).get(term)
                if not record:
                    continue
                hits = record['links']
                pos = position(hits)
                samples = record.get('samples', [{'day': record['day'], 'position': pos, 'depth': len(hits)}])
                rows.append({'term': term, 'city': city, 'day': record['day'], 'position': pos, 'depth': len(hits),
                             'page': hits[pos-1]['page'] if pos else '', 'results': hits, 'samples': samples})
        return {**plan, **{k: today[k] for k in ('day', 'status', 'cap', 'left', 'used', 'checked', 'quota', 'unconfirmed', 'can_resume') if k in today},
                'message': MESSAGES[today['status']], 'rows': rows}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {**plan, 'status': 'blocked', 'message': MESSAGES['blocked'], 'rows': []}


def setup(private=PRIVATE, *, fetch=request_json):
    """無料クレジットを確認してから端末だけに保存。接続確認で順位検索を消費しない。"""
    if not sys.stdin.isatty():
        raise ValueError('ターミナルから実行してください')
    zone = input('Bright Data のSERP APIゾーン名: ').strip()
    secret = getpass('Bright Data のAPIキー（非表示）: ').strip()
    check(secret, zone)
    cap, left = credits(fetch(CREDITS, secret))
    require_no_recharge(fetch(BILLING, secret))
    if left < RESERVE + COST:
        raise ValueError('無料枠の不足')
    private.mkdir(parents=True, exist_ok=True, mode=0o700)
    atomic_write(private / KEY_NAME, json.dumps({'key': secret, 'zone': zone}) + '\n')
    print(f'Bright Dataの無料枠を確認しました。残り{left} / {cap}回。次の朝の収集時に開始します。')


if __name__ == '__main__':
    if sys.argv[1:] != ['--enable-free']:
        raise SystemExit('接続する場合は --enable-free を指定してください。')
    try:
        setup()
    except (OSError, ValueError, KeyError, TypeError, HTTPException, EOFError):
        raise SystemExit('接続を中止しました。Bright Dataの無料枠・キーの権限・ゾーン名・通信状態を確認してください。') from None
