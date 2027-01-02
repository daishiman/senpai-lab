"""非公開の順位観測履歴から、保留の原因と同じ条件での変化を集計する。"""
from collections import Counter
from datetime import date, timedelta

import rank_notes as notes


ORDERS = {'spread-4': '通知集中時に待機・送信前後の残高を照合', 'spread-3': '通知集中時に待機・非課金のみ再確認', 'spread-1': '2語ずつ', 'spread-2': '2語ずつ・通知集中時に待機'}


def outcome(day):
    # 送信数には旧版の再確認も含む。比較は初回の語と地点で一意にする。
    sent = [tuple(p) for p in day.get('sent', [])]
    focus = {tuple(p) for p in day.get('focus', [])}
    noted = {(x['term'], x['city']):x for x in day.get('issues', [])}
    issues = {pair:x for pair,x in noted.items() if x.get('recheck') != 'ok'}
    # 旧再確認は別の通し番号。送信のたびに保存した結果から待機中だけを除く。
    traces = day.get('timings', {})
    waiting = {tuple(pair) for i,pair in enumerate(sent,1)
               if traces.get(str(i),{}).get('outcome') == 'pending'} - noted.keys()
    available = set(sent) - waiting
    if not issues.keys() <= available or len(available - issues.keys()) != day.get('checked',0):
        # 旧記録に送信条件がない場合、成功した語の推定はできない。件数だけを残し、条件別の比較には使わない。
        return {'goal':len(focus),'used':day.get('used',0),'checked':day.get('checked',0),
                'unknown':notes.missing_conditions(day,len(issues)) + len(issues),
                'order':ORDERS.get(day.get('order'), '変更前' if sent else '記録なし')}, None, None
    core = available & focus
    held = core & issues.keys()
    times = [item['ms'] for item in traces.values()
             if item.get('outcome') != 'pending' and type(item.get('ms')) is int and item['ms'] >= 0]
    adjacent = sum(a[0] == b[0] for a,b in zip(sent,sent[1:]))
    # 送信した条件の記録がない分は、重点の保留と混ぜずに件数だけ残す。
    unknown = notes.missing_conditions(day, len(issues))
    row = {**({'unknown':unknown} if unknown else {}), 'goal':len(focus),'sent':len(core),'decided':len(core-held),'held':len(held),
           'notices':sum(bool(issues[p].get('provider_flag')) for p in held),
           'elapsed_ms':round(sum(times)/len(times)) if times else None,
           'adjacent':adjacent,'order':ORDERS.get(day.get('order'), '変更前' if sent else '記録なし')}
    return row, core, held


def compare(previous, current):
    _, left, old = previous
    _, right, new = current
    same = left & right
    return {'count':len(same),'before':len(same-old),'after':len(same-new),
            'recovered':len(same & (old-new)),'new':len(same & (new-old)),
            'both':len(old & new & same)}


def suggestion(today, held):
    unsent = max(0, today.get('quota', 0) - today.get('used', 0))
    if (today.get('status') in ('paused','partial','limit','blocked') and not notes.has_reserve_slot(today)
            and (held or unsent)):
        return f'当日の取得は終了。重点条件の判定保留{len(held)}件、未送信{unsent}件は、次回の朝の観測で優先して調べます。'
    if today.get('status') in ('running','paused'):
        return '取得状況と未送信の条件を確認。予備回で未送信分、判定保留の順に送ります。'
    if today.get('status') == 'blocked':
        return '停止箇所を確認し、接続設定と取得元の制限を点検してください。'
    if today.get('status') == 'limit':
        return '残りの無料枠と次回の配分を確認してください。'
    counts = Counter()
    no_code = 0
    bodies = Counter()
    for issue in today.get('issues',[]):
        if (issue['term'],issue['city']) in held:
            group = issue['cause']
            if issue.get('provider_flag'):
                bodies[group] += 1
                group = 'upstream'
            counts[group] += 1
            if group == 'upstream' and not issue.get('provider_code'):
                no_code += 1
    if not counts:
        return '重点条件の保留は0件です。'
    cause, n = counts.most_common(1)[0]
    if cause == 'upstream':
        summary = f'重点条件の保留{len(held)}件のうち、取得元のエラー通知が届いたのは{n}件です。'
        if bodies['empty'] or bodies['non_json']:
            summary += f" このうち、本文が空の応答は{bodies['empty']}件、JSONとして読めない応答は{bodies['non_json']}件です。"
        if no_code == n:
            return summary + '障害番号の記録がないため、次回は発生時刻と取得元の通知を照合してください。'
        return summary + f'障害番号が残る{n-no_code}件から、発生時刻と共通の番号を確認してください。'
    return f'重点の保留で最多は「{notes.WHY[cause]}」{n}件。{notes.ACTIONS.get(cause,"応答形式を確認")}。'


def summary(state, daily, cities):
    today = state['current']
    if not today.get('day') or today.get('status')=='unset':
        return {}
    events = {**state.get('diagnostics',{}),today['day']:today}
    start = (date.fromisoformat(today['day'])-timedelta(days=29)).isoformat()
    data = {}
    for when, item in sorted(events.items(),reverse=True):
        if start <= when <= today['day']:
            data[when] = outcome({**item,'focus':item.get('focus') or [(t,c) for t in daily for c in cities]})
    current = data[today['day']]
    days = [{'day':stamp,**row} for stamp, (row,_,_) in data.items()]
    if current[1] is None:
        return {'days':days, 'next':'送信した条件の記録がそろわないため、次回の朝の観測で確かめます。'}
    output={'days': days, 'next': suggestion(today,current[2])}
    if current[2] and today.get('status') == 'partial' and today.get('order') in ('spread-2','spread-3','spread-4'):
        queue = notes.queued(today)
        if queue and notes.has_reserve_slot(today):
            output['next'] += f' 判定保留の{len(queue)}件は予備回で再送します。'
        else:
            output['next'] += ' 保留分の追加送信なし。次回は明石・兵庫の先頭8語を確保し、残りは各枠内で未取得の語から調べます。'
    if days[0]['goal'] > days[0]['sent'] and today.get('status') not in ('running','paused','blocked','limit'):
        output['next']='未送信の条件と、実行時刻・残枠を確認してください。'
    if today.get('status')=='blocked' and today.get('step') in STEPS:
        output['stop']=STEPS[today['step']]
    # 新しい語や未送信条件で見かけの改善を作らず、実施日が一致しない昔の順位は使わない。
    for stamp, previous in list(data.items())[1:]:
        if previous[1] is None:
            continue
        result = compare(previous, current)
        if not result['count']:
            continue
        if 'comparison' not in output:
            output['comparison'] = {'day':stamp, **result}
        if previous[0]['order'] != current[0]['order']:
            output['baseline'] = {'day':stamp, **result}
            break
    return output


STEPS = {'balance':'無料枠の確認', 'billing':'自動入金の確認', 'access':'接続設定の確認',
       'query':'検索結果の受信', 'account':'共有残高の照合'}
