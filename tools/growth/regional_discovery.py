"""地域名だけを入れ替える検索語とAI質問。公式集計、保存済み回答、未確認の質問を混同しない。"""
from collections import defaultdict
from datetime import date, timedelta
import json
import re
from hashlib import sha256
from urllib.parse import urlsplit

from official_signals import normalized
from knowledge import ROOT, daily_report
from operating_schedule import SCREEN_SEARCH_STOP
from search_rounds import (BROWSER_PROVIDERS, FOCUSED_WEB_IDS, RANKING_GOALS, TROUBLE_WEB_IDS,
                           observations, official, web_catalog)

REGIONS = ('明石', '兵庫', '神戸')
# 県・市をつけたものも保存した原文のまま表示する。
PREFIX = re.compile(r'^(明石市?|兵庫県?|神戸市?)\s+(.+)$')
PROVIDERS = (*BROWSER_PROVIDERS, 'copilot-web')


def comparison_catalog():
    """従来の重点語と観測IDを保持し、重点語の地域別の不足だけを補う。"""
    catalog = web_catalog()
    goals = RANKING_GOALS['web']
    identifiers = [*goals, *sorted((FOCUSED_WEB_IDS | TROUBLE_WEB_IDS) - set(goals))]
    watch = []
    topics = {}
    for key in identifiers:
        row = catalog[key]
        term = row['検索語']
        watch.append({'term': term, 'path': row['照合先'], 'priority': key in goals})
        if match := PREFIX.match(term):
            topics.setdefault(normalized(match[2]), key)
    templates = json.loads((ROOT / 'tools/aio/regional-questions.json').read_text(encoding='utf-8'))
    # 広いAI探索には兵庫 ai (S027) と同じ見出しを用い、重点の照合先を採用。
    topics[normalized('AI')] = 'S137'
    topics[normalized('AI導入 費用')] = 'S047'
    # 新しい重点語も自動で3地域に展開し、個別の質問が未設定の間は共通の相談文を使う。
    known = {normalized(row['term']) for row in watch}
    # 兵庫県で観測していた語の市名付きの形も、3地域で同じように確認する。
    spelled = {normalized(match[2]) for row in watch if (match := PREFIX.match(row['term'])) and len(match[1]) == 3}
    prompts = []
    for key in topics.values():
        row = catalog[key]
        subject = PREFIX.fullmatch(row['検索語'])[2]
        for region in REGIONS:
            area = '兵庫県' if region == '兵庫' else region + '市'
            for place in (region, area) if normalized(subject) in spelled else (region,):
                term = f'{place} {subject}'
                if normalized(term) not in known:
                    watch.append({'term': term, 'path': row['照合先'], 'priority': False})
            area = '兵庫県' if region == '兵庫' else region
            question = area + templates.get(key, f'で「{subject}」について相談できる会社と根拠となる公式サイトを教えてください。')
            prompts.append({'id': sha256(question.encode()).hexdigest()[:20], 'region': region, 'topic': subject,
                            'path': row['照合先'], 'question': question})
    for row in watch:
        if match := PREFIX.match(row['term']):
            region, term = match.groups()
            # 県名・市名付きの原検索語は、比較表の該当する地域と目的に合算する。
            row['area'] = region[:2]
            row['topic'] = catalog[topics[normalized(term)]]['検索語'].split(' ', 1)[1]
    return watch, prompts


