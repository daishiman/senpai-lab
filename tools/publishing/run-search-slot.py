#!/usr/bin/env python3
"""最新の回の観測・欠測補完・評価・公開を順に進め、終わらなかった作業を台帳へ残す。公開用コピーの中のものを動かす。"""
import argparse
from datetime import datetime
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/growth'))
sys.path.insert(0, str(ROOT / 'tools/monitoring'))
sys.path.insert(0, str(ROOT / 'plugins/senpai-lab-growth/scripts'))
from monitor_common import PRIVATE, JST, notify, write_json
from open_items import DONE, notify_owner
from operating_schedule import ROUND_GUARD, cycle_folder, lock_wait_seconds, search_hours
from owner_interview import list_requests
from run import acquire, revision
from search_cycle import refresh_progress
from search_rounds import access_limited, folder_for, read, summarize

HISTORY = ROOT / 'knowledge/local'
ORIGIN = 'https://senpai-lab.com'
RUNNER = [sys.executable, str(ROOT / 'plugins/senpai-lab-growth/scripts/run.py'), '--repo-root', str(ROOT)]
PUBLISHER = [sys.executable, str(ROOT / 'tools/publishing/run-weekly-scheduled.py'), '--daily']
# 結論が出ていない評価は上限まで再試行し、残れば次の回の評価へ引き継ぐ。
MAX_ATTEMPTS = 3


def observation_needed(status):
    if not status:
        return True
    if status.get('attempt_count', 1) >= MAX_ATTEMPTS:
        return False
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


def run(command):
    return subprocess.run(command, cwd=ROOT, check=False).returncode


def patience():
    return lock_wait_seconds(datetime.now(JST))


def close_interrupted(day, hour):
    """途中で止まったまま上限に達した回は、取れた分があれば一部取得として閉じ、評価へ進める。"""
    path = folder_for(HISTORY, day, hour) / 'status.json'
    with acquire(PRIVATE, patience()):
        status = read(path, {}) or {}
        found = next((row for row in summarize(HISTORY, ORIGIN, day, ROOT)['runs'] if row['date'] == str(day) and row['slot'] == hour), {})
        providers = found.get('providers', [])
        if status.get('status') == 'running' and any(row['observed'] for row in providers):
            status.update(status='partial', finished_at=datetime.now(JST).isoformat(),
                          failures={row['provider']: '検索の途中で処理が止まったため未取得' for row in providers if row['observed'] < row['planned']},
                          detail='検索の途中で止まり、上限まで試しました。取れた分は '
                                 + '、'.join(f"{row['provider']} {row['observed']}/{row['planned']}" for row in providers))
            write_json(path, status)
    return status


def observe(day, hour):
    """一時的な失敗は、評価の前に1回だけ続けて取り直す。"""
    command = [*RUNNER, 'search-round', '--slot', str(hour)]
    path = folder_for(HISTORY, day, hour) / 'status.json'
    code = 0
    for _ in range(2):
        status = read(path, {}) or {}
        if not observation_needed(status):
            break
        code = run([*command, *(['--retry-missing', '--transient-only'] if status else [])])
        if code == 75:
            break
    status = read(path, {}) or {}
    if status.get('status') == 'running' and not observation_needed(status):
        status = close_interrupted(day, hour)
    return code, status


def evaluate(day, hour):
    cycle = cycle_folder(HISTORY, day, hour)
    evaluation = read(cycle / 'status.json', {}) or {}
    attempts = (read(cycle / 'scheduler.json', {}) or {}).get('count', 0)
    if evaluation.get('status') in DONE or awaiting_owner(evaluation) or attempts >= MAX_ATTEMPTS:
        return 0
    code = run([*PUBLISHER, '--slot', str(hour)])
    # 共通ロックが使用中なら回数に数えず、次の実行機会を使う。
    if code != 75:
        cycle.mkdir(parents=True, exist_ok=True, mode=0o700)
        saved = read(cycle / 'scheduler.json', {}) or {}
        write_json(cycle / 'scheduler.json', {**saved, 'count': attempts + 1, 'last_attempt': datetime.now(JST).isoformat(), 'exit_code': code})
    return code


def search(now):
    """最新の回の観測と評価。次の定点の直前は始めない。長引いて次の定点を欠測にしないため。"""
    day = now.date()
    slots = [now.replace(hour=hour, minute=0, second=0, microsecond=0) for hour in search_hours(day)]
    current = max((at for at in slots if at <= now), default=None)
    following = min((at for at in slots if at > now), default=None)
    if not current or (following and following - now <= ROUND_GUARD):
        return 0
    code, status = observe(day, current.hour)
    # 観測が日をまたいだ場合、翌日の評価として記録しない。
    if status.get('status') in ('ok', 'partial') and datetime.now(JST).date() == day:
        code = evaluate(day, current.hour) or code
    return code


def record_progress(wait):
    with acquire(PRIVATE, wait):
        refresh_progress(ROOT, HISTORY, ORIGIN, datetime.now(JST), extra={})
        notify_owner(HISTORY, datetime.now(JST), notify)


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    started = revision(ROOT)
    try:
        with acquire(PRIVATE / 'search-cycle', patience(), 'scheduler.lock'):
            # 作業場所を整えられない回も、いまの版で観測は続ける。
            codes = [run([*PUBLISHER, '--prepare'])]
            renewed = revision(ROOT) != started
            if not renewed:
                codes.append(search(datetime.now(JST)))
                record_progress(patience())
    except BlockingIOError:
        return 75
    if renewed:
        return run([sys.executable, str(Path(__file__).resolve())])
    # CI・本番の待ちは検索の排他の外で行い、次の定点の検索を妨げない。
    codes.append(run([*PUBLISHER, '--recover-only']))
    try:
        record_progress(0)
    except BlockingIOError:
        print('ほかの検索・集計が動いているため、未完了の台帳は続く処理が更新します。', flush=True)
    return int(any(codes))


if __name__ == '__main__':
    raise SystemExit(main())
