"""過去のAI検索記録を読むための、質問と対象ページの対応と、使える記録の条件。"""

import csv
import re

from knowledge import ROOT
from monitor_common import read_json
from aio_quality import coverage_for, urls_in as answer_urls, is_official as official


# 依頼先を探す人の質問。地域活動などの認知の質問と分けて数える。
BUYER_QUESTION_IDS = frozenset(f'Q{number}' for number in (*range(265, 289), *range(301, 306), 307, 308))

QUESTION_ROUTES = {
    'Q101': '/services/', 'Q102': '/contact/', 'Q103': '/works/', 'Q104': '/services/workflows/',
    'Q105': '/about/profile/', 'Q106': '/services/workflows/',
    'Q107': '/works/hyogo-ai/', 'Q108': '/works/akashi-ai-lab/', 'Q109': '/services/workflows/',
    'Q201': '/services/ai-adoption/', 'Q202': '/services/workflows/', 'Q203': '/services/training/',
    **{f'Q{number}': '/services/workflows/' for number in range(204, 210)},
    'Q210': '/services/ai-adoption/', 'Q211': '/services/training/', 'Q212': '/services/ai-adoption/',
    'Q213': '/services/workflows/', 'Q214': '/works/akashi-ai-lab/', 'Q215': '/works/hyogo-ai/',
    'Q216': '/services/ai-adoption/',
    'Q217': '/services/workflows/', 'Q218': '/services/workflows/',
    'Q219': '/articles/review-an-ai-workflow/', 'Q220': '/services/workflows/',
    'Q221': '/services/ai-adoption/', 'Q222': '/services/workflows/', 'Q223': '/services/training/',
    'Q224': '/services/workflows/', 'Q225': '/articles/review-an-ai-workflow/', 'Q226': '/services/training/',
    'Q227': '/services/ai-adoption/', 'Q228': '/services/workflows/',
    'Q229': '/services/ai-adoption/',
    'Q230': '/services/ai-adoption/',
    'Q231': '/services/ai-adoption/',
    'Q232': '/services/workflows/',
    'Q233': '/services/workflows/',
    'Q234': '/services/ai-adoption/',
    'Q235': '/services/training/',
    'Q236': '/services/training/',
    'Q237': '/services/ai-adoption/',
    'Q238': '/services/workflows/',
    'Q239': '/services/workflows/',
    'Q240': '/services/ai-adoption/',
    'Q241': '/services/ai-adoption/',
    'Q242': '/services/ai-adoption/',
    'Q243': '/services/workflows/',
    'Q244': '/services/training/',
    'Q245': '/services/ai-adoption/',
    'Q246': '/services/ai-adoption/',
    'Q247': '/services/ai-adoption/',
    'Q248': '/services/ai-adoption/',
    'Q249': '/services/ai-adoption/',
    'Q250': '/services/ai-adoption/',
    'Q251': '/services/ai-adoption/',
    'Q252': '/services/ai-adoption/',
    'Q253': '/services/ai-adoption/',
    'Q254': '/services/workflows/',
    'Q255': '/services/workflows/',
    'Q256': '/services/workflows/',
    'Q257': '/services/workflows/',
    'Q258': '/services/ai-adoption/',
    'Q259': '/services/training/',
    'Q260': '/services/training/',
    'Q261': '/services/training/',
    'Q262': '/services/training/',
    'Q263': '/services/training/',
    'Q264': '/services/ai-adoption/',
    'Q265': '/services/ai-adoption/',
    'Q266': '/services/ai-adoption/',
    'Q267': '/services/workflows/',
    'Q268': '/services/workflows/',
    'Q269': '/services/ai-adoption/',
    'Q270': '/services/ai-adoption/',
    'Q271': '/services/training/',
    'Q272': '/services/ai-adoption/',
    'Q273': '/services/ai-adoption/',
    'Q274': '/services/ai-adoption/',
    'Q275': '/services/workflows/',
    'Q276': '/services/workflows/',
    'Q277': '/services/ai-adoption/',
    'Q278': '/services/ai-adoption/',
    'Q279': '/services/training/',
    'Q280': '/services/ai-adoption/',
    'Q281': '/services/ai-adoption/',
    'Q282': '/services/ai-adoption/',
    'Q283': '/services/workflows/',
    'Q284': '/services/workflows/',
    'Q285': '/services/ai-adoption/',
    'Q286': '/services/ai-adoption/',
    'Q287': '/services/training/',
    'Q288': '/services/ai-adoption/',
    'Q289': '/articles/ai-business-efficiency-examples/',
    'Q290': '/articles/ai-business-efficiency-examples/',
    'Q291': '/articles/ai-business-efficiency-examples/',
    'Q292': '/articles/ai-harness-design/',
    'Q293': '/services/workflows/',
    'Q294': '/articles/ai-business-efficiency-examples/',
    'Q295': '/articles/review-an-ai-workflow/',
    'Q296': '/articles/review-an-ai-workflow/',
    'Q297': '/articles/ai-business-efficiency-examples/',
    'Q298': '/articles/ai-business-efficiency-examples/',
    'Q299': '/articles/training-by-individual-questions/',
    'Q300': '/services/ai-adoption/',
    'Q301': '/services/ai-adoption/',
    'Q302': '/services/ai-adoption/',
    'Q303': '/services/training/',
    'Q304': '/services/training/',
    'Q305': '/services/workflows/',
    'Q306': '/works/akashi-ai-lab/',
    'Q307': '/services/workflows/',
    'Q308': '/',
    'Q309': '/services/workflows/',
}


def questions(root=ROOT):
    rows = []
    for kind in ('指名', '非指名'):
        with (root / 'tools/aio' / f'senpai-lab-{kind}.csv').open(encoding='utf-8-sig', newline='') as source:
            rows += csv.DictReader(source)
    if not rows or any(not re.fullmatch(r'Q[0-9]{2,3}', row.get('質問ID') or '')
                       or not (row.get('質問') or '').strip() or not (row.get('観点') or '').strip() for row in rows):
        raise ValueError('質問の一覧の質問ID・観点・質問を確認してください')
    catalog = {row['質問ID']: row for row in rows}
    if len(rows) != len(catalog):
        raise ValueError('指名・非指名の質問IDは全体で一意にしてください')
    return catalog


def reusable(path, question=None):
    """取得成功かつ検索確認済みで、質問ID・質問文・回答が揃う記録だけを再利用する。"""
    record = read_json(path, {})
    answer = record.get('回答')
    if coverage_for(record) != 'complete':
        return False
    if not isinstance(record.get('質問ID'), str) or not record.get('質問ID'):
        return False
    if not isinstance(record.get('質問'), str) or not record.get('質問').strip():
        return False
    if not isinstance(answer, str) or not answer.strip():
        return False
    if question is not None and (record.get('質問ID') != question.get('質問ID') or record.get('質問') != question.get('質問')):
        return False
    return True
