"""非指名の実観測から、原文を確認する候補を集計する。公開事実の認定は別の根拠照合で行う。"""

import json
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
import re
import unicodedata

from aio_quality import SOURCE_HEADER, urls_in, source_identity, is_official, question_profile


CATEGORIES = ('audience_use', 'conditions_price', 'experience_evidence', 'expertise', 'differentiation', 'external_evaluation')
ACTIONS = {'already_present', 'ask_owner', 'not_applicable', 'verify_source'}
BASES = {'published_terms', 'primary_evidence', 'independent_evidence', 'unconfirmed'}
RECHECK_DAYS = 30
AMOUNT = re.compile(r'(?:[¥]\s*(?P<yen>[0-9,]+(?:\.[0-9]+)?)|(?P<number>[0-9,]+(?:\.[0-9]+)?)\s*(?P<unit>万円|千円|円|か月|ヶ月|カ月|ヵ月|時間|日間|日|年|件|回|人|社|%))')
FACT_LABEL = re.compile(r'(?:サービス名|プラン名|提供内容|提供範囲|対応範囲|利用条件|対象者|対象業種|対応地域|機能)\s*[:：]\s*([^。\n]+)')



def valid_competitor_review(review):
    """公開資料の確認と自社の確認・質問を分離した証跡だけを許容する。"""
    if not isinstance(review, dict) or not isinstance(review.get('categories'), dict) or set(review['categories']) != set(CATEGORIES):
        return False
    for entry in review['categories'].values():
        if not isinstance(entry, dict) or entry.get('status') not in ('confirmed', 'unknown') or entry.get('action') not in ACTIONS or entry.get('basis') not in BASES:
            return False
        if not all(isinstance(entry.get(field), str) and entry[field].strip() for field in ('evidence', 'own_comparison')):
            return False
        if not all(isinstance(entry.get(field, ''), str) and len(entry.get(field, '')) <= limit
                   for field, limit in (('public_summary', 240), ('question', 200))):
            return False
        if entry['status'] == 'confirmed' and (entry['basis'] == 'unconfirmed' or not entry.get('public_summary', '').strip()):
            return False
        if entry['action'] == 'ask_owner' and not entry.get('question', '').strip():
            return False
    return True


def web_quality(record, origin):
    """Web検索の表示結果も同じレビュー受付に渡せるようにする。本文のAI判定は対象外。"""
    data = json.dumps([origin, record], ensure_ascii=False, sort_keys=True)
    sources = [{'url': row['url'], 'official': is_official(row['url'], origin), 'role': 'search_result',
                'source_kind': 'first_party' if is_official(row['url'], origin) else 'external',
                'verification': 'unreviewed', 'position': position, **({'page_confirmed': False} if row.get('page_confirmed') is False else {}),
                'material_tokens': material_tokens(str(row.get('title') or ''))}
               for position, row in enumerate(record.get('results', []), 1) if isinstance(row, dict) and isinstance(row.get('url'), str)]
    return {'coverage': 'complete' if record.get('status') == 'observed' and sources else 'missing',
            'observation_id': sha256(data.encode()).hexdigest(), 'accuracy': 'not_applicable',
            'comparison_review': 'not_applicable', 'source_urls': sources}


def text_tokens(field, value):
    """短い明示情報の同一性だけを保持。管理用に回答本文を転送しない。"""
    if not isinstance(value, str) or not value.strip():
        return []
    value = unicodedata.normalize('NFKC', value)
    normalized = re.sub(r'[\s*`_「」]+', '', value).casefold()
    return [sha256((field + ':' + normalized).encode()).hexdigest()] if normalized else []


def numeric_tokens(text):
    tokens = []
    normalized = unicodedata.normalize('NFKC', text)
    normalized = re.sub(r'\d{4}(?:年\d{1,2}月\d{1,2}日|[-/]\d{1,2}[-/]\d{1,2})', '', normalized)
    for match in AMOUNT.finditer(normalized):
        number = Decimal((match['yen'] or match['number']).replace(',', ''))
        unit = match['unit'] or '円'
        if unit in ('万円', '千円'):
            number *= 10_000 if unit == '万円' else 1_000
            unit = '円'
        elif unit in ('ヶ月', 'カ月', 'ヵ月'):
            unit = 'か月'
        # 月額・初期費用・税区分などの明示された直前の条件を保持する。
        prefix = normalized[max(0, match.start() - 9):match.start()]
        qualifier = re.search(r'(月額|初期費用|単発|年額|税込|税別|税抜|最低契約期間|最低)\s*[:：]?\s*$', prefix)
        value = f'{format(number.normalize(), "f")}{unit}'
        tokens.extend(text_tokens('quantity', value))
        if qualifier:
            tokens.extend(text_tokens('condition', qualifier[1] + value))
    return tokens


