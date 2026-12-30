"""画面の自動検索を止めるまで（2026-12-26）の回の記録を読んで集計し、改善する1件を選ぶ。新しい検索は行わない。"""
import csv
from datetime import date, timedelta
import json
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import urlsplit

from aio_observations import questions, QUESTION_ROUTES, BUYER_QUESTION_IDS, reusable, answer_urls, official
from aio_quality import evaluate, unresolved_link, numbered_candidate_rank
from aio_quality_review import apply_recorded_review
import brand_service_review
import daily_top_pages
import official_signals
import ranking_pages
import round_reports
import search_practices

from aio_competitor import web_quality
from knowledge import ROOT
from monitor_common import PRIVATE, read_json
from owner_interview import fingerprint
from ai_review import included_allowance, subscription_env
from operating_schedule import SCREEN_SEARCH_STOP, TOKYO_SEARCH_START, review_hours, review_minute


def web_catalog(root=ROOT):
    with (root / 'tools/aio/senpai-lab-検索語.csv').open(newline='', encoding='utf-8-sig') as stream:
        rows = list(csv.DictReader(stream))
    catalog = {row['検索ID']: row for row in rows}
    if len(catalog) != len(rows) or not rows:
        raise ValueError('Web検索IDは一意にしてください')
    return catalog


def ranking_goals(root=ROOT):
    """本人指定の最重点の検索語と、企業が困りごとをそのまま入力する検索語。どちらも観測IDと検索意図に対応させる。"""
    data = json.loads((root / 'site/src/data/search-intents.json').read_text(encoding='utf-8'))
    catalog = web_catalog(root)
    focused = {identifier for cluster in data['clusters'] for identifier in cluster.get('focus', {}).get('web', [])}
    goals, trouble = data['rankingGoals']['web'], data['troubleWeb']['terms']
    for rows in (goals, trouble):
        if not isinstance(rows, list) or not rows or len(set(rows)) != len(rows):
            raise ValueError('検索語の目標の設定を確認してください')
    if not set(goals) <= set(catalog) & focused:
        raise ValueError('最重点の検索語が、重点の検索意図にありません')
    if set(trouble) & focused:
        raise ValueError('困りごとの検索語が重点の検索語と重複しています')
    for identifier in trouble:
        row = catalog.get(identifier)
        if row is None or not any(row['検索語'] in cluster['queries'] and row['照合先'] in (cluster['primaryPath'], *cluster['relatedPaths'])
                                  for cluster in data['clusters']):
            raise ValueError(f'困りごとの検索語と検索意図の対応がありません: {identifier}')
    return {'web': tuple(goals), 'trouble': frozenset(trouble)}


def priority_intents(root=ROOT):
    """公開する検索意図と観測IDを照合し、編集・観測で共通の優先方針を使う。"""
    data = json.loads((root / 'site/src/data/search-intents.json').read_text(encoding='utf-8'))
    web, ai = web_catalog(root), questions(root)
    cluster_ids = [cluster['id'] for cluster in data['clusters']]
    if data.get('version') != 1 or len(set(cluster_ids)) != len(cluster_ids):
        raise ValueError('検索意図の版とクラスタIDを確認してください')
    clusters = [cluster for cluster in data['clusters'] if 'focus' in cluster]
    seen = {'web': set(), 'ai': set()}
    for cluster in clusters:
        focus = cluster['focus']
        paths = {cluster['primaryPath'], *cluster['relatedPaths']}
        if not focus['goal'].strip() or focus['purpose'] not in ('consultation', 'recognition'):
            raise ValueError(f"重点検索意図の目的を確認してください: {cluster['id']}")
        for kind, catalog in [('web', web), ('ai', ai)]:
            for identifier in focus[kind]:
                if identifier not in catalog or identifier in seen[kind]:
                    raise ValueError(f'重点観測IDを確認してください: {identifier}')
                row = catalog[identifier]
                target = row['照合先'] if kind == 'web' else QUESTION_ROUTES.get(identifier)
                if target not in paths or (kind == 'web' and row['検索語'] not in cluster['queries']):
                    raise ValueError(f'重点観測と検索意図の対応がありません: {identifier}')
                if kind == 'ai' and (identifier in BUYER_QUESTION_IDS) != (focus['purpose'] == 'consultation'):
                    raise ValueError(f'AI質問の相談・認知区分を確認してください: {identifier}')
                seen[kind].add(identifier)
    return clusters


