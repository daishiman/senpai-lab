"検索語と地点、判定を保留した理由だけを保存。応答原文や認証情報は含めない。"
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from datetime import date, timedelta
import json
import re

from operating_schedule import RETRY_TIMES

# API の本文・見出し・任意のエラー文字列を管理画面へ転送しない。
WHY = {
    'no_peers': '取得元の一時的な混雑',
    'captcha': '取得元が検索エンジン側の確認画面に当たった',
    'empty': '応答本文が空',
    'non_json': '応答をJSONとして読めない',
    'upstream': '取得元のエラー通知あり',
    'timeout': '応答が時間内に届かなかった',
    'network': '通信が完了しなかった',
    'throttle': 'リクエスト制限',
    'http': 'HTTPエラー',
    'changed': '検索語が自動で変更された',
    'missing': '自然検索の一覧を取得できない',
    'redirect': '中継リンクのため順位を確定できない',
    'link': '掲載先や見出しの形式が不正',
    'format': '応答形式が想定外',
    'legacy': '当時の個別記録なし',
    'interrupted': '送信記録の後に処理が中断',
}
ACTIONS = {
    'no_peers': '時間を空けて残高を照合',
    'captcha': '時間を空けて残高を照合',
    'empty': '時間を空けて残高を照合',
    'non_json': '応答形式を再確認',
    'upstream': '取得元の通知と契約設定を確認',
    'timeout': '時間を置いて再確認',
    'network': '通信状態を確認',
    'throttle': '時間を置いて再開',
    'changed': '補正された語を集計から除外',
    'redirect': 'リンク解決の応答を確認',
    'legacy': '次回から判定理由を記録',
    'interrupted': '当日の残枠から差し引く',
}


class Issue(ValueError):
    def __init__(self, cause, *, retryable=False, **facts):
        super().__init__(WHY[cause])
        self.cause, self.retryable, self.facts = cause, retryable, facts


# 公開された障害番号だけを保存。通知本文には接続先などが含まれる。
PROVIDER_CODE = re.compile(r'(?:client|policy|server|proxy|network|target|system|peer|internal)_[0-9]{5}')
RATE_CODES = {'client_10110', 'policy_20220', 'policy_20221', 'policy_20222', 'policy_20223', 'peer_30050'}


# SERP API の公開識別子のみ。応答本文や通知の説明文は保存しない。
# https://docs.brightdata.com/products/serp-api/debugging
SERP_CODES = {
    'no_peers': 'no_peers', 'captcha': 'captcha',
    'sr_rate_limit': 'throttle', 'bucket_rate_limit': 'throttle',
    'failed_query_rejected': 'upstream', 'repeat_query_rejected': 'upstream',
    'unexpected_q': 'changed', 'verifying': 'upstream', 'invalid_x_resolve_links': 'upstream',
}
# 個別の拒否は、取得元が非課金と確定できる場合だけ後で別枠で確認する。
QUERY_CODES = {'no_peers','captcha','failed_query_rejected','repeat_query_rejected','unexpected_q','verifying'}
RATE_CODES.update(code for code, cause in SERP_CODES.items() if cause == 'throttle')


def allowed_code(value):
    return isinstance(value, str) and (value in SERP_CODES or PROVIDER_CODE.fullmatch(value) is not None)


NOTICE_LABELS = {'code':'番号欄', 'proxy':'中継通知', 'message':'説明欄', 'multiple':'複数の通知欄'}


