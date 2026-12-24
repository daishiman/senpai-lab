"""サブスクリプションで企業の相談意図を定点観測し、原記録を保存する。"""
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory, mkdtemp
from urllib.parse import urlsplit

from aio_observations import questions, QUESTION_ROUTES, BUYER_QUESTION_IDS, reusable, free_name, answer_urls, official
from aio_quality import evaluate, question_profile, unresolved_link, summarize_quality, numbered_candidate_rank
from aio_quality_review import apply_recorded_review
import brand_service_review
import connection_state
import daily_top_pages
import ranking_pages
import round_reports
from aio_competitor import summarize_competitors, web_quality, competitor_findings_for, review_queue
from knowledge import ROOT, save
from monitor_common import PRIVATE, JST, write_json
from ai_review import included_allowance, subscription_env
from operating_schedule import (SEARCH_HOURS, DAILY_HOUR, TOKYO_SEARCH_START, search_hours, search_rotation_index,
                                web_rotation_index, google_conditions)

sys.path.insert(0, str(ROOT / 'tools/aio'))
from aio調査 import SEARCH_MODELS, observe, provider_command


def web_catalog(root=ROOT):
    with (root / 'tools/aio/senpai-lab-検索語.csv').open(newline='', encoding='utf-8-sig') as stream:
        rows = list(csv.DictReader(stream))
    catalog = {row['検索ID']: row for row in rows}
    if len(catalog) != len(rows) or not rows:
        raise ValueError('Web検索IDは一意にしてください')
    return catalog


def ranking_goals(root=ROOT):
    """本人指定の最上位目標を、既存の観測IDと原検索語で識別する。"""
    data = json.loads((root / 'site/src/data/search-intents.json').read_text(encoding='utf-8'))
    goals = data['rankingGoals']
    focused = {identifier for cluster in data['clusters'] for identifier in cluster.get('focus', {}).get('web', {})}
    catalog = web_catalog(root)
    identifiers = goals['web']
    secondary = goals.get('secondaryWeb', [])
    if (not isinstance(secondary, list) or not isinstance(identifiers, list) or not identifiers or len(set(identifiers)) != len(identifiers)
            or len(set([*identifiers, *secondary])) != len(identifiers) + len(secondary)
            or any(identifier not in catalog or identifier not in focused for identifier in [*identifiers, *secondary])
            or type(goals['stableDays']) is not int or goals['stableDays'] < 1):
        raise ValueError('検索順位目標の設定を確認してください')
    business = data['businessWeb']
    business_fixed = business['fixed']
    pairs = business['rotationPairs']
    pairs_per_round = business['pairsPerRound']
    if not isinstance(business_fixed, list) or not business_fixed or not pairs or any(
            not isinstance(pair, list) or len(pair) != 2 for pair in pairs) or type(pairs_per_round) is not int or not 1 <= pairs_per_round <= len(pairs):
        raise ValueError('企業向け検索語の固定・巡回設定を確認してください')
    business_ids = [*business_fixed, *(identifier for pair in pairs for identifier in pair)]
    if len(set(business_ids)) != len(business_ids) or any(identifier not in focused for identifier in business_ids):
        raise ValueError('企業向け検索語の重複・検索意図を確認してください')
    for akashi, hyogo in pairs:
        if (not catalog[akashi]['検索語'].startswith('明石 ') or not catalog[hyogo]['検索語'].startswith('兵庫 ') or
                catalog[akashi]['検索語'].split(' ', 1)[1] != catalog[hyogo]['検索語'].split(' ', 1)[1]):
            raise ValueError(f'企業向けの明石・兵庫の検索語が対応していません: {akashi}, {hyogo}')
    business_only = {identifier for cluster in data['clusters']
                     for identifier, frequency in cluster.get('focus', {}).get('web', {}).items() if frequency == 'business'}
    if not business_only <= set(business_ids):
        raise ValueError('企業向け検索語が観測計画に含まれていません')
    evaluation = list(dict.fromkeys([*secondary, *business_ids]))
    return {'web': [{'id': identifier, 'query': catalog[identifier]['検索語']} for identifier in identifiers],
            'secondaryWeb': secondary, 'evaluationWeb': [identifier for identifier in evaluation if identifier not in identifiers],
            'businessWeb': {'startOn': date.fromisoformat(business['startOn']), 'fixed': business_fixed,
                            'rotationPairs': pairs, 'pairsPerRound': pairs_per_round, 'only': business_only},
            'startOn': date.fromisoformat(goals['startOn']), 'stableDays': goals['stableDays']}


def priority_intents(root=ROOT):
    """公開する検索意図と観測IDを照合し、編集・観測で共通の優先方針を使う。"""
    data = json.loads((root / 'site/src/data/search-intents.json').read_text(encoding='utf-8'))
    web, ai = web_catalog(root), questions(root)
    cluster_ids = [cluster['id'] for cluster in data['clusters']]
    if data.get('version') != 1 or len(set(cluster_ids)) != len(cluster_ids):
        raise ValueError('検索意図の版とクラスタIDを確認してください')
    clusters = [cluster for cluster in data['clusters'] if 'focus' in cluster]
    seen = {'web': set(), 'ai': set()}
    fixed = {'web': 0, 'ai': 0}
    for cluster in clusters:
        focus = cluster['focus']
        paths = {cluster['primaryPath'], *cluster['relatedPaths']}
        if not focus['goal'].strip() or focus['purpose'] not in ('consultation', 'recognition'):
            raise ValueError(f"重点検索意図の目的を確認してください: {cluster['id']}")
        for kind, catalog in [('web', web), ('ai', ai)]:
            for identifier, frequency in focus[kind].items():
                allowed = ('fixed', 'rotation', 'business') if kind == 'web' else ('fixed', 'rotation')
                if identifier not in catalog or identifier in seen[kind] or frequency not in allowed:
                    raise ValueError(f'重点観測ID・頻度を確認してください: {identifier}')
                row = catalog[identifier]
                target = row['照合先'] if kind == 'web' else QUESTION_ROUTES.get(identifier)
                if target not in paths or (kind == 'web' and row['検索語'] not in cluster['queries']):
                    raise ValueError(f'重点観測と検索意図の対応がありません: {identifier}')
                if kind == 'ai' and (identifier in BUYER_QUESTION_IDS) != (focus['purpose'] == 'consultation'):
                    raise ValueError(f'AI質問の相談・認知区分を確認してください: {identifier}')
                seen[kind].add(identifier)
                fixed[kind] += frequency == 'fixed'
    if fixed != {'web': 10, 'ai': 6}:
        raise ValueError('固定観測はWeb検索10語・AI質問6問にしてください')
    return clusters


PRIORITY_INTENTS = priority_intents()
FOCUS_BY_ID = {identifier: cluster['id'] for cluster in PRIORITY_INTENTS for kind in ('web', 'ai') for identifier in cluster['focus'][kind]}
FOCUS_ORDER = {cluster['id']: index for index, cluster in enumerate(PRIORITY_INTENTS)}
HOURS = SEARCH_HOURS
QUESTION_FIXED = tuple(identifier for cluster in PRIORITY_INTENTS for identifier, frequency in cluster['focus']['ai'].items() if frequency == 'fixed')
WEB_FIXED = tuple(identifier for cluster in PRIORITY_INTENTS for identifier, frequency in cluster['focus']['web'].items() if frequency == 'fixed')
RANKING_GOALS = ranking_goals()
RANKING_WEB_IDS = tuple(row['id'] for row in RANKING_GOALS['web'])
SECONDARY_WEB_IDS = tuple(RANKING_GOALS['secondaryWeb'])
BUSINESS_WEB = RANKING_GOALS['businessWeb']
RANKING_QUESTION_IDS = frozenset(web_catalog()[identifier]['対応AI質問ID'] for identifier in RANKING_WEB_IDS)
FOCUSED_WEB_IDS = frozenset(identifier for cluster in PRIORITY_INTENTS for identifier in cluster['focus']['web'])
FOCUSED_QUESTION_IDS = frozenset(identifier for cluster in PRIORITY_INTENTS for identifier in cluster['focus']['ai'])
REFERENCE_WEB_IDS = (frozenset({'S137', 'S138', 'S141', 'S142', 'S143', 'S144', 'S146'}) - FOCUSED_WEB_IDS) | frozenset(
    identifier for cluster in PRIORITY_INTENTS if cluster['focus']['purpose'] == 'recognition' for identifier in cluster['focus']['web'])
BUYER_WEB_IDS = (frozenset(f'S{i:03}' for i in range(99, 137)) | {'S041', 'S139', 'S140', 'S145'} |
                 frozenset(f'S{i:03}' for i in range(182, 192)) | FOCUSED_WEB_IDS) - REFERENCE_WEB_IDS
TOPIC_QUESTION_IDS = frozenset(f'Q{i}' for i in range(289, 301))
QUALITY_QUESTION_IDS = ('Q101', 'Q106', 'Q109', 'Q309')
QUALITY_START = date(2026, 12, 21)
TOPIC_WEB_IDS = frozenset(f'S{i:03}' for i in range(147, 182))
REGIONAL_WEB_IDS = BUYER_WEB_IDS | REFERENCE_WEB_IDS
MONITORED_WEB_IDS = REGIONAL_WEB_IDS | TOPIC_WEB_IDS
REGIONAL_QUESTION_IDS = BUYER_QUESTION_IDS | FOCUSED_QUESTION_IDS
MONITORED_QUESTION_IDS = REGIONAL_QUESTION_IDS | TOPIC_QUESTION_IDS | set(QUALITY_QUESTION_IDS)
PLAN_VERSION = 'akashi-hyogo-case-focus-20261221'
QUALITY_PLAN_VERSION = PLAN_VERSION + '-aio-quality'
DAILY_PLAN_VERSION = QUALITY_PLAN_VERSION + '-daily'
BRAND_DAILY_START = date(2026, 12, 22)
BRAND_DAILY_PLAN_VERSION = DAILY_PLAN_VERSION + '-brand-service'
CLI_PROVIDERS = ('claude', 'codex', 'grok', 'gemini')
BROWSER_PROVIDERS = ('chatgpt-web', 'gemini-web', 'claude-web', 'grok-web', 'google-ai-mode', 'copilot-web')
WEB_DIRECT_PROVIDERS = ('google-local', 'google', 'bing')
WEB_CAPTURE_PROVIDERS = (*WEB_DIRECT_PROVIDERS, 'web')
BING_FIXED = ('S135', 'S136', 'S203')
COPILOT_FIXED = ('Q265', 'Q267', 'Q308')
CLI_FALLBACK = {'chatgpt-web': 'codex', 'gemini-web': 'gemini', 'claude-web': 'claude', 'grok-web': 'grok'}
PROVIDERS = BROWSER_PROVIDERS + CLI_PROVIDERS
CONFIG = 'search-cycle.json'


