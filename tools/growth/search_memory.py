"""既存の非公開原本から、次の判断で使える観測と再確認項目だけを再構成する。"""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from hashlib import sha256
import json
import re

from knowledge import daily_report, settled_search
from measurement_policy import search_comparison_start
from monitor_common import JST
import search_rounds as rounds
import search_agreement
from daily_top_pages import company

# 保存記録の照合用。新しい検索を実行するための予定表は作らない。
ARCHIVE_WEB_IDS = rounds.IMPROVEMENT_WEB_IDS | rounds.REFERENCE_WEB_IDS | frozenset(f'S{i:03}' for i in range(147, 182))
ARCHIVE_QUESTION_IDS = rounds.BUYER_QUESTION_IDS | {
    qid for cluster in rounds.PRIORITY_INTENTS for qid in cluster['focus']['ai']
} | {'Q101', 'Q106', 'Q109', 'Q305', 'Q309', *(f'Q{i}' for i in range(289, 301))}


# 原本を削除する期間ではなく、次の判断に持ち込む日数。
WINDOW = 7
MIN_VIEWS = 100
LABELS = {'web': '通常検索', 'ai': 'AIの出典', 'overall': '検索全体', 'generativeAi': '生成AI面'}
STATES = {'other': '自社の別ページのみ・導線を確認', 'outside': '取得範囲に自社なし・検索意図を確認',
          'listed': '対象ページを確認', 'absent': '今回の範囲で未確認', 'changed': '結果が不一致',
          'unknown': '欠測・条件を再確認', 'single': '別日に再確認', 'waiting': '更新後の再計測待ち'}


def revision_dates(changes):
    """別の掲載内容の結果を引き継がない。反映日当日は比較期間に入れない。"""
    dates = {}
    for change in changes:
        release = change.get('publication') or {}
        if change.get('status') != 'updated' or release.get('state') == 'withdrawn':
            continue
        path = change.get('path')
        if path and release.get('state') == 'waiting':
            dates[path] = '9999-12-31'
            continue
        point = release.get('verified_at') or change.get('period_end')
        if path and point:
            try:
                stamp = datetime.fromisoformat(str(point))
            except ValueError:
                dates[path] = '9999-12-31'
                continue
            if stamp.tzinfo:
                stamp = stamp.astimezone(JST)
            dates[path] = max(dates.get(path, ''), stamp.date().isoformat())
    return dates


def web_placement(row):
    """対象URL、別の自社URL、自社を見つけられない場合を区別する。"""
    if row.get('target_hit') is True and row.get('hit') is not False:
        return 'target'
    if row.get('target_hit') is False and type(row.get('hit')) is bool:
        return 'other' if row['hit'] else 'outside'
    return None


def top_hosts(row):
    """先頭3件の比較。ページ不明のサイト名だけの記録は本文比較に使わない。"""
    sources = row.get('web_sources') or []
    if len(sources) < 3:
        return None
    return {company(item['url']) for item in sources[:3]
            if item.get('official') is False and item.get('page_confirmed') is not False and rounds.web_address(item.get('url'))}


def condition_id(condition):
    return sha256(json.dumps(condition, ensure_ascii=False).encode()).hexdigest()


def confirmed_web(memory):
    return {(row['provider'], row['id'], row['path']): row for row in memory.get('active', [])
            if row['scope'] == 'web' and row.get('placement')}


def follow_up(checks, baseline, path, published_on):
    """本番で反映を確認した翌日以降。同じ掲載先が別の2日で揃った時点で返す。"""
    if not baseline.get('observations') or not (condition := (baseline.get('web_check') or {}).get('condition')):
        return None
    provider = baseline['observations'][-1].get('provider')
    record = checks.get((provider, baseline.get('question_id'), path))
    if not record or record['condition'] != condition or min(record['dates']) <= published_on:
        return None
    return {'provider': provider, 'question_id': record['id'], 'target_cited': record['placement'] == 'target',
            'official_hit': record['placement'] != 'outside'}