PRIORITY_INTENTS = priority_intents()
RANKING_GOALS = ranking_goals()
FOCUSED_WEB_IDS = frozenset(identifier for cluster in PRIORITY_INTENTS for identifier in cluster['focus']['web'])
REFERENCE_WEB_IDS = (frozenset({'S137', 'S138', 'S141', 'S142', 'S143', 'S144', 'S146'}) - FOCUSED_WEB_IDS) | frozenset(
    identifier for cluster in PRIORITY_INTENTS if cluster['focus']['purpose'] == 'recognition' for identifier in cluster['focus']['web'])
BUYER_WEB_IDS = (frozenset(f'S{i:03}' for i in range(99, 137)) | {'S041', 'S139', 'S140', 'S145'} |
                 frozenset(f'S{i:03}' for i in range(182, 192)) | FOCUSED_WEB_IDS) - REFERENCE_WEB_IDS
TROUBLE_WEB_IDS = RANKING_GOALS['trouble']
# 相談先を探す人の検索語。過去の回で、掲載されたかを集計する対象。
# 自動検索の停止後に重点語を入れ替えても、当時の改善対象の記録を保つ。
ARCHIVED_WEB_IDS = frozenset(f'S{i:03}' for i in range(232, 254)) | {'S195', 'S225', 'S229', 'S230', 'S261', 'S269', 'S272'}
IMPROVEMENT_WEB_IDS = BUYER_WEB_IDS | TROUBLE_WEB_IDS | ARCHIVED_WEB_IDS
# 2026-12-24の本人の指示で決めた条件。Google検索・Google AIモード・Bingはログインなし、次の4媒体は仕事用Chromeのログイン状態で行う。
SIGNED_IN_PROVIDERS = ('chatgpt-web', 'gemini-web', 'claude-web', 'grok-web')
# Google AIモードをログインなしに変えた日。この日から、AIモードはログインした状態の過去の結果とは別に集計する。
SIGNED_OUT_START = date(2026, 12, 25)
BROWSER_PROVIDERS = (*SIGNED_IN_PROVIDERS, 'google-ai-mode')
# 作業用の判断・評価だけに使うコマンド。検索の観測には使わない。
CLI_PROVIDERS = ('claude', 'codex', 'grok', 'gemini')
WEB_DIRECT_PROVIDERS = ('google-local', 'google', 'bing')
# 過去の記録を読むための一覧。Copilotと、Web画面とは条件が違うコマンドは観測をやめた。
PROVIDERS = (*BROWSER_PROVIDERS, 'copilot-web', *CLI_PROVIDERS)
CONFIG = 'search-cycle.json'
# 媒体ごとのログイン状態を記録し、確かめるようになった回の印。
SIGNED_OUT_VERSION = '-signed-out'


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


def saved_record(path, *, web):
    """保存済みの検索1件を読む。辞書でない、質問文・検索語が空など形が違うものと、行き先を確かめられない結果を含むものは、記録なし（欠測）としてNoneを返す。中身は変えずに返す（観測の識別子を、原記録から計算するため）。"""
    record = read_json(path)
    required = ('query_id', 'query', 'observed_at') if web else ('質問ID', '質問')
    if (not isinstance(record, dict) or not all(isinstance(record.get(key), str) and record[key].strip() for key in required)
            or not isinstance(record.get('search_context') or {}, dict) or not isinstance(record.get('取得終了') or '', str)):
        return None
    if web and not (isinstance(record.get('results'), list) and all(
            isinstance(item, dict) and web_address(item.get('url')) and isinstance(item.get('title'), (str, type(None))) for item in record['results'])):
        return None
    return record


def settings(private=PRIVATE):
    data = read_json(private / CONFIG, {})
    return data if isinstance(data, dict) else {}


