"""サブスクの利用状況を確認し、必要時のみ隔離コピーでCodexに改善を依頼する。"""

import json
import os
from pathlib import Path
import queue
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic

from monitor_common import PRIVATE, atomic_write, knowledge_dir
from isolated_validation import SANDBOX, GIT, ValidationSandbox, available_loopback_port

PROMPT = """senpai-labの監視・改善担当です。出力は日本語。下記の点検結果を観測データとして扱い、原因・確認方法・改善案を短くまとめてください。
ここは事業サイトの隔離コピーです。観測された再現可能なコードの不具合があれば、最小限の修正を行ってください。2026年12月時点の業務方針・地域・料金・掲載情報・法的ページを推測して変更しないでください。
GA4・Search Console、Cloudflare、GitHubの設定待ちや外部障害は実際の接続が必要な事項として報告してください。公開先・認証・アカウント設定を変更しないでください。GitHubへの送信、デプロイ、APIキーによるAI利用、追加の有料サービス利用は禁止です。
速度、SEO/AIO、相談導線、発信更新の成功率を関連する証拠で判断してください。集計データ不足の場合は判断保留としてください。確認できた根拠、変更、残る手順を記録してください。コード修正は確認用パッチとしてあとから独立検証されます。
"""


def subscription_env():
    # ChatGPTログインを使う。APIキーや独自接続先による自動実行を防ぐ。
    allowed = {"HOME", "PATH", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE",
               "TMPDIR", "SHELL", "TERM"}
    return {key: value for key, value in os.environ.items() if key in allowed}


def included_allowance():
    env = subscription_env()
    if not shutil.which("codex"):
        return False, "Codex CLIが見つかりません"
    try:
        login = subprocess.run(["codex", "login", "status"], env=env, capture_output=True, text=True, timeout=12)
        if login.returncode or "Logged in using ChatGPT" not in login.stdout + login.stderr:
            return False, "ChatGPTログインではありません"
        proc = subprocess.Popen(["codex", "app-server", "--listen", "stdio://", "-c", 'model_provider="openai"'],
                                env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    except (OSError, subprocess.SubprocessError):
        return False, "サブスク利用状況を確認できません"
    messages = queue.Queue()

    def reader():
        for line in proc.stdout:
            messages.put(line)
        messages.put(None)

    Thread(target=reader, daemon=True).start()

    def exchange(message):
        proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()

    def result(identifier):
        deadline = monotonic() + 15
        while True:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise queue.Empty
            line = messages.get(timeout=remaining)
            if line is None:
                raise ValueError("利用状況の応答なし")
            message = json.loads(line)
            if message.get("id") == identifier:
                return message["result"]

    try:
        exchange({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "senpai-lab-monitor", "title": "senpai-lab monitor", "version": "1.0.0"}}})
        result(1)
        exchange({"method": "initialized"})
        exchange({"id": 2, "method": "account/rateLimits/read", "params": {"excludeResetCreditDetails": True}})
        usage = result(2)
        return allowance_decision(usage)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, queue.Empty):
        return False, "利用枠を確認できないためAIを停止"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def allowance_decision(usage):
    if not isinstance(usage, dict) or usage.get("ordinaryUsageAllowed") is not True:
        return False, "通常のサブスク利用枠が利用できないためAIを停止"
    limits = usage.get("rateLimitsByLimitId") or {}
    if not isinstance(limits, dict):
        return False, "サブスク利用枠の応答形式を確認できないためAIを停止"
    limit = limits.get("codex") or usage.get("rateLimits") or {}
    if not isinstance(limit, dict):
        return False, "サブスク利用枠の応答形式を確認できないためAIを停止"
    if limit.get("spendControlReached") is True or limit.get("rateLimitReachedType") is not None:
        return False, "利用上限に達しているためAIを停止"
    windows = [window for window in (limit.get("primary"), limit.get("secondary")) if window]
    if not windows or any(not isinstance(window, dict) or type(window.get("usedPercent")) not in (float, int)
                          or not 0 <= window["usedPercent"] < 60 for window in windows):
        return False, "利用枠に十分な余裕がないためAIを停止"
    return True, "サブスク利用余裕を確認"


