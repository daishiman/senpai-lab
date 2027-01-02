"""Bright Dataの無料クレジットで、日本語のGoogle自然検索を毎朝2地点から観測する。"""

from calendar import monthrange
from collections import Counter
from copy import deepcopy
from datetime import date, datetime, timedelta
import fcntl
from getpass import getpass
from http.client import HTTPException
from urllib.error import URLError
from time import monotonic, sleep
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'monitoring'))

import ai_overview
import rank_health
from operating_schedule import RETRY_TIMES
import rank_notes as notes
from hyogo_areas import FIRST, PREFECTURE_KEY, PLACES as PRIORITY
from monitor_common import PRIVATE, atomic_write, store_json

ORIGIN = 'https://senpai-lab.com'
KEY_NAME = 'brightdata-serp.json'
JAPAN = ZoneInfo('Asia/Tokyo')
MAX_MONTH, RESERVE = 5000, 8
RECHECK_ROUNDS, RETRY_DELAY = 2, 15
# 自社が見つからないとき、掲載なしと判定するのに必要な取得件数。画面・集計と同じ基準。
MIN_DEPTH = 5
BILLING = 'https://api.brightdata.com/billing/autorecharge'
CREDITS = 'https://api.brightdata.com/trials/free_tier'
SEARCH = 'https://ub.api.brightdata.com/request'
LOCATIONS = {'明石': 'Akashi,Hyogo,Japan', '東京': 'Tokyo,Tokyo,Japan'}
REGIONS = (FIRST, PREFECTURE_KEY)
# 同じ組み合わせを毎朝優先する。検索地点と検索語中の地名は別の条件。
PRIMARY = ('AI 業務効率化', 'AI 業務自動化', 'AI 業務改善', 'AI 事務 自動化')
# 明石・兵庫を先に実行し、県内の主要な市を続けて調べる。検索語中の市名はLOCATIONS（スマホの検索地点）とは別。
RELATED = ('AI 導入支援', 'AI 業務効率化 支援', '競合AI', '生成AI 研修 企業', 'AI 自動化', 'AI 相談')
TOPICS = PRIMARY + RELATED
COST = len(REGIONS) * len(LOCATIONS)
MESSAGES = {
    'unset': 'Bright Dataは未接続です。無料枠と接続設定の確認後、毎朝の調査が始まります。',
    'blocked': '検索を停止しました。停止箇所と取得元の設定を確認してください。',
    'running': '検索結果を取得中です。応答待ちの条件は判定保留に含めていません。',
    'paused': '検索を一時停止しています。順位を確認できた条件だけを集計しました。',
    'limit': '無料枠の残りまたは本日の送信上限により、検索を止めました。',
    'partial': '取得できた条件だけを集計しました。判定保留の条件は集計から除いています。',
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
    if endpoint == CREDITS:
        req.add_header('Cache-Control', 'no-cache')
    with build_opener(RejectRedirect()).open(req, timeout=80 if endpoint == SEARCH else 15) as stream:
        try:
            raw = stream.read(4_000_000)
        except (OSError, HTTPException) as exc:
            if endpoint != SEARCH:
                raise
            # 本文を受け取れないときも、既に届いた課金の通知は判定に使う。
            issue = notes.describe(exc)
            issue.facts.update(notes.notification(getattr(stream, 'headers', None)))
            if type(getattr(stream, 'status', None)) is int:
                issue.facts['http'] = stream.status
            raise issue from None
        if endpoint == SEARCH:
            return notes.decode(raw, stream.status, stream.headers)
        result = json.loads(raw)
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


def schedule():
    # 収集が途中で止まっても、先頭8語に続けて明石・兵庫を全テーマそろえる。
    first = terms(PRIMARY) + [f'{area} {topic}' for area in REGIONS for topic in RELATED]
    common = [f'{area} {topic}' for topic in TOPICS for area in PRIORITY]
    base = list(dict.fromkeys(first + common))
    # 31日の月にも毎日80語を比較できる。余裕がある日は相談前の条件を深掘りする。
    base.extend(terms(['AI 導入 費用', 'AI 無料相談']))
    base.extend(f'{region} {topic}' for topic in ('AI 社内研修', 'AI 業務自動化 会社') for region in PRIORITY)
    return base


# 初回の計画は最大200件。一時障害の再送を含めても、1日にこの回数で止める。
MAX_SENDS = 320
# 再送は、本日の配分を使い切った後も、翌日以降の枠からこの割合まで先に使う。
RETRY_SHARE = 8


def plan(day, left):
    """残日数で配分し、検索地点の対を保ち、地域比較の語を優先する。"""
    days = monthrange(day.year, day.month)[1] - day.day + 1
    remaining = max(0, left - RESERVE) // COST
    groups = (remaining + days - 1) // days
    return [(term, city) for term in schedule()[:groups * len(REGIONS)] for city in LOCATIONS]


def prioritize_gaps(requests, last):
    # 先頭8語を固定し、明石・兵庫と他の6市の各枠内で前回そろわなかった語から調べる。
    primary = len(REGIONS) * len(PRIMARY) * len(LOCATIONS)
    # 午前の遅延が毎日同じ市・語に偏らないよう、同順位は従来の順序を使う。
    start = len(REGIONS) * len(TOPICS) * len(LOCATIONS)
    end = len(PRIORITY) * len(TOPICS) * len(LOCATIONS)
    def oldest(item):
        return min(last.get(city, {}).get(item[0], {}).get('day', '') for city in LOCATIONS)
    return (requests[:primary] + sorted(requests[primary:start], key=oldest)
            + sorted(requests[start:end], key=oldest) + requests[end:])


def focus_terms(run):
    # 計測を始めたときの重点語を使い、旧日の名前や取得優先度の変更を区別する。
    count = len(TOPICS) * len(PRIORITY)
    if run.get('plan') and len(run['plan']) >= count * len(LOCATIONS):
        return list(dict.fromkeys(q for q, _ in run['plan']))[:count]
    terms = schedule()[:count]
    if 'plan' not in run and any(q == FIRST + ' 業務自動化' for q,_ in run.get('sent', [])):
        return [t.removesuffix(' AI 自動化')+' 業務自動化' if t.endswith(' AI 自動化') else t for t in terms]
    return terms


def stagger_locations(requests):
    # 2語×2地点の枠内で A明石→B明石→A東京→B東京。失敗直後も同語を連送しない。
    order = requests.copy()
    for offset in range(0, len(order) - 3, 4):
        order[offset+1], order[offset+2] = order[offset+2], order[offset+1]
    return order


def payload(term, city, zone, *, overview=False):
    query = urlencode({'q': term, 'hl': 'ja', 'gl': 'jp', 'uule': LOCATIONS[city], 'brd_mobile': 1})
    if overview:
        query += '&brd_ai_overview=2'
    return {'zone': zone, 'url': 'https://www.google.com/search?' + query,
            # 解決件数は広告等も含む全体枠の番号。自然検索の10件目は全体の10枠を超える場合がある。
            'format': 'raw', 'data_format': 'parsed_light', 'headers': {'x-unblock-resolve-links': 'all'}}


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
    items = result.get("organic")
    if not isinstance(items, list) or result.get('error'):
        raise notes.Issue('missing')
    if result.get('spelling', {}).get('original_empty') is True:
        return []
    detected = result.get('general', {}).get('detected_query')
    if detected and ''.join(detected.casefold().split()) != ''.join(term.casefold().split()):
        raise notes.Issue('changed', retryable=True)
    if not items:
        raise notes.Issue('missing', retryable=True)
    links = []
    for row in items[:10]:
        url = urlsplit(row['link'])
        relay = url.hostname in ('google.com', 'www.google.com', 'google.co.jp', 'www.google.co.jp')
        if (row.get('link_resolved') is False or (not url.hostname and url.path.startswith('/'))
                or (relay and url.path in ('/goto', '/url'))):
            raise notes.Issue('redirect', retryable=True)
        site = url.hostname or ''
        title = row.get('title', site)
        if (url.scheme not in ('http', 'https') or url.username is not None or
                not re.fullmatch(r'[a-zA-Z0-9.-]+', site) or not isinstance(title, str)):
            raise notes.Issue('link', retryable=True)
        links.append({'host': site, 'page': (url.path or '/')[:240], 'title': title[:90]})
    if len(links) < MIN_DEPTH and position(links) is None:
        raise notes.Issue('few', retryable=True)
    return links


def japan_day():
    return datetime.now(JAPAN).date()


def restore_retries(current):
    # 旧版の保留と送信中の中断には再送時刻がない。記録された送信時刻と応答時間を使う。
    for item in current.get('issues', []):
        trace = current.get('timings',{}).get(str(item.get('retry_seq',item['seq'])),{})
        failure = notes.latest(item)
        if 'retry_after' in item and trace.get('outcome') != 'pending':
            continue
        if not notes.temporary(failure):
            continue
        # 中断した送信は応答時間がないため、通信を打ち切る80秒まで待ったものとして扱う。
        elapsed = trace['ms'] if type(trace.get('ms')) is int else 80_000
        try:
            start = datetime.fromisoformat(current['day'] + 'T' + trace.get('at','')).replace(tzinfo=JAPAN)
        except ValueError:
            continue
        item['retry_after'] = (start + timedelta(milliseconds=elapsed, seconds=RETRY_DELAY+1)).isoformat()


def due_rechecks(current, local):
    """当日の計画を全て送信後、間隔を空けた一時障害を選ぶ。"""
    sent = current.get('sent', [])
    if (current.get('day') != local.date().isoformat() or current.get('provider') != 'brightdata'
            or not notes.resumable(current) or not sent or sent != current.get('plan')
            or current.get('quota') != current.get('used')
            or len({tuple(pair) for pair in sent}) != len(sent)
            or len(sent) + len(current.get('repairs', [])) != current.get('used')):
        return []
    due = []
    for item in notes.queued(current):
        try:
            earliest = datetime.fromisoformat(item['retry_after'])
        except ValueError:
            continue
        if earliest.tzinfo is not None and earliest <= local and earliest.astimezone(JAPAN).date() == local.date():
            due.append(item)
    return due


def reconcile_credits(current, cap, available):
    """共有残高は開始時から照合する。表示が増えても台帳は増やさない。"""
    current['left'] = min(current['left'], available)
    if cap != current.get('cap', cap):
        current.update(step='account', cap_changed=True)
        return
    if not current.get('used'):
        current['credit_open'] = available
    current.pop('credit_gap', None)
    opening = current.get('credit_open')
    # 取得元の残高は反映が遅れ、ほかの利用でも減る。予定より減った分は残枠だけから引く。
    reserved = current['used'] - current.get('no_charge', 0)
    current['credit_moved'] = type(opening) is not int or opening - available > reserved


def spent(current):
    """本日使った回数。1回の送信で1件引き、非課金の通知が届いた分だけ戻す。"""
    return current['used'] - current.get('no_charge', 0)


def renewed(prior, cap, available):
    """無料枠の更新は毎月1日の朝より後に反映される。残高の増加を見てから新しい月に切り替える。

    表示の遅れで残高が増えて見えるのは、直前に送った分まで。1日の上限を超える増加だけを更新とみなす。
    前月の最後の観測も満額で始めていた場合は、満額の表示が更新か反映の遅れかを区別できない。
    """
    opened = prior.get('open', prior['left'])
    return (available == cap and opened != cap) or (available - opened > MAX_SENDS and available * 2 > cap)


def room(current, day):
    """本日の配分で、まだ再送に使える回数。画面の案内と実際の送信で同じ値を使う。"""
    allowance = len(plan(day, current['left'] + spent(current)))
    return min(MAX_SENDS - current['used'], allowance + allowance // RETRY_SHARE - spent(current),
               current['left'] - RESERVE)


def capture_credits(current, trace, cap, available):
    """送信直後の取得元残高。ローカルの残枠見込みと混同しない。"""
    reconcile_credits(current, cap, available)
    if current.get('cap_changed'):
        return
    trace['credits_after'] = available
    current['credit_close'] = available


def collect(path, day, state, key, zone, fetch, *, extend=False, wait=sleep, rechecks=()):
    last = by_city(state)
    if extend:
        # 明示的な追加取得では、すでに観測した語と地点を残して日次予定の不足分だけ調べる。
        current = state['current']
        previous_status = current['status']
        paused = notes.resumable(current)
        current['status'] = 'blocked'
        current.pop('can_resume', None)
        current.pop('pause_notices', None)
        current.pop('retry_room', None)
    else:
        earlier = state.get('current', {})
        current = {'provider': 'brightdata', 'day': day.isoformat(), 'status': 'blocked', 'used': 0, 'checked': 0}
        if earlier.get('day') == current['day'] and 'retry_slot' in earlier:
            current['retry_slot'] = earlier['retry_slot']
        state['current'] = current
    notes.restore(current, last)
    try:
        current['step'] = 'balance'
        current.pop('credit_unavailable', None)
        previous_left = current.get('left')
        try:
            cap, available = credits(fetch(CREDITS, key))
        except (OSError, HTTPException) as problem:
            # 検索送信前の照会タイムアウトは判定を進めず、次の時刻に残高から確認し直す。
            if notes.describe(problem).cause in ('network','timeout'):
                current['credit_unavailable'] = True
                if extend:
                    current['status'] = previous_status
                    if previous_status == 'blocked':
                        current['step'] = 'account'
                return
            raise
        month = day.strftime('%Y-%m')
        prior = state.get('budget', {})
        fresh = not prior or (prior['month'] != month and renewed(prior, cap, available))
        if not fresh and prior['month'] != month:
            if day.day == 1:
                current.update(status='limit', await_renewal=True)
                return
            # 更新を確かめられない間は、前月の残りを新しい月の枠とみなさない。
            month = prior['month']
        left = available if fresh else min(available, prior['left'])
        if extend and previous_left is not None:
            left = min(left, previous_left)
        opened = prior.get('open', available) if extend else available
        state['budget'] = {'month': month, 'left': left, 'open': opened}
        current['left'] = left
        current['step'] = 'billing'
        require_no_recharge(fetch(BILLING, key))
        reconcile_credits(current, cap, available)
        if current.get('cap_changed'):
            return
        if extend and left <= RESERVE:
            current['status'] = 'limit'
            return
        current['step'] = 'account'
        # 日次予算は課金見込み、送信上限は実際の送信数で別々に守る。
        requests = plan(day, left + spent(current))
        allowance = len(requests)
        if extend and (rechecks or paused):
            # 朝の計画と保留の再送は、配分の端数や課金された失敗で途中のまま残さない。
            allowance += allowance // RETRY_SHARE
        if not extend:
            # 残枠が少ない日にも、枠を切る前に重点80語を全て比較する。
            pool = [(term, city) for term in schedule()[:len(TOPICS)*len(PRIORITY)] for city in LOCATIONS]
            ordered = prioritize_gaps(pool, last)
            requests = stagger_locations((ordered + requests[len(pool):])[:len(requests)])
            current['plan'] = [list(pair) for pair in requests]
            current['order'] = 'spread-4'
            current['focus'] = [(q,c) for q in focus_terms(current) for c in LOCATIONS]
        elif rechecks:
            requests = [(item['term'], item['city']) for item in rechecks]
        elif paused and current.get('plan'):
            # 当日の再開は、取得後の順位やプログラム更新で順番が変わっても朝の予定を守る。
            requests = [tuple(pair) for pair in current['plan']]
        else:
            requests = stagger_locations(requests)
        if extend:
            # 予備回であっても、無料枠・朝の計画・日次上限を超えない。
            slots = min(MAX_SENDS - current['used'], max(0, allowance - spent(current)))
            if paused and not rechecks:
                slots = min(slots, current['quota'] - current['used'])
            sent = set() if rechecks else {tuple(item) for item in current.get('sent', [])}
            requests = list(dict.fromkeys((term, city) for term, city in requests if (term, city) not in sent
                                         and last.get(city, {}).get(term, {}).get('day') != current['day']))[:slots]
            if not requests:
                current['status'] = 'partial' if rechecks else 'limit' if paused else 'ok'
                return
        if rechecks:
            # 再送の少ない条件を必ず先にする。同じ回数の中だけで、同じ語の別地点を後ろに回す。
            tries = Counter((r['term'], r['city']) for r in current.get('repairs', []))
            turns = Counter()
            order = {}
            for pair in requests:
                group = tries[pair], pair[0]
                order[pair] = tries[pair], turns[group]
                turns[group] += 1
            requests.sort(key=order.get)
        recent = set()
        streak = 0
        checkpoint = None
        cooldowns = iter((60, 120))
        expected = current['quota'] if extend and paused else current['used'] + len(requests)
        current.update(cap=cap, left=left, quota=expected, daily_max=MAX_SENDS)
        minimum_wait = 0
        notices = 0
        previous_cluster = False
        originals = {(item['term'],item['city']):item for item in rechecks}
        overview = ai_overview.Observation(state, day, TOPICS, available, spent(current))
        for offset, (term, city) in enumerate(requests):
            original = originals.get((term, city))
            delay = minimum_wait
            minimum_wait = 0
            # 成功を挟む障害は連続失敗だけでは検出できない。再開時は新しい10件で判断。
            cluster = False
            if original:
                # 直前の失敗で空ける時間は、下の連続失敗の待機で決める。
                delay = RETRY_DELAY if term in recent else 0
            elif offset and offset % 10 == 0:
                cluster = notices >= 5
                # この中断は一日に一度だけ。再開後も集中する場合は待機を延ばす。
                if cluster and previous_cluster and not current.get('notice_stop'):
                    current.update(can_resume=True, pause_notices=notices, status='paused', notice_stop=True)
                    return
                if cluster:
                    delay = 120 if previous_cluster else 60
                previous_cluster = cluster
                notices = 0
            # 同じ検索を直後に繰り返さず、次の条件を待たせる。3連続の後は一度だけ進捗ゼロでも回復を試す。
            if delay or streak:
                if streak == 3:
                    delay = next(cooldowns, None)
                    if delay is None or current['checked'] == checkpoint:
                        current['can_resume'] = True
                        if original:
                            current['status'] = 'partial'
                        return
                    checkpoint = current['checked']
                    streak = 0
                elif streak:
                    delay = max(delay, 10 if streak == 1 else 30)
                store_json(path, state)
                wait(delay)
                if cluster:
                    current['slowdowns'] = current.get('slowdowns',0) + 1
                current['waits'] = current.get('waits', 0) + 1
                current['wait_seconds'] = current.get('wait_seconds', 0) + delay
                if day != japan_day():
                    current['status'] = 'partial'
                    return
                current['status'] = 'blocked'
                current['step'] = 'billing'
                require_no_recharge(fetch(BILLING, key))
            if delay >= RETRY_DELAY:
                recent.clear()
            recent.add(term)
            if offset and delay:
                # 待機中の残高変化を確認。すぐに次の語を送る時は直前の照会と共用。
                current['status'] = 'blocked'
                current['step'] = 'balance'
                total, available = credits(fetch(CREDITS, key))
                current['step'] = 'account'
                reconcile_credits(current, total, available)
                if current.get('cap_changed'):
                    return
            if day != japan_day():
                current['status'] = 'partial'
                return
            if original and spent(current) >= allowance:
                current['status'] = 'partial'
                return
            if current['left'] <= RESERVE or current['used'] >= MAX_SENDS:
                current['status'] = 'limit'
                return
            if current.get('retry_slot') is not None and offset == 0 and current.get('resumed_slot') != current['retry_slot']:
                current['resumed_slot'] = current['retry_slot']
                current['resumes'] = current.get('resumes', 0) + 1
            before = current['left']
            unsent = deepcopy(current)
            current.update(status='paused', used=current['used'] + 1, left=current['left'] - 1)
            if original:
                current['quota'] = current['used']
                current.setdefault('repairs', []).append(dict(seq=current['used'], original=original['seq'],
                                                              term=term, city=city))
                original.update(retry_seq=current['used'], recheck='interrupted')
                # 前回の非課金の通知を、応答を受け取れなかった今回の送信に使わない。
                original.pop('evidence', None)
            else:
                current.setdefault('sent', []).append([term, city])
            current['step'] = 'query'
            # 送信予約の保存と一緒に記録。中断したときも、成功やエラーとは分ける。
            trace = {'at': datetime.now(JAPAN).strftime('%H:%M:%S'), 'wait':delay,
                     'slot':current.get('retry_slot',7), 'outcome':'pending'}
            current.pop('credit_close', None)
            trace.update(credit_cap=cap, credits_before=available)
            current.setdefault('timings', {})[str(current['used'])] = trace
            state['budget']['left'] = current['left']
            store_json(path, state)
            if day != japan_day():
                # 保存中に日付が変わった分は送っていない。予約を戻し、翌日の計画に任せる。
                current.clear()
                current.update(unsent, status='partial')
                return
            start = monotonic()
            note = problem = None
            selected = not original and overview.includes(term, city, current['left'])
            try:
                result = fetch(SEARCH, key, payload(term, city, zone, overview=selected))
                links = extract(result, term)
            except (ValueError, KeyError, TypeError, AttributeError, OSError, HTTPException, URLError) as error:
                problem = notes.describe(error)
                if original:
                    original.update(recheck=problem.cause, evidence=notes.evidence(problem))
                    note = original['evidence']
                else:
                    note = notes.add(current, term, city, problem)
                trace['outcome'] = problem.cause
                if problem.facts.get('provider_flag'):
                    notices += 1
                if problem.facts.get('provider_code') in notes.QUERY_CODES:
                    minimum_wait = RETRY_DELAY
                streak += 1
            finally:
                trace['ms'] = round((monotonic()-start)*1000)
            if not problem:
                trace['outcome'] = 'ok'
                streak = 0
                if original:
                    original['recheck'] = 'ok'
                    current['unconfirmed'] -= 1
                records = last.setdefault(city, {})
                previous = records.get(term, {})
                samples = previous.get('samples', [])
                samples.append({'day': current['day'], 'position': position(links), 'depth': len(links)})
                records[term] = {'day': current['day'], 'links': links, 'samples': samples[-30:]}
                current['checked'] += 1
            if selected:
                overview.record(term, None if problem else result, ORIGIN)

            # 毎回の送信後に取得。待機がなければ次の送信前と共用する。
            current['status'] = 'blocked'
            current['step'] = 'balance'
            try:
                total, available = credits(fetch(CREDITS, key))
            except (OSError, HTTPException) as exc:
                # 送信済みの1件は予約を保持。残高照会の通信断だけなら予備回で未送信分に進む。
                current['credit_gap'] = True
                if (not problem or problem.retryable) and notes.describe(exc).cause in ('timeout','network'):
                    current.update(status='paused', can_resume=True)
                    return
                raise
            if note is not None:
                note.update(credit_cap=cap, credits_before=trace['credits_before'], credits_after=available)
                if notes.temporary(dict(note,cause=problem.cause)):
                    earliest = datetime.now(JAPAN) + timedelta(seconds=RETRY_DELAY)
                    (original or note)['retry_after'] = earliest.isoformat()
            if problem and notes.non_billable(problem.facts):
                current['no_charge'] = current.get('no_charge', 0) + 1
                if original:
                    current['repairs'][-1]['free'] = True
                current['left'] = before
            capture_credits(current, trace, total, available)
            if current.get('cap_changed'):
                return
            overview.check_balance(available, spent(current))
            if problem and not problem.retryable:
                current['step'] = 'query'
                return
            current['status'] = 'paused'
            current['step'] = 'query'
            if available <= RESERVE and offset + 1 < len(requests):
                current['status'] = 'limit'
                return
        if extend and paused and not rechecks and current['used'] < current['quota']:
            current['status'] = 'limit'
        elif current.get('unconfirmed'):
            current['status'] = 'partial'
        else:
            current['status'] = 'ok' if current['checked'] else 'limit'
        return True
    finally:
        if 'left' in current and 'budget' in state:
            state['budget']['left'] = current['left']
            current['retry_room'] = max(0, room(current, day))
        notes.archive(state, current)
        store_json(path, state)


def check(key, zone):
    if not re.fullmatch(r'[a-zA-Z0-9._~-]{16,512}', key) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', zone):
        raise ValueError('APIキーとゾーン名を確認してください')


def ready_to_resume(current, day):
    # 初回の送信直後にプロセスが終わった場合も、予約済みの条件は再送しない。
    return (current.get('day') == day.isoformat() and current.get('provider') == 'brightdata'
            and current.get('status') in ('paused','blocked') and notes.resumable(current)
            and 0 < len(current.get('sent', [])) + len(current.get('repairs', [])) == current['used'] < current['quota'])


def refresh(history, private, origin, now, *, fetch=request_json, extend=False, wait=sleep, slot=None):
    """日次の収集ロック内で呼ぶ。同日の未送信分と予備回の非課金分を扱う。"""
    if origin != ORIGIN:
        return
    day = now.astimezone(JAPAN).date()
    path = Path(history) / 'organic-ranks' / 'latest.json'
    key_path = Path(private) / KEY_NAME
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (path.parent / 'run.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            state = json.loads(path.read_text()) if path.exists() else {'last': {}}
            current = state.get('current', {})
            rechecks = []
            # 無料枠の更新前や残高の照会失敗で1件も送っていない日は、予備回で朝の計画から始める。
            if (slot is not None and current.get('day') == day.isoformat() and current.get('used') == 0
                    and (current.get('await_renewal') or current.get('credit_unavailable'))):
                if current.get('retry_slot', -1) >= slot:
                    return
                extend = False
            elif extend:
                if notes.resumable(current):
                    # 送信の直後に中断した条件も保留として復元し、この回の再送に含める。
                    notes.restore(current, by_city(state))
                    restore_retries(current)
                if slot is not None:
                    rechecks = due_rechecks(current, now.astimezone(JAPAN))
                paused = ready_to_resume(current, day)
                if slot is not None and (current.get('retry_slot', -1) >= slot or not (paused or rechecks)):
                    return
                if not paused and not rechecks and not (
                        current.get('day') == day.isoformat() and current.get('provider') == 'brightdata'
                        and current['status'] == 'ok' and current['checked'] and current['checked'] == current.get('quota')):
                    return
                if current['used'] >= MAX_SENDS:
                    return
            elif current.get('day', '') >= day.isoformat() and current.get('status') != 'unset':
                return
            if not extend and 'day' in current and ('sent' in current or current.get('used')):
                # 翌朝、前日の原本を更新する前に旧形式の送信順と判定範囲も保全する。
                notes.restore(current, by_city(state))
                current.setdefault('focus', [(q,c) for q in focus_terms(current) for c in LOCATIONS])
                notes.archive(state,current)
            if not key_path.exists():
                if extend or current.get('status') == 'unset':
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
                if extend:
                    return
                state['current'] = {'day': day.isoformat(), 'status': 'blocked','step':'access'}
                store_json(path, state)
                return
            if slot is not None:
                current['retry_slot'] = slot
            if not rechecks:
                if not collect(path, day, state, key, zone, fetch, extend=extend, wait=wait):
                    return True
                current = state['current']
            for _ in range(RECHECK_ROUNDS):
                if not rechecks:
                    if (current.get('status') != 'partial' or current['left'] <= RESERVE
                            or current['used'] >= MAX_SENDS):
                        break
                    rechecks = due_rechecks(current, datetime.now(JAPAN) + timedelta(seconds=RETRY_DELAY))
                    if not rechecks:
                        break
                    wait(RETRY_DELAY)
                    current['waits'] = current.get('waits', 0) + 1
                    current['wait_seconds'] = current.get('wait_seconds', 0) + RETRY_DELAY
                if not collect(path, day, state, key, zone, fetch, extend=True, wait=wait, rechecks=rechecks):
                    break
                rechecks = []
            return True
    except (OSError, ValueError, KeyError, AttributeError, TypeError, IndexError, OverflowError, HTTPException):
        print('順位APIの確認を停止しました。無料枠・接続・保存記録を確認してください。')


# 定期実行と当日の補完で待機・停止の規則を共用する。
morning = refresh


def resume_if_due(history, private, origin, now, *, fetch=request_json, wait=sleep):
    # 午後の予備回に一度ずつ。日次の実行中・完了済み・設定不良には送信しない。
    local = now.astimezone(JAPAN)
    slot = max((hour for hour, minute in RETRY_TIMES if (hour,minute) <= (local.hour,local.minute)), default=None)
    if slot is None or not (Path(history) / 'organic-ranks' / 'latest.json').is_file():
        return False
    return bool(refresh(history, private, origin, now, extend=True, fetch=fetch, wait=wait, slot=slot))


def in_progress(path):
    # 送信直後は応答待ちでも停止時と同じ記録が残る。実行ロックで区別する。
    with (path.parent / 'run.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def summary(history):
    """検索先の応答全体と接続設定はローカルの履歴にも管理画面にも送らない。"""
    path = Path(history) / 'organic-ranks' / 'latest.json'
    daily = len(TOPICS) * len(PRIORITY)
    queries = schedule()
    plan = {'provider': 'brightdata', 'daily': queries[:daily], 'related': queries[daily:], 'cities': list(LOCATIONS)}
    if not path.exists():
        return {**plan, 'status': 'unset', 'message': MESSAGES['unset'], 'rows': []}
    try:
        state = json.loads(path.read_text())
        today = state['current']
        if 'renewal' in today:
            today = {'status': 'unset'}
        rows = []
        last = by_city(state)
        for term in dict.fromkeys([*queries, *(t for bag in last.values() for t in bag)]):
            for city in LOCATIONS:
                record = last.get(city, {}).get(term)
                if not record:
                    continue
                hits = record['links']
                pos = position(hits)
                samples = record.get('samples', [{'day': record['day'], 'position': pos, 'depth': len(hits)}])
                rows.append({'term': term, 'city': city, 'day': record['day'], 'position': pos, 'depth': len(hits),
                             **({'device': record['device']} if 'device' in record else {}),
                             'page': hits[pos-1]['page'] if pos else '', 'results': hits, 'samples': samples})
        if today['status'] == 'paused' and not today.get('can_resume') and in_progress(path):
            today['status'] = 'running'
        if today['status'] != 'running' and today.get('sent') and notes.resumable(today):
            # 強制終了した回は再送の時刻と配分が残らない。実際の再送と同じ手順で戻してから案内する。
            notes.restore(today, last)
            restore_retries(today)
            if type(today.get('left')) is int:
                today.setdefault('retry_room', max(0, room(today, date.fromisoformat(today['day']))))
        plan['daily'] = focus_terms(today)
        plan['ai_overview'] = ai_overview.summary(state, TOPICS)
        plan['related'] = [q for q in plan['related'] if q not in plan['daily']]
        message = MESSAGES[today['status']]
        if today.get('waits') and today.get('wait_seconds'):
            message += f" 応答不良の後に{today['waits']}回、計{today['wait_seconds']}秒待ちました。"
        if today.get('resumes'):
            message += f" 日中の再開は{today['resumes']}回です。"
        if today.get('notice_stop') and not today.get('pause_notices'):
            message += ' 取得元の通知が集中して一度中断し、未送信分から再開しました。'
        if today.get('slowdowns'):
            message += f" 取得元の通知が集中し、{today['slowdowns']}回、待ち時間を延ばしました。"
        if today.get('pause_notices'):
            message += f" 取得元の通知が直近10件中{today['pause_notices']}件に達し、2区間続いたため中断しました。"
        elif today.get('can_resume') and today.get('step') == 'query':
            message += ' 直近3回の応答を判定できませんでした。'
        if today['status'] == 'paused' and today.get('step') == 'balance' and not today.get('credit_unavailable'):
            message += ' 送信後の残高を取得できず、送信予約を維持しています。'
        if notes.resumable(today) and notes.has_reserve_slot(today):
            if today.get('used',0) < today.get('quota',0):
                message += ' 予備回で無料枠と自動入金を確認し、未送信分から再開します。'
            if notes.queued(today):
                message += ' 判定保留は予備回で再送します。'
            elif today.get('retry_room') == 0 and today.get('unconfirmed'):
                message += ' 本日の配分を使い切ったため、判定保留は次回の朝の観測で調べます。'
        issues = notes.report(state)
        if 'credit_open' in today and 'credit_close' in today:
            message += f" 取得元の残高は開始時{today['credit_open']:,}件、直近の送信後{today['credit_close']:,}件です。"
        if today.get('credit_moved') and 'credit_close' in today:
            message += ' 送信数より残高が多く減ったため、残りの枠は少ない方に合わせています。'
        if today.get('cap_changed'):
            message += " 無料枠の上限が変わったため停止しました。"
        elif today.get('credit_unavailable'):
            message += " 残高の照会に失敗しました。"
            if notes.has_reserve_slot(today):
                message += "次の予備回で再照合します。"
        elif today.get('await_renewal'):
            message = '取得元の無料枠が新しい月の分に更新されるまで、検索を始めていません。'
            if notes.has_reserve_slot(today):
                message += '予備回で更新を確かめて始めます。'
        if today.get('no_charge'):
            message += f" 非課金の通知があった応答は{today['no_charge']}件です。"
        health = rank_health.summary(state, plan['daily'], LOCATIONS)
        return {**plan, **issues, 'health':health, **{k: today[k] for k in ('day', 'status', 'cap', 'left', 'used', 'checked', 'quota', 'unconfirmed', 'can_resume') if k in today},
                'message': message, 'rows': rows}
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