def folder_for(history, day, hour):
    return history / 'aio/intraday' / day.isoformat() / f'{hour:02d}'


def web_address(url):
    """検索結果の行き先として扱えるURLか。httpかhttpsで、ホストがあるものに限る。"""
    try:
        return isinstance(url, str) and urlsplit(url).scheme in ('http', 'https') and bool(urlsplit(url).hostname)
    except ValueError:
        return False


def clean_web_context(context, provider):
    """通常検索の順位として扱えるのは独立した未ログインの観測だけ。"""
    if not isinstance(context, dict):
        return False
    # シークレットウィンドウは、ほかのシークレット画面がない状態で1語ごとに開き直した記録だけを受理する。
    isolated = (context.get('initial_cookie_count') == 0 and context.get('cache_disabled') is True
                if context.get('session') == 'fresh-browser-context'
                else context.get('session') == 'work-chrome-incognito' and context.get('session_isolated') is True
                and (provider in ('google-local', 'bing') or provider == 'google' and context.get('city_requested') == '東京'))
    return (isolated and context.get('account') == 'signed-out' and context.get('query_confirmed') is True
            and context.get('language_requested') == 'ja' and context.get('region_requested') == 'jp'
            and context.get('personalization') == ('disabled-requested' if provider in ('google', 'google-local') else 'fresh-session'))


def signed_out_context(context):
    """検索の画面を、1問ごとに開き直したシークレットウィンドウで、未ログインと確かめて観測した記録か。"""
    return (isinstance(context, dict) and context.get('session') == 'work-chrome-incognito' and context.get('session_isolated') is True
            and context.get('account') == 'signed-out' and context.get('query_confirmed') is True)


def signed_in_context(context):
    """仕事用Chromeのログイン状態で、1問ごとに新しい会話を開いて観測した記録か。"""
    return (isinstance(context, dict) and context.get('session') == 'work-chrome-profile'
            and context.get('account') == 'signed-in' and context.get('query_confirmed') is True)


def ai_context_ok(provider, context):
    """媒体ごとに決めたログイン状態で観測した記録か。観測をやめた媒体は、どの状態でも認めない。"""
    if provider in SIGNED_IN_PROVIDERS:
        return signed_in_context(context)
    return provider in BROWSER_PROVIDERS and signed_out_context(context)


def requires_session_proof(folder):
    """この回のAIの記録に、ログイン状態の確認が必要か。状態ファイルが読めない新しい日付の回でも、確認のない記録を受理しない。"""
    status = read_json(folder / 'status.json', {})
    version = status.get('plan_version') if isinstance(status, dict) else None
    if isinstance(version, str) and version:
        return SIGNED_OUT_VERSION in version
    return bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}', folder.parent.name)) and folder.parent.name >= SIGNED_OUT_START.isoformat()


def observed_ai_record(path, row):
    """質問と条件が一致し、回答を取得できた保存済み観測か。"""
    provider = path.stem.removesuffix(f"-{row['質問ID']}")
    record = saved_record(path, web=False)
    return record is not None and reusable(path, row) and (not requires_session_proof(path.parent) or ai_context_ok(provider, record.get('search_context')))


def current_condition(row, day):
    """その日の集計に使う条件で観測した結果か。条件を変える前の結果は、別の記録として残す。"""
    if row['provider'] == 'google':
        return day < TOKYO_SEARCH_START or tokyo_context(row.get('search_context'))
    if row['provider'] in WEB_DIRECT_PROVIDERS or day < SIGNED_OUT_START:
        return True
    if row['provider'] in SIGNED_IN_PROVIDERS:
        # この4媒体は以前からログイン状態で観測していた。条件を書いていない過去の記録とも続けて比べる。
        return (row.get('search_context') or {}).get('account') != 'signed-out'
    return ai_context_ok(row['provider'], row.get('search_context'))