def notification(headers):
    # Bright Dataの現行・旧形式とProxy-Status。通常の中継報告は障害に含めない。
    codes = []
    sources = set()
    billing = []
    explicit_codes = []
    for name, value in (headers or {}).items():
        if not isinstance(value, str) or not value.strip():
            continue
        key = name.lower()
        if key in ('x-brd-err-code', 'x-brd-error-code'):
            sources.add('code')
            codes.append(value.strip().lower())
            explicit_codes.append(codes[-1])
        elif key == 'x-brd-debug':
            # 応答ヘッダーから課金フラグだけを抽出。IDや経路情報を保存しない。
            for field in re.split('[;,]', value.lower()):
                label, _, amount = field.partition('=')
                if label.strip() == 'billed':
                    billing.append(amount.strip())
                elif re.search(r'\bbilled\s*=', field):
                    billing.append('unknown')
        elif key == 'proxy-status':
            details = re.findall(r';\s*details\s*=\s*"([a-z0-9_]+)(?=:|")', value.lower())
            if details or re.search(r';\s*error\s*=', value, re.I):
                sources.add('proxy')
                codes.extend(details)
        elif key in ('x-brd-error', 'x-brd-err-msg'):
            sources.add('message')
            codes.append(value.partition(':')[0].strip().lower())
    facts = {'provider_flag': bool(sources)}
    if sources:
        facts['notice_source'] = next(iter(sources)) if len(sources) == 1 else 'multiple'
    # 複数の中継から通知されたら、先の通知が正常復帰可能でも制限・契約エラーを優先。
    for code in codes:
        if allowed_code(code):
            facts.setdefault('provider_code', code)
            if code in RATE_CODES:
                facts['provider_code'] = code
                break
            if code.startswith(('client_', 'policy_')) or (code in SERP_CODES and code not in QUERY_CODES):
                facts['provider_code'] = code
    # 相反する通知や不明な値は非課金とみなさない。説明文だけでは判定しない。
    # https://docs.brightdata.com/products/serp-api/debugging
    if billing:
        if all(v == 'false' for v in billing) and all(c in QUERY_CODES for c in explicit_codes):
            facts['billing_signal'] = 'billed_false'
        elif 'true' in billing:
            facts['billing_signal'] = 'billed_true'
        else:
            facts['billing_signal'] = 'conflict'
    elif (explicit_codes and len(set(explicit_codes)) == 1 and explicit_codes[0] in QUERY_CODES
          and facts.get('provider_code') == explicit_codes[0]):
        facts['billing_signal'] = 'serp_error'
    return facts


def describe(exc):
    if isinstance(exc, Issue):
        return exc
    if isinstance(exc, HTTPError):
        info = notification(exc.headers)
        code = info.get('provider_code')
        if ((exc.code == 429 and code in ('failed_query_rejected','repeat_query_rejected'))
                or (exc.code == 502 and code in ('unexpected_q','verifying','no_peers','captcha'))):
            return Issue(SERP_CODES[code], retryable=True, http=exc.code, **info)
        limited = exc.code == 429 or code in RATE_CODES
        return Issue('throttle' if limited else 'http', http=exc.code, **info)
    if isinstance(exc, URLError):
        exc = exc.reason
    if isinstance(exc, TimeoutError):
        return Issue('timeout',retryable=True)
    if isinstance(exc, (OSError, HTTPException)):
        return Issue('network',retryable=True)
    if isinstance(exc,json.JSONDecodeError):
        return Issue('non_json',retryable=True)
    return Issue('format')


def decode(raw, status, headers):
    # HTTP 200 でも空応答や中継先の障害通知を含む場合がある。
    facts = {'http':status, 'bytes':len(raw), **notification(headers)}
    code = facts.get('provider_code', '')
    if code in RATE_CODES:
        raise Issue('throttle', **facts)
    if code in SERP_CODES:
        raise Issue(SERP_CODES[code], retryable=code in QUERY_CODES, **facts)
    if code.startswith(('client_', 'policy_')):
        raise Issue('upstream', **facts)
    if not raw.strip():
        raise Issue('empty',retryable=True,**facts)
    try:
        obj = json.loads(raw)
    except ValueError:
        raise Issue('non_json',retryable=True,**facts) from None
    if not isinstance(obj,dict) or facts['provider_flag'] or 'error' in obj or 'errors' in obj:
        raise Issue('upstream',**facts)
    return obj


def non_billable(facts):
    return (facts.get('billing_signal') == 'billed_false' or
            (facts.get('billing_signal') == 'serp_error' and facts.get('provider_code') in QUERY_CODES))


