#!/usr/bin/env python3
# /// script
# name: validate_run
# purpose: AI検索改善の実行記録（run.json）の形・根拠の参照・証跡の写し・欠測の扱い・再観測の条件を検査し、観測範囲内の割合を条件ごとに集計する
# inputs:
#   - argv: <run.json の絶対パス>
#   - file: references/evidence.json（外部根拠カタログ。このスクリプトの位置から解決する）
#   - file: <run.json のフォルダ>/evidence/ の下の証跡の写し（sources[].snapshot。あるかどうかだけを確かめ、中身は読まない）
# outputs:
#   - stdout: JSON。通れば {valid: true, run_json_sha256, run_state, unmet_checks, sample_groups, pending}、通らなければ {valid: false, run_json_sha256, error}（読めなければ run_json_sha256 は null）
#   - exit: 0 は記録の形が通った（未達は unmet_checks に出る）、1 は記録が読めないか形が違う
# requires-python: ">=3.10"
# dependencies: []
# contexts: [C, E]
# network: false
# write-scope: なし（読み取りだけ）
# ///
"""AI検索改善の観測記録を照合し、観測範囲内の割合を別々に集計する。

一次情報（kind が first_party）は公開 HTTPS URL で確かめられる本人の発信に限る。
URL が ANSWER_PAGES の表（AI の回答や検索結果のページのホストとパス）か Google の検索結果に当たる資料は、findings の有無に関係なく search_capture に限る。表に当たらない URL は評価者が読む。
証跡の写し（sources[].snapshot）は run.json のフォルダの evidence/ の下の相対パスで、ファイルがあること。
写しの無い資料が残るうちは complete にしない（unmet_checks に入れる）。

再観測（phase が followup）は、同じ検索語・検索機能で実測済みの基準（before・after）と
検索サービス・場所・言語・デバイス・モードが一致するかを確かめ、一致しなければ unmet_checks に入れる。
"""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
import hashlib
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit

CATALOG = Path(__file__).resolve().parents[1] / 'references/evidence.json'
WEB_SURFACES = {'google_web', 'bing_web', 'other_web'}
AI_SURFACES = {'google_ai_overview', 'google_ai_mode', 'chatgpt_search',
               'bing_ai_summary', 'copilot', 'perplexity', 'other_ai'}
OBSERVATION_STATUSES = {'observed', 'unavailable', 'error', 'not_observed'}
CONDITIONS = {'service', 'language', 'region', 'device', 'session', 'mode', 'model', 'depth'}
REOBSERVATION_KEYS = ('service', 'region', 'language', 'device', 'mode', 'session')
# 検索エンジンの機能はログインしていない画面だけで測る。対話型AIは、ログインの有無を確かめて記録したものだけを受け付ける。
SIGNED_OUT_SURFACES = WEB_SURFACES | {'google_ai_overview', 'google_ai_mode', 'bing_ai_summary'}
CONFIRMED_SESSIONS = {'signed_out', 'signed_in'}
# この日以降の実測に求める。それより前の記録は、当時の条件のまま読める。
SESSION_REQUIRED_FROM = date(2026, 12, 25)
BASELINE_PHASES = {'before', 'after'}
# evidence/ の下の相対パス。各部分は空・「.」・「..」でなく、区切りは / だけ（run.schema.json の snapshot と同じ）
SNAPSHOT = re.compile(r'^evidence(/(?!\.\.?(/|$))[^/\\]+)+$')
# URL を見れば AI の回答か検索結果だと分かるページ。この資料は findings の有無に関係なく search_capture に限る。
# ホストは完全一致で照合し、サブドメインに広げない（developers.google.com・blogs.bing.com・docs.perplexity.ai などの公式資料に当てない）。
# 値はパスの頭（'/' はすべてのパス）。表に当たらない URL と URL の無い写しは、評価者が AIO-006 で読む
SEARCH_PATHS = ('/search', '/chat', '/copilotsearch')
# Perplexity は回答と同じホストに公式資料（/hub/… のブログ、/help-center/… のヘルプ）があるため、回答のページのパスに限る
PERPLEXITY_PATHS = ('/search', '/page', '/discover', '/spaces')
ANSWER_PAGES = {
    'chatgpt.com': ('/',), 'chat.openai.com': ('/',),
    'gemini.google.com': ('/',), 'aistudio.google.com': ('/',), 'g.co': ('/gemini',),
    'perplexity.ai': PERPLEXITY_PATHS, 'www.perplexity.ai': PERPLEXITY_PATHS,
    'claude.ai': ('/',),
    'copilot.microsoft.com': ('/',), 'copilot.cloud.microsoft': ('/',),
    'grok.com': ('/',), 'x.com': ('/i/grok',),
    'meta.ai': ('/',), 'www.meta.ai': ('/',), 'chat.deepseek.com': ('/',),
    'bing.com': SEARCH_PATHS, 'www.bing.com': SEARCH_PATHS,
    'search.yahoo.co.jp': ('/search',), 'search.yahoo.com': ('/search',),
    'kagi.com': ('/search',), 'you.com': ('/search',),
}
# Google の検索結果は、パスがちょうど /search のときだけ（google.com/search/howsearchworks/ などの解説ページに当てない）
GOOGLE = re.compile(r'(?:www\.)?google(?:\.[a-z]{2,3}){1,2}')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def timestamp(value):
    return datetime.fromisoformat(value).tzinfo is not None


