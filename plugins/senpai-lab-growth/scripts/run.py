#!/usr/bin/env python3
# /// script
# name: run
# purpose: senpai-lab の収集・週次の読みもの・次の施策・DB取り込み・状況表示を、リポジトリの既存処理から呼び出す入口
# inputs:
#   - argv: --repo-root <対象リポジトリ> と collect / weekly --vault <Vault> [--prepare-only] [--as-of] / status / insights / db / cloudflare [--force]
#   - file: ~/.senpai-lab/analytics.json・weekly-readings.json・admin-analytics.json（利用者の接続設定。内容は出力しない）
#   - file: knowledge/local/（日次集計・施策・週次の記録）
# outputs:
#   - file: knowledge/local/ の記録と DB（insights・db・collect・weekly）
#   - stdout: 状況・施策・取り込み件数の表示
# requires-python: ">=3.11"
# dependencies: []
# contexts: [C, E]
# network: true（collect・weekly・cloudflare。cloudflare は公式公開情報と非公開D1の公式観測読み取りだけ）
# write-scope: knowledge/local/ と ~/.senpai-lab/。外部への影響の正本は skills/run-maintain-site/references/operations.md。collect と準備だけでない weekly は定期ジョブだけが実行する
# ///
"""リポジトリの収集・評価・改善を既存の定期ジョブから呼び出す。"""

import argparse
from datetime import date, datetime, timedelta
import fcntl
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

# 成功として再実行しない段階。prepared は意図した準備・保留、not_applicable は対象なし。
DONE = {'ok', 'prepared', 'not_applicable'}
# 障害。failed は処理の失敗や不明な結果、incomplete は記録の欠損や確認待ち。どちらも次回に再実行する。
BROKEN = {'failed', 'incomplete'}
# 本人の回答待ち。処理は正常に終わっているので障害にはしないが、完了でもないので次回にやり直す。
AWAITING_OWNER = 'awaiting_owner'
AWAITING_REVIEW = 'awaiting_review'
WAITING = {AWAITING_OWNER, AWAITING_REVIEW}
BUSY = '別の日次または週次が共有資源を更新中のため、この実行は保留しました。'
# 子処理（記事・改善）の status と段階の結果の対応。ここに無い値は不明として failed にする。
RECORD_STATES = {'updated': 'ok', 'skipped': 'not_applicable', 'pending': 'incomplete',
                 'rejected': 'failed', 'failed': 'failed'}
# analytics_mail.notify の戻り値と段階の結果の対応。ここに無い値は不明として failed にする。
NOTIFY_STATES = {
    'sent': ('ok', None),
    'pending': ('incomplete', '送信結果の確認待ち（管理者が送信済みを確認する）'),
    'failed': ('failed', 'Gmail通知に失敗しました（次回に再試行）'),
}
# 鍵が空いたかを確かめ直す間隔（秒）。
LOCK_POLL = 5
VERIFICATION_SKIP = '検証では通常の履歴に触れないため実行しない'


def acquire(private, wait=0, name='run.lock'):
    """非公開領域の共通ロック。プロセスが終わると外れ、異常終了のあとも取り直せる。wait は使用中のときに待つ秒数。"""
    private.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = (private / name).open('a')
    # スリープ中も進む時計で数え、復帰後に次の定点へ食い込まないようにする。
    deadline = time.time() + wait
    while True:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return handle
        except BlockingIOError:
            if time.time() >= deadline:
                handle.close()
                raise
        time.sleep(LOCK_POLL)


def revision(root):
    """いまのプログラムの版（コミット）。確かめられなければ None。"""
    result = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, capture_output=True, text=True, check=False)
    return result.stdout.strip() or None


def remember_revision(write_json, folder, command, version, now):
    """どの版で観測・評価したかを、試したたびに回の記録へ残す。"""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    saved = read_json(folder / 'scheduler.json') or {}
    revisions = [*saved.get('revisions', []), {'command': command, 'revision': version, 'at': now.isoformat()}]
    write_json(folder / 'scheduler.json', {**saved, 'revisions': revisions})


def restart(root):
    """鍵を待つ間に専用コピーの版が進んだとき、新旧のプログラムを混ぜずに最初から動かす。"""
    return subprocess.call([sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]], cwd=root)


def load_stages(path):
    try:
        data = json.loads(path.read_text())
    except (OSError, UnicodeError, ValueError):
        return {}
    stages = data.get('stages') if isinstance(data, dict) else None
    if not isinstance(stages, dict):
        return {}
    return {key: dict(value) for key, value in stages.items() if isinstance(value, dict)}


def planner(previous, deps, full, refresh=()):
    """失敗した段階と、その影響を受ける段階だけをやり直す。"""
    decided = {}
    forced = set(refresh)

    def should(name):
        if name in decided:
            return decided[name]
        status = (previous.get(name) or {}).get('status')
        if name in forced or any(should(dep) for dep in deps.get(name, ())):
            result = True
        elif status == 'prepared' and full:
            result = True
        else:
            result = status not in DONE
        decided[name] = result
        return result

    return should


