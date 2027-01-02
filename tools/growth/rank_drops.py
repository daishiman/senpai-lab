"""非公開の順位履歴で、同じ条件のまま変わった検索語を探す。"""
from collections import defaultdict
from statistics import median

import free_rank
import rank_review


def histories(report, terms):
    # 取得に成功した日だけが samples に残る。
    groups = defaultdict(dict)
    for row in report['rows']:
        if row['term'] not in terms:
            continue
        for sample in [*row['samples'], row]:
            if sample.get('depth', 0) < free_rank.MIN_DEPTH:
                continue
            key = row['term'], row['city'], rank_review.device(row, sample)
            # 同日の再確認と最新行を別々の回にしない。
            groups[key][sample['day']] = {k:sample[k] for k in ('day','position','depth')}
    return groups


def change(samples, term, checked):
    previous, latest = samples[-2:]
    last = next((s for s in reversed(samples[:-1]) if s['position'] is not None), None)
    listing = 'returned' if last else 'new'
    # 掲載なしと言えるのは、取得できた深さまで。届かない順位は変化に数えない。
    if latest['position'] is None:
        if previous['position'] is None and latest['depth'] >= previous['depth']:
            checked[listing].add(term)
        if not last or latest['depth'] < last['position']:
            return None
        result = {'kind': 'lost', 'investigate': previous['position'] is None and previous['depth'] >= last['position']}
    elif previous['position'] is None:
        if previous['depth'] < latest['position']:
            return None
        checked[listing].add(term)
        result = {'kind': listing, 'investigate': False}
    else:
        # 2回とも同じ基準で比べる。掲載なしに仮の順位は付けない。
        result = None
        for count, kind in ((1, 'watch'), (2, 'down')):
            before = samples[-7-count:-count]
            ranks = [s['position'] for s in before if s['position'] is not None]
            if len(before) < 7 or not ranks:
                continue
            checked[kind].add(term)
            baseline = median(ranks)
            if all(s['position'] >= baseline + 3 for s in samples[-count:]):
                result = {'kind': kind, 'investigate': count == 2, 'median': baseline}
    if last:
        checked['lost'].add(term)
    if not result:
        return None
    return {**result, 'last_listed': last, 'previous': previous, 'latest': latest}


def summary(report):
    terms = set(report.get('daily', [])) | set(report.get('related', []))
    if not terms:
        terms = {row['term'] for row in report['rows']}
    checked = set()
    by_kind = {kind: set() for kind in ('lost', 'returned', 'new', 'down', 'watch')}
    items = []
    targets = rank_review.destinations()
    for (term, city, device), days in histories(report, terms).items():
        if len(days) < 2:
            continue
        checked.add(term)
        item = change([days[day] for day in sorted(days)], term, by_kind)
        if not item:
            continue
        if item['investigate']:
            path = targets.get(term)
            content = rank_review.CHECKS.get(path, '検索した人の疑問に答えているか確認する。')
            item.update(path=path, check='ページが開き、検索に公開されているか確認する。' + content +
                        '同じ内容のページが重なっていないか確認する。')
        items.append(dict(item, term=term, city=city, device=device))
    # 画面の「戻った」は新規も含め、地点をまたいで同じ語を一度だけ数える。
    by_kind['returned_or_new'] = by_kind['returned'] | by_kind['new']
    return {'checked': len(checked), 'checked_by_kind': {k:len(v) for k,v in by_kind.items()},
            'total': len(terms), 'items': items}
