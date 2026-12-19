#!/usr/bin/env python3
# /// script
# name: test_check_verdict
# purpose: check_verdict.py が規則の網羅・重複・未知の ID・理由・当てはまり方（機械で決められる適用条件を含む）・run.json の SHA-256・validate_run.py の結果との照合・skip への指摘・verdict の決め方を検査し、verdict.schema.json と形の判定が一致することを架空データで確かめる
# inputs:
#   - file: skills/assign-aio-evaluator/references/rubric.json、skills/assign-aio-evaluator/schemas/verdict.schema.json、templates/run.json（このファイルの位置から解決する）
# outputs:
#   - stdout: unittest の結果
#   - exit: 0 は全件合格、1 は失敗あり
# requires-python: ">=3.10"
# dependencies: [jsonschema（任意。無ければスキーマとの一致のテストだけ飛ばす）]
# contexts: [C, E]
# network: false
# write-scope: 一時ディレクトリだけ（テストの終わりに消える）
# ///
"""架空データは検査専用。実際の検索結果・効果には使用しない。"""
import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import check_verdict
from check_verdict import RUBRIC, Unreadable, main, run_check, shape_errors
from test_validate_run import add_followup, complete_fixture, fixture

try:
    import jsonschema
except ImportError:  # 任意の依存。無ければスキーマとの一致のテストだけ飛ばす
    jsonschema = None

PLUGIN = Path(__file__).resolve().parents[1]
TEMPLATE = PLUGIN / 'templates/run.json'
SCHEMA = PLUGIN / 'skills/assign-aio-evaluator/schemas/verdict.schema.json'
RULES = json.loads(RUBRIC.read_text(encoding='utf-8'))['rules']


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write(self, data, name='run.json'):
        path = self.root / name
        path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        return str(path)

    def save_snapshots(self, run):
        """記録の各資料の証跡の写しを、一時フォルダの evidence/ に作る。"""
        for row in run['sources']:
            path = self.root / row['snapshot']
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('検査専用の写し', encoding='utf-8')

    def verdict(self, run_path, skill='run-improve-aio', exit_code=0, unmet=None, error=None, overrides=None):
        """規則どおりの判定を組み立てる。overrides で規則の状態を変える。"""
        report = check_verdict.validate_run.check(run_path)[1]
        if unmet is None and exit_code == 0:
            unmet = report['unmet_checks']
        run = json.loads(Path(run_path).read_text(encoding='utf-8'))
        rules = []
        for rule in RULES:
            if skill not in rule['targets']:
                status = 'not_applicable'
            elif rule['id'] == 'AIO-001':
                status = {0: 'pass', 1: 'fail', None: 'skip'}[exit_code]
            elif rule['id'] == 'AIO-014':
                status = 'not_applicable' if exit_code == 0 else 'skip'
            elif rule['applies_if'] is not None and not check_verdict.applies(rule['applies_if'], run):
                status = 'not_applicable'
            else:
                status = 'pass'
            rules.append({'id': rule['id'], 'status': status, 'reason': '検査専用の理由'})
        for key, status in (overrides or {}).items():
            next(row for row in rules if row['id'] == key)['status'] = status
        findings = [self.finding(row['id']) for row in rules if row['status'] == 'fail']
        digest = None if exit_code is None else report['run_json_sha256']
        verdict = {'target': {'skill': skill, 'run_json': run_path, 'run_json_sha256': digest}, 'verdict': 'pass',
                   'mechanical': [{'script': 'validate_run', 'args': [run_path], 'exit_code': exit_code,
                                   'unmet_checks': unmet or [], 'error': error}],
                   'rules': rules, 'findings': findings, 'summary': '検査専用の要約'}
        statuses = {row['id']: row['status'] for row in rules}
        verdict['verdict'] = check_verdict.decide(statuses, exit_code, findings)
        return verdict

    @staticmethod
    def finding(rule_id, return_to='improve'):
        return {'rule_id': rule_id, 'severity': 'high', 'location': 'run.json', 'evidence': '検査専用の観測',
                'suggested_fix': '検査専用の直し方', 'return_to': return_to}

    def assert_ok(self, verdict, **kwargs):
        code, report = run_check(verdict, **kwargs)
        self.assertEqual((code, report['errors']), (0, []))
        return report

    def assert_error(self, verdict, fragment, **kwargs):
        code, report = run_check(verdict, **kwargs)
        self.assertEqual(code, 1)
        self.assertTrue(any(fragment in error for error in report['errors']), report['errors'])
        return report


