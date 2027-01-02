"""公開ページの変更を、同じページ・同じ検索語の確定した記録で比べる。"""

from datetime import timedelta
from functools import cache
import sys

from knowledge import settled_search, sum_queries
from monitor_common import JST, read_json
import official_signals as official
from operating_schedule import SCREEN_SEARCH_STOP
import page_changes


def changed_days(row):
    return {official.change_day(at) for at in row.get('verified_ats') or [row.get('verified_at', row['date'])]}


def reference(changes, path, at):
    if changes is None:
        return '変更履歴が未確認のため参考'
    changed = official.change_day(at)
    local = official.change_day(at, JST).isoformat()
    span = timedelta(days=official.WINDOW)
    notes = []
    if any(row['path'] == path and ('verified_ats' in row if row['date'] == local else any(abs(day - changed) <= span for day in changed_days(row)))
           for row in changes):
        notes.append('ほかの変更と重なるため参考')
    if changed - span < SCREEN_SEARCH_STOP.date() <= changed + span:
        notes.append('自社の検索を止める前を含むため参考')
    return '。'.join(notes)


def queries(path, periods):
    def period(days):
        pages = (reports['queries']['rows'] for reports in days)
        return sum_queries({'rows': {path: page[path]}} for page in pages if path in page).get(path, {}), len(days)

    (before, left), (after, right) = map(period, periods)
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


def searched(effect):
    """検索の表示とクリックで測った効果。GA4とAI引用の観測は別に扱う。"""
    return effect and effect.get('scope') != 'ga4' and not effect.get('observation')


def saved_effect(history, name):
    file = max((history / 'effects' / name).glob('*.json'), default=None)
    return (read_json(file, {}) or None) if file else None


def report(history, origin, root, improvements, end, today, records, effects_only):
    read = settled_search(history, origin, end)
    file = page_changes.history_file(history)
    state = read_json(file, {}) if file.exists() else {'changes': []}
    changes = [row for row in page_changes.timeline(history, origin, root, improvements, state) if row['date'] <= today.isoformat()]
    known = changes if 'changes' in state and not state.get('incomplete') and all(records.values()) else None
    updates = {}
    for item in improvements:
        at = (item.get('publication') or {}).get('verified_at')
        if at and searched(item.get('effect') or item.get('baseline')):
            key = item['path'], official.change_day(at, JST).isoformat()
            updates.setdefault(key, []).append(item)

    rows, waiting = [], []
    for change in changes:
        at, path = change.get('verified_at', change['date']), change['path']
        items = updates.get((path, change['date']), [])
        if effects_only and not items:
            continue
        # 同じ日本日付でも検索の集計日をまたぐ再編集は、各公開日を基準に比べる。
        @cache
        def comparison(day):
            if day + timedelta(days=official.WINDOW) > end:
                return None, ([], [])
            periods = official.comparison_days(history, origin, day, read, changed_days(change))
            return official.compare(history, origin, path, day.isoformat(), end, periods=periods), periods

        changed = official.change_day(at)
        result, periods = comparison(changed)
        row = {**change, 'reference': reference(known, path, at)}
        for item in items:
            current, _ = comparison(official.change_day(item['publication']['verified_at']))
            effect = item.get('effect') or {}
            saved, latest = effect.get('difference'), (current or {}).get('difference')
            # 初回の記録は残し、補完後に増減が逆転したら画面と次の原稿の両方で参考にする。
            if not row['reference'] and isinstance(saved, (int, float)) and (latest is None or (latest < 0) != (saved < 0)):
                row['reference'] = '集計し直した結果と一致しないため参考'
            if current:
                scope = effect.get('scope') or item['baseline']['scope']
                effect = {'path': path, 'scope': scope, 'change_date': item.get('period_end'),
                          'recommendation_id': item.get('recommendation_id'), 'overlapping_updates': effect.get('overlapping_updates') or [], **current}
            if row['reference'] and effect:
                effect['reference'] = row['reference']
            item['effect'] = effect or None
        if effects_only:
            continue
        if result is None:
            # 確定は太平洋時間の3日後。日本の朝の収集では翌日になる。
            due = (changed + timedelta(days=official.WINDOW + 4)).isoformat()
            waiting.append(due)
            row.update(status='waiting', due=due)
        else:
            row.update(status='compared')
            row.update(result)
            row.update(queries(path, periods))
        rows.append(row)
    return {'rows': rows, 'next': min(waiting, default=None),
            'unconfirmed': state.get('unconfirmed') if state.get('origin') == origin and state.get('checked_at', '')[:10] == today.isoformat() else None}


def build(history, origin, root, improvements, end, today, *, records=None, effects_only=False):
    try:
        return report(history, origin, root, improvements, end, today, records or {}, effects_only)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f'ページの前後比較は未確認です（{type(error).__name__}）', file=sys.stderr, flush=True)
        for item in improvements:
            if searched(item.get('effect')):
                item['effect']['reference'] = reference(None, item.get('path'), None)
        return None


def summary(report):
    # 新しい変更が続くと28日後の結果が一覧から消えるため、集計済みの直近分も残す。
    rows = report['rows']
    recent = rows[:10]
    completed = [row for row in rows if row['status'] != 'waiting'][:5]
    return {**report, 'count': len(rows), 'rows': recent + [row for row in completed if row not in recent]}
