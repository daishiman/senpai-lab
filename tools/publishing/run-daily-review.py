#!/usr/bin/env python3
"""毎日1回の確認（集計の照合・候補の判断・公開）を進め、終わらなかった作業を台帳へ残す。公開用コピーの中のものを動かす。

画面の自動検索は行わない。結論が出ていない回は、予備の時刻に続きから進める。
"""
import argparse
from datetime import datetime
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/growth'))
sys.path.insert(0, str(ROOT / 'tools/monitoring'))
sys.path.insert(0, str(ROOT / 'plugins/senpai-lab-growth/scripts'))
from monitor_common import PRIVATE, JST, moment, notify, read_json, write_json
from open_items import DONE, latest_sync, notify_owner
from operating_schedule import RETRY_TIMES, REVIEW_TIME, cycle_folder, lock_wait_seconds, due_review_hours
from owner_interview import list_requests
from run import acquire, revision
from search_cycle import refresh_progress, sync_dashboard
from free_rank import resume_if_due

HISTORY = ROOT / 'knowledge/local'
ORIGIN = 'https://senpai-lab.com'
PUBLISHER = [sys.executable, str(ROOT / 'tools/publishing/run-weekly-scheduled.py'), '--daily']
MAX_ATTEMPTS = 1 + len(RETRY_TIMES)  # 1日の評価の上限。最初の1回と、予備の時刻のすべて。


def awaiting_owner(evaluation):
    """本人の回答待ち。回答・包括承認・取り下げで状態が変わるまでAIを動かさず、試行回数にも数えない。"""
    identifier = evaluation.get('interview_id')
    return bool(identifier) and evaluation.get('status') == 'pending' and any(
        row['id'] == identifier and row['status'] == 'pending' for row in list_requests(HISTORY))


def run(command):
    return subprocess.run(command, cwd=ROOT, check=False).returncode


def patience():
    return lock_wait_seconds(datetime.now(JST))


def evaluate(day, hour):
    cycle = cycle_folder(HISTORY, day, hour)
    evaluation = read_json(cycle / 'status.json', {}) or {}
    attempts = (read_json(cycle / 'scheduler.json', {}) or {}).get('count', 0)
    if evaluation.get('status') in DONE or awaiting_owner(evaluation) or attempts >= MAX_ATTEMPTS:
        return 0
    code = run([*PUBLISHER, '--slot', str(hour)])
    # 共通ロックが使用中なら回数に数えず、次の実行機会を使う。
    if code != 75:
        cycle.mkdir(parents=True, exist_ok=True, mode=0o700)
        saved = read_json(cycle / 'scheduler.json', {}) or {}
        write_json(cycle / 'scheduler.json', {**saved, 'count': attempts + 1, 'last_attempt': datetime.now(JST).isoformat(), 'exit_code': code})
    return code


def review(now):
    """始まっている最新の回の評価。結論が出ていれば何もしない。"""
    hour = max(due_review_hours(now), default=None)
    return 0 if hour is None else evaluate(now.date(), hour)


def record_progress(wait):
    with acquire(PRIVATE, wait):
        refresh_progress(ROOT, HISTORY, ORIGIN, datetime.now(JST), extra={})
        notify_owner(HISTORY, datetime.now(JST), notify)


def check_citations(now):
    if (now.hour, now.minute) < REVIEW_TIME:
        return 0
    try:
        import ai_citation
        # 回答待ちの間は、ほかの収集が共通ロックを使えるようにする。
        if ai_citation.collect(HISTORY):
            with acquire(PRIVATE, patience()):
                _, synced = sync_dashboard(ROOT, HISTORY, PRIVATE, ORIGIN, datetime.now(JST))
                return int(not synced)
    except Exception as error:
        # 参考値の取得や同期で、公開の再開を止めない。
        print(f'AI引用の確認に失敗しました（{type(error).__name__}）。', flush=True)
        return 1
    return 0


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    started = revision(ROOT)
    try:
        with acquire(PRIVATE / 'search-cycle', patience(), 'scheduler.lock'):
            # 作業場所を整えられない日も、いまの版で評価は進める。
            codes = [run([*PUBLISHER, '--prepare'])]
            renewed = revision(ROOT) != started
            if not renewed:
                # 予備回は公開の待ち時間に左右されない。同期に失敗した場合は次回、同期だけを再試行。
                with acquire(PRIVATE, patience()):
                    path = HISTORY / 'organic-ranks/latest.json'
                    before = path.stat().st_mtime_ns if path.is_file() else None
                    ran = resume_if_due(HISTORY, PRIVATE, ORIGIN, datetime.now(JST))
                    # 残高確認で停止した時も停止理由の保存を同期対象に含める。
                    saved = path.stat() if path.is_file() else None
                    updated = saved and before != saved.st_mtime_ns
                    previous = latest_sync(HISTORY)
                    # 順位や引用を保存した直後に中断した回も、まとめて同期する。
                    ranked = datetime.fromtimestamp(saved.st_mtime, JST) if saved else None
                    cited = moment(read_json(HISTORY / 'ai-citation/latest.json', {}).get('updated_at'))
                    synced_at = moment(previous.get('date')) if previous.get('status') == '成功' else None
                    pending = previous.get('status') == '失敗' or any(
                        at and (not synced_at or at > synced_at) for at in (ranked, cited))
                    if ran or updated or (pending and previous.get('reason') != 'unset'):
                        _, synced = sync_dashboard(ROOT, HISTORY, PRIVATE, ORIGIN, datetime.now(JST))
                        codes.append(int(not synced))
                codes.append(review(datetime.now(JST)))
                codes.append(check_citations(datetime.now(JST)))
                record_progress(patience())
    except BlockingIOError:
        return 75
    if renewed:
        return run([sys.executable, str(Path(__file__).resolve())])
    # CI・本番の待ちは排他の外で行い、ほかの処理を妨げない。
    codes.append(run([*PUBLISHER, '--recover-only']))
    try:
        record_progress(0)
    except BlockingIOError:
        print('ほかの集計が動いているため、未完了の台帳は続く処理が更新します。', flush=True)
    return int(any(codes))


if __name__ == '__main__':
    raise SystemExit(main())