class RuleCoverageTest(Case):
    def setUp(self):
        super().setUp()
        self.run_path = self.write(fixture())
        self.good = self.verdict(self.run_path)

    def test_correct_verdict_passes(self):
        report = self.assert_ok(self.good)
        self.assertEqual(report['expected']['verdict'], 'pass')
        self.assertEqual(report['expected']['machine_rules'], {'AIO-001': 'pass', 'AIO-014': 'not_applicable'})

    def test_unknown_rule_rejected(self):
        self.good['rules'].append({'id': 'AIO-999', 'status': 'pass', 'reason': '検査専用'})
        self.assert_error(self.good, '規則にない ID: AIO-999')

    def test_duplicate_rule_rejected(self):
        self.good['rules'].append(copy.deepcopy(self.good['rules'][1]))
        self.assert_error(self.good, '規則の重複: AIO-002')

    def test_missing_rule_rejected(self):
        self.good['rules'] = [row for row in self.good['rules'] if row['id'] != 'AIO-005']
        self.assert_error(self.good, '規則の判定がない: AIO-005')

    def test_empty_rules_rejected(self):
        self.good['rules'] = []
        self.assert_error(self.good, 'rules が空')

    def test_blank_reason_rejected(self):
        self.good['rules'][2]['reason'] = '  '
        self.assert_error(self.good, 'AIO-003: reason が空白だけ')

    def test_untargeted_rule_must_be_not_applicable(self):
        next(row for row in self.good['rules'] if row['id'] == 'AIO-016')['status'] = 'pass'
        self.assert_error(self.good, 'AIO-016: run-improve-aio は対象外')

    def test_unconditional_rule_cannot_be_not_applicable(self):
        next(row for row in self.good['rules'] if row['id'] == 'AIO-011')['status'] = 'not_applicable'
        self.assert_error(self.good, 'AIO-011: 常に当てはまる規則')

    def test_rule_outside_condition_must_be_not_applicable(self):
        # 架空の記録の knowledge は空なので、AIO-012 は当てはまらない
        self.assertEqual(next(row for row in self.good['rules'] if row['id'] == 'AIO-012')['status'], 'not_applicable')
        verdict = self.verdict(self.run_path, overrides={'AIO-012': 'pass'})
        self.assert_error(verdict, 'AIO-012: 適用条件（knowledge が空でない）が成り立たないので not_applicable（判定は pass）')

    def test_rule_within_condition_cannot_be_not_applicable(self):
        for key, condition in (('AIO-002', 'run_state が pending'), ('AIO-004', 'queries が空でない'),
                               ('AIO-005', 'observations が空でない'), ('AIO-006', 'findings が空でない'),
                               ('AIO-007', 'actions が空でない')):
            with self.subTest(rule=key):
                verdict = self.verdict(self.run_path, overrides={key: 'not_applicable'})
                self.assert_error(verdict, f'{key}: 適用条件（{condition}）が成り立つので not_applicable にしない')

    def test_empty_actions_make_action_rules_not_applicable(self):
        run = fixture()
        run['actions'] = []
        run_path = self.write(run)
        verdict = self.verdict(run_path)
        self.assertEqual({row['id']: row['status'] for row in verdict['rules'] if row['id'] in {'AIO-007', 'AIO-008', 'AIO-009'}},
                         {'AIO-007': 'not_applicable', 'AIO-008': 'not_applicable', 'AIO-009': 'not_applicable'})
        self.assert_ok(verdict)
        self.assert_error(self.verdict(run_path, overrides={'AIO-007': 'pass'}), 'AIO-007: 適用条件（actions が空でない）が成り立たない')

    def test_complete_record_needs_pending_rule_not_applicable(self):
        run = complete_fixture()
        self.save_snapshots(run)
        run_path = self.write(run)
        verdict = self.verdict(run_path)
        self.assertEqual(next(row for row in verdict['rules'] if row['id'] == 'AIO-002')['status'], 'not_applicable')
        self.assertEqual(self.assert_ok(verdict)['expected']['verdict'], 'pass')
        verdict = self.verdict(run_path, overrides={'AIO-002': 'pass'})
        self.assert_error(verdict, 'AIO-002: 適用条件（run_state が pending）が成り立たない')

    def test_condition_not_checked_when_record_invalid(self):
        # 記録の形が誤り（終了コード1）なら記録の項目を信用できないので、適用条件では判定を縛らない
        run = fixture()
        run['version'] = 2
        run_path = self.write(run)
        verdict = self.verdict(run_path, exit_code=1, error='検査専用', overrides={'AIO-012': 'pass', 'AIO-004': 'not_applicable'})
        self.assert_ok(verdict)

    def test_fail_needs_finding(self):
        next(row for row in self.good['rules'] if row['id'] == 'AIO-015')['status'] = 'fail'
        self.good['verdict'] = 'needs_work'
        self.assert_error(self.good, 'AIO-015: fail の指摘が findings にない')

    def test_finding_for_passing_rule_rejected(self):
        self.good['findings'].append(self.finding('AIO-002'))
        self.good['verdict'] = 'needs_work'
        self.assert_error(self.good, 'AIO-002: fail でも skip でもない規則への指摘')

    def test_fail_with_finding_is_needs_work(self):
        verdict = self.verdict(self.run_path, overrides={'AIO-007': 'fail'})
        self.assertEqual(verdict['verdict'], 'needs_work')
        self.assert_ok(verdict)
        verdict['verdict'] = 'pass'
        self.assert_error(verdict, 'verdict は needs_work')

    def test_skip_is_not_pass(self):
        verdict = self.verdict(self.run_path, overrides={'AIO-005': 'skip'})
        self.assertEqual(verdict['verdict'], 'needs_work')
        self.assert_ok(verdict)

    def test_skip_may_have_finding_with_return_to(self):
        verdict = self.verdict(self.run_path, overrides={'AIO-005': 'skip'})
        verdict['findings'].append(self.finding('AIO-005', return_to='observe'))
        self.assertEqual(verdict['verdict'], 'needs_work')
        self.assert_ok(verdict)
        verdict['findings'][-1]['return_to'] = 'reobserve'
        self.assert_error(verdict, 'reobserve は run-improve-aio の局面でない')
        verdict['findings'][-1]['return_to'] = 'user'
        self.assert_error(verdict, 'verdict は blocked')
        verdict['verdict'] = 'blocked'
        self.assert_ok(verdict)

    def test_user_finding_blocks(self):
        verdict = self.verdict(self.run_path, overrides={'AIO-010': 'fail'})
        verdict['findings'][0]['return_to'] = 'user'
        self.assert_error(verdict, 'verdict は blocked')
        verdict['verdict'] = 'blocked'
        self.assert_ok(verdict)

    def test_return_to_must_be_phase_of_target_skill(self):
        verdict = self.verdict(self.run_path, overrides={'AIO-009': 'fail'})
        verdict['findings'][0]['return_to'] = 'reobserve'
        self.assert_error(verdict, 'reobserve は run-improve-aio の局面でない')

    def test_args_must_name_run(self):
        self.good['mechanical'][0]['args'] = ['/elsewhere/run.json']
        self.assert_error(self.good, 'args に target の run_json がない')


