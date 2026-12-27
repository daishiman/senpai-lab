"""Search Consoleの保存済み集計と公開ページだけから、改善の候補と更新前後の比較を作る。

画面の自動検索は使わない。自動検索の表示が混ざった期間（measurement_policy.search_comparison_start より前）も使わない。
候補は毎日の確認で1回だけ計算して official-signals/<日付>.json に残し、管理画面と自動改善が同じ記録を読む。
"""

from datetime import date, datetime, timedelta
import json
import re
from pathlib import Path
import unicodedata
from zoneinfo import ZoneInfo

from knowledge import ROOT, daily_report, save
from measurement_policy import search_comparison_start
from monitor_common import read_json
from operating_schedule import SCREEN_SEARCH_STOP
from owner_interview import OWNER_CONFIRMATION

SCOPE = 'official'
PACIFIC = ZoneInfo('America/Los_Angeles')  # Search Consoleの日付。
WINDOW = 28
# 1日だけ・数回だけの表示は偶然を含むため、改善の根拠にしない。
QUERY_DAYS, QUERY_VIEWS, QUERY_POSITION = 2, 3, 20
PAGE_VIEWS = 50
PARTICLES = 'のでをにはがとも'
AI_DAYS = 2
ROTATION = 3
# 更新前後を比べてよい最小の日数と表示回数。足りないときは「測定不能」とし、成功にも変化なしにも数えない。
EFFECT_DAYS, EFFECT_VIEWS = 7, 50
KEEP_DAYS = 7
UNMEASURABLE = 'unmeasurable'

# 改善文を作るAIへ渡す目的。検索語と集計値は渡さず、種類ごとに固定した文だけを使う。
FOCUS = {
    'query': 'このページを見つけた人が知りたいことのうち、本文にまだ答えがない点を、公開済みの事実だけで具体的に説明する。',
    'regional': '企業が依頼先を決める際に必要な対応地域、相談できる業務、料金の条件、確認できる事例のうち、最も分かりにくい点を簡潔に補う。地域名の羅列や未確認の実績を加えない。',
    'page': '検索結果の説明文だけで、だれの、どの困りごとに答えるページかが分かるようにする。',
    'ai': '仕事の具体的な場面と、頼める支援の内容を、公開済みの事実だけで具体的に示す。',
    'rotation': 'ページを読み直し、具体例・相談までの案内・ほかの公開ページとの食い違いのうち、最も不足している1点だけを補う。',
}
FOCUS_RULE = 'official_focusは、このページで補う点。intentsは運営者が登録した想定読者の目的で、文にそのまま写さない。公開済みの事実で補えなければskipとし、不足している事実を理由に書く。'


def folder(history):
    return Path(history) / 'official-signals'


def normalized(text):
    return ' '.join(unicodedata.normalize('NFKC', str(text)).lower().split())


def usable_days(history, origin, first, last):
    """混入のない日だけの [first, last]。"""
    start = search_comparison_start(Path(history), origin)
    first = max(first, start) if start else first
    return [first + timedelta(days=offset) for offset in range((last - first).days + 1)]


def reports(history, origin, days, scope):
    """取得できた日の集計。取得できない日は0件にせず除く。"""
    result = {}
    for day in days:
        try:
            result[day] = daily_report(Path(history), day, origin, scope)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result


def positions(found):
    """検索語別の平均順位（表示回数で加重）。分からない語は含めない。"""
    totals = {}
    for report in found.values():
        extended = report.get('extended')
        for block in extended if isinstance(extended, list) else []:
            if not isinstance(block, dict) or (block.get('scope'), block.get('dimensions')) != ('overall', ['page', 'query']) or block.get('searchType') != 'web':
                continue
            for row in block.get('rows') or []:
                url, query = row['keys']
                views, position = row.get('impressions') or 0, row.get('position')
                if views and position:
                    path = '/' + url.partition('://')[2].partition('/')[2].partition('?')[0].partition('#')[0]
                    total = totals.setdefault((path, query), [0, 0])
                    total[0] += views
                    total[1] += views * position
    return {key: weighted / views for key, (views, weighted) in totals.items()}


