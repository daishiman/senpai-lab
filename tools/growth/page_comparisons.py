"""公開ページの変更を、同じページ・同じ検索語の確定した記録で比べる。"""

from datetime import timedelta
from functools import lru_cache
import sys

from knowledge import sum_queries
from monitor_common import JST, read_json
import official_signals as official
from operating_schedule import SCREEN_SEARCH_STOP
import page_changes


def reference(changes, path, at):
    if changes is None:
        return '変更履歴が未確認のため参考'
    changed = official.change_day(at)
    local = official.change_day(at, JST).isoformat()
    span = timedelta(days=official.WINDOW)
    notes = []
    if any(row['path'] == path and row['date'] != local and abs(official.change_day(row.get('verified_at', row['date'])) - changed) <= span
           for row in changes):
        notes.append('ほかの変更と重なるため参考')
    if changed - span < SCREEN_SEARCH_STOP.date() <= changed + span:
        notes.append('自社の検索を止める前を含むため参考')
    return '。'.join(notes)


def queries(history, origin, path, changed, read):
    def period(days):
        # ページの集計もある日だけを使う。語がない日と、未取得の日を分ける。
        overall = read(history, origin, days, 'overall')
        found = read(history, origin, overall, 'queries')
        pages = ({'rows': {path: report['rows'][path]}} for report in found.values() if path in report['rows'])
        return sum_queries(pages).get(path, {}), len(found)

    (before, left), (after, right) = map(period, official.comparison_days(history, origin, changed))
    rows = []
    for term in sorted(before.keys() | after.keys()):
        prior, current = before.get(term), after.get(term)
        row = {'query': term, 'before': prior, 'after': current}
        if not prior or not current:
            row['status'] = 'unmatched'
        elif min(left, right) < official.EFFECT_DAYS or min(prior[0], current[0]) < official.EFFECT_VIEWS:
            row['status'] = official.UNMEASURABLE
        else:
            row.update(status='compared', baseline_rate=prior[1] / prior[0], observed_rate=current[1] / current[0])
        rows.append(row)
    return {'queries': rows, 'query_days': [left, right]}


def report(history, origin, root, improvements, end, today):
    # 近い日に変えた複数ページで、同じ日次ファイルを何度も開かない。
    @lru_cache(maxsize=128)
    def daily(day, scope):
        return official.reports(history, origin, [day], scope).get(day)

    def read(history, origin, days, scope):
        return {day: report for day in days if (report := daily(day, scope)) is not None}

    changes = [row for row in page_changes.timeline(history, origin, root, improvements) if row['date'] <= today.isoformat()]
    for item in improvements:
        effect = item.get('effect')
        at = (item.get('publication') or {}).get('verified_at')
        if effect and at and effect.get('scope') != 'ga4' and not effect.get('observation'):
            if note := reference(changes, item['path'], at):
                effect['reference'] = note

    rows, waiting = [], []
    for change in changes:
        at, path = change.get('verified_at', change['date']), change['path']
        changed = official.change_day(at)
        result = official.compare(history, origin, path, at, end, read=read)
        row = {**change, 'reference': reference(changes, path, at)}
        if result is None:
            # 確定は太平洋時間の3日後。日本の朝の収集では翌日になる。
            due = (changed + timedelta(days=official.WINDOW + 4)).isoformat()
            waiting.append(due)
            row.update(status='waiting', due=due)
        else:
            row.update(status='compared')
            row.update(result)
            row.update(queries(history, origin, path, changed, read))
        rows.append(row)
    state = read_json(page_changes.history_file(history), {})
    return {'rows': rows, 'next': min(waiting, default=None),
            'unconfirmed': state.get('unconfirmed') if state.get('origin') == origin and state['checked_at'][:10] == today.isoformat() else None}


def build(history, origin, root, improvements, end, today):
    try:
        return report(history, origin, root, improvements, end, today)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f'ページの前後比較は未確認です（{type(error).__name__}）', file=sys.stderr, flush=True)
        return None


def summary(report):
    # 新しい変更が続くと28日後の結果が一覧から消えるため、集計済みの直近分も残す。
    rows = report['rows']
    recent = rows[:10]
    completed = [row for row in rows if row['status'] != 'waiting'][:5]
    return {**report, 'count': len(rows), 'rows': recent + [row for row in completed if row not in recent]}
