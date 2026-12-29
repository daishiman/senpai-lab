#!/usr/bin/env python3
"""senpai-lab の配信・定期処理・計測を点検し、非公開の記録を更新する。"""

from __future__ import annotations

import argparse
from dataclasses import asdict, replace
from datetime import datetime, timedelta
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import sqlite3
import subprocess
import sys
from urllib.parse import urlsplit
from xml.parsers.expat import ExpatError

from monitor_common import Check, JST, PRIVATE, ROOT, FOLDER, CONTACT_CONFIG_NAME, CONTACT_JOBS, atomic_write, knowledge_dir, write_json, launch_job, notify, load_state, due_time
from public_checks import public_check, github_check, released_config

sys.path.insert(0, str(ROOT / "tools/aio"))
sys.path.insert(0, str(ROOT / "tools/analytics"))
sys.path.insert(0, str(ROOT / "tools/growth"))
from 公開前チェック import Page, required_routes, verify
from 日次レポート import reporting_dates
from 週次レポート import SEARCH, SEARCH_AI, SEARCH_QUERIES
from operating_schedule import COLLECT_TIME, WORK_LIMIT, last_review_run

# browser_check が旧版の出力を識別するための目印。
STALE_BUILD = "ソースが更新され再生成待ち"

SEARCH_JOBS = {"daily-review": "毎日の確認"}
# 回ごとに終わるはずの作業。片方のAIが使えないときの判断待ち（open_items.AI_WAIT）だけは、決めた引き継ぎなので停止に数えない。
ROUND_WORK = ("round", "evaluation", "release", "sync")


def local_check(expected_origin=None):
    dist = ROOT / "site/dist"
    if not (dist / "index.html").is_file():
        return Check("local", "静的ビルド", "pending", "ビルド出力が未生成")
    try:
        page = Page((dist / "index.html").read_text(encoding="utf-8"))
        origin = page.canonicals[0].removesuffix("/") if len(page.canonicals) == 1 else None
        if expected_origin and origin and origin != expected_origin:
            return Check("local", "静的ビルド", "fail", "本番生成URLが監視の公開オリジンと一致しません")
        manifest = dist / "build-info.json"
        built = None
        if manifest.is_file():
            # 検査は現行の正本を基準にするため、生成版の照合を先に行う。
            info = json.loads(manifest.read_text(encoding="utf-8"))
            digest = subprocess.check_output(["node", "scripts/build-fingerprint.mjs"], cwd=ROOT / "site", text=True, timeout=20).strip()
            built = info.get("sourceFingerprint") if isinstance(info, dict) else None
            valid = all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) for value in (built, digest))
            if not valid or "origin" not in info or info["origin"] != origin:
                return Check("local", "静的ビルド", "fail", "生成時のソース識別情報を確認")
            if digest != built:
                return Check("local", "静的ビルド", "warning", f"{STALE_BUILD}（生成版 {built[:12]}）。旧出力の公開前検査は未実施")
        failures, count = verify(dist, origin, required_routes())
        if failures:
            unknown = "" if built else "。生成版を特定できないため、再生成して確認"
            return Check("local", "静的ビルド", "fail", f"{len(failures)}件の公開前検査失敗（{failures[0][:180]}）{unknown}")
        if not built:
            return Check("local", "静的ビルド", "warning", f"{count}ページの既存出力は正常。ソースとの照合には再生成が必要")
        kind = "ページ" if origin else "ページのプレビュー出力"
        return Check("local", "静的ビルド", "ok", f"{count}{kind}・現行ソース {built[:12]} の検査正常")
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        return Check("local", "静的ビルド", "fail", f"検査できません（{type(error).__name__}）")


def job_check(key, label, log_path, now, configured=True, running=None):
    running = running if running is not None else {}
    try:
        state, code = launch_job("jp.senpai-lab." + key)
        if state is None:
            return Check(key, label, "fail", "定期ジョブが登録されていません")
        if not configured:
            return Check(key, label, "pending", "接続設定未登録。実データの取得は未実行")
        if state == "running":
            started = running.setdefault(key, now.isoformat())
            if now - datetime.fromisoformat(started) > timedelta(hours=2):
                return Check(key, label, "fail", "定期処理が2時間以上実行中")
            return Check(key, label, "running", "定期処理を実行中")
        running.pop(key, None)
        if code is None:
            return Check(key, label, "pending", "初回実行待ち")
        if code != 0:
            return Check(key, label, "fail", f"前回の終了コード {code}")
        if not log_path.is_file() or now.timestamp() - log_path.stat().st_mtime > 32 * 3600:
            return Check(key, label, "fail", "直近32時間に実行ログの更新がありません")
        observed = datetime.fromtimestamp(log_path.stat().st_mtime, JST).strftime("%m/%d %H:%M")
        return Check(key, label, "ok", f"定期処理終了正常・ログ最終更新 {observed}")
    except (OSError, ValueError, subprocess.SubprocessError):
        return Check(key, label, "fail", "定期ジョブの状態を確認できません")


