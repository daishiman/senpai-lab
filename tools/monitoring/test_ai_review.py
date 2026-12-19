from datetime import datetime
import os
import json
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from ai_review import review, subscription_env, validate
from isolated_validation import GIT, SANDBOX, ValidationSandbox, available_loopback_port, browser_executable
from monitor_common import JST


HOST_SANDBOX = (
    sys.platform == "darwin" and SANDBOX.is_file() and GIT.is_file()
    and os.environ.get("SENPAI_VALIDATION_SANDBOX") != "1"
)


class AIReviewTest(unittest.TestCase):
    def test_sandbox_rejects_invalid_port_and_unavailable_platform(self):
        with TemporaryDirectory() as tmp:
            parent = Path(tmp)
            work, scratch = parent / 'work', parent / 'scratch'
            work.mkdir()
            scratch.mkdir()
            with self.assertRaises(ValueError):
                ValidationSandbox(work, scratch, loopback_port=0)
            sandbox = ValidationSandbox(work, scratch, loopback_port=54321)
            self.assertIn('localhost:54321', sandbox.profile())
            with patch('isolated_validation.sys.platform', 'linux'), self.assertRaises(OSError):
                sandbox.run(['fixture'])

    def test_sandbox_command_timeout_kills_its_process_group(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            work, scratch = root / 'work', root / 'scratch'
            work.mkdir()
            scratch.mkdir()
            sandbox = ValidationSandbox(work, scratch, chrome=root / 'chrome')
            sandbox_program = root / 'sandbox-exec'
            sandbox_program.touch()
            proc = Mock(pid=123, returncode=0)
            proc.communicate.side_effect = [('output', None), subprocess.TimeoutExpired('fixture', 1)]
            with patch('isolated_validation.sys.platform', 'darwin'), patch('isolated_validation.SANDBOX', sandbox_program), \
                 patch('isolated_validation.subprocess.Popen', return_value=proc), patch('isolated_validation.os.killpg') as kill:
                self.assertEqual(sandbox.run(['fixture']).stdout, 'output')
                with self.assertRaises(subprocess.TimeoutExpired):
                    sandbox.run(['fixture'], timeout=1)
                kill.assert_called_once()

    def test_browser_selection_and_git_failure_do_not_depend_on_host(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            package = root / 'playwright'
            browser_meta = package / 'driver/package/browsers.json'
            browser_meta.parent.mkdir(parents=True)
            browser_meta.write_text(json.dumps({'browsers': [{'name': 'chromium-headless-shell', 'revision': '123'}]}))
            shell = root / 'Library/Caches/ms-playwright/chromium_headless_shell-123/chrome-headless-shell-mac-arm64/chrome-headless-shell'
            shell.parent.mkdir(parents=True)
            shell.touch()
            with patch('isolated_validation.find_spec', return_value=Mock(origin=str(package / '__init__.py'))), \
                 patch('pathlib.Path.home', return_value=root), patch('isolated_validation.platform.machine', return_value='arm64'):
                self.assertEqual(browser_executable(), shell)
                shell.unlink()
                self.assertNotEqual(browser_executable(), shell)
            sandbox = ValidationSandbox(root, root, chrome=root / 'chrome')
            with patch.object(sandbox, 'run', return_value=subprocess.CompletedProcess([], 1, stdout='fixture')), self.assertRaises(ValueError):
                sandbox.git(root, 'status')

    @patch("ai_review.included_allowance")
    def test_cost_confirmation_requires_boolean_true(self, allowance):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for settings in (
                {"ai_enabled": "true", "auto_reload_off_confirmed": True},
                {"ai_enabled": True, "auto_reload_off_confirmed": "false"},
            ):
                with self.subTest(settings=settings):
                    result = review(root, root, [], settings, datetime.now(JST), False)
                    self.assertEqual(result["status"], "deferred")
            allowance.assert_not_called()

    def test_credentials_are_not_inherited(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sample", "CODEX_API_KEY": "sample",
                                     "CLOUDFLARE_API_TOKEN": "sample", "GOOGLE_APPLICATION_CREDENTIALS": "sample"}):
            self.assertFalse(any(name in subscription_env() for name in (
                "OPENAI_API_KEY", "CODEX_API_KEY", "CLOUDFLARE_API_TOKEN", "GOOGLE_APPLICATION_CREDENTIALS"
            )))
            with TemporaryDirectory() as directory:
                parent = Path(directory)
                work = parent / "work"
                scratch = parent / "scratch"
                work.mkdir()
                scratch.mkdir()
                env = ValidationSandbox(work, scratch).environment()
                self.assertEqual(Path(env["HOME"]), scratch.resolve() / "home")
                self.assertFalse(set(env) & {"OPENAI_API_KEY", "CODEX_API_KEY", "CLOUDFLARE_API_TOKEN",
                                             "GOOGLE_APPLICATION_CREDENTIALS"})

    def test_changed_dependency_or_test_requires_manual_review(self):
        for name in ("site/package-lock.json", "tools/aio/test_aio.py", "tools/site-quality/quality.py"):
            with self.subTest(path=name), TemporaryDirectory() as directory:
                root = Path(directory)
                output = root / "検証.log"
                self.assertFalse(validate(root, output, root, {name}))
                self.assertIn("独立した確認", output.read_text())

    @unittest.skipUnless(HOST_SANDBOX, "MacホストでのみOS隔離を検査")
    def test_sandbox_denies_external_network_home_and_writes(self):
        # 実ホームにテスト専用のファイルだけを用意し、資格情報そのものは扱わない。
        with TemporaryDirectory(dir=Path.home(), prefix=".senpai-isolation-test-") as directory:
            root = Path(directory).resolve()
            work, scratch = root / "work", root / "scratch"
            work.mkdir()
            scratch.mkdir()
            outside = root / "sentinel"
            outside.write_text("外部ファイル")
            (work / "link").symlink_to(outside)
            code = """
from pathlib import Path
import os
import socket
import sys

outside = Path(sys.argv[1])
for path in (outside, Path("link"), Path("/System/Volumes/Data" + str(outside))):
    try:
        path.read_bytes()
    except (PermissionError, FileNotFoundError):
        pass
    else:
        raise AssertionError("外部のファイルを読み取れた")

for path in (outside, outside.parent / "created"):
    try:
        path.write_text("書き込み")
    except PermissionError:
        pass
    else:
        raise AssertionError("外部への書き込みが可能")

assert "OPENAI_API_KEY" not in os.environ
Path("inside").write_text("ok")
Path(os.environ["TMPDIR"], "temp").write_text("ok")
with socket.socket() as server:
    server.bind(("127.0.0.1", int(sys.argv[2])))
    server.listen()
    with socket.create_connection(server.getsockname(), timeout=1):
        connection, _ = server.accept()
        connection.close()
try:
    socket.create_connection(("192.0.2.1", 80), timeout=1)
except PermissionError:
    pass
else:
    raise AssertionError("外部ネットワークが遮断されていない")
try:
    socket.create_connection(("127.0.0.1", int(sys.argv[3])), timeout=1)
except PermissionError:
    pass
else:
    raise AssertionError("検査用以外のローカルサービスに接続できる")
"""
            with socket.socket() as unrelated, patch.dict(os.environ, {"OPENAI_API_KEY": "sample"}):
                unrelated.bind(("127.0.0.1", 0))
                unrelated.listen()
                port = available_loopback_port()
                result = ValidationSandbox(work, scratch, loopback_port=port).run(
                    [sys.executable, "-c", code, str(outside), str(port), str(unrelated.getsockname()[1])], timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(outside.read_text(), "外部ファイル")
            self.assertFalse((outside.parent / "created").exists())

    @unittest.skipUnless(HOST_SANDBOX, "MacホストでのみOS隔離を検査")
    @patch("ai_review.validate", return_value=False)
    @patch("ai_review.included_allowance", return_value=(True, "利用枠確認"))
    @patch("ai_review.codex_run")
    def test_failed_validation_retains_patch_and_source(self, codex, allowance, validator):
        def simulated(snapshot, message, output):
            (snapshot / "README.md").write_text("改善候補")
            output.write_text("確認結果")
            return True

        codex.side_effect = simulated
        with TemporaryDirectory() as directory:
            parent = Path(directory)
            root, folder = parent / "source", parent / "private"
            root.mkdir()
            folder.mkdir()
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            (root / "README.md").write_text("元の情報")
            result = review(root, folder, [], {"ai_enabled": True, "auto_reload_off_confirmed": True},
                            datetime.now(JST), False)
            self.assertEqual(result["status"], "failed", result)
            self.assertEqual((root / "README.md").read_text(), "元の情報")
            self.assertEqual(len(list(folder.glob("reviews/*/検証未合格.patch"))), 1)
            self.assertFalse(list(folder.glob("reviews/*/改善候補.patch")))
            allowance.assert_called_once()
            validator.assert_called_once()


if __name__ == "__main__":
    unittest.main()
