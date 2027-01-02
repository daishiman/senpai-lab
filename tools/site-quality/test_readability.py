"""ブラウザーなしで経路、判定の境界、確認表を確かめる。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import 見やすさ点検 as audit


def sample(width=390, count=0):
    return {
        "page": "/", "width": width, "viewportHeight": dict(audit.SIZES)[width], "overflow": 0, "fixedRatio": 0.30,
        "long": [{"kind": "文", "chars": 91, "text": "例"}] * count, "opened": {"total": 9, "inside": 9, "footer": 9},
        "closed": {"visible": 0}, "screens": 30, "issues": [],
    }


class RoutesTest(unittest.TestCase):
    def test_exact_then_longest_prefix(self):
        paths = ["/articles/", "/articles/*", "/articles/topic/*", "/articles/topic/example/"]
        routes = ["/articles/", "/articles/a/", "/articles/topic/b/", "/articles/topic/example/"]
        self.assertEqual(audit.match_routes(routes, dict.fromkeys(paths)), (dict(zip(routes, paths)), []))

    def test_missing_and_unused(self):
        matches, errors = audit.match_routes(
            ["/articles/", "/new/", "/articles/a/"], {"/articles/*": {}, "/old/": {}})
        self.assertEqual(matches, {"/articles/a/": "/articles/*"})
        self.assertEqual(errors, ["確認項目なし /articles/", "確認項目なし /new/", "対応ページなし /old/"])

    def test_exact_rule_can_leave_pattern_unused(self):
        matches, errors = audit.match_routes(["/a/b/"], {"/a/*": {}, "/a/b/": {}})
        self.assertEqual(matches, {"/a/b/": "/a/b/"})
        self.assertEqual(errors, ["対応ページなし /a/*"])

    def test_required_review_items(self):
        rule = {"目的": "読む", "最初の画面": "題名", "次に押す所": "目次", "人が見る点": ["位置", "順序"]}
        audit.validate_rules({"/": rule})
        for change in ({"許容数": -1}, {"許容数": True}, {"許容数": 1, "理由": "既存の段落"}, {"目的": " "},
                       {"人が見る点": ["位置"]}, {"人が見る点": ["位置"] * 5}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                audit.validate_rules({"/": {**rule, **change}})


class JudgmentTest(unittest.TestCase):
    def test_long_and_fixed_limits(self):
        self.assertIn("固定欄", audit.judge({**sample(), "fixedRatio": 0.30001})[0])
        self.assertEqual(audit.judge({**sample(320), "fixedRatio": 204 / 568}), [])
        self.assertIn("本文の高さ 312px", audit.judge({**sample(320), "fixedRatio": 0.45})[0])
        self.assertEqual(audit.judge({**sample(768), "screens": 100, "fixedRatio": 0.9}), [])

    def test_unfolded_and_zoomed(self):
        self.assertEqual(audit.judge({**sample(), "unfolded": ["44px未満 a"]}), ["欄を開いた状態 44px未満 a"])
        for item in ("下の帯が画面外 無料相談 左335 右521", "横にはみ出し 40px（span「料金」）"):
            with self.subTest(item=item):
                self.assertEqual(audit.judge({**sample(), "zoomed": [item]}), [f"文字2倍で{item}"])

    def test_each_issue_fails(self):
        for key in ("over", "small", "tiny", "groups"):
            with self.subTest(key=key):
                self.assertTrue(audit.judge({**sample(), key: ["対象"]}))
        self.assertTrue(audit.judge({**sample(), "overflow": 1}))

    def test_dock_count_clipping_and_close(self):
        self.assertEqual(audit.judge({**sample(), "opened": {"total": 10, "inside": 10, "footer": 10}}), [])
        for change in ({"opened": {"total": 10, "inside": 9, "footer": 10}}, {"opened": {"total": 9, "inside": 9, "footer": 10}},
                       {"opened": {"total": 0, "inside": 0, "footer": 0}}, {"opened": {}},
                       {"closed": {"visible": 1}}, {"closed": {}}):
            with self.subTest(change=change):
                self.assertTrue(audit.judge({**sample(280), **change}))
                self.assertFalse(audit.judge({**sample(768), **change}))

    def test_long_text_fails_at_every_width(self):
        for width, _ in audit.SIZES:
            with self.subTest(width=width):
                self.assertEqual(audit.judge(sample(width)), [])
                self.assertEqual(audit.judge(sample(width, 1)), ["長い文・段落 1件（文91字「例」）"])
                self.assertIn("長い文・段落 3件（文91字「例」）", audit.judge(sample(width, 3)))

    def test_human_review_stays_blank(self):
        rules = {"/": {"目的": "探す", "最初の画面": "分類", "次に押す所": "目次",
                       "人が見る点": ["区切り", "順路"]}}
        rows = [sample(width) for width, _ in audit.SIZES]
        rows[0]["image"] = "top.png"
        with TemporaryDirectory() as directory, patch("builtins.print"):
            output = Path(directory)
            self.assertEqual(audit.save(output, ["/"], {"/": "/"}, rules, [], rows), 0)
            table = (output / audit.TABLE).read_text(encoding="utf-8")
            self.assertEqual(table.count("☐"), 4)
            self.assertIn("指摘なし", table)
            self.assertIn("[280px](top.png)", table)
            self.assertEqual(rules["/"]["人が見る点"], ["区切り", "順路"])
            rows[1]["issues"] = ["測定失敗"]
            self.assertEqual(audit.save(output, ["/"], {"/": "/"}, rules, [], rows), 1)
            report = json.loads((output / "readability-result.json").read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "fail")
            self.assertEqual(report["review"]["/"]["status"], "fail")


if __name__ == "__main__":
    unittest.main()