def editorial_root():
    """投稿の日次更新が一覧を書き込むフォルダー。監視を別のコピーで動かしても、更新する側と同じ一覧を確かめる。"""
    try:
        agent = plistlib.loads((Path.home() / "Library/LaunchAgents/jp.senpai-lab.editorial.plist").read_bytes())
        return Path(agent["WorkingDirectory"])
    except (OSError, ValueError, TypeError, KeyError, ExpatError):
        return ROOT


def editorial_check(now, running):
    result = job_check("editorial", "YouTube・note日次更新", PRIVATE / "発信日次更新.log", now, running=running)
    if result.status != "ok":
        return result
    try:
        from importlib import import_module
        sys.path.insert(0, str(ROOT / "tools/publishing"))
        profiles = import_module("refresh").publication_profiles()
        snapshot = json.loads((editorial_root() / "site/src/data/publishing.json").read_text())
        if snapshot["sources"] != profiles:
            raise ValueError("発信元が一致しない")
        latest = {key: datetime.fromisoformat(snapshot[key][0]["publishedAt"]) for key in ("youtube", "note")}
        freshness = "、".join(f"{key} {value.astimezone(JST):%m/%d %H:%M}" for key, value in latest.items())
        old = any(now - value > timedelta(hours=48) for value in latest.values())
        return Check("editorial", result.label, "warning" if old else "ok", f"{result.detail}。最新公開投稿 {freshness}" + ("。48時間以上未更新の媒体あり" if old else ""))
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        return Check("editorial", result.label, "fail", "公式フィードの出典または最新保存データが不整合")


def contact_job_check(mode, now):
    key = f'contact-{mode}'
    label = CONTACT_JOBS[mode][1]
    config = PRIVATE / CONTACT_CONFIG_NAME
    try:
        if not config.is_file():
            return Check(key, label, 'pending', '連携設定待ち')
        with config.open() as handle:
            settings = json.load(handle)
            config_stat = os.fstat(handle.fileno())
        if not isinstance(settings, dict):
            raise ValueError('設定形式')
        if settings.get(mode + '_enabled') is not True:
            return Check(key, label, 'pending', '連携停止中。起動待ち')
        if mode == 'codex' and settings.get('codex_auto_reload_off_confirmed') is not True:
            return Check(key, label, 'fail', 'Codexの追加購入設定を確認してください')
        state, code = launch_job('jp.senpai-lab.' + key)
        if state is None:
            return Check(key, label, 'fail', '定期ジョブが未登録です')
        heartbeat = PRIVATE / f'{key}-heartbeat.json'
        result = json.loads(heartbeat.read_text()) if heartbeat.is_file() else {}
        if not isinstance(result, dict):
            raise ValueError('実行記録形式')
        if result.get('config_version') != config_stat.st_mtime_ns:
            recent = now.timestamp() - config_stat.st_mtime <= 600
            return Check(key, label, 'pending' if recent else 'fail', '現行設定での連携結果待ち' if recent else '現行設定の連携結果が届いていません')
        if state != 'running' and code not in (0, None):
            return Check(key, label, 'fail', f'前回の終了コード {code}')
        age = now - datetime.fromisoformat(result['checked_at'])
        if not -timedelta(minutes=1) <= age <= timedelta(minutes=10):
            return Check(key, label, 'fail', '連携結果の最終更新を確認してください')
        if state == 'running':
            return Check(key, label, 'running', '連携を実行中')
        if result['exit_code'] != 0:
            return Check(key, label, 'fail', '前回の連携に失敗しました')
        return Check(key, label, 'ok', '定期連携正常（直近10分以内）')
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        return Check(key, label, 'fail', '連携設定・実行記録を確認してください')


