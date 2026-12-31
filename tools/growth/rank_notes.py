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
    'empty': '間隔を空け、同じ条件で再確認',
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


def describe(exc):
    if isinstance(exc, Issue):
        return exc
    if isinstance(exc, HTTPError):
        return Issue('throttle' if exc.code == 429 else 'http', http=exc.code)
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
    code = headers.get('x-brd-error-code') or ''
    indicator = bool(headers.get('x-brd-error') or code)
    facts = {'http':status,'bytes':len(raw),'provider_flag':indicator}
    # 任意の見出しの値・原文は保存しない。公開形式に一致する分類と番号だけを残す。
    if isinstance(code, str) and re.fullmatch(r'(?:client|policy|server|proxy|network|target|system|peer)_[0-9]{5}', code):
        facts['provider_code'] = code
    if not raw.strip():
        raise Issue('empty',retryable=True,**facts)
    try:
        obj=json.loads(raw)
    except ValueError:
        raise Issue('non_json',retryable=True,**facts) from None
    if not isinstance(obj,dict) or indicator or 'error' in obj or 'errors' in obj:
        raise Issue('upstream',**facts)
    return obj


def add(current, term, city, issue):
    note = dict(term=term, city=city, cause=issue.cause, seq=current['used'], **issue.facts)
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
        'used':current['used'], 'checked':current['checked'], 'issues':current.get('issues',[])}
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
            if 'provider_code' in x:
                info.append(x['provider_code'])
            if x.get('source') == 'log':
                info.append('当日の実行ログから復元')
            issue={'day':day,'seq':x['seq'],'term':x['term'],'city':x['city'],'reason':WHY[code],
                   'detail':'・'.join(info),'action':ACTIONS.get(code,'応答形式や接続設定を確認')}
            outcome = x.get('recheck')
            if outcome == 'ok':
                issue['action'] = '再確認で取得済み'
            elif outcome:
                issue['action'] = '再確認も保留（' + WHY[outcome] + '）'
                facts = x.get('evidence',{})
                if 'http' in facts:
                    issue['action'] += f" HTTP {facts['http']}・{facts['bytes']}バイト"
            issue['resolved'] = outcome == 'ok'
            logs.append(issue)
            if day==today.get('day') and not issue['resolved']:
                terms[issue['reason']]=terms.get(issue['reason'],0)+1
    day = today.get('day')
    return {'rechecks':len(today.get('repairs', [])),
            'issues':[i for i in logs if i['day']==day and not i['resolved']],
            'recovered':[i for i in logs if i['day']==day and i['resolved']],
            'reasons':terms, 'past_issues':[i for i in logs if i['day']!=state['current'].get('day')][:100]}