def temporary(item):
    code = item.get('provider_code')
    if code in QUERY_CODES:
        return item.get('cause') == SERP_CODES[code]
    return (item.get('cause') in ('empty','non_json') and item.get('http') == 200
            or item.get('cause') in ('network','timeout'))


def unchanged(record):
    before, after = record.get('credits_before'), record.get('credits_after')
    return (type(before) is int and type(after) is int and before == after
            and type(record.get('credit_cap')) is int and 0 < before <= record['credit_cap'] <= 5000)


def eligible(item):
    # 残高の反映は送信ごとにそろわない。減少幅は当日の合計で照合する。
    before, after, cap = (item.get(k) for k in ('credits_before','credits_after','credit_cap'))
    return (temporary(item)
            and all(type(n) is int for n in (before,after,cap))
            and 0 < before <= cap <= 5000 and 0 <= after <= cap
            and (non_billable(item) or item.get('billing_signal') is None))


def latest(item):
    if not item.get('recheck'):
        return item
    return dict(item.get('evidence',{}), cause=item['recheck'])


def resumable(current):
    # 旧版では残高の増加でも上限変更と同じ箇所で停止していた。
    return (current.get('can_resume', True) is True and
            (current.get('status') in ('partial','paused') or
             (current.get('status') == 'blocked' and current.get('step') == 'account'
              and type(current.get('cap')) is int and not current.get('cap_changed'))))


def has_reserve_slot(current):
    return current.get('retry_slot',0) < max(RETRY_TIMES)[0]


def queued(current, *, include_held=False):
    # 再送の予約だけが残った場合は送らない。結果が残る場合も直近の失敗を照合する。
    if current.get('daily_max') is not None and current['used'] >= current['daily_max']:
        return []
    repairs = {r['original']:r for r in current.get('repairs', [])}
    pairs = {(r.get('term'),r.get('city')):r['original'] for r in current.get('repairs', [])}
    sent = current.get('sent', [])
    result = []
    for item in distinct_issues(current):
        index = item['seq']
        pair = item['term'], item['city']
        if item.get('balance_hold') and not include_held:
            continue
        if (type(index) is not int or not 0 < index <= len(sent) or tuple(sent[index-1]) != pair
                or pairs.get(pair,index) != index or not eligible(item)):
            continue
        repair = repairs.get(index)
        if repair or item.get('recheck'):
            if (not repair or repair.get('seq') != item.get('retry_seq')
                    or (repair.get('term'),repair.get('city')) != pair
                    or not item.get('recheck') or not eligible(latest(item))):
                continue
        if (isinstance(item.get('retry_after'),str)
                and item['retry_after'].startswith(current.get('day','')+'T')):
            result.append(item)
    return result


def evidence(issue):
    note = {}
    for key in ('http', 'bytes'):
        if type(issue.facts.get(key)) is int:
            note[key] = issue.facts[key]
    if 'provider_flag' in issue.facts:
        note['provider_flag'] = issue.facts['provider_flag'] is True
    if isinstance(issue.facts.get('notice_source'),str) and issue.facts['notice_source'] in NOTICE_LABELS:
        note['notice_source'] = issue.facts['notice_source']
    code = issue.facts.get('provider_code')
    if allowed_code(code):
        note['provider_code'] = code
    billing = issue.facts.get('billing_signal')
    if billing in ('billed_true','billed_false','serp_error','conflict'):
        note['billing_signal'] = billing
    return note


def add(current, term, city, issue):
    note = dict(term=term, city=city, cause=issue.cause, seq=current['used'], **evidence(issue))
    current.setdefault('issues',[]).append(note)
    current['unconfirmed'] = current.get('unconfirmed',0)+1
    return note


