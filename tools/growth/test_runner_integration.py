"""プラグイン入口 scripts/run.py（collect・weekly・status）と release の主要分岐の回帰テスト。

外部ネットワーク・認証・課金・AI呼出・git/gh・launchctl・実ユーザーデータ（~/.senpai-lab）は
すべて一時ディレクトリと mock に置き換える。subprocess.Popen を例外化し、mock漏れを検出する。
"""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
from datetime import date, datetime
import gc
import importlib.util
import io
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import types
import unittest
from unittest.mock import MagicMock, patch

GROWTH = Path(__file__).resolve().parent
REPO = GROWTH.parents[1]
if str(GROWTH) not in sys.path:
    sys.path.insert(0, str(GROWTH))

import insights  # noqa: E402
import knowledge  # noqa: E402
import monitor_common  # noqa: E402
import release as release_mod  # noqa: E402

RUN_PY = REPO / 'plugins/senpai-lab-growth/scripts/run.py'
SKILL = REPO / 'plugins/senpai-lab-growth/skills/run-maintain-site/SKILL.md'
ORIGIN = 'https://senpai-lab.com'
JST = monitor_common.JST
FIXED_NOW = datetime(2026, 12, 19, 10, 0, tzinfo=JST)  # LA 12-18 → search_end 12-15


def load_run():
    spec = importlib.util.spec_from_file_location('senpai_plugin_run', RUN_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FixedDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return FIXED_NOW.astimezone(tz) if tz else FIXED_NOW.replace(tzinfo=None)


def forbid_process(*args, **kwargs):
    raise AssertionError(f'mockされていない外部プロセス起動: {args!r}')


ORIGINAL_POPEN = subprocess.Popen


class Sandbox(unittest.TestCase):
    """一時ルート・一時PRIVATE・一時HISTORYを用意し、外部プロセスを禁止する。"""

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = Path(self.stack.enter_context(TemporaryDirectory())).resolve()
        self.root = tmp / 'repo'
        (self.root / 'site/src/data').mkdir(parents=True)
        (self.root / 'site/src/data/site.json').write_text('{}')
        shutil.copytree(REPO / 'knowledge/monitoring', self.root / 'knowledge/monitoring')
        self.private = tmp / 'private'
        self.private.mkdir()
        self.history = self.root / 'knowledge/local'  # 本番同様 repo-root 配下
        self.stack.enter_context(patch.object(monitor_common, 'PRIVATE', self.private))
        self.stack.enter_context(patch.object(knowledge, 'HISTORY', self.history))
        self.stack.enter_context(patch.object(release_mod, 'HISTORY', self.history))
        self.stack.enter_context(patch.object(release_mod, 'ROOT', self.root))
        self.stack.enter_context(patch('subprocess.Popen', side_effect=forbid_process))
        # 集計の診断は必ずモックし、テストから外部 API に接続させない。
        self.stack.enter_context(patch('measurements.diagnose', return_value={'checks': {}}))
        # 配線の検証に優先度の式は関係しないため、影響度だけで並べる。
        self.stack.enter_context(patch.object(insights, 'score', side_effect=lambda item: item['impact'] * 100))
        self.stack.enter_context(patch.object(sys, 'path', list(sys.path)))
        self.stack.enter_context(patch.object(sys, 'argv', ['run.py']))
        self.run_mod = load_run()
        self.stack.enter_context(patch.object(self.run_mod, 'datetime', FixedDatetime))
        self.revision = self.stack.enter_context(patch.object(self.run_mod, 'revision', return_value='v1'))

    def config(self, **settings):
        (self.private / 'analytics.json').write_text(json.dumps(settings))

    def main(self, *argv):
        out = io.StringIO()
        with patch.object(sys, 'argv', ['run.py', '--repo-root', str(self.root), *argv]), redirect_stdout(out):
            code = self.run_mod.main()
        return code, out.getvalue()

    def read(self, relative):
        return json.loads((self.history / relative).read_text())


class SearchCommandTest(Sandbox):
    """毎日の確認と集計は、同じ共通ロックを待って続きから進み、動いた版を回に残す。"""

    def setUp(self):
        super().setUp()
        self.cycle = self.stack.enter_context(patch('search_cycle.run_cycle', return_value=0))
        self.call = self.stack.enter_context(patch('subprocess.call', return_value=0))

    def scheduler(self, slot='07'):
        return self.read(f'search-cycle/2026-12-19/rounds/{slot}/scheduler.json')

    def while_busy(self, *argv):
        """ほかの処理が使っている間に始め、1回待つと空く。"""
        handle = self.run_mod.acquire(self.private)
        self.addCleanup(handle.close)
        clock = types.SimpleNamespace(time=lambda: 0, sleep=lambda seconds: handle.close())
        with patch.object(self.run_mod, 'time', clock):
            return self.main(*argv)[0]

    def test_review_waits_for_a_running_collection_and_then_continues(self):
        self.assertEqual(self.while_busy('search-improve', '--slot', '7'), 0)
        self.cycle.assert_called_once()
        self.assertEqual([(row['command'], row['revision']) for row in self.scheduler()['revisions']], [('search-improve', 'v1')])

    def test_busy_shared_lock_is_reported_without_running(self):
        handle = self.run_mod.acquire(self.private)
        self.addCleanup(handle.close)
        with patch('operating_schedule.lock_wait_seconds', return_value=0):
            for argv in (('search-improve', '--slot', '7'), ('collect',)):
                self.assertEqual(self.main(*argv)[0], 75)
        self.cycle.assert_not_called()

    def test_version_change_during_the_wait_restarts_with_the_new_program(self):
        for argv in (('search-improve', '--slot', '7'), ('collect',)):
            held = []
            def restarted(command, cwd):
                # 新しい処理が共通ロックを取れるよう、放してから起動する。
                self.run_mod.acquire(self.private).close()
                held.append(command)
                return 4
            self.revision.side_effect = ['v1', 'v2']
            self.call.side_effect = restarted
            with self.subTest(argv=argv):
                self.assertEqual(self.main(*argv)[0], 4)
                self.assertEqual(held[0][1:], [str(RUN_PY), '--repo-root', str(self.root), *argv])
        self.cycle.assert_not_called()
        self.assertFalse((self.history / 'search-cycle').exists())

    def test_attempt_count_of_the_scheduler_is_kept(self):
        folder = self.history / 'search-cycle/2026-12-19/rounds/07'
        folder.mkdir(parents=True)
        (folder / 'scheduler.json').write_text('{"count": 2}')
        self.main('search-improve', '--slot', '7')
        self.assertEqual((self.scheduler()['count'], len(self.scheduler()['revisions'])), (2, 1))

    def test_slot_must_be_one_of_the_scheduled_rounds(self):
        for argv in (('search-improve', '--slot', '21'), ('search-improve',)):
            with self.subTest(argv=argv), patch('sys.stderr'), self.assertRaises(SystemExit):
                self.main(*argv)
        self.cycle.assert_not_called()

    def test_revision_is_the_commit_of_the_copy(self):
        result = types.SimpleNamespace(stdout='abc\n')
        with patch('subprocess.run', return_value=result) as git:
            self.assertEqual(load_run().revision(self.root), 'abc')
            self.assertEqual(git.call_args.kwargs['cwd'], self.root)
            result.stdout = ''
            self.assertIsNone(load_run().revision(self.root))


class SkillResolutionTest(unittest.TestCase):
    def test_skill_points_to_existing_runner_and_subcommands(self):
        manifest = json.loads((REPO / 'plugins/senpai-lab-growth/.claude-plugin/plugin.json').read_text())
        self.assertEqual(manifest['skills'], './skills/')
        text = SKILL.read_text()
        self.assertIn('name: run-maintain-site', text)
        self.assertTrue(RUN_PY.is_file())
        source = RUN_PY.read_text()
        for word in ("'collect'", "'weekly'", "'status'", "'--vault'", "'--prepare-only'", "'--repo-root'"):
            self.assertIn(word, source)
        for word in ('collect', 'weekly --prepare-only --vault', 'status', '--repo-root'):
            self.assertIn(word, text)


class StageRuleTest(unittest.TestCase):
    """段階の結果の決め方。欠損・未知・未完了を成功にしない。"""

    def setUp(self):
        self.run_mod = load_run()

    def test_child_records_map_to_stage_results_without_default_success(self):
        rule = self.run_mod.stage_from_record
        self.assertEqual(rule({'status': 'updated', 'detail': '更新'}, '記事'), ('ok', '更新'))
        self.assertEqual(rule({'status': 'skipped', 'detail': '対象なし'}, '記事'), ('not_applicable', '対象なし'))
        self.assertEqual(rule({'status': 'pending', 'detail': '待ち'}, '記事'), ('incomplete', '待ち'))
        self.assertEqual(rule({'status': 'pending', 'detail': '待ち'}, '記事', pending='prepared'), ('prepared', '待ち'))
        # 本人の回答待ちは故障と区別し、取得漏れの保留や準備中は従来どおりに扱う。
        self.assertEqual(rule({'status': 'pending', 'detail': '待ち'}, '記事', owner_wait=True), ('awaiting_owner', '待ち'))
        self.assertEqual(rule({'status': 'pending', 'detail': '待ち', 'interview_id': 'a1'}, '記事')[0], 'incomplete')
        self.assertEqual(rule({'status': 'pending', 'detail': '待ち'}, '記事', pending='prepared', owner_wait=True)[0], 'prepared')
        self.assertEqual(rule({'status': 'failed'}, '記事', owner_wait=True)[0], 'failed')
        self.assertEqual(rule({'status': 'rejected'}, '記事')[0], 'failed')
        self.assertEqual(rule({'status': 'failed', 'detail': '失敗'}, '記事'), ('failed', '失敗'))
        self.assertEqual(rule(None, '記事'), ('incomplete', '記事の状態記録がありません'))
        self.assertEqual(rule({'detail': '状態なし'}, '改善'), ('failed', '改善の状態が不明です（None）'))
        self.assertEqual(rule({'status': 'done'}, '改善'), ('failed', "改善の状態が不明です（'done'）"))
        self.assertEqual(rule({'status': ['updated']}, '改善')[0], 'failed')

    def test_outcome_needs_every_required_stage_done(self):
        outcome = self.run_mod.outcome
        required = ('a', 'b')
        self.assertEqual(outcome({'a': {'status': 'ok'}, 'b': {'status': 'prepared'}}, required), 0)
        self.assertEqual(outcome({'a': {'status': 'ok'}, 'b': {'status': 'not_applicable'}}, required), 0)
        self.assertEqual(outcome({'a': {'status': 'ok'}}, required), 1)
        self.assertEqual(outcome({'a': {'status': 'ok'}, 'b': {'status': 'incomplete'}}, required), 1)
        self.assertEqual(outcome({'a': {'status': 'ok'}, 'b': {'status': 'failed'}}, required), 1)
        self.assertEqual(outcome({'a': {'status': 'ok'}, 'b': {'status': 'awaiting_owner'}}, required), 0)
        self.assertEqual(outcome({'a': {'status': 'failed'}, 'b': {'status': 'awaiting_owner'}}, required), 1)
        self.assertEqual(outcome({'a': {'status': 'ok'}, 'b': {'status': 'awaiting_review'}}, required), 1)
        self.assertEqual(outcome({'article': {'status': 'awaiting_review'}, 'db': {'status': 'failed'}}), 1)
        self.assertEqual(outcome({'article': {'status': 'awaiting_review'}}, primary=75), 75)
        # 終了コードは正常でも完了ではないので、次回にやり直す。
        self.assertTrue(self.run_mod.planner({'b': {'status': 'awaiting_owner'}}, {'b': ()}, True)('b'))
        self.assertEqual(outcome({'a': {'status': 'ok'}, 'b': {'status': '成功'}}, required), 1)
        self.assertEqual(outcome({'a': {'status': 'ok'}, 'b': {}}, required), 1)
        self.assertEqual(outcome({'a': {'status': 'ok'}, 'b': {'status': 'ok'}}, required, 3), 3)

    def test_planner_keeps_done_stages_and_reruns_failed_and_dependents(self):
        deps = {'a': (), 'b': (), 'c': ('b',), 'd': ('a',)}
        previous = {'a': {'status': 'ok'}, 'b': {'status': 'failed'}, 'c': {'status': 'ok'}, 'd': {'status': 'prepared'}}
        should = self.run_mod.planner(previous, deps, False)
        self.assertEqual({name: should(name) for name in deps}, {'a': False, 'b': True, 'c': True, 'd': False})
        should = self.run_mod.planner(previous, deps, True)
        self.assertTrue(should('d'))
        should = self.run_mod.planner(previous, deps, False, {'a'})
        self.assertEqual({name: should(name) for name in deps}, {'a': True, 'b': True, 'c': True, 'd': True})

    def test_db_stage_fails_on_unreadable_units_and_lines_and_keeps_retry_targets(self):
        db_stage = self.run_mod.db_stage
        self.assertEqual(db_stage(None)[0], 'failed')
        self.assertEqual(db_stage({'imported': 2, 'unchanged': 1, 'skipped': [], 'partial': []}), ('ok', '取り込み 2件', {}))
        status, detail, extra = db_stage({'imported': 0, 'unchanged': 0, 'skipped': ['aio/2026-12-01/status.json'],
                                          'partial': [{'label': 'monitoring/history.jsonl', 'lines': [2, 5]}]})
        self.assertEqual(status, 'failed')
        self.assertIn('読めない記録 1件', detail)
        self.assertIn('読めない行 2件', detail)
        self.assertEqual(extra, {'retry': ['aio/2026-12-01/status.json', 'monitoring/history.jsonl']})


class EntryPointTest(Sandbox):
    def test_measurement_refresh_reuses_collection_and_records_diagnostics(self):
        self.config(ga_property='123', search_property='sc-domain:senpai-lab.com')
        observation = {'status': 'warning', 'detail': '登録待ち', 'indexed_count': 1, 'judged_count': 2, 'total': 2,
                       'sitemap_registered': True, 'public_checks': [{'status': 'ok'}]}
        diagnosis = {'origin': ORIGIN, 'checked_at': FIXED_NOW.isoformat(), 'checks': {'ga_stream_match': {'status': 'ok', 'value': True}}}
        with patch('subprocess.call', return_value=0), patch('search_visibility.capture', return_value=observation), \
                patch('measurements.diagnose', return_value=diagnosis), patch('admin_analytics.sync', return_value=True) as sync:
            code, output = self.main('measurement-refresh')
            self.assertEqual(code, 0)
            self.assertIn('GA4ストリーム照合', output)
            sync.assert_not_called()
            self.assertEqual(self.main('measurement-refresh', '--sync')[0], 0)
            sync.assert_called_once()
        record = self.read('measurement-checks/2026-12-19T100000.json')
        self.assertEqual(record['visibility']['indexed_count'], 1)
        self.assertIn('backfill', record)

    def test_measurement_refresh_reports_failure_and_never_sends_mail(self):
        self.config(ga_property='123')
        with patch('subprocess.call', return_value=1) as call, patch('measurements.diagnose', side_effect=OSError), \
                patch('analytics_mail.notify') as notify, patch('admin_analytics.sync', return_value=False):
            self.assertEqual(self.main('measurement-refresh', '--sync')[0], 1)
            notify.assert_not_called()
            # 当日分が失敗しても、過去の欠損日の補完を試した記録を残す。
            self.assertEqual(call.call_count, 3)
            self.assertEqual(len(self.read('measurement-checks/2026-12-19T100000.json')['backfill']), 2)
        with patch.object(self.run_mod, 'acquire', side_effect=BlockingIOError):
            self.assertEqual(self.main('measurement-refresh')[0], 75)

    def test_search_visibility_command_uses_read_only_capture(self):
        self.config(search_property='sc-domain:senpai-lab.com', credentials_file='/fixture/private.json')
        with patch('search_visibility.capture', return_value={'status':'ok','detail':'全件登録'}) as capture:
            code, output = self.main('search-visibility', '--force')
            self.assertEqual(code, 0)
            self.assertIn('全件登録', output)
            capture.assert_called_once_with(self.history, ORIGIN, 'sc-domain:senpai-lab.com', FIXED_NOW,
                                            force=True, credentials_file='/fixture/private.json')
        with patch('search_visibility.capture', return_value={'status':'warning','detail':'未登録'}):
            self.assertEqual(self.main('search-visibility')[0], 1)
        with patch('search_visibility.capture', side_effect=OSError):
            code, output = self.main('search-visibility')
            self.assertEqual(code, 1)
            self.assertIn('過去の記録を保持', output)

    def test_rejects_non_repository_root(self):
        (self.root / 'site/src/data/site.json').unlink()
        with redirect_stdout(io.StringIO()), patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit) as exit_:
            self.main('status')
        self.assertEqual(exit_.exception.code, 2)

    def test_status_without_config_or_history(self):
        code, out = self.main('status')
        self.assertEqual(code, 0)
        self.assertIn('GA4: 未設定', out)
        self.assertIn('Search Console: 未設定', out)
        self.assertEqual(out.count('初回実行待ち'), 4)

    def test_status_reports_latest_records(self):
        self.config(ga_property='properties/1', search_property='sc-domain:senpai-lab.com')
        knowledge.save(self.history / 'collection/2026-12-17.json', {'detail': '古い'})
        knowledge.save(self.history / 'collection/2026-12-18.json', {'detail': '集計・期間比較完了'})
        code, out = self.main('status')
        self.assertEqual(code, 0)
        self.assertIn('GA4: 設定済み', out)
        self.assertIn('Search Console: 設定済み', out)
        self.assertIn('集計・期間比較完了', out)
        self.assertNotIn('古い', out)


