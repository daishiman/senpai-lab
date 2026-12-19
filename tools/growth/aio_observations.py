"""既存の自社AIO質問セットを定点観測し、公開ページの改善根拠を抽出する。"""

import csv
import json
import re
import sys
from datetime import date, timedelta
from urllib.parse import urlsplit

from knowledge import ROOT, save
from ai_review import included_allowance, subscription_env
from public_checks import public_check

sys.path.insert(0, str(ROOT / 'tools/aio'))
from aio調査 import observe, read_questions


QUESTION_ROUTES = {
    'Q101': '/services/', 'Q102': '/contact/', 'Q103': '/works/', 'Q104': '/services/workflows/',
    'Q105': '/about/profile/', 'Q106': '/services/workflows/',
    'Q107': '/works/hyogo-ai/', 'Q108': '/works/akashi-ai-lab/',
    'Q201': '/services/ai-adoption/', 'Q202': '/services/workflows/', 'Q203': '/services/training/',
    **{f'Q{number}': '/services/workflows/' for number in range(204, 210)},
    'Q210': '/services/ai-adoption/', 'Q211': '/services/training/', 'Q212': '/services/ai-adoption/',
    'Q213': '/services/workflows/', 'Q214': '/works/akashi-ai-lab/', 'Q215': '/works/hyogo-ai/',
    'Q216': '/services/ai-adoption/',
    'Q217': '/services/workflows/', 'Q218': '/services/workflows/',
    'Q219': '/articles/review-an-ai-workflow/', 'Q220': '/services/workflows/',
}
FIXED = ('Q217', 'Q210', 'Q211')


def questions(root=ROOT):
    rows = [row for kind in ('指名', '非指名') for row in read_questions(root / 'tools/aio' / f'senpai-lab-{kind}.csv', None)]
    result = {row['質問ID']: row for row in rows}
    if len(result) != len(rows) or set(result) != set(QUESTION_ROUTES):
        raise ValueError('定点質問IDと照合先を確認してください')
    return result


def search_catalog(root=ROOT):
    """検索語とAI質問、照合先の対応を一度に検査する。"""
    with (root / 'tools/aio/senpai-lab-検索語.csv').open(encoding='utf-8-sig', newline='') as source:
        rows = list(csv.DictReader(source))
    catalog = {row['検索ID']: row for row in rows}
    known = questions(root)
    if len(catalog) != len(rows) or any(
        not re.fullmatch(r'S[0-9]{3}', identifier) or not row['検索語'].strip() or
        row['対応AI質問ID'] not in known or row['照合先'] not in {'/', *QUESTION_ROUTES.values()}
        for identifier, row in catalog.items()
    ):
        raise ValueError('固定検索語のID、質問、照合先を確認してください')
    return catalog


def observe_week(root, history, origin, end, *, prepare_only):
    folder = history / 'aio' / end.isoformat()
    status_file = folder / 'status.json'
    if prepare_only:
        if not status_file.is_file():
            save(status_file, {'status': 'pending', 'origin': origin, 'detail': '費用条件または準備モードのためAIO自動観測を待機'})
        return False
    # 未公開のサイトへの未言及をAIOの成績にしない。
    config = json.loads((root / 'site/src/data/site.json').read_text())
    check, live = public_check(origin, False, config)
    if not live or check.status != 'ok':
        save(status_file, {'status': 'pending', 'origin': origin, 'detail': '本番URLの公開・検索取得を確認できるまで観測を待機'})
        return False
    rows = questions(root)
    # 主力の業務自動化支援、地域の導入支援、法人研修を毎週同じ条件で比較する。
    selected = list(FIXED)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    for identifier in selected:
        if (folder / f'codex-{identifier}.json').is_file():
            continue
        allowed, reason = included_allowance()
        if not allowed:
            save(status_file, {'status': 'pending', 'origin': origin, 'detail': reason, 'questions': selected})
            return True
        # 通常のサブスク利用枠のみ。観測の検索・回答取得は既存のAIO実装を再利用。
        observe('codex', rows[identifier], folder, 165, env=subscription_env())
    records = [json.loads((folder / f'codex-{identifier}.json').read_text()) for identifier in selected]
    confirmed = sum(record.get('取得状態') == '取得成功' and record.get('検索状態') == '確認済み' for record in records)
    save(status_file, {'status': 'ok' if confirmed == len(selected) else 'warning', 'origin': origin, 'detail': f'AIO検索確認 {confirmed}/{len(selected)}件', 'questions': selected})
    return True