class MechanicalTest(Case):
    def test_exit_code_must_match(self):
        run_path = self.write(fixture())
        verdict = self.verdict(run_path, exit_code=1, error='検査専用', unmet=[])
        self.assert_error(verdict, '終了コードが実際と違う（判定 1、実際 0）')

    def test_unmet_checks_must_match(self):
        run_path = self.write(fixture())
        verdict = self.verdict(run_path, unmet=['作った未達'])
        self.assert_error(verdict, 'unmet_checks が validate_run.py の出力と違う')

    def test_invalid_record_fails_record_rule(self):
        run_path = self.write(json.loads(TEMPLATE.read_text(encoding='utf-8')))
        verdict = self.verdict(run_path, exit_code=1, error='記録の版と具体的な目的が必要')
        self.assertEqual(verdict['verdict'], 'needs_work')
        report = self.assert_ok(verdict)
        self.assertEqual(report['expected']['machine_rules'], {'AIO-001': 'fail', 'AIO-014': 'skip'})
        next(row for row in verdict['rules'] if row['id'] == 'AIO-001')['status'] = 'pass'
        verdict['findings'] = []
        self.assert_error(verdict, 'AIO-001: validate_run.py の結果では fail')

    def test_exit_one_needs_error_and_no_unmet(self):
        run_path = self.write(json.loads(TEMPLATE.read_text(encoding='utf-8')))
        verdict = self.verdict(run_path, exit_code=1, error='', unmet=[])
        self.assert_error(verdict, '終了コード1では unmet_checks を空にし')
        verdict['mechanical'][0].update(error='検査専用', unmet_checks=['残した未達'])
        self.assert_error(verdict, '終了コード1では unmet_checks を空にし')

    def test_not_run_requires_skip_and_reason(self):
        run_path = self.write(fixture())
        verdict = self.verdict(run_path, exit_code=None, error='Python が見つからない', unmet=[])
        self.assertEqual(verdict['verdict'], 'needs_work')
        self.assert_ok(verdict)
        verdict['mechanical'][0]['error'] = None
        self.assert_error(verdict, '実行できなかった理由が error にない')
        verdict['mechanical'][0]['error'] = '検査専用'
        next(row for row in verdict['rules'] if row['id'] == 'AIO-001')['status'] = 'pass'
        self.assert_error(verdict, 'AIO-001: validate_run.py の結果では skip')

    def test_exit_zero_needs_null_error(self):
        verdict = self.verdict(self.write(fixture()), error='残した誤り')
        self.assert_error(verdict, '終了コード0では error を null にする')

    def test_not_run_needs_empty_unmet(self):
        verdict = self.verdict(self.write(fixture()), exit_code=None, error='Python が見つからない', unmet=['残した未達'])
        self.assert_error(verdict, '実行できなかったときは unmet_checks を空にする')

    def test_sha256_must_match_record(self):
        run_path = self.write(fixture())
        verdict = self.verdict(run_path)
        report = self.assert_ok(verdict)
        self.assertEqual(report['expected']['run_json_sha256'], verdict['target']['run_json_sha256'])
        verdict['target']['run_json_sha256'] = '0' * 64
        self.assert_error(verdict, 'run_json_sha256 が今の run.json と違う')

    def test_record_changed_after_verdict_rejected(self):
        run = fixture()
        run_path = self.write(run)
        verdict = self.verdict(run_path)
        run['objective'] = '判定のあとに書き換えた目的'
        self.write(run)
        self.assert_error(verdict, 'run_json_sha256 が今の run.json と違う')

    def test_sha256_required_when_validate_run_ran(self):
        verdict = self.verdict(self.write(fixture()))
        verdict['target']['run_json_sha256'] = None
        self.assert_error(verdict, 'target の run_json_sha256 がない')
        verdict = self.verdict(self.write(json.loads(TEMPLATE.read_text(encoding='utf-8'))), exit_code=1, error='検査専用')
        verdict['target']['run_json_sha256'] = None
        self.assert_error(verdict, 'target の run_json_sha256 がない')

    def test_not_run_cannot_pass(self):
        run_path = self.write(fixture())
        verdict = self.verdict(run_path, exit_code=None, error='検査専用', unmet=[])
        verdict['verdict'] = 'pass'
        self.assert_error(verdict, 'verdict は needs_work')


class ReobservationRuleTest(Case):
    def test_matching_followup_passes(self):
        run = fixture()
        add_followup(run)
        run_path = self.write(run)
        verdict = self.verdict(run_path, skill='run-observe-aio', overrides={'AIO-014': 'pass'})
        report = self.assert_ok(verdict)
        self.assertEqual(report['expected']['machine_rules']['AIO-014'], 'pass')

    def test_followup_cannot_be_not_applicable(self):
        run = fixture()
        add_followup(run)
        verdict = self.verdict(self.write(run), skill='run-observe-aio')
        self.assert_error(verdict, 'AIO-014: validate_run.py の結果では pass')

    def test_mismatched_followup_must_fail(self):
        run = fixture()
        add_followup(run, device='mobile')
        run_path = self.write(run)
        verdict = self.verdict(run_path, skill='run-observe-aio', overrides={'AIO-014': 'pass'})
        self.assert_error(verdict, 'AIO-014: validate_run.py の結果では fail')
        verdict = self.verdict(run_path, skill='run-observe-aio', overrides={'AIO-014': 'fail'})
        verdict['findings'][0]['return_to'] = 'reobserve'
        self.assert_ok(verdict)

    def test_observe_return_to_improve_phase_rejected(self):
        run = fixture()
        add_followup(run, language='en')
        verdict = self.verdict(self.write(run), skill='run-observe-aio', overrides={'AIO-014': 'fail'})
        self.assert_error(verdict, 'improve は run-observe-aio の局面でない')

    def test_observe_only_rule_applies_to_observe(self):
        run = fixture()
        add_followup(run)
        verdict = self.verdict(self.write(run), skill='run-observe-aio', overrides={'AIO-014': 'pass', 'AIO-016': 'not_applicable'})
        self.assert_error(verdict, 'AIO-016: 常に当てはまる規則')
        next(row for row in verdict['rules'] if row['id'] == 'AIO-003')['status'] = 'pass'
        self.assert_error(verdict, 'AIO-003: run-observe-aio は対象外')