def weekly_readings_check(now):
    label = "読みもの・一次情報評価"
    config = PRIVATE / "weekly-readings.json"
    if not config.is_file():
        return Check("weekly-readings", label, "pending", "読みもののジョブの設定待ち")
    try:
        settings = json.loads(config.read_text())
        job, code = launch_job("jp.senpai-lab.weekly-readings")
        if job is None:
            return Check("weekly-readings", label, "fail", "読みもののジョブが登録されていません")
        if job == "running":
            return Check("weekly-readings", label, "running", "一次情報の照合・評価を実行中")
        if code not in (None, 0):
            return Check("weekly-readings", label, "fail", f"読みもののジョブの終了コード {code}")
        reports = sorted((PRIVATE / "weekly-readings").glob("????-??-??/status.json"), reverse=True)
        if not reports:
            return Check("weekly-readings", label, "pending", "初回の照合待ち")
        from article_queue import ATTEMPTS, next_end, published_readings, confirmed_split, confirmed_return, REVISION_MESSAGE
        due = next_end(now.date(), ROOT / "knowledge/local", published_readings(ROOT), PRIVATE)
        current = PRIVATE / "weekly-readings" / due.isoformat() / "status.json"
        if not current.is_file():
            # 予定日に前の期間の原稿を扱ったときは、次の日の朝に今回の期間へ進む。
            handled = datetime.fromtimestamp(max(path.stat().st_mtime for path in reports), JST).date()
            start = max(due, handled + timedelta(days=1)) if handled >= due else due
            if (now.date(), now.hour) >= (start, 12):
                return Check("weekly-readings", label, "fail", f"今回の編集期間（{due}まで）の一次情報評価が記録されていません")
        report = current if current.is_file() else reports[0]
        status = json.loads(report.read_text())
        if status["status"] == "failed":
            return Check("weekly-readings", label, "fail", status["detail"])
        if status["status"] == "rejected":
            if code == 0 and confirmed_return(ROOT / "knowledge/local", report.parent.name, status):
                return Check("weekly-readings", label, "pending", f"{report.parent.name}分。{REVISION_MESSAGE}")
            return Check("weekly-readings", label, "warning", "一次情報評価が不合格のため掲載を見送り")
        if settings.get("ai_enabled") is not True or settings.get("auto_reload_off_confirmed") is not True:
            return Check("weekly-readings", label, "pending", f"一次情報の照合を登録済み。AI評価は費用条件確認待ち（最新 {report.parent.name}）")
        from owner_interview import OWNER_CONFIRMATION, awaiting_owner
        if code == 0 and confirmed_split(ROOT / "knowledge/local", report.parent.name, status):
            handoff = '本人による原稿の再確認待ち' if status['attempts'] == ATTEMPTS else '次回に再評価'
            return Check("weekly-readings", label, "pending",
                         f"{report.parent.name}分は独立評価が分かれたため公開保留（{status['attempts']}/{ATTEMPTS}回）。{handoff}。")
        if code == 0 and awaiting_owner(ROOT / "knowledge/local", status, "weekly-article", report.parent.name):
            return Check("weekly-readings", label, "pending", f"処理は正常に終了・本人の確認待ち。{status['detail']}",
                         OWNER_CONFIRMATION, str(status.get("recorded_at") or ""))
        return Check("weekly-readings", label, "pending" if status["status"] == "pending" else "ok", status["detail"])
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return Check("weekly-readings", label, "fail", "読みもののジョブの記録を確認できません")


