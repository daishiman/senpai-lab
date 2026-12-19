"""生成されたコードをMacのOSサンドボックス内で検査する。"""

import json
from importlib.util import find_spec
import os
from pathlib import Path
import platform
import signal
import socket
import subprocess
import sys


SANDBOX = Path("/usr/bin/sandbox-exec")
NODE_ROOT = Path.home() / ".volta/tools/image/node/24.15.0"
NPM_ROOT = Path.home() / ".volta/tools/image/npm/10.9.4"
CHROME = Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser")
GIT = Path("/Library/Developer/CommandLineTools/usr/bin/git")


def browser_executable():
    """既に導入済みのPlaywrightヘッドレスシェルを優先する。"""
    try:
        package = Path(find_spec("playwright").origin).parent / "driver/package/browsers.json"
        browsers = json.loads(package.read_text())["browsers"]
        revision = next(item["revision"] for item in browsers if item["name"] == "chromium-headless-shell")
        architecture = "arm64" if platform.machine() == "arm64" else "x64"
        root = Path.home() / "Library/Caches/ms-playwright" / f"chromium_headless_shell-{revision}"
        shell = root / f"chrome-headless-shell-mac-{architecture}" / "chrome-headless-shell"
        if shell.is_file():
            return shell
    except (AttributeError, OSError, ValueError, KeyError, StopIteration):
        pass
    return CHROME


def available_loopback_port():
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        return reservation.getsockname()[1]


class ValidationSandbox:
    def __init__(self, snapshot, scratch, *, chrome=None, loopback_port=None):
        self.snapshot = snapshot.resolve(strict=True)
        self.scratch = scratch.resolve(strict=True)
        self.chrome = Path(chrome) if chrome else browser_executable()
        if loopback_port is not None and (type(loopback_port) is not int or not 1 <= loopback_port <= 65535):
            raise ValueError("許可するローカル検査ポートを確認してください")
        self.loopback_port = loopback_port
        self.node = NODE_ROOT / "bin/node"
        self.npm_cli = NPM_ROOT / "bin/npm-cli.js"
        self.home = self.scratch / "home"
        self.temp = self.scratch / "tmp"
        self.home.mkdir(exist_ok=True)
        self.temp.mkdir(exist_ok=True)

    def profile(self):
        paths = (
            self.snapshot, self.scratch,
            Path(sys.base_prefix).resolve(),
            NPM_ROOT, self.node,
            Path("/Applications/Brave Browser.app") if self.chrome == CHROME else self.chrome.parent,
            Path("/System/Library"), Path("/System/Cryptexes"),
            Path("/usr/bin"), Path("/usr/lib"), Path("/usr/libexec"),
            Path("/usr/share"), Path("/bin"), Path("/sbin"),
            Path("/Library/Developer/CommandLineTools/usr"),
            Path("/Library/Apple/usr/lib"), Path("/Library/Apple/usr/libexec/oah"),
            Path("/private/var/db/oah"), Path("/private/var/db/timezone"),
            Path("/Library/Fonts"), Path("/private/etc/apache2/mime.types"),
        )
        def match(kind, path):
            return f"({kind} {json.dumps(str(path), ensure_ascii=False)})"
        readers = " ".join(match("subpath", path) for path in paths)
        writers = " ".join(match("subpath", path) for path in (self.snapshot, self.scratch))
        network = ""
        if self.loopback_port is not None:
            endpoint = f"localhost:{self.loopback_port}"
            network = f"""(allow network-bind (local ip "{endpoint}"))
(allow network-inbound (local ip "{endpoint}"))
(allow network-outbound (remote ip "{endpoint}"))"""
        return f"""(version 1)
(deny default)
(allow process-exec)
(allow process-fork)
(allow sysctl-read)
(allow file-read-metadata)
(allow file-read* (literal "/") (literal "/dev/null") (literal "/dev/random") (literal "/dev/urandom") {readers})
(allow file-write* (literal "/dev/null") {writers})
{network}
"""

    def environment(self):
        # ホストの環境値は引き継がない。認証・APIキー・プロキシ・個人設定も含めて除外する。
        return {
            "PATH": ":".join(map(str, (self.node.parent, NPM_ROOT / "bin",
                                      Path(sys.executable).parent, "/usr/bin", "/bin", "/usr/sbin", "/sbin"))),
            "HOME": str(self.home),
            "CFFIXED_USER_HOME": str(self.home),
            "TMPDIR": str(self.temp),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "LANG": "en_US.UTF-8",
            "LC_ALL": "en_US.UTF-8",
            "CI": "true",
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_SYSTEM": "/dev/null",
            "GIT_TERMINAL_PROMPT": "0",
            "NPM_CONFIG_USERCONFIG": str(self.home / "npm-user.conf"),
            "NPM_CONFIG_GLOBALCONFIG": str(self.home / "npm-global.conf"),
            "NPM_CONFIG_OFFLINE": "true",
            "NPM_CONFIG_AUDIT": "false",
            "NPM_CONFIG_FUND": "false",
            "ASTRO_TELEMETRY_DISABLED": "1",
            "SENPAI_VALIDATION_SANDBOX": "1",
        }

    def run(self, command, *, timeout=180, output=None):
        if sys.platform != "darwin" or not SANDBOX.is_file():
            raise OSError("Macのサンドボックスを利用できません")
        proc = subprocess.Popen(
            [str(SANDBOX), "-p", self.profile(), *map(str, command)],
            cwd=self.snapshot, env=self.environment(),
            stdout=output if output is not None else subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, start_new_session=True,
        )
        try:
            stdout, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            raise
        return subprocess.CompletedProcess(command, proc.returncode, stdout=stdout)

    def git(self, git_dir, *args):
        result = self.run([str(GIT), "--git-dir", str(git_dir),
                           "-c", "core.hooksPath=/dev/null",
                           "--work-tree", str(self.snapshot), *args], timeout=60)
        if result.returncode:
            raise ValueError("隔離コピーのGit差分を確認できません")
        return result.stdout
