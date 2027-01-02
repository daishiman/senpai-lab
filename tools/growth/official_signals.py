"""保存済みの集計と公開ページから改善候補を作り、更新前後をSearch Consoleで比較する。

画面の自動検索は使わない。自動検索の表示が混ざった期間（measurement_policy.search_comparison_start より前）も使わない。
候補は毎日の確認で1回だけ計算して official-signals/<日付>.json に残し、管理画面と自動改善が同じ記録を読む。
"""

from datetime import date, datetime, timedelta
import json
import re
from pathlib import Path
import unicodedata
from zoneinfo import ZoneInfo

from knowledge import ROOT, daily_report, save, settled_search
from measurement_policy import SETTLING_DAYS, search_comparison_start
from monitor_common import read_json
import open_items
from hyogo_areas import FIRST, NAMES as REGION_NAMES, PLACES as REGIONS, PREFECTURE_KEY, remove_prefecture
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
    'citation': '引用元を開いた読者が、どの業務をAIに任せ、何を人が判断するかを、条件と具体例から確認できるようにする。',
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


def position_rows(report):
    """ページと検索語の明細。読めない順位があっても通常の集計は使う。"""
    extended = report.get('extended')
    if not isinstance(extended, list):
        return None
    block = next((row for row in extended if isinstance(row, dict) and row.get('dimensions') == ['page', 'query']
                  and row.get('searchType') == 'web' and row.get('scope') == 'overall' and row.get('property') == 'website'), None)
    if not block or block.get('limited') or block.get('status') not in ('ok', 'no_rows') or not isinstance(block.get('rows'), list):
        return None
    found = []
    for row in block['rows']:
        keys = row.get('keys') if isinstance(row, dict) else None
        if not isinstance(keys, list) or len(keys) != 2 or not all(isinstance(key, str) for key in keys):
            continue
        views, rank = row.get('impressions'), row.get('position')
        if type(views) in (int, float) and views > 0 and type(rank) in (int, float) and rank >= 1:
            found.append((*keys, views, rank))
    return found if found or block['status'] == 'no_rows' else None


def positions(report, origin):
    """検索語別の平均順位（表示回数で加重）。分からない語は含めない。"""
    totals = {}
    for url, query, views, position in position_rows(report) or []:
        if url.startswith(origin.rstrip('/') + '/'):
            path = '/' + url.partition('://')[2].partition('/')[2].partition('?')[0].partition('#')[0]
            total = totals.setdefault((path, query), [0, 0])
            total[0] += views
            total[1] += views * position
    return {key: weighted / views for key, (views, weighted) in totals.items()}


def clusters(root=ROOT):
    return json.loads((root / 'site/src/data/search-intents.json').read_text(encoding='utf-8'))['clusters']


def intents_for(path, queries, entries):
    """検索語を、運営者が登録した検索意図に対応づける。対応するものがなければ、そのページを主な掲載先とする意図を使う。"""
    keys = {regional_key(query) for query in queries}
    exact = [row['intent'] for row in entries if path in (row['primaryPath'], *row['relatedPaths'])
             and any(regional_key(query) in keys for query in row['queries'])]
    if exact:
        return list(dict.fromkeys(exact))[:3]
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
    key = remove_prefecture(normalized(term).replace(' ', ''))
    for region, name in REGION_NAMES.items():
        if key.startswith(name):
            return region + key[len(name):]
    return key


def regional_targets(entries):
    """地域の相談ごとに主ページと関連ページをまとめ、主ページの競合も残す。"""
    targets = {}
    for entry in entries:
        if entry.get('focus', {}).get('purpose') == 'recognition':
            continue
        for query in entry['queries']:
            key = regional_key(query)
            if key.startswith(REGIONS):
                targets.setdefault(key, {}).setdefault(entry['primaryPath'], set()).update(entry['relatedPaths'])
    # 県共通の相談内容だけを補う。市独自の事例・勉強会や既存の照合先は上書きしない。
    import free_rank
    for term in free_rank.schedule():
        subject = term.split(' ', 1)[1]
        key = regional_key(term)
        template = regional_key(PREFECTURE_KEY + ' ' + ('AI 導入支援' if subject == 'AI 相談' else subject))
        if key not in targets and template in targets:
            targets[key] = targets[template]
    return targets


