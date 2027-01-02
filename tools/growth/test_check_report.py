"""運用報告の機械検査（plugins/senpai-lab-growth/scripts/check_report.py）の回帰テスト。"""

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / 'plugins/senpai-lab-growth/scripts/check_report.py'


def load():
    spec = importlib.util.spec_from_file_location('senpai_check_report', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cr = load()
RECORD = {'id': 'gap-ga4', 'title': 'GA4 の欠測を埋める', 'priority': 99, 'evidence': ['未取得 2026-12-12'],
          'metric': '取得日数', 'automation': 'auto'}
SECOND = {'id': 'fix-title', 'title': '題名を見直す', 'priority': 80, 'evidence': ['表示 120 回'], 'metric': 'CTR',
          'automation': 'semi'}


def walk(schema):
    yield schema
    for key in ('items', 'additionalProperties'):
        if isinstance(schema.get(key), dict):
            yield from walk(schema[key])
    for sub in schema.get('properties', {}).values():
        yield from walk(sub)


class CheckReportTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / 'site/src/data').mkdir(parents=True)
        (self.root / 'site/src/data/site.json').write_text('{}', encoding='utf-8')
        self.insights = self.root / 'knowledge/local/insights'
        self.insights.mkdir(parents=True)
        (self.insights / '2026-12-01.json').write_text(json.dumps({'recommendations': []}), encoding='utf-8')
        (self.insights / '2026-12-15.json').write_text(json.dumps({'recommendations': [RECORD, SECOND]}), encoding='utf-8')
        (self.insights / '2026-12-15.md').write_text('# 次の施策', encoding='utf-8')

    def report(self, **changes):
        action = {'id': 'gap-ga4', 'title': 'GA4 の欠測を埋める', 'priority': 99, 'evidence': ['未取得 2026-12-12'],
                  'source': 'knowledge/local/insights/2026-12-15.json', 'metric': '取得日数', 'owner': 'scheduled-job'}
        value = {'summary': 'GA4 が7日欠測。', 'commands': [{'command': 'status', 'exit_code': 0, 'writes': []}],
                 'observed': [{'metric': 'GA4 取得日数', 'value': '0/7日', 'period': '12/09〜12/15',
                               'source': 'knowledge/local/insights/2026-12-15.md'}],
                 'ai_views': [], 'next_actions': [action], 'blocked': [], 'weekly': None}
        value.update(changes)
        return value

    def statuses(self, report):
        return {item['id']: item['status'] for item in cr.check(self.root, report)['checks']}

    def test_report_copied_from_latest_record_passes(self):
        outcome = cr.check(self.root, self.report())
        self.assertTrue(outcome['ok'], outcome)
        self.assertIn('2026-12-15.json', outcome['checks'][1]['detail'])

    def test_shape_rejects_missing_extra_and_scheduled_commands(self):
        report = self.report(commands=[{'command': 'collect', 'exit_code': 0, 'writes': []}, 'broken'], extra=1)
        del report['blocked']
        detail = cr.check(self.root, report)['checks'][0]['detail']
        self.assertIn('blocked がありません', detail)
        self.assertIn('extra はスキーマにない項目です', detail)
        self.assertIn("'collect'", detail)
        self.assertEqual(cr.check(self.root, ['not', 'object'])['checks'][0]['status'], 'fail')
        # 定期ジョブだけが行う処理は、スキーマの列挙値にも入っていない。
        commands = cr.SCHEMA['properties']['commands']['items']['properties']['command']['enum']
        self.assertNotIn('collect', commands)
        self.assertNotIn('weekly', commands)

    def test_shape_checks_nested_items_types_and_counts(self):
        observed = [{'metric': 'm', 'value': 1, 'period': 'p', 'source': 'knowledge/local/insights/2026-12-15.md',
                     'guess': '推測'}]
        weekly = {'week': '2026-12-14', 'essence': '一つの主張', 'primary_sources': [], 'verdict': 'done', 'issues': []}
        commands = [{'command': 'status', 'exit_code': True, 'writes': []}]
        report = self.report(observed=observed, weekly=weekly, commands=commands,
                             next_actions=[self.report()['next_actions'][0]] * 6)
        detail = cr.check(self.root, report)['checks'][0]['detail']
        for expected in ('observed[0].value の型が string ではありません', 'observed[0].guess はスキーマにない項目です',
                         "weekly.verdict の 'done' は列挙値にありません", 'commands[0].exit_code の型が integer ではありません',
                         'next_actions が 6 件あります（最大 5 件）'):
            self.assertIn(expected, detail)
        self.assertIn('報告 の型が object ではありません', cr.check_shape([])['detail'])

    def test_schema_uses_only_keywords_the_check_understands(self):
        used = {key for node in walk(cr.SCHEMA) for key in node}
        self.assertLessEqual(used, cr.SUPPORTED)
        types = {kind for node in walk(cr.SCHEMA) for kind in ([node['type']] if isinstance(node.get('type'), str)
                                                                  else node.get('type', []))}
        self.assertLessEqual(types, set(cr.TYPES))

    def test_actions_must_match_the_record_word_for_word(self):
        base = self.report()['next_actions'][0]
        cases = {
            'id': ({**base, 'id': 'invented'}, '最新の記録にない施策'),
            'priority': ({**base, 'priority': 1}, 'priority が記録と違います'),
            'evidence': ({**base, 'evidence': ['導入企業で売上2倍']}, 'evidence が記録と違います'),
            'source': ({**base, 'source': 'knowledge/local/insights/2026-12-01.json'}, 'source が最新の記録'),
            'title': ({**base, 'title': 'GA4 の欠測を埋めて売上を伸ばす'}, 'title が記録と違います'),
            'metric': ({**base, 'metric': '売上'}, 'metric が記録と違います'),
            'owner': ({**base, 'owner': 'user'}, 'owner は記録の automation auto から scheduled-job です'),
        }
        for name, (action, expected) in cases.items():
            with self.subTest(name):
                check = cr.check(self.root, self.report(next_actions=[action]))['checks'][1]
                self.assertEqual(check['status'], 'fail')
                self.assertIn(expected, check['detail'])
        # 記録に施策があるのに空で報告すると、次にやることがないと読み違えるので通さない。
        empty = cr.check(self.root, self.report(next_actions=[]))['checks'][1]
        self.assertEqual(empty['status'], 'fail')
        self.assertIn('施策が 2 件あるのに next_actions が空です', empty['detail'])
        (self.insights / '2026-12-15.json').write_text(json.dumps({'recommendations': []}), encoding='utf-8')
        self.assertEqual(self.statuses(self.report(next_actions=[]))['REP-actions'], 'pass')

    def test_actions_follow_record_order_and_owner_mapping(self):
        first = self.report()['next_actions'][0]
        second = {**first, **{key: SECOND[key] for key in ('id', 'title', 'priority', 'evidence', 'metric')},
                  'owner': 'user'}
        self.assertEqual(self.statuses(self.report(next_actions=[first, second]))['REP-actions'], 'pass')
        for actions in ([second], [second, first]):
            with self.subTest([item['id'] for item in actions]):
                detail = cr.check(self.root, self.report(next_actions=actions))['checks'][1]['detail']
                self.assertIn('記録の上位から順に写してください', detail)
        (self.insights / '2026-12-15.json').write_text(json.dumps({'recommendations': [{**RECORD, 'automation': None}]}),
                                                       encoding='utf-8')
        detail = cr.check(self.root, self.report())['checks'][1]['detail']
        self.assertIn('automation None から担当を決められません', detail)

    def test_actions_without_a_readable_record_fail(self):
        for name in ('2026-12-01.json', '2026-12-15.json'):
            (self.insights / name).unlink()
        self.assertIn('記録（knowledge/local/insights/）がない', cr.check(self.root, self.report())['checks'][1]['detail'])
        (self.insights / '2026-12-20.json').write_text('{"version": 1}', encoding='utf-8')
        self.assertIn('読み取れません', cr.check(self.root, self.report())['checks'][1]['detail'])

    def test_sources_must_exist_inside_the_repository(self):
        observed = [{'metric': 'm', 'value': 'v', 'period': 'p', 'source': name}
                    for name in ('knowledge/local/none.json', '../outside.json', '', None)]
        check = cr.check(self.root, self.report(observed=observed))['checks'][2]
        self.assertEqual(check['status'], 'fail')
        for name in ("'knowledge/local/none.json'", "'../outside.json'", "''", 'None'):
            self.assertIn(name, check['detail'])
        self.assertIn('2件すべて実在', cr.check(self.root, self.report())['checks'][2]['detail'])

    def test_sources_in_linked_records_are_accepted_but_not_outside(self):
        shared = TemporaryDirectory()
        self.addCleanup(shared.cleanup)
        place = Path(shared.name).resolve()
        (place / 'outside.json').write_text('{}', encoding='utf-8')
        local = self.root / 'knowledge/local'
        local.rename(place / 'local')
        local.symlink_to(place / 'local')
        self.assertIn('2件すべて実在', cr.check(self.root, self.report())['checks'][2]['detail'])
        for name in ('knowledge/local/none.json', 'knowledge/local/../outside.json', str(place / 'outside.json')):
            observed = [{'metric': 'm', 'value': 'v', 'period': 'p', 'source': name}]
            check = cr.check(self.root, self.report(observed=observed))['checks'][2]
            self.assertEqual((check['status'], repr(name) in check['detail']), ('fail', True), name)

    def test_main_prints_json_and_exit_code(self):
        path = self.root / 'report.json'
        path.write_text(json.dumps(self.report(), ensure_ascii=False), encoding='utf-8')
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cr.main(['--repo-root', str(self.root), str(path)]), 0)
        self.assertTrue(json.loads(out.getvalue())['ok'])
        path.write_text(json.dumps(self.report(next_actions=[{'id': 'invented'}])), encoding='utf-8')
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cr.main(['--repo-root', str(self.root), str(path)]), 1)

    def test_main_rejects_wrong_root_and_unreadable_report(self):
        path = self.root / 'report.json'
        path.write_text('{broken', encoding='utf-8')
        for argv in (['--repo-root', str(self.root / 'site'), str(path)], ['--repo-root', str(self.root), str(path)]):
            with self.subTest(argv[1]), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
                cr.main(argv)
            self.assertEqual(raised.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