class ShapeTest(Case):
    def setUp(self):
        super().setUp()
        self.good = self.verdict(self.write(fixture()))

    def mutate(self, change):
        verdict = copy.deepcopy(self.good)
        change(verdict)
        return verdict

    def mutations(self):
        def drop(key):
            return lambda v: v.pop(key)

        def setter(path, value):
            def apply(v):
                node = v
                for key in path[:-1]:
                    node = node[key]
                node[path[-1]] = value
            return apply

        return [
            drop('summary'),
            setter(['extra'], 1),
            setter(['target', 'skill'], 'run-other'),
            setter(['target', 'run_json'], ''),
            setter(['target', 'extra'], 1),
            lambda v: v['target'].pop('run_json_sha256'),
            setter(['target', 'run_json_sha256'], 'abc'),
            setter(['target', 'run_json_sha256'], 'A' * 64),
            setter(['target', 'run_json_sha256'], 1),
            setter(['verdict'], 'ok'),
            setter(['mechanical'], []),
            lambda v: v['mechanical'].append(copy.deepcopy(v['mechanical'][0])),
            setter(['mechanical', 0, 'script'], 'check_report'),
            setter(['mechanical', 0, 'exit_code'], 2),
            setter(['mechanical', 0, 'exit_code'], True),
            setter(['mechanical', 0, 'exit_code'], '0'),
            setter(['mechanical', 0, 'args'], 'run.json'),
            setter(['mechanical', 0, 'unmet_checks'], [1]),
            setter(['mechanical', 0, 'error'], 3),
            lambda v: v['mechanical'][0].pop('error'),
            setter(['mechanical', 0], 'validate_run'),
            setter(['rules'], []),
            setter(['rules'], {}),
            setter(['rules', 0, 'id'], 'SLG-001'),
            setter(['rules', 0, 'id'], 1),
            setter(['rules', 0, 'status'], 'ok'),
            setter(['rules', 0, 'reason'], ''),
            lambda v: v['rules'][0].pop('reason'),
            setter(['findings'], {}),
            lambda v: v['findings'].append(dict(self.finding('AIO-002'), return_to='publish')),
            lambda v: v['findings'].append(dict(self.finding('AIO-002'), severity='minor')),
            lambda v: v['findings'].append(dict(self.finding('AIO-002'), rule_id='X-1')),
            lambda v: v['findings'].append(dict(self.finding('AIO-002'), evidence='')),
            lambda v: v['findings'].append(dict(self.finding('AIO-002'), extra=1)),
            setter(['summary'], ''),
        ]

    def test_each_shape_error_rejected(self):
        for change in self.mutations():
            with self.subTest(change=change):
                self.assertTrue(shape_errors(self.mutate(change)))
                self.assertEqual(run_check(self.mutate(change))[0], 1)

    def test_not_object_rejected(self):
        self.assertEqual(shape_errors([]), ['判定が JSON のオブジェクトでない'])

    @unittest.skipIf(jsonschema is None, 'jsonschema がない')
    def test_schema_agrees_on_shape(self):
        schema = json.loads(SCHEMA.read_text(encoding='utf-8'))
        jsonschema.Draft202012Validator.check_schema(schema)
        validator = jsonschema.Draft202012Validator(schema)
        self.assertEqual(list(validator.iter_errors(self.good)), [])
        self.assertEqual(shape_errors(self.good), [])
        for change in self.mutations():
            verdict = self.mutate(change)
            with self.subTest(change=change):
                self.assertTrue(list(validator.iter_errors(verdict)))
                self.assertTrue(shape_errors(verdict))

    def test_schema_return_to_matches_manifests(self):
        schema = json.loads(SCHEMA.read_text(encoding='utf-8'))
        allowed = set(schema['properties']['findings']['items']['properties']['return_to']['enum'])
        self.assertEqual(allowed, check_verdict.all_repair_phases() | {'user'})

    def test_rubric_ids_are_sequential_and_targets_known(self):
        self.assertEqual([rule['id'] for rule in RULES], [f'AIO-{n:03d}' for n in range(1, len(RULES) + 1)])
        for rule in RULES:
            self.assertTrue(set(rule['targets']) <= set(check_verdict.SKILLS), rule['id'])
            self.assertEqual(rule['method'] == 'machine', rule['mechanical'] is not None, rule['id'])
            self.assertTrue(rule['basis'].strip() and rule['check'].strip(), rule['id'])


class UnreadableTest(Case):
    def setUp(self):
        super().setUp()
        self.run_path = self.write(fixture())
        self.good = self.verdict(self.run_path)

    def rubric(self, data):
        return self.write(data, 'rubric.json')

    def test_missing_rubric(self):
        with self.assertRaises(Unreadable):
            run_check(self.good, rubric_path=str(self.root / 'none.json'))

    def test_bad_rubric_shapes(self):
        base = json.loads(RUBRIC.read_text(encoding='utf-8'))
        unknown_signal = copy.deepcopy(base)
        unknown_signal['rules'][0]['mechanical']['signal'] = 'other'
        duplicate = copy.deepcopy(base)
        duplicate['rules'].append(copy.deepcopy(base['rules'][0]))
        machine_without_signal = copy.deepcopy(base)
        machine_without_signal['rules'][0]['mechanical'] = None
        cases = [unknown_signal, duplicate, machine_without_signal, {'rules': []}, {'rules': [{'id': 'AIO-001'}]}]
        index = {rule['id']: n for n, rule in enumerate(base['rules'])}
        for key, condition in (('AIO-004', {'field': 'other', 'nonempty': True}),
                               ('AIO-004', {'field': 'queries', 'nonempty': False}),
                               ('AIO-004', {'field': 'queries'}),
                               ('AIO-002', {'field': 'run_state', 'equals': 1}),
                               ('AIO-002', {'field': 'run_state', 'equals': 'pending', 'nonempty': True}),
                               ('AIO-004', 'queries'),
                               ('AIO-011', {'field': 'queries', 'nonempty': True}),
                               ('AIO-001', {'field': 'queries', 'nonempty': True})):
            data = copy.deepcopy(base)
            data['rules'][index[key]]['applies_if'] = condition
            cases.append(data)
        without_condition = copy.deepcopy(base)
        without_condition['rules'][index['AIO-004']].pop('applies_if')
        cases.append(without_condition)
        for data in cases:
            with self.subTest(data=str(data)[:60]):
                with self.assertRaises(Unreadable):
                    run_check(self.good, rubric_path=self.rubric(data))

    def test_missing_run(self):
        with self.assertRaises(Unreadable):
            run_check(self.good, run_path=str(self.root / 'none.json'))

    def test_run_override(self):
        other = self.write(fixture(), 'other.json')
        self.assertEqual(run_check(self.good, run_path=other)[0], 0)

    def test_unreadable_manifest(self):
        with mock.patch.object(check_verdict, 'PLUGIN_ROOT', self.root):
            with self.assertRaises(Unreadable):
                check_verdict.repair_phases('run-improve-aio')


class CommandTest(Case):
    def call(self, argv, stdin=''):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(argv, stdin=io.StringIO(stdin))
        return code, json.loads(out.getvalue())

    def test_file_and_stdin(self):
        run_path = self.write(fixture())
        verdict = self.verdict(run_path)
        path = self.write(verdict, 'verdict.json')
        self.assertEqual(self.call([path])[0], 0)
        code, report = self.call(['-'], json.dumps(verdict, ensure_ascii=False))
        self.assertEqual((code, report['ok']), (0, True))

    def test_error_exit_one(self):
        verdict = self.verdict(self.write(fixture()))
        verdict['verdict'] = 'blocked'
        code, report = self.call(['-', '--rubric', str(RUBRIC)], json.dumps(verdict))
        self.assertEqual((code, report['ok']), (1, False))

    def test_unreadable_exit_two(self):
        code, report = self.call(['-'], '{not json')
        self.assertEqual(code, 2)
        self.assertIn('判定を読めません', report['errors'][0])
        code, _ = self.call([str(self.root / 'none.json')])
        self.assertEqual(code, 2)
        verdict = self.verdict(self.write(fixture()))
        code, _ = self.call(['-', '--run', str(self.root / 'none.json')], json.dumps(verdict))
        self.assertEqual(code, 2)


if __name__ == '__main__':
    unittest.main()