def material_tokens(text):
    """言い換え全体をハッシュせず、明示数値とサービス条件ラベルだけを抽出する。"""
    clean = unicodedata.normalize('NFKC', re.sub(r'https?://[^\s<>\[\]()]+', '', text))
    tokens = numeric_tokens(clean)
    tokens.extend(token for match in FACT_LABEL.finditer(clean) for token in text_tokens('condition', match[0]))
    return sorted(set(tokens))


def ai_candidate_blocks(answer):
    """候補段落の表示順と限定的な情報指紋。参考一覧や手順の番号とは区別する。"""
    headings = list(re.finditer(r'(?m)^\s*(?:#{1,6}\s*)?(?:\*\*)?([1-5])[.．、)）]\s+([^\n]+)', answer))
    if not headings or not re.search(r'候補|相談先|支援先|おすすめ|選択肢', answer[:headings[0].start()]):
        return {}
    blocks = {}
    for index, heading in enumerate(headings):
        if int(heading[1]) != index + 1:
            break
        end = headings[index + 1].start() if index + 1 < len(headings) else len(answer)
        segment = []
        for line in answer[heading.start():end].splitlines():
            if SOURCE_HEADER.match(line):
                break
            segment.append(line)
        text = '\n'.join(segment)
        links = urls_in(text)
        if links:
            name = re.split(r'[（(｜|：:]|[—–]', heading[2])[0].strip('*[] ')
            name = re.sub(r'^(?:株式会社|合同会社|有限会社)|(?:株式会社|合同会社|有限会社)$', '', name).strip()
            tokens = set(text_tokens('candidate_name', name) + material_tokens(text))
            blocks.setdefault(links[0], {'position': int(heading[1]), 'material_tokens': sorted(tokens)})
    return blocks


def ai_list_positions(answer):
    """回答に明示された候補順だけを記録する。"""
    return {url: block['position'] for url, block in ai_candidate_blocks(answer).items()}


def ai_link_tokens(answer):
    """単一のURLが付いた明示的な条件行だけを対応付ける。共通出典一覧からは推測しない。"""
    result = {}
    for line in answer.splitlines():
        links = urls_in(line)
        if len(links) == 1 and not SOURCE_HEADER.match(line):
            result.setdefault(links[0], set()).update(material_tokens(line))
    return result


def candidates_for_observation(row):
    """非指名で自社が確認できなかった実観測だけを抽出する。外部URLは候補として扱う。"""
    if row.get('hit') is not False:
        return []
    if row['kind'] == 'web':
        if not row.get('buyer_query') or question_profile(row)['branded']:
            return []
        return [source for source in row.get('web_sources', []) if not source['official'] and source['position'] <= 5
                and source.get('page_confirmed') is not False]
    quality = row.get('quality', {})
    if (quality.get('coverage') != 'complete' or quality.get('branded') or quality.get('confounded')
            or quality.get('mention') is not False or quality.get('question_kind') not in ('discovery', 'comparison')):
        return []
    answer = row.get('answer') or ''
    blocks, links = ai_candidate_blocks(answer), ai_link_tokens(answer)
    sources = [{**source, 'position': blocks.get(source['url'], {}).get('position'),
                'material_tokens': sorted(set(blocks.get(source['url'], {}).get('material_tokens', [])) | links.get(source['url'], set()))}
               for source in quality['source_urls'] if not source['official']]
    # 番号付き候補と実際の参照元を優先し、単なる外部リンクも別役割で保持する。
    return sorted(sources, key=lambda source: (source['position'] is None, source['position'] or 0, source['role'] != 'citation'))[:10]


def summarize_competitors(rows):
    entries = {}
    for row in rows:
        seen = set()
        for source in candidates_for_observation(row):
            identity = source_identity(source['url'])
            if not identity or identity['source_id'] in seen:
                continue
            seen.add(identity['source_id'])
            item = entries.setdefault(identity['source_id'], {**identity, 'observations': 0, 'ai_observations': 0,
                'web_observations': 0, 'citation_observations': 0, 'best_web_position': None,
                'best_ai_candidate_position': None, 'contexts': [], 'reviewed_observations': 0,
                'review_status': 'unreviewed', 'category_counts': {category: {'confirmed': 0, 'unknown': 0} for category in CATEGORIES},
                'public_findings': []})
            kind = row['kind']
            item['observations'] += 1
            item[kind + '_observations'] += 1
            item['citation_observations'] += int(source['role'] == 'citation')
            rank = source.get('position')
            rank_field = 'best_web_position' if kind == 'web' else 'best_ai_candidate_position'
            if rank is not None and (item[rank_field] is None or rank < item[rank_field]):
                item[rank_field] = rank
            item['contexts'].append({'provider': row['provider'], 'question_id': row['id'], 'query': row['query'],
                                     'question_kind': row.get('quality', {}).get('question_kind', 'discovery'),
                                     'date': row['date'], 'slot': row['slot'], 'plan_version': row.get('plan_version'),
                                     'observation_id': row.get('quality', {}).get('observation_id') or row.get('web_observation_id'),
                                     'position_kind': 'web_result' if kind == 'web' else 'ai_candidate' if rank else source['role'], 'position': rank,
                                     'target_path': row['path'], 'material_tokens': source.get('material_tokens', []),
                                     'reviewed': bool(source.get('competitor')),
                                     'reviewed_at': source.get('competitor_reviewed_at')})
            review = source.get('competitor')
            if review:
                item['reviewed_observations'] += 1
                item['review_status'] = 'reviewed'
                for category, finding in review['categories'].items():
                    item['category_counts'][category][finding['status']] += 1
                    public = {'category': category, **{key: finding.get(key, '') for key in ('status', 'public_summary', 'question', 'action', 'basis')}}
                    if public not in item['public_findings']:
                        item['public_findings'].append(public)
    for item in entries.values():
        pending = pending_reviews(item['contexts'])
        item['pending_context_count'] = len(pending)
        item['pending_contexts'] = pending
        if item['pending_contexts'] and item['reviewed_observations']:
            item['review_status'] = 'partial'
        item['contexts'] = sorted(item['contexts'], key=lambda context: (context['date'], context['slot']), reverse=True)[:12]
        item['public_findings'] = item['public_findings'][-12:]
    return sorted(entries.values(), key=lambda item: (-item['observations'], -item['reviewed_observations'], item['url'], item['source_id']))