def distinct_issues(current):
    # 同じ障害で記録が食い違うときは、どちらの課金判定も再送の根拠にしない。
    known = {}
    for item in current.get('issues', []):
        pair = item['term'], item['city']
        previous = known.get(pair)
        if previous is None or (previous['cause'] == 'interrupted' and 'billing_signal' not in previous):
            known[pair] = item
        elif item != previous and (item['cause'] != 'interrupted' or 'billing_signal' in item):
            known[pair] = dict(previous,billing_signal='conflict')
    return list(known.values())


def restore(current, locations, evidence=None):
    # 古い送信記録・途中終了も、その日に成功した条件との差だけを保留として復元する。
    # sent は初回だけ、seq は再確認も含む通し番号。番号の照合だけでは補修後にずれる。
    # 実際の原因・再確認履歴を優先し、古い版が仮に付けた「中断」の重複だけを除く。
    current['issues'] = distinct_issues(current)
    known = {(item['term'],item['city']) for item in current['issues']}

    repairs = {item['seq'] for item in current.get('repairs', [])}
    index = 0
    for term, city in current.get('sent', []):
        index += 1
        while index in repairs:
            index += 1
        if (term, city) in known or locations.get(city, {}).get(term, {}).get('day') == current['day']:
            continue
        facts = (evidence or {}).get(index, {'cause':'legacy' if evidence is not None else 'interrupted'})
        item = dict(seq=index, term=term, city=city, **facts)
        current['issues'].append(item)
        known.add((term,city))
    current['unconfirmed'] = sum(i.get('recheck') != 'ok' for i in current.get('issues',[]))


def archive(state, current):
    # 翌日も同じ条件を照合できるよう、日付ごとに送信時の状態を保存。
    state.setdefault('diagnostics',{})[current['day']] = {
        k:current[k] for k in ('used','checked','issues','sent','focus','timings','order','status','step','repairs','notice_stop','slowdowns')
        if k in current}
    cutoff = (date.fromisoformat(current['day'])-timedelta(days=29)).isoformat()
    state['diagnostics'] = {d:t for d,t in state['diagnostics'].items() if d>=cutoff}


def credit_detail(record):
    # 画面には残高の数値だけを出し、課金が確定したかどうかとは分ける。
    before, after = record.get('credits_before'), record.get('credits_after')
    if type(before) is not int:
        return ''
    if type(after) is not int:
        return '・送信後の残高不明'
    return f'・残高 {before:,} → {after:,}（減少なし）' if unchanged(record) else f'・残高 {before:,} → {after:,}'


