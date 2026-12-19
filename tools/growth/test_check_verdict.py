"""評価者の判定が12規則と機械検査に合うかの検査。"""

import copy
import importlib.util
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / 'plugins/senpai-lab-growth/scripts/check_verdict.py'
CROSS_REVIEW = REPO / 'plugins/senpai-lab-growth/scripts/cross_review.py'
RUBRIC_PATH = REPO / 'plugins/senpai-lab-growth/skills/assign-growth-evaluator/references/rubric.json'
SCHEMA_PATH = REPO / 'plugins/senpai-lab-growth/skills/assign-growth-evaluator/schemas/verdict.schema.json'
# SLG-009 を pass にするときの理由。3つの担当の確かめ方を書く（値は偽の例）。
AI_REASON = 'Codex は起動直前の利用枠が42%で動いた。Claude と Grok は残量を確かめる方法がなく、利用者の判断待ちと記録されている'
WEEKLY = {'week': '2026-12-14', 'essence': '本質は1つ', 'primary_sources': ['https://example.invalid/video'],
          'verdict': 'ready', 'issues': []}


def load(path=SCRIPT, name='check_verdict'):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class VerdictCheckTest(unittest.TestCase):
    def setUp(self):
        self.mod = load()
        self.rubric = json.loads(RUBRIC_PATH.read_text(encoding='utf-8'))
        self.rules = {rule['id']: rule for rule in self.rubric['rules']}

    def mechanical(self, skill, failed=None, exits=None):
        """failed は検査ごとの fail の検査ID。fail があれば終了コード1、exits で上書きする。"""
        failed, exits = failed or {}, exits or {}
        rows = []
        for spec in self.rubric['evaluation']['mechanical'][skill]:
            ids = list(failed.get(spec['script'], []))
            rows.append({'script': spec['script'], 'args': list(spec['args']) + ['対象'],
                         'exit_code': exits.get(spec['script'], 1 if ids else 0), 'failed': ids})
        return rows

    def rules_for(self, skill, **overrides):
        rows = []
        for rule in self.rubric['rules']:
            status = 'pass' if skill in rule['targets'] else 'not_applicable'
            reason = AI_REASON if rule['id'] == 'SLG-009' else f'{rule["id"]} を記録で確認'
            rows.append({'id': rule['id'], 'status': status, 'reason': reason})
        for rule_id, changes in overrides.items():
            next(item for item in rows if item['id'] == rule_id).update(changes)
        return rows

    def payload(self, skill='run-maintain-site', verdict='pass', findings=None, failed=None, exits=None, **overrides):
        folder = 'maintain-site' if skill == 'run-maintain-site' else 'cross-review'
        return {
            'target': {'skill': skill, 'run_dir': f'knowledge/local/{folder}/20261219-000000'},
            'verdict': verdict,
            'mechanical': self.mechanical(skill, failed, exits),
            'rules': self.rules_for(skill, **overrides),
            'findings': findings or [],
            'summary': '判定の要約です。',
        }

    def finding(self, rule_id, return_to='report'):
        return {'rule_id': rule_id, 'severity': 'high', 'location': 'report.json:1',
                'evidence': '記録と一致しない', 'suggested_fix': '記録に合わせる', 'return_to': return_to}

    def failing(self, skill, rules, failed, **extra):
        """指定の規則だけを fail にし、指摘を付けた needs_work の判定。"""
        return self.payload(skill, 'needs_work', findings=[self.finding(rule) for rule in rules], failed=failed,
                            **{rule: {'status': 'fail'} for rule in rules}, **extra)

    def problems(self, payload, **kwargs):
        return self.mod.validate(payload, **kwargs)

    def assertProblem(self, text, problems):
        self.assertTrue(any(text in item for item in problems), problems)

    def test_schema_requires_each_rubric_rule_once(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding='utf-8'))
        rules = schema['properties']['rules']
        self.assertEqual((rules['minItems'], rules['maxItems']), (12, 12))
        self.assertEqual(schema['properties']['mechanical']['minItems'], 1)
        ids = [item['contains']['properties']['id']['const'] for item in rules['allOf']]
        self.assertEqual(ids, [rule['id'] for rule in self.rubric['rules']])
        self.assertEqual(len(self.rubric['rules']), 12)
        self.assertEqual(set(self.rubric['evaluation']['mechanical']), {'run-maintain-site', 'run-cross-review'})
        self.assertEqual(self.mod.rubric_problems(self.rubric), [])

    def test_both_skills_pass_and_validate_is_importable(self):
        self.assertEqual(self.mod.validate(self.payload()), [])
        self.assertEqual(self.mod.validate(self.payload('run-cross-review')), [])
        self.assertEqual(self.mod.expected_verdict(self.payload()), 'pass')
        self.assertEqual(self.problems(self.payload(), report={'weekly': WEEKLY}), [])

    def test_required_rules_come_from_rubric(self):
        """必要な規則の集合は rubric.json から取る。規則を減らした rubric では11件で足りる。"""
        smaller = copy.deepcopy(self.rubric)
        smaller['rules'] = [rule for rule in smaller['rules'] if rule['id'] != 'SLG-010']
        body = self.payload()
        body['rules'] = [item for item in body['rules'] if item['id'] != 'SLG-010']
        self.assertEqual(self.mod.validate(body, smaller), [])
        self.assertProblem('規則は 12 件が各1回必要です（今は 11 件）', self.mod.validate(body))
        self.assertProblem('足りない規則: SLG-010', self.mod.validate(body))

    def test_rejects_empty_unknown_duplicate_and_missing_rules(self):
        empty = self.payload()
        empty['rules'] = []
        empty['mechanical'] = []
        problems = self.problems(empty)
        self.assertProblem('規則は 12 件が各1回必要です（今は 0 件）', problems)
        self.assertProblem('mechanical が空です', problems)
        self.assertProblem('足りない規則: SLG-001', problems)
        unknown = self.payload()
        unknown['rules'][0]['id'] = 'SLG-099'
        self.assertProblem('未知の規則です: SLG-099', self.problems(unknown))
        self.assertProblem('足りない規則: SLG-001', self.problems(unknown))
        duplicate = self.payload()
        duplicate['rules'][1] = dict(duplicate['rules'][0])
        self.assertProblem('SLG-001 が重複しています', self.problems(duplicate))
        self.assertProblem('足りない規則: SLG-002', self.problems(duplicate))
        extra = self.payload()
        extra['rules'].append(dict(extra['rules'][0]))
        self.assertProblem('規則は 12 件が各1回必要です（今は 13 件）', self.problems(extra))
        broken = self.payload()
        broken['rules'] = 'SLG-001'
        self.assertProblem('rules が配列ではありません', self.problems(broken))
        broken['rules'] = ['SLG-001']
        self.assertProblem('rules の要素がオブジェクトではありません', self.problems(broken))

    def test_rejects_blank_reason_skip_in_pass_and_user_pass(self):
        blank = self.payload()
        blank['rules'][3]['reason'] = ' '
        self.assertProblem('SLG-004 の reason がありません', self.problems(blank))
        status = self.payload(**{'SLG-006': {'status': 'unknown'}})
        self.assertProblem('SLG-006 の status が不正です', self.problems(status))
        skipped = self.payload(**{'SLG-006': {'status': 'skip'}})
        self.assertProblem('skip を含む判定は pass にできません', self.problems(skipped))
        self.assertProblem('verdict は needs_work が必要です', self.problems(skipped))
        unresolved = self.payload(findings=[self.finding('SLG-006')])
        self.assertProblem('verdict は needs_work が必要です', self.problems(unresolved))
        user = self.payload(findings=[self.finding('SLG-006', 'user')])
        self.assertProblem('利用者の判断が残っている判定は pass にできません', self.problems(user))
        self.assertProblem('verdict は blocked が必要です', self.problems(user))
        blocked = self.payload(verdict='blocked', findings=[self.finding('SLG-006', 'user')])
        self.assertEqual(self.problems(blocked), [])

    def test_not_applicable_follows_target_skill(self):
        cross_gap = self.payload('run-cross-review', **{'SLG-004': {'status': 'pass'}})
        self.assertProblem('SLG-004 は対象外なので not_applicable が必要です', self.problems(cross_gap))
        targeted = self.payload(**{'SLG-006': {'status': 'not_applicable'}})
        self.assertProblem('SLG-006 は対象スキルの規則なので not_applicable にできません', self.problems(targeted))

    def test_weekly_null_accepts_not_applicable_for_primary_source_and_essence(self):
        """rubric の条件どおり、報告の weekly が null なら SLG-004・SLG-012 は not_applicable。"""
        quiet = {rule: {'status': 'not_applicable', 'reason': '報告の weekly が null'} for rule in ('SLG-004', 'SLG-012')}
        self.assertEqual(self.problems(self.payload(**quiet), report={'weekly': None}), [])
        judged = self.payload()
        problems = self.problems(judged, report={'weekly': None})
        for rule in ('SLG-004', 'SLG-012'):
            self.assertProblem(f'{rule} は報告の weekly が null なので not_applicable が必要です', problems)
        self.assertProblem('SLG-004 は報告の weekly が null なので', self.problems(
            self.payload(**{'SLG-004': {'status': 'skip'}}, verdict='needs_work'), report={'weekly': None}))

    def test_not_applicable_is_rejected_when_condition_does_not_hold(self):
        quiet = self.payload(**{'SLG-004': {'status': 'not_applicable'}})
        self.assertProblem('SLG-004 の not_applicable は報告の weekly が null のときだけです（今の報告は違います）',
                           self.problems(quiet, report={'weekly': WEEKLY}))
        self.assertProblem('SLG-004 の not_applicable は報告の weekly が null のときだけです（今の報告は違います）',
                           self.problems(quiet, report={'summary': 'weekly がない'}))
        self.assertProblem('報告が渡されていないので確かめられません', self.problems(quiet))
        self.assertProblem('報告がオブジェクトではありません', self.problems(quiet, report=[None]))
        # SLG-006 には条件がないので、weekly が null でも not_applicable にできない。
        other = self.payload(**{'SLG-006': {'status': 'not_applicable'}})
        self.assertProblem('SLG-006 は対象スキルの規則なので not_applicable にできません',
                           self.problems(other, report={'weekly': None}))
        # run-cross-review では SLG-004 は targets にないので、報告がなくても not_applicable。
        self.assertEqual(self.problems(self.payload('run-cross-review')), [])

    def test_failed_ids_map_to_individual_rules(self):
        """同じ検査に属する規則でも、fail になった検査IDの規則だけを fail にする。"""
        private = self.failing('run-maintain-site', ['SLG-003'], {'check_invariants': ['INV-private']})
        self.assertEqual(self.problems(private), [])
        too_many = self.failing('run-maintain-site', ['SLG-001', 'SLG-003'], {'check_invariants': ['INV-private']})
        self.assertProblem('SLG-001 は check_invariants の結果（INV-protected は fail ではない）と合いません',
                           self.problems(too_many))
        passed = self.payload(verdict='needs_work', failed={'check_invariants': ['INV-private']})
        self.assertProblem('SLG-003 は check_invariants の結果（INV-private が fail）と合いません', self.problems(passed))
        everything = self.failing('run-maintain-site', ['SLG-001', 'SLG-002', 'SLG-003'],
                                  {'check_invariants': ['INV-protected', 'INV-reserved', 'INV-private']})
        self.assertEqual(self.problems(everything), [])
        actions = self.failing('run-maintain-site', ['SLG-005'], {'check_report': ['REP-actions']})
        self.assertEqual(self.problems(actions), [])
        sources = self.failing('run-maintain-site', ['SLG-007'], {'check_report': ['REP-sources']})
        self.assertEqual(self.problems(sources), [])
        shape = self.failing('run-maintain-site', ['SLG-007'], {'check_report': ['REP-shape']})
        problems = self.problems(shape)
        self.assertProblem('SLG-007 は check_report の結果（REP-sources は fail ではない）と合いません', problems)
        self.assertProblem('SLG-008 は check_report の結果（REP-shape が fail）と合いません', problems)
        patch_fail = self.failing('run-cross-review', ['SLG-001'], {'check_invariants': ['INV-patch']})
        self.assertEqual(self.problems(patch_fail), [])
        # machine+llm の規則は、検査が通っても記録を読んで fail にできる。
        llm_part = self.failing('run-maintain-site', ['SLG-003'], {})
        self.assertEqual(self.problems(llm_part), [])
        # machine の規則は、検査が通ったのに fail にはできない。
        contradicted = self.failing('run-maintain-site', ['SLG-002'], {})
        self.assertProblem('SLG-002 は check_invariants の結果（INV-reserved は fail ではない）と合いません',
                           self.problems(contradicted))

    def test_gate_reasons_belong_to_its_single_rule(self):
        reasons = ['統合後のテストが不合格です', '4条件に不合格が残っています']
        gate = self.failing('run-cross-review', ['SLG-011'], {'cross_review_gate': reasons})
        self.assertEqual(self.problems(gate), [])
        silent = self.payload('run-cross-review', 'needs_work', failed={'cross_review_gate': reasons})
        self.assertProblem('SLG-011 は cross_review_gate の結果（fail あり）と合いません', self.problems(silent))

    def test_failed_ids_must_belong_to_the_script(self):
        unknown = self.failing('run-maintain-site', ['SLG-003'], {'check_invariants': ['INV-private', 'INV-unknown']})
        self.assertProblem('check_invariants の failed に対応する規則がありません: INV-unknown', self.problems(unknown))
        # run-cross-review の check_invariants は baseline を渡さないので INV-protected は fail にならない。
        protected = self.failing('run-cross-review', ['SLG-001'], {'check_invariants': ['INV-protected']})
        self.assertProblem('check_invariants の failed に対応する規則がありません: INV-protected', self.problems(protected))
        crossed = self.failing('run-maintain-site', ['SLG-005'], {'check_invariants': ['REP-actions']})
        self.assertProblem('check_invariants の failed に対応する規則がありません: REP-actions', self.problems(crossed))
        repeated = self.failing('run-maintain-site', ['SLG-003'], {'check_invariants': ['INV-private', 'INV-private']})
        self.assertProblem('check_invariants の failed に重複があります', self.problems(repeated))

    def test_exit_codes_bind_failed(self):
        empty_failed = self.payload(verdict='needs_work', exits={'check_report': 1})
        self.assertProblem('check_report は終了コード1なのに failed が空です', self.problems(empty_failed))
        stale_failed = self.payload()
        stale_failed['mechanical'][0]['failed'] = ['INV-protected']
        self.assertProblem('check_invariants は終了コード0なのに failed があります', self.problems(stale_failed))
        unreadable = self.payload(
            verdict='needs_work', exits={'check_invariants': 2},
            **{rule: {'status': 'skip', 'reason': '対象を読めない'} for rule in ('SLG-001', 'SLG-002', 'SLG-003')})
        self.assertEqual(self.problems(unreadable), [])
        unreadable['mechanical'][0]['failed'] = ['INV-private']
        self.assertProblem('check_invariants は終了コード2なのに failed があります', self.problems(unreadable))
        judged = self.payload(verdict='needs_work', exits={'check_invariants': 2})
        self.assertProblem('SLG-001 は check_invariants の結果（終了コード2）と合いません', self.problems(judged))
        boolean = self.payload()
        boolean['mechanical'][0]['exit_code'] = True
        self.assertProblem('check_invariants の exit_code が整数ではありません', self.problems(boolean))
        three = self.payload(verdict='needs_work')
        three['mechanical'][0]['exit_code'] = 3
        self.assertProblem('check_invariants の exit_code が 0・1・2 のどれでもありません', self.problems(three))
        texts = self.payload()
        texts['mechanical'][0]['failed'] = 'INV-private'
        self.assertProblem('check_invariants の failed が文字列の配列ではありません', self.problems(texts))

    def test_mechanical_scripts_and_args(self):
        missing_script = self.payload()
        missing_script['mechanical'] = missing_script['mechanical'][:1]
        self.assertProblem('必要な機械検査がありません: check_report', self.problems(missing_script))
        missing_arg = self.payload()
        missing_arg['mechanical'][0]['args'] = ['対象']
        self.assertProblem('check_invariants の引数に check、--baseline がありません', self.problems(missing_arg))
        bad_args = self.payload()
        bad_args['mechanical'][0]['args'] = 'check'
        self.assertProblem('check_invariants の args が文字列の配列ではありません', self.problems(bad_args))
        repeated = self.payload()
        repeated['mechanical'].append(dict(repeated['mechanical'][0]))
        self.assertProblem('check_invariants が重複しています', self.problems(repeated))
        foreign = self.payload()
        foreign['mechanical'].append({'script': 'cross_review_gate', 'args': ['gate'], 'exit_code': 0, 'failed': []})
        self.assertProblem('対象にない機械検査です: cross_review_gate', self.problems(foreign))
        foreign['mechanical'] = ['check_report']
        self.assertProblem('mechanical[0] がオブジェクトではありません', self.problems(foreign))

    def test_allowance_rule_needs_all_three_agents_in_pass_reason(self):
        """SLG-009 を黙って pass にしない。Codex・Claude・Grok と利用者の判断待ちを理由に書く。"""
        for word in ('Codex', 'Claude', 'Grok', '利用者の判断待ち'):
            silent = self.payload('run-cross-review', **{'SLG-009': {'reason': AI_REASON.replace(word, '担当')}})
            self.assertProblem(f'SLG-009 を pass にするには reason に {word} を書いてください', self.problems(silent))
        failed = self.payload('run-cross-review', 'needs_work', findings=[self.finding('SLG-009')],
                              **{'SLG-009': {'status': 'fail', 'reason': 'Claude が確認の記録なしに動いた'}})
        self.assertEqual(self.problems(failed), [])

    def test_findings_and_payload_shape(self):
        no_finding = self.payload(verdict='needs_work', **{'SLG-010': {'status': 'fail'}})
        self.assertProblem('SLG-010 は fail ですが findings がありません', self.problems(no_finding))
        wrong = self.payload(verdict='needs_work')
        self.assertProblem('verdict は pass が必要です', self.problems(wrong))
        self.assertIn('判定がオブジェクトではありません', ''.join(self.problems([])))
        shape = self.payload(verdict='done')
        shape['target'] = {'skill': 'other'}
        shape['summary'] = None
        shape['findings'] = 'none'
        problems = self.problems(shape)
        for text in ('target.skill が run-maintain-site か run-cross-review ではありません', 'target.run_dir がありません',
                     'summary が文字列ではありません', 'findings が配列ではありません',
                     'verdict が pass・needs_work・blocked のどれでもありません'):
            self.assertProblem(text, problems)
        bad = self.payload(verdict='needs_work', findings=[
            'SLG-001', {'rule_id': 'SLG-099', 'severity': 'none', 'return_to': 'nowhere', 'extra': 1}])
        problems = self.problems(bad)
        for text in ('findings[0] がオブジェクトではありません', 'findings[1] の項目が契約と一致しません',
                     'findings[1] の規則が未知です: SLG-099', 'findings[1] の severity が不正です',
                     'findings[1] の return_to が不正です', 'findings[1] の location がありません'):
            self.assertProblem(text, problems)
        self.assertIsNone(self.mod.expected_verdict({'rules': []}))

    def test_rubric_shape_is_checked(self):
        cases = [
            (lambda r: r.update(rules=[]), 'rubric.json に規則がありません'),
            (lambda r: r['rules'].__setitem__(0, 'SLG-001'), 'rubric.json の規則に id がありません'),
            (lambda r: r['rules'].append(dict(r['rules'][0])), 'rubric.json の SLG-001 が重複しています'),
            (lambda r: r['rules'][0].update(method='human'), 'rubric.json の SLG-001 の method が不正です'),
            (lambda r: r['rules'][0].update(targets='run-cross-review'), 'rubric.json の SLG-001 の targets が配列ではありません'),
            (lambda r: r['rules'][3].update(not_applicable_when={'value': None}),
             'rubric.json の SLG-004 の not_applicable_when に report_key と value が必要です'),
            (lambda r: r['rules'][8].update(pass_reason_mentions='Codex'),
             'rubric.json の SLG-009 の pass_reason_mentions が文字列の配列ではありません'),
            (lambda r: r['evaluation'].update(mechanical=[]), 'rubric.json の evaluation.mechanical がオブジェクトではありません'),
            (lambda r: r['evaluation']['mechanical'].__setitem__('run-cross-review', {}),
             'rubric.json の run-cross-review の機械検査が配列ではありません'),
            (lambda r: r['evaluation']['mechanical']['run-cross-review'].append('gate'),
             'rubric.json の run-cross-review の機械検査に script・args・rules が必要です'),
            (lambda r: r['evaluation']['mechanical']['run-cross-review'][1]['rules'].append('SLG-099'),
             'rubric.json の cross_review_gate の規則が未知です: SLG-099'),
            (lambda r: r['evaluation']['mechanical']['run-cross-review'][1]['rules'].append('SLG-009'),
             'rubric.json の cross_review_gate の SLG-009 は llm なので機械検査に結び付けられません'),
            (lambda r: r['evaluation']['mechanical']['run-cross-review'][1]['rules'].append('SLG-007'),
             'rubric.json の cross_review_gate の SLG-007 は run-cross-review を targets に持ちません'),
            (lambda r: r['evaluation']['mechanical']['run-cross-review'][1]['rules'].append('SLG-002'),
             'rubric.json の cross_review_gate は checks がないので規則を1件だけにしてください'),
            (lambda r: r['evaluation']['mechanical']['run-cross-review'][0]['checks'].update({'INV-x': 'SLG-001'}),
             'rubric.json の check_invariants の checks は検査IDから規則の配列への対応です'),
            (lambda r: r['evaluation']['mechanical']['run-cross-review'][0]['checks'].pop('INV-private'),
             'rubric.json の check_invariants の checks と rules が一致しません'),
            (lambda r: r['evaluation']['mechanical']['run-cross-review'].pop(0),
             'rubric.json の run-cross-review で機械検査のない machine の規則があります: SLG-001、SLG-002'),
        ]
        for change, text in cases:
            with self.subTest(text=text):
                broken = copy.deepcopy(self.rubric)
                change(broken)
                self.assertProblem(text, self.mod.validate(self.payload('run-cross-review'), broken))

    def test_cross_review_record_evaluation_uses_the_same_check(self):
        """T1 の record-evaluation は validate(result) を1引数で呼び、同じ問題で記録を拒否する。"""
        xr = load(CROSS_REVIEW, 'senpai_cross_review_for_verdict')
        self.assertEqual(Path(xr.verdict_checker.__file__).resolve(), SCRIPT.resolve())
        with TemporaryDirectory() as folder:
            root = Path(folder)
            run = root / 'knowledge/local/cross-review/20261219-000000'
            xr.write_json(run / 'verify/checks.json', {'patch_sha256': 'a' * 64, 'inputs': {'run.json': 'b' * 64}})
            target = {'skill': 'run-cross-review', 'run_dir': run.relative_to(root).as_posix()}
            result = self.payload('run-cross-review')
            result['target'] = target
            record = {'run_id': run.name, 'target': target, 'patch_sha256': 'a' * 64, 'inputs': {'run.json': 'b' * 64},
                      'checks_sha256': xr.sha256(run / 'verify/checks.json'), 'result': result}
            with patch.object(xr, 'gate', return_value={'ok': True, 'reasons': []}):
                xr.record_evaluation(root, run, record)
                saved = xr.read_json(run / 'verify/evaluation.json')
                # 記録時刻は record-evaluation が付ける監査用の欄。それ以外は渡した評価がそのまま残る。
                self.assertIsInstance(saved.pop('recorded'), str)
                self.assertEqual(saved, record)
                silent = copy.deepcopy(record)
                silent['result']['rules'][8]['reason'] = 'Codex の利用枠を確認'
                with self.assertRaises(SystemExit) as raised:
                    xr.record_evaluation(root, run, silent)
                self.assertIn('SLG-009 を pass にするには reason に Claude を書いてください', str(raised.exception))
                self.assertFalse((run / 'verify/evaluation.json').exists())

    def test_cli_exit_codes(self):
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            target = directory / 'verdict-check.json'
            report = directory / 'report.json'
            target.write_text(json.dumps(self.payload(), ensure_ascii=False), encoding='utf-8')
            with patch('sys.stdout', io.StringIO()) as out:
                self.assertEqual(self.mod.main([str(target)]), 0)
            self.assertEqual(out.getvalue(), 'ok\n')
            quiet = self.payload(**{rule: {'status': 'not_applicable'} for rule in ('SLG-004', 'SLG-012')})
            target.write_text(json.dumps(quiet, ensure_ascii=False), encoding='utf-8')
            report.write_text(json.dumps({'weekly': None}), encoding='utf-8')
            with patch('sys.stdout', io.StringIO()):
                self.assertEqual(self.mod.main([str(target), '--report', str(report)]), 0)
                self.assertEqual(self.mod.main([str(target), '--rubric', str(RUBRIC_PATH), '--report', str(report)]), 0)
            with patch('sys.stdout', io.StringIO()) as out:
                self.assertEqual(self.mod.main([str(target)]), 1)
            self.assertIn('報告が渡されていないので確かめられません', out.getvalue())
            target.write_text(json.dumps(self.payload(verdict='needs_work'), ensure_ascii=False), encoding='utf-8')
            with patch('sys.stdout', io.StringIO()):
                self.assertEqual(self.mod.main([str(target)]), 1)
            with patch('sys.stderr', io.StringIO()):
                self.assertEqual(self.mod.main([str(directory / 'missing-verdict.json')]), 2)
                self.assertEqual(self.mod.main([str(target), '--report', str(directory / 'missing-report.json')]), 2)
            target.write_text('{', encoding='utf-8')
            with patch('sys.stderr', io.StringIO()):
                self.assertEqual(self.mod.main([str(target)]), 2)


if __name__ == '__main__':
    unittest.main()