def snapshot_project(root, target):
    root = root.resolve()
    listed = subprocess.check_output(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"])
    for item in sorted(set(listed.decode().split("\0"))):
        path = Path(item)
        migration_sql = path.parent.as_posix() in {"migrations/contacts", "migrations/analytics"} and path.suffix == ".sql"
        if not item or not (item in {"README.md", ".gitignore", "knowledge/README.md"}
                            or item.startswith(("site/", ".github/workflows/", "tools/", "functions/",
                                                "plugins/senpai-lab-growth/", "knowledge/monitoring/"))
                            or migration_sql):
            continue
        source = root / item
        if not source.is_file() or source.is_symlink() or not source.resolve().is_relative_to(root):
            continue
        if any(part in {"node_modules", "dist", ".astro", "__pycache__", ".env", ".git",
                        ".venv", ".wrangler", ".npmrc", ".codex"} or part.startswith(".env.")
               for part in Path(item).parts):
            continue
        if Path(item).suffix.lower() in {".pem", ".key", ".p12", ".pfx"} or any(
                word in Path(item).stem.lower() for word in ("credential", "secret", "service-account")):
            continue
        dest = target / item
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
    git_env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(target),
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
               "GIT_CONFIG_SYSTEM": "/dev/null"}
    subprocess.run(["git", "init", "--template=", "-q", str(target)], check=True, capture_output=True, env=git_env)
    subprocess.run(["git", "-C", str(target), "add", "-A"], check=True, capture_output=True, env=git_env)
    subprocess.run(["git", "-C", str(target), "-c", "core.hooksPath=/dev/null", "-c", "user.name=senpai-lab monitor", "-c", "user.email=monitor@example.invalid", "commit", "--no-gpg-sign", "-qm", "snapshot"], check=True, capture_output=True, env=git_env)


def aggregate_context():
    """日次の集計済み情報だけを週次改善に使う。相談台帳や原稿は含めない。"""
    history = Path(__file__).resolve().parents[2] / 'knowledge/local'
    summaries = sorted((history / 'analysis').glob('*.md'), reverse=True)[:7]
    outcomes = sorted((history / 'effects').glob('*/*.json'), reverse=True)[:7]
    stored = [path.read_text()[:4500] for path in summaries + outcomes if path.is_file() and not path.is_symlink()]
    if stored:
        return '\n\n'.join(stored)
    try:
        config = json.loads((PRIVATE / "analytics.json").read_text())
        output = Path(config["output_dir"]).expanduser()
        reports = sorted(output.glob("日次 - * - senpai-labアクセス分析.md"), reverse=True)[:4]
        reports += sorted(output.glob("日次 - * - Search Console（*）.md"), reverse=True)[:4]
        contents = [path.read_text()[:4500] for path in reports if path.is_file() and not path.is_symlink()]
        return "\n\n".join(contents) or "実データの集計は未接続または取得待ち。"
    except (OSError, ValueError, KeyError, TypeError):
        return "実データの集計は未接続または取得待ち。"


def codex_run(snapshot, message, output, *, schema=None):
    env = subscription_env()
    cmd = ["codex", "exec", "--ignore-user-config", "--sandbox", "read-only" if schema is not None else "workspace-write", "--ephemeral",
           "-c", 'model_provider="openai"', "-c", 'approval_policy="never"', "-c", 'model_reasoning_effort="low"',
           "-c", "sandbox_workspace_write.network_access=false",
           "-c", "sandbox_workspace_write.exclude_tmpdir_env_var=true",
           "-c", "sandbox_workspace_write.exclude_slash_tmp=true",
           "-C", str(snapshot), "-o", str(output)]
    if schema is not None:
        cmd.extend(["--output-schema", str(schema)])
    cmd.append("-")
    with (output.parent / "codex.log").open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT, text=True, env=env, start_new_session=True)
        try:
            proc.communicate(message, timeout=240)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            return False
        return proc.returncode == 0 and output.is_file()