def origin(url):
    parts = urlsplit(url)
    require(parts.scheme == 'https' and parts.hostname and not parts.username and not parts.password,
            '資格情報を含まない公開HTTPS URLを指定してください')
    return ('https', parts.hostname.lower(), parts.port or 443)


def answer_page(locator):
    """locator の URL が ANSWER_PAGES の表か Google の検索結果に当たれば True。表に当たらない URL と URL でない locator は False（評価者が AIO-006 で読む）。"""
    parts = urlsplit(locator)
    host, path = (parts.hostname or '').lower().rstrip('.'), parts.path or '/'
    if parts.scheme not in {'http', 'https'} or not host:
        return False
    if GOOGLE.fullmatch(host):
        return path.rstrip('/') == '/search'
    return any(prefix == '/' or path == prefix or path.startswith(prefix + '/') for prefix in ANSWER_PAGES.get(host, ()))


def integer(value):
    return type(value) is int and value >= 0


def fraction(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1


def index(rows, label, ids):
    require(isinstance(rows, list), f'{label}はリストです')
    result = {}
    for row in rows:
        key = row['id']
        require(nonempty(key) and key not in ids, f'{label}のIDが空または重複: {key}')
        ids.add(key)
        result[key] = row
    return result


def validate_snapshot(key, snapshot, base):
    """証跡の写しが作業場所（run.json のフォルダ）の evidence/ の下にあることを確かめる。base が None なら形だけ。"""
    if snapshot is None:
        return
    require(isinstance(snapshot, str) and SNAPSHOT.fullmatch(snapshot), f'{key}: 証跡の写しは evidence/ で始まる相対パス')
    if base is not None:
        folder = (base / 'evidence').resolve()
        path = (base / snapshot).resolve()
        require(path.is_relative_to(folder) and path.is_file(), f'{key}: 証跡の写しが作業場所の evidence/ にない: {snapshot}')


def validate_catalog(catalog):
    catalog_ids = set()
    entries = index(catalog['sources'], '外部根拠', catalog_ids)
    for key, entry in entries.items():
        origin(entry['url'])
        date.fromisoformat(entry['checked_on'])
        if entry['document_date'] is not None:
            date.fromisoformat(entry['document_date'])
        require(entry['kind'] in {'official', 'research'}, f'{key}: 根拠の種別')
        require(all(nonempty(entry[k]) for k in ('title', 'date_meaning', 'applies_to', 'summary', 'limitations')),
                f'{key}: 根拠の説明が不足')
    return entries


def validate_observation(row, target, queries, sources):
    key = row['id']
    surface = row['surface']
    condition = row['conditions']
    require(row['query_id'] in queries and row['phase'] in {'before', 'after', 'followup'}, f'{key}: 検索語または観測時期')
    require(surface in WEB_SURFACES | AI_SURFACES and row['status'] in OBSERVATION_STATUSES, f'{key}: 検索機能または取得状態')
    require(timestamp(row['observed_at']), f'{key}: 観測時刻にタイムゾーンが必要')
    require(set(condition) == CONDITIONS and all(nonempty(condition[k]) for k in CONDITIONS - {'depth'}), f'{key}: 観測条件が不足')
    is_web = surface in WEB_SURFACES
    depth = condition['depth']
    require((integer(depth) and depth > 0) if is_web else depth is None, f'{key}: 観測範囲が不正')
    observed = row['status'] == 'observed'
    if observed and datetime.fromisoformat(row['observed_at'].replace('Z', '+00:00')).date() >= SESSION_REQUIRED_FROM:
        if surface in SIGNED_OUT_SURFACES:
            require(condition['session'] == 'signed_out',
                    f'{key}: 検索エンジンの実測はログインしていない画面で行い、session を signed_out と記録する。確かめられなければ未取得として残す')
        else:
            require(condition['session'] in CONFIRMED_SESSIONS,
                    f'{key}: 対話型AIの実測は session を signed_out か signed_in と確かめて記録する。確かめられなければ未取得として残す')
    present, coverage = row['feature_present'], row['coverage']
    links, rank, mentioned = row['target_links'], row['target_rank'], row['mentioned']
    evidence = row['evidence_id']
    if evidence is not None:
        require(evidence in sources and sources[evidence]['kind'] == 'search_capture', f'{key}: 検索の証跡が不正')
    quality_flags = tuple(row.get(field) for field in ('cited', 'candidate', 'recommended'))
    require(all(value is None or type(value) is bool for value in quality_flags), f'{key}: 引用・比較候補・推奨の値が不正')
    for field, choices in (('accuracy', {'correct', 'incorrect', 'mixed', 'unreviewed', 'not_applicable'}), ('comparison_review', {'aligned', 'mismatch', 'unreviewed', 'not_applicable'}), ('sentiment', {'positive', 'negative', 'neutral', 'unknown'})):
        require(row.get(field) is None or row[field] in choices, f'{key}: {field} の値が不正')
    if is_web or not observed or not present:
        require(all(row.get(field) is None for field in ('cited', 'candidate', 'recommended', 'accuracy', 'comparison_review', 'sentiment')), f'{key}: AI回答を未観測のときは回答の質を判定しない')
    elif coverage == 'partial':
        require(False not in quality_flags, f'{key}: 部分観測で引用・候補・推奨なしを断定しない')
    if row.get('cited') is True:
        require(bool(links), f'{key}: 引用ありには実出典リンクが必要')
    if row.get('candidate') is True or row.get('recommended') is True:
        require(mentioned is True, f'{key}: 候補・推奨には本文での言及が必要')
    if row.get('recommended') is True:
        require(row.get('candidate') is True, f'{key}: 条件付き推奨は比較候補としての判定も必要')
    if row.get('accuracy') in {'correct', 'incorrect', 'mixed'}:
        require(mentioned is True and nonempty(row.get('note')), f'{key}: 説明の正誤には本文言及と根拠照合範囲が必要')
    if row.get('comparison_review') in {'aligned', 'mismatch'}:
        require(nonempty(row.get('note')), f'{key}: 比較条件の判定には根拠照合範囲が必要')
    if not observed:
        require(all(value is None for value in (present, coverage, links, rank, mentioned)) and nonempty(row['note']), f'{key}: 取得不能を観測値にしない')
        return
    require(evidence is not None and type(present) is bool and coverage in {'complete', 'partial'}, f'{key}: 観測済みの証跡・表示状態・確認範囲が不足')
    if coverage == 'partial':
        require(nonempty(row['note']), f'{key}: 部分観測の確認範囲を記録')
    if not present:
        require(surface == 'google_ai_overview' and coverage == 'complete' and all(value is None for value in (links, rank, mentioned)), f'{key}: 機能非表示の扱いが不正')
        return
    require(isinstance(links, list) and all(origin(url) == target for url in links), f'{key}: 対象オリジンの実リンクを指定')
    require(len(links) == len(set(links)), f'{key}: 対象URLが重複')
    if is_web:
        require(mentioned is None and (rank is None or (bool(links) and integer(rank) and 1 <= rank <= depth)), f'{key}: 通常検索順位が不正')
    else:
        require(rank is None and (type(mentioned) is bool if coverage == 'complete' else mentioned is True or mentioned is None), f'{key}: AI回答の順位・言及が不正')


def validate_metric(row, sources):
    key = row['id']
    start, end = date.fromisoformat(row['period_start']), date.fromisoformat(row['period_end'])
    provider, scope = row['provider'], row['scope']
    status, values, source = row['status'], row['values'], row['evidence_id']
    require(start <= end and all(nonempty(row[k]) for k in ('property', 'time_zone', 'aggregation', 'data_state')), f'{key}: 集計条件を記録')
    require(isinstance(row['dimensions'], dict), f'{key}: ディメンションが不正')
    require(status in OBSERVATION_STATUSES | {'empty_response'}, f'{key}: 集計状態が不正')
    if source is not None:
        require(source in sources and sources[source]['kind'] == 'provider_report', f'{key}: 公式集計の証跡が不正')
    if provider == 'google_search_console':
        dimensions = row['dimensions']
        require(scope in {'overall', 'generativeAi'} and row['time_zone'] == 'America/Los_Angeles', f'{key}: GSCのscopeまたはPT日付')
        require(set(dimensions) == {'type', 'group', 'filters'} and dimensions['type'] in {'web', 'webMultimodal', 'discover'} and all(isinstance(dimensions[k], dict) for k in ('group', 'filters')), f'{key}: GSCの取得条件')
        if scope == 'generativeAi':
            permitted = {'page', 'country', 'device', 'date'}
            require(set(dimensions['group']) <= permitted and set(dimensions['filters']) <= permitted, f'{key}: GSC生成AIデータにクエリ等は含まれない')
            require(start >= date(2026, 5, 18), f'{key}: GSC生成AIデータの提供開始より前')
    else:
        require((provider, scope) in {('bing_webmaster_tools', 'ai_performance'), ('bing_webmaster_tools', 'search_performance'), ('openai_business_hub', 'business_insights')}, f'{key}: 集計元または範囲が不正')
    if status != 'observed':
        require(values is None and nonempty(row['note']), f'{key}: 欠測とゼロ値を混同しない')
        return
    require(source is not None and isinstance(values, dict), f'{key}: 公式取得の証跡と集計値が必要')
    if provider == 'google_search_console':
        allowed = {'clicks', 'impressions', 'ctr'}
        position_supported = scope == 'overall' and row['dimensions']['type'] != 'discover'
        require(allowed <= set(values) <= (allowed | {'position'} if position_supported else allowed), f'{key}: GSC指標が不正')
        clicks, impressions, ctr = values['clicks'], values['impressions'], values['ctr']
        require(integer(clicks) and integer(impressions) and clicks <= impressions, f'{key}: 表示・クリック数が不正')
        require((fraction(ctr) and math.isclose(ctr, clicks / impressions, abs_tol=1e-6)) if impressions else ctr is None, f'{key}: CTRの分母または値が不正')
        if 'position' in values:
            require(type(values['position']) in (int, float) and math.isfinite(values['position']) and values['position'] > 0, f'{key}: 平均順位が不正')
    elif provider == 'bing_webmaster_tools' and scope == 'search_performance':
        require({'clicks', 'impressions'} <= set(values) <= {'clicks', 'impressions', 'ctr'} and nonempty(row['dimensions'].get('source')), f'{key}: Bing検索実績の対象面と指標が必要')
        clicks, impressions = values['clicks'], values['impressions']
        require(integer(clicks) and integer(impressions), f'{key}: Bingのクリック・表示回数が不正')
        if 'ctr' in values:
            ctr = values['ctr']
            require((type(ctr) in (int, float) and math.isfinite(ctr) and math.isclose(ctr, clicks / impressions, abs_tol=1e-6)) if impressions else ctr is None, f'{key}: Bing CTRの分母または値が不正')
    elif provider == 'bing_webmaster_tools':
        require(bool(values) and set(values) <= {'total_citations', 'citation_share'}, f'{key}: Bing引用指標が不正')
        if 'total_citations' in values:
            require(integer(values['total_citations']), f'{key}: 引用数が不正')
        if 'citation_share' in values:
            require(fraction(values['citation_share']) and nonempty(row['dimensions'].get('grounding_query')), f'{key}: 引用占有率の対象クエリが必要')
    else:
        require(bool(values) and set(values) <= {'mentions', 'website_clicks'} and all(integer(value) for value in values.values()), f'{key}: Business Hubの公式指標が不正')


def completion_gaps(run):
    gaps = []
    for field, label in (('queries', '検索語'), ('findings', '発見事項'), ('actions', '施策'), ('knowledge', '知見')):
        if not run[field]:
            gaps.append(f'{label}が未記録')
    if not run['observations'] or any(row['status'] != 'observed' or row['coverage'] != 'complete' for row in run['observations']):
        gaps.append('未観測または部分観測あり')
    if any(row['status'] != 'observed' for row in run['metrics']):
        gaps.append('公式集計の未取得あり')
    if any(row['status'] != 'verified' for row in run['actions']):
        gaps.append('未検査の施策あり')
    unsaved = [row['id'] for row in run['sources'] if row.get('snapshot') is None]
    if unsaved:
        gaps.append(f"証跡の写しが無い資料あり（{'・'.join(unsaved)}）")
    if run['version'] == 2:
        queries = {row['id']: row for row in run['queries']}
        for row in run['observations']:
            if row['surface'] not in AI_SURFACES or row['status'] != 'observed' or not row['feature_present'] or row['coverage'] != 'complete':
                continue
            kind = queries[row['query_id']]['question_kind']
            unresolved = (row['cited'] is None or (row['mentioned'] is True and row['accuracy'] not in {'correct', 'incorrect', 'mixed'})
                          or (kind in {'discovery', 'comparison'} and (row['candidate'] is None or row['recommended'] is None))
                          or (kind == 'comparison' and row['comparison_review'] not in {'aligned', 'mismatch'}))
            if unresolved:
                gaps.append(f"{row['id']}: 回答の質の未判定あり")
    return gaps + reobservation_gaps(run)


def reobservation_gaps(run):
    """再観測が、同じ検索語・検索機能で実測済みの基準の観測と同じ条件かを確かめる。"""
    queries = {row['id']: row['query'] for row in run['queries']}
    baselines = defaultdict(list)
    for row in run['observations']:
        if row['phase'] in BASELINE_PHASES and row['status'] == 'observed':
            baselines[(queries[row['query_id']], row['surface'])].append(row['conditions'])
    gaps = []
    for row in run['observations']:
        if row['phase'] != 'followup':
            continue
        candidates = baselines.get((queries[row['query_id']], row['surface']))
        if not candidates:
            gaps.append(f"{row['id']}: 再観測の基準となる同じ検索語・検索機能の実測がない")
            continue
        differences = min((tuple(key for key in REOBSERVATION_KEYS if base[key] != row['conditions'][key])
                           for base in candidates), key=len)
        if differences:
            gaps.append(f"{row['id']}: 再観測の条件が基準と違う（{'・'.join(differences)}）")
    return gaps


def validate(run, catalog, base=None):
    """記録を検査する。base は run.json のフォルダで、証跡の写しの有無を確かめる（None なら形だけ）。"""
    require(type(run['version']) is int and run['version'] in {1, 2} and nonempty(run['objective']), '記録の版と具体的な目的が必要')
    target = origin(run['target_origin'])
    parts = urlsplit(run['target_origin'])
    require(not parts.path and not parts.query and not parts.fragment, 'target_originはオリジンを指定')
    external = validate_catalog(catalog)
    ids = set(external)
    sources = index(run['sources'], '現地資料', ids)
    queries = index(run['queries'], '検索語', ids)
    observations = index(run['observations'], '検索観測', ids)
    metrics = index(run['metrics'], '公式集計', ids)
    findings = index(run['findings'], '発見事項', ids)
    actions = index(run['actions'], '施策', ids)
    knowledge = index(run['knowledge'], '知見', ids)
    require(run['run_state'] in {'complete', 'pending'}, '完了状態を記録')
    require(isinstance(run['pending'], list) and all(nonempty(item) for item in run['pending']), '未観測・未達を記録')
    require(queries or run['pending'], '検索語または未達理由が必要')
    require(observations or run['pending'], '検索観測または未観測理由が必要')
    for key, row in queries.items():
        if run['version'] == 2:
            require(row.get('question_kind') in {'brand', 'discovery', 'comparison', 'topic'}, f'{key}: 質問の種別が必要')
        require(row['brand'] in {'branded', 'non_branded', 'unknown'} and nonempty(row['query']) and nonempty(row['intent']) and origin(row['target_url']) == target, f'{key}: 検索語・意図・対象URLが不正')
    for key, row in sources.items():
        require(row['kind'] in {'first_party', 'owner_confirmation', 'technical_check', 'search_capture', 'provider_report', 'other'} and timestamp(row['checked_at']) and all(nonempty(row[k]) for k in ('locator', 'summary')), f'{key}: 現地資料の出所・時刻・内容が必要')
        require(row['kind'] == 'search_capture' or not answer_page(row['locator']),
                f'{key}: AI の回答や検索結果のページは search_capture にする（事実・要件・事業情報の根拠にしない）')
        if row['kind'] == 'first_party':
            try:
                origin(row['locator'])
            except ValueError as error:
                raise ValueError(f'{key}: 一次情報は本人の公開発信の公開HTTPS URLに限る（未公開の資料は pending に残す）') from error
        if row['kind'] == 'owner_confirmation':
            require(nonempty(row.get('snapshot')), f'{key}: 本人回答と公開範囲を確認した非公開証跡が必要')
        validate_snapshot(key, row.get('snapshot'), base)
    captures = set()
    for row in observations.values():
        if run['version'] == 2 and row['surface'] in AI_SURFACES:
            require({'cited', 'candidate', 'recommended', 'accuracy', 'comparison_review', 'sentiment'} <= set(row), f"{row['id']}: AI回答の品質項目が必要")
        validate_observation(row, target, queries, sources)
        if row['status'] == 'observed':
            capture = (sources[row['evidence_id']]['locator'], queries[row['query_id']]['query'], row['surface'])
            require(capture not in captures, f"{row['id']}: 同じ検索観測の証跡を重複集計しない")
            captures.add(capture)
    for row in metrics.values():
        validate_metric(row, sources)
    evidence_ids = set(external) | set(sources) | set(observations) | set(metrics)
    verified_ids = {key for key, row in sources.items() if row['kind'] == 'technical_check'}
    verified_ids |= {key for key, row in observations.items() if row['status'] == 'observed'}
    verified_ids |= {key for key, row in metrics.items() if row['status'] == 'observed'}
    for key, row in findings.items():
        refs = set(row['evidence_ids'])
        kind = row['kind']
        require(refs and refs <= evidence_ids and nonempty(row['statement']), f'{key}: 発見事項の根拠が不足')
        if kind in {'official_requirement', 'official_recommendation', 'research_hypothesis'}:
            expected = 'research' if kind == 'research_hypothesis' else 'official'
            require(any(item in external and external[item]['kind'] == expected for item in refs), f'{key}: 公式と研究を区別')
        elif kind == 'first_party_fact':
            require(any(item in sources and sources[item]['kind'] == 'first_party' for item in refs), f'{key}: 一次情報が必要')
        elif kind == 'owner_confirmed_fact':
            require(any(item in sources and sources[item]['kind'] == 'owner_confirmation' for item in refs), f'{key}: 本人確認の証跡が必要')
        elif kind == 'observation':
            require(bool(refs & verified_ids), f'{key}: 実測の根拠が必要')
        else:
            require(kind == 'hypothesis', f'{key}: 発見事項の種別が不正')
    for key, row in actions.items():
        refs = set(row['evidence_ids'])
        finding_refs = set(row['finding_ids'])
        require(origin(row['target_url']) == target and finding_refs and finding_refs <= set(findings) and refs <= evidence_ids, f'{key}: 施策の根拠または対象が不正')
        require(all(nonempty(row[k]) for k in ('change', 'verification', 'result')) and row['status'] in {'planned', 'implemented', 'verified', 'blocked'}, f'{key}: 施策の検査と結果を記録')
        change_kind = row.get('change_kind')
        require(change_kind in {'technical', 'existing_verified_copy', 'new_first_party_copy'} or (run['version'] == 1 and change_kind is None), f'{key}: 変更の種別が不正または未記録')
        if change_kind == 'new_first_party_copy' and row['status'] in {'implemented', 'verified'}:
            confirmation = row.get('owner_confirmation_id')
            require(confirmation in refs and confirmation in sources and sources[confirmation]['kind'] == 'owner_confirmation' and nonempty(row.get('public_scope')), f'{key}: 新規事業情報の変更には本人回答・公開範囲の確定が必要')
        if row['status'] == 'verified':
            require(bool(refs & verified_ids), f'{key}: 検査済みには実測の証跡が必要')
    for key, row in knowledge.items():
        refs = set(row['evidence_ids'])
        require(row['action_id'] in actions and refs and refs <= evidence_ids and all(nonempty(row[k]) for k in ('lesson', 'conditions')), f'{key}: 知見の適用条件と根拠を記録')
        require(row['confidence'] in {'hypothesis', 'observed'}, f'{key}: 知見の確度が不正')
        if row['confidence'] == 'observed':
            require(bool(refs & verified_ids), f'{key}: 実測の裏付けが必要')
    gaps = completion_gaps(run)
    if run['run_state'] == 'complete':
        require(not gaps and not run['pending'], '完了できません: ' + '、'.join(gaps + run['pending']))
    else:
        require(bool(run['pending']), '保留の理由と次に確認する事項を記録')
    return summarize(list(observations.values()))


def summarize(observations):
    groups = defaultdict(Counter)
    for row in observations:
        condition = json.dumps(row['conditions'], sort_keys=True, ensure_ascii=False)
        group = groups[(row['query_id'], row['surface'], row['phase'], condition)]
        group[row['status']] += 1
        if row['status'] == 'observed' and row['feature_present']:
            group['feature_present'] += 1
            group['linked'] += bool(row['target_links'])
            coverage = row['coverage']
            group[f'{coverage}_present'] += 1
            group[f'{coverage}_linked'] += bool(row['target_links'])
            if row['surface'] in AI_SURFACES and coverage == 'complete':
                for metric in ('cited', 'mentioned', 'candidate', 'recommended'):
                    value = row.get(metric)
                    if type(value) is bool:
                        group[f'{metric}_judged'] += 1
                        group[f'{metric}_positive'] += value
    results = []
    for (query, surface, phase, condition), counts in sorted(groups.items()):
        observed, present, linked = (counts[key] for key in ('observed', 'feature_present', 'linked'))
        row = {'query_id': query, 'surface': surface, 'phase': phase, 'conditions': json.loads(condition),
               'observed': observed, 'unavailable': counts['unavailable'], 'error': counts['error'], 'not_observed': counts['not_observed'],
               'results_with_target_link': linked,
               'complete_results_with_target_link': counts['complete_linked'],
               'partial_results_with_target_link': counts['partial_linked']}
        if surface in AI_SURFACES:
            complete, partial = counts['complete_present'], counts['partial_present']
            row.update(answer_count=present, complete_answer_count=complete, partial_answer_count=partial,
                       complete_linked_answers=counts['complete_linked'], partial_linked_answers=counts['partial_linked'],
                       linked_answer_rate=(counts['complete_linked'] / complete if complete else None))
            row['quality'] = {metric: {'positive': counts[f'{metric}_positive'],
                                      'judged': counts[f'{metric}_judged'],
                                      'unknown': complete - counts[f'{metric}_judged'],
                                      'rate': counts[f'{metric}_positive'] / counts[f'{metric}_judged'] if counts[f'{metric}_judged'] else None}
                              for metric in ('cited', 'mentioned', 'candidate', 'recommended')}
        if surface == 'google_ai_overview':
            row['feature_presence_rate'] = present / observed if observed else None
        results.append(row)
    return results


def check(path):
    """run.json を検査し、終了コードと出力を返す。check_verdict.py も同じ結果で照合する。

    run_json_sha256 は読んだ run.json のバイト列の SHA-256。評価者は判定の target に写し、
    check_verdict.py は判定が今の記録に当たるかをこの値で確かめる。
    """
    digest = None
    try:
        raw = Path(path).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        run = json.loads(raw.decode('utf-8'))
        catalog = json.loads(CATALOG.read_text(encoding='utf-8'))
        results = validate(run, catalog, Path(path).resolve().parent)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        return 1, {'valid': False, 'run_json_sha256': digest, 'error': str(error)}
    return 0, {'valid': True, 'run_json_sha256': digest, 'run_state': run['run_state'], 'record_version': run['version'],
               'unmet_checks': completion_gaps(run), 'sample_groups': results, 'pending': run['pending']}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    args = parser.parse_args(argv)
    code, report = check(args.run)
    print(json.dumps(report, ensure_ascii=False, indent=2 if code == 0 else None))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
