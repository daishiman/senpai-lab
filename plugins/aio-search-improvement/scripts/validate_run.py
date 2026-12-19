#!/usr/bin/env python3
"""AI検索改善の観測記録を照合し、観測範囲内の割合を別々に集計する。"""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
import json
import math
from pathlib import Path
from urllib.parse import urlsplit

CATALOG = Path(__file__).resolve().parents[1] / 'references/evidence.json'
WEB_SURFACES = {'google_web', 'bing_web', 'other_web'}
AI_SURFACES = {'google_ai_overview', 'google_ai_mode', 'chatgpt_search',
               'bing_ai_summary', 'copilot', 'perplexity', 'other_ai'}
OBSERVATION_STATUSES = {'observed', 'unavailable', 'error', 'not_observed'}
CONDITIONS = {'service', 'language', 'region', 'device', 'session', 'mode', 'model', 'depth'}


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
    present, coverage = row['feature_present'], row['coverage']
    links, rank, mentioned = row['target_links'], row['target_rank'], row['mentioned']
    evidence = row['evidence_id']
    if evidence is not None:
        require(evidence in sources and sources[evidence]['kind'] == 'search_capture', f'{key}: 検索の証跡が不正')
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
        require(provider == 'bing_webmaster_tools' and scope == 'ai_performance', f'{key}: 集計元または範囲が不正')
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
    else:
        require(bool(values) and set(values) <= {'total_citations', 'citation_share'}, f'{key}: Bing引用指標が不正')
        if 'total_citations' in values:
            require(integer(values['total_citations']), f'{key}: 引用数が不正')
        if 'citation_share' in values:
            require(fraction(values['citation_share']) and nonempty(row['dimensions'].get('grounding_query')), f'{key}: 引用占有率の対象クエリが必要')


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
    return gaps


def validate(run, catalog):
    require(run['version'] == 1 and nonempty(run['objective']), '記録の版と具体的な目的が必要')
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
        require(row['brand'] in {'branded', 'non_branded', 'unknown'} and nonempty(row['query']) and nonempty(row['intent']) and origin(row['target_url']) == target, f'{key}: 検索語・意図・対象URLが不正')
    for key, row in sources.items():
        require(row['kind'] in {'first_party', 'technical_check', 'search_capture', 'provider_report', 'other'} and timestamp(row['checked_at']) and all(nonempty(row[k]) for k in ('locator', 'summary')), f'{key}: 現地資料の出所・時刻・内容が必要')
    captures = set()
    for row in observations.values():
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
        elif kind == 'observation':
            require(bool(refs & verified_ids), f'{key}: 実測の根拠が必要')
        else:
            require(kind == 'hypothesis', f'{key}: 発見事項の種別が不正')
    for key, row in actions.items():
        refs = set(row['evidence_ids'])
        finding_refs = set(row['finding_ids'])
        require(origin(row['target_url']) == target and finding_refs and finding_refs <= set(findings) and refs <= evidence_ids, f'{key}: 施策の根拠または対象が不正')
        require(all(nonempty(row[k]) for k in ('change', 'verification', 'result')) and row['status'] in {'planned', 'implemented', 'verified', 'blocked'}, f'{key}: 施策の検査と結果を記録')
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
        if surface == 'google_ai_overview':
            row['feature_presence_rate'] = present / observed if observed else None
        results.append(row)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    args = parser.parse_args()
    try:
        run = json.loads(args.run.read_text(encoding='utf-8'))
        catalog = json.loads(CATALOG.read_text(encoding='utf-8'))
        results = validate(run, catalog)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        print(json.dumps({'valid': False, 'error': str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps({'valid': True, 'run_state': run['run_state'], 'unmet_checks': completion_gaps(run), 'sample_groups': results, 'pending': run['pending']}, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