def report(state):
    logs=[]
    terms={}
    events = dict(state.get('diagnostics',{}))
    today = state['current']
    if 'sent' in today and today.get('status') != 'running':
        restore(today,state.get('locations',{}))
    if 'day' in today:
        events[today['day']] = today
    pending = {x['seq'] for x in queued(today)} if resumable(today) and has_reserve_slot(today) else set()
    for day,item in sorted(events.items(),reverse=True):
        for x in item.get('issues',[]):
            code=x['cause']
            info = [f"HTTP {x['http']}"] if 'http' in x else []
            if 'bytes' in x:
                info.append(f"{x['bytes']}バイト")
            if x.get('provider_flag'):
                source = NOTICE_LABELS.get(x.get('notice_source'))
                info.append(f'エラー通知あり（{source}）' if source else 'エラー通知あり')
            if allowed_code(x.get('provider_code')):
                info.append(x['provider_code'])
            timing=[]
            trace = item.get('timings',{}).get(str(x['seq']),{})
            if re.fullmatch(r'[0-9]{2}:[0-9]{2}:[0-9]{2}', str(trace.get('at',''))):
                timing.append(f"日本時間 {trace['at']}（{x['seq']}回目）")
                if trace.get('slot') in (12,15,18,21):
                    timing.append(f"{trace['slot']}時30分の予備回")
            if type(trace.get('ms')) is int:
                timing.append(f"{trace['ms']}ミリ秒")
            if type(trace.get('wait')) is int and trace['wait']:
                timing.append(f"直前の待機{trace['wait']}秒")
            if x.get('source') == 'log':
                info.append('当日の実行ログから復元')
            issue={'day':day,'seq':x['seq'],'term':x['term'],'city':x['city'],'reason':WHY[code],
                   'detail':'・'.join(info),'action':ACTIONS.get(code,'応答形式や接続設定を確認')}
            if x.get('provider_code') in QUERY_CODES:
                issue['action'] = '時間を空けて再送の可否を確認'
            elif x.get('provider_flag') and code in ('empty', 'non_json'):
                issue['reason'] = WHY['upstream'] + '（' + WHY[code] + '）'
                issue['action'] = '取得元の障害番号と発生状況を確認'
            if detail := credit_detail(trace):
                timing.append(detail.lstrip('・'))
            if non_billable(x):
                issue['detail'] += '・非課金の通知あり'
            elif x.get('billing_signal') == 'conflict':
                issue['detail'] += '・課金記録が不一致'
            elif x.get('billing_signal') == 'billed_true':
                issue['detail'] += '・課金対象'
            if day == today.get('day') and not x.get('recheck'):
                if x.get('billing_signal') == 'billed_true':
                    issue['action'] = '課金対象のため、次回の定期観測で確認'
                elif x.get('billing_signal') == 'conflict':
                    issue['action'] = '課金記録の不一致により再送を停止'
                elif x.get('balance_hold'):
                    issue['action'] = '消費なしと判定できず再送を見送り'
                elif today.get('credit_moved') and not today.get('credit_gap') and eligible(x):
                    issue['action'] = '予定を超えて残高が減ったため再送を見送り'
                elif x['seq'] in pending:
                    issue['action'] = '予備回で無料枠と自動入金を確認後に再送'
                    if not non_billable(x):
                        issue['action'] = '非課金を確認できないため、予備回で残高を再照合'
                elif x.get('retry_after') and eligible(x):
                    issue['action'] = '再送を見送り。次回の定期観測で確認'
                elif code in ('empty', 'non_json', 'network', 'timeout') and not non_billable(x):
                    issue['action'] = '非課金を確認できないため、次回の定期観測で確認'
                    if 'credits_before' not in trace:
                        issue['action'] = '送信前後の残高記録がなく非課金を確認できないため、次回の定期観測で確認'
                    elif 'credits_after' not in trace:
                        issue['action'] = '送信後の残高が不明なため再送を見送り'
            outcome = x.get('recheck')
            if outcome == 'ok':
                issue['action'] = '再確認で取得済み'
            elif outcome:
                issue['action'] = '再確認も保留（' + WHY[outcome] + '）'
                facts = x.get('evidence',{})
                if non_billable(facts):
                    issue['action'] += '・再確認も非課金'
                if 'http' in facts:
                    issue['action'] += f" HTTP {facts['http']}"
                if 'bytes' in facts:
                    issue['action'] += f"・{facts['bytes']}バイト"
                if allowed_code(facts.get('provider_code')):
                    issue['action'] += '・' + facts['provider_code']
                elif facts.get('provider_flag'):
                    issue['action'] += '・エラー通知あり'
                if day == today.get('day') and x['seq'] in pending:
                    issue['action'] += '・予備回で残高を再照合'
            if type(x.get('retry_seq')) is int:
                again = item.get('timings',{}).get(str(x['retry_seq']),{})
                if re.fullmatch(r'\d\d:\d\d:\d\d', str(again.get('at',''))):
                    timing.append(f"再確認 {again['at']}（{x['retry_seq']}回目）" + credit_detail(again))
            if timing:
                issue['timing'] = '・'.join(timing)
            issue['resolved'] = outcome == 'ok'
            logs.append(issue)
            if day==today.get('day') and not issue['resolved']:
                terms[issue['reason']]=terms.get(issue['reason'],0)+1
    day = today.get('day')
    return {'rechecks':len(today.get('repairs', [])),
            'issues':[i for i in logs if i['day']==day and not i['resolved']],
            'recovered':[i for i in logs if i['day']==day and i['resolved']],
            'reasons':terms, 'past_issues':[i for i in logs if i['day']!=state['current'].get('day')][:100]}