def clusters(root=ROOT):
    return json.loads((root / 'site/src/data/search-intents.json').read_text(encoding='utf-8'))['clusters']


def intents_for(path, queries, entries):
    """検索語を、運営者が登録した検索意図に対応づける。対応するものがなければ、そのページを主な掲載先とする意図を使う。"""
    terms = {term for query in queries for term in normalized(query).split()}
    primary = [row for row in entries if row['primaryPath'] == path]
    related = [row for row in entries if path == row['primaryPath'] or path in row['relatedPaths']]
    matched = [(len(terms & {term for query in row['queries'] for term in normalized(query).split()}), row) for row in related]
    best = max((count for count, _ in matched), default=0)
    chosen = [row for count, row in matched if best >= 2 and count == best] or primary
    return [row['intent'] for row in chosen[:3]]


def manual_searches(references):
    """本人が手で検索した日と語。日本時間の日付なので、米国太平洋時間の前日も含める。"""
    result = set()
    for row in references:
        if row.get('query') and row.get('searched_on'):
            day = date.fromisoformat(row['searched_on'])
            result |= {(at, normalized(row['query'])) for at in (day, day - timedelta(days=1))}
    return result


def signal(kind, path, reason, evidence, views=0, queries=(), entries=()):
    return {'scope': SCOPE, 'kind': kind, 'path': path, 'question_id': None, 'reason': reason, 'combined': False,
            'evidence': evidence, 'impressions': views, 'intents': intents_for(path, queries, entries)}


def vocabulary(entries):
    """運営者が登録した検索語に出てくる単語。区切りのない検索語を分けるために使う。"""
    return {term for row in entries for query in row['queries'] for term in normalized(query).split() if len(term) > 1}


def split_term(term, words):
    """続けて書かれた語を、登録済みの単語へできるだけ細かく分ける。間の助詞は除く。分けられない部分が残れば None。"""
    best = [[]] + [None] * len(term)
    for end in range(1, len(term) + 1):
        options = [[*best[start], term[start:end]] for start in range(end) if best[start] is not None and term[start:end] in words]
        if best[end - 1] is not None and term[end - 1] in PARTICLES:
            options.append(best[end - 1])
        best[end] = max(options, key=len, default=None)
    return best[-1] or None


def lacks(query, text, words):
    """公開文にない単語を含むか。1語に続けて書かれ、分けられない検索語は、ないと言い切れないため根拠にしない。"""
    terms = normalized(query).split()
    for term in terms:
        if term in text:
            continue
        parts = split_term(term, words)
        if any(part not in text for part in parts) if parts else len(terms) > 1:
            return True
    return False


def regional_key(term):
    return re.sub(r'^(兵庫県|明石市|神戸市)', lambda m: m[1][:-1], normalized(term).replace(' ', ''))


