"""明石・東京の同日スマホ観測を、公開済みページの読み直しに使う。"""
from datetime import date, timedelta

import free_rank

# 改善側へ渡すのは登録済みのページと固定の確認項目だけ。検索結果の原文は渡さない。
CHECKS = {
    '/': '相談できる業務の具体例から、支援内容や料金のページへ進めるか確認する。',
    '/services/workflows/': '業務の入力例、AIに任せる工程、人が確認する結果を一つの流れで示せているか確認する。',
    '/services/ai-adoption/': '導入前の相談で用意するもの、支援範囲、費用の条件が分かるか確認する。',
    '/services/training/': '受講対象と、研修後に自社の業務で試せる具体例が分かるか確認する。',
    '/articles/akashi-ai-consultation/': '相談前に整理する困りごとと、相談先への導線を確認する。',
}


def destinations():
    from regional_discovery import comparison_catalog
    targets = {entry['term']: entry['path'] for entry in comparison_catalog()[0]}
    for term in free_rank.schedule():
        topic = term.split(' ', 1)[1]
        default = '/services/workflows/' if '自動化' in topic else '/services/ai-adoption/'
        targets.setdefault(term, targets.get('兵庫 ' + topic, default))
    return targets


def outside_top_three(sample):
    # 少数の結果しか取得できなかった日は掲載外とみなさない。
    return sample['depth'] >= 5 and (sample['position'] is None or sample['position'] > 3)


def observation(row):
    result = f"{row['position']}位" if row['position'] else f"取得{row['depth']}件に掲載なし"
    return row['city'] + ' ' + result


def findings(report):
    day = report.get('day')
    if not day or not report['rows']:
        return []
    try:
        previous = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    except (TypeError, ValueError, OverflowError):
        return []
    targets = destinations()
    pairs = {(row['term'], row['city']): row for row in report['rows'] if row['day'] == day}
    pages = {}
    for term in free_rank.schedule():
        path = targets.get(term)
        pair = [pairs.get((term, city)) for city in free_rank.LOCATIONS]
        if path not in CHECKS or not all(row and outside_top_three(row) for row in pair):
            continue
        repeated = all(any(s['day'] == previous and outside_top_three(s) for s in row['samples']) for row in pair)
        evidence = '、'.join(map(observation, pair))
        # 同一ホストが両地点の上位に出た場合にも、競合かどうかは人が判断する。
        hosts = [{hit['host'].removeprefix('www.') for hit in row['results'][:3]} for row in pair]
        item = pages.setdefault(path, {'path': path, 'count': 0, 'repeat': False, 'check': CHECKS[path]})
        item['count'] += 1
        if 'term' not in item or (repeated and not item['repeat']):
            item.update(term=term, evidence=evidence, repeat=repeated, sites=sorted(set.intersection(*hosts)))
    return sorted(pages.values(), key=lambda item: not item['repeat'])


def for_rotation(history, day):
    report = free_rank.summary(history)
    if report.get('day') != day.isoformat() or report['status'] not in ('ok', 'partial', 'paused'):
        return []
    if report.get('status') == 'paused' and not report.get('can_resume'):
        return []
    return [row for row in findings(report) if row['repeat']]