def search_check(now, running):
    """毎日1回の確認が動いているかと、未完了の作業が残っていないかを台帳で確かめる。"""
    label = "毎日の確認・改善"
    try:
        from open_items import AI_WAIT, load
        from search_rounds import CONFIG, settings
        if settings(PRIVATE).get("enabled") is not True:
            return Check("search", label, "pending", "毎日の確認の設定待ち")
        jobs = {key: launch_job("jp.senpai-lab." + key)[0] for key in SEARCH_JOBS}
        missing = [SEARCH_JOBS[key] for key, state in jobs.items() if state is None]
        if missing:
            return Check("search", label, "fail", f"定期ジョブが登録されていません（{'、'.join(missing)}）")
        ledger = load(ROOT / "knowledge/local")
        updated = datetime.fromisoformat(ledger["updated_at"]) if ledger["updated_at"] else None
        active = [key for key, state in jobs.items() if state == "running"]
        for key in SEARCH_JOBS:
            # 前の点検のあとに処理が終わっていれば、今動いているのは次の実行。
            if key not in active or (key in running and updated and updated > datetime.fromisoformat(running[key])):
                running.pop(key, None)
        if active:
            started = min(datetime.fromisoformat(running.setdefault(key, now.isoformat())) for key in active)
            if now - started > WORK_LIMIT:
                return Check("search", label, "fail", "毎日の確認が4時間以上実行中")
            return Check("search", label, "running", f"{SEARCH_JOBS[active[0]]}を実行中")
        # 終了コードは一部の媒体の未取得でも0にならない。動いたかどうかは、毎回の最後に書く台帳の時刻で見る。
        due = last_review_run(now - timedelta(minutes=10))
        if updated is None:
            # 待ってよいのは、設定した後の最初の予定時刻まで。
            if (PRIVATE / CONFIG).stat().st_mtime < due.timestamp():
                return Check("search", label, "fail", f"{due:%m/%d %H:%M}の予定時刻を過ぎましたが、台帳がありません")
            return Check("search", label, "pending", "初回の確認待ち")
        if updated < due:
            return Check("search", label, "fail", f"{due:%m/%d %H:%M}の処理の記録がありません（最終 {updated:%m/%d %H:%M}）")
        stalled = [row["title"] for row in ledger["open"]
                   if row["owner"] == "auto" and row["key"].split(":")[0] in ROUND_WORK and row.get("reason_code") != AI_WAIT
                   and updated - datetime.fromisoformat(row["first_seen"]) > WORK_LIMIT]
        # 作業場所が止まると、どの変更も反映できない。ほかの手動の項目とは分けて、必要な操作を知らせる。
        blocked = [f'{row["title"]}。{row["next_action"]}' for row in ledger["open"] if row["key"].split(":")[0] == "workspace"]
        if blocked:
            return Check("search", label, "fail", "／".join(blocked))
        if stalled:
            return Check("search", label, "fail", f"4時間以上終わらない作業 {len(stalled)}件（{'、'.join(stalled[:3])}）")
        # 今の回の一部取得は、次の回が始まるまで未完了の側に残っている。欠測として数え、待ちには重ねない。
        partial = [row for row in ledger["open"] if row["key"].startswith(f"round:{now.date()}") and row.get("reason_code") == "partial"]
        counts = {name: sum(row["owner"] == owner and row not in partial for row in ledger["open"])
                  for owner, name in (("owner", "本人の操作待ち"), ("auto", "継続中"), ("manual", "手動対応の候補"), ("wait", "時期待ち"))}
        counts["本日の欠測"] = sum(row["date"] == str(now.date()) for row in ledger["missed"]) + len(partial)
        remaining = "・".join(f"{name}{count}件" for name, count in counts.items() if count)
        # 予定どおりの待ちだけなら警告にしない。
        waiting = counts.pop("時期待ち") and not any(counts.values())
        return Check("search", label, "warning" if remaining and not waiting else "ok",
                     f"{remaining}・最終確認 {updated:%m/%d %H:%M}" if waiting else
                     f"未完了あり（{remaining}）。詳しくは管理画面の未完了の一覧" if remaining else f"未完了なし・最終確認 {updated:%m/%d %H:%M}")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        return Check("search", label, "fail", "毎日の確認の状態・台帳を確認できません")


def growth_check():
    label = 'アクセス分析'
    try:
        daily = sorted((ROOT / 'knowledge/local/collection').glob('*.json'))
        if not daily:
            return Check('growth', label, 'pending', '初回の集計を待機')
        collection = json.loads(daily[-1].read_text())
        state = 'fail' if collection['exit_code'] else 'ok' if collection['configured'] else 'pending'
        return Check('growth', label, state, collection['detail'])
    except (OSError, ValueError, KeyError, TypeError):
        return Check('growth', label, 'fail', '集計の記録を確認できません')


def report_matches(output, date_expected, date_latest, label, origin):
    for path in output.glob(f"日次 - * - {label}.md"):
        try:
            target = datetime.strptime(path.name.split(" - ")[1], "%Y-%m-%d").date()
            if not date_expected <= target <= date_latest:
                continue
            lines = path.read_text(encoding="utf-8").splitlines()[:6]
            if str(target) in lines[0] and f"対象 {origin}" in lines:
                return True
        except (OSError, ValueError, IndexError):
            continue
    return False


