"""監視・AIレビュー・登録で共有する状態と非公開ファイルの扱い。"""

from dataclasses import dataclass
from datetime import datetime, timedelta
import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = Path.home() / ".senpai-lab"
JST = ZoneInfo("Asia/Tokyo")
FOLDER = PRIVATE / "monitoring"
MONITOR_LABEL = "jp.senpai-lab.monitor"
WATCHDOG_LABEL = MONITOR_LABEL + "-watchdog"
CONTACT_CONFIG_NAME = 'contact-integrations.json'
CONTACT_JOBS = {'codex': (30, '問い合わせのCodex下書き'), 'gmail': (60, '問い合わせのGmail受信')}


@dataclass(frozen=True)
class Check:
    key: str
    label: str
    status: str
    detail: str
    reason: str = ""  # 判定用の区分。表示文言には依存しない
    evidence_at: str = ""  # 根拠にした処理記録の時刻


def atomic_write(path, content):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        tmp = Path(file.name)
        file.write(content)
    try:
        tmp.chmod(0o600)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_json(path, data):
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def store_json(path, data):
    """置き場所がなければ、本人だけが読めるフォルダーを作って保存する。"""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_json(path, data)


def free_name(folder, name):
    """退避先に同じ名前があれば番号を足す。path.replace は既存のファイルを黙って上書きするため。"""
    target = folder / name
    count = 1
    while target.exists():
        target = folder / f'{Path(name).stem}-{count}{Path(name).suffix}'
        count += 1
    return target


def read_json(path, default=None):
    """保存済みの記録。ない・壊れている記録は default とし、default と型が違う中身も同じに扱う。1件の破損で、ほかの処理を止めない。"""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return value if default is None or isinstance(value, type(default)) else default


def knowledge_dir(value):
    if not value:
        return None
    path = Path(value).expanduser().resolve()
    if not path.is_dir() or path.is_relative_to(ROOT):
        raise ValueError("監視記録の保存先は公開ワークツリー外の既存フォルダーを指定")
    return path


def moment(value):
    """記録にある時刻。読めなければ None、時差がなければ日本時間とみなす。"""
    try:
        at = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=JST)


def due_time(now, hour, minute):
    """直近の定期実行の時刻。開始から1時間は、実行中とみなして前日の回を返す。"""
    scheduled = now.astimezone(JST).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return scheduled if now >= scheduled + timedelta(hours=1) else scheduled - timedelta(days=1)


def launch_job(label):
    result = subprocess.run(["/bin/launchctl", "print", f"gui/{os.getuid()}/{label}"], capture_output=True, text=True, timeout=5)
    if result.returncode:
        return None, None
    match = re.search(r"^\s*state = (.+)$", result.stdout, re.MULTILINE)
    code = re.search(r"^\s*last exit code = (-?\d+)", result.stdout, re.MULTILINE)
    return match.group(1) if match else "unknown", int(code.group(1)) if code else None


def load_state(path, now):
    if not path.exists():
        return {}, False
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(state, dict) or any(not isinstance(state.get(key, {}), dict) for key in ("failures", "retry_attempts", "reviewed_failures", "browser_check", "running_jobs", "last_ok")):
            raise ValueError("状態形式")
        return state, False
    except (OSError, ValueError, TypeError):
        # 元の記録を保全し、新しい状態を作る。復元直後は再試行やAI起動を抑制。
        atomic_write(path.with_name(f"{path.stem}.invalid-{now:%Y%m%d-%H%M%S}.json"), path.read_text(encoding="utf-8", errors="replace"))
        return {}, True


def notify(message):
    # OSのローカル通知のみ。
    try:
        safe = json.dumps(message, ensure_ascii=False)
        subprocess.run(["/usr/bin/osascript", "-e", f'display notification {safe} with title "senpai-lab 監視"'], capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass
