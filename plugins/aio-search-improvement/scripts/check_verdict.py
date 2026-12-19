#!/usr/bin/env python3
# /// script
# name: check_verdict
# purpose: assign-aio-evaluator の判定（verdict）が、今の run.json（SHA-256）に対して規則を各1回理由つきで判定し、validate_run.py の実際の結果・規則の当てはまり方（機械で決められる適用条件を含む）・verdict の決め方と一致するかを検査する
# inputs:
#   - argv: <verdict.json の絶対パス か -（標準入力）> [--run <run.json の絶対パス>] [--rubric <rubric.json の絶対パス>]
#   - stdin: 判定の JSON（第1引数が - のとき）
#   - file: skills/assign-aio-evaluator/references/rubric.json（既定の規則。このスクリプトの位置から解決する）
#   - file: skills/<対象のスキル>/workflow-manifest.json（return_to に使える局面）
#   - file: validate_run.py（同じフォルダ。import して同じ検査を実行する）
# outputs:
#   - stdout: JSON {ok, errors, expected}
#   - exit: 0 は判定が一致、1 は判定に誤りがある、2 は判定・規則・記録が読めない
# requires-python: ">=3.10"
# dependencies: []
# contexts: [C, E]
# network: false
# write-scope: なし（読み取りだけ）
# ///
"""assign-aio-evaluator の判定を、規則と validate_run.py の結果に照らして検査する。

形は schemas/verdict.schema.json と同じ条件で確かめ、そのうえで次を確かめる。
target の run_json_sha256 が今の run.json と同じであること、
規則が各1回で理由があること、対象のスキルに当てはまらない規則が not_applicable であること、
rubric の applies_if（機械で決められる適用条件）どおりに not_applicable を付けていること、
machine の規則が validate_run.py の実際の結果どおりであること、fail に指摘があり、
指摘が fail か skip の規則にだけあること、return_to が対象のスキルの局面か user であること、
verdict が決め方どおりであること。
"""
import argparse
from collections import Counter
import importlib.util
import json
from pathlib import Path
import re
import sys

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
RUBRIC = PLUGIN_ROOT / 'skills/assign-aio-evaluator/references/rubric.json'
SKILLS = ('run-improve-aio', 'run-observe-aio')
VERDICTS = {'pass', 'needs_work', 'blocked'}
STATUSES = {'pass', 'fail', 'skip', 'not_applicable'}
SEVERITIES = {'critical', 'high', 'medium', 'low'}
SIGNALS = {'exit_code', 'reobservation_gaps'}
RULE_ID = re.compile(r'^AIO-[0-9]{3}$')
SHA256 = re.compile(r'^[0-9a-f]{64}$')
RUN_FIELDS = {'run_state', 'sources', 'queries', 'observations', 'metrics', 'findings', 'actions', 'knowledge', 'pending'}
TOP_KEYS = {'target', 'verdict', 'mechanical', 'rules', 'findings', 'summary'}
TARGET_KEYS = {'skill', 'run_json', 'run_json_sha256'}
MECHANICAL_KEYS = {'script', 'args', 'exit_code', 'unmet_checks', 'error'}
FINDING_KEYS = {'rule_id', 'severity', 'location', 'evidence', 'suggested_fix', 'return_to'}


class Unreadable(Exception):
    """判定・規則・記録が読めない（終了コード2）。"""


