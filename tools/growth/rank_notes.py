"検索語と地点、判定を保留した理由だけを保存。応答原文や認証情報は含めない。"
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from datetime import date, timedelta
import json
import re

# API の本文・見出し・任意のエラー文字列を管理画面へ転送しない。
WHY = {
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
    'empty': '次回の定期観測で確認',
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


def notification(headers):
    # Bright Dataの現行・旧形式とProxy-Status。通常の中継報告は障害に含めない。
    codes = []
    flag = False
    for name, value in (headers or {}).items():
        if not isinstance(value, str) or not value.strip():
            continue
        key = name.lower()
        if key in ('x-brd-err-code', 'x-brd-error-code'):
            codes.append(value.strip())
        elif key == 'proxy-status':
            flag |= bool(re.search(r';\s*error\s*=', value, re.I))
            codes.extend(re.findall(r';\s*details\s*=\s*"([a-z]+_[0-9]{5}):', value, re.I))
        elif key in ('x-brd-error', 'x-brd-err-msg'):
            flag = True
    facts = {'provider_flag': bool(flag or codes)}
    # 複数の中継から通知されたら、先の通知が正常復帰可能でも制限・契約エラーを優先。
    for code in codes:
        if PROVIDER_CODE.fullmatch(code):
            facts.setdefault('provider_code', code)
            if code in RATE_CODES:
                facts['provider_code'] = code
                break
            if code.startswith(('client_', 'policy_')):
                facts['provider_code'] = code
    return facts


def describe(exc):
    if isinstance(exc, Issue):
        return exc
    if isinstance(exc, HTTPError):
        info = notification(exc.headers)
        limited = exc.code == 429 or info.get('provider_code') in RATE_CODES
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
    if code.startswith(('client_', 'policy_')):
        raise Issue('upstream', **facts)
    if not raw.strip():
        raise Issue('empty',retryable=True,**facts)
    try:
        obj=json.loads(raw)
    except ValueError:
        raise Issue('non_json',retryable=True,**facts) from None
    if not isinstance(obj,dict) or facts['provider_flag'] or 'error' in obj or 'errors' in obj:
        raise Issue('upstream',**facts)
    return obj


def add(current, term, city, issue):
    note = dict(term=term, city=city, cause=issue.cause, seq=current['used'])
    # 新しい例外に情報が増えても、記録に渡すのは公開番号と数値だけ。
    for key in ('http', 'bytes'):
        if type(issue.facts.get(key)) is int:
            note[key] = issue.facts[key]
    if 'provider_flag' in issue.facts:
        note['provider_flag'] = issue.facts['provider_flag'] is True
    code = issue.facts.get('provider_code')
    if isinstance(code,str) and PROVIDER_CODE.fullmatch(code):
        note['provider_code'] = code
    current.setdefault('issues',[]).append(note)
    current['unconfirmed'] = current.get('unconfirmed',0)+1


def restore(current, locations, evidence=None):
    # 古い送信記録・途中終了も、その日に成功した条件との差だけを保留として復元する。
    # sent は初回だけ、seq は再確認も含む通し番号。番号の照合だけでは補修後にずれる。
    # 実際の原因・再確認履歴を優先し、古い版が仮に付けた「中断」の重複だけを除く。
    known = {}
    for item in current.get('issues', []):
        pair = item['term'], item['city']
        if pair not in known or known[pair]['cause'] == 'interrupted':
            known[pair] = item
    current['issues'] = list(known.values())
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
        known[term, city] = item
    current['unconfirmed'] = sum(i.get('recheck') != 'ok' for i in current.get('issues',[]))


def archive(state, current):
    # 翌日も同じ条件を照合できるよう、日付ごとに送信時の状態を保存。
    state.setdefault('diagnostics',{})[current['day']] = {
        k:current[k] for k in ('used','checked','issues','sent','focus','timings','order','status','step')
        if k in current}
    cutoff = (date.fromisoformat(current['day'])-timedelta(days=29)).isoformat()
    state['diagnostics'] = {d:t for d,t in state['diagnostics'].items() if d>=cutoff}


def report(state):
    logs=[]
    terms={}
    events = dict(state.get('diagnostics',{}))
    today = state['current']
    if 'sent' in today and today.get('status') != 'running':
        restore(today,state.get('locations',{}))
    if 'day' in today:
        events[today['day']] = today
    for day,item in sorted(events.items(),reverse=True):
        for x in item.get('issues',[]):
            code=x['cause']
            info = [f"HTTP {x['http']}"] if 'http' in x else []
            if 'bytes' in x:
                info.append(f"{x['bytes']}バイト")
            if x.get('provider_flag'):
                info.append('エラー通知あり')
            if PROVIDER_CODE.fullmatch(str(x.get('provider_code',''))):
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
            if x.get('provider_flag') and code in ('empty', 'non_json'):
                issue['reason'] = WHY['upstream'] + '（' + WHY[code] + '）'
                issue['action'] = '取得元の障害番号と発生状況を確認'
            outcome = x.get('recheck')
            if outcome == 'ok':
                issue['action'] = '再確認で取得済み'
            elif outcome:
                issue['action'] = '再確認も保留（' + WHY[outcome] + '）'
                facts = x.get('evidence',{})
                if 'http' in facts:
                    issue['action'] += f" HTTP {facts['http']}"
                if 'bytes' in facts:
                    issue['action'] += f"・{facts['bytes']}バイト"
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
