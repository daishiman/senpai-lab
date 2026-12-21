"""既存の自社AIO質問セットを定点観測し、公開ページの改善根拠を抽出する。"""

import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from knowledge import ROOT, save
from ai_review import included_allowance, subscription_env
from public_checks import public_check
from aio_quality import evaluate, coverage_for, urls_in as answer_urls, is_official as official
from aio_quality_review import apply_recorded_review

sys.path.insert(0, str(ROOT / 'tools/aio'))
from aio調査 import observe, read_questions, BUYER_QUESTION_IDS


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
# 現行の依頼先探索。旧質問は同一条件での過去記録照合用に保持する。
FIXED = ('Q265', 'Q287')
MAX_ATTEMPTS = 2
OBSERVATION_FILE = re.compile(r'^codex-Q\d+\.json$')


def questions(root=ROOT):
    rows = [row for kind in ('指名', '非指名') for row in read_questions(root / 'tools/aio' / f'senpai-lab-{kind}.csv', None)]
    catalog = {row['質問ID']: row for row in rows}
    if len(rows) != len(catalog):
        raise ValueError('指名・非指名の質問IDは全体で一意にしてください')
    return catalog


def load_json(path):
    try:
        record = json.loads(path.read_text())
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return record if isinstance(record, dict) else None


def reusable(path, question=None):
    """取得成功かつ検索確認済みで、質問ID・質問文・回答が揃う記録だけを再利用する。"""
    record = load_json(path)
    if record is None:
        return False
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


ARCHIVED_ATTEMPT = re.compile(r'^(Q\d+)\.attempt-\d+(?:-\d+)?\.json$')


def free_name(folder, name):
    """退避先に同じ名前があれば番号を足す。path.replace は既存のファイルを黙って上書きするため。"""
    target = folder / name
    count = 1
    while target.exists():
        target = folder / f'{Path(name).stem}-{count}{Path(name).suffix}'
        count += 1
    return target


def attempts_on_disk(folder):
    """状態記録が読めないときの試行回数の下限。観測ファイルと退避した試行を質問ごとに数える。"""
    counts = {}
    for path in folder.glob('codex-Q*.json'):
        if OBSERVATION_FILE.fullmatch(path.name):
            identifier = path.name[len('codex-'):-len('.json')]
            counts[identifier] = counts.get(identifier, 0) + 1
    for path in (folder / 'attempts').glob('Q*.attempt-*.json'):
        matched = ARCHIVED_ATTEMPT.fullmatch(path.name)
        if matched:
            counts[matched.group(1)] = counts.get(matched.group(1), 0) + 1
    return counts


def stored_attempts(status_file, origin):
    """試行回数と、既存の観測をこの対象サイトの回答として再利用できるかを返す。

    - 同じ対象サイト: 記録した試行回数を引き継ぐ（公開確認の失敗では消さない）。
    - 別の対象サイト: 試行回数は新しいサイトで数え直し、既存の観測は再利用しない。
    - 状態記録が無いのに観測がある: どのサイトの回答か確かめられないので再利用しない。試行の記録も無いので0から数える。
    - 状態記録が壊れている・対象サイトが無い: 再利用しない。試行回数はディスクに残った試行との大きい方にして、
      記録が壊れても再試行の上限（MAX_ATTEMPTS）を超えないようにする。
    """
    folder = status_file.parent
    current = load_json(status_file)
    recorded = current.get('attempts') if current is not None else None
    attempts = dict(recorded) if isinstance(recorded, dict) else {}
    if current is not None and current.get('origin') == origin:
        return attempts, True
    if current is not None and isinstance(current.get('origin'), str) and current.get('origin'):
        return {}, False
    if not status_file.exists():
        return {}, not any(OBSERVATION_FILE.fullmatch(path.name) for path in folder.glob('codex-Q*.json'))
    for identifier, count in attempts_on_disk(folder).items():
        try:
            known = int(attempts.get(identifier) or 0)
        except (TypeError, ValueError):
            known = 0
        attempts[identifier] = max(known, count)
    return attempts, False