def load_validate_run():
    # -I では -P が効き、スクリプトのフォルダが sys.path に入らないため、場所を指定して読み込む
    spec = importlib.util.spec_from_file_location('validate_run', Path(__file__).resolve().parent / 'validate_run.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


validate_run = load_validate_run()


def text(value):
    return isinstance(value, str) and len(value) >= 1


def strings(value):
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def exact(row, keys):
    return isinstance(row, dict) and set(row) == keys


def repair_phases(skill):
    """直す先に選べる局面（prompts を持つ局面）。workflow-manifest.json の phases から読む。"""
    manifest = PLUGIN_ROOT / 'skills' / skill / 'workflow-manifest.json'
    try:
        phases = json.loads(manifest.read_text(encoding='utf-8'))['phases']
        return {phase['id'] for phase in phases if 'prompt' in phase}
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Unreadable(f'{skill} の局面を読めません: {error}') from error


def all_repair_phases():
    result = set()
    for skill in SKILLS:
        result |= repair_phases(skill)
    return result


def shape_errors(verdict):
    """schemas/verdict.schema.json と同じ条件で形を確かめる。"""
    if not isinstance(verdict, dict):
        return ['判定が JSON のオブジェクトでない']
    errors = []
    if set(verdict) != TOP_KEYS:
        missing, extra = sorted(TOP_KEYS - set(verdict)), sorted(set(verdict) - TOP_KEYS)
        return [f'判定の項目が違う（不足: {missing}、余分: {extra}）']
    target = verdict['target']
    if not (exact(target, TARGET_KEYS) and target['skill'] in SKILLS and text(target['run_json'])
            and (target['run_json_sha256'] is None or (isinstance(target['run_json_sha256'], str) and SHA256.match(target['run_json_sha256'])))):
        errors.append('target は skill（run-improve-aio か run-observe-aio）・run_json・run_json_sha256（64桁の16進か null）だけを持つ')
    if verdict['verdict'] not in VERDICTS:
        errors.append('verdict は pass・needs_work・blocked のどれか')
    mechanical = verdict['mechanical']
    if not (isinstance(mechanical, list) and len(mechanical) == 1):
        errors.append('mechanical は validate_run の1件だけ')
    else:
        row = mechanical[0]
        code = row.get('exit_code') if isinstance(row, dict) else None
        if not (exact(row, MECHANICAL_KEYS) and row['script'] == 'validate_run' and strings(row['args'])
                and (code is None or (type(code) is int and code in (0, 1)))
                and strings(row['unmet_checks']) and (row['error'] is None or isinstance(row['error'], str))):
            errors.append('mechanical の項目が違う（script・args・exit_code は0か1か null・unmet_checks・error）')
    rules = verdict['rules']
    if not (isinstance(rules, list) and rules):
        errors.append('rules が空か配列でない')
    else:
        for row in rules:
            if not (exact(row, {'id', 'status', 'reason'}) and isinstance(row['id'], str) and RULE_ID.match(row['id'])
                    and row['status'] in STATUSES and text(row['reason'])):
                errors.append(f'rules の項目が違う: {json.dumps(row, ensure_ascii=False)}')
    findings = verdict['findings']
    phases = all_repair_phases() | {'user'}
    if not isinstance(findings, list):
        errors.append('findings が配列でない')
    else:
        for row in findings:
            if not (exact(row, FINDING_KEYS) and isinstance(row['rule_id'], str) and RULE_ID.match(row['rule_id'])
                    and row['severity'] in SEVERITIES and row['return_to'] in phases
                    and all(text(row[key]) for key in ('location', 'evidence', 'suggested_fix'))):
                errors.append(f'findings の項目が違う: {json.dumps(row, ensure_ascii=False)}')
    if not text(verdict['summary']):
        errors.append('summary が空')
    return errors


def valid_condition(condition):
    """applies_if の形: {field, nonempty: true} か {field, equals: 文字列}。field は run.json の項目。"""
    if not (isinstance(condition, dict) and condition.get('field') in RUN_FIELDS):
        return False
    if set(condition) == {'field', 'nonempty'}:
        return condition['nonempty'] is True
    return set(condition) == {'field', 'equals'} and isinstance(condition['equals'], str)


def applies(condition, run):
    value = run[condition['field']]
    return bool(value) if 'nonempty' in condition else value == condition['equals']


def describe(condition):
    if 'nonempty' in condition:
        return f"{condition['field']} が空でない"
    return f"{condition['field']} が {condition['equals']}"


def load_rubric(path):
    try:
        rules = json.loads(Path(path).read_text(encoding='utf-8'))['rules']
        result = {}
        for rule in rules:
            key = rule['id']
            ok = (isinstance(key, str) and RULE_ID.match(key) and key not in result
                  and strings(rule['targets']) and type(rule['conditional']) is bool
                  and rule['method'] in {'machine', 'llm', 'machine+llm'})
            if rule['method'] == 'machine':
                ok = ok and rule['mechanical']['signal'] in SIGNALS
            if rule['applies_if'] is not None:
                # 機械で決められる適用条件は、条件つきの llm の規則にだけ書く
                ok = ok and rule['conditional'] and rule['method'] == 'llm' and valid_condition(rule['applies_if'])
            if not ok:
                raise ValueError(f'規則の形が違う: {key}')
            result[key] = rule
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise Unreadable(f'規則を読めません: {error}') from error
    if not result:
        raise Unreadable('規則が空')
    return result


def actual_result(run_path):
    """validate_run.py と同じ検査を実行し、終了コード・出力・再観測の有無と未達・記録（終了コード0のときだけ）を返す。"""
    if not Path(run_path).is_file():
        raise Unreadable(f'記録が見つかりません: {run_path}')
    code, report = validate_run.check(run_path)
    gaps = []
    followup = False
    run = None
    if code == 0:
        run = json.loads(Path(run_path).read_text(encoding='utf-8'))
        followup = any(row['phase'] == 'followup' for row in run['observations'])
        gaps = validate_run.reobservation_gaps(run)
    return code, report, followup, gaps, run


def machine_status(signal, code, followup, gaps):
    """machine の規則が取るべき状態。code が None なら評価者は validate_run.py を実行できていない。"""
    if signal == 'exit_code':
        return {None: 'skip', 0: 'pass', 1: 'fail'}[code]
    if code != 0:
        return 'skip'
    if not followup:
        return 'not_applicable'
    return 'fail' if gaps else 'pass'


def decide(statuses, exit_code, findings):
    if any(row['return_to'] == 'user' for row in findings):
        return 'blocked'
    if exit_code == 0 and all(status in {'pass', 'not_applicable'} for status in statuses.values()):
        return 'pass'
    return 'needs_work'


def semantic_errors(verdict, rubric, actual):
    errors = []
    skill = verdict['target']['skill']
    code, report, followup, gaps, run = actual
    row = verdict['mechanical'][0]
    claimed = row['exit_code']
    if verdict['target']['run_json'] not in row['args']:
        errors.append('mechanical の args に target の run_json がない')
    digest, current = verdict['target']['run_json_sha256'], report['run_json_sha256']
    if digest is None and claimed is not None:
        errors.append('target の run_json_sha256 がない（validate_run.py の出力の run_json_sha256 を写す）')
    elif digest is not None and digest != current:
        errors.append('target の run_json_sha256 が今の run.json と違う（判定のあとに記録が変わったか、別の記録を見ている）')
    if claimed is None:
        if not (isinstance(row['error'], str) and row['error'].strip()):
            errors.append('validate_run.py を実行できなかった理由が error にない')
        if row['unmet_checks']:
            errors.append('validate_run.py を実行できなかったときは unmet_checks を空にする')
    elif claimed != code:
        errors.append(f'validate_run.py の終了コードが実際と違う（判定 {claimed}、実際 {code}）')
    elif code == 0:
        if row['unmet_checks'] != report['unmet_checks']:
            errors.append('mechanical の unmet_checks が validate_run.py の出力と違う')
        if row['error'] is not None:
            errors.append('終了コード0では error を null にする')
    elif row['unmet_checks'] or not (isinstance(row['error'], str) and row['error'].strip()):
        errors.append('終了コード1では unmet_checks を空にし、error に validate_run.py の error を書く')
    counts = Counter(item['id'] for item in verdict['rules'])
    errors += [f'規則にない ID: {key}' for key in sorted(set(counts) - set(rubric))]
    errors += [f'規則の重複: {key}' for key, count in sorted(counts.items()) if count > 1]
    errors += [f'規則の判定がない: {key}' for key in sorted(set(rubric) - set(counts))]
    errors += [f"{item['id']}: reason が空白だけ" for item in verdict['rules'] if not item['reason'].strip()]
    statuses = {item['id']: item['status'] for item in verdict['rules'] if item['id'] in rubric}
    effective = None if claimed is None else code
    expected = {}
    for key, rule in rubric.items():
        status = statuses.get(key)
        if status is None:
            continue
        if skill not in rule['targets']:
            if status != 'not_applicable':
                errors.append(f'{key}: {skill} は対象外なので not_applicable')
            continue
        if rule['method'] == 'machine':
            expected[key] = machine_status(rule['mechanical']['signal'], effective, followup, gaps)
            if status != expected[key]:
                errors.append(f'{key}: validate_run.py の結果では {expected[key]}（判定は {status}）')
        elif status == 'not_applicable' and not rule['conditional']:
            errors.append(f'{key}: 常に当てはまる規則を not_applicable にしている')
        elif run is not None and rule['applies_if'] is not None:
            condition = rule['applies_if']
            if applies(condition, run) and status == 'not_applicable':
                errors.append(f'{key}: 適用条件（{describe(condition)}）が成り立つので not_applicable にしない')
            elif not applies(condition, run) and status != 'not_applicable':
                errors.append(f'{key}: 適用条件（{describe(condition)}）が成り立たないので not_applicable（判定は {status}）')
    failed = {key for key, status in statuses.items() if status == 'fail'}
    skipped = {key for key, status in statuses.items() if status == 'skip'}
    noted = {item['rule_id'] for item in verdict['findings']}
    errors += [f'{key}: fail の指摘が findings にない' for key in sorted(failed - noted)]
    # skip の規則への指摘は任意。足りない証跡を作る局面を return_to に書けば、呼出元が戻る先になる
    errors += [f'{key}: fail でも skip でもない規則への指摘がある' for key in sorted(noted - failed - skipped)]
    allowed = repair_phases(skill) | {'user'}
    errors += [f"{item['rule_id']}: return_to の {item['return_to']} は {skill} の局面でない"
               for item in verdict['findings'] if item['return_to'] not in allowed]
    decided = decide(statuses, claimed, verdict['findings'])
    if verdict['verdict'] != decided:
        errors.append(f"verdict は {decided}（判定は {verdict['verdict']}）")
    summary = {'verdict': decided, 'validate_run_exit_code': code, 'run_json_sha256': current, 'machine_rules': expected}
    return errors, summary


def run_check(verdict, rubric_path=RUBRIC, run_path=None):
    """判定を検査し、終了コードと出力を返す。"""
    rubric = load_rubric(rubric_path)
    errors = shape_errors(verdict)
    if errors:
        return 1, {'ok': False, 'errors': errors, 'expected': None}
    actual = actual_result(run_path or verdict['target']['run_json'])
    errors, expected = semantic_errors(verdict, rubric, actual)
    return (1 if errors else 0), {'ok': not errors, 'errors': errors, 'expected': expected}


def read_verdict(source, stdin):
    try:
        raw = stdin.read() if source == '-' else Path(source).read_text(encoding='utf-8')
        return json.loads(raw)
    except (OSError, ValueError) as error:
        raise Unreadable(f'判定を読めません: {error}') from error


def main(argv=None, stdin=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('verdict', help='判定の JSON の絶対パス。- なら標準入力')
    parser.add_argument('--run', help='run.json の絶対パス。省略すると判定の target.run_json')
    parser.add_argument('--rubric', default=str(RUBRIC), help='rubric.json の絶対パス')
    args = parser.parse_args(argv)
    try:
        verdict = read_verdict(args.verdict, stdin or sys.stdin)
        code, report = run_check(verdict, args.rubric, args.run)
    except Unreadable as error:
        code, report = 2, {'ok': False, 'errors': [str(error)], 'expected': None}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
