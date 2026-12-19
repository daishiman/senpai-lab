#!/usr/bin/env python3
"""監視本体の依存に頼らず、定期監視の停止を点検する。"""

from datetime import datetime, timedelta
import json
import os
import subprocess
from monitor_common import FOLDER, JST, MONITOR_LABEL, launch_job, load_state, notify, write_json


def watchdog(folder, now):
    path = folder / "watchdog.json"
    state, _ = load_state(path, now)
    try:
        latest = json.loads((folder / "heartbeat.json").read_text(encoding="utf-8"))
        age = now - datetime.fromisoformat(latest["checked_at"])
        stale = age > timedelta(minutes=75)
    except (OSError, ValueError, TypeError, KeyError):
        stale = True
    if not stale:
        if state.get("alerted"):
            notify("監視ジョブの復旧を確認しました")
        write_json(path, {"checked_at": now.isoformat(), "alerted": False})
        return 0
    try:
        job_state, _ = launch_job(MONITOR_LABEL)
    except (OSError, subprocess.SubprocessError):
        job_state = None
    # スリープ復帰時の最初の稼働中チェックは猶予を与える。
    if job_state == "running" and not state.get("stale_seen"):
        write_json(path, {"checked_at": now.isoformat(), "stale_seen": True, "alerted": False})
        return 0
    if not state.get("alerted"):
        state.update(checked_at=now.isoformat(), stale_seen=True, alerted=True)
        write_json(path, state)
        notify("監視の更新が75分以上途絶えています。監視ログを確認してください")
        if job_state and job_state != "running":
            try:
                subprocess.run(["/bin/launchctl", "kickstart", f"gui/{os.getuid()}/{MONITOR_LABEL}"], capture_output=True, timeout=10)
            except (OSError, subprocess.SubprocessError):
                pass
    write_json(path, {**state, "checked_at": now.isoformat()})
    return 0


if __name__ == "__main__":
    FOLDER.mkdir(mode=0o700, parents=True, exist_ok=True)
    raise SystemExit(watchdog(FOLDER, datetime.now(JST)))