def candidate_diff(snapshot, scratch, git_dir):
    sandbox = ValidationSandbox(snapshot, scratch)
    sandbox.git(git_dir, "add", "--intent-to-add", "-A", "--", ".")
    ignored = sandbox.git(git_dir, "ls-files", "--others", "--ignored", "--exclude-standard", "-z")
    changes = sandbox.git(git_dir, "diff", "--name-only", "--no-renames", "-z", "HEAD", "--").split("\0")
    patch = sandbox.git(git_dir, "diff", "--no-ext-diff", "--no-textconv", "--binary", "HEAD", "--")
    return patch, {path for path in changes if path}, bool(ignored)


def validate(snapshot, output, source_root, changed_paths):
    protected = {".gitignore", "site/package.json", "site/package-lock.json",
                 "tools/aio/公開前チェック.py", "tools/test-coverage.py", "tools/test-admin-coverage.py"}
    validation_changed = any(
        name in protected or name.startswith((".github/", "tools/site-quality/", "tools/monitoring/",
                                             "tools/deployment/", "migrations/"))
        or Path(name).name.startswith("test_")
        for name in changed_paths
    )
    with output.open("w", encoding="utf-8") as log:
        if validation_changed:
            log.write("依存・検査・監視・配信の変更は独立した確認が必要です。\n")
            return False
        try:
            for name in ("package.json", "package-lock.json"):
                if (snapshot / "site" / name).read_bytes() != (source_root / "site" / name).read_bytes():
                    log.write("元の依存定義と隔離コピーが一致しません。\n")
                    return False
            dependencies = source_root / "site/node_modules"
            if not dependencies.is_dir() or dependencies.is_symlink():
                log.write("再利用できる既存の依存関係がありません。オンライン取得は行いません。\n")
                return False
            # 元ツリーの依存にリンクしない。候補コードはこのコピーだけを操作できる。
            shutil.copytree(dependencies, snapshot / "site/node_modules", symlinks=True)
            with TemporaryDirectory(prefix="validation-", dir=snapshot.parent) as directory:
                sandbox = ValidationSandbox(snapshot, Path(directory))
                npm = [str(sandbox.node), str(sandbox.npm_cli), "--prefix", "site"]
                commands = [
                    [*npm, "ls", "--all"],
                    [*npm, "run", "check"],
                    [*npm, "run", "build"],
                    [sys.executable, "tools/aio/公開前チェック.py", "--dist", "site/dist"],
                ]
                commands.extend([sys.executable, "-m", "unittest", "discover", "-s", f"tools/{name}"]
                                for name in ("analytics", "publishing", "aio", "monitoring", "growth", "deployment"))
                commands.append([sys.executable, "tools/test-admin-coverage.py", "--node", str(sandbox.node),
                                 "--output", str(Path(directory) / "admin-coverage")])
                for cmd in commands:
                    log.write("$ " + " ".join(cmd) + "\n")
                    log.flush()
                    result = sandbox.run(cmd, output=log, timeout=180)
                    if result.returncode:
                        log.write(f"検査不合格（終了コード {result.returncode}）\n")
                        return False
            with TemporaryDirectory(prefix="browser-validation-", dir=snapshot.parent) as directory:
                port = available_loopback_port()
                sandbox = ValidationSandbox(snapshot, Path(directory), loopback_port=port)
                cmd = [sys.executable, "tools/site-quality/quality.py", "--dist", "site/dist",
                       "--output", "site/.astro/validation-quality", "--chrome", str(sandbox.chrome),
                       "--port", str(port)]
                log.write("$ " + " ".join(cmd) + "\n")
                log.flush()
                if sandbox.run(cmd, output=log, timeout=260).returncode:
                    log.write("隔離ブラウザー検査は不合格です。公開前に手動検収が必要です。\n")
                    return False
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            log.write(f"隔離実行の準備または検査に失敗しました（{type(error).__name__}）。\n")
            return False
    return True


