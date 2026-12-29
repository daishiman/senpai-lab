"""週次・計測・隔離レビューの監視フローを外部接続なしで確認する。"""

from contextlib import ExitStack, redirect_stdout, redirect_stderr
from datetime import datetime, timedelta
import io
import json
import os
from pathlib import Path
import plistlib
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import ai_review
import monitor
from monitor_common import Check, JST


NOW = datetime(2026, 12, 21, 12, 0, tzinfo=JST)
ORIGIN = "https://example.invalid"
AI_SETTINGS = {"ai_enabled": True, "auto_reload_off_confirmed": True}


class IsolatedTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.directory = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.root = self.directory / "source"
        self.private = self.directory / "private"
        self.folder = self.private / "monitoring"
        self.root.mkdir()
        self.folder.mkdir(parents=True)
        for module in ("monitor", "monitor_common"):
            self.stack.enter_context(patch(f"{module}.ROOT", self.root))
            self.stack.enter_context(patch(f"{module}.PRIVATE", self.private))
        self.stack.enter_context(patch("monitor.FOLDER", self.folder))
        self.stack.enter_context(patch("ai_review.PRIVATE", self.private))
        # 想定外の外部コマンド・ネットワークアクセスもテスト失敗にする。
        self.run_command = self.stack.enter_context(patch("subprocess.run", side_effect=AssertionError("外部コマンド禁止")))
        self.check_output = self.stack.enter_context(patch("subprocess.check_output", side_effect=AssertionError("外部コマンド禁止")))
        self.popen = self.stack.enter_context(patch("subprocess.Popen", side_effect=AssertionError("外部プロセス禁止")))
        self.stack.enter_context(patch("socket.socket", side_effect=AssertionError("実ネットワーク禁止")))
        self.stack.enter_context(patch("socket.create_connection", side_effect=AssertionError("実ネットワーク禁止")))
        self.stack.enter_context(redirect_stdout(io.StringIO()))

    def write_json(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def read_json(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def assert_check(self, result, status, detail):
        self.assertEqual(result.status, status, result)
        self.assertIn(detail, result.detail)


class WeeklyAndGrowthTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.job = self.stack.enter_context(patch("monitor.launch_job", return_value=("not running", 0)))
        self.config = self.private / "weekly-readings.json"
        self.report = self.private / "weekly-readings" / NOW.date().isoformat() / "status.json"

    def test_weekly_registration_and_execution_states(self):
        self.assert_check(monitor.weekly_readings_check(NOW), "pending", "設定待ち")
        self.job.assert_not_called()
        self.write_json(self.config, AI_SETTINGS)
        for job, status, detail in (
            ((None, None), "fail", "登録されていません"),
            (("running", 0), "running", "実行中"),
            (("not running", 7), "fail", "終了コード 7"),
            (("not running", None), "pending", "初回"),
            (("not running", 0), "pending", "初回"),
        ):
            with self.subTest(job=job):
                self.job.return_value = job
                self.assert_check(monitor.weekly_readings_check(NOW), status, detail)
                self.job.assert_called_with("jp.senpai-lab.weekly-readings")

    def test_weekly_evaluation_and_cost_conditions(self):
        for settings, recorded, status, detail in (
            (AI_SETTINGS, "completed", "ok", "照合結果"),
            (AI_SETTINGS, "pending", "pending", "照合結果"),
            (AI_SETTINGS, "failed", "fail", "照合結果"),
            (AI_SETTINGS, "rejected", "warning", "掲載を見送り"),
            ({"ai_enabled": True}, "completed", "pending", "費用条件確認待ち"),
            ({"ai_enabled": "true", "auto_reload_off_confirmed": True}, "completed", "pending", "費用条件確認待ち"),
        ):
            with self.subTest(settings=settings, recorded=recorded):
                self.write_json(self.config, settings)
                self.write_json(self.report, {"status": recorded, "detail": "照合結果"})
                self.assert_check(monitor.weekly_readings_check(NOW), status, detail)

    def test_weekly_split_review_is_a_publication_hold_only_after_a_clean_run(self):
        from open_items import AI_WAIT
        self.write_json(self.config, AI_SETTINGS)
        stamp = NOW.isoformat()
        self.write_json(self.report, {'status': 'pending', 'pending_reason': AI_WAIT, 'detail': '意見が分かれた',
                                      'review_disagreement': True, 'attempts': 2, 'recorded_at': stamp})
        with patch('article_queue.confirmed_split', return_value=True):
            result = monitor.weekly_readings_check(NOW)
        self.assert_check(result, 'pending', '公開保留')
        self.assertIn('次回に再評価', result.detail)
        # 処理の記録だけでは、別の段階で起きた過去の障害を完了扱いにできない。
        self.assertEqual((result.reason, result.evidence_at), ('', ''))
        self.write_json(self.report, {**self.read_json(self.report), 'attempts': 3})
        with patch('article_queue.confirmed_split', return_value=True):
            self.assert_check(monitor.weekly_readings_check(NOW), 'pending', '本人による原稿の再確認待ち')
        self.job.return_value = ('not running', 1)
        self.assert_check(monitor.weekly_readings_check(NOW), 'fail', '終了コード 1')

    def test_clean_negative_review_waits_for_revision_but_does_not_clear_an_error(self):
        self.write_json(self.config, AI_SETTINGS)
        self.write_json(self.report, {'status': 'rejected', 'detail': '評価終了'})
        with patch('article_queue.confirmed_return', return_value=True):
            self.assert_check(monitor.weekly_readings_check(NOW), 'pending', '再承認')
            self.job.return_value = ('not running', 1)
            self.assert_check(monitor.weekly_readings_check(NOW), 'fail', '終了コード 1')

    def test_weekly_owner_wait_is_labelled_but_job_failure_wins(self):
        self.write_json(self.config, AI_SETTINGS)
        identity = "a" * 64
        interview = self.root / f"knowledge/local/owner-interviews/{identity}.json"
        record = {"status": "pending", "detail": "公開範囲の確認", "interview_id": identity,
                  "pending_reason": "owner_confirmation", "recorded_at": "2026-12-20T08:00:00+09:00"}
        waiting = {"id": identity, "kind": "weekly-article", "target": self.report.parent.name, "status": "pending", "questions": {}, "answers": {}}

        def reason(code=0, interview_record=waiting, **changes):
            self.job.return_value = ("not running", code)
            self.write_json(interview, interview_record)
            self.write_json(self.report, {**record, **changes})
            return monitor.weekly_readings_check(NOW)

        check = reason()
        self.assert_check(check, "pending", "本人の確認待ち")
        self.assertEqual((check.reason, check.evidence_at), ("owner_confirmation", record["recorded_at"]))
        # 識別子だけ・費用条件の待ち・不正な識別子・取り下げ済み・別の対象や種類・状態の欠落・終了コード不明は、本人待ちと見なさない。
        for case in ({"pending_reason": None}, {"pending_reason": "cost"}, {"interview_id": 1}, {"interview_id": "b" * 64},
                     {"interview_record": {**waiting, "status": "dismissed"}}, {"interview_record": {**waiting, "target": "2026-12-14"}},
                     {"interview_record": {**waiting, "kind": "daily-copy"}}, {"interview_record": {**waiting, "status": None}}, {"code": None}):
            with self.subTest(case=case):
                check = reason(**case)
                self.assertEqual((check.status, check.reason), ("pending", ""))
        self.assert_check(reason(code=1), "fail", "終了コード 1")

    def test_missing_period_becomes_failure_at_noon_of_the_editorial_day(self):
        self.write_json(self.config, AI_SETTINGS)
        old = self.report.parent.parent / "2026-12-14/status.json"
        self.write_json(old, {"status": "completed", "detail": "前の期間の結果"})

        def written(at):
            os.utime(old, (at.timestamp(),) * 2)
        written(NOW - timedelta(days=7))
        self.assert_check(monitor.weekly_readings_check(NOW - timedelta(minutes=1)), "ok", "前の期間")
        self.assert_check(monitor.weekly_readings_check(NOW), "fail", "2026-12-21まで")
        self.assert_check(monitor.weekly_readings_check(NOW + timedelta(days=1)), "fail", "2026-12-21まで")
        # 予定日に前の期間の原稿を扱った日は、次の日の正午まで待つ。
        written(NOW - timedelta(hours=3))
        self.assert_check(monitor.weekly_readings_check(NOW), "ok", "前の期間")
        self.assert_check(monitor.weekly_readings_check(NOW + timedelta(days=1)), "fail", "2026-12-21まで")
        self.write_json(self.report, {"status": "completed", "detail": "今回の結果"})
        self.assert_check(monitor.weekly_readings_check(NOW), "ok", "今回の結果")
        # 編集予定日は3日ごと。月曜でなくても、次の期間の記録がなければ知らせる。
        os.utime(self.report, (NOW.timestamp(),) * 2)
        thursday = NOW + timedelta(days=3)
        self.assert_check(monitor.weekly_readings_check(thursday - timedelta(hours=1)), "ok", "今回の結果")
        self.assert_check(monitor.weekly_readings_check(thursday), "fail", "2026-12-24まで")

    def test_weekly_corrupt_config_and_report(self):
        self.config.write_text("{", encoding="utf-8")
        self.assert_check(monitor.weekly_readings_check(NOW), "fail", "記録を確認できません")
        self.job.assert_not_called()
        self.write_json(self.config, AI_SETTINGS)
        self.write_json(self.report, {"detail": "状態欠落"})
        self.assert_check(monitor.weekly_readings_check(NOW), "fail", "記録を確認できません")
        self.report.write_text("破損", encoding="utf-8")
        self.assert_check(monitor.weekly_readings_check(NOW), "fail", "記録を確認できません")
        self.job.side_effect = subprocess.TimeoutExpired("launchctl", 5)
        self.assert_check(monitor.weekly_readings_check(NOW), "fail", "記録を確認できません")

    def test_growth_uses_only_the_latest_collection(self):
        folder = self.root / "knowledge/local"
        collection = folder / "collection/2026-12-21.json"
        self.assert_check(monitor.growth_check(), "pending", "初回")
        # 以前の週次改善・週次観測の記録は、今の状態の判断に使わない。
        self.write_json(folder / "improvements/2026-12-14/status.json", {"status": "failed", "detail": "旧障害"})
        self.write_json(folder / "aio/2026-12-14/status.json", {"status": "warning", "detail": "旧観測"})
        self.write_json(collection.with_name("2026-12-20.json"), {"exit_code": 1, "detail": "旧障害"})
        for code, configured, status in ((0, True, "ok"), (0, False, "pending"), (1, True, "fail")):
            with self.subTest(code=code, configured=configured):
                self.write_json(collection, {"exit_code": code, "configured": configured, "detail": "新集計"})
                check = monitor.growth_check()
                self.assertEqual((check.status, check.detail), (status, "新集計"))

    def test_growth_corrupt_latest_record_is_not_masked_by_old_success(self):
        folder = self.root / "knowledge/local"
        self.write_json(folder / "collection/2026-12-20.json", {"exit_code": 0, "configured": True, "detail": "正常"})
        newest = folder / "collection/2026-12-21.json"
        newest.write_text("{", encoding="utf-8")
        self.assert_check(monitor.growth_check(), "fail", "記録を確認できません")
        self.write_json(newest, {"configured": True})
        self.assert_check(monitor.growth_check(), "fail", "記録を確認できません")


class EditorialSourceTest(IsolatedTest):
    """監視と日次更新が別のコピーで動いていても、更新した側の一覧で鮮度を見る。"""

    PROFILES = {"youtube": "https://example.invalid/youtube", "note": "https://example.invalid/note"}

    def setUp(self):
        super().setUp()
        self.updated = self.directory / "updated"
        self.agent = self.directory / "Library/LaunchAgents/jp.senpai-lab.editorial.plist"
        self.agent.parent.mkdir(parents=True)
        for root, age in ((self.root, 72), (self.updated, 3)):
            posts = [{"publishedAt": (NOW - timedelta(hours=age)).isoformat()}]
            (root / "site/src/data").mkdir(parents=True)
            (root / "site/src/data/publishing.json").write_text(json.dumps({"sources": self.PROFILES, "youtube": posts, "note": posts}))
        self.stack.enter_context(patch("pathlib.Path.home", return_value=self.directory))
        self.stack.enter_context(patch("monitor.job_check", return_value=Check("editorial", "発信", "ok", "正常")))
        self.stack.enter_context(patch("importlib.import_module", return_value=MagicMock(publication_profiles=lambda: self.PROFILES)))

    def test_freshness_is_read_from_the_folder_the_update_job_writes(self):
        self.agent.write_bytes(plistlib.dumps({"WorkingDirectory": str(self.updated)}))
        self.assertEqual(monitor.editorial_check(NOW, {}).status, "ok")

    def test_unreadable_registration_falls_back_to_this_folder(self):
        for body in (None, b"broken", b"<?xml version='1.0'?><plist><dict>", plistlib.dumps({"Label": "x"})):
            with self.subTest(body=body):
                self.agent.unlink(missing_ok=True)
                if body is not None:
                    self.agent.write_bytes(body)
                self.assertEqual(monitor.editorial_check(NOW, {}).status, "warning")


class AnalyticsFlowTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.job = self.stack.enter_context(patch("monitor.launch_job", return_value=("not running", 0)))
        self.config = self.private / "analytics.json"
        self.log = self.private / "アクセス日次集計.log"
        self.output = self.directory / "reports"
        self.output.mkdir()
        self.settings = {"origin": ORIGIN, "output_dir": str(self.output), "ga_property": "123", "search_property": ORIGIN}
        self.log.write_text("集計終了", encoding="utf-8")
        self.set_age(self.log, 1)

    def set_age(self, path, hours):
        timestamp = (NOW - timedelta(hours=hours)).timestamp()
        os.utime(path, (timestamp, timestamp))

    def configure(self, settings=None, age=1):
        self.write_json(self.config, self.settings if settings is None else settings)
        self.set_age(self.config, age)

    def report(self, day, label, origin=ORIGIN, heading=None):
        path = self.output / f"日次 - {day} - {label}.md"
        path.write_text(f"# 集計 {heading or day}\n\n対象 {origin}\n", encoding="utf-8")
        self.set_age(path, 0)
        return path

    def check_analytics(self, previous=False, now=NOW):
        return monitor.analytics_check(now, {}, previous, ORIGIN)

    def test_analytics_running_timeout_and_job_recovery(self):
        self.configure()
        running = {}
        self.job.return_value = ("running", 0)
        self.assert_check(monitor.analytics_check(NOW, running, False, ORIGIN), "running", "実行中")
        self.assertEqual(running["analytics"], NOW.isoformat())
        self.assert_check(monitor.analytics_check(NOW + timedelta(hours=2), running, False, ORIGIN), "running", "実行中")
        self.assert_check(monitor.analytics_check(NOW + timedelta(hours=2, minutes=1), running, False, ORIGIN), "fail", "2時間以上")
        self.job.return_value = ("not running", 3)
        self.assert_check(monitor.analytics_check(NOW, running, False, ORIGIN), "fail", "終了コード 3")
        self.assertNotIn("analytics", running)

    def test_analytics_config_disappearance_and_job_failures(self):
        self.assert_check(self.check_analytics(), "pending", "接続設定未登録")
        self.assert_check(self.check_analytics(True), "fail", "以前の接続設定")
        self.configure()
        for job, status, detail in (
            ((None, None), "fail", "登録されていません"),
            (("not running", None), "pending", "初回実行待ち"),
        ):
            with self.subTest(job=job):
                self.job.return_value = job
                self.assert_check(self.check_analytics(), status, detail)
        self.job.side_effect = subprocess.TimeoutExpired("launchctl", 5)
        self.assert_check(self.check_analytics(), "fail", "状態を確認できません")

    def test_analytics_absent_and_old_logs(self):
        self.configure()
        self.set_age(self.log, 33)
        self.assert_check(self.check_analytics(), "fail", "32時間")
        self.log.unlink()
        self.assert_check(self.check_analytics(), "fail", "32時間")

    def test_analytics_all_reports_and_partial_connection(self):
        self.configure()
        ga = NOW.date() - timedelta(days=1)
        search = NOW.date() - timedelta(days=4)  # 日本時間の正午は米国西海岸では前日
        self.report(ga, "senpai-labアクセス分析")
        self.report(search, f"Search Console（{monitor.SEARCH}）")
        self.assert_check(self.check_analytics(), "pending", monitor.SEARCH_AI)
        self.report(search, f"Search Console（{monitor.SEARCH_AI}）")
        self.assert_check(self.check_analytics(), "pending", monitor.SEARCH_QUERIES)
        self.report(search, f"Search Console（{monitor.SEARCH_QUERIES}）")
        self.assert_check(self.check_analytics(), "ok", "4項目")
        self.configure({**self.settings, "search_property": ""})
        self.assert_check(self.check_analytics(True), "pending", "一部未接続")
        self.configure({**self.settings, "ga_property": "", "search_property": ""})
        self.assert_check(self.check_analytics(), "pending", "プロパティが未設定")

    def test_analytics_missing_reports_fail_after_grace_or_previous_success(self):
        self.configure()
        ga = NOW.date() - timedelta(days=1)
        label = "senpai-labアクセス分析"
        self.report(ga - timedelta(days=3), label)
        self.report(ga + timedelta(days=1), label)
        self.report(ga, label, "https://other.invalid")
        self.assert_check(self.check_analytics(), "pending", label)
        self.assert_check(self.check_analytics(True), "fail", label)
        self.set_age(self.config, 32)
        self.assert_check(self.check_analytics(), "fail", label)
        self.report(ga, label, heading="別日付")
        self.assert_check(self.check_analytics(), "fail", label)
        (self.output / f"日次 - 無効 - {label}.md").touch()
        (self.output / f"日次 - {ga} - {label}.md").write_text("", encoding="utf-8")
        self.assert_check(self.check_analytics(), "fail", label)

    def test_analytics_due_time_accepts_yesterdays_result_only_before_grace(self):
        self.configure({**self.settings, "search_property": ""}, age=37)
        self.report(NOW.date() - timedelta(days=2), "senpai-labアクセス分析")
        self.assert_check(self.check_analytics(now=NOW.replace(hour=7, minute=59)), "pending", "一部未接続")
        self.assert_check(self.check_analytics(now=NOW.replace(hour=8, minute=0)), "fail", "日次集計がありません")

    def test_analytics_corrupt_config_and_unsafe_output(self):
        self.configure({**self.settings, "output_dir": str(self.root)})
        self.assert_check(self.check_analytics(), "fail", "設定・保存先")
        self.configure({"origin": ORIGIN})
        self.assert_check(self.check_analytics(), "fail", "設定・保存先")
        self.config.write_text("{", encoding="utf-8")
        self.assert_check(self.check_analytics(), "fail", "設定・保存先")


class MonitorOrchestrationTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.site_config = self.root / "site/src/data/site.json"
        self.write_json(self.site_config, {"brand": "テスト"})
        self.settings = {"origin": ORIGIN, "repo": "test/repo", **AI_SETTINGS}
        self.public = self.stack.enter_context(patch("monitor.public_check", return_value=(Check("public", "公開", "ok", "確認済み"), True)))
        self.released = self.stack.enter_context(patch("monitor.released_config", return_value={"brand": "配信済み"}))
        self.checks = {}
        for name, key in (("local_check", "local"), ("github_check", "ci"), ("disk_check", "disk"),
                          ("editorial_check", "editorial"), ("weekly_readings_check", "weekly-readings"),
                          ("analytics_check", "analytics"), ("search_check", "search"), ("growth_check", "growth"), ("browser_check", "browser")):
            self.checks[key] = self.stack.enter_context(patch(f"monitor.{name}", return_value=Check(key, key, "ok", "正常")))
        self.notify = self.stack.enter_context(patch("monitor.notify"))
        self.review = self.stack.enter_context(patch("ai_review.review", return_value={"status": "completed", "detail": "隔離レビュー完了"}))
        self.state_file = self.folder / "state.json"

    def check_report(self, key, status, detail):
        report = self.read_json(self.folder / "latest.json")
        item = next(item for item in report["checks"] if item["key"] == key)
        self.assertEqual(item["status"], status, item)
        self.assertIn(detail, item["detail"])
        return report

    def test_report_only_records_failures_without_actions(self):
        self.write_json(self.state_file, {"previously_live": True})
        self.public.side_effect = OSError("接続異常")
        self.checks["growth"].side_effect = RuntimeError("集計異常")
        self.checks["analytics"].return_value = Check("analytics", "計測", "fail", "前回の終了コード 1")
        before = self.state_file.read_bytes()
        self.assertEqual(monitor.run_monitor(self.settings, True, self.folder, NOW), 1)
        self.check_report("public", "fail", "OSError")
        self.check_report("growth", "fail", "RuntimeError")
        self.check_report("browser", "ok", "正常")
        self.assertEqual(self.state_file.read_bytes(), before)
        self.assertFalse((self.folder / "heartbeat.json").exists())
        self.review.assert_not_called()
        self.notify.assert_not_called()
        self.run_command.assert_not_called()

    def test_public_site_is_compared_with_the_released_version(self):
        self.public.return_value = (Check("public", "公開", "fail", "本文の不一致"), True)
        self.assertEqual(monitor.run_monitor(self.settings, True, self.folder, NOW), 1)
        self.released.assert_called_once_with("test/repo")
        self.assertEqual(self.public.call_args.args[2], {"brand": "配信済み"})
        report = self.check_report("public", "fail", "本文の不一致")
        self.assertNotIn("作業中の版", json.dumps(report, ensure_ascii=False))
        # 配信済みの版が分からなければ作業中の版と比べ、失敗を隠さず比べた版を残す。
        self.released.return_value = None
        self.public.return_value = (Check("public", "公開", "fail", "本文の不一致"), True)
        self.assertEqual(monitor.run_monitor(self.settings, True, self.folder, NOW), 1)
        self.assertEqual(self.public.call_args.args[2], {"brand": "テスト"})
        self.check_report("public", "fail", "作業中の版と比べた結果")

    def test_contact_jobs_are_checked_at_the_time_of_the_check(self):
        # 点検の開始後に連携が更新されても、未来の記録として失敗にしない。
        started = datetime.now(monitor.JST) - timedelta(minutes=5)
        before = datetime.now(monitor.JST)
        with patch("monitor.contact_job_check", return_value=Check("contact", "連携", "ok", "正常")) as contact:
            monitor.run_monitor(self.settings, True, self.folder, started)
        self.assertEqual([call.args[0] for call in contact.call_args_list], list(monitor.CONTACT_JOBS))
        self.assertTrue(all(call.args[1] >= before for call in contact.call_args_list))

    def test_corrupt_state_suppresses_ai_and_retry_and_preserves_record(self):
        self.state_file.write_text("破損", encoding="utf-8")
        self.checks["analytics"].return_value = Check("analytics", "計測", "fail", "前回の終了コード 1")
        self.assertEqual(monitor.run_monitor(self.settings, False, self.folder, NOW), 0)
        self.check_report("state", "warning", "自動対応を見送り")
        state = self.read_json(self.state_file)
        self.assertEqual(state["last_ai_attempt"], NOW.date().isoformat())
        self.assertIn("analytics", state["retry_attempts"])
        self.assertEqual(next(self.folder.glob("state.invalid-*.json")).read_text(), "破損")
        self.assertTrue((self.folder / "heartbeat.json").is_file())
        self.review.assert_not_called()
        self.notify.assert_not_called()
        self.run_command.assert_not_called()

    def test_changed_public_origin_and_repository_reset_previous_observations(self):
        stale = {"public": "旧公開", "ci": "旧CI", "analytics": "既存計測"}
        self.write_json(self.state_file, {"origin": "https://old.invalid", "repo": "old/repo", "previously_live": True,
                                         "failures": stale, "reviewed_failures": stale, "last_ok": stale})
        self.public.return_value = (Check("public", "公開", "pending", "新公開待ち"), False)
        self.checks["ci"].return_value = Check("ci", "CI", "pending", "新CI待ち")
        monitor.run_monitor({**self.settings, "ai_enabled": False}, False, self.folder, NOW)
        self.public.assert_called_once_with(ORIGIN, False, {"brand": "配信済み"})
        self.checks["ci"].assert_called_once_with("test/repo", previously_active=False)
        state = self.read_json(self.state_file)
        self.assertFalse(state["previously_live"])
        self.assertNotIn("public", state["last_ok"])
        self.assertNotIn("ci", state["last_ok"])
        self.review.assert_not_called()

    def test_weekly_review_is_marked_completed_and_not_repeated(self):
        monitor.run_monitor(self.settings, False, self.folder, NOW)
        self.review.assert_called_once()
        self.assertTrue(self.review.call_args.args[-1])
        state = self.read_json(self.state_file)
        self.assertEqual(state["last_review_week"], NOW.strftime("%G-W%V"))
        self.assertEqual(state["last_ai_attempt"], NOW.date().isoformat())
        monitor.run_monitor(self.settings, False, self.folder, NOW + timedelta(days=1))
        self.review.assert_called_once()
        self.notify.assert_called_once_with("Codexの調査・改善候補を保存しました")

    def test_ai_exception_and_deferred_result_preserve_state_and_daily_limit(self):
        self.review.side_effect = [OSError("失敗"), {"status": "deferred", "detail": "利用枠不足"}]
        monitor.run_monitor(self.settings, False, self.folder, NOW)
        state = self.read_json(self.state_file)
        self.assertIn("OSError", state["last_review_detail"])
        self.assertNotIn("last_review_week", state)
        monitor.run_monitor(self.settings, False, self.folder, NOW + timedelta(minutes=30))
        self.review.assert_called_once()
        monitor.run_monitor(self.settings, False, self.folder, NOW + timedelta(days=1))
        self.assertEqual(self.review.call_count, 2)
        state = self.read_json(self.state_file)
        self.assertEqual(state["last_review_detail"], "利用枠不足")
        self.assertNotIn("last_review_week", state)

    def test_retry_is_once_per_failure_and_recovers_after_success(self):
        self.settings["ai_enabled"] = False
        self.checks["editorial"].return_value = Check("editorial", "発信", "fail", "前回の終了コード 1")
        self.checks["analytics"].return_value = Check("analytics", "計測", "fail", "前回の終了コード 2")
        self.run_command.side_effect = [subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 1)]
        monitor.run_monitor(self.settings, False, self.folder, NOW)
        report = self.read_json(self.folder / "latest.json")
        self.assertIn("editorial の再実行を依頼", report["repair"])
        self.assertIn("analytics の再実行に失敗", report["repair"])
        for name, call in zip(("editorial", "analytics"), self.run_command.call_args_list):
            self.assertEqual(call.args[0], ["/bin/launchctl", "kickstart", f"gui/{os.getuid()}/jp.senpai-lab.{name}"])
        monitor.run_monitor(self.settings, False, self.folder, NOW + timedelta(minutes=30))
        self.assertEqual(self.run_command.call_count, 2)
        self.checks["editorial"].return_value = Check("editorial", "発信", "ok", "正常")
        monitor.run_monitor(self.settings, False, self.folder, NOW + timedelta(hours=1))
        state = self.read_json(self.state_file)
        self.assertNotIn("editorial", state["retry_attempts"])
        self.assertIn("analytics", state["retry_attempts"])
        self.notify.assert_any_call("復旧確認 発信")
        self.checks["editorial"].return_value = Check("editorial", "発信", "fail", "前回の終了コード 1")
        self.run_command.side_effect = None
        self.run_command.return_value = subprocess.CompletedProcess([], 0)
        monitor.run_monitor(self.settings, False, self.folder, NOW + timedelta(hours=2))
        self.assertEqual(self.run_command.call_count, 3)
        self.review.assert_not_called()

    def test_watchdog_freshness_and_knowledge_write_failure(self):
        notes = self.directory / "notes"
        notes.mkdir()
        self.settings.update(ai_enabled=False, knowledge_dir=str(notes))
        watchdog = self.folder / "watchdog.json"
        self.write_json(watchdog, {"checked_at": (NOW - timedelta(minutes=45)).isoformat()})
        original_write = monitor.atomic_write

        def write(path, content):
            if path.parent == notes:
                raise OSError("書き込み不可")
            original_write(path, content)

        with patch("monitor.atomic_write", side_effect=write):
            monitor.run_monitor(self.settings, False, self.folder, NOW)
            self.check_report("watchdog", "ok", "独立した定期監視")
            self.check_report("knowledge-write", "warning", "ローカルに監視結果を保存")
        monitor.run_monitor(self.settings, False, self.folder, NOW + timedelta(minutes=1))
        report = self.check_report("watchdog", "warning", "45分以上")
        self.assertNotIn("knowledge-write", {item["key"] for item in report["checks"]})
        self.assertTrue((notes / "senpai-lab 監視状況.md").is_file())

    def test_main_lock_prevents_concurrent_monitor_run(self):
        config = self.private / "monitoring.json"
        self.write_json(config, self.settings)
        with (patch("sys.argv", ["monitor", "--config", str(config)]),
              patch("monitor.fcntl.flock", side_effect=BlockingIOError),
              patch("monitor.run_monitor") as run):
            self.assertEqual(monitor.main(), 0)
        run.assert_not_called()
        self.public.assert_not_called()
        self.review.assert_not_called()

    def test_public_only_invalid_origins_stop_before_public_check(self):
        for origin in ("http://example.invalid", "https://user@example.invalid", "https://example.invalid/path", "https://"):
            with self.subTest(origin=origin), patch("sys.argv", ["monitor", "--public-only", origin]), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    monitor.main()
                self.assertEqual(caught.exception.code, 2)
        self.public.assert_not_called()
        self.run_command.assert_not_called()

    def test_public_only_returns_failure_without_monitor_side_effects(self):
        self.public.return_value = (Check("public", "公開", "fail", "公開検査失敗"), True)
        with patch("sys.argv", ["monitor", "--public-only", ORIGIN + "/"]):
            self.assertEqual(monitor.main(), 1)
        self.public.assert_called_once_with(ORIGIN, True, {"brand": "テスト"})
        self.assertFalse(self.state_file.exists())
        self.review.assert_not_called()
        self.notify.assert_not_called()


class AllowanceAndCommandTest(IsolatedTest):
    def test_allowance_rejects_invalid_and_exhausted_limits(self):
        for limit, detail in (
            ([], "余裕"),
            ("破損", "応答形式"),
            ({"spendControlReached": True}, "利用上限"),
            ({"rateLimitReachedType": "weekly"}, "利用上限"),
            ({}, "余裕"),
            ({"primary": {"usedPercent": True}}, "余裕"),
            ({"primary": {"usedPercent": -1}}, "余裕"),
            ({"primary": {"usedPercent": "10"}}, "余裕"),
            ({"primary": {"usedPercent": 80}}, "余裕"),
            ({"primary": "破損"}, "余裕"),
            ({"primary": {"usedPercent": 0}, "secondary": {"usedPercent": 81}}, "余裕"),
        ):
            with self.subTest(limit=limit):
                allowed, reason = ai_review.allowance_decision({"ordinaryUsageAllowed": True, "rateLimits": limit})
                self.assertFalse(allowed)
                self.assertIn(detail, reason)
        for usage in (None, [], {"ordinaryUsageAllowed": 1}, {"ordinaryUsageAllowed": True, "rateLimitsByLimitId": "破損"}):
            with self.subTest(usage=usage):
                self.assertFalse(ai_review.allowance_decision(usage)[0])
        self.assertTrue(ai_review.allowance_decision({"ordinaryUsageAllowed": True, "rateLimitsByLimitId": {"codex": {"primary": {"usedPercent": 79.9}}}})[0])

    def test_allowance_requires_cli_and_chatgpt_login(self):
        with patch("ai_review.shutil.which", return_value=None):
            self.assertEqual(ai_review.included_allowance(), (False, "Codex CLIが見つかりません"))
        self.run_command.assert_not_called()
        self.run_command.side_effect = None
        self.run_command.return_value = subprocess.CompletedProcess([], 0, "Logged in using an API key", "")
        with patch("ai_review.shutil.which", return_value="codex"):
            self.assertEqual(ai_review.included_allowance(), (False, "ChatGPTログインではありません"))
            self.popen.assert_not_called()
            self.run_command.side_effect = subprocess.TimeoutExpired("codex", 12)
            self.assertEqual(ai_review.included_allowance(), (False, "サブスク利用状況を確認できません"))

    def allowance_process(self, lines):
        self.run_command.side_effect = None
        self.run_command.return_value = subprocess.CompletedProcess([], 0, "Logged in using ChatGPT", "")
        proc = MagicMock()
        proc.stdout = io.StringIO(lines)
        proc.stdin = io.StringIO()
        self.popen.side_effect = None
        self.popen.return_value = proc
        return proc

    def test_allowance_protocol_uses_matching_rpc_responses(self):
        usage = {"ordinaryUsageAllowed": True, "rateLimits": {"primary": {"usedPercent": 1}}}
        lines = "\n".join(json.dumps(value) for value in ({"id": 1, "result": {}}, {"method": "notification"}, {"id": 2, "result": usage}))
        proc = self.allowance_process(lines)
        with patch("ai_review.shutil.which", return_value="codex"):
            self.assertTrue(ai_review.included_allowance()[0])
        messages = [json.loads(line) for line in proc.stdin.getvalue().splitlines()]
        self.assertEqual([message["method"] for message in messages], ["initialize", "initialized", "account/rateLimits/read"])
        self.assertTrue(messages[-1]["params"]["excludeResetCreditDetails"])
        proc.terminate.assert_called_once()
        proc.wait.assert_called_once_with(timeout=5)

    def test_allowance_protocol_invalid_or_missing_response_stops_and_kills(self):
        for lines in ('{"id": 1, "result": {}}\n', "破損\n", '{"id": 1}\n'):
            with self.subTest(lines=lines), patch("ai_review.shutil.which", return_value="codex"):
                proc = self.allowance_process(lines)
                proc.wait.side_effect = [subprocess.TimeoutExpired("codex", 5), 0]
                self.assertEqual(ai_review.included_allowance(), (False, "利用枠を確認できないためAIを停止"))
                proc.terminate.assert_called_once()
                proc.kill.assert_called_once()
                self.assertEqual(proc.wait.call_count, 2)

    def test_codex_command_disables_network_and_uses_schema_read_only(self):
        output = self.folder / "answer.md"
        schema = self.folder / "schema.json"
        schema.touch()
        proc = MagicMock(returncode=0)
        self.popen.side_effect = None
        self.popen.return_value = proc
        for structured in (False, True):
            with self.subTest(structured=structured):
                output.write_text("回答", encoding="utf-8")
                with patch.dict(os.environ, {"OPENAI_API_KEY": "fake", "HTTPS_PROXY": "fake"}):
                    self.assertTrue(ai_review.codex_run(self.root, "点検", output, schema=schema if structured else None))
                cmd = self.popen.call_args.args[0]
                self.assertEqual(cmd[cmd.index("--sandbox") + 1], "read-only" if structured else "workspace-write")
                self.assertEqual("--output-schema" in cmd, structured)
                for flag in ("--ignore-user-config", "--ephemeral", "sandbox_workspace_write.network_access=false",
                             "sandbox_workspace_write.exclude_tmpdir_env_var=true", "sandbox_workspace_write.exclude_slash_tmp=true",
                             'approval_policy="never"', 'model_provider="openai"'):
                    self.assertIn(flag, cmd)
                self.assertNotIn("OPENAI_API_KEY", self.popen.call_args.kwargs["env"])
                self.assertNotIn("HTTPS_PROXY", self.popen.call_args.kwargs["env"])
                proc.communicate.assert_called_with("点検", timeout=240)
        output.unlink()
        self.assertFalse(ai_review.codex_run(self.root, "点検", output))
        proc.returncode = 1
        output.touch()
        self.assertFalse(ai_review.codex_run(self.root, "点検", output))

    def test_codex_run_writes_through_linked_history_folder(self):
        real = self.folder / "実体"
        real.mkdir()
        link = self.folder / "リンク"
        link.symlink_to(real, target_is_directory=True)
        (link / "result.json").write_text("{}", encoding="utf-8")
        self.popen.side_effect = None
        self.popen.return_value = MagicMock(returncode=0)
        self.assertTrue(ai_review.codex_run(link, "点検", link / "result.json", schema=link / "schema.json"))
        cmd = self.popen.call_args.args[0]
        self.assertEqual(cmd[cmd.index("-C") + 1], str(real.resolve()))
        self.assertEqual(cmd[cmd.index("-o") + 1], str(real.resolve() / "result.json"))
        self.assertEqual(cmd[cmd.index("--output-schema") + 1], str(real.resolve() / "schema.json"))

    def test_codex_timeout_terminates_process_group_then_kills(self):
        proc = MagicMock(pid=12345)
        proc.communicate.side_effect = subprocess.TimeoutExpired("codex", 240)
        proc.wait.side_effect = [subprocess.TimeoutExpired("codex", 10), 0]
        self.popen.side_effect = None
        self.popen.return_value = proc
        with patch("ai_review.os.killpg") as kill:
            self.assertFalse(ai_review.codex_run(self.root, "点検", self.folder / "answer.md"))
        self.assertEqual([entry.args for entry in kill.call_args_list], [(12345, signal.SIGTERM), (12345, signal.SIGKILL)])
        self.assertTrue((self.folder / "codex.log").is_file())


class AIReviewFlowTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.stack.enter_context(patch("ai_review.sys.platform", "darwin"))
        sandbox_path = self.directory / "sandbox-exec"
        git_path = self.directory / "git"
        sandbox_path.touch()
        git_path.touch()
        self.stack.enter_context(patch("ai_review.SANDBOX", sandbox_path))
        self.stack.enter_context(patch("ai_review.GIT", git_path))
        self.disk = self.stack.enter_context(patch("ai_review.shutil.disk_usage"))
        self.disk.return_value.free = 3 * 1024 ** 3
        self.allowance = self.stack.enter_context(patch("ai_review.included_allowance", return_value=(True, "利用枠確認")))
        self.snapshot = self.stack.enter_context(patch("ai_review.snapshot_project", side_effect=self.fake_snapshot))
        self.sandbox = self.stack.enter_context(patch("ai_review.ValidationSandbox"))
        self.sandbox.return_value.run.return_value.returncode = 0
        self.codex = self.stack.enter_context(patch("ai_review.codex_run", side_effect=self.fake_codex))
        self.diff = self.stack.enter_context(patch("ai_review.candidate_diff", return_value=("差分", {"README.md"}, False)))
        self.validate = self.stack.enter_context(patch("ai_review.validate", return_value=True))
        self.context = self.stack.enter_context(patch("ai_review.aggregate_context", return_value="集計済み情報"))
        self.source = self.root / "README.md"
        self.source.write_text("元の内容", encoding="utf-8")
        self.review_dir = self.folder / "reviews" / NOW.strftime("%Y%m%d-%H%M%S")

    def fake_snapshot(self, root, snapshot):
        self.assertEqual(root, self.root)
        (snapshot / ".git").mkdir()
        (snapshot / "README.md").write_text(self.source.read_text(), encoding="utf-8")

    def fake_codex(self, snapshot, prompt, output):
        self.assertNotEqual(snapshot, self.root)
        self.assertTrue(snapshot.is_relative_to(self.folder.resolve()))
        self.assertIn("公開 [fail] 公開異常", prompt)
        (snapshot / "README.md").write_text("改善案", encoding="utf-8")
        output.write_text("調査結果", encoding="utf-8")
        return True

    def review(self, settings=None, weekly=False):
        result = ai_review.review(self.root, self.folder, [Check("public", "公開", "fail", "公開異常")],
                                  AI_SETTINGS if settings is None else settings, NOW, weekly)
        self.assertEqual(self.source.read_text(), "元の内容")
        self.assertFalse(list(self.folder.glob("snapshot-*")))
        self.assertFalse(list(self.folder.glob("git-baseline-*")))
        return result

    def assert_result(self, result, status, detail):
        self.assertEqual(result["status"], status, result)
        self.assertIn(detail, result["detail"])

    def test_low_disk_and_missing_isolation_prevent_ai(self):
        self.disk.return_value.free = 2 * 1024 ** 3 - 1
        self.assert_result(self.review(), "deferred", "保存領域が少ない")
        self.disk.return_value.free = 2 * 1024 ** 3
        for target in ("SANDBOX", "GIT"):
            with self.subTest(target=target), patch(f"ai_review.{target}", self.directory / "missing"):
                self.assert_result(self.review(), "deferred", "OS隔離")
        self.allowance.assert_not_called()
        self.snapshot.assert_not_called()
        self.codex.assert_not_called()
        self.assertFalse(self.review_dir.exists())

    def test_denied_allowance_stops_before_snapshot(self):
        self.allowance.return_value = (False, "利用上限に達しているためAIを停止")
        self.assert_result(self.review(), "deferred", "利用上限")
        self.snapshot.assert_not_called()
        self.codex.assert_not_called()
        self.assertFalse(self.review_dir.exists())

    def test_isolation_probe_failure_stops_before_codex(self):
        self.sandbox.return_value.run.return_value.returncode = 1
        self.assert_result(self.review(), "deferred", "OS隔離の起動に失敗")
        self.sandbox.return_value.run.assert_called_once_with(["/usr/bin/true"], timeout=10)
        self.codex.assert_not_called()
        self.diff.assert_not_called()
        self.validate.assert_not_called()

    def test_codex_failure_keeps_log_and_skips_diff(self):
        def fail(snapshot, prompt, output):
            (output.parent / "codex.log").write_text("失敗ログ", encoding="utf-8")
            return False
        self.codex.side_effect = fail
        self.assert_result(self.review(), "deferred", "ログを保持")
        self.assertEqual((self.review_dir / "codex.log").read_text(), "失敗ログ")
        self.diff.assert_not_called()
        self.validate.assert_not_called()

    def test_review_weekly_without_patch_saves_proposal(self):
        self.diff.return_value = ("", set(), False)
        notes = self.directory / "notes"
        notes.mkdir()
        self.assert_result(self.review({**AI_SETTINGS, "knowledge_dir": str(notes)}, weekly=True), "completed", "原因・改善提案")
        self.context.assert_called_once()
        self.assertIn("集計済み情報", self.codex.call_args.args[1])
        output = self.review_dir / "Codexレビュー.md"
        self.assertIn("調査結果", output.read_text())
        self.assertEqual((notes / f"senpai-lab AI改善 {NOW.date()}.md").read_text(), output.read_text())
        self.validate.assert_not_called()

    def test_ignored_changed_file_blocks_validation_even_without_patch(self):
        self.diff.return_value = ("", set(), True)
        self.assert_result(self.review(), "failed", "無視対象ファイル")
        self.validate.assert_not_called()
        self.assertFalse((self.review_dir / "改善候補.patch").exists())

    def test_ignored_file_with_patch_is_kept_for_manual_review(self):
        self.diff.return_value = ("差分", {"README.md"}, True)
        self.assert_result(self.review(), "failed", "検証未合格")
        self.validate.assert_not_called()
        self.assertIn("無視対象", (self.review_dir / "検証.log").read_text())
        self.assertEqual((self.review_dir / "検証未合格.patch").read_text(), "差分")
        self.assertFalse((self.review_dir / "改善候補.patch").exists())

    def test_symlink_candidate_blocks_validation(self):
        def symlink_diff(snapshot, scratch, git_dir):
            (snapshot / "external").symlink_to(self.source)
            return "リンク差分", {"external"}, False
        self.diff.side_effect = symlink_diff
        self.assert_result(self.review(), "failed", "検証未合格")
        self.validate.assert_not_called()
        self.assertIn("シンボリックリンク", (self.review_dir / "検証.log").read_text())
        self.assertFalse((self.review_dir / "改善候補.patch").exists())

    def test_patch_changed_during_validation_is_not_promoted(self):
        self.diff.side_effect = [("差分", {"README.md"}, False), ("別の差分", {"README.md"}, False)]
        self.assert_result(self.review(), "failed", "検証未合格")
        self.validate.assert_called_once()
        self.assertEqual(self.diff.call_count, 2)
        self.assertEqual((self.review_dir / "検証未合格.patch").read_text(), "差分")
        self.assertFalse((self.review_dir / "改善候補.patch").exists())

    def test_diff_recheck_failure_is_not_promoted(self):
        self.diff.side_effect = [("差分", {"README.md"}, False), ValueError("差分取得失敗")]
        self.assert_result(self.review(), "failed", "検証未合格")
        self.validate.assert_called_once()
        self.assertTrue((self.review_dir / "検証未合格.patch").is_file())
        self.assertFalse((self.review_dir / "改善候補.patch").exists())

    def test_validated_unchanged_patch_is_promoted_only_in_review_folder(self):
        self.assert_result(self.review(), "completed", "検証合格")
        self.assertEqual((self.review_dir / "改善候補.patch").read_text(), "差分")
        self.assertFalse((self.review_dir / "検証未合格.patch").exists())
        self.context.assert_not_called()
        self.validate.assert_called_once()
        self.assertEqual(self.diff.call_count, 2)

    def test_snapshot_failure_defers_without_codex(self):
        self.snapshot.side_effect = subprocess.CalledProcessError(1, "git")
        self.assert_result(self.review(), "deferred", "現行サイトに反映せず")
        self.codex.assert_not_called()
        self.diff.assert_not_called()


class ValidationFlowTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.snapshot = self.directory / "snapshot"
        self.snapshot.mkdir()
        self.log = self.folder / "検証.log"
        self.sandbox = self.stack.enter_context(patch("ai_review.ValidationSandbox"))
        self.runner = self.sandbox.return_value.run
        self.runner.return_value.returncode = 0
        self.port = self.stack.enter_context(patch("ai_review.available_loopback_port", return_value=23456))
        for folder in (self.root, self.snapshot):
            self.write_json(folder / "site/package.json", {"name": "test"})
            self.write_json(folder / "site/package-lock.json", {"name": "test"})
        (self.root / "site/node_modules").mkdir()

    def validate(self, changes=None):
        return ai_review.validate(self.snapshot, self.log, self.root, {"README.md"} if changes is None else changes)

    def test_protected_publication_and_monitoring_changes_stop_before_execution(self):
        for name in (".github/workflows/deploy.yml", "tools/monitoring/monitor.py", "tools/aio/公開前チェック.py", ".gitignore", "site/package.json",
                     "tools/deployment/cloudflare.py", "migrations/contacts/0001_contacts.sql", "tools/test-admin-coverage.py"):
            with self.subTest(name=name):
                self.assertFalse(self.validate({name}))
                self.assertIn("独立した確認", self.log.read_text())
        self.sandbox.assert_not_called()
        self.port.assert_not_called()

    def test_mismatched_dependencies_stop_before_execution(self):
        self.write_json(self.snapshot / "site/package-lock.json", {"name": "別の依存"})
        self.assertFalse(self.validate())
        self.assertIn("一致しません", self.log.read_text())
        self.sandbox.assert_not_called()

    def test_missing_dependencies_never_trigger_online_install(self):
        (self.root / "site/node_modules").rmdir()
        self.assertFalse(self.validate())
        self.assertIn("オンライン取得は行いません", self.log.read_text())
        self.sandbox.assert_not_called()
        self.port.assert_not_called()

    def test_failed_build_stops_before_public_and_browser_checks(self):
        self.runner.side_effect = [subprocess.CompletedProcess([], code) for code in (0, 0, 4)]
        self.assertFalse(self.validate())
        self.assertIn("終了コード 4", self.log.read_text())
        self.assertEqual(self.runner.call_count, 3)
        self.assertEqual(self.runner.call_args.args[0][-2:], ["run", "build"])
        self.port.assert_not_called()

    def test_browser_validation_uses_only_reserved_loopback_port(self):
        self.runner.side_effect = [subprocess.CompletedProcess([], 0) for _ in range(11)] + [subprocess.CompletedProcess([], 1)]
        self.assertFalse(self.validate())
        self.assertIn("隔離ブラウザー検査は不合格", self.log.read_text())
        self.port.assert_called_once_with()
        self.assertEqual(self.sandbox.call_count, 2)
        self.assertEqual(self.sandbox.call_args_list[0].kwargs, {})
        self.assertEqual(self.sandbox.call_args_list[1].kwargs, {"loopback_port": 23456})
        self.assertEqual(self.runner.call_args.args[0][-2:], ["--port", "23456"])
        self.assertIn("tools/aio/公開前チェック.py", self.runner.call_args_list[3].args[0])
        self.assertTrue((self.snapshot / "site/node_modules").is_dir())
        self.assertFalse((self.snapshot / "site/node_modules").is_symlink())

    def test_isolation_error_stops_validation(self):
        self.runner.side_effect = OSError("隔離不可")
        self.assertFalse(self.validate())
        self.assertIn("OSError", self.log.read_text())
        self.runner.assert_called_once()
        self.port.assert_not_called()

    def test_validation_success_requires_all_checks(self):
        self.assertTrue(self.validate())
        self.assertEqual(self.runner.call_count, 12)
        for index, name in enumerate(("analytics", "publishing", "aio", "monitoring", "growth", "deployment"), start=4):
            self.assertEqual(self.runner.call_args_list[index].args[0][-1], f"tools/{name}")
        js_gate = self.runner.call_args_list[10].args[0]
        self.assertEqual(js_gate[:4], [sys.executable, "tools/test-admin-coverage.py", "--node", str(self.sandbox.return_value.node)])
        self.assertEqual(js_gate[-2], "--output")
        self.assertEqual(Path(js_gate[-1]).name, "admin-coverage")


class SnapshotSafetyTest(IsolatedTest):
    def test_snapshot_excludes_private_files_and_symlinks_and_disables_hooks(self):
        allowed = ("README.md", ".gitignore", "site/src/index.astro", "tools/monitoring/monitor.py", ".github/workflows/test.yml",
                   "migrations/contacts/0001_contacts.sql", "migrations/analytics/0001_analytics_history.sql",
                   "functions/admin/analytics.js", "plugins/senpai-lab-growth/scripts/run.py",
                   "knowledge/monitoring/schema.sql", "knowledge/README.md")
        forbidden = ("knowledge/local/collection/private.json", "site/.env.local", "site/.env", "site/.npmrc",
                     "site/node_modules/pkg/index.js", "site/dist/index.html", "site/.wrangler/config.json",
                     "tools/.codex/config.toml", "tools/service-account.json", "tools/secret.json", "tools/token.pem",
                     "migrations/contacts/secret.sql", "migrations/analytics/.env", "migrations/contacts/private.json",
                     "plugins/other/private.py", "plugins/senpai-lab-growth/secret.json", "knowledge/monitoring/service-account.json",
                     "functions/.env", "functions/private.key")
        for name in allowed + forbidden:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name, encoding="utf-8")
        outside = self.directory / "private-record"
        outside.write_text("個人情報", encoding="utf-8")
        (self.root / "site/link").symlink_to(outside)
        (self.root / "tools/linked-directory").symlink_to(self.directory, target_is_directory=True)
        (self.root / "migrations/contacts/0002_link.sql").symlink_to(outside)
        listed = (*allowed, *forbidden, "site/link", "tools/linked-directory/private-record", "tools/deleted.py", "README.md",
                  "migrations/contacts/0002_link.sql")
        self.check_output.side_effect = None
        self.check_output.return_value = ("\0".join(listed) + "\0").encode()
        self.run_command.side_effect = None
        self.run_command.return_value = subprocess.CompletedProcess([], 0)
        snapshot = self.directory / "snapshot"
        snapshot.mkdir()
        ai_review.snapshot_project(self.root, snapshot)
        files = {path.relative_to(snapshot).as_posix() for path in snapshot.rglob("*") if path.is_file()}
        self.assertEqual(files, set(allowed))
        for name in allowed:
            self.assertEqual((snapshot / name).read_text(), (self.root / name).read_text())
        self.assertEqual(outside.read_text(), "個人情報")
        self.assertEqual(self.run_command.call_count, 3)
        self.assertEqual(self.check_output.call_args.args[0][:4], ["git", "-C", str(self.root), "ls-files"])
        self.assertIn("--template=", self.run_command.call_args_list[0].args[0])
        self.assertIn("core.hooksPath=/dev/null", self.run_command.call_args.args[0])
        for call in self.run_command.call_args_list:
            self.assertEqual(call.kwargs["env"]["HOME"], str(snapshot))
            self.assertEqual(call.kwargs["env"]["GIT_CONFIG_GLOBAL"], "/dev/null")
            self.assertTrue(call.kwargs["check"])

    def test_candidate_diff_detects_ignored_files_and_uses_isolated_baseline(self):
        baseline = self.directory / "baseline.git"
        with patch("ai_review.ValidationSandbox") as sandbox:
            git = sandbox.return_value.git
            git.side_effect = ["", "site/.env\0", "README.md\0site/src/index.astro\0", "差分"]
            patch_text, changes, ignored = ai_review.candidate_diff(self.root, self.private, baseline)
        self.assertEqual(patch_text, "差分")
        self.assertEqual(changes, {"README.md", "site/src/index.astro"})
        self.assertTrue(ignored)
        sandbox.assert_called_once_with(self.root, self.private)
        self.assertEqual(git.call_count, 4)
        for call in git.call_args_list:
            self.assertEqual(call.args[0], baseline)
        self.assertIn("--no-ext-diff", git.call_args.args)
        self.assertIn("--no-textconv", git.call_args.args)

    def test_weekly_context_prefers_recent_aggregates_and_excludes_symlinks(self):
        folder = self.root / "knowledge/local"
        analysis = folder / "analysis"
        analysis.mkdir(parents=True)
        for day in range(1, 9):
            (analysis / f"2026-12-{day:02d}.md").write_text(f"集計{day}\n" + "x" * 5000, encoding="utf-8")
        secret = self.private / "secret"
        secret.write_text("秘密情報", encoding="utf-8")
        (analysis / "2026-12-09.md").symlink_to(secret)
        self.write_json(folder / "effects/2026-12-08/effect.json", {"detail": "効果測定"})
        with patch("ai_review.__file__", str(self.root / "tools/monitoring/ai_review.py")):
            context = ai_review.aggregate_context()
        self.assertIn("集計8", context)
        self.assertIn("効果測定", context)
        self.assertNotIn("集計1", context)
        self.assertNotIn("秘密情報", context)
        self.assertNotIn("x" * 4501, context)

    def test_weekly_context_fallback_to_private_daily_reports(self):
        output = self.directory / "reports"
        output.mkdir()
        secret = self.private / "secret"
        secret.write_text("秘密情報", encoding="utf-8")
        with patch("ai_review.__file__", str(self.root / "tools/monitoring/ai_review.py")):
            self.assertIn("取得待ち", ai_review.aggregate_context())
            self.write_json(self.private / "analytics.json", {"output_dir": str(output)})
            self.assertIn("取得待ち", ai_review.aggregate_context())
            (output / "日次 - 2026-12-20 - senpai-labアクセス分析.md").write_text("日次集計", encoding="utf-8")
            (output / "日次 - 2026-12-20 - Search Console（通常検索）.md").write_text("検索集計", encoding="utf-8")
            (output / "日次 - 2026-12-21 - Search Console（通常検索）.md").symlink_to(secret)
            context = ai_review.aggregate_context()
        self.assertIn("日次集計", context)
        self.assertIn("検索集計", context)
        self.assertNotIn("秘密情報", context)


class LocalPublicationTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.dist = self.root / "site/dist"
        self.dist.mkdir(parents=True)
        self.manifest = self.dist / "build-info.json"
        self.verify = self.stack.enter_context(patch("monitor.verify", return_value=([], 12)))
        self.routes = self.stack.enter_context(patch("monitor.required_routes", return_value={"/"}))
        self.check_output.side_effect = None
        self.check_output.return_value = "a" * 64

    def test_publication_missing_invalid_and_current_build(self):
        self.assert_check(monitor.local_check(ORIGIN), "pending", "未生成")
        self.verify.assert_not_called()
        (self.dist / "index.html").write_text(f'<link rel="canonical" href="{ORIGIN}/">', encoding="utf-8")
        self.verify.return_value = (["公開前検査異常"], 12)
        self.assert_check(monitor.local_check(ORIGIN), "fail", "公開前検査異常")
        self.verify.return_value = ([], 12)
        self.assert_check(monitor.local_check(ORIGIN), "warning", "再生成が必要")
        self.write_json(self.manifest, {"sourceFingerprint": "a" * 64, "origin": ORIGIN})
        self.assert_check(monitor.local_check(ORIGIN), "ok", "現行ソース")
        self.verify.assert_called_with(self.dist, ORIGIN, {"/"})
        self.check_output.return_value = "不正な識別子"
        self.assert_check(monitor.local_check(ORIGIN), "fail", "識別情報")
        self.check_output.return_value = "a" * 64
        self.write_json(self.manifest, {"sourceFingerprint": "a" * 64, "origin": "https://other.invalid"})
        self.assert_check(monitor.local_check(ORIGIN), "fail", "識別情報")
        self.manifest.write_text("{", encoding="utf-8")
        self.assert_check(monitor.local_check(ORIGIN), "fail", "JSONDecodeError")

    def write_build(self, fingerprint, origin=ORIGIN):
        link = f'<link rel="canonical" href="{origin}/">' if origin else ""
        (self.dist / "index.html").write_text(link, encoding="utf-8")
        self.write_json(self.manifest, {"sourceFingerprint": fingerprint, "origin": origin})

    def test_old_build_is_not_verified_against_current_sources(self):
        # 旧出力は現行の正本と食い違うため、検査すると誤って fail になる。
        self.verify.return_value = (["sitemap lastmod 不一致"], 12)
        self.routes.side_effect = ValueError("現行の正本が編集中")
        for origin in (ORIGIN, None):
            with self.subTest(origin=origin):
                self.write_build("b" * 64, origin)
                result = monitor.local_check(ORIGIN)
                self.assert_check(result, "warning", monitor.STALE_BUILD)
                self.assertNotIn("正常", result.detail)
        self.verify.assert_not_called()
        self.routes.assert_not_called()

    def test_preview_build_states(self):
        self.write_build("a" * 64, None)
        self.assert_check(monitor.local_check(ORIGIN), "ok", "プレビュー出力")
        self.verify.assert_called_with(self.dist, None, {"/"})
        self.verify.return_value = (["現行版の検査異常"], 12)
        result = monitor.local_check(ORIGIN)
        self.assert_check(result, "fail", "現行版の検査異常")
        self.assertNotIn("生成版を特定できない", result.detail)

    def test_malformed_manifest_is_a_failure(self):
        self.write_build("a" * 64, None)
        for info in (
            [], None, "文字列", {}, {"origin": None},
            {"sourceFingerprint": "a" * 64},
            {"sourceFingerprint": 1, "origin": None},
            {"sourceFingerprint": "a" * 63, "origin": None},
            {"sourceFingerprint": "A" * 64, "origin": None},
        ):
            with self.subTest(info=info):
                self.write_json(self.manifest, info)
                self.assert_check(monitor.local_check(ORIGIN), "fail", "識別情報")
        self.verify.assert_not_called()

    def test_stale_build_skips_browser_check(self):
        self.write_build("b" * 64)
        state = {}
        result = monitor.browser_check({}, state, self.folder, NOW, monitor.local_check(ORIGIN))
        self.assert_check(result, "pending", "見送り")
        self.assertEqual(state, {})
        self.run_command.assert_not_called()


if __name__ == "__main__":
    unittest.main()