def analytics_check(now, running, previously_ok=False, origin=None):
    config_path = PRIVATE / "analytics.json"
    result = job_check("analytics", "GA4・Search Console日次集計", PRIVATE / "アクセス日次集計.log", now, config_path.is_file(), running)
    if not config_path.is_file() and previously_ok:
        return Check("analytics", result.label, "fail", "以前の接続設定がなくなりました")
    if result.status != "ok" or not config_path.is_file():
        return result
    try:
        config = json.loads(config_path.read_text())
        if origin is not None and config.get("origin") != origin:
            return Check("analytics", result.label, "fail", "計測の対象URLが監視の公開オリジンと一致しません")
        output = knowledge_dir(config["output_dir"])
        timezone = config.get("timezone", "Asia/Tokyo")
        ga, search = reporting_dates(due_time(now, *COLLECT_TIME), timezone)
        newest_ga, newest_search = reporting_dates(now, timezone)
        expected = []
        if config.get("ga_property"):
            expected.append((ga, newest_ga, "senpai-labアクセス分析"))
        if config.get("search_property"):
            expected.extend((search, newest_search, f"Search Console（{label}）") for label in (SEARCH, SEARCH_AI, SEARCH_QUERIES))
        if not expected:
            return Check("analytics", result.label, "pending", "GA4・Search Consoleのプロパティが未設定")
        missing = [label for lo, hi, label in expected if not report_matches(output, lo, hi, label, config["origin"])]
        if missing:
            fresh_config = now.timestamp() - config_path.stat().st_mtime < 32 * 3600
            return Check("analytics", result.label, "pending" if fresh_config and not previously_ok else "fail", f"日付・対象URLの一致する日次集計がありません（{'、'.join(missing)}）")
        return Check("analytics", result.label, "ok" if len(expected) == 4 else "pending", f"設定済み{len(expected)}項目の対象日付・URLを確認" + ("。一部未接続" if len(expected) < 4 else ""))
    except (OSError, ValueError, KeyError, TypeError):
        return Check("analytics", result.label, "fail", "アクセス集計の設定・保存先を確認")


def disk_check():
    available = shutil.disk_usage(ROOT).free / (1024 ** 3)
    status = "fail" if available < 1 else "warning" if available < 5 else "ok"
    return Check("disk", "ローカル保存領域", status, f"空き {available:.1f}GiB。5GiB未満は容量を確認")