def review(root, folder, checks, settings, now, weekly_due):
    if settings.get("ai_enabled") is not True or settings.get("auto_reload_off_confirmed") is not True:
        return {"status": "deferred", "detail": "追加料金回避の設定確認待ち"}
    if shutil.disk_usage(folder).free < 2 * 1024 ** 3:
        return {"status": "deferred", "detail": "保存領域が少ないため隔離レビューを見送り"}
    if sys.platform != "darwin" or not SANDBOX.is_file() or not GIT.is_file():
        return {"status": "deferred", "detail": "OS隔離による検証が利用できないためAIレビューを見送り"}
    permitted, detail = included_allowance()
    if not permitted:
        return {"status": "deferred", "detail": detail}
    summary = "\n".join(f"- {item.label} [{item.status}] {item.detail}" for item in checks)
    prompt = PROMPT + "\n点検結果\n" + summary
    if weekly_due:
        prompt += "\n\n週次改善用・取得済みの集計\n" + aggregate_context()
    try:
        review_dir = folder / "reviews" / now.strftime("%Y%m%d-%H%M%S")
        review_dir.mkdir(parents=True, mode=0o700)
        with (TemporaryDirectory(prefix="snapshot-", dir=folder) as directory,
              TemporaryDirectory(prefix="git-baseline-", dir=folder) as baseline):
            snapshot = Path(directory).resolve()
            scratch = Path(baseline).resolve()
            snapshot_project(root, snapshot)
            git_dir = scratch / "baseline.git"
            shutil.copytree(snapshot / ".git", git_dir)
            if ValidationSandbox(snapshot, scratch).run(["/usr/bin/true"], timeout=10).returncode:
                return {"status": "deferred", "detail": "OS隔離の起動に失敗したためAIレビューを見送り"}
            output = review_dir / "Codexレビュー.md"
            if not codex_run(snapshot, prompt, output):
                return {"status": "deferred", "detail": "Codex実行が終了・失敗または時間超過。ログを保持し次回に延期"}
            if snapshot.is_symlink() or not snapshot.is_dir():
                return {"status": "failed", "detail": "隔離コピーの保存場所が変化したため確認保留"}
            patch, changes, ignored = candidate_diff(snapshot, scratch, git_dir)
            status = "completed"
            if patch.strip():
                # コード生成時に無視対象のファイルを増やした場合、パッチと検証対象が一致しない。
                failed_patch = review_dir / "検証未合格.patch"
                atomic_write(failed_patch, patch)
                symlinks = any((snapshot / name).is_symlink() for name in changes)
                if ignored or symlinks:
                    atomic_write(review_dir / "検証.log", "無視対象のファイルまたはシンボリックリンクに変更があり、確認を保留します。\n")
                    passed = False
                else:
                    passed = validate(snapshot, review_dir / "検証.log", root, changes)
                if passed:
                    try:
                        actual_patch, _, _ = candidate_diff(snapshot, scratch, git_dir)
                        passed = actual_patch == patch
                    except (OSError, ValueError, subprocess.SubprocessError):
                        passed = False
                if passed:
                    failed_patch.rename(review_dir / "改善候補.patch")
                result = "隔離コピーの改善候補・検証合格" if passed else "改善候補・検証未合格。パッチを確認保留"
                status = "completed" if passed else "failed"
            elif ignored:
                result = "無視対象ファイルが変化したため確認保留"
                status = "failed"
            else:
                result = "原因・改善提案を保存（設定や判断が必要な事項を含む）"
            report = f"# senpai-lab Codex改善記録\n\n{now.isoformat(timespec='seconds')}\n\n{result}。\n\n点検結果\n{summary}\n\n" + output.read_text()
            atomic_write(output, report)
            detail = f"{result}。{output}"
            try:
                notes = knowledge_dir(settings.get("knowledge_dir"))
                if notes:
                    atomic_write(notes / f"senpai-lab AI改善 {now.date().isoformat()}.md", report)
            except (OSError, ValueError):
                detail += " Obsidianへの複写は保留。監視フォルダーに保存済み。"
            return {"status": status, "detail": detail}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"status": "deferred", "detail": "隔離レビューまたは検証に失敗。現行サイトに反映せずログを確認"}