def quarantine_observations(folder):
    """対象サイトを確かめられない観測と状態記録を、候補集計が読むファイル名の外へ移す（消さずに残す）。"""
    if not folder.is_dir():
        return
    dest = folder / 'attempts'
    dest.mkdir(parents=True, exist_ok=True, mode=0o700)
    for path in sorted(folder.glob('codex-Q*.json')):
        if not OBSERVATION_FILE.fullmatch(path.name):
            continue
        path.replace(free_name(dest, f'superseded-{path.name}'))
    status_file = folder / 'status.json'
    if status_file.is_file():
        status_file.replace(free_name(dest, 'superseded-status.json'))


def observe_week(root, history, origin, end, *, prepare_only):
    folder = history / 'aio' / end.isoformat()
    status_file = folder / 'status.json'
    if prepare_only:
        if not status_file.is_file():
            save(status_file, {'status': 'pending', 'origin': origin, 'detail': '費用条件または準備モードのためAIO自動観測を待機'})
        return False
    attempts, same_site = stored_attempts(status_file, origin)
    if not same_site:
        quarantine_observations(folder)
    # 未公開のサイトへの未言及をAIOの成績にしない。試行回数は残す。
    config = json.loads((root / 'site/src/data/site.json').read_text())
    check, live = public_check(origin, False, config)
    if not live or check.status != 'ok':
        save(status_file, {'status': 'pending', 'origin': origin, 'detail': '本番URLの公開・検索取得を確認できるまで観測を待機', 'attempts': attempts})
        return False
    rows = questions(root)
    rotating = sorted((set(rows) & BUYER_QUESTION_IDS) - set(FIXED))
    selected = [*FIXED, rotating[(end.toordinal() // 7) % len(rotating)]] if rotating else list(FIXED)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    capped = False
    for identifier in selected:
        path = folder / f'codex-{identifier}.json'
        if same_site and reusable(path, rows[identifier]):
            continue
        try:
            done = int(attempts.get(identifier) or 0)
        except (TypeError, ValueError):
            done = 0
        if done >= MAX_ATTEMPTS:
            capped = True
            continue
        allowed, reason = included_allowance()
        if not allowed:
            save(status_file, {'status': 'pending', 'origin': origin, 'detail': reason, 'questions': selected, 'attempts': attempts})
            return False
        attempts[identifier] = done + 1
        save(status_file, {'status': 'pending', 'origin': origin, 'detail': '観測を開始', 'questions': selected, 'attempts': attempts})
        if path.exists():
            # codex-Q*.json に一致する名前だと、候補集計と施策の観測集計が退避ファイルまで読む。
            archive = folder / 'attempts'
            archive.mkdir(parents=True, exist_ok=True, mode=0o700)
            path.replace(free_name(archive, f'{identifier}.attempt-{attempts[identifier]}.json'))
        try:
            # 通常のサブスク利用枠のみ。観測の検索・回答取得は既存のAIO実装を再利用。
            observe('codex', rows[identifier], folder, 165, env=subscription_env())
        except (OSError, ValueError, TypeError, AttributeError, RuntimeError):
            pass
    confirmed = sum(reusable(folder / f'codex-{identifier}.json', rows[identifier]) for identifier in selected)
    complete = confirmed == len(selected) and not capped
    save(status_file, {'status': 'ok' if complete else 'incomplete', 'origin': origin,
                       'detail': f'AIO検索確認 {confirmed}/{len(selected)}件', 'questions': selected, 'attempts': attempts})
    return complete


def evidence(record, question, origin, history=None):
    if record.get('質問') != question['質問'] or record.get('質問ID') != question['質問ID'] or record.get('取得状態') != '取得成功' or record.get('検索状態') != '確認済み':
        return None
    answer = record.get('回答')
    if not isinstance(answer, str) or not answer.strip():
        return None
    quality = evaluate(record, origin)
    if history is not None:
        quality = apply_recorded_review(history, quality)
    if quality['coverage'] != 'complete':
        return None
    target = QUESTION_ROUTES[question['質問ID']]
    official_urls = [url for url in answer_urls(answer) if official(url, origin)]
    cited = any(urlsplit(url).path.rstrip('/') == target.rstrip('/') for url in official_urls)
    return {'provider': record.get('AI'), 'question': question['質問'], 'question_id': question['質問ID'],
            'target_cited': cited, 'official_urls': official_urls[:8], 'answer': answer[:6000], 'quality': quality,
            **({'official_hit': bool(official_urls)} if question['質問ID'] in BUYER_QUESTION_IDS else {})}



def candidates(history, end, origin):
    rows = questions()
    current_folder = history / 'aio' / end.isoformat()
    if not same_origin_run(current_folder, origin):
        return []
    result = []
    for file in sorted(current_folder.glob('codex-Q*.json')):
        if not OBSERVATION_FILE.fullmatch(file.name):
            continue
        record = load_json(file)
        if record is None:
            continue
        identifier = record.get('質問ID')
        if identifier not in rows or identifier not in QUESTION_ROUTES:
            continue
        now = evidence(record, rows[identifier], origin, history)
        if now is None:
            continue
        now['observed_on'] = end.isoformat()
        # 直前の同一質問・同一プロバイダーの有効観測と比較する。
        previous = None
        for past in sorted((history / 'aio').glob(f'*/{file.name}'), reverse=True):
            if past.parent.name >= end.isoformat() or not same_origin_run(past.parent, origin):
                continue
            past_record = load_json(past)
            if past_record is None:
                continue
            previous = evidence(past_record, rows[identifier], origin, history)
            if previous and previous['provider'] == now['provider']:
                if not all(previous['quality'][key] == now['quality'][key] for key in ('model', 'instruction_version')):
                    previous = None
                    break
                previous['observed_on'] = past.parent.name
                break
            previous = None
        if not previous or previous['provider'] != now['provider']:
            continue
        if any(item['quality'].get('confounded') for item in (now, previous)):
            continue
        buyer = identifier in BUYER_QUESTION_IDS
        missing_citation = (not now['official_urls'] and not previous['official_urls']) if buyer else (not now['target_cited'] and not previous['target_cited'])
        if buyer and any(item['quality']['mention'] is True or item['quality']['candidate'] is True
                         for item in (now, previous)):
            missing_citation = False
        if missing_citation or identifier == 'Q104':
            result.append({'scope': 'aio', 'path': QUESTION_ROUTES[identifier], 'question_id': identifier,
                           'reason': ('同じ依頼先探索で公式URLが2回連続未掲載' if buyer else '同一質問の２回の直接出典未確認') if missing_citation else '専門性の説明・事実の一致を比較',
                           **({'purpose': 'buyer-discovery'} if buyer else {}),
                           'observations': [previous, now]})
    return sorted(result, key=lambda item: (item['path'] != '/services/workflows/', item['question_id'] == 'Q104', item['question_id']))


def buyer_candidates(history, end, origin):
    return [row for row in candidates(history, end, origin) if row['question_id'] in BUYER_QUESTION_IDS]


def same_origin_run(folder, origin):
    try:
        return json.loads((folder / 'status.json').read_text()).get('origin') == origin
    except (OSError, ValueError, AttributeError):
        return False


def current_evidence(history, end, origin, question_id):
    folder = history / 'aio' / end.isoformat()
    file = folder / f'codex-{question_id}.json'
    record = load_json(file) if file.is_file() else None
    if same_origin_run(folder, origin) and record is not None and question_id in QUESTION_ROUTES:
        return evidence(record, questions()[question_id], origin, history)
    return None


def editorial_priorities(history, origin, today):
    """AIの他社回答を原稿の出典にせず、確認済みの検索質問だけを記事選定へ渡す。"""
    from search_rounds import observations, repeated_misses, focus_rank
    recent = [row for row in observations(history, origin, today) if row['kind'] == 'ai' and row['id'] in BUYER_QUESTION_IDS]
    priorities = {}
    for group in repeated_misses(recent):
        row = group[-1]
        priorities[row['id']] = {'question_id': row['id'], 'question': row['query'], 'target': row['path'],
                                 'reason': '同じ媒体・同じ依頼先探索で2回続けて先頭の候補を確認できず、回答内容を再確認'}
    if priorities:
        return sorted(priorities.values(), key=lambda item: focus_rank(item['question_id']))[:3]
    for folder in sorted((history / 'aio').glob('????-??-??'), reverse=True):
        try:
            end = date.fromisoformat(folder.name)
        except ValueError:
            continue
        if not today - timedelta(days=28) <= end <= today:
            continue
        selected = [item for item in buyer_candidates(history, end, origin)
                    if not any(row['id'] == item['question_id'] for row in recent)]
        if selected:
            selected.sort(key=lambda item: focus_rank(item['question_id']))
            return [{'question_id': item['question_id'], 'question': item['observations'][-1]['question'], 'target': item['path'],
                     'reason': item['reason']} for item in selected[:3]]
    return []