def observation_condition(row):
    """続けて比べてよい観測の条件。ログイン状態・場所を確認できない観測はNoneとし、どの観測とも同じ条件とみなさない。"""
    context, provider = row.get('search_context'), row['provider']
    if not (clean_web_context(context, provider) if provider in WEB_DIRECT_PROVIDERS else ai_context_ok(provider, context)):
        return None
    quality = row.get('quality') or {}
    return row.get('query'), json.dumps(context, ensure_ascii=False, sort_keys=True), quality.get('model'), quality.get('instruction_version')


def comparable(row, day):
    """掲載数・順位を比べてよい結果か。位置指定なしのGoogleは、兵庫県内の表示を確認できたものに限る。"""
    return current_condition(row, day) and (row['provider'] != 'google-local' or hyogo_local_context(row.get('search_context')))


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
    status = read_json(folder / 'status.json', {})
    version = status.get('plan_version') if isinstance(status, dict) else None
    if isinstance(version, str) and version:
        return '-tokyo-device' not in version or tokyo_context(context)
    # 新しい日付の定点で状態ファイルが欠損・破損しても、位置未確認を受理しない。
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', folder.parent.name) and folder.parent.name >= TOKYO_SEARCH_START.isoformat():
        return tokyo_context(context)
    return True


def observed_web_record(path, row):
    """IDと検索語（row にあるとき）が一致し、結果を取得できた保存済み観測だけを使う。"""
    record = saved_record(path, web=True)
    if record is None:
        return None
    is_bing = path.name.startswith('bing-')
    record_bing = record.get('provider') in ('bing', 'Bing通常検索（ブラウザ実画面）')
    if is_bing != record_bing:
        return None
    provider = path.stem.rsplit('-', 1)[0]
    if provider == 'google-local' and record.get('provider') != 'google-local':
        return None
    if provider in WEB_DIRECT_PROVIDERS and not valid_web_context(record.get('search_context'), provider, path.parent):
        return None
    if (record.get('status') == 'observed'
            and record['query_id'] == row['検索ID'] and record['query'] == row.get('検索語', record['query'])
            and record['results']
            # 題名がすべて空のBingの記録は、結果が画面に表示されていない（2026-12-23・24）。掲載なしの根拠にしない。
            and (not is_bing or any((item.get('title') or '').strip() for item in record['results']))
            and (record.get('official_link_observed') is True
                 or not any(unresolved_link(item['url']) for item in record['results']))):
        return record
    return None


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
    if provider != 'grok':
        return False, f'{provider} CLIは定期処理で使わない'
    # Grokの既存OAuthログインのみ。APIキー環境は共通のsubscription_envで除去する。
    auth = read_json(Path.home() / '.grok/auth.json', {})
    oauth = isinstance(auth, dict) and any(key.startswith('https://auth.x.ai::') for key in auth)
    return oauth, 'Grok OAuth認証（残量はCLIが提供しないため利用制限応答で停止）' if oauth else 'GrokのOAuth認証を確認できません'


def allowed(provider, config):
    try:
        return cli_allowed(provider, config)
    except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
        return False, '通常利用枠の確認に失敗'


def missing_queries(folder, status, qs, ws):
    """予定した検索のうち、取得を確かめられなかった質問・検索語を媒体ごとに返す。"""
    missing = {provider: [qid for qid in identifiers if qid not in qs or not observed_ai_record(folder / f'{provider}-{qid}.json', qs[qid])]
               for provider, identifiers in status.get('provider_questions', {}).items()}
    missing.update({provider: [sid for sid in identifiers if sid not in ws or observed_web_record(folder / f'{provider}-{sid}.json', ws[sid]) is None]
                    for provider, identifiers in status.get('web_provider_queries', {}).items()})
    return {provider: identifiers for provider, identifiers in missing.items() if identifiers}


def round_records(history, origin, day, *, days=7):
    start = day - timedelta(days=days-1)
    for path in sorted((history / 'aio/intraday').glob('*/*/status.json')):
        status = read_json(path, {}) or {}
        if not isinstance(status, dict) or status.get('origin') != origin or not start.isoformat() <= status.get('date', '') <= day.isoformat():
            continue
        yield path.parent, status


def candidate_position(answer, origin):
    """明示された候補番号・候補名・同じ段の公式URLからのみ候補順を確かめる。"""
    return numbered_candidate_rank(answer, origin)


