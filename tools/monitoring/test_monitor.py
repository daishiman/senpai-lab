import unittest
from datetime import datetime, timedelta
from pathlib import Path
import subprocess
import os
import json
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ai_review import allowance_decision, review
from monitor import JST, Check, job_check, report_matches, load_state, local_check, run_monitor, analytics_check, browser_check
from watchdog import watchdog
from monitor_common import knowledge_dir, launch_job


class MonitoringTest(unittest.TestCase):
    def test_launchctl_failure_and_status_are_distinguished(self):
        for result, expected in ((subprocess.CompletedProcess([], 1, '', ''), (None, None)),
                                 (subprocess.CompletedProcess([], 0, 'state = running\nlast exit code = 7\n', ''), ('running', 7)),
                                 (subprocess.CompletedProcess([], 0, '', ''), ('unknown', None))):
            with patch('monitor_common.subprocess.run', return_value=result):
                self.assertEqual(launch_job('fixture'), expected)
        self.assertIsNone(knowledge_dir(None))

    def test_old_target_with_new_mtime_is_not_current(self):
        now = datetime.now(JST).date()
        with TemporaryDirectory() as directory:
            output = Path(directory)
            old = now - timedelta(days=5)
            latest = now - timedelta(days=1)
            label = "senpai-labアクセス分析"
            (output / f"日次 - {old} - {label}.md").write_text(f"# senpai-lab アクセス分析 {old}\n\n対象 https://example.invalid\n")
            self.assertFalse(report_matches(output, latest, latest, label, "https://example.invalid"))
            (output / f"日次 - {latest} - {label}.md").write_text(f"# senpai-lab アクセス分析 {latest}\n\n対象 https://example.invalid\n")
            self.assertTrue(report_matches(output, latest, latest, label, "https://example.invalid"))
            self.assertFalse(report_matches(output, latest, latest, label, "https://other.invalid"))

    def test_corrupt_state_is_preserved(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            path.write_text("破損データ")
            now = datetime.now(JST)
            state, recovered = load_state(path, now)
            self.assertTrue(recovered)
            self.assertEqual(state, {})
            self.assertEqual(next(path.parent.glob("state.invalid-*.json")).read_text(), "破損データ")

    @patch("monitor.subprocess.check_output", return_value="b" * 64)
    @patch("monitor.verify", return_value=([], 20))
    def test_old_build_is_not_current(self, _, __):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            dist = root / "site/dist"
            dist.mkdir(parents=True)
            (dist / "index.html").write_text("<h1>テスト</h1>")
            (dist / "build-info.json").write_text(json.dumps({"sourceFingerprint": "a" * 64, "origin": None}))
            with patch("monitor.ROOT", root):
                self.assertEqual(local_check().status, "warning")
                (dist / "index.html").write_text('<link rel="canonical" href="https://other.invalid/"><h1>テスト</h1>')
                self.assertEqual(local_check("https://example.invalid").status, "fail")

    @patch("monitor.job_check", return_value=Check("analytics", "計測", "ok", "終了"))
    def test_mismatched_analytics_origin_fails(self, _):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "analytics.json").write_text(json.dumps({"origin": "https://other.invalid"}))
            with patch("monitor.PRIVATE", path):
                self.assertEqual(analytics_check(datetime.now(JST), {}, False, "https://example.invalid").status, "fail")

    @patch("monitor.browser_signature", return_value="digest")
    @patch("monitor.subprocess.run", return_value=subprocess.CompletedProcess([], 1))
    def test_browser_failure_can_recheck_once(self, command, _):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            dist = root / "site/dist"
            dist.mkdir(parents=True)
            (dist / "index.html").write_text("<h1>テスト</h1>")
            chrome = root / "chrome-executable"
            chrome.touch()
            state = {}
            now = datetime(2026, 12, 19, 9, tzinfo=JST)
            settings = {"chrome_path": str(chrome)}
            local = Check("local", "静的", "ok", "正常")
            with patch("monitor.ROOT", root):
                for minute in (0, 1, 30, 60):
                    self.assertEqual(browser_check(settings, state, root, now + timedelta(minutes=minute), local).status, "fail")
            self.assertEqual(command.call_count, 2)

    @patch("monitor.browser_signature", return_value="digest")
    @patch("monitor.subprocess.run", side_effect=subprocess.TimeoutExpired("quality", 270))
    def test_browser_timeout_and_malformed_cache_can_recheck_once(self, command, _):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            dist = root / "site/dist"
            dist.mkdir(parents=True)
            (dist / "index.html").write_text("<h1>テスト</h1>")
            chrome = root / "chrome-executable"
            chrome.touch()
            now = datetime(2026, 12, 19, 9, tzinfo=JST)
            state = {"browser_check": {"signature": "digest", "date": now.date().isoformat(), "status": [], "detail": "破損"}}
            settings = {"chrome_path": str(chrome)}
            local = Check("local", "静的", "ok", "正常")
            with patch("monitor.ROOT", root):
                for minute in (0, 1, 30, 60):
                    self.assertEqual(browser_check(settings, state, root, now + timedelta(minutes=minute), local).status, "fail")
            self.assertEqual(command.call_count, 2)
            self.assertEqual(state["browser_check"]["attempts"], 2)

    @patch("watchdog.notify")
    @patch("watchdog.launch_job", return_value=("not running", 0))
    @patch("watchdog.subprocess.run")
    def test_watchdog_notifies_and_retries_once(self, retry, _, notify):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            now = datetime.now(JST)
            (folder / "heartbeat.json").write_text(json.dumps({"checked_at": (now - timedelta(hours=2)).isoformat()}))
            (folder / "latest.json").write_text(json.dumps({"checked_at": now.isoformat()}))
            watchdog(folder, now)
            watchdog(folder, now + timedelta(minutes=15))
            retry.assert_called_once()
            notify.assert_called_once()

    @patch("monitor.notify")
    @patch("monitor.subprocess.run", side_effect=subprocess.TimeoutExpired("launchctl", 10))
    def test_retry_timeout_keeps_report_and_does_not_repeat(self, retry, _):
        now = datetime.now(JST)
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            settings = {"origin": "https://example.invalid", "ai_enabled": False}
            with (patch("monitor.public_check", return_value=(Check("public", "公開", "pending", "待ち"), False)),
                  patch("monitor.local_check", return_value=Check("local", "静的", "ok", "正常")),
                  patch("monitor.github_check", return_value=Check("ci", "CI", "pending", "待ち")),
                  patch("monitor.disk_check", return_value=Check("disk", "容量", "ok", "正常")),
                  patch("monitor.editorial_check", return_value=Check("editorial", "更新", "fail", "前回の終了コード 1")),
                  patch("monitor.weekly_readings_check", return_value=Check("weekly-readings", "週次", "pending", "待ち")),
                  patch("monitor.analytics_check", return_value=Check("analytics", "計測", "pending", "待ち")),
                  patch("monitor.PRIVATE", folder),
                  # 履歴の保存先は ROOT/knowledge/local。差し替えないと本物の監視記録と履歴DBに試験の点検が入る。
                  patch("monitor.ROOT", folder),
                  patch("monitor.browser_check", return_value=Check("browser", "操作", "ok", "正常"))):
                run_monitor(settings, False, folder, now)
                run_monitor(settings, False, folder, now + timedelta(minutes=30))
            retry.assert_called_once()
            self.assertTrue((folder / "latest.json").is_file())
            self.assertIn("editorial", json.loads((folder / "state.json").read_text())["retry_attempts"])
            self.assertEqual(len(list((folder / "knowledge/local/monitor").glob("*.json"))), 2)

    @patch("monitor.launch_job", return_value=("not running", 1))
    def test_job_failure_and_unconfigured(self, _):
        now = datetime.now(JST)
        with TemporaryDirectory() as directory:
            log = Path(directory) / "job.log"
            log.write_text("log")
            self.assertEqual(job_check("analytics", "日次", log, now).status, "fail")
            self.assertEqual(job_check("analytics", "日次", log, now, False).status, "pending")

    def test_allowance_requires_authoritative_and_margin(self):
        usage = {"ordinaryUsageAllowed": True, "rateLimits": {"primary": {"usedPercent": 30}, "secondary": {"usedPercent": 40}}}
        self.assertTrue(allowance_decision(usage)[0])
        usage["rateLimits"]["secondary"]["usedPercent"] = 60
        self.assertFalse(allowance_decision(usage)[0])
        usage["rateLimits"]["secondary"]["usedPercent"] = 5
        usage["ordinaryUsageAllowed"] = None
        self.assertFalse(allowance_decision(usage)[0])

    @patch("ai_review.included_allowance")
    def test_ai_skips_without_cost_confirmation(self, allowance):
        now = datetime.now(JST)
        with TemporaryDirectory() as directory:
            path = Path(directory)
            result = review(path, path, [Check("public", "公開", "fail", "確認")], {"ai_enabled": True}, now, False)
            self.assertEqual(result["status"], "deferred")
            allowance.assert_not_called()

    @unittest.skipIf(sys.platform != "darwin" or os.environ.get("SENPAI_VALIDATION_SANDBOX") == "1", "macOSホスト隔離確認用")
    @patch("ai_review.validate", return_value=True)
    @patch("ai_review.included_allowance", return_value=(True, "利用枠確認"))
    @patch("ai_review.codex_run")
    def test_validated_patch_is_saved_without_modifying_original(self, codex, _, validation):
        def simulated(snapshot, message, output):
            (snapshot / "README.md").write_text("改善案")
            output.write_text("原因と改善案")
            return True
        codex.side_effect = simulated
        with TemporaryDirectory() as directory:
            path = Path(directory)
            root = path / "source"
            root.mkdir()
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / "README.md").write_text("元の情報")
            folder = path / "private"
            folder.mkdir()
            result = review(root, folder, [], {"ai_enabled": True, "auto_reload_off_confirmed": True}, datetime.now(JST), False)
            self.assertEqual(result["status"], "completed")
            self.assertEqual((root / "README.md").read_text(), "元の情報")
            self.assertEqual(len(list(folder.glob("reviews/*/改善候補.patch"))), 1)
            validation.assert_called_once()


if __name__ == "__main__":
    unittest.main()