def outcome(stages, required=(), primary=0):
    """完了か確認待ちの段階だけなら0。記事の独立評価待ちは他の段階に適用しない。"""
    if primary:
        return primary
    names = set(required) | set(stages)
    for name in names:
        status = (stages.get(name) or {}).get('status')
        if status == AWAITING_REVIEW and name == 'article':
            continue
        if status not in DONE | {AWAITING_OWNER}:
            return 1
    return 0


def read_json(path):
    try:
        data = json.loads(path.read_text())
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def mark(save, path, stages, name, status, detail, **extra):
    stages[name] = {'status': status, 'detail': detail, **extra}
    save(path, {'stages': stages})


def collection_detail(daily_code, configured):
    if daily_code:
        return '取得失敗・既存記録を保持'
    if configured:
        return '集計・期間比較完了'
    return '計測プロパティ未設定・実データ取得待ち'


def stage_from_record(record, label, pending='incomplete', owner_wait=False):
    """子処理の status を段階の結果にする。記録の欠損・未知の値・保留を成功にしない。

    pending は保留の扱い。意図した準備（費用条件の確認待ちなど）のときだけ呼び出し元が prepared を渡す。
    owner_wait は、今も回答待ちの本人確認が実在すると呼び出し元が照合できた（owner_interview.awaiting_owner）ときだけ真にする。
    """
    if not isinstance(record, dict):
        return 'incomplete', f'{label}の状態記録がありません'
    state = record.get('status')
    if not isinstance(state, str) or state not in RECORD_STATES:
        return 'failed', f'{label}の状態が不明です（{state!r}）'
    detail = record.get('detail')
    detail = detail if isinstance(detail, str) and detail else f'{label}の状態: {state}'
    if state == 'pending' and pending == 'incomplete' and owner_wait:
        return AWAITING_OWNER, detail
    return (pending if state == 'pending' else RECORD_STATES[state]), detail


def db_stage(counts):
    """DBの取り込み結果を段階の結果にする。読めない記録・行は failed にし、再処理の対象を残す。"""
    if counts is None:
        return 'failed', 'DBへの取り込みに失敗しました', {}
    partial = counts.get('partial') or []
    if counts['skipped'] or partial:
        parts = []
        if counts['skipped']:
            parts.append(f"読めない記録 {len(counts['skipped'])}件")
        if partial:
            parts.append(f"読めない行 {sum(len(item['lines']) for item in partial)}件")
        retry = [*counts['skipped'], *(item['label'] for item in partial)]
        return 'failed', '・'.join(parts) + '。次回に再処理します', {'retry': retry}
    return 'ok', f"取り込み {counts['imported']}件", {}