def browser_signature(dist):
    digest = hashlib.sha256()
    for directory in (dist, ROOT / "tools/site-quality"):
        for file in sorted(directory.rglob("*")):
            if not file.is_file() or "__pycache__" in file.parts:
                continue
            digest.update(file.relative_to(directory).as_posix().encode() + b"\0")
            digest.update(hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def browser_check(settings, state, folder, now, local):
    label = "ブラウザー操作・アニメーション"
    dist = ROOT / "site/dist"
    if local.status in ("pending", "fail") or not (dist / "index.html").is_file():
        return Check("browser", label, "pending", "有効なビルド出力の確認待ち")
    if local.status == "warning" and STALE_BUILD in local.detail:
        # ブラウザー点検も現行の正本を参照するため、旧出力は判定しない。
        return Check("browser", label, "pending", "再生成待ちのため、旧出力のブラウザー検査は見送り")
    try:
        signature = browser_signature(dist)
        last = state.get("browser_check", {})
        if not isinstance(last, dict):
            last = {}
        same_run = (last.get("signature") == signature and last.get("date") == now.date().isoformat()
                    and last.get("status") in ("ok", "fail") and isinstance(last.get("detail"), str))
        attempts = last.get("attempts", 1) if same_run else 0
        if type(attempts) is not int or attempts < 0:
            attempts = 0
            same_run = False
        last_time = last.get("checked_at_iso") if same_run else None
        try:
            retry_due = not last_time or now - datetime.fromisoformat(last_time) >= timedelta(minutes=30)
        except (TypeError, ValueError):
            retry_due = True
        if same_run and (last["status"] == "ok" or attempts >= 2 or not retry_due):
            status = last["status"]
            return Check("browser", label, "warning" if status == "ok" and local.status == "warning" else status,
                         f"{last['detail']}。実行 {last.get('checked_at', '当日')}（保存結果）" + ("。ソース再生成待ち" if local.status == "warning" else ""))
        chrome = Path(settings.get("chrome_path", "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"))
        if not chrome.is_file():
            return Check("browser", label, "pending", "検証用ブラウザーが見つかりません")
        output = folder / "browser" / now.strftime("%Y%m%d-%H%M%S")
        output.mkdir(mode=0o700, parents=True, exist_ok=True)
        cmd = [sys.executable, str(ROOT / "tools/site-quality/quality.py"), "--dist", str(dist), "--output", str(output), "--chrome", str(chrome)]
        try:
            with (output / "browser.log").open("w", encoding="utf-8") as log:
                completed = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=270)
            summary = json.loads((output / "summary.json").read_text()) if (output / "summary.json").is_file() else {}
            status = "ok" if completed.returncode == 0 and summary.get("status") == "ok" and signature == browser_signature(dist) else "fail"
            layout = summary.get("layout", {})
            animation = summary.get("animation", {})
            detail = f"{layout.get('pages')}ページ・{layout.get('conditions')}画面、アニメーション{animation.get('conditions')}条件合格（出力 {signature[:12]}）" if status == "ok" else "操作検査または検査中の出力変更を検知。browser.log を確認"
        except (OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError) as error:
            status, detail = "fail", f"ブラウザー検査の実行失敗（{type(error).__name__}）。browser.log を確認"
        log_path = output / "browser.log"
        try:
            if log_path.is_file():
                atomic_write(folder / "browser.log", log_path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            detail += "。共通ログへの転記に失敗"
        state["browser_check"] = {"signature": signature, "date": now.date().isoformat(), "checked_at": now.strftime("%m/%d %H:%M"), "checked_at_iso": now.isoformat(), "attempts": attempts + 1, "status": status, "detail": detail}
        return Check("browser", label, "warning" if status == "ok" and local.status == "warning" else status,
                     detail + f"。実行 {now:%m/%d %H:%M}" + ("。ソース再生成待ち" if local.status == "warning" else ""))
    except (OSError, ValueError, subprocess.SubprocessError):
        return Check("browser", label, "fail", "ブラウザー操作検査を実行できません。browser.log を確認")


def render(report):
    labels = {"ok": "正常", "pending": "設定・実行待ち", "running": "実行中", "warning": "注意", "fail": "要対応"}
    counts = {key: sum(item["status"] == key for item in report["checks"]) for key in labels}
    lines = ["# senpai-lab 監視状況", "", f"最終確認 {report['checked_at']}（日本時間）", "",
             "・".join(f"{labels[key]} {count}件" for key, count in counts.items() if count), "",
             "| 対象 | 状態 | 詳細 |", "|---|---|---|"]
    for item in report["checks"]:
        detail = item["detail"].replace("|", "｜").replace("\n", " ")
        lines.append(f"| {item['label']} | {labels[item['status']]} | {detail} |")
    lines += ["", "## 自動対応・AI改善", "", f"- {report['repair']}", f"- {report['review']}", "",
              "監視結果は30分ごとに更新します。設定待ちは実データ0件や稼働正常とは区別します。"]
    return "\n".join(lines) + "\n"


def capture(key, label, callback):
    try:
        return callback()
    except Exception as error:
        # 個別の検査に失敗しても他の点検結果は必ず記録する。
        return Check(key, label, "fail", f"検査処理に失敗（{type(error).__name__}）")


def archive_monitor_report(report, history=None):
    """点検時刻を主キーとしてリポジトリ内の非公開記録と履歴DBを更新する。"""
    history = Path(history) if history is not None else ROOT / "knowledge/local"
    observed = datetime.fromisoformat(report["checked_at"])
    if observed.tzinfo is None:
        raise ValueError("監視時刻にタイムゾーンがありません")
    key = observed.astimezone(JST).strftime("%Y-%m-%dT%H-%M-%S")
    directory = history / "monitor"
    history.mkdir(parents=True, exist_ok=True, mode=0o700)
    history.chmod(0o700)
    directory.mkdir(mode=0o700, exist_ok=True)
    record = {
        "date": observed.isoformat(),
        "status": "fail" if any(item["status"] == "fail" for item in report["checks"]) else "checked",
        "checks": report["checks"],
        "detail": " / ".join((report.get("repair", ""), report.get("review", ""))),
    }
    path = directory / f"{key}.json"
    write_json(path, record)
    from analytics_history import upsert_monitor
    upsert_monitor(history, "monitor", f"monitor/{key}.json", record)
    return path


def save_report(folder, report, notes=None):
    report["checks"] = [item for item in report["checks"] if item["key"] not in ("knowledge-write", "history-db")]
    write_json(folder / "latest.json", report)
    atomic_write(folder / "監視状況.md", render(report))
    if notes:
        try:
            atomic_write(notes / "senpai-lab 監視状況.md", render(report))
        except OSError:
            report["checks"].append(asdict(Check("knowledge-write", "Obsidian記録", "warning", "書き込み失敗。ローカルに監視結果を保存")))
            write_json(folder / "latest.json", report)
            atomic_write(folder / "監視状況.md", render(report))
    try:
        archive_monitor_report(report)
    except (OSError, ValueError, KeyError, TypeError, ImportError, RuntimeError, sqlite3.Error) as error:
        report["checks"].append(asdict(Check("history-db", "監視履歴DB", "warning", f"履歴同期に失敗（{type(error).__name__}）")))
        write_json(folder / "latest.json", report)
        atomic_write(folder / "監視状況.md", render(report))


def run_monitor(settings, report_only, folder, now):
    state_file = folder / "state.json"
    state, recovered_state = load_state(state_file, now)
    if recovered_state:
        state["last_ai_attempt"] = now.date().isoformat()
    origin = settings["origin"].rstrip("/")
    repo = settings.get("repo")
    if state.get("origin", origin) != origin:
        state["previously_live"] = False
        for name in ("failures", "reviewed_failures", "last_ok"):
            state.get(name, {}).pop("public", None)
    if state.get("repo", repo) != repo:
        for name in ("failures", "reviewed_failures", "last_ok"):
            state.get(name, {}).pop("ci", None)
    try:
        notes = knowledge_dir(settings.get("knowledge_dir"))
        knowledge = None
    except (ValueError, OSError):
        notes = None
        knowledge = Check("knowledge", "Obsidian記録", "warning", "保存先未確認。ローカルに監視結果を保存")
    running = state.setdefault("running_jobs", {})
    last_ok = state.setdefault("last_ok", {})
    try:
        # 作業中の版と比べると、正常な配信の直後を障害と誤る。本番は配信済みの版と比べる。
        released = released_config(repo)
        config = released or json.loads((ROOT / "site/src/data/site.json").read_text(encoding="utf-8"))
        public, live = public_check(origin, state.get("previously_live", False), config)
        if not released and public.status == "fail":
            public = replace(public, detail=public.detail + "。配信済みの版を確認できず、作業中の版と比べた結果です")
    except Exception as error:
        public = Check("public", "独自ドメイン", "fail", f"公開検査処理に失敗（{type(error).__name__}）")
        live = state.get("previously_live", False)
    local = capture("local", "静的ビルド", lambda: local_check(origin))
    checks = [public, local,
              capture("ci", "GitHub Actions", lambda: github_check(repo, previously_active=bool(last_ok.get("ci")))),
              capture("disk", "ローカル保存領域", disk_check),
              capture("editorial", "YouTube・note日次更新", lambda: editorial_check(now, running)),
              capture("weekly-readings", "読みもの・一次情報評価", lambda: weekly_readings_check(now)),
              capture("analytics", "GA4・Search Console日次集計", lambda: analytics_check(now, running, bool(last_ok.get("analytics")), origin)),
              capture("search", "毎日の確認・改善", lambda: search_check(now, running)),
              capture("growth", "アクセス分析", growth_check),
              capture("browser", "ブラウザー操作・アニメーション", lambda: browser_check(settings, state, folder, now, local))]
    # 数分かかるブラウザー点検の間も連携は更新される。開始時刻と比べると、正常な更新を未来の記録と誤る。
    checks.extend(capture(f'contact-{mode}', label, lambda: contact_job_check(mode, datetime.now(JST)))
                  for mode, (_, label) in CONTACT_JOBS.items())
    if knowledge:
        checks.append(knowledge)
    if recovered_state:
        checks.append(Check("state", "監視状態記録", "warning", "破損記録を保全して状態を復元。今回の自動対応を見送り"))
    try:
        watchdog_state = json.loads((folder / "watchdog.json").read_text(encoding="utf-8"))
        age = now - datetime.fromisoformat(watchdog_state["checked_at"])
        checks.append(Check("watchdog", "監視停止の点検", "ok" if age <= timedelta(minutes=45) else "warning", "独立した定期監視の確認" if age <= timedelta(minutes=45) else "停止点検の記録が45分以上更新されていません"))
    except (ValueError, OSError, KeyError, TypeError):
        checks.append(Check("watchdog", "監視停止の点検", "pending", "独立した停止点検の初回実行待ち"))
    failures = {item.key: item.detail for item in checks if item.status == "fail"}
    previous = state.get("failures", {})
    reviewed = state.get("reviewed_failures", {})
    attempts = {key: value for key, value in state.get("retry_attempts", {}).items() if key in failures or any(item.key == key and item.status == "running" for item in checks)}
    report = {"checked_at": now.isoformat(timespec="seconds"), "checks": [asdict(item) for item in checks],
              "repair": "今回の追加再実行なし", "review": "点検モード（AI・再実行なし）" if report_only else state.get("last_review_detail", "AI自動実行は費用条件の確認待ち")}
    if report_only:
        save_report(folder, report, notes)
        return int(bool(failures))

    last_ok.update((item.key, report["checked_at"]) for item in checks if item.status == "ok")
    state.update(origin=origin, repo=repo, previously_live=live, failures=failures, retry_attempts=attempts,
                 reviewed_failures={key: value for key, value in reviewed.items() if key in failures})
    # 先に観測結果を保存して、再実行やAIの途中で中断しても点検記録を保持。
    if recovered_state:
        attempts.update((key, now.isoformat()) for key in failures if key in ("editorial", "analytics"))
    write_json(state_file, state)
    save_report(folder, report, notes)
    write_json(folder / "heartbeat.json", {"checked_at": datetime.now(JST).isoformat(timespec="seconds")})
    actions = []
    if not recovered_state:
        for key in ("editorial", "analytics"):
            if key in failures and failures[key].startswith("前回の終了コード") and key not in attempts:
                attempts[key] = now.isoformat()
                write_json(state_file, state)
                try:
                    result = subprocess.run(["/bin/launchctl", "kickstart", f"gui/{os.getuid()}/jp.senpai-lab.{key}"], capture_output=True, timeout=10)
                    actions.append(f"{key} の再実行{'を依頼' if result.returncode == 0 else 'に失敗'}（同一障害1回）")
                except (OSError, subprocess.SubprocessError):
                    actions.append(f"{key} の再実行依頼結果不明（重複防止のため再依頼を保留）")
        new_labels = [item.label for item in checks if item.key in failures and item.key not in previous]
        recovered = [item.label for item in checks if item.status == "ok" and item.key in previous]
        if new_labels:
            notify("要対応 " + "、".join(new_labels))
        if recovered:
            notify("復旧確認 " + "、".join(recovered))
    report["repair"] = "、".join(actions) or "今回の追加再実行なし"

    outstanding = {key: value for key, value in failures.items() if key in previous and reviewed.get(key) != value}
    week = now.strftime("%G-W%V")
    weekly_due = state.get("last_review_week") != week and now.hour >= 11
    ai_enabled = settings.get("ai_enabled") is True and settings.get("auto_reload_off_confirmed") is True
    if not ai_enabled:
        report["review"] = "AI自動実行は費用条件の確認待ち"
    elif (outstanding or weekly_due) and not recovered_state and state.get("last_ai_attempt") != now.date().isoformat():
        state["last_ai_attempt"] = now.date().isoformat()
        report["review"] = "Codexによる隔離レビューを実行中"
        write_json(state_file, state)
        save_report(folder, report, notes)
        try:
            from ai_review import review
            result = review(ROOT, folder, checks, settings, now, weekly_due)
            report["review"] = result["detail"]
            state["last_review_detail"] = report["review"]
            if result["status"] == "completed":
                state["reviewed_failures"] = failures
                state["last_review_week"] = week
                notify("Codexの調査・改善候補を保存しました")
        except Exception as error:
            report["review"] = f"AIレビュー処理失敗（{type(error).__name__}）。次回の確認対象"
            state["last_review_detail"] = report["review"]
    elif state.get("last_ai_attempt"):
        report["review"] = f"直近のAI実行試行日 {state['last_ai_attempt']}。{state.get('last_review_detail', '同一障害の重複実行を抑制')}"

    save_report(folder, report, notes)
    fingerprint = [[item["key"], item["status"], item["detail"] if item["key"] != "disk" else "空き容量"] for item in report["checks"]]
    fingerprint.append(["review", "", state.get("last_review_detail", "")])
    if state.get("last_checks") != fingerprint:
        history = folder / "history.jsonl"
        if history.exists() and history.stat().st_size > 5_000_000:
            history.rename(folder / f"history-{now:%Y%m%d-%H%M%S}.jsonl")
        with history.open("a", encoding="utf-8") as log:
            log.write(json.dumps(report, ensure_ascii=False) + "\n")
        history.chmod(0o600)
    state["last_checks"] = fingerprint
    write_json(state_file, state)
    write_json(folder / "heartbeat.json", {"checked_at": datetime.now(JST).isoformat(timespec="seconds")})
    print(now.isoformat(timespec="seconds"), " / ".join(f"{x.label}={x.status}" for x in checks))
    return 0


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--config", type=Path, default=PRIVATE / "monitoring.json")
    cli.add_argument("--report-only", action="store_true", help="通知、再実行、AIレビューを行わず点検する")
    cli.add_argument("--public-only", metavar="HTTPS_ORIGIN", help="公開済みサイトのHTTP検査だけを実行する（CI用）")
    args = cli.parse_args()
    now = datetime.now(JST)
    settings = {} if args.public_only else json.loads(args.config.expanduser().read_text())
    origin = (args.public_only or settings["origin"]).rstrip("/")
    parsed = urlsplit(origin)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or origin != f"https://{parsed.netloc}":
        cli.error("監視する公開オリジンを確認してください")
    if args.public_only:
        result, _ = public_check(origin, True, json.loads((ROOT / "site/src/data/site.json").read_text()))
        print(result.label, result.status, result.detail)
        return int(result.status != "ok")
    FOLDER.mkdir(mode=0o700, parents=True, exist_ok=True)
    FOLDER.chmod(0o700)
    with (FOLDER / "run.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("先行する監視処理が実行中です")
            return 0
        return run_monitor(settings, args.report_only, FOLDER, now)


if __name__ == "__main__":
    raise SystemExit(main())
