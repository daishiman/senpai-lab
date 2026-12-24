#!/usr/bin/env python3
"""最新の回の観測・欠測補完・評価・公開を順に進め、終わらなかった作業を台帳へ残す。"""
import argparse
from datetime import datetime, timedelta
import fcntl
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/growth'))
sys.path.insert(0, str(ROOT / 'tools/monitoring'))
from monitor_common import PRIVATE, JST, notify, write_json
from open_items import entry, notify_owner
from operating_schedule import ROUND_IMPROVEMENT_START, cycle_folder, search_hours
from owner_interview import list_requests
from search_cycle import refresh_progress
from search_rounds import access_limited, folder_for, read

HISTORY = ROOT / 'knowledge/local'
ORIGIN = 'https://senpai-lab.com'
# failed は処理の失敗で、判断の結論ではない。上限まで再試行し、残れば次の回の評価へ引き継ぐ。
CONCLUDED = ('updated', 'skipped', 'rejected')
MAX_ATTEMPTS = 3
# 次の定点の直前は新しい観測・評価を始めない。長引いて次の定点を欠測にしないため。
GUARD = timedelta(minutes=30)


def observation_needed(status, day):
    if not status:
        return True
    if status.get('attempt_count', 1) >= MAX_ATTEMPTS:
        return False
    # 旧記録にもログイン比較を追加する。すでに取得済みの観測は再利用する。
    if day >= ROUND_IMPROVEMENT_START and status.get('web_queries') and 'login_comparison_queries' not in status:
        return True
    if status.get('status') == 'running':
        return True
    failures = status.get('failures', {})
    return status.get('status') == 'partial' and (not failures or any(
        not access_limited(reason, re.sub(r'-[QS]\d+$', '', key)) for key, reason in failures.items()))


def awaiting_owner(evaluation):
    """本人の回答待ち。回答・包括承認・取り下げで状態が変わるまでAIを動かさず、試行回数にも数えない。"""
    identifier = evaluation.get('interview_id')
    return bool(identifier) and evaluation.get('status') == 'pending' and any(
        row['id'] == identifier and row['status'] == 'pending' for row in list_requests(HISTORY))


def run(command, cwd):
    return subprocess.run(command, cwd=cwd, check=False).returncode


def observe(day, hour):
    """一時的な失敗は、評価の前に1回だけ続けて取り直す。"""
    command = [sys.executable, str(ROOT / 'plugins/senpai-lab-growth/scripts/run.py'), '--repo-root', str(ROOT),
               'search-round', '--slot', str(hour)]
    path = folder_for(HISTORY, day, hour) / 'status.json'
    code = 0
    for _ in range(2):
        status = read(path, {}) or {}
        if not observation_needed(status, day):
            break
        code = run([*command, *(['--retry-missing', '--transient-only'] if status else [])], ROOT)
        if code == 75:
            break
    return code, read(path, {}) or {}


def evaluate(day, hour, command, publication_root):
    cycle = cycle_folder(HISTORY, day, hour)
    evaluation = read(cycle / 'status.json', {}) or {}
    attempts = read(cycle / 'scheduler.json', {}) or {}
    if evaluation.get('status') in CONCLUDED or awaiting_owner(evaluation) or attempts.get('count', 0) >= MAX_ATTEMPTS:
        return 0
    code = run([*command, '--slot', str(hour)], publication_root)
    # 共通ロックが使用中なら回数に数えず、次の実行機会を使う。
    if code != 75:
        cycle.mkdir(parents=True, exist_ok=True, mode=0o700)
        write_json(cycle / 'scheduler.json', {'count': attempts.get('count', 0) + 1, 'last_attempt': datetime.now(JST).isoformat(), 'exit_code': code})
    return code


def supports_slots(publication_root):
    script = publication_root / 'tools/publishing/run-weekly-scheduled.py'
    return script.is_file() and "'--slot'" in script.read_text(encoding='utf-8')


def process(now, publication_root, *, evening=False):
    day = now.date()
    publish = [sys.executable, str(publication_root / 'tools/publishing/run-weekly-scheduled.py'), '--daily']
    slots = [now.replace(hour=hour, minute=0, second=0, microsecond=0) for hour in search_hours(day)]
    current = max((at for at in slots if at <= now), default=None)
    following = min((at for at in slots if at > now), default=None)
    ready = supports_slots(publication_root)
    codes = []
    if current and (following is None or following - now > GUARD):
        code, status = observe(day, current.hour)
        codes.append(code)
        # 観測が日をまたいだ場合、翌日の評価として記録しない。
        if ready and status.get('status') in ('ok', 'partial') and datetime.now(JST).date() == day:
            codes.append(evaluate(day, current.hour, publish, publication_root))
    if ready:
        # CI・公開照合の再開は、新しい評価を生成せずに行う。
        codes.append(run([*publish, '--recover-only'], publication_root))
    elif evening:
        # 公開用コピーが旧版の間は、従来の1日1回の改善を続ける。実行時に最新のmainへ追いつく。
        codes.append(run(publish, publication_root))
    extra = {} if supports_slots(publication_root) else {'deploy': entry(
        'owner', '回ごとの評価・改善の公開側への反映', '公開用コピーのmainが、回ごとの評価に未対応です。夜1回の改善だけが動きます。',
        '変更をmainへ統合する', reason='old-version')}
    refresh_progress(ROOT, HISTORY, ORIGIN, datetime.now(JST), extra=extra)
    notify_owner(HISTORY, datetime.now(JST), notify)
    return int(any(codes))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publication-repo', type=Path, required=True)
    parser.add_argument('--evening', action='store_true')
    args = parser.parse_args()
    folder = PRIVATE / 'search-cycle'
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (folder / 'scheduler.lock').open('a') as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 75
        return process(datetime.now(JST), args.publication_repo.resolve(), evening=args.evening)


if __name__ == '__main__':
    raise SystemExit(main())
