#!/usr/bin/env python3
# /// script
# name: check_verdict
# purpose: assign-growth-evaluator の判定が、rubric.json の12規則と対象別の機械検査に合うかを検査する
# inputs:
#   - argv: <判定.json> [--rubric <rubric.json>] [--report <report.json>]
#   - file: skills/assign-growth-evaluator/references/rubric.json（規則と機械検査の正本）
#   - file: run-maintain-site の report.json（--report を渡したとき。weekly が null かを見る）
# outputs:
#   - stdout: 問題の文。問題がなければ ok
# requires-python: ">=3.11"
# dependencies: []
# contexts: [C, E]
# network: false
# write-scope: なし（読み取りだけ）
# ///
"""評価者の判定を rubric.json に照らす。呼出元は validate(payload) を同じ検査として呼べる。

run-maintain-site の報告を report に渡すと、rubric の not_applicable_when（weekly が null）も確かめる。
報告を渡さないときは、対象スキルの規則を not_applicable にした判定を認めない。
"""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
RUBRIC_PATH = ROOT / 'skills/assign-growth-evaluator/references/rubric.json'
SKILLS = ('run-maintain-site', 'run-cross-review')
METHODS = {'machine', 'machine+llm', 'llm'}
PASSING = {'pass', 'not_applicable'}
STATUSES = PASSING | {'fail', 'skip'}
FINDING_KEYS = {'rule_id', 'severity', 'location', 'evidence', 'suggested_fix', 'return_to'}
RETURN_TO = {'consolidate', 'improve', 'report', 'weekly-essence', 'user'}
SEVERITY = {'critical', 'high', 'medium', 'low'}


def load_rubric(path=None):
    return json.loads(Path(path or RUBRIC_PATH).read_text(encoding='utf-8'))


def expected_verdict(payload):
    """契約どおりの最終判定。材料が足りないときは None。"""
    rules = payload.get('rules')
    mechanical = payload.get('mechanical')
    findings = payload.get('findings')
    if not isinstance(rules, list) or not isinstance(mechanical, list) or not isinstance(findings, list):
        return None
    if any(isinstance(item, dict) and item.get('return_to') == 'user' for item in findings):
        return 'blocked'
    if not findings and rules and all(isinstance(item, dict) and item.get('status') in PASSING for item in rules) and all(
            isinstance(item, dict) and item.get('exit_code') == 0 and not isinstance(item.get('exit_code'), bool)
            for item in mechanical):
        return 'pass'
    return 'needs_work'


def _texts(value):
    return isinstance(value, list) and all(isinstance(item, str) and item for item in value)


def _rule_shape(rule_id, rule):
    problems = []
    if rule.get('method') not in METHODS:
        problems.append(f'rubric.json の {rule_id} の method が不正です')
    if not _texts(rule.get('targets')):
        problems.append(f'rubric.json の {rule_id} の targets が配列ではありません')
    when = rule.get('not_applicable_when')
    if when is not None and (not isinstance(when, dict) or set(when) != {'report_key', 'value'}
                             or not isinstance(when['report_key'], str)):
        problems.append(f'rubric.json の {rule_id} の not_applicable_when に report_key と value が必要です')
    if 'pass_reason_mentions' in rule and not _texts(rule['pass_reason_mentions']):
        problems.append(f'rubric.json の {rule_id} の pass_reason_mentions が文字列の配列ではありません')
    return problems