class CollectTest(Sandbox):
    def setUp(self):
        super().setUp()
        # 同期先がある通常の運用。通信だけを差し替え、設定と台帳は実際に読む。
        for name in ('tools/aio', 'site/src/data'):
            shutil.copytree(REPO / name, self.root / name, dirs_exist_ok=True, ignore=shutil.ignore_patterns('*.py', '*.md', 'site.json', '__pycache__'))
        token, destination = self.private / 'token', self.private / 'admin-analytics.json'
        token.write_text('test-value')
        destination.write_text(json.dumps({'origin': ORIGIN, 'account_id': 'a' * 32, 'namespace_id': 'b' * 32, 'token_file': str(token)}))
        for file in (token, destination):
            file.chmod(0o600)
        self.network = self.stack.enter_context(patch('admin_analytics.urlopen'))
        self.network.return_value.__enter__.return_value.read.side_effect = lambda *args: b'{"success": true}'

    def test_collect_records_diagnosis_before_insights_and_only_once(self):
        from measurements import diagnosis_configuration
        settings = {'origin': ORIGIN, 'ga_property': '123'}
        self.config(**settings)
        diagnosis = {'origin': ORIGIN, 'checked_at': FIXED_NOW.isoformat(),
                     'configuration': diagnosis_configuration(settings), 'checks': {
                         name: {'status': 'ok', 'value': value} for name, value in (
                             ('ga_stream_match', True), ('public_measurement_match', True),
                             ('click_dimension_registered', True), ('recent_visits', []), ('property_realtime_events', []))}}
        with patch('subprocess.call', return_value=0), patch('measurements.diagnose', return_value=diagnosis) as check:
            self.assertEqual(self.main('collect')[0], 0)
            self.assertEqual(self.main('collect')[0], 0)
        self.assertEqual(check.call_count, 1)
        self.assertEqual(self.read('measurement-checks/2026-12-19T100000.json'), diagnosis)
        result = self.read('insights/2026-12-15.json')
        self.assertNotIn('measurement-diagnosis', [row['id'] for row in result['recommendations']])

    def test_diagnosis_failure_is_recorded_without_marking_collection_failed(self):
        self.config(origin=ORIGIN, ga_property='123')
        with patch('subprocess.call', return_value=0), patch('measurements.diagnose', side_effect=OSError('secret credential')):
            self.assertEqual(self.main('collect')[0], 0)
        diagnosis = self.read('measurement-checks/2026-12-19T100000.json')
        self.assertEqual(diagnosis['error'], 'OSError')
        self.assertNotIn('secret credential', json.dumps(diagnosis))
        self.assertEqual(self.read('collection/2026-12-19.json')['exit_code'], 0)
        result = self.read('insights/2026-12-15.json')
        self.assertIn('measurement-diagnosis', [row['id'] for row in result['recommendations']])

    def test_daily_collection_refreshes_visibility_before_insights(self):
        search_module = self.root/'tools/growth/search_visibility.py'
        search_module.parent.mkdir(parents=True)
        search_module.touch()
        self.config(search_property='sc-domain:senpai-lab.com')
        def capture(*args, **kwargs):
            knowledge.save(self.history/'search-visibility/2026-12-19.json', {
                'date':'2026-12-19','origin':ORIGIN,'status':'warning','detail':'未登録',
                'checks':[{'verdict':'NEUTRAL'}],'total':1,'sitemap_registered':False})
            return {'status':'warning','detail':'未登録'}
        with patch('subprocess.call', return_value=0), patch('search_visibility.capture', side_effect=capture) as check:
            code, _ = self.main('collect')
        self.assertEqual(code, 0)
        self.assertEqual(check.call_count, 1)
        result = self.read('insights/2026-12-15.json')
        self.assertEqual(result['aio']['visibility']['index']['indexed_count'], 0)
        self.assertIn('search-availability', [row['id'] for row in result['recommendations']])

    def test_unconfigured_runs_daily_once_and_records_waiting(self):
        with patch('subprocess.call', return_value=0) as call:
            code, _ = self.main('collect')
        self.assertEqual(code, 0)
        self.assertEqual(call.call_count, 1)
        self.assertIn('--skip-unconfigured', call.call_args.args[0])
        record = self.read('collection/2026-12-19.json')
        self.assertEqual(record['configured'], [])
        self.assertEqual(record['detail'], '計測プロパティ未設定・実データ取得待ち')
        self.assertTrue((self.history / 'analysis/2026-12-15.json').is_file())

    def test_configured_backfills_three_missing_days(self):
        self.config(ga_property='p', search_property='s', measurement_id='G-X', ci_measurement='公開CIの測定ID一致')
        with patch('subprocess.call', return_value=0) as call:
            code, _ = self.main('collect')
        self.assertEqual(code, 0)
        dates = [c.args[0][c.args[0].index('--date') + 1] for c in call.call_args_list[1:]]
        self.assertEqual(dates, ['2026-12-17', '2026-12-16', '2026-12-15'])
        record = self.read('collection/2026-12-19.json')
        self.assertEqual(record['configured'], ['GA4', 'Search Console'])
        self.assertEqual(record['detail'], '集計・期間比較完了')

    def test_daily_failure_still_recovers_past_days_and_keeps_the_failure(self):
        self.config(ga_property='p')
        for results, count in (([1, 1, 1], 3), ([1, 0, 0, 0], 4)):
            with self.subTest(results), patch('subprocess.call', side_effect=results) as call:
                code, _ = self.main('collect')
                self.assertEqual(code, 1)
                self.assertEqual(call.call_count, count)
                record = self.read('collection/2026-12-19.json')
                self.assertEqual(record['exit_code'], 1)
                self.assertEqual(record['detail'], '取得失敗・既存記録を保持')

    def test_backfill_continues_after_one_failure(self):
        self.config(ga_property='p')
        with patch('subprocess.call', side_effect=[0, 0, 3, 0, 0]) as call:
            code, _ = self.main('collect')
        self.assertEqual(code, 3)
        self.assertEqual(call.call_count, 5)

    def test_unmatched_properties_run_connect_then_reload_config(self):
        self.config(output_dir='/vault/analytics')

        def fake_call(cmd, cwd):
            if cmd[1].endswith('connect.py'):
                self.config(output_dir='/vault/analytics', ga_property='p', search_property='s')
            return 0

        with patch('subprocess.call', side_effect=fake_call) as call:
            code, _ = self.main('collect')
        self.assertEqual(code, 0)
        first = call.call_args_list[0].args[0]
        self.assertTrue(first[1].endswith('tools/analytics/connect.py'))
        self.assertIn('--configure-ci', first)
        self.assertEqual(self.read('collection/2026-12-19.json')['configured'], ['GA4', 'Search Console'])

    def test_measurement_sync_updates_private_config_only(self):
        self.config(measurement_id='G-ABC', ga_property='p', search_property='s')
        fake_connect = types.ModuleType('connect')
        fake_connect.sync_measurement = MagicMock(return_value='公開CIの測定ID一致')
        with patch.dict(sys.modules, {'connect': fake_connect}), patch('subprocess.call', return_value=0):
            self.main('collect')
        fake_connect.sync_measurement.assert_called_once_with(ORIGIN, 'G-ABC')
        saved = json.loads((self.private / 'analytics.json').read_text())
        self.assertEqual(saved['ci_measurement'], '公開CIの測定ID一致')

    def test_admin_sync_failure_is_reported_without_losing_analysis(self):
        self.config(ga_property='p')
        with patch('subprocess.call', return_value=0), patch('admin_analytics.sync', return_value=False) as sync:
            code, _ = self.main('collect')
        self.assertEqual(code, 1)
        self.assertEqual(sync.call_args.args[0], self.private / 'admin-analytics.json')
        record = self.read('collection/2026-12-19.json')
        self.assertEqual(record['admin_sync'], '失敗')
        self.assertEqual(record['detail'], '集計は記録済み・管理者画面への同期失敗')
        self.assertEqual(record['exit_code'], 0)
        self.assertTrue((self.history / 'analysis/2026-12-15.json').is_file())

    def test_collect_sends_ranked_actions_and_trend_to_admin(self):
        self.config(ga_property='p')
        with patch('subprocess.call', return_value=0), patch('admin_analytics.sync', return_value=True) as sync:
            code, _ = self.main('collect')
        self.assertEqual(code, 0)
        sent = sync.call_args.args[7]
        self.assertEqual(sent['recommendations'][0]['id'], 'connect-overall')
        self.assertEqual(sent['trend']['ga_end'], '2026-12-18')
        self.assertEqual(sent['trend']['search_end'], '2026-12-15')
        self.assertEqual(self.read('collection/2026-12-19.json')['insights'], len(sent['recommendations']))
        self.assertTrue((self.history / 'insights/2026-12-15.md').is_file())
        code, out = self.main('status')
        self.assertIn('次の施策 [90] Search Consoleを接続する', out)

    def test_insight_failure_never_overwrites_the_admin_screen(self):
        (self.private / 'admin-analytics.json').write_text('{}')
        with patch('subprocess.call', return_value=0), patch('admin_analytics.urlopen') as opened, \
                patch.object(insights, 'build', side_effect=ValueError('broken')):
            code, out = self.main('collect')
        self.assertEqual(code, 1)
        opened.assert_not_called()
        self.assertIn('次の施策の統合に失敗しました', out)
        record = self.read('collection/2026-12-19.json')
        self.assertEqual((record['insights'], record['admin_sync']), (None, '失敗'))
        self.assertEqual(self.read('operations/collect-2026-12-19.json')['stages']['sync']['status'], 'failed')
        with patch.object(insights, 'build', side_effect=ValueError('broken')):
            self.assertEqual(self.main('insights')[0], 1)

    def test_daily_gmail_notification_is_explicit_config_and_receives_result(self):
        self.config(ga_property='p', gmail_daily_notification=True)
        with patch('subprocess.call', return_value=0), patch('analytics_mail.notify', return_value='sent') as notify:
            self.assertEqual(self.main('collect')[0], 0)
        notify.assert_called_once()
        self.assertEqual(notify.call_args.args[:3], (self.private, FIXED_NOW.date(), '集計・期間比較完了'))
        self.assertEqual(self.read('operations/collect-2026-12-19.json')['stages']['notify']['status'], 'ok')

    def test_notification_failure_is_reported_and_only_notify_runs_again(self):
        self.config(ga_property='p', gmail_daily_notification=True)
        with patch('subprocess.call', return_value=0) as call, patch('admin_analytics.sync', return_value=True) as sync, \
                patch('analytics_mail.notify', side_effect=['failed', 'sent']) as notify:
            self.assertEqual(self.main('collect')[0], 1)
            stages = self.read('operations/collect-2026-12-19.json')['stages']
            self.assertEqual(stages['notify']['status'], 'failed')
            self.assertEqual(stages['collection']['status'], 'ok')
            self.assertEqual(stages['sync']['status'], 'ok')
            daily_calls, sync_calls = call.call_count, sync.call_count
            self.assertEqual(self.main('collect')[0], 0)
        self.assertEqual((call.call_count, sync.call_count), (daily_calls, sync_calls))
        self.assertEqual(notify.call_count, 2)
        # 通知だけの再試行でも、保存済みの施策から同じ要約を作る。
        self.assertEqual(notify.call_args.args[3]['trend']['ga_end'], '2026-12-18')
        stages = self.read('operations/collect-2026-12-19.json')['stages']
        self.assertEqual(stages['notify']['status'], 'ok')
        self.assertEqual(stages['analysis']['status'], 'ok')

    def test_unconfirmed_or_unknown_notification_is_not_success(self):
        self.config(gmail_daily_notification=True)
        for answer, status, words in (('pending', 'incomplete', '確認待ち'), (None, 'failed', '不明')):
            with self.subTest(answer=answer):
                (self.history / 'operations/collect-2026-12-19.json').unlink(missing_ok=True)
                with patch('subprocess.call', return_value=0), patch('analytics_mail.notify', return_value=answer):
                    self.assertEqual(self.main('collect')[0], 1)
                notify = self.read('operations/collect-2026-12-19.json')['stages']['notify']
                self.assertEqual(notify['status'], status)
                self.assertIn(words, notify['detail'])

    def test_insights_command_rebuilds_without_collecting(self):
        with patch('subprocess.call', side_effect=forbid_process):
            code, out = self.main('insights')
        self.assertEqual(code, 0)
        self.assertIn('# senpai-lab 次の施策', out)
        self.assertIn('GA4を接続する', out)
        (self.history / 'insights/2026-12-15.json').write_text('broken')
        code, out = self.main('status')
        self.assertEqual(code, 1)
        self.assertIn('次の施策 記録を読み取れません', out)

    def test_admin_sync_success_is_recorded(self):
        with patch('subprocess.call', return_value=0), patch('admin_analytics.sync', return_value=True):
            code, _ = self.main('collect')
        self.assertEqual(code, 0)
        self.assertEqual(self.read('collection/2026-12-19.json')['admin_sync'], '成功')

    def test_collection_is_saved_before_sync_and_yesterday_stays(self):
        yesterday = {'date': '2026-12-18', 'exit_code': 0, 'detail': '集計・期間比較完了', 'admin_sync': '成功'}
        knowledge.save(self.history / 'collection/2026-12-18.json', yesterday)
        seen = {}

        def fake_sync(*args, **kwargs):
            seen['during'] = self.read('collection/2026-12-19.json')
            return False

        with patch('subprocess.call', return_value=0), patch('admin_analytics.sync', side_effect=fake_sync):
            code, _ = self.main('collect')
        self.assertEqual(code, 1)
        self.assertEqual(seen['during']['date'], '2026-12-19')
        self.assertEqual(seen['during']['exit_code'], 0)
        self.assertEqual(seen['during']['admin_sync'], '未実施')
        final = self.read('collection/2026-12-19.json')
        self.assertEqual(final['admin_sync'], '失敗')
        self.assertEqual(final['exit_code'], 0)
        self.assertEqual(final['detail'], '集計は記録済み・管理者画面への同期失敗')
        self.assertEqual(self.read('collection/2026-12-18.json'), yesterday)
        collection = self.read('insights/2026-12-15.json')['system']['collection']
        self.assertEqual(collection['date'], '2026-12-19')
        self.assertEqual(collection['admin_sync'], '失敗')
        self.assertEqual(collection['exit_code'], 0)

    def test_failed_today_is_the_collection_insights_read(self):
        knowledge.save(self.history / 'collection/2026-12-18.json', {
            'date': '2026-12-18', 'exit_code': 0, 'detail': '集計・期間比較完了', 'admin_sync': '成功'})
        with patch('subprocess.call', return_value=1):
            code, _ = self.main('collect')
        self.assertEqual(code, 1)
        record = self.read('collection/2026-12-19.json')
        self.assertEqual((record['date'], record['exit_code']), ('2026-12-19', 1))
        self.assertEqual(self.read('insights/2026-12-15.json')['system']['collection'], {
            'date': '2026-12-19', 'detail': '取得失敗・既存記録を保持', 'exit_code': 1, 'admin_sync': '成功'})
        self.assertEqual(self.read('collection/2026-12-18.json')['date'], '2026-12-18')

    def test_unreadable_db_unit_fails_and_keeps_collection(self):
        knowledge.save(self.history / 'aio/2026-12-01/status.json', {'detail': '状態なし'})
        with patch('subprocess.call', return_value=0):
            code, out = self.main('collect')
        self.assertEqual(code, 1)
        self.assertIn('読めない記録', out)
        stages = self.read('operations/collect-2026-12-19.json')['stages']
        self.assertEqual(stages['collection']['status'], 'ok')
        self.assertEqual(stages['db']['status'], 'failed')
        self.assertTrue((self.history / 'analysis/2026-12-15.json').is_file())

    def test_broken_monitor_lines_fail_db_stage_and_only_db_runs_again(self):
        good = json.dumps({'checked_at': '2026-12-19T09:00:00+09:00',
                           'checks': [{'key': 'public', 'label': '独自ドメイン', 'status': 'ok', 'detail': '正常'}]})
        monitor = self.private / 'monitoring/history.jsonl'
        monitor.parent.mkdir(parents=True)
        monitor.write_text(good + '\n{途中で切れた行\n')
        with patch('subprocess.call', return_value=0) as call:
            code, out = self.main('collect')
            self.assertEqual(code, 1)
            self.assertIn('読めない行 1件', out)
            db = self.read('operations/collect-2026-12-19.json')['stages']['db']
            self.assertEqual((db['status'], db['retry']), ('failed', ['monitoring/history.jsonl']))
            self.assertEqual(sqlite3.connect(self.history / 'analytics-history.sqlite3').execute(
                'SELECT COUNT(*) FROM monitor_checks').fetchone(), (1,))
            monitor.write_text(good + '\n')
            daily_calls = call.call_count
            self.assertEqual(self.main('collect')[0], 0)
        self.assertEqual(call.call_count, daily_calls)
        db = self.read('operations/collect-2026-12-19.json')['stages']['db']
        self.assertEqual(db['status'], 'ok')
        self.assertNotIn('retry', db)
        self.assertEqual(self.main('db')[0], 0)
        monitor.write_text(good + '\n{壊れた行\n')
        code, out = self.main('db')
        self.assertEqual(code, 1)
        self.assertIn('読めない行 1件', out)

    def test_db_command_separates_skipped_records_from_success(self):
        knowledge.save(self.history / 'aio/2026-12-01/status.json', {'detail': '状態なし'})
        code, out = self.main('db')
        self.assertEqual(code, 1)
        self.assertIn('読めない記録', out)
        knowledge.save(self.history / 'aio/2026-12-01/status.json', {'status': 'ok', 'detail': '確認'})
        code, out = self.main('db')
        self.assertEqual(code, 0)
        self.assertIn('取り込み 1件', out)

    def test_db_exception_is_not_success(self):
        import monitoring_db
        with patch.object(monitoring_db, 'ingest', side_effect=sqlite3.OperationalError('locked')):
            code, out = self.main('db')
        self.assertEqual(code, 1)
        self.assertIn('DBへの取り込みに失敗しました', out)

    def test_shared_lock_holds_later_runs_and_clears_after_crash(self):
        holder = (
            'import fcntl, sys, time\nfrom pathlib import Path\n'
            'private = Path(sys.argv[1])\nprivate.mkdir(parents=True, exist_ok=True)\n'
            'handle = (private / "run.lock").open("a")\n'
            'fcntl.flock(handle.fileno(), fcntl.LOCK_EX)\n'
            'print("locked", flush=True)\ntime.sleep(30)\n')
        proc = ORIGINAL_POPEN([sys.executable, '-c', holder, str(self.private)], stdout=subprocess.PIPE, text=True)

        def stop():
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
        self.addCleanup(stop)
        self.assertEqual(proc.stdout.readline().strip(), 'locked')
        # 定期実行の集計は、次の定点の30分前（この時刻では90分後の11時30分）まで待ち、空かなければ保留する。
        clock, waited = [0], []

        def pause(seconds):
            clock[0] += seconds
            waited.append(seconds)
        with patch.object(self.run_mod, 'time', types.SimpleNamespace(time=lambda: clock[0], sleep=pause)):
            code, out = self.main('collect')
        self.assertEqual((code, sum(waited)), (75, 90 * 60))
        self.assertIn('保留しました', out)
        self.assertFalse((self.history / 'collection/2026-12-19.json').exists())
        code, out = self.main('weekly', '--vault', '/vault', '--prepare-only')
        self.assertEqual(code, 75)
        self.assertIn('保留しました', out)
        # 待っている間に先の処理が終われば、そのまま集計する。
        with patch.object(self.run_mod, 'time', types.SimpleNamespace(time=lambda: 0, sleep=lambda seconds: stop())), \
                patch('subprocess.call', return_value=0):
            self.assertEqual(self.main('collect')[0], 0)
        self.assertEqual(self.read('collection/2026-12-19.json')['date'], '2026-12-19')

    def test_sync_retry_restores_the_collection_detail(self):
        self.config(ga_property='p')
        answers = iter((False, True))
        with patch('subprocess.call', return_value=0) as call, patch('admin_analytics.sync', side_effect=lambda *args, **kwargs: next(answers)):
            self.assertEqual(self.main('collect')[0], 1)
            self.assertEqual(self.read('collection/2026-12-19.json')['detail'], '集計は記録済み・管理者画面への同期失敗')
            daily_calls = call.call_count
            self.assertEqual(self.main('collect')[0], 0)
        record = self.read('collection/2026-12-19.json')
        self.assertEqual(record['admin_sync'], '成功')
        self.assertEqual(record['detail'], '集計・期間比較完了')
        self.assertEqual(record['exit_code'], 0)
        self.assertEqual(call.call_count, daily_calls)
        self.assertEqual(record['date'], '2026-12-19')

    def test_sync_retry_sends_an_insight_without_the_previous_failure(self):
        self.config(ga_property='p')
        answers = iter((False, True))
        sent = []

        def sync(*args, **kwargs):
            sent.append((self.read('collection/2026-12-19.json'), args[7]['system']['collection']))
            return next(answers)

        with patch('subprocess.call', return_value=0), patch('admin_analytics.sync', side_effect=sync):
            self.assertEqual(self.main('collect')[0], 1)
            self.assertEqual(self.main('collect')[0], 0)
        self.assertEqual(len(sent), 2)
        for disk, collection in sent:
            self.assertEqual((disk['admin_sync'], disk['detail']), ('未実施', '集計・期間比較完了'))
            self.assertEqual(collection, {'date': '2026-12-19', 'detail': '集計・期間比較完了', 'exit_code': 0,
                                          'admin_sync': '未実施'})
        local = self.read('insights/2026-12-15.json')['system']['collection']
        self.assertEqual((local['admin_sync'], local['detail']), ('成功', '集計・期間比較完了'))

    def test_today_and_yesterday_and_sync_results_keep_dates_and_states_aligned(self):
        yesterday = {'date': '2026-12-18', 'exit_code': 0, 'detail': '集計・期間比較完了', 'admin_sync': '成功'}
        self.config(ga_property='p')
        for daily_code in (0, 1):
            for has_yesterday in (True, False):
                for synced in (True, False, None):
                    with self.subTest(daily_code=daily_code, yesterday=has_yesterday, synced=synced):
                        for name in ('collection/2026-12-19.json', 'collection/2026-12-18.json',
                                     'operations/collect-2026-12-19.json'):
                            (self.history / name).unlink(missing_ok=True)
                        if has_yesterday:
                            knowledge.save(self.history / 'collection/2026-12-18.json', yesterday)
                        seen = {}

                        def sync(*args, **kwargs):
                            seen['disk'] = self.read('collection/2026-12-19.json')
                            seen['sent'] = args[7]['system']['collection']
                            seen['failed'] = args[6]
                            return synced

                        with patch('subprocess.call', return_value=daily_code), patch('admin_analytics.sync', side_effect=sync):
                            code, _ = self.main('collect')
                        base = '取得失敗・既存記録を保持' if daily_code else '集計・期間比較完了'
                        self.assertEqual(seen['sent'], {'date': '2026-12-19', 'detail': base, 'exit_code': daily_code,
                                                        'admin_sync': '未実施'})
                        self.assertEqual((seen['disk']['date'], seen['disk']['admin_sync']), ('2026-12-19', '未実施'))
                        self.assertEqual(seen['failed'], bool(daily_code))
                        final = self.read('collection/2026-12-19.json')
                        state = {True: '成功', False: '失敗', None: '未設定'}[synced]
                        detail = '集計は記録済み・管理者画面への同期失敗' if synced is False and not daily_code else base
                        self.assertEqual((final['date'], final['exit_code'], final['admin_sync'], final['detail']),
                                         ('2026-12-19', daily_code, state, detail))
                        self.assertEqual(self.read('insights/2026-12-15.json')['system']['collection'], {
                            'date': '2026-12-19', 'detail': detail, 'exit_code': daily_code, 'admin_sync': state})
                        self.assertEqual(code, 1 if daily_code or not synced else 0)
                        if has_yesterday:
                            self.assertEqual(self.read('collection/2026-12-18.json'), yesterday)
                        sync_stage = self.read('operations/collect-2026-12-19.json')['stages']['sync']['status']
                        self.assertEqual(sync_stage, 'ok' if synced else 'failed')

    def test_unset_destination_is_retried_and_stays_in_the_shared_sync_record(self):
        # 集計だけの経路から、実際の同期の処理まで通す。
        self.config(ga_property='p')
        destination = self.private / 'admin-analytics.json'
        settings = destination.read_text()
        destination.unlink()
        with patch('subprocess.call', return_value=0):
            self.assertEqual(self.main('collect')[0], 1)
            self.network.assert_not_called()
            record = self.read('search-cycle/sync.json')
            self.assertEqual((record['status'], record['reason']), ('失敗', 'unset'))
            destination.write_text(settings)
            destination.chmod(0o600)
            self.assertEqual(self.main('collect')[0], 0)
        self.network.assert_called()
        self.assertEqual(self.read('search-cycle/sync.json')['status'], '成功')

    def test_collection_whose_ledger_was_not_updated_is_not_synced(self):
        self.config(ga_property='p')
        with patch('subprocess.call', return_value=0):
            with patch('open_items.update', side_effect=OSError('disk')):
                self.assertEqual(self.main('collect')[0], 1)
            self.assertEqual(self.read('search-cycle/sync.json')['status'], '失敗')
            self.assertEqual(self.main('collect')[0], 0)
        self.assertEqual(self.read('search-cycle/sync.json')['status'], '成功')

    def test_analysis_retry_without_insight_keeps_the_last_sync(self):
        self.config(ga_property='p')
        with patch('subprocess.call', return_value=0), patch('admin_analytics.sync', return_value=True) as sync, \
                patch.object(insights, 'build', side_effect=[{'recommendations': []}, ValueError('broken'), ValueError('broken')]):
            self.assertEqual(self.main('collect')[0], 1)
            self.assertEqual(sync.call_count, 1)
            self.assertEqual(self.main('collect')[0], 1)
        # 同期の後に手元の施策を作り直せなかった再試行では、同期済みの内容へ触れない。
        self.assertEqual(sync.call_count, 1)
        record = self.read('collection/2026-12-19.json')
        self.assertEqual((record['admin_sync'], record['detail']), ('成功', '集計・期間比較完了'))
        stages = self.read('operations/collect-2026-12-19.json')['stages']
        self.assertEqual((stages['sync']['status'], stages['analysis']['status']), ('ok', 'failed'))

    def test_analysis_retry_sends_the_rebuilt_insight(self):
        self.config(ga_property='p')
        rebuilt = {'recommendations': [{'id': 'again'}]}
        seen = {}

        def sync(*args, **kwargs):
            seen['during'] = self.read('collection/2026-12-19.json')['admin_sync']
            return args[7] is not None

        with patch('subprocess.call', return_value=0) as call, patch('admin_analytics.sync', side_effect=sync) as synced, \
                patch.object(insights, 'build', side_effect=[ValueError('broken'), rebuilt, rebuilt]):
            self.assertEqual(self.main('collect')[0], 1)
            self.assertIsNone(synced.call_args.args[7])
            daily_calls = call.call_count
            self.assertEqual(self.main('collect')[0], 0)
        self.assertEqual(call.call_count, daily_calls)
        self.assertEqual(synced.call_args.args[7], rebuilt)
        self.assertEqual(seen['during'], '未実施')
        self.assertEqual(self.read('collection/2026-12-19.json')['admin_sync'], '成功')
        self.assertEqual(self.read('operations/collect-2026-12-19.json')['stages']['analysis']['status'], 'ok')


