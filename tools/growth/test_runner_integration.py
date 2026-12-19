"""プラグイン入口 scripts/run.py（collect・weekly・status）と release の主要分岐の回帰テスト。

外部ネットワーク・認証・課金・AI呼出・git/gh・launchctl・実ユーザーデータ（~/.senpai-lab）は
すべて一時ディレクトリと mock に置き換える。subprocess.Popen を例外化し、mock漏れを検出する。
"""

from contextlib import ExitStack, redirect_stdout
from datetime import date, datetime
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import types
import unittest
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

GROWTH = Path(__file__).resolve().parent
REPO = GROWTH.parents[1]
if str(GROWTH) not in sys.path:
    sys.path.insert(0, str(GROWTH))

import insights  # noqa: E402
import knowledge  # noqa: E402
import monitor_common  # noqa: E402
import release as release_mod  # noqa: E402
import search_visibility  # noqa: E402

RUN_PY = REPO / 'plugins/senpai-lab-growth/scripts/run.py'
SKILL = REPO / 'plugins/senpai-lab-growth/skills/run-maintain-site/SKILL.md'
ORIGIN = 'https://senpai-lab.com'
JST = ZoneInfo('Asia/Tokyo')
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


class Sandbox(unittest.TestCase):
    """一時ルート・一時PRIVATE・一時HISTORYを用意し、外部プロセスを禁止する。"""

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = Path(self.stack.enter_context(TemporaryDirectory())).resolve()
        self.root = tmp / 'repo'
        (self.root / 'site/src/data').mkdir(parents=True)
        (self.root / 'site/src/data/site.json').write_text('{}')
        self.private = tmp / 'private'
        self.private.mkdir()
        self.history = self.root / 'knowledge/local'  # 本番同様 repo-root 配下
        self.stack.enter_context(patch.object(monitor_common, 'PRIVATE', self.private))
        self.stack.enter_context(patch.object(knowledge, 'HISTORY', self.history))
        self.stack.enter_context(patch.object(release_mod, 'HISTORY', self.history))
        self.stack.enter_context(patch.object(release_mod, 'ROOT', self.root))
        self.real_visibility_collect = search_visibility.collect
        self.visibility = self.stack.enter_context(patch.object(search_visibility, 'collect', return_value={
            'status': 'not_configured', 'detail': 'Search Consoleの接続待ち'}))
        self.stack.enter_context(patch('subprocess.Popen', side_effect=forbid_process))
        # 配線の検証に優先度の式は関係しないため、影響度だけで並べる。
        self.stack.enter_context(patch.object(insights, 'score', side_effect=lambda item: item['impact'] * 100))
        self.stack.enter_context(patch.object(sys, 'path', list(sys.path)))
        self.stack.enter_context(patch.object(sys, 'argv', ['run.py']))
        self.run_mod = load_run()
        self.stack.enter_context(patch.object(self.run_mod, 'datetime', FixedDatetime))

    def config(self, **settings):
        (self.private / 'analytics.json').write_text(json.dumps(settings))

    def main(self, *argv):
        out = io.StringIO()
        with patch.object(sys, 'argv', ['run.py', '--repo-root', str(self.root), *argv]), redirect_stdout(out):
            code = self.run_mod.main()
        return code, out.getvalue()

    def read(self, relative):
        return json.loads((self.history / relative).read_text())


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
        for word in ('collect', 'weekly --vault', '--prepare-only', 'status', '--repo-root'):
            self.assertIn(word, text)


