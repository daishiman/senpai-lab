"""非公開の順位履歴で、同じ条件のまま変わった検索語を探す。"""
from collections import defaultdict
from datetime import date
from statistics import median

import rank_review


def recorded(day):
    try:
        return date.fromisoformat(day).isoformat() == day
    except (TypeError, ValueError):
        return False


def histories(report, terms):
    # 取得に成功した日だけが samples に残る。旧記録はスマホのみ。
    groups = defaultdict(dict)
    for row in report['rows']:
        if row['term'] not in terms:
            continue
        # 読めない記録と日付の分からない回だけを除き、残りの回は比べる。
        samples = [s for s in row.get('samples') or [] if isinstance(s, dict)]
        # 最新行に端末がなくても、同日の記録にある端末を引き継ぐ。
        latest = next((s for s in reversed(samples) if s.get('day') == row.get('day')), {})
        for sample in [*samples, {**latest, **row}]:
            depth, position = sample.get('depth'), sample.get('position')
            if not recorded(sample.get('day')) or type(depth) is not int or depth < 5 or 'position' not in sample:
                continue
            if position is not None and (type(position) is not int or not 1 <= position <= depth):
                continue
            device = sample.get('device', row.get('device', 'mobile'))
            key = row['term'], row['city'], device
            # 同日の再確認と最新行を別々の回にしない。
            groups[key][sample['day']] = {'day': sample['day'], 'position': position, 'depth': depth}
    return groups


def change(samples):
    previous, latest = samples[-2:]
    last = next((s for s in reversed(samples[:-1]) if s['position'] is not None), None)
    # 掲載なしと言えるのは、取得できた深さまで。届かない順位は変化に数えない。
    if latest['position'] is None:
        if not last or latest['depth'] < last['position']:
            return None
        result = {'kind': 'lost', 'investigate': previous['position'] is None and previous['depth'] >= last['position']}
    elif previous['position'] is None:
        if previous['depth'] < latest['position']:
            return None
        result = {'kind': 'returned' if last else 'new', 'investigate': False}
    else:
        # 2回とも同じ基準で比べる。掲載なしに仮の順位は付けない。
        for count in (2, 1):
            before = samples[-7-count:-count]
            ranks = [s['position'] for s in before if s['position'] is not None]
            if len(before) < 7 or not ranks:
                continue
            baseline = median(ranks)
            if all(s['position'] >= baseline + 3 for s in samples[-count:]):
                result = {'kind': 'down' if count == 2 else 'watch', 'investigate': count == 2,
                          'median': baseline}
                break
        else:
            return None
    return {**result, 'last_listed': last, 'previous': previous, 'latest': latest}


def summary(report):
    terms = set(report.get('daily', [])) | set(report.get('related', []))
    if not terms:
        terms = {row['term'] for row in report['rows']}
    checked = set()
    items = []
    targets = rank_review.destinations()
    for (term, city, device), days in histories(report, terms).items():
        if len(days) < 2:
            continue
        checked.add(term)
        item = change([days[day] for day in sorted(days)])
        if not item:
            continue
        if item['investigate']:
            path = targets.get(term)
            content = rank_review.CHECKS.get(path, '検索した人の疑問に答えているか確認する。')
            item.update(path=path, check='ページが開き、検索に公開されているか確認する。' + content +
                        '同じ内容のページが重なっていないか確認する。')
        items.append(dict(item, term=term, city=city, device=device))
    return {'checked': len(checked), 'total': len(terms), 'items': items}
