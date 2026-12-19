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
# write-scope: knowledge/local/ と ~/.senpai-lab/。collect は公開CIの変数と通知、weekly は main へのコミットと push を含むため定期ジョブだけが実行する
# ///
"""リポジトリの収集・評価・改善を既存の定期ジョブから呼び出す。"""

import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from zoneinfo import ZoneInfo


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo-root', type=Path, required=True)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('collect')
    weekly = sub.add_parser('weekly')
    weekly.add_argument('--vault', type=Path, required=True)
    weekly.add_argument('--prepare-only', action='store_true')
    weekly.add_argument('--as-of')
    sub.add_parser('status')
    cloudflare = sub.add_parser('cloudflare', help='Cloudflare公式RSS・仕様・料金を取得し、前回との差分と再評価記録を保存する')
    cloudflare.add_argument('--force', action='store_true', help='正常に取得済みの日でも再取得する')
    sub.add_parser('insights', help='保存済みの集計から次の施策を作り直して表示する（外部取得・AI実行なし）')
    sub.add_parser('db', help='監視・分析の記録をDBへ取り込み、監視項目ごとの最新状況を表示する（外部取得・AI実行なし）')
    args = parser.parse_args()
    root = args.repo_root.resolve()
    if not (root / 'site/src/data/site.json').is_file():
        parser.error('senpai-labのリポジトリルートを指定してください')
    sys.path.insert(0, str(root / 'tools/growth'))
    from knowledge import HISTORY, analyze, save
    from monitor_common import PRIVATE, write_json
    from monitoring_db import ingest, render, summary
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import cloudflare_updates

    def record():
        # 監視・分析の記録をDBにも蓄積する。DBに書けなくても収集・記事の処理結果は変えない。
        try:
            counts = ingest(root)
        except (OSError, sqlite3.Error, ValueError) as error:
            print(f'DBへの取り込みに失敗しました。ファイルの記録は保持します: {error}', flush=True)
            return None
        print(f"DBへ取り込み {counts['imported']}件" + (f"・読めない記録 {len(counts['skipped'])}件" if counts['skipped'] else ''), flush=True)
        return counts

    if args.command == 'db':
        counts = record()
        if counts is None:
            return 1
        print(render(summary(root)))
        return int(bool(counts['skipped']))

    now = datetime.now(ZoneInfo('Asia/Tokyo'))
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
        print('AI自動実行: ' + ('有効・実行前に利用枠を確認' if ai_enabled else '停止・追加料金の設定確認待ち'))
        failed = False
        for scope, pattern in (('日次', 'collection/*.json'), ('分析', 'analysis/*.json'), ('読みもの', 'readings/*/status.json'), ('AIO定点観測', 'aio/*/status.json'), ('改善', 'improvements/*/status.json')):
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

    def refresh(analysis, use_ai=False):
        # 施策の統合に失敗しても、集計と管理画面の基本表示は止めない。
        try:
            return build(origin, search_end, analysis, configured=configured, private=PRIVATE,
                         ga_end=now.date() - timedelta(days=1), use_ai=use_ai, history=HISTORY, root=root)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, ZeroDivisionError):
            print('次の施策の統合に失敗しました。集計記録は保持します。', flush=True)
            return None

    if args.command == 'insights':
        result = refresh(analyze(origin, search_end, now.date() - timedelta(days=1)))
        if result is None:
            return 1
        print((HISTORY / 'insights' / f'{search_end}.md').read_text(), end='')
        cloudflare_status()
        return 0

    if args.command == 'collect':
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
        code = subprocess.call(daily_cmd, cwd=root)
        # スリープや接続復旧で欠けた日付を補完し、比較用の２週間を揃える。
        missing_days = []
        day = now.date() - timedelta(days=2)
        while day >= search_end - timedelta(days=13):
            scopes = (['ga4'] if settings.get('ga_property') else []) + (['overall', 'generativeAi', 'queries'] if settings.get('search_property') and day <= search_end else [])
            if any(not (HISTORY / 'daily' / day.isoformat() / f'{scope}.json').is_file() for scope in scopes):
                missing_days.append(day)
            day -= timedelta(days=1)
        if not code:
            for day in missing_days[:3]:
                code = subprocess.call([*daily_cmd, '--date', day.isoformat()], cwd=root)
                if code:
                    break
        # URL Inspectionは現在の状態を返すため、検索集計の欠測補完とは別に当日の点検を残す。
        try:
            from search_visibility import collect as collect_visibility
            visibility = collect_visibility(settings, now.date(), history=HISTORY)
            print(visibility['detail'], flush=True)
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, ImportError):
            print('公開状態の点検記録に失敗しました。アクセス集計は保持します。', flush=True)
        analysis = analyze(origin, search_end, now.date() - timedelta(days=1))
        configured = [name for name, key in (('GA4', 'ga_property'), ('Search Console', 'search_property')) if settings.get(key)]
        insight = refresh(analysis)
        detail = '取得失敗・既存記録を保持' if code else '集計・期間比較完了' if configured else '計測プロパティ未設定・実データ取得待ち'
        from admin_analytics import sync
        synced = sync(PRIVATE / 'admin-analytics.json', root, origin, now, analysis, configured, bool(code), insight)
        if synced is False and not code:
            code = 1
            detail = '集計は記録済み・管理者画面への同期失敗'
        collection = {'date': now.date().isoformat(), 'origin': origin, 'configured': configured, 'exit_code': code,
                                                           'opportunities': len(analysis['opportunities']), 'detail': detail,
                                                           'admin_sync': '未設定' if synced is None else '成功' if synced else '失敗',
                                                           'insights': len(insight['recommendations']) if insight else None}
        if (root / 'tools/aio/cloudflare_aio_check.py').is_file():
            collection['cloudflare_updates'] = {'status': 'error'} if cloudflare_result is None else {
                'status': cloudflare_result['status'], 'checked_at': cloudflare_result['checked_at'],
                'errors': cloudflare_result['errors'], 'changed': cloudflare_result['changed'],
                'pending': len(cloudflare_result['pending']), 'source': 'knowledge/local/cloudflare-updates/latest.json'}
            if cloudflare_result and (remote := cloudflare_result.get('remote_import')):
                collection['cloudflare_updates']['remote_import'] = {key: remote.get(key) for key in ('status', 'checked_at', 'imported', 'errors', 'source_errors')}
        save(HISTORY / 'collection' / f'{now.date()}.json', collection)
        record()
        if settings.get('gmail_daily_notification') is True:
            from analytics_mail import notify
            notify(PRIVATE, now.date(), detail, insight)
        return code

    if (root / 'tools/aio/cloudflare_aio_check.py').is_file():
        collect_cloudflare()
    cmd = [sys.executable, str(root / 'tools/publishing/weekly_readings.py'), '--vault', str(args.vault)]
    from release import clean_start, release
    start_clean = clean_start()
    # 実際に検証済み公開データが変化した週だけを配信候補にする。
    public_files = [root / 'site/src/data' / filename for filename in ('weekly-readings.json', 'seo-overrides.json')]
    before = [path.read_bytes() if path.is_file() else None for path in public_files]
    if args.prepare_only:
        cmd.append('--prepare-only')
    if args.as_of:
        cmd.extend(['--as-of', args.as_of])
    code = subprocess.call(cmd, cwd=root)
    for run in (PRIVATE / 'weekly-readings').glob('????-??-??'):
        for name in ('status.json', 'draft/result.json', 'review/result.json', 'manual-draft.json', 'manual-review.json'):
            file = run / name
            if file.is_file():
                save(HISTORY / 'readings' / run.name / name, json.loads(file.read_text()))
        sources = run / 'sources.json'
        if sources.is_file():
            payload = json.loads(sources.read_text())
            payload = payload if isinstance(payload, dict) else {}
            # Xの主張は記事の題材候補（根拠ではない）として、本質メッセージの推移と並べて別に残す。
            signals = payload.get('signals')
            save(HISTORY / 'readings' / run.name / 'signals.json', signals if isinstance(signals, list) else [])
            # 週次の評価が一次情報（YouTube・noteと文字起こし）と照らし合わせられるよう、照合済みの出典・
            # 未使用の候補・取得できなかったものを残す。Xの主張はここに入れない。
            kept = {key: payload.get(key) for key in ('start', 'end')}
            kept.update({key: payload[key] if isinstance(payload.get(key), list) else [] for key in ('sources', 'candidates', 'missing')})
            save(HISTORY / 'readings' / run.name / 'sources.json', kept)
    from improve import run
    from aio_observations import observe_week
    # 検索の確定期間が週内で変わっても、１週の改善は１件まで。
    end = search_end - timedelta(days=(search_end.weekday() + 1) % 7)
    preparation = args.prepare_only or not ai_enabled or bool(code)
    public_ready = observe_week(root, HISTORY, origin, end, prepare_only=preparation)
    run(origin, end, prepare_only=preparation or not public_ready)
    # 週1回だけ、費用条件を満たす場合に施策のAI分析を加える。日次の収集はこの結果を再利用する。
    refresh(analyze(origin, search_end, now.date() - timedelta(days=1)), use_ai=not preparation)
    cloudflare_status()
    changed = any((path.read_bytes() if path.is_file() else None) != original for path, original in zip(public_files, before))
    if not args.prepare_only and ai_enabled and not code and changed:
        release(start_clean, origin, now.date())
    record()
    return code


if __name__ == '__main__':
    raise SystemExit(main())