class EntryPointTest(Sandbox):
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
        self.assertEqual(out.count('初回実行待ち'), 5)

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

    def test_daily_failure_skips_backfill_and_keeps_history(self):
        self.config(ga_property='p')
        with patch('subprocess.call', return_value=1) as call:
            code, _ = self.main('collect')
        self.assertEqual(code, 1)
        self.assertEqual(call.call_count, 1)
        record = self.read('collection/2026-12-19.json')
        self.assertEqual(record['exit_code'], 1)
        self.assertEqual(record['detail'], '取得失敗・既存記録を保持')
        self.visibility.assert_called_once_with({'ga_property': 'p'}, FIXED_NOW.date(), history=self.history)

    def test_daily_inspection_is_recorded_before_admin_summary(self):
        self.config(ga_property='p', search_property='sc-domain:senpai-lab.com')
        self.visibility.side_effect = self.real_visibility_collect
        observation = {'date': FIXED_NOW.date().isoformat(), 'origin': ORIGIN, 'status': 'warning',
                       'detail': 'Google登録 0/24ページ・サイトマップ未登録', 'indexed_count': 0,
                       'total': 24, 'sitemap_registered': False, 'checks': []}
        with patch('subprocess.call', return_value=0), patch.object(search_visibility, 'observe', return_value=observation), \
                patch('admin_analytics.sync', return_value=True) as sync:
            self.assertEqual(self.main('collect')[0], 0)
        self.assertEqual(self.read('search-visibility/2026-12-19.json'), observation)
        summary = sync.call_args.args[7]['aio']['search_visibility']
        self.assertEqual(summary['indexed_count'], 0)
        self.assertFalse(summary['sitemap_registered'])

    def test_visibility_failure_does_not_discard_access_collection(self):
        self.config(ga_property='p')
        self.visibility.side_effect = OSError('private-error-fixture')
        with patch('subprocess.call', return_value=0):
            code, out = self.main('collect')
        self.assertEqual(code, 0)
        self.assertIn('公開状態の点検記録に失敗しました', out)
        self.assertNotIn('private-error-fixture', out)
        self.assertEqual(self.read('collection/2026-12-19.json')['exit_code'], 0)

    def test_backfill_stops_at_first_failure(self):
        self.config(ga_property='p')
        with patch('subprocess.call', side_effect=[0, 0, 3]) as call:
            code, _ = self.main('collect')
        self.assertEqual(code, 3)
        self.assertEqual(call.call_count, 3)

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
        self.assertEqual(record['exit_code'], 1)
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

    def test_insight_failure_keeps_basic_admin_sync(self):
        with patch('subprocess.call', return_value=0), patch('admin_analytics.sync', return_value=True) as sync, \
                patch.object(insights, 'build', side_effect=ValueError('broken')):
            code, out = self.main('collect')
        self.assertEqual(code, 0)
        self.assertIsNone(sync.call_args.args[7])
        self.assertIn('次の施策の統合に失敗しました', out)
        self.assertIsNone(self.read('collection/2026-12-19.json')['insights'])
        with patch.object(insights, 'build', side_effect=ValueError('broken')):
            self.assertEqual(self.main('insights')[0], 1)

    def test_daily_gmail_notification_is_explicit_config_and_receives_result(self):
        self.config(ga_property='p', gmail_daily_notification=True)
        with patch('subprocess.call', return_value=0), patch('analytics_mail.notify') as notify:
            self.assertEqual(self.main('collect')[0], 0)
        notify.assert_called_once()
        self.assertEqual(notify.call_args.args[:3], (self.private, FIXED_NOW.date(), '集計・期間比較完了'))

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