class WeeklyTest(Sandbox):
    def setUp(self):
        super().setUp()
        # サイトの改善は定点検索の回だけが行う。週次から呼び出したら失敗にする。
        self.improve = types.ModuleType('improve')
        self.improve.run = MagicMock(side_effect=AssertionError('週次から改善を呼び出した'))
        self.stack.enter_context(patch.dict(sys.modules, {'improve': self.improve}))
        # 本物の weekly_readings.py と同じく、記事の処理は本番の週の状態記録を残す。
        self.write_article('updated', '週次の読みもの')
        self.clean = self.stack.enter_context(patch.object(release_mod, 'clean_start', return_value=True))
        self.release = self.stack.enter_context(patch.object(release_mod, 'release'))
        self.ai = self.stack.enter_context(patch.object(insights, 'ai_analysis', return_value={'status': 'pending'}))

    def test_prepare_only_never_releases(self):
        with patch('subprocess.call', return_value=0) as call:
            code, _ = self.main('weekly', '--vault', '/vault', '--prepare-only')
        self.assertEqual(code, 0)
        cmd = call.call_args.args[0]
        self.assertTrue(cmd[1].endswith('tools/publishing/weekly_readings.py'))
        self.assertEqual(cmd[2:], ['--vault', '/vault', '--prepare-only'])
        self.improve.run.assert_not_called()
        self.release.assert_not_called()
        self.assertEqual(self.read('operations/weekly-2026-12-13.json')['stages']['article']['status'], 'prepared')

    def test_success_releases_with_clean_state_measured_before_run(self):
        (self.private / 'weekly-readings.json').write_text('{"ai_enabled": true, "auto_reload_off_confirmed": true}')
        def verified_update(*args, **kwargs):
            (self.root / 'site/src/data/weekly-readings.json').write_text('[]')
            return 0
        def submitted(*args, **kwargs):
            knowledge.save(self.history / 'releases/2026-12-19.json', {'status': 'submitted', 'detail': 'PRを作成'})

        self.release.side_effect = submitted
        with patch('subprocess.call', side_effect=verified_update):
            code, _ = self.main('weekly', '--vault', '/vault')
        self.assertEqual(code, 0)
        self.clean.assert_called_once()
        self.improve.run.assert_not_called()
        self.release.assert_called_once_with(True, ORIGIN, date(2026, 12, 19))
        self.assertEqual(self.read('operations/weekly-2026-12-13.json')['stages']['release']['status'], 'ok')

    def test_weekly_requests_ai_analysis_only_when_cost_gate_is_open(self):
        (self.private / 'weekly-readings.json').write_text('{"ai_enabled": true, "auto_reload_off_confirmed": true}')
        with patch('subprocess.call', return_value=0):
            self.main('weekly', '--vault', '/vault')
        self.ai.assert_called_once()
        self.assertEqual(self.ai.call_args.args[1], date(2026, 12, 15))

    def test_failed_readings_skip_release(self):
        (self.private / 'weekly-readings.json').write_text('{"ai_enabled": true, "auto_reload_off_confirmed": true}')
        with patch('subprocess.call', return_value=2):
            code, _ = self.main('weekly', '--vault', '/vault')
        self.assertEqual(code, 2)
        self.improve.run.assert_not_called()
        self.release.assert_not_called()

    def test_unconfirmed_billing_cannot_release_even_if_data_changed(self):
        def update(*args, **kwargs):
            (self.root / 'site/src/data/weekly-readings.json').write_text('[]')
            self.write_article('pending', '一次情報の照合完了・候補1件。AI実行は費用条件確認待ち。')
            return 0
        with patch('subprocess.call', side_effect=update):
            code, _ = self.main('weekly', '--vault', '/vault')
        self.assertEqual(code, 0)
        self.improve.run.assert_not_called()
        self.release.assert_not_called()
        # 費用条件の確認待ちは意図した準備。障害（incomplete）と分ける。
        article = self.read('operations/weekly-2026-12-13.json')['stages']['article']
        self.assertEqual(article['status'], 'prepared')
        self.assertIn('費用条件確認待ち', article['detail'])

    def test_enabled_ai_without_verified_data_change_does_not_release(self):
        (self.private / 'weekly-readings.json').write_text('{"ai_enabled": true, "auto_reload_off_confirmed": true}')
        with patch('subprocess.call', return_value=0):
            code, _ = self.main('weekly', '--vault', '/vault')
        self.assertEqual(code, 0)
        self.release.assert_not_called()

    def test_private_reading_results_are_archived_to_history(self):
        run_dir = self.private / 'weekly-readings/2026-12-14'
        (run_dir / 'review').mkdir(parents=True)
        (run_dir / 'status.json').write_text(json.dumps({'detail': '評価合格'}))
        (run_dir / 'review/result.json').write_text(json.dumps({'passed': True}))
        youtube = {'key': 'youtube:abc', 'url': 'https://www.youtube.com/watch?v=abc', 'transcript': '目的から考える'}
        (run_dir / 'sources.json').write_text(json.dumps({
            'start': '2026-12-07', 'end': '2026-12-14', 'sources': [youtube], 'candidates': [youtube],
            'sourceStart': '2026-11-14', 'feedback_rules': [{'id': 'test-rule'}],
            'missing': [{'title': 'note', 'url': None, 'reason': '取得失敗'}],
            'signals': [{'date': '2026-12-10', 'claims': ['目的を先に決める']}]}))
        old = self.private / 'weekly-readings/2026-12-07'
        old.mkdir()
        (old / 'sources.json').write_text(json.dumps({'signals': 'invalid'}))
        (self.private / 'weekly-readings/notes').mkdir()
        with patch('subprocess.call', return_value=0), patch.object(insights, 'build', wraps=insights.build) as ai:
            self.main('weekly', '--vault', '/vault', '--prepare-only')
        self.assertEqual(self.read('readings/2026-12-14/status.json'), {'detail': '評価合格'})
        self.assertEqual(self.read('readings/2026-12-14/signals.json'), [{'date': '2026-12-10', 'claims': ['目的を先に決める']}])
        self.assertEqual(self.read('readings/2026-12-07/signals.json'), [])
        kept = self.read('readings/2026-12-14/sources.json')
        self.assertEqual((kept['start'], kept['end'], kept['sources'], kept['candidates']),
                         ('2026-12-07', '2026-12-14', [youtube], [youtube]))
        self.assertEqual(kept['missing'][0]['reason'], '取得失敗')
        self.assertEqual(kept['sourceStart'], '2026-11-14')
        self.assertEqual(kept['feedback_rules'], [{'id': 'test-rule'}])
        self.assertNotIn('signals', kept)
        self.assertEqual(self.read('readings/2026-12-07/sources.json'),
                         {'start': None, 'end': None, 'sources': [], 'candidates': [], 'missing': None})
        ai.assert_called_once()
        self.assertFalse(ai.call_args.kwargs.get('use_ai', True))
        self.assertEqual(self.read('readings/2026-12-14/review/result.json'), {'passed': True})
        self.assertFalse((self.history / 'readings/notes').exists())

    def test_a_period_is_taken_over_only_when_the_shared_record_proves_nothing_was_missed(self):
        import open_items
        stopped, later = (self.private / 'weekly-readings' / day for day in ('2026-12-24', '2026-12-27'))
        for folder, status in ((stopped, {'status': 'failed', 'pending_reason': open_items.article_queue.SOURCE_WAIT, 'attempts': 3, 'detail': '取得できない'}), (later, {'status': 'skipped'})):
            folder.mkdir(parents=True)
            (folder / 'status.json').write_text(json.dumps({**status, 'recorded_at': f'{folder.name}T08:10:00+09:00'}))
        reached = [{'medium': medium, 'publishedAt': '2026-12-20T09:00:00+09:00'} for medium in ('youtube', 'note')]
        for name, record, shared, kept in (('記録がない', {}, None, True), ('配列でない', {'missing': {}}, None, True), ('漏れがない', {'missing': []}, [], False)):
            with self.subTest(name=name):
                (later / 'sources.json').write_text(json.dumps({'sources': reached, **record}))
                (self.history / 'operations/weekly-2026-12-13.json').unlink(missing_ok=True)
                with patch('subprocess.call', return_value=0):
                    self.main('weekly', '--vault', '/vault', '--prepare-only')
                self.assertEqual(self.read('readings/2026-12-27/sources.json')['missing'], shared)
                rows = open_items.collect(self.history, datetime(2026, 12, 28, 9, tzinfo=JST))[0]
                self.assertEqual('reading:2026-12-24' in rows, kept)

    def test_a_broken_period_record_does_not_stop_the_other_periods_or_the_later_stages(self):
        import open_items
        # 編集予定日ではなく、続ける期間が残っているため動く日。
        self.stack.enter_context(patch.dict(globals(), FIXED_NOW=datetime(2026, 12, 31, 10, 0, tzinfo=JST)))
        stopped, day, later = '2026-12-24', '2026-12-27', '2026-12-30'
        skipped = {'status': 'skipped', 'detail': '見送り', 'recorded_at': '2026-12-27T08:10:00+09:00'}
        reached = [{'medium': medium, 'publishedAt': '2026-12-20T09:00:00+09:00'} for medium in ('youtube', 'note')]
        records = {'status.json': skipped, 'sources.json': {'sources': reached, 'missing': [{'reason': '取得失敗'}]}, 'draft/result.json': {'decision': 'skip'},
                   'review/result.json': {'passed': False}, 'manual-draft.json': {'title': '下書き'}, 'manual-review.json': ['手作業の評価']}
        mine, shared = self.private / 'weekly-readings', self.history / 'readings'

        def put(folder, rows):
            for name, row in rows.items():
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / name).write_text(json.dumps(row))
        cases = [(name, content, kept) for name in records for kept in (True, False)
                 for content in (b'{', b'\xff', *((b'[]',) if name in ('status.json', 'sources.json') else ()))]
        for name, content, kept in cases:
            with self.subTest(name=name, content=content, kept=kept):
                for folder in (mine, shared, self.history / 'operations'):
                    shutil.rmtree(folder, ignore_errors=True)
                put(mine / day, records)
                put(mine / later, {'status.json': {**skipped, 'status': 'pending', 'prepared': True, 'detail': '後の期間'}, 'sources.json': {'missing': []}})
                # 取得できないまま上限に達した期間。漏れの有無が分からない記録では閉じない。
                put(shared / stopped, {'status.json': {**skipped, 'status': 'failed', 'pending_reason': open_items.article_queue.SOURCE_WAIT, 'attempts': 3}})
                saved = {**skipped, 'detail': '共有済み', 'missing': None}
                if kept:
                    put(shared / day, {name: saved})
                (mine / day / name).write_bytes(content)
                errors = io.StringIO()
                with patch('subprocess.call', return_value=0), redirect_stderr(errors):
                    self.assertEqual(self.main('weekly', '--vault', '/vault', '--prepare-only', '--scheduled')[0], 0)
                self.assertEqual(self.read(f'readings/{day}/{name}') if kept else (shared / day / name).exists(), saved if kept else False)
                for other in set(records) - {name}:
                    self.assertTrue((shared / day / other).is_file(), other)
                self.assertEqual((self.read(f'readings/{later}/status.json')['detail'], self.read(f'readings/{later}/sources.json')['missing']), ('後の期間', []))
                ledger, = (self.history / 'operations').glob('weekly-*.json')
                stages = json.loads(ledger.read_text())['stages']
                self.assertEqual({key: row['status'] for key, row in stages.items()}, {
                    'article': 'prepared', 'observation': 'not_applicable', 'improvement': 'not_applicable', 'analysis': 'prepared', 'release': 'not_applicable', 'db': 'ok'})
                self.assertIn(f'1件（{day}/{name}）', stages['article']['detail'])
                self.assertEqual(errors.getvalue().count(f'{day}/{name}'), 1)
                rows = open_items.collect(self.history, FIXED_NOW)[0]
                self.assertEqual(rows[f'reading:{stopped}']['owner'], 'manual')

    def verified(self, day):
        def check(*args, **kwargs):
            folder = self.private / 'weekly-readings/verification' / day
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'status.json').write_text(json.dumps(
                {'status': 'pending', 'detail': '検証用の照合です。本番の公開先と状態には書いていません。'}, ensure_ascii=False))
            return 0
        return check

    def snapshot(self):
        return {str(path.relative_to(self.history)): path.read_bytes()
                for path in sorted(self.history.rglob('*')) if path.is_file()}

    def test_as_of_does_not_start_production_improvement_or_release(self):
        self.enable_ai()
        check = self.verified('2026-12-14')

        def update(*args, **kwargs):
            (self.root / 'site/src/data/weekly-readings.json').write_text('[]')
            return check()

        with patch('subprocess.call', side_effect=update) as call, patch.object(insights, 'build') as build:
            code, out = self.main('weekly', '--vault', '/vault', '--as-of', '2026-12-14')
        self.assertEqual(code, 0)
        self.assertEqual(call.call_args.args[0][2:], ['--vault', '/vault', '--prepare-only', '--as-of', '2026-12-14'])
        self.improve.run.assert_not_called()
        build.assert_not_called()
        self.release.assert_not_called()
        self.clean.assert_not_called()
        self.assertIn('検証では通常の履歴に触れないため実行しない', out)
        stages = json.loads((self.private / 'weekly-readings/verification/2026-12-14/stages.json').read_text())['stages']
        self.assertEqual(stages['article']['status'], 'prepared')
        for name in ('observation', 'improvement', 'analysis', 'release', 'db'):
            self.assertEqual(stages[name], {'status': 'not_applicable', 'detail': '検証では通常の履歴に触れないため実行しない'})

    def test_as_of_touches_no_history_and_the_next_normal_run_works(self):
        self.enable_ai()
        # 本番の週フォルダーに記録があっても、検証では HISTORY/readings へ転記しない。
        knowledge.save(self.history / 'collection/2026-12-18.json', {'date': '2026-12-18', 'exit_code': 0})
        # Cloudflare の取り込み（D1 から読み HISTORY へ書く）も、検証では行わず、次の通常の週で行う。
        (self.root / 'tools/aio').mkdir(parents=True)
        (self.root / 'tools/aio/cloudflare_aio_check.py').write_text('')
        d1, updates = MagicMock(), MagicMock()
        d1.sync_from_d1.return_value = None
        updates.capture.return_value = {'status': 'ok'}
        self.stack.enter_context(patch.dict(sys.modules, {'cloudflare_official_d1': d1, 'cloudflare_updates': updates}))
        before = self.snapshot()
        with patch('subprocess.call', side_effect=self.verified('2026-12-07')):
            self.assertEqual(self.main('weekly', '--vault', '/vault', '--as-of', '2026-12-07')[0], 0)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse((self.history / 'readings').exists())
        self.assertFalse((self.history / 'operations').exists())
        d1.sync_from_d1.assert_not_called()
        updates.capture.assert_not_called()

        def change(*args, **kwargs):
            (self.root / 'site/src/data/weekly-readings.json').write_text('[]')
            return 0

        def submitted(*args, **kwargs):
            knowledge.save(self.history / 'releases/2026-12-19.json', {'status': 'submitted', 'detail': 'PRを作成'})

        self.release.side_effect = submitted
        with patch('subprocess.call', side_effect=change) as call:
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 0)
        self.assertEqual(call.call_args.args[0][2:], ['--vault', '/vault'])
        self.improve.run.assert_not_called()
        self.release.assert_called_once_with(True, ORIGIN, date(2026, 12, 19))
        d1.sync_from_d1.assert_called_once()
        updates.capture.assert_called_once()
        stages = self.read('operations/weekly-2026-12-13.json')['stages']
        self.assertEqual({name: item['status'] for name, item in stages.items()}, {
            'article': 'ok', 'observation': 'not_applicable', 'improvement': 'not_applicable', 'analysis': 'ok', 'release': 'ok', 'db': 'ok'})
        self.assertEqual(self.read('readings/2026-12-14/status.json')['status'], 'updated')
        self.assertFalse((self.history / 'readings/verification').exists())
        self.assertFalse((self.history / 'readings/2026-12-07').exists())

    def test_as_of_failure_or_missing_record_is_not_success(self):
        with patch('subprocess.call', return_value=1):
            self.assertEqual(self.main('weekly', '--vault', '/vault', '--as-of', '2026-12-07')[0], 1)
        ledger = self.private / 'weekly-readings/verification/2026-12-07/stages.json'
        self.assertEqual(json.loads(ledger.read_text())['stages']['article']['status'], 'failed')
        with patch('subprocess.call', return_value=0):
            self.assertEqual(self.main('weekly', '--vault', '/vault', '--as-of', '2026-11-30')[0], 1)
        ledger = self.private / 'weekly-readings/verification/2026-11-30/stages.json'
        self.assertEqual(json.loads(ledger.read_text())['stages']['article']['status'], 'incomplete')
        with patch('subprocess.call', side_effect=forbid_process), redirect_stdout(io.StringIO()), \
                patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit) as exit_:
            self.main('weekly', '--vault', '/vault', '--as-of', '../2026-12-07')
        self.assertEqual(exit_.exception.code, 2)

    def test_weekly_job_never_searches_with_a_signed_in_command(self):
        (self.private / 'weekly-readings.json').write_text('{"ai_enabled": true, "auto_reload_off_confirmed": true}')
        with patch('subprocess.call', return_value=0), patch('subprocess.run', side_effect=forbid_process):
            code, _ = self.main('weekly', '--vault', '/vault')
        self.assertEqual(code, 0)
        self.assertEqual(self.read('operations/weekly-2026-12-13.json')['stages']['observation'],
                         {**self.read('operations/weekly-2026-12-13.json')['stages']['observation'],
                          'status': 'not_applicable', 'detail': '画面の自動検索は停止している'})

    def test_only_the_failed_stage_runs_again(self):
        (self.private / 'weekly-readings.json').write_text('{"ai_enabled": true, "auto_reload_off_confirmed": true}')
        calls = []

        def fake_call(*args, **kwargs):
            calls.append(args[0])
            return 0

        with patch('subprocess.call', side_effect=fake_call):
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 0)
            ledger = self.read('operations/weekly-2026-12-13.json')
            ledger['stages']['analysis']['status'] = 'failed'
            knowledge.save(self.history / 'operations/weekly-2026-12-13.json', ledger)
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 0)
        self.assertEqual(len(calls), 1)
        self.improve.run.assert_not_called()
        self.assertEqual(self.clean.call_count, 1)
        self.assertEqual(self.ai.call_count, 2)

    def test_release_wait_survives_a_stop_after_public_data_changed(self):
        self.enable_ai()

        def update(*args, **kwargs):
            (self.root / 'site/src/data/weekly-readings.json').write_text('[]')
            return 0

        stopped = False
        with patch('subprocess.call', side_effect=update), patch.object(knowledge, 'analyze', side_effect=RuntimeError('分析の前に停止')):
            try:
                self.main('weekly', '--vault', '/vault')
            except RuntimeError:
                stopped = True
        self.assertTrue(stopped)
        # 本番では異常終了でプロセスが終わりロックが外れる。同じプロセスのテストでは、例外が持つ枠を片付けて再現する。
        gc.collect()
        stages = self.read('operations/weekly-2026-12-13.json')['stages']
        self.assertEqual(stages['article']['status'], 'ok')
        self.assertEqual(stages['release']['status'], 'incomplete')
        self.release.assert_not_called()

        # 再実行の起動時には公開データの差分が残っていない（前回の作業ツリーにある）。それでも配信待ちを消さない。
        self.clean.return_value = False

        def pending(*args, **kwargs):
            knowledge.save(self.history / 'releases/2026-12-19.json', {'status': 'pending', 'detail': 'クリーンな作業状態を確認待ち'})

        self.release.side_effect = pending
        with patch('subprocess.call', return_value=0) as call:
            self.main('weekly', '--vault', '/vault')
        call.assert_not_called()
        self.release.assert_called_once_with(False, ORIGIN, date(2026, 12, 19))
        stages = self.read('operations/weekly-2026-12-13.json')['stages']
        self.assertEqual(stages['release']['status'], 'incomplete')
        self.assertEqual(stages['analysis']['status'], 'ok')

    def enable_ai(self):
        (self.private / 'weekly-readings.json').write_text('{"ai_enabled": true, "auto_reload_off_confirmed": true}')

    def write_article(self, status, detail):
        folder = self.private / 'weekly-readings' / '2026-12-14'
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'status.json').write_text(json.dumps({'status': status, 'detail': detail}, ensure_ascii=False))

    def test_pending_article_stays_retryable_and_does_not_release(self):
        self.enable_ai()

        def pending(*args, **kwargs):
            self.write_article('pending', '一次情報の取得が未完了です（1件）。再取得後に実行してください。')
            return 0

        with patch('subprocess.call', side_effect=pending) as call:
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 1)
            stage = self.read('operations/weekly-2026-12-13.json')['stages']
            self.assertEqual(stage['article']['status'], 'incomplete')
            self.assertEqual(stage['article']['week'], '2026-12-14')
            self.assertEqual(stage['release']['status'], 'not_applicable')
            self.release.assert_not_called()
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 1)
        self.assertEqual(call.call_count, 2)

    def test_split_review_never_releases_and_only_waits_for_the_current_attempt(self):
        import article_queue
        from open_items import AI_WAIT
        self.enable_ai()
        row = {'status': 'pending', 'detail': '意見が分かれた', 'pending_reason': AI_WAIT,
               'review_disagreement': True, 'attempts': 2, 'interview_id': 'i', 'interview_version': 'v'}
        folder = self.private / 'weekly-readings' / '2026-12-14'
        record = {'kind': 'weekly-article', 'target': folder.name, 'id': 'i', 'public_scope': {'draft': {'title': '確認した原稿'}}}
        def split(*args, **kwargs):
            self.write_article('pending', '評価')
            (folder / 'status.json').write_text(json.dumps(row))
            return 0
        with patch.object(article_queue, 'approval', return_value=(record, 'v')), patch('subprocess.call', side_effect=split) as child:
            for _ in range(2):
                self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 0)
                self.assertEqual(self.read('operations/weekly-2026-12-13.json')['stages']['article']['status'], 'awaiting_review')
            self.assertEqual(child.call_count, 2)
            # 前回の判断待ちのまま、処理が新しい結果を残せなかった。
            child.side_effect = None
            child.return_value = 0
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 1)
            child.side_effect = split
            row['attempts'] = article_queue.ATTEMPTS
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 0)
            self.assertEqual(self.read('operations/weekly-2026-12-13.json')['stages']['article']['status'], 'awaiting_owner')
            row['review_disagreement'] = False
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 1)
        self.release.assert_not_called()

    def test_a_reading_approved_again_in_the_same_week_runs_once_more(self):
        """PRを閉じた読みものを本人が許可し直すと、集計週が替わる前の翌朝に、記事の段から公開まで進む。"""
        import article_queue
        import owner_interview
        self.enable_ai()
        for draft in (None, {'decision': 'publish', 'service': 'workflows', 'target': None, 'title': '題名'}):
            with self.subTest(draft=bool(draft)):
                record = owner_interview.request(self.history, 'weekly-article', '2026-12-14', '読みもの', {
                    'services': {'workflows': '支援'}, 'article_targets': {}, 'sources': {'a': {}}, 'draft': bool(draft)})

                def approve(confirmation):
                    owner_interview.record_answers(self.history, record['id'], {
                        'approved': True, 'confirmation': confirmation, 'answers': dict.fromkeys(record['questions'], '回答'), 'public_answer_keys': ['intent'],
                        'public_scope': {'service': 'workflows', 'article_target': None, 'sources': ['a'], 'description': '記事', **({'draft': draft} if draft else {})}})

                def written(*args, **kwargs):
                    approved = owner_interview.read(self.history / f'owner-interviews/{record["id"]}.json')
                    (self.private / 'weekly-readings/2026-12-14/status.json').write_text(json.dumps({
                        'status': 'updated', 'detail': '題名', 'recorded_at': owner_interview.now(), 'interview_id': record['id'],
                        'interview_version': article_queue.version_of(self.history, approved)}))
                    return 0
                approve('最初の許可')
                with patch('subprocess.call', side_effect=written) as call:
                    self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 0)
                    count = call.call_count
                    self.assertEqual(count, 1)
                    # 許可が変わらない日は、記事の段を繰り返さない。
                    self.main('weekly', '--vault', '/vault', '--scheduled')
                    self.main('weekly', '--vault', '/vault')
                    self.assertEqual(call.call_count, count)
                    approve('PRを閉じた後の許可')
                    self.assertEqual(self.main('weekly', '--vault', '/vault', '--scheduled')[0], 0)
                    self.assertEqual(call.call_count, count + 1)
                    self.main('weekly', '--vault', '/vault')
                    self.assertEqual(call.call_count, count + 1)

    def test_skipped_article_is_not_rerun(self):
        self.enable_ai()

        def skipped(*args, **kwargs):
            self.write_article('skipped', '新しい一次情報がありません')
            return 0

        with patch('subprocess.call', side_effect=skipped) as call:
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 0)
            self.assertEqual(self.read('operations/weekly-2026-12-13.json')['stages']['article']['status'], 'not_applicable')
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 0)
        self.assertEqual(call.call_count, 1)

    def test_two_negative_reviews_of_the_same_draft_require_revision(self):
        import article_queue
        self.enable_ai()
        folder = self.private / 'weekly-readings' / '2026-12-14'
        row = {'status': 'rejected', 'both_rejected': True, 'detail': '原典と不一致',
               'reviewers': {'codex': '時期', 'claude': '出典'}, 'interview_id': 'i', 'interview_version': 'v'}
        record = {'kind': 'weekly-article', 'target': folder.name, 'id': 'i', 'public_scope': {'draft': {'title': '許可済み'}}}
        def judged(*args, **kwargs):
            self.write_article('rejected', '評価')
            (folder / 'status.json').write_text(json.dumps(row))
            return 0
        with patch.object(article_queue, 'approval', return_value=(record, 'v')), patch('subprocess.call', side_effect=judged):
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 0)
            stage = self.read('operations/weekly-2026-12-13.json')['stages']['article']
            self.assertEqual(stage['status'], 'awaiting_owner')
            self.assertIn('再承認', stage['detail'])
        self.release.assert_not_called()

    def test_rejected_article_is_not_recorded_as_success(self):
        self.enable_ai()

        def rejected(*args, **kwargs):
            self.write_article('rejected', '独立評価不合格')
            return 0

        with patch('subprocess.call', side_effect=rejected) as call:
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 1)
            self.assertEqual(self.read('operations/weekly-2026-12-13.json')['stages']['article']['status'], 'failed')
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 1)
        self.assertEqual(call.call_count, 2)

    def test_as_of_ledger_does_not_reuse_or_change_production(self):
        self.enable_ai()
        production = {
            'article': {'status': 'ok', 'detail': '済', 'week': '2026-12-14'},
            'observation': {'status': 'ok', 'detail': '済'},
            'improvement': {'status': 'ok', 'detail': '済'},
            'analysis': {'status': 'ok', 'detail': '済'},
            'release': {'status': 'ok', 'detail': '済'},
            'db': {'status': 'ok', 'detail': '済'},
        }
        knowledge.save(self.history / 'operations/weekly-2026-12-13.json', {'stages': production})
        before = (self.history / 'operations/weekly-2026-12-13.json').read_text()
        with patch('subprocess.call', side_effect=self.verified('2026-12-07')) as call:
            self.assertEqual(self.main('weekly', '--vault', '/vault', '--as-of', '2026-12-07')[0], 0)
            # 同じ日の検証をもう一度実行しても、前の検証の結果を再利用しない。
            self.assertEqual(self.main('weekly', '--vault', '/vault', '--as-of', '2026-12-07')[0], 0)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(call.call_args.args[0][2:], ['--vault', '/vault', '--prepare-only', '--as-of', '2026-12-07'])
        self.release.assert_not_called()
        self.clean.assert_not_called()
        self.improve.run.assert_not_called()
        self.assertEqual((self.history / 'operations/weekly-2026-12-13.json').read_text(), before)
        self.assertFalse((self.history / 'operations/weekly-verification-2026-12-07.json').exists())
        ledger = json.loads((self.private / 'weekly-readings/verification/2026-12-07/stages.json').read_text())
        self.assertEqual((ledger['stages']['article']['status'], ledger['stages']['article']['week']), ('prepared', '2026-12-07'))

    def test_new_article_week_is_not_blocked_by_the_search_ledger(self):
        self.enable_ai()
        knowledge.save(self.history / 'operations/weekly-2026-12-13.json', {'stages': {
            'article': {'status': 'ok', 'detail': '前の週', 'week': '2026-12-07'},
            'observation': {'status': 'ok', 'detail': '観測済み'},
            'improvement': {'status': 'ok', 'detail': '改善を実行'},
            'analysis': {'status': 'ok', 'detail': '分析を更新'},
            'release': {'status': 'not_applicable', 'detail': '配信条件を満たさない'},
            'db': {'status': 'ok', 'detail': '取り込み'},
        }})
        with patch('subprocess.call', return_value=0) as call:
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 0)
        self.assertEqual(call.call_count, 1)
        self.improve.run.assert_not_called()
        article = self.read('operations/weekly-2026-12-13.json')['stages']['article']
        self.assertEqual((article['status'], article['week']), ('ok', '2026-12-14'))

    def test_release_pending_is_incomplete_and_retried(self):
        self.enable_ai()

        def change(*args, **kwargs):
            (self.root / 'site/src/data/weekly-readings.json').write_text('[]')
            return 0

        def pending(*args, **kwargs):
            knowledge.save(self.history / 'releases/2026-12-19.json', {'status': 'pending', 'detail': '配信を保留'})

        self.release.side_effect = pending
        with patch('subprocess.call', side_effect=change):
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 1)
            self.assertEqual(self.read('operations/weekly-2026-12-13.json')['stages']['release']['status'], 'incomplete')
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 1)
        self.assertEqual(self.release.call_count, 2)

    def test_release_awaiting_push_stays_incomplete(self):
        self.enable_ai()

        def change(*args, **kwargs):
            (self.root / 'site/src/data/weekly-readings.json').write_text('[]')
            return 0

        def stopped(status):
            return lambda *args, **kwargs: knowledge.save(self.history / 'releases/2026-12-19.json', {'status': status, 'detail': '再開待ち'})

        for status in ('preparing', 'awaiting_push'):
            with self.subTest(status=status), patch('subprocess.call', side_effect=change):
                self.release.side_effect = stopped(status)
                self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 1)
                stage = self.read('operations/weekly-2026-12-13.json')['stages']['release']
                self.assertEqual((stage['status'], stage['detail']), ('incomplete', '再開待ち'))
        # 定期実行が続きを送信した後は、配信をもう一度作らずに完了とする。
        stopped('submitted')()
        self.release.reset_mock()
        with patch('subprocess.call', return_value=0):
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 0)
        self.release.assert_not_called()
        self.assertEqual(self.read('operations/weekly-2026-12-13.json')['stages']['release']['status'], 'ok')

    def test_new_article_week_keeps_a_successful_release_when_files_stay(self):
        self.enable_ai()
        knowledge.save(self.history / 'operations/weekly-2026-12-13.json', {'stages': {
            'article': {'status': 'ok', 'detail': '前の週', 'week': '2026-12-07'},
            'observation': {'status': 'ok', 'detail': '観測済み'},
            'improvement': {'status': 'ok', 'detail': '改善を実行'},
            'analysis': {'status': 'ok', 'detail': '分析を更新'},
            'release': {'status': 'ok', 'detail': '機能ブランチとPRの処理を実行'},
            'db': {'status': 'ok', 'detail': '取り込み'},
        }})
        with patch('subprocess.call', return_value=0):
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 0)
        release = self.read('operations/weekly-2026-12-13.json')['stages']['release']
        self.assertEqual((release['status'], release['detail']), ('ok', '機能ブランチとPRの処理を実行'))
        self.release.assert_not_called()

    def test_past_improvement_failure_does_not_block_the_article_release(self):
        self.enable_ai()
        knowledge.save(self.history / 'operations/weekly-2026-12-13.json', {'stages': {
            'improvement': {'status': 'failed', 'detail': '以前の週次改善の失敗'}}})

        def change(*args, **kwargs):
            (self.root / 'site/src/data/weekly-readings.json').write_text('[]')
            return 0

        self.release.side_effect = lambda *args: knowledge.save(self.history / 'releases/2026-12-19.json', {'status': 'submitted', 'detail': 'PRを作成'})
        with patch('subprocess.call', side_effect=change):
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 0)
        stages = self.read('operations/weekly-2026-12-13.json')['stages']
        self.assertEqual((stages['improvement']['status'], stages['release']['status']), ('not_applicable', 'ok'))
        self.release.assert_called_once()
        self.improve.run.assert_not_called()

    def test_missing_or_unknown_child_records_are_not_success(self):
        self.enable_ai()
        status = self.private / 'weekly-readings/2026-12-14/status.json'
        for case in ('記事なし', '記事が不明'):
            with self.subTest(case=case):
                (self.history / 'operations/weekly-2026-12-13.json').unlink(missing_ok=True)
                if case == '記事なし':
                    status.unlink()
                else:
                    self.write_article('完了', '想定外の値')
                with patch('subprocess.call', return_value=0):
                    self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 1)
                article = self.read('operations/weekly-2026-12-13.json')['stages']['article']
                expected = ('incomplete', '状態記録がありません') if case.endswith('なし') else ('failed', '状態が不明です')
                self.assertEqual(article['status'], expected[0])
                self.assertIn(expected[1], article['detail'])
                self.release.assert_not_called()

    def test_missing_release_record_fails_and_is_retried(self):
        self.enable_ai()

        def change(*args, **kwargs):
            (self.root / 'site/src/data/weekly-readings.json').write_text('[]')
            return 0

        # 同じ日の前の配信記録を、この実行の結果として読まない。
        knowledge.save(self.history / 'releases/2026-12-19.json', {'status': 'submitted', 'detail': '朝の配信'})
        with patch('subprocess.call', side_effect=change):
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 1)
        release = self.read('operations/weekly-2026-12-13.json')['stages']['release']
        self.assertEqual(release['status'], 'failed')
        self.assertIn('配信記録がありません', release['detail'])

        def submitted(*args, **kwargs):
            knowledge.save(self.history / 'releases/2026-12-19.json', {'status': 'submitted', 'detail': 'PRを作成'})

        self.release.side_effect = submitted
        with patch('subprocess.call', return_value=0) as call:
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 0)
        call.assert_not_called()
        self.assertEqual(self.release.call_count, 2)
        self.assertEqual(self.read('operations/weekly-2026-12-13.json')['stages']['release']['status'], 'ok')

    def test_unknown_release_state_fails(self):
        self.enable_ai()

        def change(*args, **kwargs):
            (self.root / 'site/src/data/weekly-readings.json').write_text('[]')
            return 0

        self.release.side_effect = lambda *args: knowledge.save(self.history / 'releases/2026-12-19.json', {'status': 'done'})
        with patch('subprocess.call', side_effect=change):
            self.assertEqual(self.main('weekly', '--vault', '/vault')[0], 1)
        release = self.read('operations/weekly-2026-12-13.json')['stages']['release']
        self.assertEqual(release['status'], 'failed')
        self.assertIn('不明', release['detail'])