def search_results(rows, day, changes, *, missing=()):
    """媒体・質問・照合先ごとに現行条件の直近2日を照合。原文や外部の回答は保存しない。"""
    groups = defaultdict(lambda: defaultdict(set))
    # より新しい予定の欠測も、過去の観測を採用しない理由になる。
    last_missing = {}
    for source, code, when in missing:
        last_missing[source, code] = max(last_missing.get((source, code), ''), when)
    earliest = (day - timedelta(days=WINDOW - 1)).isoformat()
    last_target = {}
    hosts = {}
    update_day = defaultdict(set)
    for row in rows:
        kind, source, code, path = (row[k] for k in ('kind', 'provider', 'id', 'path'))
        if kind not in ('web', 'ai') or not earliest <= row['date'] <= day.isoformat() or not re.fullmatch('/(?:[a-z0-9_-]+/)*', path):
            continue
        if code not in (ARCHIVE_QUESTION_IDS if kind == 'ai' else ARCHIVE_WEB_IDS):
            continue
        if source not in (rounds.BROWSER_PROVIDERS if kind == 'ai' else rounds.WEB_DIRECT_PROVIDERS):
            continue
        # 同じ質問の照合先が変わった時点で、旧URLの観測は過去の資料に戻す。
        key = (kind, source, code, path)
        stamp = (row['date'], int(row['slot']))
        identity = (kind, source, code)
        if identity not in last_target or stamp > last_target[identity][0]:
            last_target[identity] = (stamp, {path})
        elif stamp == last_target[identity][0]:
            last_target[identity][1].add(path)
        evals = groups[key][row['date']]
        if row['date'] <= changes.get(path, ''):
            if kind == 'web' and row['date'] == changes[path] and rounds.comparable(row, day) and rounds.observation_condition(row):
                update_day[key, row['date']].add(web_placement(row))
            continue
        quality = row.get('quality') or {}
        hit = row.get('target_hit')
        condition = rounds.observation_condition(row)
        if (not rounds.comparable(row, day) or not condition or not condition[0] or type(hit) is not bool
                or (kind == 'ai' and (quality.get('coverage') != 'complete' or quality.get('confounded')
                                       or (not hit and quality.get('citation') is None)))):
            evals.add(None)
            continue
        version = condition_id(condition)
        placement = web_placement(row) if kind == 'web' else None
        evals.add((version, hit, placement))
        if kind == 'web':
            # 同日に複数回ある場合は全回に現れた掲載先だけを残す。
            daily = key, row['date']
            seen = top_hosts(row)
            if daily in hosts:
                seen = hosts[daily] & seen if hosts[daily] is not None and seen is not None else None
            hosts[daily] = seen

    current, review = [], []
    for (kind, source, code, path), dates in sorted(groups.items()):
        if last_target[kind, source, code][1] != {path}:
            continue
        last = sorted(dates, reverse=True)[:2]
        observations = [dates[d] for d in last]
        record = {'scope': kind, 'provider': source, 'id': code, 'path': path, 'dates': last}
        if last_missing.get((source, code), '') >= last[-1] or any(None in evidence for evidence in observations):
            state = 'unknown'
        elif not all(observations):
            state = 'waiting'
        elif any(len(values) != 1 for values in observations):
            state = 'changed'
        elif len(last) < 2:
            state = 'single'
        elif observations[0] != observations[1]:
            state = 'changed'
        else:
            version, hit, placement = next(iter(observations[0]))
            record['condition'] = version
            state = 'listed' if hit else 'absent'
        if kind == 'web' and state in ('listed', 'absent', 'single', 'changed') and all(len(items) == 1 for items in observations):
            latest = next(iter(observations[0]))
            if latest[2]:
                record['placement'] = latest[2]
            if len(last) == 2:
                prior = next(iter(observations[1]))
                if latest[0] == prior[0]:
                    if latest[2] and prior[2] and latest[2] != prior[2]:
                        record['previous_placement'] = prior[2]
                    key = (kind, source, code, path)
                    first, second = (hosts[key, d] for d in last)
                    if first is not None and second is not None:
                        record['shared_hosts'] = len(first & second)
        if (kind == 'web' and state == 'unknown' and last_missing.get((source, code), '') < last[0]
                and len(observations[0]) == 1 and None not in observations[0]):
            # 前回の欠測があっても最新の事実は示す。比較・改善には使わない。
            _, _, placement = next(iter(observations[0]))
            if placement:
                record['placement'] = placement
        if kind == 'web' and not observations[0] and last_missing.get((source, code), '') < last[0]:
            observed = update_day.get(((kind, source, code, path), last[0]), set())
            if len(observed) == 1 and None not in observed:
                record['placement'] = next(iter(observed))
                state = 'waiting'
        record['state'] = state
        (current if state in ('listed', 'absent') else review).append(record)
    return current, review