class WeeklyTest(Sandbox):
    def setUp(self):
        super().setUp()
        self.improve = types.ModuleType('improve')
        self.improve.run = MagicMock()
        self.stack.enter_context(patch.dict(sys.modules, {'improve': self.improve}))
        self.clean = self.stack.enter_context(patch.object(release_mod, 'clean_start', return_value=True))
        self.release = self.stack.enter_context(patch.object(release_mod, 'release'))
        self.aio = self.stack.enter_context(patch('aio_observations.observe_week', return_value=True))
        self.ai = self.stack.enter_context(patch.object(insights, 'ai_analysis', return_value={'status': 'pending'}))

    def test_prepare_only_never_releases(self):
        with patch('subprocess.call', return_value=0) as call:
            code, _ = self.main('weekly', '--vault', '/vault', '--prepare-only', '--as-of', '2026-12-14')
        self.assertEqual(code, 0)
        cmd = call.call_args.args[0]
        self.assertTrue(cmd[1].endswith('tools/publishing/weekly_readings.py'))
        self.assertEqual(cmd[2:], ['--vault', '/vault', '--prepare-only', '--as-of', '2026-12-14'])
        self.improve.run.assert_called_once_with(ORIGIN, date(2026, 12, 13), prepare_only=True)
        self.release.assert_not_called()

    def test_success_releases_with_clean_state_measured_before_run(self):
        (self.private / 'weekly-readings.json').write_text('{"ai_enabled": true, "auto_reload_off_confirmed": true}')
        def verified_update(*args, **kwargs):
            (self.root / 'site/src/data/weekly-readings.json').write_text('[]')
            return 0
        with patch('subprocess.call', side_effect=verified_update):
            code, _ = self.main('weekly', '--vault', '/vault')
        self.assertEqual(code, 0)
        self.clean.assert_called_once()
        self.improve.run.assert_called_once_with(ORIGIN, date(2026, 12, 13), prepare_only=False)
        self.release.assert_called_once_with(True, ORIGIN, date(2026, 12, 19))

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
        self.improve.run.assert_called_once_with(ORIGIN, date(2026, 12, 13), prepare_only=True)
        self.release.assert_not_called()

    def test_unconfirmed_billing_cannot_release_even_if_data_changed(self):
        def update(*args, **kwargs):
            (self.root / 'site/src/data/weekly-readings.json').write_text('[]')
            return 0
        with patch('subprocess.call', side_effect=update):
            code, _ = self.main('weekly', '--vault', '/vault')
        self.assertEqual(code, 0)
        self.improve.run.assert_called_once_with(ORIGIN, date(2026, 12, 13), prepare_only=True)
        self.release.assert_not_called()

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
        self.assertNotIn('signals', kept)
        self.assertEqual(self.read('readings/2026-12-07/sources.json'),
                         {'start': None, 'end': None, 'sources': [], 'candidates': [], 'missing': []})
        ai.assert_called_once()
        self.assertFalse(ai.call_args.kwargs.get('use_ai', True))
        self.assertEqual(self.read('readings/2026-12-14/review/result.json'), {'passed': True})
        self.assertFalse((self.history / 'readings/notes').exists())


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
        self.assertEqual(record, {'status': 'submitted', 'commit': 'abc123', 'branch':'feat/weekly-2026-12-19',
                                  'pr':'https://github.com/daishiman/senpai-lab/pull/1',
                                  'detail': '検証済みの更新をPRに送信しました。CIが合格したmainの配信結果を監視します。'})
        calls = [c.args[0] for c in run.call_args_list]
        self.assertEqual(calls[0], ['git','switch','-c','feat/weekly-2026-12-19'])
        self.assertEqual(calls[1], ['git', 'add', '--', 'site/src/data/weekly-readings.json', 'site/src/assets/youtube/abcdefghijk.jpg'])
        self.assertEqual(calls[2][:2], ['git', 'commit'])
        self.assertEqual(calls[3], ['git', 'push', '-u', 'origin', 'feat/weekly-2026-12-19'])
        self.assertEqual(calls[4], ['git','switch','main'])

    def test_push_failure_keeps_local_commit_pending(self):
        self.build_info()

        def run(cmd, **kwargs):
            if cmd[:2] == ['git', 'push']:
                raise subprocess.CalledProcessError(128, cmd)
            return MagicMock(returncode=0)

        record, run_mock = self.release(self.fake_command(), MagicMock(side_effect=run))
        self.assertEqual(record['status'], 'pending')
        self.assertIn('CalledProcessError', record['detail'])
        self.assertEqual(run_mock.call_count, 4)


if __name__ == '__main__':
    unittest.main()