def observed_rank(row):
    """通常検索の取得順と、AIの明示された候補順を混同しない。"""
    position = row.get('position' if row.get('kind') == 'web' else 'candidate_position')
    return position if type(position) is int and position > 0 else None


def observations(history, origin, day, root=ROOT, days=7, *, include_partial=False, recorded=False):
    """非公開の原記録から、判定できた検索だけを媒体・質問・日時別に返す。
    recorded は、観測した時点の質問文・検索語・照合先のまま読む。一覧の編集を観測の変化とみなさないため、版と再検討に使う。"""
    rounds = list(round_records(history, origin, day, days=days))
    if not rounds:
        return
    qs, ws = questions(root), web_catalog(root)
    for folder, status in rounds:
        targets = status.get('targets', {}) if recorded else {}
        for provider in status.get('providers', []):
            for qid in status.get('provider_questions', {}).get(provider, status.get('questions', [])):
                path = folder / f'{provider}-{qid}.json'
                if qid not in qs and not recorded:
                    continue
                record = saved_record(path, web=False)
                if record is None or record.get('質問ID') != qid or not recorded and record.get('質問') != qs[qid]['質問']:
                    continue
                if (provider == 'copilot-web') != (record.get('AI') == 'copilot-web'):
                    continue
                if SIGNED_OUT_VERSION in (status.get('plan_version') or '') and not ai_context_ok(provider, record.get('search_context')):
                    continue
                quality = apply_recorded_review(history, evaluate(record, origin))
                if quality['coverage'] != 'complete' and not (include_partial and quality['coverage'] == 'partial'):
                    continue
                answer = record['回答']
                urls = answer_urls(answer)
                official_urls = [u for u in urls if official(u, origin)]
                target = targets.get(qid) or QUESTION_ROUTES.get(qid, '不明')
                yield {'provider': provider, 'kind': 'ai', 'id': qid, 'query': record.get('質問'), 'path': target,
                       'date': status['date'], 'slot': status['slot'], 'plan_version': status.get('plan_version'), 'at': record.get('取得終了') or status['started_at'],
                       'hit': bool(official_urls), 'target_hit': any(urlsplit(u).path.rstrip('/') == target.rstrip('/') for u in official_urls),
                       'citation_position': urls.index(official_urls[0]) + 1 if official_urls else None,
                       'candidate_position': candidate_position(answer, origin) if quality['candidate'] is True and not quality['branded'] else None,
                       'mentioned': quality['mention'], 'quality': quality, 'search_context': record.get('search_context'),
                       'official_urls': official_urls[:8], 'answer': answer[:4000]}
        for provider, identifiers in status.get('web_provider_queries', {mode: status.get('web_queries', []) for mode in ('web', 'google')}).items():
            for sid in identifiers:
                path = folder / f'{provider}-{sid}.json'
                row = {'検索ID': sid} if recorded else ws.get(sid)
                record = observed_web_record(path, row) if row else None
                if record is None:
                    continue
                target = targets.get(sid) or ws.get(sid, {}).get('照合先', '不明')
                shown = [row for row in record.get('results', []) if official(row['url'], origin)]
                urls = [row['url'] for row in shown]
                target_hit = any(row.get('page_confirmed') is not False and urlsplit(row['url']).path.rstrip('/') == target.rstrip('/') for row in shown)
                if not target_hit and any(row.get('page_confirmed') is False for row in shown):
                    target_hit = None  # 公式サイトの表示は確認できたが、どのページかは確認できない。
                web_review = apply_recorded_review(history, web_quality(record, origin))
                yield {'provider': provider, 'kind': 'web', 'id': sid, 'query': record['query'], 'path': target,
                       'date': status['date'], 'slot': status['slot'], 'plan_version': status.get('plan_version'), 'at': record['observed_at'],
                       'hit': bool(urls), 'target_hit': target_hit,
                       'position': record.get('first_position'), 'result_count': record.get('displayed_source_count'),
                       'position_kind': 'retrieved-link-order', 'official_urls': urls[:8], 'leading': [row.get('title') or '' for row in record.get('results', [])[:3]],
                       'overview_seen':record.get('overview_seen'),'overview_hit':record.get('overview_official_link_observed'),
                       'search_context': record.get('search_context') if provider in WEB_DIRECT_PROVIDERS else None,
                       'buyer_query': sid in IMPROVEMENT_WEB_IDS, 'web_sources': web_review['source_urls'], 'web_observation_id': web_review['observation_id']}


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
        observed = read_json(path, {}) or {}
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