def query_signals(history, origin, days, pages, allowed, references, entries):
    """取得した掲載実績から、本文で答えが不足する検索語と地域の相談で未クリックの語を選ぶ。"""
    own, totals = manual_searches(references), {}
    for day, report in reports(history, origin, days, 'queries').items():
        for path, rows in report['rows'].items():
            for query, (views, clicks) in rows.items() if path in allowed and path in pages else ():
                key = normalized(query)
                compact = key.replace(' ', '')
                if views and (day, key) not in own and '補助金' not in compact and '助成金' not in compact:
                    total = totals.setdefault((path, query), [0, 0, 0])
                    for index, value in enumerate((1, views, clicks)):
                        total[index] += value
    # 正規の集計に実在し、運営者が登録した相談目的と着地先が一致する行だけを使用。
    # 空白のない「神戸AI業務効率化」にも同じ条件を適用する。
    targets = {}
    for entry in entries:
        if entry.get('focus', {}).get('purpose') != 'consultation':
            continue
        for term in entry['queries']:
            if term.startswith(('兵庫 ', '明石 ', '神戸 ')):
                targets.setdefault(regional_key(term), set()).update(
                    [entry['primaryPath'], *entry['relatedPaths']])
    regional = {}
    words = vocabulary(entries)
    ranks, found = positions(reports(history, origin, days, 'overall')), {}
    for (path, query), (seen, views, clicks) in totals.items():
        position = ranks.get((path, query))
        if seen < QUERY_DAYS or views < QUERY_VIEWS or not position or not 1 <= position <= QUERY_POSITION:
            continue
        text = normalized(f'{pages[path].get("title", "")} {pages[path].get("content", "")}')
        term = regional_key(query)
        if not clicks and path in targets.get(term, ()):
            regional.setdefault(path, []).append((views, clicks, seen, position, query))
        elif lacks(query, text, words):
            found.setdefault(path, []).append((views, clicks, seen, position, query))
    result = []
    for path, rows in regional.items():
        rows.sort(reverse=True)
        result.append(signal('regional', path, '地域の相談に関する検索で表示され、クリックがありません。対応範囲や事例を確認します。',
                             [f'「{query}」表示 {views:g}回・クリック 0回・{seen}日・平均順位 {position:.1f}' for views, _, seen, position, query in rows[:3]],
                             sum(row[0] for row in rows), [row[4] for row in rows], entries))
    for path, rows in found.items():
        rows.sort(reverse=True)
        result.append(signal('query', path, '検索で表示された語の一部が、このページの公開文にありません。',
                             [f'「{query}」表示 {views:g}回・クリック {clicks:g}回・{seen}日・平均順位 {position:.1f}' for views, clicks, seen, position, query in rows[:3]],
                             sum(row[0] for row in rows), [row[4] for row in rows], entries))
    return result


def page_signals(history, origin, days, allowed, entries):
    """表示されているのに一度も選ばれていないページと、GoogleのAI検索に繰り返し表示されたページ。"""
    result = []
    for kind, scope in (('page', 'overall'), ('ai', 'generativeAi')):
        totals = {}
        for report in reports(history, origin, days, scope).values():
            for path, (views, clicks) in report['rows'].items():
                if path in allowed and (views or clicks):
                    total = totals.setdefault(path, [0, 0, 0])
                    for index, value in enumerate((1, views, clicks)):
                        total[index] += value
        for path, (seen, views, clicks) in totals.items():
            evidence = [f'{"検索全体" if kind == "page" else "生成AI面"} 表示 {views:g}回・クリック {clicks:g}回・{seen}日']
            if kind == 'page' and views >= PAGE_VIEWS and not clicks:
                result.append(signal(kind, path, '検索結果に表示されていますが、まだクリックされていません。', evidence, views, entries=entries))
            elif kind == 'ai' and (seen >= AI_DAYS or clicks):
                result.append(signal(kind, path, 'GoogleのAI検索に表示されているページです。具体的な場面と支援の内容を補います。', evidence, views, entries=entries))
    return result


def set_aside(row):
    """結論は出ていないが、同じ候補だけで止まらないよう、見送りと同じく後ろへ回す記録。"""
    return row.get('status') == 'failed' or row.get('status') == 'pending' and any(
        row.get(key) for key in ('skip_objection', 'owner_change', 'page_missing')) or row.get('pending_reason') == OWNER_CONFIRMATION


def last_checked(history, root=ROOT):
    """ページごとの、最後に変更か見送りを決めた日。決着しなかった日も、確かめた日に数える。"""
    result = {}
    rows = [(row.get('path'), (row.get('recorded_at') or row.get('period_end') or '')[:10]) for file in (Path(history) / 'improvements').glob('*/status.json')
            if (row := read_json(file, {})).get('status') in ('updated', 'skipped', 'rejected') or set_aside(row)]
    manual = read_json(root / 'site/src/data/search-intents.json', {}).get('manualPageUpdates', [])
    for path, day in [*rows, *((row['path'], row['date']) for row in manual)]:
        if path:
            result[path] = max(result.get(path, ''), day)
    return result


