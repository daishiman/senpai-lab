import json
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import aio調査 as aio


class AioTest(unittest.TestCase):
    def codex_events(self, *items):
        return "\n".join(json.dumps({"type": "item.completed", "item": item}) for item in (
            *items, {"type": "agent_message", "text": "候補を確認しました。"},
        ))

    def test_answer_without_search_stays_available_but_not_counted(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            row = {"質問ID": "Q01", "質問": "質問", "観点": "観点"}
            with patch.object(aio, "codex_env", return_value={}), \
                    patch.object(aio.subprocess, "run", return_value=CompletedProcess([], 0, self.codex_events(), "")):
                self.assertFalse(aio.observe("codex", row, output, 1))
            record = json.loads((output / "codex-Q01.json").read_text())
            self.assertEqual(record["取得状態"], "取得成功")
            self.assertEqual(record["検索状態"], "未確認")
            self.assertEqual(record["検索操作記録"], [])
            self.assertIn("候補", record["回答"])

    def test_completed_codex_search_counts_but_open_page_does_not(self):
        for action, expected in (("search", True), ("open_page", False)):
            stdout = self.codex_events({"type": "web_search", "action": {"type": action}})
            _, _, _, _, searched = aio.decode_answer("codex", stdout, None)
            self.assertEqual(searched, expected)

    def test_claude_failed_search_or_webfetch_does_not_count(self):
        for tool, error, expected in (("WebSearch", False, True), ("WebSearch", True, False), ("WebFetch", False, False)):
            events = [
                {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": tool}]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": error}]}},
                {"type": "result", "result": "回答", "is_error": False},
            ]
            _, _, _, _, searched = aio.decode_answer("claude", "\n".join(map(json.dumps, events)), None)
            self.assertEqual(searched, expected)

    def test_gemini_search_success_metric(self):
        for success in (0, 1):
            stdout = json.dumps({"response": "回答", "stats": {"tools": {"byName": {"google_web_search": {"success": success}}}}})
            _, _, _, _, searched = aio.decode_answer("gemini", stdout, None)
            self.assertEqual(searched, bool(success))

    def test_grok_needs_exported_web_search_record(self):
        with TemporaryDirectory() as directory:
            isolated = Path(directory)
            stdout = json.dumps({"text": "回答", "sessionId": "session"})
            for line, expected in (("- X Search: test", False), ("- Web Search: test", True)):
                (isolated / "transcript.md").write_text(line, encoding="utf-8")
                with patch.object(aio.subprocess, "run", return_value=CompletedProcess([], 0)):
                    _, _, _, _, searched = aio.decode_answer("grok", stdout, isolated)
                self.assertEqual(searched, expected)
            with patch.object(aio.subprocess, "run", return_value=CompletedProcess([], 1)):
                _, _, _, _, searched = aio.decode_answer("grok", stdout, isolated)
            self.assertFalse(searched)


if __name__ == "__main__":
    unittest.main()