def average_positions(history, origin, scope):
    """同じ期間のページ×検索語の明細がそろった場合だけ、表示回数で加重した順位を返す。"""
    end = date.fromisoformat(scope['end'])
    totals = defaultdict(lambda: [0, 0])
    for shift in range(7):
        day = end - timedelta(days=shift)
        if str(day) in scope['missing']:
            continue
        try:
            record = daily_report(history, day, origin, 'overall')
        except (OSError, TypeError, KeyError, ValueError):
            return {}
        block = next((x for x in record.get('extended', []) if x.get('dimensions') == ['page', 'query']
                      and x.get('searchType') == 'web' and x.get('scope') == 'overall' and x.get('property') == 'website'), None)
        if not block or block.get('limited') or block.get('status') not in ('ok', 'no_rows'):
            return {}
        for row in block.get('rows', []):
            keys = row.get('keys', [])
            if len(keys) != 2 or not official(keys[0], origin):
                continue
            n, rank = row.get('impressions'), row.get('position')
            if type(n) in (int, float) and n > 0 and type(rank) in (int, float) and rank >= 1:
                total = totals[normalized(keys[1])]
                total[0] += n
                total[1] += n * rank
    return {key: {'impressions': count, 'position': weighted / count} for key, (count, weighted) in totals.items()}


def region_of(query):
    # 「兵庫県明石市」は市の質問。「明石や神戸」のような複数地域の比較は別枠。
    text = query.replace('兵庫県明石市', '明石市').replace('兵庫県神戸市', '神戸市')
    places = [name for name in REGIONS if name in text]
    return places[0] if len(places) == 1 else None


def observation_summary(row):
    quality = row['quality']
    if quality['citation'] is True:
        state = 'cited'
    elif row['hit']:
        state = 'linked'
    elif quality['citation'] is None:
        state = 'unclear'
    else:
        state = 'named' if row['mentioned'] else 'absent'
    summary = {'state': state, 'mentioned': row['mentioned'], 'date': row['date'], 'slot': row['slot']}
    if state in ('cited', 'linked'):
        # 管理者にも外部回答のパラメーターやフラグメントは渡さない。
        pages = [source['url'] for source in quality['source_urls'] if source['official']
                 and (state == 'linked' or source['role'] == 'citation')]
        if pages:
            path = urlsplit(pages[0]).path or '/'
            if re.fullmatch(r'/(?:[a-z0-9-]+/)*', path):
                summary['cited_path'] = path
    return summary


def archived_answers(history, origin):
    """停止前の同一質問文の最終の取得成功分。回答本文・ログイン状態・第三者URLは送信しない。"""
    stop = SCREEN_SEARCH_STOP.date()
    latest, slots = {}, defaultdict(dict)
    for row in observations(history, origin, stop, days=7):
        if row['kind'] != 'ai' or row['provider'] not in PROVIDERS or row['quality']['branded']:
            continue
        key = row['query'], row['provider']
        stamp = row['date'], row['slot']
        current = observation_summary(row)
        if key not in latest or stamp > (latest[key]['date'], latest[key]['slot']):
            latest[key] = current
        if row['provider'] in BROWSER_PROVIDERS:
            slots[stamp].setdefault(row['query'], {})[row['provider']] = current['state']
    joint = {}
    for stamp, samples in sorted(slots.items(), reverse=True):
        complete = [results for results in samples.values() if all(key in results for key in BROWSER_PROVIDERS)]
        if complete:
            joint = {'date': stamp[0], 'slot': stamp[1], 'questions': len(complete),
                     'providers': {key: [row[key] for row in complete] for key in BROWSER_PROVIDERS}}
            break
    return latest, joint


def regional_report(history, origin, scope):
    watch, prompts = comparison_catalog()
    positions = average_positions(history, origin, scope)
    for row in watch:
        if stats := positions.get(normalized(row['term'])):
            row['ranking'] = stats
    latest, common = archived_answers(history, origin)
    answers = {}
    registered = {prompt['question'] for prompt in prompts}
    for (question, provider), result in latest.items():
        if region_of(question):
            answers.setdefault(question, {})[provider] = result
    other = [{'question': query, 'region': region_of(query), 'results': results}
             for query, results in answers.items() if query not in registered]
    for prompt in prompts:
        prompt['results'] = answers.get(prompt['question'], {})
    return watch, {'prompts': prompts, 'other': other, 'comparison': common}