def rotation_signals(history, day, allowed, used, entries, root=ROOT):
    """検索の実績がたまるまでの間も読み直しを止めないための順番。確認からの日数に、答える検索意図の多さを掛けて並べる。

    意図の多いページほど早く回り、意図のないページも日数がたてば必ず回る。日数に上限を置くと、意図の多いページに負け続けて回らないページが出る。
    記録のないページは、この順番制を始めた日の WINDOW 日前に確認したものとして数える。
    """
    checked = last_checked(history, root)

    def turn(path):
        since = date.fromisoformat(checked[path]) if checked.get(path) else SCREEN_SEARCH_STOP.date() - timedelta(days=WINDOW)
        return (day - since).days * (1 + sum(2 * (row['primaryPath'] == path) + (path in row['relatedPaths']) for row in entries))

    waiting = sorted((path for path in allowed if path not in used), key=lambda path: (-turn(path), path))
    return [{**signal('rotation', path, '答える検索意図の多さと、最後に確認した日から選びました。', [f'最後の確認 {checked.get(path) or "記録なし"}'], entries=entries), 'order': order}
            for order, path in enumerate(waiting[:ROTATION])]


def refresh(history, origin, day, end, pages, allowed, references=(), root=ROOT):
    """1日分の候補を作って残す。end は検索の集計が確定した最終日、pages は公開中のページ、allowed は自動で直してよいページ。"""
    allowed = [path for path in allowed if path in pages]
    if not allowed:
        raise ValueError('公開中のページを確認できないため、候補を作れません')
    days, entries = usable_days(history, origin, end - timedelta(days=WINDOW - 1), end), clusters(root)
    found = [*query_signals(history, origin, days, pages, allowed, references, entries), *page_signals(history, origin, days, allowed, entries)]
    found += rotation_signals(history, day, allowed, {row['path'] for row in found}, entries, root)
    result = {'date': day.isoformat(), 'end': end.isoformat(), 'from': days[0].isoformat() if days else None,
              'days': len(reports(history, origin, days, 'overall')), 'signals': found}
    save(folder(history) / f'{day.isoformat()}.json', result)
    return result


def latest(history, day):
    """直近の候補の記録。古い記録は、今の公開文と合わないおそれがあるため使わない。"""
    for offset in range(KEEP_DAYS):
        found = read_json(folder(history) / f'{(day - timedelta(days=offset)).isoformat()}.json', {})
        if found:
            return found
    return {}


def signals(history, day):
    return latest(history, day).get('signals', [])


def focus(source):
    """改善文を作るAIへ渡す分。検索語・集計値・根拠の内訳は含めない。"""
    return {'aim': FOCUS[source['kind']], 'intents': source.get('intents', [])}


def totals(history, origin, path, days):
    """(表示, クリック, 取得できた日数)。集計にそのページの行がない日は0回、集計自体がない日は数えない。"""
    found = [report['rows'].get(path, (0, 0)) for report in reports(history, origin, days, 'overall').values()]
    return sum(row[0] for row in found), sum(row[1] for row in found), len(found)


def compare(history, origin, path, verified_at, end):
    """公開を確かめた日の前後28日を、同じページの検索の表示とクリックで比べる。28日後までの集計が確定する前は None。"""
    changed = datetime.fromisoformat(verified_at).astimezone(PACIFIC).date()
    last = changed + timedelta(days=WINDOW)
    if end < last:
        return None
    before = totals(history, origin, path, usable_days(history, origin, changed - timedelta(days=WINDOW), changed - timedelta(days=1)))
    after = totals(history, origin, path, usable_days(history, origin, changed + timedelta(days=1), last))
    result = {'observation_end': last.isoformat(), 'views': after[0], 'baseline_views': before[0], 'baseline_days': before[2], 'observed_days': after[2]}
    if min(before[2], after[2]) < EFFECT_DAYS or min(before[0], after[0]) < EFFECT_VIEWS:
        return {**result, 'status': UNMEASURABLE, 'reason': f'比べられる記録が足りません（変更前 {before[2]}日・{before[0]:g}表示、変更後 {after[2]}日・{after[0]:g}表示。'
                                                            f'どちらも{EFFECT_DAYS}日以上・{EFFECT_VIEWS}表示以上が必要）。'}
    rates = before[1] / before[0], after[1] / after[0]
    return {**result, 'baseline_rate': rates[0], 'observed_rate': rates[1], 'difference': rates[1] - rates[0]}
