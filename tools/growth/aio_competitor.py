"""過去の検索で表示された他社の情報源と、その原文の照合記録の形を確かめる。"""

import json
from hashlib import sha256

from aio_quality import is_official


CATEGORIES = ('audience_use', 'conditions_price', 'experience_evidence', 'expertise', 'differentiation', 'external_evaluation')
ACTIONS = {'already_present', 'ask_owner', 'not_applicable', 'verify_source'}
BASES = {'published_terms', 'primary_evidence', 'independent_evidence', 'unconfirmed'}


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
                'verification': 'unreviewed', 'position': position, **({'page_confirmed': False} if row.get('page_confirmed') is False else {})}
               for position, row in enumerate(record.get('results', []), 1) if isinstance(row, dict) and isinstance(row.get('url'), str)]
    return {'coverage': 'complete' if record.get('status') == 'observed' and sources else 'missing',
            'observation_id': sha256(data.encode()).hexdigest(), 'accuracy': 'not_applicable',
            'comparison_review': 'not_applicable', 'source_urls': sources}