def competitor_findings_for(rows, identifier, path):
    """同一の質問・対象ページに対応し、原文確認と自社への質問が揃った比較のみ改善へ渡す。"""
    findings = {}
    for row in rows:
        if row['id'] != identifier or row['path'] != path:
            continue
        for source in candidates_for_observation(row):
            review = source.get('competitor')
            identity = source_identity(source['url'])
            if not review or source['verification'] != 'verified' or not identity:
                continue
            for category, finding in review['categories'].items():
                if finding['status'] != 'confirmed' or finding['action'] != 'ask_owner' or not finding.get('question'):
                    continue
                key = (identity['source_id'], category, finding['question'])
                findings[key] = {**identity, 'category': category, 'question_id': identifier, 'target_path': path,
                                 **{name: finding[name] for name in ('status', 'basis', 'public_summary', 'question', 'action')}}
    return list(findings.values())



def review_scope(context):
    return (context['question_id'], context['query'], context.get('target_path'))


def observation_order(context):
    return context['date'], context['slot']


def pending_reviews(contexts):
    """URLが同じでも比較条件・確認時点・観測された明示情報が異なる場合だけ再照合する。"""
    reviewed = {}
    for context in contexts:
        if context['reviewed']:
            reviewed.setdefault(review_scope(context), []).append(context)
    pending = {}
    for context in sorted(contexts, key=observation_order, reverse=True):
        if context['reviewed']:
            continue
        scope = review_scope(context)
        prior = reviewed.get(scope, [])
        reason = 'new_question' if reviewed else 'unreviewed'
        if prior:
            latest = max(prior, key=observation_order)
            if observation_order(context) < observation_order(latest):
                continue
            review_day = max(date.fromisoformat((record.get('reviewed_at') or record['date'])[:10]) for record in prior)
            observed_day = date.fromisoformat(context['date'])
            known = {token for record in prior for token in record['material_tokens']}
            if observed_day >= review_day + timedelta(days=RECHECK_DAYS):
                reason = 'review_due'
            elif set(context['material_tokens']) - known:
                reason = 'new_information'
            else:
                continue
        # 同一条件の同じ明示情報は直近の原記録を1つだけ提示する。
        key = (scope, reason, tuple(context['material_tokens']) if reason == 'new_information' else ())
        pending.setdefault(key, {**context, 'review_reason': reason})
    return list(pending.values())


REVIEW_REASONS = {'unreviewed': '初回の原文照合', 'new_question': '別の質問・条件の原文照合',
                  'new_information': '過去の照合にない明示情報の再確認', 'review_due': '前回照合から30日経過したため再確認'}


def review_queue(candidates, limit=12):
    """未照合の原文候補を観測頻度・出典・表示順で優先。確認済みURLの再調査を強制しない。"""
    waiting = [candidate for candidate in candidates if candidate['pending_contexts']]
    waiting.sort(key=lambda item: (-item['observations'], -item['citation_observations'],
                                 min(item['best_web_position'] or 26, item['best_ai_candidate_position'] or 26), item['url']))
    return [{'source_id': item['source_id'], 'url': item['url'], 'query_removed': item['query_removed'],
             'observations': item['observations'], 'citation_observations': item['citation_observations'],
             'best_web_position': item['best_web_position'], 'best_ai_candidate_position': item['best_ai_candidate_position'],
             'reason': '非指名で自社未掲載時に観測された外部情報。原文と自社の確認内容を照合する。'
                       + '／'.join(dict.fromkeys(REVIEW_REASONS[context['review_reason']] for context in item['pending_contexts'])),
             'required_categories': list(CATEGORIES), 'contexts': item['pending_contexts'][:3]}
            for item in waiting[:limit]]