def _spec_shape(skill, spec, catalog):
    """機械検査1件の形。受け持つ規則は machine 系で、対象スキルを targets に持つ。"""
    if not isinstance(spec, dict) or not isinstance(spec.get('script'), str) or not isinstance(spec.get('args'), list) \
            or not _texts(spec.get('rules')):
        return [f'rubric.json の {skill} の機械検査に script・args・rules が必要です']
    script, problems = spec['script'], []
    for rule_id in spec['rules']:
        rule = catalog.get(rule_id)
        if rule is None:
            problems.append(f'rubric.json の {script} の規則が未知です: {rule_id}')
            continue
        if rule['method'] == 'llm':
            problems.append(f'rubric.json の {script} の {rule_id} は llm なので機械検査に結び付けられません')
        if skill not in rule['targets']:
            problems.append(f'rubric.json の {script} の {rule_id} は {skill} を targets に持ちません')
    checks = spec.get('checks')
    if checks is None:
        # 検査IDを出さない検査（cross_review.py gate）は、failed のどの値も1つの規則に結び付ける。
        if len(spec['rules']) != 1:
            problems.append(f'rubric.json の {script} は checks がないので規則を1件だけにしてください')
    elif not isinstance(checks, dict) or not all(_texts(value) for value in checks.values()):
        problems.append(f'rubric.json の {script} の checks は検査IDから規則の配列への対応です')
    elif {rule_id for value in checks.values() for rule_id in value} != set(spec['rules']):
        problems.append(f'rubric.json の {script} の checks と rules が一致しません')
    return problems


def rubric_problems(rubric):
    """rubric.json 自体の問題。空なら判定に使える。"""
    ruleset = rubric.get('rules') if isinstance(rubric, dict) else None
    if not isinstance(ruleset, list) or not ruleset:
        return ['rubric.json に規則がありません']
    catalog = {}
    for rule in ruleset:
        if not isinstance(rule, dict) or not isinstance(rule.get('id'), str):
            return ['rubric.json の規則に id がありません']
        if rule['id'] in catalog:
            return [f"rubric.json の {rule['id']} が重複しています"]
        catalog[rule['id']] = rule
    problems = [text for rule_id, rule in catalog.items() for text in _rule_shape(rule_id, rule)]
    if problems:
        return problems
    evaluation = rubric.get('evaluation')
    mechanical = evaluation.get('mechanical') if isinstance(evaluation, dict) else None
    if not isinstance(mechanical, dict):
        return ['rubric.json の evaluation.mechanical がオブジェクトではありません']
    for skill in SKILLS:
        specs = mechanical.get(skill)
        if not isinstance(specs, list):
            problems.append(f'rubric.json の {skill} の機械検査が配列ではありません')
            continue
        covered = set()
        for spec in specs:
            found = _spec_shape(skill, spec, catalog)
            problems += found
            if not found:
                covered |= set(spec['rules'])
        uncovered = [rule_id for rule_id, rule in catalog.items()
                     if rule['method'] == 'machine' and skill in rule['targets'] and rule_id not in covered]
        if uncovered:
            problems.append(f'rubric.json の {skill} で機械検査のない machine の規則があります: ' + '、'.join(uncovered))
    return problems


def _rule_problems(rule, item, skill, report):
    """規則1件の判定。not_applicable は targets と rubric の not_applicable_when に従う。"""
    rule_id, status, reason = rule['id'], item.get('status'), item.get('reason')
    problems = []
    if status not in STATUSES:
        problems.append(f'{rule_id} の status が不正です')
    if not isinstance(reason, str) or not reason.strip():
        problems.append(f'{rule_id} の reason がありません')
    elif status == 'pass':
        problems += [f'{rule_id} を pass にするには reason に {word} を書いてください'
                     for word in rule.get('pass_reason_mentions', []) if word not in reason]
    if skill is None:
        return problems
    if skill not in rule['targets']:
        if status != 'not_applicable':
            problems.append(f'{rule_id} は対象外なので not_applicable が必要です')
        return problems
    when = rule.get('not_applicable_when')
    if when is None:
        if status == 'not_applicable':
            problems.append(f'{rule_id} は対象スキルの規則なので not_applicable にできません')
        return problems
    key, value = when['report_key'], when['value']
    condition = f'報告の {key} が {json.dumps(value, ensure_ascii=False)}'
    if report is None:
        if status == 'not_applicable':
            problems.append(f'{rule_id} の not_applicable は{condition} のときだけです。報告が渡されていないので確かめられません')
    elif isinstance(report, dict) and key in report and report[key] == value:
        if status != 'not_applicable':
            problems.append(f'{rule_id} は{condition} なので not_applicable が必要です')
    elif status == 'not_applicable':
        problems.append(f'{rule_id} の not_applicable は{condition} のときだけです（今の報告は違います）')
    return problems