def search_metrics(history, end, origin, changes):
    """Googleのページ別実績。生成AI面は全体に内包されるため、合算しない。"""
    read = settled_search(history, origin, end)
    result, unavailable = [], []
    for scope in ('overall', 'generativeAi'):
        weeks = [defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])]
        for offset in range(WINDOW * 2):
            if not (reports := read(end - timedelta(days=offset))):
                unavailable.append(scope)
                break
            for path, (views, clicks) in reports[scope]['rows'].items():
                if not re.fullmatch('/(?:[a-z0-9_-]+/)*', path):
                    continue
                if not 0 <= clicks <= views:
                    unavailable.append(scope)
                    break
                total = weeks[offset // WINDOW][path]
                total[0] += views
                total[1] += clicks
            if scope in unavailable:
                break
        if scope in unavailable:
            continue
        recent, earlier = weeks
        for path in sorted(recent.keys() & earlier.keys()):
            if (min(recent[path][0], earlier[path][0]) < MIN_VIEWS
                    or changes.get(path, '') >= (end - timedelta(days=2 * WINDOW - 1)).isoformat()):
                continue
            result.append({'scope': scope, 'path': path, 'previous': earlier[path], 'current': recent[path]})
    return result, unavailable


def collect(history, origin, day, end, root, changes):
    """生成するたびに原本を読み直す。過去の集計を観測へ戻さない。"""
    from search_rounds import observations
    edits = revision_dates(changes)
    catalog = root / 'site/src/data/search-intents.json'
    if catalog.is_file():
        manual = json.loads(catalog.read_text(encoding='utf-8')).get('manualPageUpdates', [])
        for entry in manual:
            path, when = entry['path'], entry['date']
            if when <= day.isoformat():
                edits[path] = max(edits.get(path, ''), when)
    plans = list(rounds.round_records(history, origin, day, days=WINDOW))
    try:
        rows = list(observations(history, origin, day, root, days=WINDOW, include_partial=True)) if plans else []
    except (OSError, KeyError, ValueError, TypeError):
        # カタログ破損時は比較に進まず、他の集計は継続する。
        rows = []

    # 実測のある直近の日に、一部の掲載先が取れなかった場合も、過去を現役に繰り上げない。
    received = {(row['date'], row['slot'], row['provider'], row['id']) for row in rows}
    missing = set()
    for _, run in plans:
        ai = {name: run.get('provider_questions', {}).get(name, run.get('questions', []))
              for name in run.get('providers', [])}
        for provider, ids in {**ai, **run.get('web_provider_queries', {})}.items():
            for code in ids:
                if provider not in (*rounds.BROWSER_PROVIDERS, *rounds.WEB_DIRECT_PROVIDERS):
                    continue
                if code not in (ARCHIVE_QUESTION_IDS | ARCHIVE_WEB_IDS):
                    continue
                if (run['date'], run['slot'], provider, code) not in received:
                    missing.add((provider, code, run['date']))
    active, review = search_results(rows, day, edits, missing=missing)
    comparison_start = search_comparison_start(history, origin)
    first_day = end - timedelta(days=2 * WINDOW - 1)
    if 0 <= (day - end).days <= WINDOW and (not comparison_start or first_day >= comparison_start):
        metrics, gaps = search_metrics(history, end, origin, edits)
    else:
        metrics, gaps = [], ['overall', 'generativeAi']
    agreement = search_agreement.summarize(history, rows, origin, day, WINDOW)
    return {**({'api_comparison': agreement} if agreement is not None else {}),
            'as_of': day.isoformat(), 'search_end': end.isoformat(), 'days': WINDOW, 'min_impressions': MIN_VIEWS,
            'active': active, 'review': review,
            'metrics': metrics, 'missing_periods': gaps, 'missing_days': len(missing),
            'missing_by_scope': dict(Counter('web' if provider in rounds.WEB_DIRECT_PROVIDERS else 'ai'
                                             for provider, _, _ in missing))}


def coverage(history, origin, day, index):
    """サイトマップ上の全ページを基準とし、未観測URLにも行を設ける。"""
    from search_visibility import confirmed_public_urls
    if not index.get('public_ready') or index.get('date') != day.isoformat():
        return []
    urls = confirmed_public_urls(index.get('public_checks', []), origin)
    observed, complete = set(), 0
    for offset in range(1, WINDOW + 1):
        try:
            ga = daily_report(history, day - timedelta(days=offset), origin, 'ga4')
        except (OSError, ValueError, TypeError, KeyError):
            continue
        complete += 1
        for (path,), values in ga.get('pages', []):
            if values[0] > 0:
                observed.add(path.rstrip('/') + '/')
    registered = index.get('ready_since', {})
    return [{'path': url[len(origin):], 'indexed': url in registered,
             'ga4': 'observed' if url[len(origin):] in observed else 'unseen' if complete == WINDOW else 'incomplete'}
            for url in sorted(urls)]


def previous_changes(history, path, *, checks=(), rules=()):
    """判断に戻すのは既知の検査名と比較の向きだけ。原稿・評価者の自由記述・実数を渡さない。"""
    result = []
    for item in history:
        state = item.get('status')
        if item.get('path') != path or state not in ('updated', 'skipped', 'rejected'):
            continue
        row = {'path': path, 'status': state, 'period_end': item.get('period_end')}
        if state == 'rejected':
            failed = [name for name in checks if (item.get('checks') or {}).get(name) is False]
            criteria = item.get('feedback_checks') or {}
            failed_rules = [rule['id'] for rule in rules if (criteria.get(rule['id']) or {}).get('passed') is False]
            if failed:
                row['failed_checks'] = failed
            if failed_rules:
                row['failed_rules'] = failed_rules
        effect = item.get('effect') or item.get('subsequent_observation') or {}
        difference = effect.get('difference')
        if (state == 'updated' and effect.get('path') == path and effect.get('scope') and effect.get('scope') != 'ga4'
                and not effect.get('reference') and (item.get('effect') or not effect.get('overlapping_updates'))
                and type(difference) in (int, float) and -1 <= difference <= 1):
            row['search_ctr'] = '低下' if difference < 0 else '上昇' if difference > 0 else '同率'
        result.append(row)
        if len(result) == 12:
            break
    return result


def for_page(memory, path):
    """改善担当に渡す固定の確認区分。外部の文・リンク・数値を原稿に混ぜない。"""
    found = {(row['scope'], row['placement'] if row.get('placement') in ('other', 'outside') else row['state'])
             for row in memory['active'] if row['path'] == path}
    return [f'{LABELS[kind]}・{STATES[state]}' for kind, state in sorted(found)]


def report(memory):
    lines = ['## SEO・AI検索で次に使う観測', '',
             f"観測基準 {memory['as_of']} ／ 集計最終日 {memory['search_end']}",
             f"比較可能 {len(memory['active'])}件、再確認 {len(memory['review'])}件、ページ別の期間比較 {len(memory['metrics'])}件。",
             '直近7日内に別の2日で対象URLの結果がそろった記録のみ。順位・施策効果の判定や公開文章の根拠には使いません。', '']
    if pages := memory.get('pages'):
        lines.append(f"公開 {len(pages)}ページ。検索登録を確認 {sum(p['indexed'] for p in pages)}件、"
                     f"直前7日でGA4閲覧行あり {sum(p['ga4'] == 'observed' for p in pages)}件。")
        for page in pages:
            if not page['indexed'] or page['ga4'] != 'observed':
                registration = '検索登録済み' if page['indexed'] else '検索登録を再確認'
                ga = {'observed': '閲覧あり', 'unseen': '閲覧行なし', 'incomplete': '集計不足'}[page['ga4']]
                lines.append(f"- {page['path']}　{registration} ／ GA4 {ga}")
        lines.append('閲覧行がないときはアクセスの有無とタグの動作を個別に確認します。')
    if memory.get('missing_days'):
        lines.append(f"未取得や確認待ちを含む媒体・質問・日の組み合わせ  {memory['missing_days']}件。")
    for sample in memory.get('api_comparison', []):
        lines.append(f"- 検索API比較 {sample['profile']} / {sample['provider']}　比較 {sample.get('paired',0)}件、"
                     f"画面のみ自社あり {sample.get('google_only',0)}件、APIのみ {sample.get('api_only',0)}件。定点成績には含めません。")
    for row in memory['active']:
        lines.append(f"- {row['path']}　{LABELS[row['scope']]} / {row['provider']} / {row['id']}　"
                     f"{STATES.get(row.get('placement'), STATES[row['state']])}（{'・'.join(row['dates'])}）")
    if not memory['metrics'] and not memory['missing_periods']:
        lines.append(f"前後各{WINDOW}日でそれぞれ{MIN_VIEWS}回以上表示され、期間中に更新のないページは0件です。")
    for row in memory['metrics']:
        lines.append(f"- {row['path']}　{LABELS[row['scope']]}　表示・クリック 前週 {row['previous']} → 直近 {row['current']}")
    if memory['missing_periods']:
        lines.append('期間比較の保留（未取得・制限・不正）　' + '、'.join(LABELS[k] for k in memory['missing_periods']))
    for state, n in Counter(row['state'] for row in memory['review']).items():
        lines.append(f"- {STATES[state]}　{n}件")
    return [*lines, '']