def stamp(path):
    """ファイルが書き直されたかを比べる印。無ければ None。"""
    try:
        info = path.stat()
    except OSError:
        return None
    return info.st_ino, info.st_mtime_ns, info.st_size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo-root', type=Path, required=True)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('collect')
    weekly = sub.add_parser('weekly')
    weekly.add_argument('--vault', type=Path, required=True)
    weekly.add_argument('--prepare-only', action='store_true')
    weekly.add_argument('--as-of')
    weekly.add_argument('--scheduled', action='store_true', help='編集予定日に限って定期実行する')
    sub.add_parser('status')
    cloudflare = sub.add_parser('cloudflare', help='Cloudflare公式RSS・仕様・料金を取得し、前回との差分と再評価記録を保存する')
    cloudflare.add_argument('--force', action='store_true', help='正常に取得済みの日でも再取得する')
    sub.add_parser('insights', help='保存済みの集計から次の施策を作り直して表示する（外部取得・AI実行なし）')
    sub.add_parser('db', help='監視・分析の記録をDBへ取り込み、監視項目ごとの最新状況を表示する（外部取得・AI実行なし）')
    visibility = sub.add_parser('search-visibility', help='公開要件とSearch Consoleの登録状態を読み取り検査する')
    visibility.add_argument('--force', action='store_true')
    measurement = sub.add_parser('measurement-refresh', help='Google計測の読み取り診断・日次取得・欠損補完・施策の再計算')
    measurement.add_argument('--sync', action='store_true', help='再計算した集計を既存の非公開管理画面へ同期する')
    daily_command = sub.add_parser('search-improve', help='毎日の確認。集計から改善を判断する')
    daily_command.add_argument('--slot', type=int, required=True, help='判断する回の時刻')
    daily_command.add_argument('--prepare-only', action='store_true')
    daily_command.add_argument('--no-sync', action='store_true')
    prices = sub.add_parser('prices', help='社内の単価表とHPの料金を照合し、シートの金額をHPの原稿へ反映する（公開はしない）')
    prices.add_argument('action', choices=('connect', 'check', 'apply'), help='connect：単価表を登録／check：照合だけ／apply：HPの原稿へ反映')
    prices.add_argument('--url', help='connect で登録する単価表のURL')
    prices.add_argument('--xlsx', type=Path, help='Orcaを使わず、Excel形式で保存した単価表を読む')
    prices.add_argument('--prefer-sheet', action='store_true', help='本人がシートを正しいと決めたときだけ、HP側の変更もシートの値で置き換える')
    args = parser.parse_args()
    as_of = getattr(args, 'as_of', None)
    if as_of is not None:
        # 検証の記録フォルダー名に使うため、日付以外の文字列を受け付けない。
        try:
            as_of = date.fromisoformat(as_of).isoformat()
        except ValueError:
            parser.error('--as-of は YYYY-MM-DD の日付で指定してください')
    root = args.repo_root.resolve()
    if not (root / 'site/src/data/site.json').is_file():
        parser.error('senpai-labのリポジトリルートを指定してください')
    sys.path.insert(0, str(root / 'tools/growth'))
    from knowledge import HISTORY, analyze, save
    from monitor_common import PRIVATE, write_json
    from monitoring_db import ingest, render, summary
    from operating_schedule import CYCLE_HOURS, article_period, cycle_folder, lock_wait_seconds
    from owner_interview import awaiting_owner
    if getattr(args, 'slot', None) not in (None, *CYCLE_HOURS):
        parser.error(f'--slot は回の時刻（{"・".join(map(str, CYCLE_HOURS))}）で指定してください')
    started = revision(root)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import cloudflare_updates
    import price_sync

    if args.command == 'prices':
        return price_sync.execute(args, root, PRIVATE)

    def record():
        # 監視履歴は非公開領域だけを読む。読めない単位は成功と区別し、書けた単位は残す。
        try:
            counts = ingest(root, PRIVATE / 'monitoring' / 'history.jsonl')
        except (OSError, sqlite3.Error, ValueError) as error:
            print(f'DBへの取り込みに失敗しました。ファイルの記録は保持します: {error}', flush=True)
            return None
        partial = counts.get('partial') or []
        print(f"DBへ取り込み {counts['imported']}件"
              + (f"・読めない記録 {len(counts['skipped'])}件" if counts['skipped'] else '')
              + (f"・読めない行 {sum(len(item['lines']) for item in partial)}件（{', '.join(item['label'] for item in partial)}）" if partial else ''),
              flush=True)
        return counts

    def remember(path, stages, name, status, detail, **extra):
        mark(save, path, stages, name, status, detail, **extra)

    if args.command == 'db':
        counts = record()
        if counts is None:
            return 1
        print(render(summary(root)))
        return int(db_stage(counts)[0] != 'ok')

    now = datetime.now(ZoneInfo('Asia/Tokyo'))
    import article_queue
    readings = article_queue.published_readings(root)
    if args.command == 'weekly' and args.scheduled and not as_of and not article_queue.work_due(now.date(), HISTORY, readings, PRIVATE):
        print('本日は読みものの編集予定日ではありません。')
        return 0
    config = PRIVATE / 'analytics.json'
    settings = json.loads(config.read_text()) if config.exists() else {}
    ai_config = PRIVATE / 'weekly-readings.json'
    ai_settings = json.loads(ai_config.read_text()) if ai_config.exists() else {}
    ai_enabled = ai_settings.get('ai_enabled') is True and ai_settings.get('auto_reload_off_confirmed') is True
    origin = settings.get('origin', 'https://senpai-lab.com')
    search_end = datetime.now(ZoneInfo('America/Los_Angeles')).date() - timedelta(days=3)

    def cloudflare_status():
        try:
            report = cloudflare_updates.latest(HISTORY)
            print(cloudflare_updates.render(report, now), flush=True)
            return report
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f'Cloudflare公式情報の記録を読み取れません: {error}', flush=True)
            return None

    def collect_cloudflare(force=False):
        try:
            from cloudflare_official_d1 import sync_from_d1
            remote = sync_from_d1(root, HISTORY, PRIVATE / 'admin-analytics.json', now, write_json)
            report = cloudflare_updates.capture(HISTORY, now, write_json, force=force or bool(remote and remote.get('imported')))
            if remote:
                report = {**report, 'remote_import': remote}
            print(cloudflare_updates.render(report, now), flush=True)
            return report
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f'Cloudflare公式情報の取得・保存に失敗しました: {error}', flush=True)
            return None

    if args.command == 'cloudflare':
        report = collect_cloudflare(args.force)
        return int(report is None or report['status'] != 'ok' or (report.get('remote_import') or {}).get('status', 'ok') != 'ok')

    if args.command == 'status':
        print('GA4: ' + ('設定済み' if settings.get('ga_property') else '未設定'))
        print('Search Console: ' + ('設定済み' if settings.get('search_property') else '未設定'))
        print(price_sync.status_line(root, PRIVATE))
        print('AI自動実行: ' + ('有効・実行前に利用枠を確認' if ai_enabled else '停止・追加料金の設定確認待ち'))
        failed = False
        for scope, pattern in (('日次', 'collection/*.json'), ('分析', 'analysis/*.json'), ('読みもの', 'readings/*/status.json'), ('改善', 'improvements/*/status.json')):
            files = sorted(HISTORY.glob(pattern))
            if files:
                try:
                    latest = json.loads(files[-1].read_text())
                    print(scope, files[-1].relative_to(root), latest.get('detail', '記録あり'))
                except (OSError, ValueError, AttributeError):
                    print(scope, '記録を読み取れません', files[-1])
                    failed = True
            else:
                print(scope, '初回実行待ち')
        for label, pattern in (('停止前の定点検索', 'aio/intraday/*/*/status.json'), ('回ごとの改善', 'search-cycle/*/rounds/*/status.json')):
            files = sorted(HISTORY.glob(pattern))
            if files:
                current = read_json(files[-1]) or {}
                print(label, files[-1].relative_to(root), current.get('detail','観測中'))
        cloudflare_status()
        monitor = sorted(HISTORY.glob('monitor/*.json'))
        if monitor:
            try:
                observed = json.loads(monitor[-1].read_text())
                print('稼働監視', monitor[-1].relative_to(root), observed.get('status', '記録あり'))
            except (OSError, ValueError, AttributeError):
                print('稼働監視 記録を読み取れません')
        reports = sorted(HISTORY.glob('insights/????-??-??.json'))
        if reports:
            try:
                for item in json.loads(reports[-1].read_text())['recommendations'][:3]:
                    print(f'次の施策 [{item["priority"]}] {item["title"]}')
            except (OSError, ValueError, KeyError, TypeError):
                print('次の施策', '記録を読み取れません', reports[-1])
                failed = True
        return int(failed)

    configured = [name for name, key in (('GA4', 'ga_property'), ('Search Console', 'search_property')) if settings.get(key)]
    from insights import build

    def collect_visibility(force=False):
        from search_visibility import capture
        try:
            result = capture(HISTORY, origin, settings.get('search_property'), now, force=force,
                             credentials_file=settings.get('credentials_file'))
            print(f'検索公開・登録状態 {result["status"]}・{result["detail"]}', flush=True)
            return result
        except (OSError, ValueError, KeyError, TypeError):
            print('検索公開・登録状態の検査を取得できません。過去の記録を保持します。', flush=True)
            return None

    def sync_hourly_measurements():
        if settings.get('hourly_cloud_enabled') is True:
            from hourly_remote import sync_from_d1
            sync_from_d1(HISTORY, PRIVATE / 'admin-analytics.json')

    def refresh(analysis, use_ai=False):
        # 施策の統合に失敗しても集計は止めない。管理画面は前回の表示を保つ。
        try:
            return build(origin, search_end, analysis, configured=configured, private=PRIVATE,
                         ga_end=now.date() - timedelta(days=1), use_ai=use_ai, history=HISTORY, root=root,
                         observation_day=now.date())
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, ZeroDivisionError):
            print('次の施策の統合に失敗しました。集計記録は保持します。', flush=True)
            return None

    def progressed():
        """管理画面へ送る前に、未完了の台帳を最新の記録に合わせる。更新できたかを返す。"""
        from search_cycle import refresh_progress
        return refresh_progress(root, HISTORY, origin, now) is not None

    if args.command == 'insights':
        result = refresh(analyze(origin, search_end, now.date() - timedelta(days=1)))
        if result is None:
            return 1
        print((HISTORY / 'insights' / f'{search_end}.md').read_text(), end='')
        cloudflare_status()
        return 0

    if args.command == 'search-visibility':
        result = collect_visibility(args.force)
        return int(result is None or result['status'] != 'ok')

    if args.command == 'measurement-refresh':
        from measurements import backfill, daily_command, diagnose, diagnosis_configuration, DIAGNOSIS_LABELS, refresh_bing
        try:
            with acquire(PRIVATE):
                command = daily_command(root, config)
                code = subprocess.call(command, cwd=root)
                # 当日分の失敗で過去の欠損日の復旧を止めない。終了コードは最初の失敗を残す。
                recovered, attempts = backfill(root, HISTORY, origin, settings, now, command)
                code = code or recovered
                refresh_bing(HISTORY, PRIVATE, origin, now, force=True)
                sync_hourly_measurements()
                visibility_result = collect_visibility(force=True) if settings.get('search_property') else None
                try:
                    diagnosis = diagnose(root, origin, settings, now)
                except (OSError, ValueError, KeyError, TypeError, ImportError, AttributeError) as error:
                    diagnosis = {'origin': origin, 'checked_at': now.isoformat(), 'configuration': diagnosis_configuration(settings), 'checks': {}, 'error': type(error).__name__}
                diagnosis.update(exit_code=code, backfill=attempts,
                                 visibility={key: visibility_result.get(key) for key in ('status', 'indexed_count', 'judged_count', 'total', 'sitemap_registered')} if visibility_result else None)
                destination = HISTORY / 'measurement-checks' / (now.strftime('%Y-%m-%dT%H%M%S') + '.json')
                save(destination, diagnosis)
                for name, check in diagnosis['checks'].items():
                    value = check.get('value')
                    detail = f'{len(value)}件' if isinstance(value, list) else '一致・確認済み' if value is True else '不一致・未確認' if value is False else '未確認'
                    print(f'計測診断 {DIAGNOSIS_LABELS.get(name, name)}: {detail}', flush=True)
                print(f'計測診断の根拠: {destination.relative_to(root)}', flush=True)
                analysis = analyze(origin, search_end, now.date() - timedelta(days=1))
                progress = progressed() if args.sync else None
                insight = refresh(analysis)
                if args.sync:
                    from admin_analytics import sync
                    synchronized = sync(PRIVATE / 'admin-analytics.json', root, origin, now, analysis, configured, bool(code), insight, history=HISTORY, progressed=progress)
                    if synchronized is not True:
                        return 1
                return int(bool(code or insight is None or diagnosis.get('error') or not configured or
                                any(check['status'] != 'ok' or check.get('value') is False for check in diagnosis['checks'].values()) or
                                (settings.get('search_property') and (not visibility_result or visibility_result['judged_count'] != visibility_result['total'] or
                                 visibility_result.get('sitemap_registered') is not True or any(row.get('status') != 'ok' for row in visibility_result.get('public_checks', []))))))
        except BlockingIOError:
            print(BUSY, flush=True)
            return 75

    if args.command == 'search-improve':
        from search_cycle import run_cycle
        try:
            # 集計などが動いていれば、終わるのを待ってから続ける。
            with acquire(PRIVATE, lock_wait_seconds(now)):
                if revision(root) == started:
                    now = datetime.now(ZoneInfo('Asia/Tokyo'))
                    remember_revision(write_json, cycle_folder(HISTORY, now.date(), args.slot), args.command, started, now)
                    sync_hourly_measurements()
                    return run_cycle(root, HISTORY, PRIVATE, origin, now, slot=args.slot, prepare_only=args.prepare_only, no_sync=args.no_sync)
        except BlockingIOError:
            print(BUSY, flush=True)
            return 75
        return restart(root)
    if args.command in ('collect', 'weekly'):
        # 定期実行の集計と読みものは、毎日の確認の処理が終わるまで待つ。
        waits = args.command == 'collect' or args.scheduled
        try:
            lock_handle = acquire(PRIVATE, lock_wait_seconds(now) if waits else 0)
        except BlockingIOError:
            print(BUSY, flush=True)
            return 75
        if revision(root) != started:
            lock_handle.close()
            return restart(root)
    else:
        lock_handle = None

    if args.command == 'collect':
        today = now.date().isoformat()
        ledger_path = HISTORY / 'operations' / f'collect-{today}.json'
        stages = load_stages(ledger_path)
        deps = {
            'collection': (), 'sync': ('collection',), 'analysis': ('collection', 'sync'),
            'notify': ('collection',), 'db': ('collection', 'sync', 'analysis'),
        }
        plan = {name: planner(stages, deps, True)(name) for name in deps}
        collection_path = HISTORY / 'collection' / f'{today}.json'
        payload = read_json(collection_path) or {
            'date': today, 'origin': origin, 'configured': [], 'exit_code': 0, 'opportunities': 0,
            'detail': '', 'admin_sync': '未実施', 'insights': None}
        daily_code = int(payload.get('exit_code') or 0)
        detail = str(payload.get('detail') or '')
        if isinstance(payload.get('configured'), list):
            configured = payload['configured']
        analysis = None
        insight = None
        if plan['collection']:
            # 日次の既存トリガーを利用する。公式資料の取得は計測や通知から独立して継続する。
            cloudflare_result = None
            if (root / 'tools/aio/cloudflare_aio_check.py').is_file():
                cloudflare_result = collect_cloudflare()
            if settings.get('output_dir') and (not settings.get('ga_property') or not settings.get('search_property')):
                # 所有者がプロパティと読み取り認証を追加した後、次の日次実行で自動照合する。
                subprocess.call([sys.executable, str(root / 'tools/analytics/connect.py'), '--origin', origin,
                                 '--output-dir', settings['output_dir'], '--configure-ci'], cwd=root)
                settings = json.loads(config.read_text())
            elif settings.get('measurement_id') and settings.get('ci_measurement') != '公開CIの測定ID一致':
                sys.path.insert(0, str(root / 'tools/analytics'))
                from connect import sync_measurement
                settings['ci_measurement'] = sync_measurement(origin, settings['measurement_id'])
                write_json(config, settings)
            daily_cmd = [sys.executable, str(root / 'tools/analytics/日次レポート.py'), '--config', str(config), '--skip-unconfigured', '--archive']
            daily_code = subprocess.call(daily_cmd, cwd=root)
            # スリープや接続復旧で欠けた日付を補完し、比較用の２週間を揃える。当日分の失敗では止めず、失敗の記録は残す。
            from measurements import backfill
            recovered, _ = backfill(root, HISTORY, origin, settings, now, daily_cmd)
            daily_code = daily_code or recovered
            # 診断は収集結果とは独立して記録し、施策の更新前に最新化する。
            from measurements import diagnose, diagnosis_configuration, refresh_bing
            refresh_bing(HISTORY, PRIVATE, origin, now)
            from free_rank import morning as refresh_rank
            refresh_rank(HISTORY, PRIVATE, origin, now)
            sync_hourly_measurements()
            from release import settle_pending
            settle_pending(HISTORY, now)
            try:
                diagnosis = diagnose(root, origin, settings, now)
            except (OSError, ValueError, KeyError, TypeError, ImportError, AttributeError) as error:
                diagnosis = {'origin': origin, 'checked_at': now.isoformat(),
                             'configuration': diagnosis_configuration(settings), 'checks': {},
                             'error': type(error).__name__}
            save(HISTORY / 'measurement-checks' / (now.strftime('%Y-%m-%dT%H%M%S') + '.json'), diagnosis)
            analysis = analyze(origin, search_end, now.date() - timedelta(days=1))
            configured = [name for name, key in (('GA4', 'ga_property'), ('Search Console', 'search_property')) if settings.get(key)]
            if (root / 'tools/growth/search_visibility.py').is_file():
                collect_visibility()
            detail = collection_detail(daily_code, configured)
            payload = {'date': today, 'origin': origin, 'configured': configured, 'exit_code': daily_code,
                       'opportunities': len(analysis['opportunities']), 'detail': detail,
                       'admin_sync': '未実施', 'insights': None}
            if (root / 'tools/aio/cloudflare_aio_check.py').is_file():
                payload['cloudflare_updates'] = {'status': 'error'} if cloudflare_result is None else {
                    'status': cloudflare_result['status'], 'checked_at': cloudflare_result['checked_at'],
                    'errors': cloudflare_result['errors'], 'changed': cloudflare_result['changed'],
                    'pending': len(cloudflare_result['pending']), 'source': 'knowledge/local/cloudflare-updates/latest.json'}
                if cloudflare_result and (remote := cloudflare_result.get('remote_import')):
                    payload['cloudflare_updates']['remote_import'] = {key: remote.get(key) for key in ('status', 'checked_at', 'imported', 'errors', 'source_errors')}
            # 分析と同期の前に、当日の収集結果を未実施の同期状態で確定する。
            save(collection_path, payload)
            remember(ledger_path, stages, 'collection', 'failed' if daily_code else 'ok', detail)
        if plan['sync'] or plan['analysis']:
            if analysis is None:
                analysis = analyze(origin, search_end, now.date() - timedelta(days=1))
            previous_sync = (payload.get('admin_sync'), payload.get('detail'))
            # 分析を作る前に、当日の収集結果を同期前の状態で確定する。前回の同期失敗を分析へ持ち込まない。
            payload.update(admin_sync='未実施', exit_code=daily_code, detail=collection_detail(daily_code, configured))
            save(collection_path, payload)
            progress = progressed()
            insight = refresh(analysis)
            if plan['sync'] or insight is not None:
                # 分析だけの再試行でも、作り直した施策を同期先へ送る。同期の成功は同期の後にだけ記録する。
                from admin_analytics import sync
                synced = sync(PRIVATE / 'admin-analytics.json', root, origin, now, analysis, configured, bool(daily_code), insight, history=HISTORY, progressed=progress)
                payload['admin_sync'] = '未設定' if synced is None else '成功' if synced else '失敗'
                payload['insights'] = len(insight['recommendations']) if insight else None
                if synced is False and not daily_code:
                    payload['detail'] = '集計は記録済み・管理者画面への同期失敗'
                save(collection_path, payload)
                if synced:
                    remember(ledger_path, stages, 'sync', 'ok', '成功')
                else:
                    remember(ledger_path, stages, 'sync', 'failed', '同期先未設定' if synced is None else '管理者画面への同期失敗')
                if insight is not None:
                    # 手元の施策には同期の結果を入れて残す。
                    insight = refresh(analysis)
                    if insight is not None:
                        payload['insights'] = len(insight['recommendations'])
                        save(collection_path, payload)
            else:
                # 施策を作れない分析の再試行では同期しない。前回の同期の結果を戻す。
                payload['admin_sync'], payload['detail'] = previous_sync
                save(collection_path, payload)
            detail = str(payload.get('detail') or '')
            remember(ledger_path, stages, 'analysis', 'failed' if insight is None else 'ok',
                     '次の施策の統合に失敗しました' if insight is None else detail)
        if plan['notify']:
            if settings.get('gmail_daily_notification') is True:
                from analytics_mail import notify
                if not (plan['sync'] or plan['analysis']):
                    # 通知だけの再試行では、保存済みの施策から同じ要約を作る。
                    insight = read_json(HISTORY / 'insights' / f'{search_end.isoformat()}.json')
                sent = notify(PRIVATE, now.date(), detail, insight)
                status, reason = NOTIFY_STATES.get(sent if isinstance(sent, str) else None,
                                                   ('failed', f'通知の結果が不明です（{sent!r}）'))
                remember(ledger_path, stages, 'notify', status, reason or detail)
            else:
                remember(ledger_path, stages, 'notify', 'not_applicable', '通知設定なし')
        if plan['db']:
            status, reason, extra = db_stage(record())
            remember(ledger_path, stages, 'db', status, reason, **extra)
        lock_handle.close()
        return outcome(stages, deps, daily_code)

    deps = {
        'article': (), 'observation': (), 'improvement': ('observation',), 'analysis': (),
        'release': ('article', 'improvement'), 'db': ('article', 'observation', 'improvement', 'analysis', 'release'),
    }
    article_script = root / 'tools/publishing/weekly_readings.py'
    if as_of is not None:
        # 検証は記事の照合だけを行う。通常の履歴（HISTORY）と、本番の週フォルダーからの転記には触れない。
        # 記録は ~/.senpai-lab/weekly-readings/verification/<日付>/ だけに置く。外部への影響の正本は operations.md。
        folder = PRIVATE / 'weekly-readings' / 'verification' / as_of
        code = subprocess.call([sys.executable, str(article_script), '--vault', str(args.vault),
                                '--prepare-only', '--as-of', as_of], cwd=root)
        if code:
            status, detail = 'failed', '記事の検証に失敗しました'
        else:
            # 検証の照合は pending を残す（weekly_readings.py）。意図した準備として prepared にする。
            status, detail = stage_from_record(read_json(folder / 'status.json'), '記事の検証', pending='prepared')
        stages = {'article': {'status': status, 'detail': detail, 'week': as_of}}
        stages.update({name: {'status': 'not_applicable', 'detail': VERIFICATION_SKIP} for name in deps if name != 'article'})
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        write_json(folder / 'stages.json', {'stages': stages})
        for name, item in stages.items():
            print(f"検証 {name}: {item['status']}（{item['detail']}）", flush=True)
        lock_handle.close()
        return outcome(stages, deps, code)
    # Cloudflare の取り込みは D1 を読み HISTORY へ書くため、検証の分岐より後の本番の週だけで行う。
    if (root / 'tools/aio/cloudflare_aio_check.py').is_file():
        collect_cloudflare()
    # 検索の確定期間が週内で変わっても、１週の改善は１件まで。
    end = search_end - timedelta(days=(search_end.weekday() + 1) % 7)
    # 記事の編集期間は検索の集計週とは別に持つ。
    article_end = (article_period(now.date())[1] if args.prepare_only else
                   article_queue.next_end(now.date(), HISTORY, readings, PRIVATE))
    ledger_path = HISTORY / 'operations' / f'weekly-{end.isoformat()}.json'
    stages = load_stages(ledger_path)
    full = not args.prepare_only
    # 上の refresh（分析を作り直す関数）と名前を分ける。同じ名前に集合を入れると、後の分析で関数として呼べなくなる。
    forced = set()
    # 同じ期間でも、本人が許可し直したときなど、まだ続ける期間なら記事の段をやり直す。
    if (stages.get('article') or {}).get('week') != article_end.isoformat() or article_end in article_queue.unfinished(now.date(), HISTORY, readings, PRIVATE):
        forced.add('article')
    plan = {name: planner(stages, deps, full, forced)(name) for name in deps}
    from release import clean_start, release
    public_files = [root / 'site/src/data' / filename for filename in ('weekly-readings.json', 'seo-overrides.json')]
    if plan['release'] and full:
        # 配信の可否は、記事が公開データを変える前の作業状態で決める。準備では始めない。
        start_clean = clean_start()
        before = [path.read_bytes() if path.is_file() else None for path in public_files]
    else:
        start_clean = False
        before = None

    record_path = HISTORY / 'releases' / f'{now.date().isoformat()}.json'

    def public_changed():
        return before is not None and any((path.read_bytes() if path.is_file() else None) != original
                                          for path, original in zip(public_files, before))

    def hold_release():
        # 公開データが変わった時点で配信待ちを台帳に残す。配信の前に止まって再実行しても、
        # 起動時の状態には差分が無いので、ここで残さないと配信待ちが消える。
        # 配信しない回（準備・費用条件が未確認・記事の失敗）は、これまでどおり配信の段階で扱う。
        if not full or not ai_enabled or article_code:
            return
        if public_changed() and (stages.get('release') or {}).get('status') != 'incomplete':
            resumable = {} if record_path.exists() else {'record': record_path.name}
            remember(ledger_path, stages, 'release', 'incomplete', '公開データの変更を配信待ち', **resumable)

    article_code = 0
    if plan['article']:
        cmd = [sys.executable, str(article_script), '--vault', str(args.vault)]
        if args.prepare_only:
            cmd.append('--prepare-only')
        status_file = PRIVATE / 'weekly-readings' / article_end.isoformat() / 'status.json'
        previous_status = stamp(status_file)
        article_code = subprocess.call(cmd, cwd=root)
        unreadable = []
        for run in sorted((PRIVATE / 'weekly-readings').glob('????-??-??')):
            for name in ('status.json', 'draft/result.json', 'review/result.json', 'manual-draft.json', 'manual-review.json', 'sources.json'):
                file = run / name
                if not file.is_file():
                    continue
                try:
                    archived = json.loads(file.read_text())
                except (OSError, ValueError):
                    archived = None
                if archived is None or name in ('status.json', 'sources.json') and not isinstance(archived, dict):
                    # 壊れた記録では共有先を書き換えず、ほかの記録と期間の共有を続ける。
                    unreadable.append(f'{run.name}/{name}')
                    continue
                if name != 'sources.json':
                    # 共有先へ先に書いた状態の記録を、このMacの古い記録で戻さない。
                    save(HISTORY / 'readings' / run.name / name,
                         article_queue.last_status(HISTORY, PRIVATE, run.name) if name == 'status.json' else archived)
                    continue
                # Xの主張は記事の題材候補（根拠ではない）として、本質メッセージの推移と並べて別に残す。
                signals = archived.get('signals')
                save(HISTORY / 'readings' / run.name / 'signals.json', signals if isinstance(signals, list) else [])
                # 週次の評価が一次情報（YouTube・noteと文字起こし）と照らし合わせられるよう、照合済みの出典・
                # 既出かどうかを含む候補・取得できなかったものを残す。Xの主張はここに入れない。
                kept = {key: archived.get(key) for key in ('start', 'end')}
                kept.update({key: archived[key] if isinstance(archived.get(key), list) else [] for key in ('sources', 'candidates')})
                # 取得漏れの記録がないことを、漏れがなかったことにしない。
                kept['missing'] = archived['missing'] if isinstance(archived.get('missing'), list) else None
                for key in ('sourceStart', 'feedback_rules', 'priority_search_intents'):
                    if key in archived:
                        kept[key] = archived[key]
                save(HISTORY / 'readings' / run.name / 'sources.json', kept)
        if article_code:
            article_status, article_detail = 'failed', '記事の確認に失敗しました'
        elif not full:
            article_status, article_detail = 'prepared', '準備モードで一次情報を照合'
        else:
            # 費用条件が未確認の本番は照合だけを行い pending を残す（weekly_readings.py）。意図した準備として prepared にする。
            article_record = article_queue.last_status(HISTORY, PRIVATE, article_end.isoformat()) or None
            article_status, article_detail = stage_from_record(
                article_record, '記事', pending='incomplete' if ai_enabled else 'prepared',
                owner_wait=awaiting_owner(HISTORY, article_record, 'weekly-article', article_end.isoformat()))
            # 今回の評価が正常に両者の結論を記録した時だけ、障害と区別する。
            # 古い記録、取得失敗、AIの実行不能、原稿の取り違えは従来どおり未完了に残す。
            if (ai_enabled and not unreadable and stamp(status_file) != previous_status
                    and article_record and article_record == read_json(status_file)):
                if article_status == 'incomplete' and article_queue.confirmed_split(HISTORY, article_end.isoformat(), article_record):
                    article_status = AWAITING_OWNER if article_record['attempts'] == article_queue.ATTEMPTS else AWAITING_REVIEW
                elif article_queue.confirmed_return(HISTORY, article_end.isoformat(), article_record):
                    article_status, article_detail = AWAITING_OWNER, article_queue.REVISION_MESSAGE
        if unreadable:
            notice = f'壊れて読めず共有しなかった記録 {len(unreadable)}件（{"、".join(unreadable)}）'
            article_detail = f'{article_detail}・{notice}'
            print(notice, file=sys.stderr)
        remember(ledger_path, stages, 'article', article_status, article_detail, week=article_end.isoformat())
        hold_release()
    preparation = not full or not ai_enabled or bool(article_code)
    article_blocked = (stages.get('article') or {}).get('status') in BROKEN | WAITING
    # サイトの改善は、毎日の確認だけで行う。画面の自動検索は止めた。段階の名前は、過去の台帳と同じ形で残す。
    for name, detail in (('observation', '画面の自動検索は停止している'), ('improvement', 'サイトの改善は、毎日の確認で行う')):
        if plan[name]:
            remember(ledger_path, stages, name, 'not_applicable', detail)
    if plan['analysis']:
        insight = refresh(analyze(origin, search_end, now.date() - timedelta(days=1)), use_ai=not preparation)
        if insight is None:
            remember(ledger_path, stages, 'analysis', 'failed', '次の施策の統合に失敗しました')
        elif preparation:
            # 準備・検証の分析は成功扱いにせず、次の本番実行で費用条件を満たす分析をやり直す。
            remember(ledger_path, stages, 'analysis', 'prepared', '準備モードで分析を更新')
        else:
            remember(ledger_path, stages, 'analysis', 'ok', '分析を更新')
    if plan['release']:
        changed = public_changed()
        prior = stages.get('release') or {}
        prior_release = prior.get('status')
        # 保留・失敗した配信は、この実行でファイルが変わらなくても再試行する。変更は前回の作業ツリーに残っている。
        needs_release = changed or prior_release in BROKEN
        resumed = read_json(HISTORY / 'releases' / prior['record']) if prior.get('record') and not changed else None
        if resumed and resumed.get('status') == 'submitted':
            # 止まった配信は、定期実行が作業場所の片づけの中で続きから送信する。
            remember(ledger_path, stages, 'release', 'ok', '中断した配信を続きから送信済み')
        elif not preparation and not article_blocked and not article_code and needs_release:
            written = stamp(record_path)
            release(start_clean, origin, now.date())
            # この実行で書かれた配信記録だけを結果にする。同じ日の前の記録を再利用しない。
            released = read_json(record_path) if stamp(record_path) != written else None
            released_state = released.get('status') if released else None
            if released is None:
                remember(ledger_path, stages, 'release', 'failed',
                         '配信記録がありません（この実行で配信の記録が作られませんでした。作業ツリーの差分を確認してください）')
            elif released_state == 'submitted':
                remember(ledger_path, stages, 'release', 'ok', '機能ブランチとPRの処理を実行')
            elif released_state in {'pending', 'preparing', 'awaiting_push'}:
                remember(ledger_path, stages, 'release', 'incomplete', released.get('detail') or '配信を保留', record=record_path.name)
            else:
                remember(ledger_path, stages, 'release', 'failed', f'配信の状態が不明です（{released_state!r}）')
        elif needs_release and not preparation:
            remember(ledger_path, stages, 'release', 'incomplete', '記事の完了前のため配信を保留')
        elif prior_release not in BROKEN | {'ok'}:
            # 配信済みの成功と、保留中の再試行対象は消さない。
            remember(ledger_path, stages, 'release', 'not_applicable', '配信条件を満たさない')
    cloudflare_status()
    if plan['db']:
        status, reason, extra = db_stage(record())
        remember(ledger_path, stages, 'db', status, reason, **extra)
    lock_handle.close()
    return outcome(stages, deps, article_code)


if __name__ == '__main__':
    raise SystemExit(main())