def focus_for(identifier):
    return next((cluster for cluster in PRIORITY_INTENTS if cluster['id'] == FOCUS_BY_ID.get(identifier)), None)


def focus_rank(identifier):
    return FOCUS_ORDER.get(FOCUS_BY_ID.get(identifier), len(FOCUS_ORDER))


def editorial_intents():
    """週次編集と観測で共通の検索意図・質問・入口を利用する。"""
    catalog = questions()
    return [
        {'id': cluster['id'], 'intent': cluster['intent'], 'goal': cluster['focus']['goal'],
         'queries': cluster['queries'], 'entry': cluster['primaryPath'], 'related': cluster['relatedPaths'],
         'questions': [catalog[identifier]['質問'] for identifier in cluster['focus']['ai']],
         'next_action': cluster['nextAction']}
        for cluster in PRIORITY_INTENTS
    ]


def read(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, UnicodeError, ValueError):
        return default


def settings(private=PRIVATE):
    data = read(private / CONFIG, {})
    return data if isinstance(data, dict) else {}


def rotation_offset(size, count, day, hour, web):
    index = web_rotation_index(day, hour, -(-size // count)) if web else search_rotation_index(day, hour)
    return index * count


def selected(rows, fixed, count, day, hour, web=False):
    remaining = sorted(set(rows) - set(fixed))
    offset = rotation_offset(len(remaining), count, day, hour, web)
    return [*fixed, *[remaining[(offset + i) % len(remaining)] for i in range(min(count, len(remaining)))]]


def region_rotation(root):
    """神戸・兵庫県を毎回観測する入れ替え対象。設定と実際の観測IDを照合する。"""
    data = json.loads((root / 'site/src/data/search-intents.json').read_text(encoding='utf-8'))['regionalRotation']
    if set(data) != {'神戸', '兵庫県'}:
        raise ValueError('神戸と兵庫県の観測対象を設定してください')
    for kind, catalog, text, focused, fixed in (
            ('ai', questions(root), '質問', FOCUSED_QUESTION_IDS, QUESTION_FIXED),
            ('web', web_catalog(root), '検索語', FOCUSED_WEB_IDS, WEB_FIXED)):
        for region, rotation in data.items():
            ids = rotation[kind]
            prefix = '兵庫' if region == '兵庫県' else region
            if not ids or len(set(ids)) != len(ids) or any(identifier not in focused or identifier in fixed or
                    not catalog[identifier][text].startswith(prefix) for identifier in ids):
                raise ValueError(f'{region}の重点検索IDを確認してください')
    return data


def regional_selection(rows, fixed, rotations, day, hour, web=False):
    """明石・兵庫県の固定観測を優先し、神戸・兵庫を各1件、他の地域・意図を1件巡回する。"""
    dedicated = {identifier for group in rotations for identifier in group}
    remaining = set(rows) - set(fixed) - dedicated
    return [*fixed, *[selected(group, (), 1, day, hour, web)[0] for group in rotations],
            *selected(remaining, (), 1, day, hour, web)]


def topic_selection(qrows, day, hour):
    """従来の情報収集枠を利用し、指名・同条件比較は連続観測して傾向を確かめる。"""
    if day < QUALITY_START:
        return selected(set(qrows) & TOPIC_QUESTION_IDS, (), 1, day, hour)
    rotation = [*sorted(set(qrows) & TOPIC_QUESTION_IDS),
                *(identifier for identifier in QUALITY_QUESTION_IDS if identifier in qrows for _ in range(2))]
    return [rotation[search_rotation_index(day, hour) % len(rotation)]] if rotation else []


def fixed_web_for(day):
    ids = set(WEB_FIXED) | (set(RANKING_WEB_IDS) | set(SECONDARY_WEB_IDS) if day >= RANKING_GOALS['startOn'] else set())
    if day >= BUSINESS_WEB['startOn']:
        ids.update(BUSINESS_WEB['fixed'])
    return ids


def bing_fixed_for(day):
    return (*BING_FIXED, *BUSINESS_WEB['fixed']) if day >= BUSINESS_WEB['startOn'] else BING_FIXED


def plan(root, day, hour):
    qrows, wrows = questions(root), web_catalog(root)
    regional = region_rotation(root)
    # 明石の定点を維持し、兵庫県の業務効率化・導入支援を固定して地域別の重点質問を比較する。
    ai = regional_selection(set(qrows) & REGIONAL_QUESTION_IDS, QUESTION_FIXED,
            [group['ai'] for group in regional.values()], day, hour) + topic_selection(qrows, day, hour)
    if day >= BRAND_DAILY_START and hour == DAILY_HOUR and brand_service_review.QUESTION_ID not in ai:
        ai.append(brand_service_review.QUESTION_ID)
    web = regional_selection((set(wrows) & REGIONAL_WEB_IDS) - BUSINESS_WEB['only'], WEB_FIXED,
            [group['web'] for group in regional.values()], day, hour, web=True) + selected(set(wrows) & TOPIC_WEB_IDS, (), 1, day, hour, web=True)
    if day >= RANKING_GOALS['startOn']:
        # 最重点語を先に観測し、既存の固定・地域巡回も維持する。
        web = list(dict.fromkeys([*RANKING_WEB_IDS, *web, *SECONDARY_WEB_IDS]))
    if day >= BUSINESS_WEB['startOn']:
        # 固定の自動化2語に加え、同じ業務目的の明石・兵庫の語を毎回指定数確認する。
        pairs = BUSINESS_WEB['rotationPairs']
        count = BUSINESS_WEB['pairsPerRound']
        offset = rotation_offset(len(pairs), count, day, hour, web=True)
        rotated = [identifier for step in range(count) for identifier in pairs[(offset + step) % len(pairs)]]
        web = list(dict.fromkeys([*web, *BUSINESS_WEB['fixed'], *rotated]))
    return ai, web


def slot(now):
    return max((hour for hour in HOURS if hour <= now.hour), default=None)


def plan_version_for(day):
    # 2026-12-25に条件を回ごとに分けた際は版を変えない。語ごとの観測条件は同じで、前後の結果をそのまま比べられる。
    reduced = len(search_hours(day)) == 1
    if day >= BRAND_DAILY_START:
        version = BRAND_DAILY_PLAN_VERSION if reduced else QUALITY_PLAN_VERSION + '-brand-service'
    elif day < QUALITY_START:
        version = PLAN_VERSION
    else:
        version = DAILY_PLAN_VERSION if reduced else QUALITY_PLAN_VERSION
    if day >= RANKING_GOALS['startOn']:
        version += '-ranking-goals-efficiency'
    if day >= BUSINESS_WEB['startOn']:
        version += f'-regional-business-web-{BUSINESS_WEB["pairsPerRound"]}'
    return version + '-dual-location-tokyo-device' if day >= TOKYO_SEARCH_START else version


def access_limited(reason, provider=None):
    """本人の操作か設定変更がなければ、同じ回に繰り返しても解消しない理由か。分類はconnection_stateに一元化する。"""
    return connection_state.limited(reason, provider)


def same_day_blocked(regular):
    """追加観測で、定点の認証・利用枠の失敗を繰り返さない。"""
    blocked = {provider for provider in (*WEB_CAPTURE_PROVIDERS, *PROVIDERS)
            if any((key == provider or key.startswith((f'{provider}-Q', f'{provider}-S'))) and access_limited(reason, provider)
                   for key, reason in regular.get('failures', {}).items())}
    if 'google-local' in blocked:
        blocked.add('google')
    # Googleからの制限は両方に及ぶ。東京指定だけの設定待ち・保留では、場所を指定しない検索を止めない。
    elif any((key == 'google' or key.startswith('google-S')) and connection_state.classify(reason, 'google') in ('login', 'bot-check', 'quota')
             for key, reason in regular.get('failures', {}).items()):
        blocked.add('google-local')
    return blocked


def supplemental_plan(history, origin, day, root=ROOT, *, regular=None):
    """当日の固定語・質問の変動と、一時障害による未取得分を最大2件ずつ確認する。"""
    fixed_questions = set(QUESTION_FIXED) | ({brand_service_review.QUESTION_ID} if day >= BRAND_DAILY_START else set())
    by_query = {}
    for row in observations(history, origin, day, root):
        if row['id'] not in fixed_questions | fixed_web_for(day) or row['slot'] != DAILY_HOUR:
            continue
        by_query.setdefault((row['provider'], row['id']), []).append(row)
    changed = {'ai': set(), 'web': set()}
    for group in by_query.values():
        group.sort(key=lambda row: row['date'])
        if len(group) < 2 or group[-1]['date'] != day.isoformat():
            continue
        before, after = group[-2:]
        old_rank, new_rank = observed_rank(before), observed_rank(after)
        if before['hit'] != after['hit'] or (old_rank is not None and new_rank is not None and
                ((old_rank == 1) != (new_rank == 1) or abs(old_rank - new_rank) >= 3)):
            changed[after['kind']].add(after['id'])
    # 認証・本人確認・利用枠などの継続的な制約に対して同日中の自動再送を増やさない。
    if regular and regular.get('status') == 'partial':
        folder = folder_for(history, day, DAILY_HOUR)
        qs, ws = questions(root), web_catalog(root)
        for provider, reason in regular.get('failures', {}).items():
            if not isinstance(reason, str) or access_limited(reason, provider) or not any(word in reason for word in ('TimeoutError', '制限時間', '接続', '途中', '一時')):
                continue
            if provider in ('google', 'google-local'):
                for identifier in set(regular.get('web_queries', [])) & fixed_web_for(day):
                    modes = (provider,) if regular.get('web_provider_queries', {}).get('google-local') else (provider, 'web')
                    if not any(observed_web_record(folder / f'{mode}-{identifier}.json', ws[identifier]) for mode in modes):
                        changed['web'].add(identifier)
            elif provider in BROWSER_PROVIDERS and provider != 'copilot-web':
                for identifier in set(regular.get('questions', [])) & fixed_questions:
                    modes = (provider, CLI_FALLBACK[provider]) if provider in CLI_FALLBACK else (provider,)
                    if not any(reusable(folder / f'{mode}-{identifier}.json', qs[identifier]) for mode in modes):
                        changed['ai'].add(identifier)
    # 調査を増やす場合も重点地域の優先順と固定IDを使い、各種最大2件に絞る。
    priority = {brand_service_review.QUESTION_ID}
    if day >= RANKING_GOALS['startOn']:
        priority.update((*RANKING_WEB_IDS, *RANKING_QUESTION_IDS))
    return tuple(sorted(changed[kind], key=lambda identifier: (identifier not in priority, focus_rank(identifier), identifier))[:2] for kind in ('ai', 'web'))


def folder_for(history, day, hour):
    return history / 'aio/intraday' / day.isoformat() / f'{hour:02d}'


def web_result(identifier, query, provider, links, origin, at):
    usable = []
    for row in links:
        try:
            if isinstance(row, dict) and isinstance(row.get('url'), str) and urlsplit(row['url']).scheme in ('http','https') and urlsplit(row['url']).hostname:
                usable.append(row)
        except ValueError:
            continue
    # 表示されたサイト名へ置き換えた結果は同じURLになり得るため、元のリンクで重複を除き、順位を保つ。
    unique = {}
    for row in usable:
        unique.setdefault(row.get('link') or row['url'], row)
    rows = [{'url': row['url'], 'title': str(row.get('title', ''))[:160], **({'page_confirmed': False} if row.get('page_confirmed') is False else {}),
             **({'site_label': str(row['site_label'])[:160]} if 'site_label' in row else {})}
            for row in list(unique.values())[:25]]
    positions = [i for i, row in enumerate(rows, 1) if official(row['url'], origin)]
    unknown = [i for i, row in enumerate(rows, 1) if unresolved_link(row['url'])]
    return {'query_id': identifier, 'query': query, 'provider': provider, 'observed_at': at,
            'status': 'observed' if rows else 'unconfirmed', 'displayed_source_count': len(rows) if rows else None,
            # 行き先を判定できない結果が残る場合は、公式サイトの表示なしとは断定しない。
            'official_link_observed': None if not rows or not positions and unknown else bool(positions),
            # 公式サイトより上に判定できない結果があれば、掲載だけを確定し、最初の順位は決めない。
            'first_position': positions[0] if positions and not any(i < positions[0] for i in unknown) else None,
            'results': rows}


def clean_web_context(context, provider):
    """通常検索の順位として扱えるのは独立した未ログインの観測だけ。"""
    if not isinstance(context, dict):
        return False
    # シークレットウィンドウは、ほかのシークレット画面がない状態で1語ごとに開き直した記録だけを受理する。
    isolated = (context.get('initial_cookie_count') == 0 and context.get('cache_disabled') is True
                if context.get('session') == 'fresh-browser-context'
                else context.get('session') == 'work-chrome-incognito' and context.get('session_isolated') is True
                and (provider == 'google-local' or provider == 'google' and context.get('city_requested') == '東京'))
    return (isolated and context.get('account') == 'signed-out' and context.get('query_confirmed') is True
            and context.get('language_requested') == 'ja' and context.get('region_requested') == 'jp'
            and context.get('personalization') == ('disabled-requested' if provider in ('google', 'google-local') else 'fresh-session'))


TOKYO_CITY = re.compile(r'東京都|東京|\bTokyo\b', re.I)
DEVICE_LOCATION = re.compile(r'(?:(?:お使いの|使用中の|ご利用の)?(?:デバイス|端末)(?:の位置情報)?に基づく|ソース\s*[:：]\s*(?:あなたの|お使いの|ご利用の)?\s*(?:デバイス|端末)(?:の位置情報)?|(?:From|Based on) your device)', re.I)
# 実画面の表示は「…に基づく」と「ソース: あなたの IP アドレス」（2026-12-24に確認）の2通り。
IP_LOCATION = re.compile(r'IP\s*アドレスに基づく|ソース\s*[:：]\s*(?:あなたの|お使いの|ご利用の)?\s*IP\s*アドレス|(?:From|Based on) your IP address', re.I)
OTHER_LOCATION = re.compile(r'IP\s*アドレス|IP address|過去のアクティビティ|past activity', re.I)


def tokyo_location_proof(text):
    """同一の東京所在地とデバイス由来表示。次行は情報源の文言だけを許容する。"""
    if not isinstance(text, str) or OTHER_LOCATION.search(text):
        return False
    lines = [line for line in text.splitlines() if line.strip(' -–—・:：')]
    if len(lines) == 1:
        return bool(TOKYO_CITY.search(text) and DEVICE_LOCATION.search(text))
    return (len(lines) == 2 and bool(TOKYO_CITY.search(lines[0]))
            and DEVICE_LOCATION.fullmatch(lines[1].strip(' -–—・:：')) is not None)


def tokyo_context(context):
    return (clean_web_context(context, 'google') and context.get('city_requested') == '東京'
            and context.get('location_method') == 'simulated-device'
            and tokyo_location_proof(context.get('location_text')))


def local_location_proof(text):
    if not isinstance(text, str):
        return False
    lines = [line.strip(' -–—・:：') for line in text.splitlines() if line.strip(' -–—・:：')]
    source = re.compile(f'(?:{IP_LOCATION.pattern}|{DEVICE_LOCATION.pattern})', re.I)
    if len(lines) == 1:
        match = source.search(lines[0])
        return bool(match and lines[0][:match.start()].strip(' -–—・:：'))
    return len(lines) == 2 and bool(lines[0]) and source.fullmatch(lines[1]) is not None


def local_context(context):
    return (clean_web_context(context, 'google-local') and context.get('city_requested') is None
            and context.get('location_method') == 'no-override'
            and local_location_proof(context.get('location_text')))


def hyogo_local_context(context):
    return local_context(context) and bool(re.search(r'兵庫県|Hyogo|明石市|Akashi|神戸市|Kobe', context['location_text'], re.I))


def valid_web_context(context, provider, folder):
    if not clean_web_context(context, provider):
        return False
    if provider == 'google-local':
        return local_context(context)
    if provider != 'google':
        return True
    status = read(folder / 'status.json', {})
    version = status.get('plan_version') if isinstance(status, dict) else None
    if isinstance(version, str) and version:
        return not version.endswith('-tokyo-device') or tokyo_context(context)
    # 新しい日付の定点で状態ファイルが欠損・破損しても、位置未確認を受理しない。
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', folder.parent.name) and folder.parent.name >= TOKYO_SEARCH_START.isoformat():
        return tokyo_context(context)
    return True


def observed_web_record(path, row):
    """検索語とIDが一致し、結果を取得できた保存済み観測だけを使う。"""
    record = read(path, {})
    is_bing = path.name.startswith('bing-')
    record_bing = isinstance(record, dict) and record.get('provider') in ('bing', 'Bing通常検索（ブラウザ実画面）')
    if is_bing != record_bing:
        return None
    provider = path.stem.rsplit('-', 1)[0]
    if provider == 'google-local' and (not isinstance(record, dict) or record.get('provider') != 'google-local'):
        return None
    if provider in WEB_DIRECT_PROVIDERS and not valid_web_context(record.get('search_context') if isinstance(record, dict) else None, provider, path.parent):
        return None
    if (isinstance(record, dict) and record.get('status') == 'observed'
            and record.get('query_id') == row['検索ID'] and record.get('query') == row['検索語']
            and record.get('results') and record.get('observed_at')
            and (record.get('official_link_observed') is True
                 or not any(isinstance(item, dict) and unresolved_link(item.get('url')) for item in record['results']))):
        return record
    return None


def claude_links(stdout, expected):
    """WebSearchのtool_resultを対応するtool_useの検索語で照合。モデル回答に依存しない。"""
    calls, results = {}, {}
    for line in stdout.splitlines():
        if not line.startswith('{'):
            continue
        event = json.loads(line)
        for part in event.get('message', {}).get('content', []):
            if not isinstance(part, dict):
                continue
            if part.get('type') == 'tool_use' and part.get('name') == 'WebSearch':
                query = part.get('input', {}).get('query')
                if query in expected:
                    calls[part['id']] = query
            elif part.get('type') == 'tool_result' and not part.get('is_error'):
                query = calls.get(part.get('tool_use_id'))
                content = part.get('content')
                if query is None or not isinstance(content, str):
                    continue
                match = re.search(r'^Links:\s*', content, re.M)
                if not match:
                    continue
                try:
                    links, _ = json.JSONDecoder().raw_decode(content[match.end():])
                except ValueError:
                    continue
                if isinstance(links, list) and links and query not in results:
                    results[query] = links
    return results


def cli_allowed(provider, config):
    if config.get('subscription_only') is not True:
        return False, '通常サブスクリプション利用の設定待ち'
    if not shutil.which(provider):
        return False, f'{provider} CLIが未接続'
    if provider == 'codex':
        return included_allowance()
    env = subscription_env()
    if provider == 'claude':
        proc = subprocess.run(['claude', 'auth', 'status', '--json'], env=env, capture_output=True, text=True, timeout=15)
        auth = json.loads(proc.stdout) if proc.returncode == 0 else {}
        ok = auth.get('loggedIn') is True and auth.get('authMethod') == 'claude.ai' and auth.get('subscriptionType') in ('pro', 'max', 'team', 'enterprise')
        return ok, 'Claudeのサブスクリプション認証' if ok else 'Claudeのサブスクリプション認証を確認できません'
    if provider == 'gemini':
        auth = read(Path.home() / '.gemini/settings.json', {})
        method = auth.get('security', {}).get('auth', {}).get('selectedType') or auth.get('selectedAuthType')
        return method == 'oauth-personal', 'Googleアカウント認証（利用枠・モデル利用可否は実行時に確認）'
    # Grokの既存OAuthログインのみ。APIキー環境は共通のsubscription_envで除去する。
    auth = read(Path.home() / '.grok/auth.json', {})
    oauth = isinstance(auth, dict) and any(key.startswith('https://auth.x.ai::') for key in auth)
    return oauth, 'Grok OAuth認証（残量はCLIが提供しないため利用制限応答で停止）' if oauth else 'GrokのOAuth認証を確認できません'


def allowed(provider, config):
    try:
        return cli_allowed(provider, config)
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return False, '通常利用枠の確認に失敗'


def archive_record(path):
    """再試行時に既存の原記録を退避し、上書きで消さない。"""
    if path.is_file():
        archive = path.parent / 'attempts'
        archive.mkdir(exist_ok=True, mode=0o700)
        path.rename(free_name(archive, path.name))


def observe_ai(provider, rows, target, config):
    failures, timeouts = {}, 0
    for row in rows:
        identifier = row['質問ID']
        result = target / f'{provider}-{identifier}.json'
        if reusable(result, row):
            continue
        ok, reason = allowed(provider, config)
        if not ok:
            failures[identifier] = reason
            break
        archive_record(result)
        observe(provider, row, target, 165, env=subscription_env())
        if not reusable(result, row):
            failures[identifier] = (read(result, {}) or {}).get('失敗理由', '検索未確認')
            # 認証・利用上限・モデルエラーで残りの全質問を繰り返さない。単発タイムアウトは別質問を続行し、
            # 続けて2問なら接続側の不調とみなして止める（残りは未取得のまま次の再試行へ回す）。
            timeouts += 1
            if '制限時間内' not in failures[identifier] or timeouts == 2:
                break
        else:
            timeouts = 0
    return failures


def observe_web(rows, target, config, origin, now):
    wanted = {}
    for row in rows:
        if not observed_web_record(target / f"web-{row['検索ID']}.json", row):
            wanted.setdefault(row['検索語'], []).append(row)
    if not wanted:
        return {}
    ok, reason = allowed('claude', config)
    if not ok:
        return {'web': reason}
    missing = {}
    keys = list(wanted)
    for start in range(0, len(keys), 4):
        batch = keys[start:start+4]
        prompt = '各検索語を変えずにWebSearchを1回ずつ実行してください。別のツールは使わず、検索完了とだけ回答してください。\n' + json.dumps(batch, ensure_ascii=False)
        try:
            with TemporaryDirectory(prefix='senpai-web-') as temp:
                cmd, message = provider_command('claude', prompt, Path(temp))
                proc = subprocess.run(cmd, input=message, text=True, cwd=temp, env=subscription_env(), capture_output=True, timeout=210)
            if proc.returncode:
                return {'web': 'WebSearchの検索結果を取得できません', **missing}
            links = claude_links(proc.stdout, batch)
            observed_at = datetime.now(JST).isoformat()
            for query, results in links.items():
                for row in wanted[query]:
                    record = web_result(row['検索ID'], query, 'Claude WebSearch・検索結果リンク一覧', results, origin, observed_at)
                    record.update(requested_model=SEARCH_MODELS['claude'], reasoning_effort='low')
                    path = target / f"web-{row['検索ID']}.json"
                    archive_record(path)
                    write_json(path, record)
            missing.update({f"web-{row['検索ID']}": '完全一致の検索結果を取得できません' for q in batch if q not in links for row in wanted[q]})
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            return {'web': 'WebSearchの検索操作または応答を確認できません', **missing}
    return missing


def retain_browser_records(target, mode, rows, response):
    """途中経過から未保存の同一条件の観測を取り込む。すでに成功した原記録は保持する。"""
    if not isinstance(response, dict) or not isinstance(response.get('records'), list):
        return
    is_web = mode in WEB_CAPTURE_PROVIDERS
    identifier_key, result_key = ('検索ID', 'query_id') if is_web else ('質問ID', '質問ID')
    question_key, text_key = ('検索語', 'query') if is_web else ('質問', '質問')
    provider_key = 'provider' if is_web else 'AI'
    expected = {row[identifier_key]: row for row in rows}
    for record in response.get('records', []):
        if not isinstance(record, dict) or record.get(provider_key) not in ({mode, 'Google通常検索（ブラウザ実画面）'} if mode == 'google' else {mode, 'Bing通常検索（ブラウザ実画面）'} if mode == 'bing' else {mode}) or not isinstance(record.get(result_key), str):
            continue
        identifier = record.get(result_key)
        row = expected.get(identifier)
        if row is None or record.get(text_key) != row[question_key]:
            continue
        if mode in WEB_DIRECT_PROVIDERS and not valid_web_context(record.get('search_context'), mode, target):
            continue
        observation = target / f'{mode}-{identifier}.json'
        already_observed = observed_web_record(observation, row) if is_web else reusable(observation, row)
        if already_observed:
            continue
        archive_record(observation)
        write_json(observation, record)


def browser_batch(root, target, mode, rows, origin, config, private):
    """設定された仕事用Chromeで観測し、検証・ログイン要求に遭遇したらその場で終了。"""
    tool = root / 'tools/growth/search_browser.py'
    archive = target / 'attempts'
    # 親だけが中断して子が動作していても、再試行が前回の入出力を上書きしない。
    checkpoints = [target / f'{mode}-result.json', *sorted(archive.glob(f'{mode}-result*.json')),
                   *sorted(archive.glob(f'browser-{mode}--*/result.json'))]
    for checkpoint in checkpoints:
        retain_browser_records(target, mode, rows, read(checkpoint, {}) or {})
    if mode in WEB_CAPTURE_PROVIDERS:
        pending = [row for row in rows if not observed_web_record(target / f"{mode}-{row['検索ID']}.json", row)]
    else:
        pending = [row for row in rows if not reusable(target / f"{mode}-{row['質問ID']}.json", row)]
    if not pending:
        return {}
    if mode not in (*WEB_DIRECT_PROVIDERS, 'google-ai-mode', 'copilot-web') and config.get('subscription_only') is not True:
        return {mode: '通常利用枠の設定待ち'}
    try:
        archive.mkdir(exist_ok=True, mode=0o700)
        attempt = Path(mkdtemp(prefix=f'browser-{mode}--', dir=archive))
        path, result = attempt / 'request.json', attempt / 'result.json'
        write_json(path, pending)
        python = shutil.which('python3')
        if not python:
            raise ValueError('ブラウザ実行環境未接続')
        try:
            run = subprocess.run([python, str(tool), '--provider', mode, '--input', str(path), '--output', str(result),
                                  '--profile', str(private / 'search-browser'), '--origin', origin, *(['--headed'] if config.get('browser_visible') is True else [])],
                                 capture_output=True, text=True, timeout=1500, check=False)
        except subprocess.TimeoutExpired:
            run = None
        response = read(result, {}) or {}
        retain_browser_records(target, mode, pending, response)
        if run is None:
            return {mode: 'ブラウザの制限時間に到達。途中取得した結果を保持しました。'}
        return {} if run.returncode == 0 and response.get('status') == 'ok' else {mode: response.get('detail', 'ブラウザ検索未確認')}
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return {mode: 'ブラウザ実行または結果取得を確認できません'}


def capture_order(batches, first):
    """Googleの2条件を重点語と残りに分け、ほかの媒体の間に置く。

    途中でGoogleの制限に当たっても、両条件の重点語を先に取り終えておくための順序。検索語と件数は変えない。
    """
    google = {provider: rows for provider, rows in batches if provider in ('google-local', 'google')}
    others = [batch for batch in batches if batch[0] not in google]
    parts = [(provider, [row for row in google.get(provider, []) if (row['検索ID'] in first) is wanted])
             for wanted in (True, False) for provider in ('google-local', 'google')]
    step = -(-len(others) // 3)
    order = []
    for index, part in enumerate(parts):
        order += [part, *others[index * step:(index + 1) * step]]
    return [(provider, rows) for provider, rows in order if rows]


def round_capture(root, history, private, origin, now, *, hour=None, retry_missing=False, transient_only=False):
    hour = slot(now) if hour is None else hour
    if hour not in HOURS:
        return None
    day = now.date()
    target = folder_for(history, day, hour)
    config = settings(private)
    qs, ws = questions(root), web_catalog(root)
    previous = read(target / 'status.json', {}) or {}
    mode = 'routine'
    blocked = set()
    if hour not in search_hours(day) and not previous:
        if hour != 19:
            return None
        regular = read(folder_for(history, day, DAILY_HOUR) / 'status.json', {}) or {}
        if regular.get('status') not in ('ok', 'partial'):
            # 13時が欠測なら19時の実行で当日の定点を補う。時刻は実際の19時を保存。
            mode = 'catchup'
            qids, sids = plan(root, day, DAILY_HOUR)
        else:
            mode = 'supplemental'
            qids, sids = supplemental_plan(history, origin, day, root, regular=regular)
            if not qids and not sids:
                return None
            blocked = {provider for provider in same_day_blocked(regular)
                       if (qids and provider in PROVIDERS and provider != 'copilot-web') or (sids and provider in ('google-local', 'google', 'web'))}
    else:
        qids, sids = plan(root, day, hour)
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    # 同じ時間帯の再試行は当時の質問だけを用いる。改版後の定期検索は次の時間帯から行う。
    if previous and (set(previous.get('questions', [])) - MONITORED_QUESTION_IDS or set(previous.get('web_queries', [])) - MONITORED_WEB_IDS):
        return previous
    plan_version = plan_version_for(day)
    if (previous and day >= TOKYO_SEARCH_START
            and previous.get('plan_version') != plan_version):
        # 同一時間帯の旧条件を上書きせず、次の定点から両条件で実施する。
        return previous
    if 'questions' in previous and 'web_queries' in previous:
        qids, sids = previous['questions'], previous['web_queries']
        plan_version = previous.get('plan_version')
        mode = previous.get('mode', 'routine')
        blocked = set() if retry_missing else set(previous.get('blocked_providers', []))
    qrows, wrows = [qs[q] for q in qids], [ws[s] for s in sids]
    previous_web = previous.get('web_provider_queries', {})
    missing_clean_web = any(not observed_web_record(target / f'{provider}-{sid}.json', ws[sid])
                            for provider in WEB_DIRECT_PROVIDERS for sid in previous_web.get(provider, []) if sid in ws)
    retry_blocked = same_day_blocked(previous) if transient_only else set()
    if (previous.get('status') == 'ok' and not (retry_missing and missing_clean_web)) or (previous.get('status') == 'partial' and not retry_missing):
        return previous
    if previous and retry_missing:
        archive = target / 'attempts'
        archive.mkdir(exist_ok=True, mode=0o700)
        # コピーしてから状態を書き換え、途中停止でも前回の計画を失わない。
        shutil.copy2(target/'status.json', free_name(archive,'previous-status.json'))
    daily_microsoft = day >= QUALITY_START and (hour == DAILY_HOUR or mode == 'catchup') and mode != 'supplemental'
    primary_providers = tuple(provider for provider in BROWSER_PROVIDERS if provider not in blocked and provider != 'copilot-web')
    provider_questions = {provider: list(qids) for provider in primary_providers}
    google_providers = google_conditions(day, DAILY_HOUR if mode == 'catchup' else hour)
    web_provider_queries = {provider: list(sids) for provider in google_providers if provider not in blocked}
    # Microsoftの実検索は1日1回、既存の固定質問・固定語だけを使う。旧記録の再試行へ追加しない。
    if daily_microsoft and (not previous or 'copilot-web' in previous.get('provider_questions', {})) and 'copilot-web' not in blocked:
        copilot_fixed = (*COPILOT_FIXED, brand_service_review.QUESTION_ID) if day >= BRAND_DAILY_START else COPILOT_FIXED
        copilot_ids = [qid for qid in copilot_fixed if qid in qids]
        if copilot_ids:
            provider_questions['copilot-web'] = copilot_ids
            primary_providers = (*primary_providers, 'copilot-web')
    if daily_microsoft and (not previous or 'bing' in previous.get('web_provider_queries', {})) and 'bing' not in blocked:
        planned_bing = previous.get('web_provider_queries', {}).get('bing', bing_fixed_for(day))
        bing_ids = [sid for sid in planned_bing if sid in sids]
        if bing_ids:
            web_provider_queries['bing'] = bing_ids
    status = {'origin': origin, 'date': day.isoformat(), 'slot': hour, 'questions': qids, 'web_queries': sids,
              'started_at': previous.get('started_at') or now.isoformat(), 'status': 'running',
              'providers': list(primary_providers), 'primary_providers': list(primary_providers),
              'provider_questions': provider_questions, 'web_provider_queries': web_provider_queries,
              'plan_version': plan_version, 'mode': mode, 'blocked_providers': sorted(blocked),
              'attempt_count': previous.get('attempt_count', 1 if previous else 0) + 1,
              'last_attempt_at': now.isoformat()}
    save(target / 'status.json', status)
    failures = {provider: '定点観測で認証または利用枠の制約があったため、同日の追加検索を保留' for provider in blocked}
    # 利用者が実際に使うWeb画面を優先。ブラウザの処理競合を避けるため逐次実行する。
    batches = ([(provider, [ws[sid] for sid in identifiers]) for provider, identifiers in web_provider_queries.items()]
               + [(provider, [qs[qid] for qid in provider_questions[provider]]) for provider in primary_providers])
    for mode, rows in capture_order(batches, fixed_web_for(day)):
        if mode in retry_blocked:
            failures.update({key: value for key, value in previous.get('failures', {}).items()
                             if key == mode or key.startswith((f'{mode}-Q', f'{mode}-S'))})
            continue
        if mode in ('google-local', 'google') and mode in same_day_blocked({'failures': failures}):
            # 同じ条件の前半で止まった場合は、その実際の理由だけを残す。
            if connection_state.provider_reason(failures, mode) is None:
                failures[mode] = ('位置指定なしのGoogleで本人確認・アクセス制限が発生したため、東京指定も今回の未取得として記録' if mode == 'google'
                                  else '東京指定のGoogleで本人確認・アクセス制限が発生したため、位置指定なしの残りも今回の未取得として記録')
            continue
        for key, reason in browser_batch(root, target, mode, rows, origin, config, private).items():
            # 重点語と残りの両方で失敗したときは先の理由も残す。制限に当たった理由は、分類が変わらないよう単独で残す。
            failures[key] = reason if failures.get(key) in (None, reason) or access_limited(reason, mode) else f'{failures[key]}／{reason}'
    # Web版で確認できなかった質問だけ、既存の通常利用枠で補完する。媒体別の原記録を保つ。
    # 一次媒体やGoogleが回復しても有効な補完観測はstatusに残し、取得済みの質問は再送しない。
    fallback_missing = {}
    for primary, fallback in CLI_FALLBACK.items():
        if fallback in blocked:
            continue
        missing = []
        ids = []
        for row in qrows:
            primary_ready = reusable(target / f"{primary}-{row['質問ID']}.json", row)
            fallback_ready = reusable(target / f"{fallback}-{row['質問ID']}.json", row)
            if not primary_ready or fallback_ready:
                ids.append(row['質問ID'])
            if not primary_ready and not fallback_ready:
                missing.append(row)
        if ids:
            provider_questions[fallback] = ids
        if missing and fallback in retry_blocked:
            failures.update({key: value for key, value in previous.get('failures', {}).items()
                             if key == fallback or key.startswith(f'{fallback}-Q')})
        elif missing and (held := connection_state.hold(history, fallback, now)):
            failures[fallback] = held
        elif missing:
            fallback_missing[fallback] = missing
    web_missing = []
    web_ids = []
    for row in wrows:
        sid = row['検索ID']
        google_ready = all(observed_web_record(target / f'{provider}-{sid}.json', row) is not None for provider in google_providers)
        web_ready = observed_web_record(target / f"web-{sid}.json", row) is not None
        if web_ready or not google_ready:
            web_ids.append(sid)
        if not google_ready and not web_ready:
            web_missing.append(row)
    if web_missing and 'web' in retry_blocked:
        failures.update({key: value for key, value in previous.get('failures', {}).items() if key == 'web' or key.startswith('web-S')})
    elif web_missing and 'web' not in blocked:
        failures.update(observe_web(web_missing, target, config, origin, now))
    if web_ids and 'web' not in blocked:
        web_provider_queries['web'] = web_ids
    status['providers'] = list(provider_questions)
    save(target / 'status.json', status)
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {provider: pool.submit(observe_ai, provider, rows, target, config) for provider, rows in fallback_missing.items()}
        for provider, future in jobs.items():
            try:
                failures.update({f'{provider}-{key}': value for key, value in future.result().items()})
            except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
                failures[provider] = f'検索実行失敗（{type(error).__name__}）'
    observed_ai = sum(reusable(target / f'{provider}-{qid}.json', qs[qid]) for provider in primary_providers for qid in provider_questions[provider])
    google_counts = {provider: (sum(observed_web_record(target / f'{provider}-{sid}.json', ws[sid]) is not None
                                    for sid in web_provider_queries.get(provider, [])), len(web_provider_queries.get(provider, [])))
                     for provider in google_providers}
    google_detail = '、'.join(f'Google検索（{"位置指定なし" if provider == "google-local" else "東京指定" if day >= TOKYO_SEARCH_START else "通常"}） {observed}/{planned}'
                                for provider, (observed, planned) in google_counts.items())
    observed_bing = sum(observed_web_record(target / f'bing-{sid}.json', ws[sid]) is not None for sid in web_provider_queries.get('bing', []))
    supplement_ai = sum(reusable(target / f'{provider}-{qid}.json', qs[qid]) for provider, rows in provider_questions.items()
                        if provider in CLI_PROVIDERS for qid in rows)
    supplement_web = sum(observed_web_record(target / f'web-{sid}.json', ws[sid]) is not None for sid in web_provider_queries.get('web', []))
    primary_total = sum(len(provider_questions[provider]) for provider in primary_providers)
    bing_total = len(web_provider_queries.get('bing', []))
    status.update(status='ok' if not blocked and observed_ai == primary_total and all(observed == planned for observed, planned in google_counts.values()) and observed_bing == bing_total else 'partial',
                  finished_at=datetime.now(JST).isoformat(), failures=failures,
                  detail=f'Web版AI {observed_ai}/{primary_total}、{google_detail}、Bing検索 {observed_bing}/{bing_total}、補完 AI {supplement_ai}・Web検索 {supplement_web}')
    save(target / 'status.json', status)
    return status


LOCATION_TREND_DAYS = 28


def location_comparisons(runs, catalog):
    """同じ日・同じ語の、位置指定なしと東京指定を並べる。取れなかった側はNoneのまま残す。

    同じ回に両方を行った日はその回どうし、回を分けた日は位置指定なしの回と東京の各回を組にする。slotは後に行った回。
    """
    def result(folder, status, provider, row):
        record = observed_web_record(folder / f"{provider}-{row['検索ID']}.json", row)
        if record is None:
            return None
        return {'position': record.get('first_position'), 'hit': record.get('official_link_observed'), 'slot': status['slot'],
                'observed_at': record.get('observed_at'), 'location': record['search_context'].get('location_text'),
                **({'hyogo': hyogo_local_context(record['search_context'])} if provider == 'google-local' else {})}

    def planned(status, provider):
        return status.get('web_provider_queries', {}).get(provider) or []

    rows = []
    for local_folder, local in runs:
        for tokyo_folder, tokyo in runs:
            same = local['slot'] == tokyo['slot']
            if local['date'] != tokyo['date'] or not same and any(planned(s, 'google-local') and planned(s, 'google') for s in (local, tokyo)):
                continue
            rows += [{'date': local['date'], 'slot': max(local['slot'], tokyo['slot']), 'id': identifier,
                      'query': catalog[identifier]['検索語'], 'path': catalog[identifier]['照合先'],
                      'no_location': result(local_folder, local, 'google-local', catalog[identifier]),
                      'tokyo': result(tokyo_folder, tokyo, 'google', catalog[identifier])}
                     for identifier in planned(local, 'google-local') if identifier in planned(tokyo, 'google') and identifier in catalog]
    return sorted(rows, key=lambda row: (row['date'], row['slot']))


def location_trend(rows):
    """日ごとに、位置指定なしと東京指定のどちらで上に出たかを数える。両方取れた組だけを数え、順位不明と県外の所在地は分ける。"""
    def outcome(local, tokyo):
        if not local['hyogo']:
            return 'unknown'
        if local['hit'] is False and tokyo['hit'] is False:
            return 'neither'
        if local['hit'] is None or tokyo['hit'] is None:
            return 'unknown'
        if local['hit'] != tokyo['hit']:
            return 'local_only' if local['hit'] else 'tokyo_only'
        if not all(type(side['position']) is int for side in (local, tokyo)):
            return 'unknown'
        return ('same' if local['position'] == tokyo['position']
                else 'local_higher' if local['position'] < tokyo['position'] else 'tokyo_higher')

    trend = {}
    for row in rows:
        day = trend.setdefault(row['date'], {'date': row['date'], 'planned': 0, 'paired': 0, **dict.fromkeys(
            ('tokyo_higher', 'same', 'local_higher', 'tokyo_only', 'local_only', 'neither', 'unknown'), 0)})
        day['planned'] += 1
        if row['no_location'] and row['tokyo']:
            day['paired'] += 1
            day[outcome(row['no_location'], row['tokyo'])] += 1
    return list(trend.values())


def round_records(history, origin, day, *, days=7):
    start = day - timedelta(days=days-1)
    for path in sorted((history / 'aio/intraday').glob('*/*/status.json')):
        status = read(path, {}) or {}
        if status.get('origin') != origin or not start.isoformat() <= status.get('date', '') <= day.isoformat():
            continue
        yield path.parent, status


def region_label(query):
    if query.startswith('明石'):
        return '明石'
    if query.startswith('神戸'):
        return '神戸'
    if query.startswith('兵庫'):
        return '兵庫県'
    return 'その他'


def candidate_position(answer, origin):
    """明示された候補番号・候補名・同じ段の公式URLからのみ候補順を確かめる。"""
    return numbered_candidate_rank(answer, origin)


def observed_rank(row):
    """通常検索の取得順と、AIの明示された候補順を混同しない。"""
    position = row.get('position' if row.get('kind') == 'web' else 'candidate_position')
    return position if type(position) is int and position > 0 else None


def active_run(status, root):
    """観測時点の計画と実行内容が一致するかを照合する。"""
    run_day = date.fromisoformat(status['date'])
    mode = status.get('mode', 'routine')
    expected_hour = DAILY_HOUR if mode == 'catchup' else status['slot']
    expected_questions, expected_web = plan(root, run_day, expected_hour) if expected_hour in HOURS else (None, None)
    if mode == 'supplemental':
        qids, sids = status.get('questions', []), status.get('web_queries', [])
        fixed_questions = set(QUESTION_FIXED) | ({brand_service_review.QUESTION_ID} if run_day >= BRAND_DAILY_START else set())
        matches = (status['slot'] == 19 and bool(qids or sids)
                   and len(qids) == len(set(qids)) <= 2 and set(qids) <= fixed_questions
                   and len(sids) == len(set(sids)) <= 2 and set(sids) <= fixed_web_for(run_day))
    else:
        matches = status.get('questions') == expected_questions and status.get('web_queries') == expected_web
    if run_day >= TOKYO_SEARCH_START:
        planned = status.get('web_provider_queries', {})
        blocked = set(status.get('blocked_providers', []))
        expected = status.get('web_queries', [])
        conditions = google_conditions(run_day, expected_hour)
        matches = matches and all(planned.get(provider, []) == (expected if provider in conditions else [])
                                  or (provider in blocked and not planned.get(provider))
                                  for provider in ('google-local', 'google'))
    return status.get('plan_version') == plan_version_for(run_day) and matches


def observations(history, origin, day, root=ROOT, days=7, *, include_partial=False, current_plan_only=False):
    """非公開の原記録から、判定できた検索だけを媒体・質問・日時別に返す。"""
    qs, ws = questions(root), web_catalog(root)
    for folder, status in round_records(history, origin, day, days=days):
        if current_plan_only and (status.get('plan_version') != plan_version_for(day) or not active_run(status, root)):
            continue
        for provider in status.get('providers', []):
            for qid in status.get('provider_questions', {}).get(provider, status.get('questions', [])):
                path = folder / f'{provider}-{qid}.json'
                if qid not in qs:
                    continue
                record = read(path)
                if not isinstance(record, dict) or record.get('質問ID') != qid or record.get('質問') != qs[qid]['質問']:
                    continue
                if (provider == 'copilot-web') != (record.get('AI') == 'copilot-web'):
                    continue
                quality = apply_recorded_review(history, evaluate(record, origin))
                if quality['coverage'] != 'complete' and not (include_partial and quality['coverage'] == 'partial'):
                    continue
                answer = record['回答']
                urls = answer_urls(answer)
                official_urls = [u for u in urls if official(u, origin)]
                target = QUESTION_ROUTES[qid]
                yield {'provider': provider, 'kind': 'ai', 'id': qid, 'query': qs[qid]['質問'], 'path': target,
                       'date': status['date'], 'slot': status['slot'], 'plan_version': status.get('plan_version'), 'at': record.get('取得終了') or status['started_at'],
                       'hit': bool(official_urls), 'target_hit': any(urlsplit(u).path.rstrip('/') == target.rstrip('/') for u in official_urls),
                       'citation_position': urls.index(official_urls[0]) + 1 if official_urls else None,
                       'candidate_position': candidate_position(answer, origin) if quality['candidate'] is True and not quality['branded'] else None,
                       'mentioned': quality['mention'], 'quality': quality,
                       'official_urls': official_urls[:8], 'answer': answer[:4000]}
        for provider, identifiers in status.get('web_provider_queries', {mode: status.get('web_queries', []) for mode in ('web', 'google')}).items():
            for sid in identifiers:
                record = observed_web_record(folder / f'{provider}-{sid}.json', ws[sid]) if sid in ws else None
                if record is None:
                    continue
                target = ws[sid]['照合先']
                shown = [row for row in record.get('results', []) if official(row['url'], origin)]
                urls = [row['url'] for row in shown]
                target_hit = any(row.get('page_confirmed') is not False and urlsplit(row['url']).path.rstrip('/') == target.rstrip('/') for row in shown)
                if not target_hit and any(row.get('page_confirmed') is False for row in shown):
                    target_hit = None  # 公式サイトの表示は確認できたが、どのページかは確認できない。
                web_review = apply_recorded_review(history, web_quality(record, origin))
                yield {'provider': provider, 'kind': 'web', 'id': sid, 'query': ws[sid]['検索語'], 'path': target,
                       'date': status['date'], 'slot': status['slot'], 'plan_version': status.get('plan_version'), 'at': record['observed_at'],
                       'hit': bool(urls), 'target_hit': target_hit,
                       'position': record.get('first_position'), 'result_count': record.get('displayed_source_count'),
                       'position_kind': 'retrieved-link-order', 'official_urls': urls[:8], 'leading': [row['title'] for row in record.get('results', [])[:3]],
                       'overview_seen':record.get('overview_seen'),'overview_hit':record.get('overview_official_link_observed'),
                       'search_context': record.get('search_context') if provider in WEB_DIRECT_PROVIDERS else None,
                       'buyer_query': sid in BUYER_WEB_IDS, 'web_sources': web_review['source_urls'], 'web_observation_id': web_review['observation_id']}


def regional_gsc_positions(history, origin, day):
    """確定した直近7日間の自社ページ×検索語の平均掲載順位を表示回数で加重する。"""
    files = sorted((history / 'daily').glob('????-??-??/overall.json'))
    files = [path for path in files if path.parent.name <= day.isoformat()]
    if not files:
        return []
    end = date.fromisoformat(files[-1].parent.name)
    start = end - timedelta(days=6)
    data = {region: [] for region in ('明石', '神戸', '兵庫県')}
    days = 0
    for path in files:
        if not start.isoformat() <= path.parent.name <= end.isoformat():
            continue
        observed = read(path, {}) or {}
        if observed.get('origin') != origin or observed.get('limited'):
            continue
        report = next((row for row in observed.get('extended', [])
                       if row.get('property') == 'website' and row.get('scope') == 'overall' and row.get('searchType') == 'web'
                       and row.get('dimensions') == ['page', 'query'] and row.get('status') in ('ok', 'no_rows') and not row.get('limited')), None)
        if report is None:
            continue
        days += 1
        for row in report.get('rows', []):
            keys, impressions, position = row.get('keys', []), row.get('impressions'), row.get('position')
            if len(keys) != 2 or not official(keys[0], origin) or not re.search(r'ai|人工知能', keys[1], re.I):
                continue
            if type(impressions) not in (int, float) or impressions <= 0 or type(position) not in (int, float) or position < 1:
                continue
            region = next((region for region in data if ('兵庫' if region == '兵庫県' else region) in keys[1]), None)
            if region:
                data[region].append((impressions, position))
    return [{'region': region, 'start': start.isoformat(), 'end': end.isoformat(), 'days': days,
             'impressions': sum(row[0] for row in rows) if rows else None,
             'average_position': round(sum(n * position for n, position in rows) / sum(n for n, _ in rows), 2) if rows else None}
            for region, rows in data.items()]


def summarize(history, origin, day, root=ROOT):
    all_rows = list(observations(history, origin, day, root, include_partial=True))
    rows = [row for row in all_rows if row.get('quality', {}).get('coverage', 'complete') == 'complete']
    planned_ai = []
    qs, ws = questions(root), web_catalog(root)
    question_plan = [{'id': identifier, 'text': qs[identifier]['質問'], 'fixed': identifier in QUESTION_FIXED or (day >= BRAND_DAILY_START and identifier == brand_service_review.QUESTION_ID),
                      'focus': FOCUS_BY_ID.get(identifier), 'path': QUESTION_ROUTES[identifier], **question_profile(qs[identifier])}
                     for identifier in sorted(MONITORED_QUESTION_IDS)]
    web_plan = [{'id': identifier, 'text': ws[identifier]['検索語'], 'fixed': identifier in fixed_web_for(day),
                 'focus': FOCUS_BY_ID.get(identifier), 'path': ws[identifier]['照合先']}
                for identifier in sorted(MONITORED_WEB_IDS)]
    runs = []
    comparisons = location_comparisons(list(round_records(history, origin, day, days=LOCATION_TREND_DAYS)), ws)
    for folder, status in round_records(history, origin, day):
        for provider in status.get('providers', []):
            for identifier in status.get('provider_questions', {}).get(provider, status.get('questions', [])):
                if identifier in qs:
                    planned_ai.append({'provider': provider, **qs[identifier]})
        matching = [row for row in rows if row['date'] == status['date'] and row['slot'] == status['slot']]
        results = []
        web_plan_by_provider = status.get('web_provider_queries', {mode: status.get('web_queries', []) for mode in ('web', 'google')})
        for provider in (*status.get('providers', PROVIDERS), *web_plan_by_provider):
            group = [r for r in matching if r['provider'] == provider]
            expected = len(status.get('provider_questions', {}).get(provider, status.get('questions', []))) if provider in PROVIDERS else len(web_plan_by_provider[provider])
            results.append({'provider': provider, 'planned': expected, 'observed': len(group),
                            'hits': sum(r['hit'] for r in group) if group else None,
                            'role': ('primary' if provider in status.get('primary_providers', []) or provider in WEB_DIRECT_PROVIDERS else 'fallback') if 'primary_providers' in status else 'legacy'})
        mode = status.get('mode', 'routine')
        active = active_run(status, root)
        runs.append({'date': status['date'], 'slot': status['slot'], 'status': status.get('status'), 'started_at': status.get('started_at'),
                     'finished_at': status.get('finished_at'), 'detail': status.get('detail'), 'providers': results,
                     'failures': status.get('failures', {}), 'active': active, 'plan_version': status.get('plan_version'), 'mode': mode})
    latest, timelines = {}, {}
    for row in rows:
        old_location = row['provider'] == 'google' and day >= TOKYO_SEARCH_START and not tokyo_context(row.get('search_context'))
        key = (row['provider'], row['id'], old_location)
        latest[key] = {key: value for key, value in row.items() if key not in ('answer', 'official_urls', 'quality', 'web_sources', 'buyer_query', 'web_observation_id')}
        if row.get('quality'):
            latest[key]['quality'] = {k: v for k, v in row['quality'].items() if k not in ('evidence', 'source_urls')}
        timeline = {k:row[k] for k in ('date','slot','hit','target_hit','position','citation_position','candidate_position','search_context','plan_version') if k in row}
        if row['provider'] == 'google-local':
            timeline['local_hyogo_confirmed'] = hyogo_local_context(row.get('search_context'))
            latest[key]['local_hyogo_confirmed'] = timeline['local_hyogo_confirmed']
        timelines.setdefault(key, []).append(timeline)
    for key, row in latest.items():
        row['history'] = timelines[key][-12:]
    daily = read(history / 'search-cycle' / day.isoformat() / 'status.json', {}) or {}
    if ga4 := daily.get('metrics', {}).get('ga4'):
        null_unobserved_ga4_metrics(ga4)
    zero_recorded_search_totals(daily.get('metrics') or {})
    current = [row for key, row in latest.items() if not key[2] and row['id'] in (MONITORED_QUESTION_IDS if row['kind'] == 'ai' else MONITORED_WEB_IDS)]
    legacy = [row for row in latest.values() if row not in current]
    verification = read(history / 'verification/web-ui-search-20261220/status.json', {}) or read(history / 'verification/regional-buyer-search-20261219/status.json', {}) or {}
    # 東京指定以降の現行Google集計は、東京のデバイス位置の確認済み結果だけ。過去の時刻別記録は保持する。
    comparable_rows = [row for row in rows if (
        (row['provider'] != 'google' or day < TOKYO_SEARCH_START or tokyo_context(row.get('search_context')))
        and (row['provider'] != 'google-local' or hyogo_local_context(row.get('search_context'))))]
    round_evaluations = round_reports.build(history, day, runs, comparable_rows, read=read, rank=observed_rank)
    current_results = round_reports.current(day, runs, comparable_rows, rank=observed_rank)
    focus_results = []
    for cluster in PRIORITY_INTENTS:
        focus = cluster['focus']
        for provider in (*WEB_DIRECT_PROVIDERS, 'web', *PROVIDERS):
            group = [row for row in comparable_rows if row['provider'] == provider and row['id'] in focus['web' if row['kind'] == 'web' else 'ai']]
            focus_results.append({'cluster': cluster['intent'], 'path': cluster['primaryPath'], 'provider': provider,
                                  'observed': len(group), 'hits': sum(row['hit'] for row in group) if group else None,
                                  'target_hits': sum(row['target_hit'] is True for row in group) if any(row['target_hit'] is not None for row in group) else None,
                                  'target_unconfirmed': sum(row['target_hit'] is None for row in group),
                                  'first': sum(row.get('position' if row['kind'] == 'web' else 'citation_position') == 1 for row in group) if group else None})
    regional_results = []
    for region in ('明石', '神戸', '兵庫県'):
        for provider in (*WEB_DIRECT_PROVIDERS, 'web', *PROVIDERS):
            group = [row for row in comparable_rows if row['provider'] == provider and region_label(row['query']) == region]
            ranked = [observed_rank(row) for row in group]
            checked = [rank for rank in ranked if rank is not None]
            regional_results.append({'region': region, 'provider': provider, 'observed': len(group),
                'hits': sum(row['hit'] for row in group) if group else None,
                'rank_checked': len(checked), 'unlisted': sum(not row['hit'] for row in group) if group else None,
                'top': sum(rank == 1 for rank in checked) if checked else None})
    competitor_candidates = summarize_competitors(row for row in observations(history, origin, day, root, days=30)
        if (row['provider'] != 'google' or day < TOKYO_SEARCH_START or tokyo_context(row.get('search_context')))
        and (row['provider'] != 'google-local' or hyogo_local_context(row.get('search_context'))))
    return {'date': day.isoformat(), 'web_conditions': 'fresh-signed-out', 'google_search_city': '東京' if day >= TOKYO_SEARCH_START else None, 'google_location_conditions': ['no-override', 'simulated-device'] if day >= TOKYO_SEARCH_START else ['no-override'], 'scheduled_hours': list(search_hours(day)), 'runs': runs, 'google_hours': {provider: [hour for hour in search_hours(day) if provider in google_conditions(day, hour)] for provider in ('google', 'google-local')},
            'location_comparisons': [row for row in comparisons if row['date'] == day.isoformat()], 'location_trend': location_trend(comparisons), 'round_evaluations': round_evaluations, 'current_results': current_results,
            'plan': {'version': plan_version_for(day), 'questions': question_plan, 'web_queries': web_plan,
                     'microsoft': {'scheduled_hour': DAILY_HOUR, 'bing_queries': list(bing_fixed_for(day)), 'copilot_questions': [*COPILOT_FIXED, *([brand_service_review.QUESTION_ID] if day >= BRAND_DAILY_START else [])]}},
            'aio_quality': summarize_quality([row for row in all_rows if row['kind'] == 'ai'], planned_ai),
            'brand_service_review': brand_service_review.summary(history, day, root),
            'competitor_candidates_window_days': 30,
            'competitor_candidates': competitor_candidates, 'competitor_review_queue': review_queue(competitor_candidates),
            'ranking_pages': ranking_pages.summary(history, day),
            'top_pages': daily_top_pages.summary(history, day),
            'focus_results': focus_results, 'regional_results': regional_results, 'regional_gsc': regional_gsc_positions(history, origin, day), 'latest': current, 'legacy_latest': legacy, 'verification': verification, 'improvement': daily}


def daily_candidates(history, origin, day, analysis, ready, root=ROOT):
    """同じ質問2回以上の観測・登録済みURLから改善根拠を抽出。Web・閲覧・検索実績を照合。"""
    records = [row for row in observations(history, origin, day, root, days=7, current_plan_only=True)
               if row['id'] in (BUYER_QUESTION_IDS if row['kind'] == 'ai' else BUYER_WEB_IDS)
               and (row['provider'] != 'google-local' or hyogo_local_context(row.get('search_context')))]
    registered = [row for row in records if (started := ready.get(origin + row['path'])) and row['at'] >= started and row['date'] <= day.isoformat()]
    candidates = []
    positions = {row['region']: row for row in regional_gsc_positions(history, origin, day)}
    for group in repeated_misses(registered):
        row = group[-1]
        identifier, path = row['id'], row['path']
        related = [r for r in records if r['path'] == path]
        comparison = []
        for kind in ('ai','web'):
            sample = [r for r in related if r['kind'] == kind]
            comparison.append({'kind': kind, 'observed': len(sample), 'hits': sum(r['hit'] for r in sample) if sample else None})
        metrics = aggregate_metrics(analysis, path)
        traffic = next((r for r in analysis.get('traffic', []) if r.get('path') == path), {})
        candidates.append({'scope':'aio' if row['kind']=='ai' else 'web', 'path': path, 'question_id': identifier,
                           'reason': ('同じ依頼先探索で2回続けて取得範囲に公式URLなし' if not any(r['hit'] for r in group)
                                      else '同じ依頼先探索で2回とも先頭の確認なし（取得範囲に不在または先頭以外）'), 'purpose': 'buyer-discovery',
                           'rank_gap': any(r['hit'] for r in group), 'region': region_label(row['query']),
                           'registered_since': ready[origin + path],
                           'observations': [{'provider': r['provider'], 'question_id': identifier,'question': r['query'],
                                             'observed_on': r['date'],
                                             'target_cited': r['target_hit'], 'official_hit': r['hit'], 'official_urls':r['official_urls'],
                                             'answer':r.get('answer') or '検索結果の冒頭: '+ '、'.join(r.get('leading', [])),
                                             **({'quality': r['quality']} if r.get('quality') else {
                                                 'position': r.get('position'), 'position_kind': r.get('position_kind'),
                                                 'result_count': r.get('result_count'), 'search_context': r.get('search_context')})}
                                            for r in group],
                           'combined': {'search': comparison, 'metrics': metrics, 'regional_search_console': positions.get(region_label(row['query']), {}),
                                        'traffic': {k: traffic[k] for k in ('views','seconds_per_view','sessions','engaged_sessions') if k in traffic}}})
    if candidates:
        competitor_history = list(observations(history, origin, day, root, days=30))
        for candidate in candidates:
            reviewed = competitor_findings_for(competitor_history, candidate['question_id'], candidate['path'])
            if reviewed:
                candidate['competitor_findings'] = reviewed
    return candidates + brand_service_review.candidates(history, day, list(observations(history, origin, day, root, days=1)), root)


def repeated_misses(rows):
    """同じ媒体・同じ質問の最新2時間帯で未掲載、または確認済みの順位が2番以降の観測を返す。"""
    grouped = {}
    for row in rows:
        grouped.setdefault((row['provider'], row['id'], row['path']), {})[(row['date'], row['slot'])] = row
    for observations_by_slot in grouped.values():
        slots = sorted(observations_by_slot)[-2:]
        group = [observations_by_slot[slot] for slot in slots]
        if len(group) != 2 or group[0].get('plan_version') != group[1].get('plan_version'):
            continue
        if group[0].get('provider') in WEB_DIRECT_PROVIDERS:
            contexts = [row.get('search_context') for row in group]
            if (not all(clean_web_context(context, group[0]['provider']) for context in contexts)
                    or contexts[0] != contexts[1] or group[0].get('query') != group[1].get('query')
                    or not all(type(row.get('result_count')) is int and row['result_count'] > 0 for row in group)
                    or group[0]['result_count'] != group[1]['result_count']):
                continue
        if any(group[0].get('quality', {}).get(key) != group[1].get('quality', {}).get(key)
               for key in ('model', 'instruction_version')):
            continue
        def miss(row):
            quality = row.get('quality')
            if not quality:
                return not row['hit'] or (observed_rank(row) or 0) > 1
            if quality['coverage'] != 'complete' or quality['branded'] or quality.get('confounded'):
                return False
            absent = not row['hit'] and quality['mention'] is False and quality['citation'] is False
            return absent or (observed_rank(row) or 0) > 1
        if all(miss(row) for row in group):
            yield group


def null_unobserved_ga4_metrics(ga4):
    """保存済みの旧集計も、取得日がゼロなら各指標を未取得にする。"""
    for period, missing in (('current', 'missing'), ('previous', 'previous_missing')):
        if len(ga4.get(missing) or []) == 7 and isinstance(ga4.get(period), dict):
            ga4[period] = dict.fromkeys(ga4[period])


def zero_recorded_search_totals(metrics):
    """全日を取得済みで行がない期間は、未取得ではなく記録0件とする。保存済みの旧集計にも使う。"""
    for key in ('overall', 'generativeAi'):
        entry = metrics.get(key) or {}
        for period, missing in (('current', 'missing'), ('previous', 'previous_missing')):
            if entry.get(missing) == [] and f'{period}_total' in entry and entry[f'{period}_total'] is None:
                entry[f'{period}_total'] = [0, 0]


def aggregate_metrics(analysis, path):
    """集計の欠測をゼロにしない。ページ、利用者、相談導線の前後を同時に比較する。"""
    result = {}
    for key in ('overall', 'generativeAi', 'ga4', 'queries'):
        scope = analysis.get('scopes', {}).get(key, {})
        entry = {'end': scope.get('end'), 'missing': scope.get('missing'), 'previous_missing': scope.get('previous_missing')}
        for period in ('current', 'previous'):
            data = scope.get(period, {})
            if key == 'ga4':
                entry[period] = {
                    'page': data.get('pages', {}).get(path),
                    'sessions': data.get('sessions'), 'new_users': data.get('new_users'),
                    'active_users_daily_average': data.get('active_users_daily_average'),
                    'contact_link': data.get('link_rates', {}).get('/ / interest_view_home_contact'),
                    'form_link': data.get('link_rates', {}).get('/ / interest_view_home_form'),
                    'form_clicks': data.get('form_clicks'),
                    'form_referrals': data.get('form_referrals'),
                    'form_via_contact': data.get('form_via_contact'),
                    'form_referral_days': data.get('form_referral_days', 0),
                    'form_referral_full_days': data.get('form_referral_full_days', 0),
                    'contact_events': {k: v for k, v in data.get('events', {}).items() if 'contact' in k or 'consult' in k},
                }
            else:
                entry[period] = data.get(path)
                if key in ('overall','generativeAi'):
                    measured = [v for v in data.values() if isinstance(v,(tuple,list)) and len(v)==2 and all(isinstance(x,(int,float)) for x in v)]
                    entry[f'{period}_total'] = [sum(v[i] for v in measured) for i in (0,1)] if measured else None
        if key == 'ga4':
            null_unobserved_ga4_metrics(entry)
        result[key] = entry
    zero_recorded_search_totals(result)
    return result


JUDGMENT_DAYS = 7


def recent_judgments(history, day):
    """見送り・不採用と判断した記録。ページを更新した後は、更新前の判断を数えない。"""
    updated = {}
    for row in history:
        if row.get('status') == 'updated' and row.get('path'):
            updated[row['path']] = max(updated.get(row['path'], ''), row.get('recorded_at') or '')
    since = (day - timedelta(days=JUDGMENT_DAYS - 1)).isoformat()
    return [row for row in history if row.get('status') in ('skipped', 'rejected') and row.get('recommendation_id')
            and since <= (row.get('period_end') or '') <= day.isoformat()
            and (row.get('recorded_at') or '') > updated.get(row.get('path'), '')]


def select_improvement(candidates, signals, analysis, history=(), day=None, pointed=()):
    """相談導線の実測後退、本人指定の重点語、優先地域と証拠の一致を踏まえて採用理由を決める。

    同じ日に判断済みのページと、7日以内に判断済みの候補は後ろへ回す。除外はしないので、ほかに候補がなければ再び選ぶ。
    pointed は、上位10ページの分析で両AIが合うと判断した点がまだ反映されていないページ。
    """
    judged = recent_judgments(history, day) if day else []
    # 1つのページの説明文は候補が違っても同じ文なので、同じ日の判断は候補ではなくページと変更種別で数える。
    def judged_today(target):
        return sum(row['period_end'] == day.isoformat() and row.get('path') == target['path']
                   and (row['recommendation_id'] == 'cta-home') == (target['scope'] == 'ga4') for row in judged)
    scores = []
    for index, target in enumerate(candidates):
        path = target['path']
        scopes = {row['scope'] for row in signals if row['path'] == path}
        scopes.update(row['scope'] for row in analysis.get('opportunities', []) if row['path'] == path)
        traffic = next((r for r in analysis.get('traffic', []) if r.get('path') == path), {})
        seconds = traffic.get('seconds_per_view')
        if isinstance(traffic.get('views'), (int,float)) and traffic['views'] >= 30 and isinstance(seconds, (int,float)) and seconds < 15:
            scopes.add('engagement')
        identifier = target.get('question_id')
        focus_id = FOCUS_BY_ID.get(identifier)
        priority = focus_rank(identifier)
        primary_goal = identifier in RANKING_WEB_IDS or identifier in RANKING_QUESTION_IDS
        region = target.get('source', {}).get('region')
        region_priority = {'明石': 0, '兵庫県': 0, '神戸': 1}.get(region, 2)
        repeated = (judged_today(target), sum(row['recommendation_id'] == target.get('id') for row in judged))
        # 相談導線の後退を最優先に保ち、その次に、決めたまま反映していない点のあるページを選ぶ。
        waiting_point = path in pointed and target['scope'] != 'ga4'
        urgent = 2 if target['scope'] == 'ga4' and not repeated[1] else int(waiting_point)
        reason = {'basis': sorted(scopes), 'top_page_points': waiting_point, 'judged': {'page_today': repeated[0], 'candidate_recent': repeated[1]}, 'metrics': aggregate_metrics(analysis, path), 'focus': focus_id, 'region': region, 'primary_goal': primary_goal,
                  'explanation': '実際の相談導線の低下を優先し、次に、上位10ページの分析で決めた反映点が残っているページを選びます。根拠のある検索改善候補は本人指定の業務効率化2語と対応AI質問を最重点にし、次いで明石・兵庫県、神戸、その他の順に、根拠の一致件数と検索意図を確認します。同じ日に判断済みのページと最近判断済みの候補は、ほかの候補の後に回します。'}
        scores.append(((-repeated[0], urgent, -repeated[1], target['scope'] == 'ga4', primary_goal, -region_priority, len(scopes), -priority, -index), target, reason))
    _, target, reason = max(scores, key=lambda row: row[0])
    return target, reason
