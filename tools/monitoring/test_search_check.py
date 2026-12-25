"""検索の2つの定期実行（定点・取り直し）の停止と、終わらない作業を見つける監視の確認。"""

from datetime import datetime, timedelta
import os
import unittest
from unittest.mock import patch

import monitor
from monitor_common import Check, JST
from test_monitoring_flows import IsolatedTest, ORIGIN

AT = datetime(2026, 12, 26, 15, 0, tzinfo=JST)


class SearchCheckTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.states = dict.fromkeys(monitor.SEARCH_JOBS, "not running")
        # 一部の媒体が未取得の回は、動いていても終了コードが0にならない。
        self.stack.enter_context(patch("monitor.launch_job", side_effect=lambda label: (self.states[label.removeprefix("jp.senpai-lab.")], 1)))
        self.write_json(self.private / "search-cycle.json", {"enabled": True, "subscription_only": True})
        self.saved = self.root / "knowledge/local/search-cycle/open-items.json"
        self.ledger(AT - timedelta(minutes=20))

    def ledger(self, updated, *rows, missed=()):
        self.write_json(self.saved, {"updated_at": updated.isoformat(), "missed": list(missed), "open": [
            {"key": key, "owner": owner, "title": key, "next_action": f"{key}の操作", "reason_code": reason, "first_seen": (updated - timedelta(hours=hours)).isoformat()}
            for key, owner, reason, hours in rows]})

    def check(self, now=AT, running=None):
        return monitor.search_check(now, {} if running is None else running)

    def test_registration_and_first_run(self):
        self.assert_check(self.check(), "ok", "未完了なし")
        for key, name in monitor.SEARCH_JOBS.items():
            with self.subTest(key=key):
                self.states[key] = None
                self.assert_check(self.check(), "fail", f"登録されていません（{name}）")
                self.states[key] = "not running"
        self.saved.unlink()
        config = self.private / "search-cycle.json"
        # 14:30の予定より後に設定したときだけ、最初の実行を待つ。
        for configured, status, detail in ((AT.replace(minute=0, hour=14), "fail", "12/26 14:30の予定時刻を過ぎましたが、台帳がありません"),
                                           (AT.replace(minute=40, hour=14), "pending", "初回")):
            os.utime(config, (configured.timestamp(), configured.timestamp()))
            self.assert_check(self.check(), status, detail)
        self.write_json(self.private / "search-cycle.json", {"enabled": False})
        self.assert_check(self.check(), "pending", "設定待ち")

    def test_a_stopped_job_is_found_from_the_ledger_time(self):
        self.ledger(AT.replace(hour=13, minute=50))
        self.assert_check(self.check(AT.replace(hour=14, minute=35)), "ok", "未完了なし")
        self.assert_check(self.check(AT.replace(hour=14, minute=45)), "fail", "12/26 14:30の処理の記録がありません")
        # 21:30の取り直しのあとは、翌朝7時の回まで次の予定がない。
        self.ledger(AT.replace(hour=21, minute=40))
        tomorrow = AT + timedelta(days=1)
        self.assert_check(self.check(tomorrow.replace(hour=6, minute=50)), "ok", "未完了なし")
        self.assert_check(self.check(tomorrow.replace(hour=7, minute=15)), "fail", "12/27 07:00")

    def test_a_long_run_is_a_failure_but_consecutive_runs_are_not(self):
        self.ledger(AT.replace(hour=12))
        self.states["search-round"] = "running"
        running, started = {}, AT.replace(hour=13)
        self.assert_check(self.check(started, running), "running", "定点検索を実行中")
        self.assert_check(self.check(started + timedelta(hours=4), running), "running", "実行中")
        self.assert_check(self.check(started + timedelta(hours=4, minutes=1), running), "fail", "4時間以上実行中")
        # 途中で1回終わっていれば、次の実行として数え直す。
        self.ledger(started + timedelta(hours=4))
        self.assert_check(self.check(started + timedelta(hours=4, minutes=30), running), "running", "実行中")
        self.states["search-round"] = "not running"
        self.check(AT, running)
        self.assertEqual(running, {})

    def test_unfinished_work_is_never_reported_as_ok(self):
        updated = AT - timedelta(minutes=20)
        for row in (("round:2026-12-26-13", "auto", "running"), ("evaluation:2026-12-26-13", "auto", "failed"),
                    ("release:2026-12-26-07", "auto", "submitted"), ("release:2026-12-26-07", "auto", "pending"),
                    ("evaluation:2026-12-26-13", "auto", "pending"), ("sync", "auto", "failed")):
            with self.subTest(row=row):
                self.ledger(updated, (*row, 5))
                self.assert_check(self.check(), "fail", f"4時間以上終わらない作業 1件（{row[0]}）")
                self.ledger(updated, (*row, 3))
                self.assert_check(self.check(), "warning", "継続中1件")
        # 片方のAIを使えないときの判断待ちと本人の操作待ちは、停止ではなく未完了として示す。
        self.ledger(updated, ("evaluation:2026-12-26-13", "auto", "ai-unavailable", 9), ("connection:grok-web", "owner", "signed-out", 30),
                    ("waiting:recent", "wait", "recent", 30), ("round:2026-12-26-13", "wait", "partial", 1), ("top-point:1", "manual", "waiting", 40),
                    missed=[{"date": "2026-12-26", "slot": 7}, {"date": "2026-12-25", "slot": 7}])
        self.assert_check(self.check(), "warning", "本人の操作待ち1件・継続中1件・手動対応の候補1件・観測・時期待ち1件・本日の欠測2件")
        # 手動対応だけが残っているときも、未完了なしとは示さない。
        self.ledger(updated, ("top-point:1", "manual", "waiting", 40))
        self.assert_check(self.check(), "warning", "手動対応の候補1件")
        # 観測・時期待ちだけのときは、警告にはせず件数を示す。
        self.ledger(updated, ("waiting:recent", "wait", "recent", 30), ("waiting:registration-wait", "wait", "registration-wait", 30))
        self.assert_check(self.check(), "ok", "観測・時期待ち2件")
        self.assertNotIn("未完了なし", self.check().detail)
        # 今の回の一部取得は、待ちではなく欠測として数える。
        self.ledger(updated, ("round:2026-12-26-13", "wait", "partial", 1))
        self.assert_check(self.check(), "warning", "未完了あり（本日の欠測1件）")
        self.write_json(self.saved, {"updated_at": "不明"})
        self.assert_check(self.check(), "fail", "確認できません")

    def test_a_blocked_workspace_is_a_failure_that_names_the_action(self):
        updated = AT - timedelta(minutes=20)
        others = [("top-point:1", "manual", "waiting", 40), ("release:2026-12-26-07", "manual", "submitted", 40)]
        self.ledger(updated, *others)
        self.assert_check(self.check(), "warning", "手動対応の候補2件")
        # 止まった直後でも、時間を待たずに知らせる。
        self.ledger(updated, *others, ("workspace:daily-site", "manual", "unknown-change", 0))
        self.assert_check(self.check(), "fail", "workspace:daily-site。workspace:daily-siteの操作")

    def test_the_search_check_is_part_of_the_monitor_report(self):
        with patch("monitor.public_check", return_value=(Check("public", "公開", "ok", "正常"), True)), \
                patch("monitor.released_config", return_value={}):
            for name in ("local_check", "github_check", "disk_check", "editorial_check", "analytics_check", "browser_check"):
                self.stack.enter_context(patch(f"monitor.{name}", return_value=Check(name, name, "ok", "正常")))
            self.states["search-retry"] = None
            self.assertEqual(monitor.run_monitor({"origin": ORIGIN}, True, self.folder, AT), 1)
        rows = {row["key"]: row for row in self.read_json(self.folder / "latest.json")["checks"]}
        self.assertEqual(rows["search"]["status"], "fail")


if __name__ == "__main__":
    unittest.main()
