#!/usr/bin/env python3
"""クラウド改善PRの構造化記録・公開根拠・実際の差分を既存の公開文検査で照合する。"""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools/growth'))
from improve import (ALLOWED, CHECKS, Page, thinking_complete, elegant_passed, validate,
                     normalize, _new_numbers, validate_public_copy, page_matches_override)
from public_checks import fetch
import editorial_feedback
import site_consistency

FILE = 'site/src/data/seo-overrides.json'
RULE = 'plugins/senpai-lab-growth/references/elegant-review.md'
ORIGIN = 'https://senpai-lab.com'
PREFIX = 'feat/cloud-seo-'
MARKER = '<!-- senpai-cloud-quality -->'
SHA = re.compile(r'[0-9a-f]{40}')
SCOPES = {'ga4', 'overall', 'generativeAi', 'aio', 'web'}


def proof_from_body(body):
    if not isinstance(body, str) or len(body) > 65_536 or body.count(MARKER) != 1:
        raise ValueError('クラウド改善の検証記録が1件必要です')
    after = body.partition(MARKER)[2].lstrip()
    match = re.match(r'```json\s*\n([\s\S]+?)\n```', after)
    if not match:
        raise ValueError('検証記録のJSON形式を確認してください')
    proof = json.loads(match[1])
    if not isinstance(proof, dict) or type(proof.get('version')) is not int or proof['version'] != 1:
        raise ValueError('検証記録の版が不正です')
    return proof


