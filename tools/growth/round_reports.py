"""各回の「掲載結果・前回との差・判断・今後の方針」を、保存済みの観測と判断の記録からまとめる。

方針は記録された状態から決め、記録にない予定や効果は書かない。条件の違う結果（東京指定と位置指定なし、媒体の違い、ログインの有無）は比べない。
"""
from datetime import timedelta
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'monitoring'))
from monitor_common import read_json
from operating_schedule import ROUND_IMPROVEMENT_START, cycle_folder, cycle_key, review_hours, review_minute
from release import publication

DAYS = 7
GROUPS = (('google', ('google',)), ('google-local', ('google-local',)), ('bing', ('bing',)),
          ('ai', ('chatgpt-web', 'gemini-web', 'claude-web', 'grok-web', 'google-ai-mode', 'copilot-web')))


AI_GROUPS = tuple((name, (name,)) for name in GROUPS[-1][1])
SEARCH_GROUPS = ('google', 'google-local', 'bing')


def _condition(row):
    """差を比べてよい観測の条件。AIはログインの有無、Google検索は指定した場所も同じものに限る。"""
    context = row.get('search_context') or {}
    signed_out = row['provider'] in SEARCH_GROUPS or context.get('account') == 'signed-out'
    return row['provider'], row['id'], signed_out, context.get('city_requested')


def unclear(row):
    """参照先の一部が行き先不明で、公式サイトの引用があったか決められない回答。掲載なしにも、前回との差にも数えない。"""
    return not row['hit'] and (row.get('quality') or {}).get('citation', False) is None


def _results(run, rows, rank, groups=GROUPS):
    """この回で予定した媒体ごとの掲載数と、同じ媒体・同じ質問の直前の観測との差。取得0件は掲載0件と区別してNoneにする。"""
    at = (run['date'], run['slot'])
    before = {}
    for row in sorted((r for r in rows if (r['date'], r['slot']) < at), key=lambda r: (r['date'], r['slot'])):
        before[_condition(row)] = row
    planned = {row['provider']: row['planned'] for row in run['providers']}
    results = []
    for group, providers in groups:
        expected = sum(planned.get(name, 0) for name in providers)
        if not expected:
            continue
        found = [r for r in rows if (r['date'], r['slot']) == at and r['provider'] in providers]
        pairs = [(before[_condition(r)], r) for r in found if _condition(r) in before]
        pairs = [(old, new) for old, new in pairs if not unclear(old) and not unclear(new)]
        moves = [(rank(old), rank(new)) for old, new in pairs if old['hit'] and new['hit']]
        moves = [(old, new) for old, new in moves if old and new]
        results.append({
            'group': group, 'planned': expected, 'observed': len(found),
            'hits': sum(r['hit'] for r in found) if found else None, **({'unclear': unknown} if (unknown := sum(map(unclear, found))) else {}),
            'first': sum(rank(r) == 1 for r in found) if found and group in SEARCH_GROUPS else None,
            'compared': len(pairs), 'gained': sum(new['hit'] and not old['hit'] for old, new in pairs),
            'lost': sum(old['hit'] and not new['hit'] for old, new in pairs),
            **({'up': sum(new < old for old, new in moves), 'down': sum(new > old for old, new in moves)} if group in SEARCH_GROUPS else {})})
    return results


def current(day, runs, rows, *, rank):
    """止める前の自動検索の、媒体ごとの最後の結果。検索した時刻が違うため、直近7日で最後に取得できた回をそれぞれ選ぶ。"""
    since = (day - timedelta(days=DAYS - 1)).isoformat()
    finished = sorted((run for run in runs if since <= run['date'] <= day.isoformat() and run['status'] in ('ok', 'partial')),
                      key=lambda run: (run['date'], run['slot']), reverse=True)
    latest = []
    for group in (*GROUPS[:-1], *AI_GROUPS):
        attempts = [(run, result) for run in finished for result in _results(run, rows, rank, (group,))]
        if not attempts:
            continue
        run, result = next(((run, result) for run, result in attempts if result['observed']), attempts[0])
        result = {**result, 'date': run['date'], 'slot': run['slot'], 'missed_since': run is not attempts[0][0]}
        seen = [row for row in rows if (row['date'], row['slot'], row['provider']) == (run['date'], run['slot'], group[0])]
        result['found'] = [{'text': row['query'], 'rank': rank(row) if group[0] in SEARCH_GROUPS else None} for row in seen if row['hit']]
        result['absent'] = [row['query'] for row in seen if not row['hit'] and not unclear(row)]
        latest.append(result)
    return latest