def query_signals(history, origin, days, pages, allowed, references, entries, routes=None):
    """取得した掲載実績から、本文で答えが不足する検索語と地域の相談で未クリックの語を選ぶ。"""
    targets = regional_targets(entries)
    own = {(day, regional_key(query)) for day, query in manual_searches(references)}
    totals, clicked = {}, set()
    overall = reports(history, origin, days, 'overall')
    for day, report in reports(history, origin, days, 'queries').items():
        ranks = positions(overall.get(day, {}), origin)
        for path, rows in report['rows'].items():
            if path not in pages:
                continue
            for query, (views, clicks) in rows.items():
                key = regional_key(query)
                if not views or (day, key) in own or '補助金' in key or '助成金' in key:
                    continue
                if clicks and key in targets:
                    clicked.add(key)
                position = ranks.get((path, query))
                if not position:
                    continue
                # 未登録語は従来どおり別集計。表記が違っても同じ日は一度だけ数える。
                term = key if key in targets else query
                row = totals.setdefault((path, term), {'days': set(), 'views': 0, 'clicks': 0, 'weight': 0, 'query': query})
                row['days'].add(day)
                row['views'] += views
                row['clicks'] += clicks
                row['weight'] += views * position

    words = vocabulary(entries)
    regional, found, result = {}, {}, []
    for (path, term), total in totals.items():
        seen, views, clicks = len(total['days']), total['views'], total['clicks']
        position, query = total['weight'] / views, total['query']
        if seen < QUERY_DAYS or views < QUERY_VIEWS or not 1 <= position <= QUERY_POSITION:
            continue
        if term in targets:
            regional.setdefault(term, []).append((views, clicks, seen, position, query, path))
        elif path in allowed:
            text = normalized(f'{pages[path].get("title", "")} {pages[path].get("content", "")}')
            if lacks(query, text, words):
                found.setdefault(path, []).append((views, clicks, seen, position, query))

    by_page = {}
    for term, rows in regional.items():
        destinations = targets[term]
        # 主な案内先が複数あるときは自動で選ばず、照合記録だけに残す。
        primary = next(iter(destinations)) if len(destinations) == 1 else None
        eligible = [row for row in rows if row[-1] in allowed and row[-1] in destinations]
        if routes is not None:
            for views, clicks, seen, position, query, path in rows:
                role = ('要確認' if not primary else '主ページ' if path == primary
                        else '関連ページ' if path in destinations[primary] else '想定外')
                routes.append({'query': query, 'path': path, 'primary': primary, 'role': role,
                               'impressions': views, 'clicks': clicks, 'days': seen, 'position': round(position, 2)})
        if primary and eligible and term not in clicked:
            selected = max(eligible, key=lambda row: (row[-1] == primary, row[0], row[-1]))
            by_page.setdefault(selected[-1], []).append(selected)
    for path, rows in sorted(by_page.items(), key=lambda item: not any(
            regional_key(row[4]).startswith(FIRST) for row in item[1])):
        rows.sort(key=lambda row: (not regional_key(row[4]).startswith(FIRST), -row[0], row[4]))
        result.append(signal('regional', path, '地域の相談に関する検索で表示され、クリックがありません。対応範囲や事例を確認します。',
                             [f'「{query}」表示 {views:g}回・クリック 0回・{seen}日・平均順位 {position:.1f}' for views, _, seen, position, query, _ in rows[:3]],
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


def citation_signals(history, origin, day, allowed, entries):
    """直近のBing公式ページ別レポート。引用を検索表示やクリックに加算しない。"""
    from bing_webmaster import load_summary

    report = load_summary(history, origin)['ai_performance']
    if report.get('status') != 'observed' or report.get('source') != 'bing_ai_performance_csv':
        return []
    try:
        first, last = (date.fromisoformat(report[key]) for key in ('start', 'end'))
    except (KeyError, TypeError, ValueError):
        return []
    if not day - timedelta(days=WINDOW - 1) <= first <= last <= day:
        return []
    # 掲載先として確かめた正規URLと一致した行だけを利用し、外部URL・クエリや元CSVを渡さない。
    own = {origin.rstrip('/') + path: path for path in allowed}
    found = []
    for row in report.get('pages') or []:
        if not isinstance(row, dict) or not isinstance(row.get('label'), str):
            continue
        path, count = own.get(row['label']), row.get('citations')
        if path and type(count) is int and count > 0:
            evidence = [f'Bing AI Performance　{first}〜{last}　引用 {count}回']
            found.append({**signal('citation', path, 'AI回答の出典をたどった人が、本文で判断の条件を確認できるか点検します。',
                                   evidence, entries=entries), 'citations': count, 'impressions': None})
    return found


def set_aside(row):
    """結論は出ていないが、同じ候補だけで止まらないよう、見送りと同じく後ろへ回す記録。"""
    return row.get('status') == 'failed' or row.get('status') == 'pending' and any(
        row.get(key) for key in ('skip_objection', 'owner_change', 'page_missing')) or row.get('pending_reason') == OWNER_CONFIRMATION


def last_checked(history, root=ROOT):
    """ページごとの、最後に変更か見送りを決めた日。決着しなかった日も、確かめた日に数える。"""
    result = {}
    rows = [(row.get('path'), (row.get('recorded_at') or row.get('period_end') or '')[:10])
            for row in open_items.improvement_records(history).values() if row.get('status') in open_items.DONE or set_aside(row)]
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
    # 実測に基づく候補と通常の巡回先頭を守り、2番目だけを継続観測から選ぶ。
    from rank_review import for_rotation
    for review in for_rotation(history, day):
        target = review['path']
        if target not in waiting or checked.get(target, '') >= (day - timedelta(days=1)).isoformat():
            continue
        if waiting[0] != target:
            waiting.remove(target)
            waiting.insert(1, target)
        break
    else:
        review = None

    rows = [{**signal('rotation', path, '答える検索意図の多さと、最後に確認した日から選びました。', [f'最後の確認 {checked.get(path) or "記録なし"}'], entries=entries), 'order': order}
            for order, path in enumerate(waiting[:ROTATION])]
    if review:
        row = next(row for row in rows if row['path'] == review['path'])
        row['reason'] = '同じ検索語で2日続けて明石・東京の両方で上位3件に自社が見つかりませんでした。' + review['check']
        row['evidence'].append(f"Bright Data スマホ {day}「{review['term']}」{review['evidence']}")
        row['intents'] = intents_for(row['path'], [review['term']], entries)
        # 検索結果の本文・他社名は編集指示に入れず、複数地域での課題と照合先を渡す。
        related = [s['term'] for s in review['observations'] if s['repeat'] and s['term'] != review['term']]
        if related:
            row['evidence'].append('同じページで2日連続の確認対象 ' + '、'.join(related))
        row['reason'] += ' AIの回答元としても、最初の段落で質問に答え、具体例・適用条件・出典を本文で確認できるか見直します。'
        row['rank_review'] = True
    return rows


def refresh(history, origin, day, end, pages, allowed, references=(), root=ROOT):
    """1日分の候補を作って残す。end は検索の集計が確定した最終日、pages は公開中のページ、allowed は自動で直してよいページ。"""
    allowed = [path for path in allowed if path in pages]
    if not allowed:
        raise ValueError('公開中のページを確認できないため、候補を作れません')
    days, entries = usable_days(history, origin, end - timedelta(days=WINDOW - 1), end), clusters(root)
    routes = []
    found = [*query_signals(history, origin, days, pages, allowed, references, entries, routes), *page_signals(history, origin, days, allowed, entries)]
    found += citation_signals(history, origin, day, allowed, entries)
    found += rotation_signals(history, day, allowed, {row['path'] for row in found}, entries, root)
    read = settled_search(history, origin, end)
    result = {'date': day.isoformat(), 'end': end.isoformat(), 'from': days[0].isoformat() if days else None,
              'days': sum(bool(read(day)) for day in days), 'signals': found, 'regional_routes': routes}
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
    # 日次の選定後に手動で編集したページを、同じ巡回結果から再提案しない。
    report = latest(history, day)
    manual = read_json(ROOT / 'site/src/data/search-intents.json', {}).get('manualPageUpdates', [])
    edited = {entry['path'] for entry in manual if entry['date'] >= report.get('date', day.isoformat())}
    return [row for row in report.get('signals', []) if row.get('kind') != 'rotation' or row.get('path') not in edited]


def focus(source):
    """改善文を作るAIへ渡す分。検索語・集計値・根拠の内訳は含めない。"""
    aim = FOCUS[source['kind']]
    if source.get('rank_review') and source['kind'] == 'rotation':
        from rank_review import CHECKS
        aim = CHECKS.get(source['path'], aim)
    return {'aim': aim, 'intents': source.get('intents', [])}


def comparison_days(history, origin, changed, read, exclude=()):
    def period(first, last):
        return [reports for day in usable_days(history, origin, first, last)
                if day not in exclude and (reports := read(day))]

    return (period(changed - timedelta(days=WINDOW), changed - timedelta(days=1)),
            period(changed + timedelta(days=1), changed + timedelta(days=WINDOW)))


def totals(path, days):
    found = [reports['overall']['rows'].get(path, (0, 0)) for reports in days]
    return sum(row[0] for row in found), sum(row[1] for row in found), len(found)


def change_day(verified_at, zone=PACIFIC):
    # 時刻のない手動変更は、記載日をそのまま使う。
    if len(verified_at) == 10:
        return date.fromisoformat(verified_at)
    return datetime.fromisoformat(verified_at).astimezone(zone).date()


def evaluation_date(verified_at):
    # 確定は太平洋時間の3日後。日本の朝の収集では翌日になる。
    return (change_day(verified_at) + timedelta(days=WINDOW + SETTLING_DAYS + 1)).isoformat()


def compare(history, origin, path, verified_at, end, *, periods=None):
    """公開を確かめた日の前後28日を、同じページの検索の表示とクリックで比べる。28日後までの集計が確定する前は None。"""
    changed = change_day(verified_at)
    last = changed + timedelta(days=WINDOW)
    if end < last:
        return None
    if periods is None:
        periods = comparison_days(history, origin, changed, settled_search(history, origin, end))
    before, after = (totals(path, days) for days in periods)
    result = {'observation_end': last.isoformat(), 'views': after[0] if after[2] else None, 'baseline_views': before[0] if before[2] else None,
              'baseline_days': before[2], 'observed_days': after[2]}
    if min(before[2], after[2]) < EFFECT_DAYS or min(before[0], after[0]) < EFFECT_VIEWS:
        def sample(values):
            return f'{values[2]}日・{values[0]:g}表示' if values[2] else '未確認'
        return {**result, 'status': UNMEASURABLE, 'reason': f'比べられる記録が足りません（変更前 {sample(before)}、変更後 {sample(after)}。'
                                                            f'どちらも{EFFECT_DAYS}日以上・{EFFECT_VIEWS}表示以上が必要）。'}
    rates = before[1] / before[0], after[1] / after[0]
    return {**result, 'baseline_rate': rates[0], 'observed_rate': rates[1], 'difference': rates[1] - rates[0]}