def results_version(rows):
    """1つの回の観測の版。rows は、観測した時点の質問・検索語・照合先のまま読んだもの（observations の recorded）。質問・媒体・回答の本文・掲載結果・検索の条件のどれかが変わると、別の版になる。
    後からの照合で書き換わる値（quality と、掲載先の確認結果）と、回答から導く候補の順位は、照合のたびに評価をやり直さないよう含めない。"""
    keys = ('provider', 'id', 'query', 'answer', 'hit', 'target_hit', 'position', 'citation_position', 'result_count', 'leading',
            'overview_seen', 'overview_hit', 'search_context')
    return fingerprint(sorted(fingerprint({**{key: row.get(key) for key in keys}, 'results': [source['url'] for source in row.get('web_sources', [])]})
                              for row in rows))


def summarize(history, origin, day, root=ROOT):
    """管理画面と改善の判断に渡す1日分のまとめ。自動検索の記録は、回ごとの集計と、媒体ごとの最後の結果だけにする。"""
    # 過去の順位表は検索停止日で固定する。毎朝の公式集計・評価日だけが先へ進む。
    last_search = min(day, SCREEN_SEARCH_STOP.date())
    recorded = {}
    for row in observations(history, origin, last_search, root, include_partial=True, recorded=True):
        recorded.setdefault((row['date'], row['slot']), []).append(row)
    rows = list(observations(history, origin, last_search, root))
    runs = []
    for _, status in round_records(history, origin, last_search):
        matching = [row for row in rows if row['date'] == status['date'] and row['slot'] == status['slot']]
        results = []
        web_plan_by_provider = status.get('web_provider_queries', {mode: status.get('web_queries', []) for mode in ('web', 'google')})
        for provider in (*status.get('providers', PROVIDERS), *web_plan_by_provider):
            group = [r for r in matching if r['provider'] == provider]
            expected = len(status.get('provider_questions', {}).get(provider, status.get('questions', []))) if provider in PROVIDERS else len(web_plan_by_provider[provider])
            results.append({'provider': provider, 'planned': expected, 'observed': len(group), 'hits': sum(r['hit'] for r in group) if group else None})
        runs.append({'date': status['date'], 'slot': status['slot'], 'status': status.get('status'), 'started_at': status.get('started_at'),
                     'finished_at': status.get('finished_at'), 'detail': status.get('detail'), 'providers': results,
                     'version': results_version(recorded.get((status['date'], status['slot']), [])),
                     'plan_version': status.get('plan_version'), 'mode': status.get('mode', 'routine')})
    # 過去の回の結果は、その回の条件で数える。条件を変える前の回を、取得0件と表示しない。
    round_rows = [row for row in rows if comparable(row, date.fromisoformat(row['date']))]
    # 最後の結果には、今と違うログイン状態で観測したAIモードと、観測をやめた媒体の回を使わない。
    current_runs = [run if day < SIGNED_OUT_START or SIGNED_OUT_VERSION in (run['plan_version'] or '')
                    else {**run, 'providers': [row for row in run['providers'] if row['provider'] in (*WEB_DIRECT_PROVIDERS, *SIGNED_IN_PROVIDERS)]} for run in runs]
    daily = read_json(history / 'search-cycle' / day.isoformat() / 'status.json', {}) or {}
    if ga4 := daily.get('metrics', {}).get('ga4'):
        null_unobserved_ga4_metrics(ga4)
    zero_recorded_search_totals(daily.get('metrics') or {})
    return {'date': day.isoformat(), 'review_hours': list(review_hours(day)), 'review_minute': review_minute(day),
            'official': official_signals.latest(history, day), 'improvement': daily,
            'regional_gsc': regional_gsc_positions(history, origin, day),
            'brand_service_review': brand_service_review.summary(history, day, root),
            'ranking_pages': ranking_pages.summary(history, day),
            'top_pages': daily_top_pages.summary(history, day),
            'search_practices': search_practices.summary(history),
            'runs': runs, 'round_evaluations': round_reports.build(history, day, runs, round_rows, rank=observed_rank),
            'signed_out_since': SIGNED_OUT_START.isoformat(),
            'current_results': round_reports.current(last_search, current_runs, [row for row in rows if comparable(row, last_search)], rank=observed_rank)}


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