class ReleaseBranchTest(Sandbox):
    REMOTE = 'git@github.com:daishiman/senpai-lab.git'

    def fake_command(self, overrides=None):
        answers = {
            ('git', 'status'): ' M site/src/data/weekly-readings.json\n?? site/src/assets/youtube/abcdefghijk.jpg',
            ('git', 'remote'): self.REMOTE,
            ('gh', 'api', 'repos/daishiman/senpai-lab/actions/variables/SENPAI_DEPLOY_ENABLED'): '{"value":"true"}',
            ('gh', 'api', 'repos/daishiman/senpai-lab/actions/variables/SENPAI_SITE_ORIGIN'): json.dumps({'value':ORIGIN}),
            ('gh', 'pr', 'create'): 'https://github.com/daishiman/senpai-lab/pull/1',
            ('git', 'rev-parse'): 'abc123',
            ('git', 'hash-object'): 'blob123',
            ('git', 'ls-remote'): 'abc123\trefs/heads/main',
            ('node',): 'fingerprint-1',
            ('git', 'branch'): 'main',
        }
        answers.update(overrides or {})

        def command(*args):
            for key in sorted(answers, key=len, reverse=True):
                if args[:len(key)] == key:
                    value = answers[key]
                    if isinstance(value, BaseException):
                        raise value
                    return value.rstrip('\n')
            raise AssertionError(f'想定外のコマンド: {args}')
        return command

    def build_info(self, digest='fingerprint-1'):
        (self.root / 'site/dist').mkdir(parents=True, exist_ok=True)
        (self.root / 'site/dist/build-info.json').write_text(json.dumps({'sourceFingerprint': digest}))

    def release(self, command, run=None):
        with patch.object(release_mod, 'command', side_effect=command), \
             patch.object(release_mod.subprocess, 'run', run or MagicMock()) as run_mock, \
             redirect_stdout(io.StringIO()):
            release_mod.release(True, ORIGIN, date(2026, 12, 19))
        path = self.history / 'releases/2026-12-19.json'
        return (json.loads(path.read_text()) if path.is_file() else None), run_mock

    def test_clean_start_requires_main_and_clean_tree(self):
        with patch.object(release_mod, 'command', side_effect=self.fake_command({('git', 'status'): ''})):
            self.assertTrue(release_mod.clean_start())
        with patch.object(release_mod, 'command', side_effect=self.fake_command({('git', 'branch'): 'feature', ('git', 'status'): ''})):
            self.assertFalse(release_mod.clean_start())
        with patch.object(release_mod, 'command', side_effect=OSError('git不在')):
            self.assertFalse(release_mod.clean_start())
        with patch.object(release_mod, 'command', side_effect=subprocess.TimeoutExpired('git', 45)):
            self.assertFalse(release_mod.clean_start())

    def test_no_changes_records_nothing(self):
        record, run = self.release(self.fake_command({('git', 'status'): ''}))
        self.assertIsNone(record)
        run.assert_not_called()

    def test_unrelated_or_staged_change_is_held(self):
        for status in (' M site/src/pages/index.astro', 'M  site/src/data/weekly-readings.json',
                       '?? site/src/assets/youtube/abcdefghijk.jpg'):
            with self.subTest(status=status):
                record, run = self.release(self.fake_command({('git', 'status'): status}))
                self.assertEqual(record['status'], 'pending')
                self.assertIn('自動更新以外', record['detail'])
                run.assert_not_called()

    def test_remote_mismatch_is_pending_error(self):
        record, run = self.release(self.fake_command({('git', 'remote'): 'git@github.com:someone/fork.git'}))
        self.assertEqual(record['status'], 'pending')
        self.assertIn('ValueError', record['detail'])
        run.assert_not_called()

    def test_ci_variables_not_ready(self):
        for key, value in ((('gh', 'api', 'repos/daishiman/senpai-lab/actions/variables/SENPAI_DEPLOY_ENABLED'), '{"value":"false"}'),
                           (('gh', 'api', 'repos/daishiman/senpai-lab/actions/variables/SENPAI_SITE_ORIGIN'), '{"value":"https://other.example"}')):
            with self.subTest(key=key):
                record, run = self.release(self.fake_command({key: value}))
                self.assertIn('CI/CD', record['detail'])
                run.assert_not_called()

    def test_gh_failure_is_pending(self):
        error = subprocess.CalledProcessError(1, 'gh')
        record, run = self.release(self.fake_command({('gh', 'api', 'repos/daishiman/senpai-lab/actions/variables/SENPAI_DEPLOY_ENABLED'): error}))
        self.assertIn('CalledProcessError', record['detail'])
        run.assert_not_called()

    def test_remote_main_out_of_sync(self):
        record, run = self.release(self.fake_command({('git', 'ls-remote'): 'zzz999\trefs/heads/main'}))
        self.assertIn('同期', record['detail'])
        run.assert_not_called()

    def test_empty_ls_remote_is_pending(self):
        record, run = self.release(self.fake_command({('git', 'ls-remote'): ''}))
        self.assertIn('IndexError', record['detail'])
        run.assert_not_called()

    def test_build_fingerprint_mismatch_or_missing(self):
        record, run = self.release(self.fake_command())
        self.assertIn('FileNotFoundError', record['detail'])  # build-info.json なし
        self.build_info('stale')
        record, run = self.release(self.fake_command())
        self.assertIn('ValueError', record['detail'])
        run.assert_not_called()

    def test_verified_update_is_committed_and_pushed(self):
        self.build_info()
        record, run = self.release(self.fake_command())
        self.assertEqual(record, {'status': 'submitted', 'commit': 'abc123', 'branch':'feat/weekly-2026-12-19', 'origin': ORIGIN, 'date': '2026-12-19',
                                  'files': dict.fromkeys(('site/src/data/weekly-readings.json', 'site/src/assets/youtube/abcdefghijk.jpg'), 'blob123'),
                                  'pr':'https://github.com/daishiman/senpai-lab/pull/1',
                                  'detail': '検証済みの更新をPRに送信しました。CIが合格したmainの配信結果を監視します。'})
        calls = [c.args[0] for c in run.call_args_list]
        self.assertEqual(calls[0], ['git','switch','-c','feat/weekly-2026-12-19'])
        self.assertEqual(calls[1], ['git', 'add', '--', 'site/src/data/weekly-readings.json', 'site/src/assets/youtube/abcdefghijk.jpg'])
        self.assertEqual(calls[2][:2], ['git', 'commit'])
        self.assertEqual(calls[3], ['git', 'push', '-u', 'origin', 'feat/weekly-2026-12-19'])
        self.assertEqual(calls[4], ['git','switch','main'])

    def reviewed_overrides(self, **fields):
        """説明文だけを検収した回の、記録と書き換え済みのファイル。"""
        after = {'/services/': {'description': '仕事の流れを聞いて進めます。'}}
        (self.root / release_mod.SEO_FILE).write_text(json.dumps(after))
        status = self.history / 'improvements/2026-12-19/status.json'
        status.parent.mkdir(parents=True, exist_ok=True)
        status.write_text(json.dumps({'status': 'updated', 'origin': ORIGIN, 'path': '/services/', 'before': None, 'after': after['/services/'],
                                      'output_version': release_mod.owner_interview.fingerprint(after), **fields}))
        return after

    def test_daily_release_stops_when_another_page_or_field_also_changed(self):
        self.build_info()
        day = date(2026, 12, 19)
        path = release_mod.daily_release_path(self.history, day)
        after = self.reviewed_overrides()
        file = self.root / release_mod.SEO_FILE
        old = '{"/": {"title": "題名"}, "/services/": {"cta": "相談"}}'
        fingerprint = release_mod.owner_interview.fingerprint
        cases = {'別のページ': ({**after, '/': {'title': '別の題名'}}, {}, '{}'), '別の項目': ({'/services/': {**after['/services/'], 'title': '題名'}}, {}, '{}'),
                 '消えた設定': (after, {}, old), '版の違い': (after, {'output_version': 'x'}, '{}'), '検収前': (after, {'status': 'pending'}, '{}'),
                 '相談ボタン': ({'/services/': {'cta': '相談する'}}, {'after': {'cta': '相談する'}}, '{}'),
                 '料金': ({'/services/': {'description': '料金は無料です'}}, {'after': {'description': '料金は無料です'}}, '{}')}
        for name, (text, fields, base) in cases.items():
            self.reviewed_overrides(**{'output_version': fingerprint(text), **fields})
            file.write_text(json.dumps(text))
            command = self.fake_command({('git', 'status'): f' M {release_mod.SEO_FILE}'})
            with self.subTest(name=name), redirect_stdout(io.StringIO()), patch.object(release_mod, 'command', side_effect=command), \
                    patch.object(release_mod.subprocess, 'check_output', return_value=base), patch.object(release_mod.subprocess, 'run') as run:
                release_mod.release(True, ORIGIN, day, daily=True)
                record = json.loads(path.read_text())
                self.assertEqual((record['status'], run.called), ('pending', False))
                self.assertNotIn('branch', record)

    def test_daily_release_is_separate_and_preserves_weekly(self):
        self.build_info()
        day=date(2026,12,19)
        self.reviewed_overrides()
        path=release_mod.daily_release_path(self.history,day)
        status=' M site/src/data/seo-overrides.json'
        with patch.object(release_mod,'command',side_effect=self.fake_command(dict([(('git','status'),status)]))),patch.object(release_mod.subprocess,'check_output',return_value='{}'),patch.object(release_mod.subprocess,'run') as run:
            release_mod.release(True,ORIGIN,day,daily=True)
        record=json.loads(path.read_text());self.assertEqual(record['branch'],'feat/daily-2026-12-19');self.assertEqual(record['status'],'submitted');self.assertEqual(record['origin'],ORIGIN)
        self.assertFalse((self.history/'releases/2026-12-19.json').exists());self.assertIn(['git','add','--','site/src/data/seo-overrides.json'],[call.args[0] for call in run.call_args_list])
        with patch.object(release_mod,'command',side_effect=self.fake_command()),patch.object(release_mod.subprocess,'run') as run:
            release_mod.release(True,ORIGIN,day,daily=True)
        self.assertEqual(json.loads(path.read_text())['status'],'pending');run.assert_not_called()

    def test_daily_body_change_is_committed_only_when_it_is_the_reviewed_sentence(self):
        self.build_info()
        day, site = date(2026, 12, 19), self.root / release_mod.SITE_FILE
        base = json.dumps({'services': [{'slug': 'workflows', 'price': '月額5万円', 'description': '繰り返しの作業がある'}]}, ensure_ascii=False)
        reviewed = base.replace('繰り返しの作業がある', '繰り返しの作業があるので見直したい')
        site.parent.mkdir(parents=True, exist_ok=True)
        status = self.history / 'improvements/2026-12-19/status.json'
        status.parent.mkdir(parents=True, exist_ok=True)
        status.write_text(json.dumps({'status': 'updated', 'origin': ORIGIN, 'path': '/services/workflows/', 'place': 'services.workflows.description',
                                      'before': {'body': '繰り返しの作業がある'}, 'after': {'body': '繰り返しの作業があるので見直したい'},
                                      'output_version': release_mod.owner_interview.fingerprint(json.loads(reviewed))}))
        path = release_mod.daily_release_path(self.history, day)
        other = '\n M site/src/data/seo-overrides.json'
        for text, also, expected in ((reviewed.replace('5万円', '3万円'), '', 'pending'), (reviewed, other, 'pending'), (reviewed, '', 'submitted')):
            site.write_text(text)
            command = self.fake_command({('git', 'status'): f' M {release_mod.SITE_FILE}{also}'})
            with self.subTest(expected=expected, also=also), redirect_stdout(io.StringIO()), patch.object(release_mod, 'command', side_effect=command), \
                    patch.object(release_mod.subprocess, 'check_output', return_value=base) as original, patch.object(release_mod.subprocess, 'run') as run:
                release_mod.release(True, ORIGIN, day, daily=True)
                record = json.loads(path.read_text())
                self.assertEqual((record['status'], run.called), (expected, expected == 'submitted'))
        self.assertEqual(original.call_args.args[0], ['git', 'show', f'abc123:{release_mod.SITE_FILE}'])
        self.assertEqual((record['file'], release_mod.daily_file(record)), (release_mod.SITE_FILE, release_mod.SITE_FILE))
        self.assertIn(['git', 'add', '--', release_mod.SITE_FILE], [call.args[0] for call in run.call_args_list])

    def test_push_failure_keeps_the_commit_to_send_later(self):
        self.build_info()

        def run(cmd, **kwargs):
            if cmd[:2] == ['git', 'push']:
                raise subprocess.CalledProcessError(128, cmd)
            return MagicMock(returncode=0)

        record, run_mock = self.release(self.fake_command(), MagicMock(side_effect=run))
        self.assertEqual((record['status'], record['commit'], record['branch']), ('awaiting_push', 'abc123', 'feat/weekly-2026-12-19'))
        self.assertIn('CalledProcessError', record['detail'])
        self.assertEqual(run_mock.call_count, 4)


if __name__ == '__main__':
    unittest.main()