def _allowed(method, code, failed, checks, rule_id):
    """機械検査の結果が許す規則の状態と、その説明。fail になった検査IDの規則だけを fail に結び付ける。"""
    if code == 2:
        return {'skip'}, '終了コード2'
    if checks is None:
        hit, observed = bool(failed), 'fail あり' if failed else 'fail なし'
    else:
        owned = [check for check, rules in checks.items() if rule_id in rules]
        hits = [check for check in owned if check in failed]
        hit = bool(hits)
        observed = '、'.join(hits) + ' が fail' if hits else '、'.join(owned) + ' は fail ではない'
    if hit:
        return {'fail'}, observed
    # machine+llm の規則は、検査が通っても記録を読んで fail にできる。
    return ({'pass'} if method == 'machine' else {'pass', 'fail'}), observed


def _mechanical_problems(spec, item, catalog, indexed):
    script, code, failed, args = spec['script'], item.get('exit_code'), item.get('failed'), item.get('args')
    problems = []
    if not _texts(args):
        problems.append(f'{script} の args が文字列の配列ではありません')
    else:
        lacking = [token for token in spec['args'] if token not in args]
        if lacking:
            problems.append(f"{script} の引数に {'、'.join(lacking)} がありません")
    if isinstance(code, bool) or not isinstance(code, int):
        return problems + [f'{script} の exit_code が整数ではありません']
    if code not in (0, 1, 2):
        return problems + [f'{script} の exit_code が 0・1・2 のどれでもありません']
    if not isinstance(failed, list) or not all(isinstance(value, str) for value in failed):
        return problems + [f'{script} の failed が文字列の配列ではありません']
    if code == 0 and failed:
        problems.append(f'{script} は終了コード0なのに failed があります')
    elif code == 1 and not failed:
        problems.append(f'{script} は終了コード1なのに failed が空です')
    elif code == 2 and failed:
        problems.append(f'{script} は終了コード2なのに failed があります')
    if len(set(failed)) != len(failed):
        problems.append(f'{script} の failed に重複があります')
    checks = spec.get('checks')
    unknown = [value for value in failed if checks is not None and value not in checks]
    if unknown:
        problems.append(f'{script} の failed に対応する規則がありません: ' + '、'.join(unknown))
    for rule_id in spec['rules']:
        judged = indexed.get(rule_id)
        if judged is None:
            continue
        allowed, observed = _allowed(catalog[rule_id]['method'], code, failed, checks, rule_id)
        if judged.get('status') not in allowed:
            problems.append(f'{rule_id} は {script} の結果（{observed}）と合いません')
    return problems