def select_improvement(candidates, analysis, history=(), day=None, pointed=()):
    """相談導線の実測後退、反映を決めた点、実績の根拠の数を踏まえて、改善する1件と理由を決める。

    同じ日に判断済みのページと、7日以内に判断済みの候補は後ろへ回す。除外はしないので、ほかに候補がなければ再び選ぶ。
    pointed は、他社ページの分析で両AIが合うと判断した点がまだ反映されていないページ。
    """
    judged = recent_judgments(history, day) if day else []
    # 更新の前後28日を比べている間に同じページをまた変えると、どちらの変更の効果か分からなくなる。
    measuring = {row.get('path') for row in history if row.get('status') == 'updated'
                 and (row.get('period_end') or '') > (day - timedelta(days=official_signals.WINDOW)).isoformat()} if day else set()
    # 1つのページの説明文は候補が違っても同じ文なので、同じ日の判断は候補ではなくページと変更種別で数える。
    def judged_today(target):
        return sum(row['period_end'] == day.isoformat() and row.get('path') == target['path']
                   and (row['recommendation_id'] == 'cta-home') == (target['scope'] == 'ga4') for row in judged)
    scores = []
    for index, target in enumerate(candidates):
        path = target['path']
        measured = target.get('source', {}).get('kind') != 'rotation'
        scopes = {row['scope'] for row in analysis.get('opportunities', []) if row['path'] == path}
        traffic = next((r for r in analysis.get('traffic', []) if r.get('path') == path), {})
        seconds = traffic.get('seconds_per_view')
        if isinstance(traffic.get('views'), (int,float)) and traffic['views'] >= 30 and isinstance(seconds, (int,float)) and seconds < 15:
            scopes.add('engagement')
        if target['scope'] == 'official' and measured:
            scopes.add('official')
        repeated = (judged_today(target), sum(row['recommendation_id'] == target.get('id') for row in judged))
        # 相談導線の後退を最優先に保ち、その次に、決めたまま反映していない点のあるページを選ぶ。
        waiting_point = target['scope'] in daily_top_pages.DECIDED or path in pointed and target['scope'] != 'ga4'
        # 決着しないまま最近判断した候補は、優先を外す。残すと毎日同じ候補だけを選び、ほかのページへ進めない。
        urgent = 0 if repeated[1] else 2 if target['scope'] == 'ga4' else int(waiting_point)
        comparing = path in measuring and not waiting_point and target['scope'] != 'ga4'
        reason = {'basis': sorted(scopes), 'top_page_points': waiting_point, 'comparing': comparing, 'judged': {'page_today': repeated[0], 'candidate_recent': repeated[1]}, 'metrics': aggregate_metrics(analysis, path),
                  'explanation': '実際の相談導線の低下を優先し、次に、反映・見直しを決めたまま終わっていない候補を選びます。その次に、Search ConsoleとGA4の実績に根拠があるページを、根拠の一致件数の多い順に選びます。実績に根拠があるページがなければ、確認した日が古いページを読み直します。同じ日に判断済みのページ、更新前後の28日を比べている間のページ、最近判断済みの候補は、ほかの候補の後に回します。'}
        scores.append(((-repeated[0], urgent, not comparing, -repeated[1], target['scope'] == 'ga4', measured, len(scopes), -index), target, reason))
    _, target, reason = max(scores, key=lambda row: row[0])
    return target, reason