def _policy(entry, candidates, results):
    """今後どうするか。判断の状態・候補の停止理由・取得できなかった媒体から決める。"""
    from insights import UNMEASURED
    from open_items import WAITING
    from search_rounds import JUDGMENT_DAYS
    status, path = entry.get('status'), 'トップページ' if entry.get('path') == '/' else entry.get('path')
    lines = []
    if status == 'updated':
        state = entry['publication']['state']
        # 反映点・FAQの補足・見直しは、公開ページへの掲載を確かめたら終える。前後の数値は参考にとどめる。
        lines.append(f'{path or "対象ページ"} の変更は公開せずに終えた。次の回で候補を選び直す。' if state == 'withdrawn' else
                     f'{path or "対象ページ"} の変更後の表示・クリックを集計し、{entry.get("next_evaluation") or "次の評価日"} に効果を確かめる。'
                     if entry.get('scope') not in UNMEASURED else
                     f'{path or "対象ページ"} への掲載を確かめた。この変更の確認はここで終え、公開前後28日の表示とクリックは参考として1回だけ比べる。' if state == 'verified' else
                     f'{path or "対象ページ"} への掲載を確かめたら、この変更の確認を終える。公開前後28日の表示とクリックは参考として1回だけ比べる。')
        if state == 'waiting':
            lines.append('公開が終わったことを確認できていないため、公開と本番の照合を次の実行で再開する。')
    elif status in ('skipped', 'rejected') and entry.get('recommendation_id'):
        lines.append(f'{path or "対象ページ"} は変更せずに観測を続ける。同じ候補は{JUDGMENT_DAYS}日間は順番を後ろにし、次の回はほかの候補から確かめる。')
    elif status == 'pending':
        lines.append('本人の確認後に再開する。' if entry.get('interview_id') else '足りない記録がそろった後の回で、もう一度判断する。')
    elif status == 'failed':
        lines.append('判断は終わっていないため、次の実行でやり直す。')
    elif status not in ('skipped', 'rejected'):
        lines.append('この回の評価が終わると、方針を表示する。')
    blocked = {}
    for row in candidates.get('candidates') or []:
        if row.get('blocked'):
            blocked.setdefault(row['blocked'], []).append(row)
    for reason, rows in blocked.items():
        _, title, action = WAITING.get(reason, ('manual', '自動では進められない候補', '停止理由を確認する'))
        until = min((row['until'] for row in rows if row.get('until')), default=None)
        lines.append(f'{title}：{len(rows)}件。{f"最も早いもので{until}から、" if until else ""}{action}。')
    if not lines:
        lines.append('Search Consoleと閲覧の実績を毎日確かめ、改善の根拠がそろった回で判断する。')
    if any(row['observed'] < row['planned'] for row in results):
        lines.append('この回で取得できなかった分は、掲載なしと数えない。')
    return lines


def build(history, day, runs, rows, *, rank):
    """新しい順に直近7日分を返す。1日1回の評価だった日は、その日の判断だけを返す。"""
    from insights import next_evaluation
    from open_items import settled
    reports = []
    for offset in range(DAYS):
        current = day - timedelta(days=offset)
        by_hour = current >= ROUND_IMPROVEMENT_START
        for slot in reversed(review_hours(current)) if by_hour else (None,):
            entry = read_json(cycle_folder(history, current, slot) / 'status.json', {}) or {}
            run = next((row for row in runs if by_hour and (row['date'], row['slot']) == (current.isoformat(), slot)), None)
            if not entry and not run:
                continue
            # 公開は判断の後に進むため、判断時の写しではなく最新の公開記録を使う。
            released = read_json(history / 'releases' / f'{cycle_key(current, slot)}-daily.json', {}) or entry.get('release') or {}
            improvement = read_json(history / 'improvements' / cycle_key(current, slot) / 'status.json', {}) or {}
            entry = settled(entry, improvement)
            entry = {**entry, 'scope': (improvement.get('baseline') or {}).get('scope'), 'release': {key: released.get(key) for key in ('status', 'detail')} if released else None,
                     'publication': publication(history, cycle_key(current, slot), entry)}
            entry['next_evaluation'] = next_evaluation(entry['publication'], improvement.get('baseline'), entry.get('next_evaluation'))
            candidates = read_json(history / 'improvements' / cycle_key(current, slot) / 'candidates.json', {}) or {}
            results = _results(run, rows, rank) if run else []
            finished = entry.get('finished_at')
            reports.append({
                'date': current.isoformat(), 'slot': slot, 'minute': review_minute(current),
                **{key: entry.get(key) for key in ('status', 'detail', 'finished_at', 'path', 'next_evaluation', 'release', 'publication')},
                'editorial': {key: entry['editorial'].get(key) for key in ('status', 'detail')} if entry.get('editorial') else None,
                'run_status': run['status'] if run else None, 'results': results, 'policy': _policy(entry, candidates, results),
                # 判断の後に取り直した結果は表示に含むが、その回の判断には使っていない。
                'results_after_decision': bool(finished and run and (run.get('finished_at') or '') > finished)})
    return reports