def evidence(record, question, origin):
    if record.get('質問') != question['質問'] or record.get('質問ID') != question['質問ID'] or record.get('取得状態') != '取得成功' or record.get('検索状態') != '確認済み':
        return None
    answer = record.get('回答')
    if not isinstance(answer, str) or not answer.strip():
        return None
    target = QUESTION_ROUTES[question['質問ID']]
    urls = [url.rstrip('。、.,;:') for url in re.findall(r'https://[^\s<>\[\]()「」]+', answer)]
    official = [url for url in urls if urlsplit(url).netloc == urlsplit(origin).netloc]
    cited = any(urlsplit(url).path.rstrip('/') == target.rstrip('/') for url in official)
    return {'provider': record.get('AI'), 'question': question['質問'], 'question_id': question['質問ID'],
            'target_cited': cited, 'official_urls': official[:8], 'answer': answer[:6000]}


def indexed_for_observation(history, day, origin, route):
    """観測前7日以内のGoogle登録結果で、対象の正規URLを確認する。"""
    earliest = (day - timedelta(days=7)).isoformat()
    expected = f'{origin}{route}'
    for path in sorted((history / 'search-visibility').glob('????-??-??.json'), reverse=True):
        if not earliest <= path.stem <= day.isoformat():
            continue
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if record.get('origin') != origin:
            continue
        return any(check.get('url') == expected and check.get('verdict') == 'PASS' and
                   check.get('google_canonical') == expected for check in record.get('checks', []))
    return False


def candidates(history, end, origin, root=ROOT):
    rows = questions(root)
    current_folder = history / 'aio' / end.isoformat()
    if not same_origin_run(current_folder, origin):
        return []
    result = []
    for file in sorted(current_folder.glob('codex-Q*.json')):
        record = json.loads(file.read_text())
        identifier = record.get('質問ID')
        if identifier not in rows or identifier not in QUESTION_ROUTES:
            continue
        now = evidence(record, rows[identifier], origin)
        if now is None or not indexed_for_observation(history, end, origin, QUESTION_ROUTES[identifier]):
            continue
        # 直前の同一質問・同一プロバイダーの有効観測と比較する。
        previous = None
        for past in sorted((history / 'aio').glob(f'*/{file.name}'), reverse=True):
            if past.parent.name >= end.isoformat() or not same_origin_run(past.parent, origin):
                continue
            previous = evidence(json.loads(past.read_text()), rows[identifier], origin)
            if previous and previous['provider'] == now['provider'] and indexed_for_observation(history, date.fromisoformat(past.parent.name), origin, QUESTION_ROUTES[identifier]):
                break
            previous = None
        if not previous or previous['provider'] != now['provider']:
            continue
        missing_citation = not now['target_cited'] and not previous['target_cited']
        if missing_citation or identifier == 'Q104':
            result.append({'scope': 'aio', 'path': QUESTION_ROUTES[identifier], 'question_id': identifier,
                           'reason': '同一質問の２回の直接出典未確認' if missing_citation else '専門性の説明・事実の一致を比較',
                           'observations': [previous, now]})
    return sorted(result, key=lambda item: (item['path'] != '/services/workflows/', item['question_id'] == 'Q104', item['question_id']))


def same_origin_run(folder, origin):
    try:
        return json.loads((folder / 'status.json').read_text()).get('origin') == origin
    except (OSError, ValueError, AttributeError):
        return False


def current_evidence(history, end, origin, question_id):
    folder = history / 'aio' / end.isoformat()
    file = folder / f'codex-{question_id}.json'
    if same_origin_run(folder, origin) and file.is_file() and question_id in QUESTION_ROUTES:
        return evidence(json.loads(file.read_text()), questions()[question_id], origin)
    return None


def editorial_priorities(history, origin, today):
    """AIの他社回答を原稿の出典にせず、確認済みの検索質問だけを記事選定へ渡す。"""
    for folder in sorted((history / 'aio').glob('????-??-??'), reverse=True):
        try:
            end = date.fromisoformat(folder.name)
        except ValueError:
            continue
        if not today - timedelta(days=28) <= end <= today:
            continue
        selected = candidates(history, end, origin)
        if selected:
            return [{'question_id': item['question_id'], 'question': item['observations'][-1]['question'], 'target': item['path'],
                     'reason': item['reason']} for item in selected[:3]]
    return []