def valid_aio_observations(records):
    """検索一覧をAI回答として計上しない。同一質問の検索確認済み回答を複数回必要とする。"""
    if not isinstance(records, list) or len(records) < 2 or len(records) > 10:
        return False
    try:
        keys = {(row['question_id'], row['provider']) for row in records}
        dates = {datetime.fromisoformat(row['checked_at']) for row in records}
        references = {row['reference'] for row in records}
        return (len(references) == len(records) and len(keys) == 1 and len(dates) >= 2 and all(at.utcoffset() is not None for at in dates)
                and all(row.get('kind') == 'ai_answer' and row.get('search_confirmed') is True
                        and row.get('answer_confirmed') is True and row['question_id']
                        and row['provider'] == 'chatgpt-cloud'
                        and isinstance(row.get('reference'), str) and row['reference'].strip()
                        for row in records))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def check_proof(proof, *, base, head, rules_sha, before, after, page, rules, pages):
    if (proof.get('base_sha') != base or proof.get('head_sha') != head or proof.get('rules_sha') != rules_sha):
        raise ValueError('提案・検収したコミットまたは共通基準の版が異なります')
    path, scope = proof['path'], proof['scope']
    if scope not in SCOPES or not (path == '/' if scope == 'ga4' else ALLOWED.fullmatch(path)):
        raise ValueError('変更対象が許可されたページではありません')
    if scope == 'aio' and not valid_aio_observations(proof.get('observations')):
        raise ValueError('検索確認済みの同一質問のAI回答が2回分ありません')
    proposal, review, approval = proof['proposal'], proof.get('review'), proof['approval']
    if not isinstance(proposal.get('reason'), str) or not proposal['reason'].strip() or not thinking_complete(proposal):
        raise ValueError('具体的な30種の思考法と検証計画・改善理由が不足しています')
    if (not isinstance(review, dict) or review.get('passed') is not True
            or not isinstance(review.get('reason'), str) or not review['reason'].strip()
            or not isinstance(review.get('checks'), dict) or set(review['checks']) != set(CHECKS)
            or not all(review['checks'].get(key) is True for key in CHECKS)
            or not elegant_passed(review) or not editorial_feedback.review_passed(review, rules)
            or not site_consistency.passed(review, pages)):
        raise ValueError('独立検収のG1〜G8・本人の再発防止基準・必須の意味検査が未達です')
    previous = before.get(path, {})
    if not page_matches_override(page, previous):
        raise ValueError('公開ページに現行版の変更が反映されていません')
    source = '\n'.join((page.title, page.description, ''.join(page.content), json.dumps(previous, ensure_ascii=False)))
    changed = validate(proposal, page, path, scope, source)
    if 'intro' in proposal and proposal['intro']:
        intro = proposal['intro'].strip()
        if (scope == 'ga4' or not 45 <= len(intro) <= 180 or any(char in intro for char in '<>\n\r')
                or _new_numbers(intro, source)
                or any(term in intro and term not in source for term in ('必ず', '最安', 'No.1', '保証', '無料', '業界唯一'))
                or normalize(intro) in normalize(''.join(page.content))):
            raise ValueError('冒頭の追加説明の検証条件を満たしません')
        validate_public_copy(intro)
        changed['intro'] = intro
    if scope == 'ga4' and (proposal.get('title') or proposal.get('description')):
        raise ValueError('CTA変更にタイトル・概要が混在しています')
    if scope != 'ga4' and proposal.get('cta'):
        raise ValueError('検索用の変更にCTAが混在しています')
    expected = {**before, path: {**previous, **changed}}
    if expected == before or expected != after:
        raise ValueError('検証された提案と実際の変更ファイルが一致しません')
    fields = {key for key, value in changed.items() if previous.get(key) != value}
    if (not isinstance(approval, dict) or approval.get('head_sha') != head
            or not isinstance(approval.get('fields'), list) or set(approval['fields']) != fields
            or not isinstance(approval.get('reference'), str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,128}', approval['reference'])):
        raise ValueError('本人確認記録の参照・許可項目・対象版を確認できません')
    # 非公開の本人確認の本文や観測の真偽・意味評価は独立検収担当が原典で確かめる。
    return {'path': path, 'fields': sorted(fields), 'thinking': 30, 'quality': 8, 'feedback': len(rules)}


def git(root, *args):
    return subprocess.check_output(['git', *args], cwd=root, text=True).strip()


def check_event(event, root=ROOT, fetch_page=fetch):
    pr = event['pull_request']
    branch = pr['head']['ref']
    if not (branch.startswith(PREFIX) or pr.get('title', '').startswith('[クラウド改善]')):
        return None
    base, head = pr['base']['sha'], pr['head']['sha']
    if (not re.fullmatch(r'feat/cloud-seo-\d{8}', branch) or pr['base']['ref'] != 'main'
            or pr['head']['repo']['full_name'] != 'daishiman/senpai-lab'
            or not SHA.fullmatch(base) or not SHA.fullmatch(head)):
        raise ValueError('改善PRの送信元・ブランチ・SHAが不正です')
    if git(root, 'merge-base', base, head) != base:
        raise ValueError('mainが進んだため現行版での再検収が必要です')
    if git(root, 'diff', '--name-only', base, head).splitlines() != [FILE]:
        raise ValueError('クラウド改善は許可された公開文ファイル1件に限定します')
    proof = proof_from_body(pr.get('body'))
    path = proof['path']
    if not isinstance(path, str) or not (path == '/' or ALLOWED.fullmatch(path)):
        raise ValueError('公開取得のパスが不正です')
    old = json.loads(git(root, 'show', f'{base}:{FILE}'))
    new = json.loads(git(root, 'show', f'{head}:{FILE}'))
    rules_sha = git(root, 'rev-parse', f'{base}:{RULE}')
    html, mime, _ = fetch_page(ORIGIN + path)
    if mime != 'text/html':
        raise ValueError('公式ページの本文を確認できません')
    return check_proof(proof, base=base, head=head, rules_sha=rules_sha, before=old, after=new,
                       page=Page(html.decode('utf-8')), rules=editorial_feedback.load_rules(root, 'copy'),
                       pages=site_consistency.capture(ORIGIN, fetch_page))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--event', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = check_event(json.loads(args.event.read_text(encoding='utf-8')))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        # PRの検証記録や私的な承認参照をログにそのまま貼り付けない。
        if type(error) is ValueError and not isinstance(error, json.JSONDecodeError):
            print(f'クラウド改善の機械検査に失敗しました（{error}）', file=sys.stderr)
        else:
            print(f'クラウド改善の機械検査に失敗しました（{type(error).__name__}）', file=sys.stderr)
        return 1
    print('クラウド改善の機械検査に合格しました。' if result is not None else 'クラウド改善の対象外です。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
