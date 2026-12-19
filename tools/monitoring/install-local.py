#!/usr/bin/env python3
"""Macへ監視ジョブを登録し、既存の設定を保全する。"""

import argparse
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys

from monitor_common import PRIVATE, ROOT, MONITOR_LABEL, WATCHDOG_LABEL, atomic_write, knowledge_dir

LABEL = MONITOR_LABEL


def install_agent(label, folder, arguments, interval):
    agent = Path.home() / "Library/LaunchAgents" / (label + ".plist")
    agent.parent.mkdir(parents=True, exist_ok=True)
    log = str(folder / ("scheduler.log" if label == LABEL else "watchdog.log"))
    plist = {
        "Label": label,
        "ProgramArguments": [sys.executable, str(ROOT / "tools/monitoring" / ("watchdog.py" if label == WATCHDOG_LABEL else "monitor.py")), *arguments],
        "WorkingDirectory": str(ROOT),
        "EnvironmentVariables": {"PATH": "/usr/local/bin:/opt/homebrew/bin:" + str(Path.home() / ".volta/bin") + ":/Library/Frameworks/Python.framework/Versions/3.11/bin:/usr/bin:/bin:/usr/sbin:/sbin"},
        "RunAtLoad": True,
        "StartInterval": interval,
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }
    domain = f"gui/{os.getuid()}"
    if subprocess.run(["/bin/launchctl", "print", f"{domain}/{label}"], capture_output=True).returncode == 0:
        subprocess.run(["/bin/launchctl", "bootout", f"{domain}/{label}"], check=True)
    agent.write_bytes(plistlib.dumps(plist))
    agent.chmod(0o600)
    subprocess.run(["/usr/bin/plutil", "-lint", str(agent)], check=True)
    subprocess.run(["/bin/launchctl", "bootstrap", domain, str(agent)], check=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--origin", required=True)
    cli.add_argument("--repo", required=True)
    cli.add_argument("--knowledge-dir", type=Path)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--enable-ai", action="store_true", help="追加クレジットの自動購入がオフと確認した場合のみ指定")
    mode.add_argument("--disable-ai", action="store_true", help="AIの自動実行を停止")
    args = cli.parse_args()
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    folder = PRIVATE / "monitoring"
    folder.mkdir(mode=0o700, exist_ok=True)
    folder.chmod(0o700)
    config = PRIVATE / "monitoring.json"
    settings = json.loads(config.read_text()) if config.exists() else {}
    settings.update(origin=args.origin, repo=args.repo)
    if args.knowledge_dir:
        settings["knowledge_dir"] = str(knowledge_dir(args.knowledge_dir))
    settings.setdefault("ai_enabled", False)
    settings.setdefault("auto_reload_off_confirmed", False)
    if args.enable_ai:
        settings.update(ai_enabled=True, auto_reload_off_confirmed=True)
    elif args.disable_ai:
        settings.update(ai_enabled=False, auto_reload_off_confirmed=False)
    atomic_write(config, json.dumps(settings, ensure_ascii=False, indent=2) + "\n")
    install_agent(WATCHDOG_LABEL, folder, [], 900)
    install_agent(LABEL, folder, ["--config", str(config)], 1800)
    print(f"30分ごとの監視と、15分ごとの停止点検を登録しました。設定 {config}")


if __name__ == "__main__":
    main()