def validate(payload, rubric=None, report=None):
    """問題の文を返す。空なら判定は rubric と契約に合う。report は run-maintain-site の report.json の中身。"""
    if rubric is None:
        rubric = load_rubric()
    if not isinstance(payload, dict):
        return ['判定がオブジェクトではありません']
    problems = rubric_problems(rubric)
    if problems:
        return problems
    catalog = {rule['id']: rule for rule in rubric['rules']}
    target = payload.get('target')
    skill = target.get('skill') if isinstance(target, dict) else None
    if skill not in SKILLS:
        problems.append('target.skill が run-maintain-site か run-cross-review ではありません')
        skill = None
    if not isinstance(target, dict) or not isinstance(target.get('run_dir'), str) or not target.get('run_dir'):
        problems.append('target.run_dir がありません')
    if not isinstance(payload.get('summary'), str):
        problems.append('summary が文字列ではありません')
    if report is not None and not isinstance(report, dict):
        problems.append('報告がオブジェクトではありません')

    rules = payload.get('rules')
    if not isinstance(rules, list):
        problems.append('rules が配列ではありません')
        rules = []
    indexed = {}
    for item in rules:
        if not isinstance(item, dict):
            problems.append('rules の要素がオブジェクトではありません')
            continue
        rule_id = item.get('id')
        if not isinstance(rule_id, str) or rule_id not in catalog:
            problems.append(f'未知の規則です: {rule_id}')
        elif rule_id in indexed:
            problems.append(f'{rule_id} が重複しています')
        else:
            indexed[rule_id] = item
            problems += _rule_problems(catalog[rule_id], item, skill, report)
    if len(rules) != len(catalog):
        problems.append(f'規則は {len(catalog)} 件が各1回必要です（今は {len(rules)} 件）')
    missing = [rule_id for rule_id in catalog if rule_id not in indexed]
    if missing:
        problems.append('足りない規則: ' + '、'.join(missing))

    findings = payload.get('findings')
    if not isinstance(findings, list):
        problems.append('findings が配列ではありません')
        findings = []
    finding_ids = set()
    for index, item in enumerate(findings):
        if not isinstance(item, dict):
            problems.append(f'findings[{index}] がオブジェクトではありません')
            continue
        if set(item) != FINDING_KEYS:
            problems.append(f'findings[{index}] の項目が契約と一致しません')
        rule_id = item.get('rule_id')
        if not isinstance(rule_id, str) or rule_id not in catalog:
            problems.append(f'findings[{index}] の規則が未知です: {rule_id}')
        else:
            finding_ids.add(rule_id)
        if item.get('severity') not in SEVERITY:
            problems.append(f'findings[{index}] の severity が不正です')
        if item.get('return_to') not in RETURN_TO:
            problems.append(f'findings[{index}] の return_to が不正です')
        for key in ('location', 'evidence', 'suggested_fix'):
            if not isinstance(item.get(key), str) or not item.get(key).strip():
                problems.append(f'findings[{index}] の {key} がありません')
    for rule_id, item in indexed.items():
        if item.get('status') == 'fail' and rule_id not in finding_ids:
            problems.append(f'{rule_id} は fail ですが findings がありません')

    mechanical = payload.get('mechanical')
    specs = {spec['script']: spec for spec in rubric['evaluation']['mechanical'][skill]} if skill else {}
    if not isinstance(mechanical, list) or not mechanical:
        problems.append('mechanical が空です')
        mechanical = []
    actual = set()
    for index, item in enumerate(mechanical):
        if not isinstance(item, dict):
            problems.append(f'mechanical[{index}] がオブジェクトではありません')
            continue
        script = item.get('script')
        if not isinstance(script, str) or script not in specs:
            problems.append(f'対象にない機械検査です: {script}')
        elif script in actual:
            problems.append(f'{script} が重複しています')
        else:
            actual.add(script)
            problems += _mechanical_problems(specs[script], item, catalog, indexed)
    problems += [f'必要な機械検査がありません: {script}' for script in specs if script not in actual]

    verdict = payload.get('verdict')
    if verdict not in {'pass', 'needs_work', 'blocked'}:
        problems.append('verdict が pass・needs_work・blocked のどれでもありません')
    else:
        expected = expected_verdict(payload)
        if expected and verdict != expected:
            problems.append(f'verdict は {expected} が必要です')
        if verdict == 'pass' and any(item.get('return_to') == 'user' for item in findings if isinstance(item, dict)):
            problems.append('利用者の判断が残っている判定は pass にできません')
        if verdict == 'pass' and any(item.get('status') == 'skip' for item in indexed.values()):
            problems.append('skip を含む判定は pass にできません')
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('verdict', type=Path)
    parser.add_argument('--rubric', type=Path)
    parser.add_argument('--report', type=Path, help='run-maintain-site の report.json。weekly が null かを確かめる')
    args = parser.parse_args(argv)
    try:
        payload = json.loads(args.verdict.read_text(encoding='utf-8'))
        rubric = load_rubric(args.rubric) if args.rubric else None
        report = json.loads(args.report.read_text(encoding='utf-8')) if args.report else None
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        print(f'判定を読めません: {error}', file=sys.stderr)
        return 2
    problems = validate(payload, rubric, report)
    if problems:
        print('\n'.join(problems))
        return 1
    print('ok')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
