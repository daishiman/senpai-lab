#!/usr/bin/env python3
"""同意済みのサイト計測を日付別に集計して、運営者向けのMarkdownに保存する。"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from search_extended import collect_extended, render_extended

from 週次レポート import (
    FORM_CLICK_EVENT, PAGE_EVENT_LABELS, PAGE_EVENTS, SEARCH, SEARCH_AI, SEARCH_QUERIES, ga_limited, private_directory, private_output,
    ga_page_report, request_api, safe_cell, search_report, write_report,
)


CATALOG = Path(__file__).resolve().parents[2] / "site/src/data/interest.json"
sys.path.insert(0, str(CATALOG.parents[3] / 'tools/growth'))
from knowledge import public_paths, safe_destination
from traffic_quality import QUALITY_REPORTS, assess_day, collect_traffic_quality
from visitor_profile import GA_REPORTS, collect_ga_profile

SCOPE = {
    "analytics": "https://www.googleapis.com/auth/analytics.readonly",
    "search": "https://www.googleapis.com/auth/webmasters.readonly",
}


def reporting_dates(now, timezone, override=None):
    day = override or now.astimezone(ZoneInfo(timezone)).date() - timedelta(days=1)
    available = now.astimezone(ZoneInfo("America/Los_Angeles")).date() - timedelta(days=3)
    return day, min(day, available)


def google_token(source):
    if token := os.environ.get("ANALYTICS_ACCESS_TOKEN"):
        return token
    import google.auth
    from google.auth.exceptions import GoogleAuthError
    from google.auth.transport.requests import Request

    try:
        credentials, _ = google.auth.default(scopes=[SCOPE[source]])
        credentials.refresh(Request())
    except GoogleAuthError as error:
        raise ConnectionError("Googleの読み取り用資格情報を確認してください。") from error
    if not credentials.token:
        raise ConnectionError("アクセストークンを取得できませんでした。")
    return credentials.token


def referral_source(value, hostname):
    """参照元のガード。旧データの自社ドメインだけの値をトップページ扱いしない。"""
    unknown = '(不明)'
    if not value or re.search(r'[\s\\]', value):
        return unknown
    try:
        ref = urlsplit(value)
        host = ref.hostname or ''
        if ref.scheme not in ('http', 'https') or ref.username is not None or ref.password is not None:
            return unknown
        if not re.fullmatch(r'(?:[a-z0-9-]{1,63}\.)+[a-z]{2,63}', host) or len(host) > 253:
            return unknown
        if host == hostname.lower():
            return ref.path if ref.path in public_paths() else '(自社・ページ不明)'
        # Analytics.astro と同じ範囲で、公開記事以外はドメインのみ。
        article = (re.fullmatch(r'/(?:articles?|blog|news|posts|column|press)/[a-z][a-z0-9-]{0,62}/?', ref.path)
                   and not re.search(r'\d{5}|[a-z0-9]{24}', ref.path))
        note = host == 'note.com' and re.fullmatch(r'/[a-z0-9_]{1,32}/n/n[0-9a-f]{12}/?', ref.path)
        return host + ref.path if article or note else host
    except ValueError:
        return unknown


def page_routes(rows, hostname):
    # URLの条件違いを除いてから集計。個別のURLは日報・履歴に渡さない。
    totals = {}
    for (referrer, path), (views,) in rows:
        path = path.split('?', 1)[0].split('#', 1)[0]
        if path not in public_paths():
            continue
        pair = (referral_source(referrer, hostname), path)
        totals[pair] = totals.get(pair, 0) + views
    return [(pair, (views,)) for pair, views in sorted(totals.items(), key=lambda row: -row[1])]


def ga_daily(fetch, property_id, hostname, day, catalog):
    endpoint = f"https://analyticsdata.googleapis.com/v1beta/properties/{property_id}:runReport"
    site_filter = {"filter": {"fieldName": "hostName", "stringFilter": {"matchType": "EXACT", "value": hostname}}}

    def report(dimensions, metrics, *, start=day, events=(), article_sections=True, limit=250):
        payload = {
            "dateRanges": [{"startDate": start.isoformat(), "endDate": day.isoformat()}],
            "dimensions": [{"name": name} for name in dimensions],
            "metrics": [{"name": name} for name in metrics],
            "dimensionFilter": site_filter,
            "orderBys": [{"metric": {"metricName": metrics[0]}, "desc": True}],
            "limit": str(limit),
        }
        if events:
            event_filter = {"filter": {"fieldName": "eventName", "inListFilter": {"values": events}}}
            if article_sections and (article_prefix := catalog.get("articleSectionPrefix")):
                article_filter = {"filter": {"fieldName": "eventName", "stringFilter": {
                    "matchType": "FULL_REGEXP",
                    "value": r"interest_(section_view|20s)_" + re.escape(article_prefix) + r"[1-9][0-9]*",
                }}}
                event_filter = {"orGroup": {"expressions": [event_filter, article_filter]}}
            payload["dimensionFilter"] = {"andGroup": {"expressions": [site_filter, event_filter]}}
        if dimensions in (["landingPage"], ["pagePath"], ["pagePath", "eventName"], list(GA_REPORTS["referrals"])):
            response = ga_page_report(fetch, endpoint, payload)
        else:
            response = fetch(endpoint, payload)
        rows = [
            (
                tuple(dim["value"] for dim in row["dimensionValues"]),
                tuple(float(metric["value"]) for metric in row["metricValues"]),
            )
            for row in response.get("rows", [])
        ]
        meta = response.get("metadata", {})
        if ga_limited(response):
            limited.append("/".join(dimensions))
        if timezone := meta.get("timeZone"):
            timezones.add(timezone)
        return page_routes(rows, hostname) if dimensions == list(GA_REPORTS["referrals"]) else rows

    limited, timezones = [], set()
    tracked_events = [
        *(f"interest_{action}_{key}" for key in catalog["links"] for action in ("view", "click")),
        *(f"interest_{action}_{key}" for key in catalog["sections"] for action in ("section_view", "20s")),
        *PAGE_EVENTS[1:],
    ]
    data = {
        "totals": report(["date"], ["sessions", "activeUsers", "newUsers"], start=day - timedelta(days=1)),
        "sources": report(["sessionSource", "sessionMedium"], ["sessions"]),
        "entry": report(["landingPage"], ["sessions"]),
        "pages": report(["pagePath"], ["screenPageViews", "userEngagementDuration"]),
        "events": report(["pagePath", "eventName"], ["eventCount"], events=tracked_events, limit=5000),
        "limited": limited,
        "timezones": timezones,
    }
    # ページ単位のセッション流入元。入口と、その後閲覧されたページを別々に集計する。
    limited_count = len(limited)
    data["landing_sources"] = report(["landingPage", "sessionSource", "sessionMedium"], ["sessions"], limit=5000)
    data["page_sources"] = report(["pagePath", "sessionSource", "sessionMedium"], ["screenPageViews"], limit=5000)
    data["attribution_limited"] = limited[limited_count:]
    del limited[limited_count:]
    # 端末・新規再訪は利用者プロファイルでなく、同意済み集計のセッション数と日別activeUsers。
    audience_start = len(limited)
    try:
        data["devices"] = report(["deviceCategory"], ["sessions", "activeUsers"], limit=100)
        data["new_returning"] = report(["newVsReturning"], ["sessions", "activeUsers"], limit=100)
        data["audience_status"] = "available" if len(limited) == audience_start else "unregistered_or_unavailable"
    except HTTPError as error:
        if error.code not in (400, 403, 404):
            raise
        data["devices"], data["new_returning"] = [], []
        data["audience_status"] = "unregistered_or_unavailable"
    destination_events = ["site_link_click", *(f"interest_click_{key}" for key in catalog["links"])]
    destination_limited_start = len(limited)
    try:
        data["click_destinations"] = report(
            ["pagePath", "eventName", "customEvent:link_destination"], ["eventCount"],
            events=destination_events, limit=5000,
        )
        data["destination_limited"] = len(limited) != destination_limited_start
        data["destination_status"] = "available" if not data["destination_limited"] else "unregistered_or_unavailable"
    except HTTPError as error:
        if error.code not in (400, 403, 404):
            raise
        data["click_destinations"] = []
        data["destination_limited"] = False
        data["destination_status"] = "unregistered_or_unavailable"
    # 任意ディメンション側の取得制限で、基本のセッション・ページ集計まで欠測扱いにしない。
    data["audience_limited"] = limited[audience_start:destination_limited_start]
    del limited[audience_start:]
    campaign_start = len(limited)
    try:
        data["campaigns"] = report(["sessionSource", "sessionMedium", "sessionManualCampaignName"], ["sessions"], limit=5000)
        data["campaign_status"] = "available" if len(limited) == campaign_start else "unavailable"
    except HTTPError as error:
        if error.code not in (400, 403, 404):
            raise
        data["campaigns"] = []
        data["campaign_status"] = "unavailable"
    del limited[campaign_start:]
    data["form_referrals_status"] = "unavailable"
    data["form_referrals"] = []
    if catalog.get("formTrackingFrom") and day.isoformat() >= catalog["formTrackingFrom"]:
        referral_start = len(limited)
        try:
            data["form_referrals"] = report(["pagePath", "pageReferrer"], ["eventCount"],
                                             events=[FORM_CLICK_EVENT], article_sections=False, limit=5000)
            if len(limited) == referral_start:
                data["form_referrals_status"] = "available"
        except HTTPError as error:
            if error.code not in (400, 403, 404):
                raise
        del limited[referral_start:]
    data["visitor_profile"] = {**collect_ga_profile(report, limited), **collect_traffic_quality(report, limited)}
    return data


def render(day, origin, data, catalog):
    lines = [f"# senpai-lab アクセス分析 {day}", "", f"対象 {origin}", ""]
    timezones = "、".join(sorted(data["timezones"])) or "応答に記載なし"
    lines.extend([f"GA4取得結果（タイムゾーン {timezones}）", ""])
    values = {key[0]: counts for key, counts in data["totals"]}
    current = values.get(day.strftime("%Y%m%d"))
    previous_day = day - timedelta(days=1)
    previous = values.get(previous_day.strftime("%Y%m%d"))
    if current:
        lines.append(f"- セッション {int(current[0]):,}、アクティブユーザー {int(current[1]):,}")
        if previous and "date" not in data["limited"]:
            lines.append(f"- セッションは前日から {int(current[0] - previous[0]):+,} 件")
    else:
        lines.append("- この日のGA4集計行は取得されていません。")

    def table(title, headers, rows):
        lines.extend(["", f"## {title}", ""])
        if not rows:
            lines.append("取得行なし。")
            return
        lines.extend(["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)])
        lines.extend("| " + " | ".join(map(str, row)) + " |" for row in rows)

    table("流入元", ("流入元", "経路", "セッション"), [
        (safe_cell(source), safe_cell(medium), int(metrics[0]))
        for (source, medium), metrics in data["sources"][:12]
    ])
    table("最初に見られたページ", ("ページ", "セッション"), [
        (safe_cell(path), int(metrics[0])) for (path,), metrics in data["entry"][:12]
    ])
    if data.get("audience_status") == "available":
        table("端末別のセッションと日別アクティブユーザー", ("端末", "セッション", "日別アクティブユーザー"), [
            (safe_cell(device), int(metrics[0]), int(metrics[1]))
            for (device,), metrics in data.get("devices", [])
        ])
        table("初回・再訪別セッションと日別アクティブユーザー", ("区分", "セッション", "日別アクティブユーザー"), [
            (safe_cell(segment), int(metrics[0]), int(metrics[1]))
            for (segment,), metrics in data.get("new_returning", [])
        ])
    else:
        lines.extend(["", "訪問者の端末・初回再訪区分は未登録または取得できません。"])
    profile_labels = {
        "countries": "国・地域", "regions": "都道府県・州", "cities": "市区町村",
        "browsers": "ブラウザ", "operating_systems": "OS", "channels": "流入チャネル", "sources": "流入元・経路",
        "landings": "入口ページ", "referrals": "直前のページと閲覧先",
        "hours": "時間帯（GA4のタイムゾーン）", "region_landings": "地域と入口ページ",
        "channel_landings": "チャネルと入口ページ", "source_landings": "流入元・経路と入口ページ",
    }
    for key, record in data.get("visitor_profile", {}).items():
        if key in QUALITY_REPORTS:
            continue
        title = profile_labels[key]
        if record["status"] != "ok":
            lines.extend(["", f"- {title}　" + {"no_rows": "取得行なし", "limited": "取得制限あり"}.get(record["status"], "取得未確認")])
            continue
        if key == "hours":
            table(title, ("時間", "訪問開始イベント"), [
                (safe_cell(keys[0]), int(counts[0])) for keys, counts in record["rows"]
            ])
            continue
        if key == "referrals":
            table(title, ("参照元", "開いたページ", "閲覧回数"), [
                (safe_cell(source), safe_cell(target), int(counts[0]))
                for (source, target), counts in record["rows"][:20]
            ])
            continue
        table(title, ("区分", "セッション", "エンゲージメントのあったセッション"), [
            (safe_cell(" / ".join(keys)), int(counts[0]), int(counts[1]))
            for keys, counts in record["rows"][:20]
        ])
    for key, label in (("quality_channels", "流入チャネル"), ("quality_environments", "国・OS・ブラウザ・言語")):
        if key not in data.get("visitor_profile", {}):
            continue
        title = f"ボット混入の点検（{label}別）"
        quality = assess_day(data, key)
        if quality["status"] != "ok":
            lines.extend(["", f"- {title}　" + {"no_rows": "取得行なし", "limited": "取得制限あり"}.get(quality["status"], "取得未確認")])
            continue
        if quality["flagged"]:
            table(title, ("区分", "判定", "兆候と根拠", "訪問", "閲覧"), [
                (safe_cell(" / ".join(row["keys"])), row["verdict"],
                 "、".join(f'{sign["label"]}（{sign["evidence"]}）' for sign in row["signs"]),
                 f'{row["sessions"]:g}（{row["session_share"]:.0%}）', f'{row["views"]:g}（{row["view_share"]:.0%}）')
                for row in quality["flagged"]
            ])
        else:
            lines.extend(["", f"- {title}　兆候のある区分なし"])
        lines.append(f'\n{quality["checked"]}区分のうち{quality["insufficient"]}区分は20訪問未満のため、滞在・反応率の割合では判定していません。')
    for key, title, metric in (("landing_sources", "入口ページ別の流入元", "セッション"),
                               ("page_sources", "閲覧ページ別のセッション流入元", "閲覧回数")):
        table(title, ("ページ", "流入元", "経路", metric), [
            (safe_cell(path), safe_cell(source), safe_cell(medium), int(values[0]))
            for (path, source, medium), values in data.get(key, [])[:30]
        ])
    if data.get("attribution_limited"):
        lines.append("\nページ別流入元に取得制限があります。期間比較からは除外します。")

    pages = [(path, int(views), duration) for (path,), (views, duration) in data["pages"] if path.startswith("/")]
    table("よく読まれたページ", ("ページ", "閲覧", "閲覧1回あたりのアクティブ時間"), [
        (safe_cell(path), views, f"{duration / views:.1f}秒" if views else "—")
        for path, views, duration in pages[:12]
    ])
    if pages and "pagePath" not in data["limited"]:
        lines.append(f"\n閲覧数が最も多かったページ {safe_cell(pages[0][0])}。")
        candidates = [(duration / views, path, views) for path, views, duration in pages if views >= 5]
        if candidates:
            seconds, path, views = max(candidates)
            lines.append(f"閲覧5回以上の中でアクティブ時間が最長だったページ {safe_cell(path)}（{seconds:.1f}秒／回、{views}閲覧）。")

    events = {(path, event): int(metrics[0]) for (path, event), metrics in data["events"] if path.startswith("/")}
    event_rows_complete = "pagePath/eventName" not in data["limited"]
    if not event_rows_complete:
        lines.append("\nイベント集計に取得制限があるため、この日のクリック率と長時間表示率の算出を省略しました。")

    def measured_rows(labels, view_prefix, action_prefix):
        rows = []
        for key, label in labels.items():
            view_event, action_event = view_prefix + key, action_prefix + key
            for path in sorted({path for path, event in events if event in (view_event, action_event)}):
                views = events.get((path, view_event))
                actions = events.get((path, action_event))
                if actions is None and views and event_rows_complete:
                    actions = 0
                rate = actions / views if event_rows_complete and views and actions is not None and actions <= views else None
                rows.append((path, label, views, actions, rate))
        return sorted(rows, key=lambda row: (row[4] is None, -(row[4] or 0), -(row[2] or 0), row[0], row[1]))

    def count(value):
        return "—" if value is None else value

    link_rows = measured_rows(catalog["links"], "interest_view_", "interest_click_")
    table("リンクのクリック率", ("ページ", "リンク", "表示", "クリック", "表示に対する率"), [
        (safe_cell(path), label, count(views), count(clicks), f"{rate:.1%}" if rate is not None else "—")
        for path, label, views, clicks, rate in link_rows
    ])
    eligible = next((row for row in link_rows if row[4] and row[2] >= 5), None)
    if eligible:
        path, label, views, clicks, _ = eligible
        lines.append(f"\n表示5回以上で率が最も高かったリンク {safe_cell(path)} の「{label}」（{clicks}/{views}）。")

    if data.get("destination_status") == "available" and not data.get("destination_limited"):
        destinations = [(safe_cell(path), "サイト内リンク" if event == "site_link_click" else safe_cell(event.removeprefix("interest_click_")),
                         safe_cell(safe_destination(destination, origin) or "対象外"), int(metrics[0]))
                        for (path, event, destination), metrics in data.get("click_destinations", [])
                        if path.startswith("/") and (event.startswith("interest_click_") or event == "site_link_click")]
        table("実測クリック先（カスタムディメンション登録後）", ("クリック元ページ", "リンク", "遷移先", "クリック"), destinations)
    else:
        lines.extend(["", "## 実際のクリック先", "", "遷移先は未登録または取得できません。GA4カスタムディメンション登録後の実測値を待っています。"])

    section_labels = dict(catalog["sections"])
    if article_prefix := catalog.get("articleSectionPrefix"):
        article_event = re.compile(r"interest_(?:section_view|20s)_(" + re.escape(article_prefix) + r"([1-9][0-9]*))")
        for _, event in events:
            if match := article_event.fullmatch(event):
                section_labels[match[1]] = catalog["articleSectionLabel"].format(id=match[2])
    section_rows = measured_rows(section_labels, "interest_section_view_", "interest_20s_")
    table("主要セクションの閲覧傾向", ("ページ", "内容", "表示", "連続20秒以上", "表示に対する率"), [
        (safe_cell(path), label, count(views), count(reads),
         f"{rate:.1%}" if rate is not None else "—")
        for path, label, views, reads, rate in section_rows
    ])
    table("FAQ・相談・SNS案内の反応", ("ページ", *(PAGE_EVENT_LABELS[event] for event in PAGE_EVENTS[1:])), [
        (safe_cell(path), *(events.get((path, event), "—") for event in PAGE_EVENTS[1:]))
        for path in sorted({path for path, event in events if event in PAGE_EVENTS[1:]})
    ])

    if data["limited"]:
        lines.extend(["", "集計の一部にはしきい値、取得上限、サンプリング等の制限があります。対象項目 " + "、".join(data["limited"])])
    lines.extend(["", "表示とクリックは対象リンクごとに1ページ表示につき各1回まで。率は表示回数を分母にし、少数の行では一件で大きく動きます。",
                  "初回・再訪の区分はGA4のnewVsReturning定義、端末区分はdeviceCategoryです。各区分のセッション数と日別アクティブユーザー数は異なる指標です。",
                  "アクティブ時間はページにフォーカスがあった時間の合計を閲覧数で割った値です。主要セクションは画面中央付近に入ったページ数と、そこで20秒以上連続して表示されたページ数を集計します。",
                  "サイトへの訪問とボタン操作は、計測を許可した利用者の集計です。相談窓口のクリックは実際の受信件数とは別に扱います。",
                  "— は取得行がない項目または算出できない率です。表示行があり取得制限のないイベント集計では、対応する操作の取得行がない場合を記録上の0件としています。",
                  "FAQ・出典・相談窓口の識別子別分析にはGA4のカスタムディメンション登録が必要です。登録状態はこのレポートでは未確認です。"])
    return "\n".join(lines)


def render_search(day, origin, label, data):
    lines = [f"# senpai-lab Search Console {label} {day}", "", f"対象 {origin}", "",
             "取得対象日付は米国太平洋時間です。確定データを取得しています。", ""]
    if data.limited:
        lines.extend(["取得上限に達したため、一部の行が取得されていない可能性があります。", ""])
    if label == SEARCH_QUERIES and data.rows:
        lines.extend(["| ページ | 検索語 | 表示 | クリック | クリック率 |", "|---|---|---:|---:|---:|"])
        for path, queries in sorted(data.rows.items()):
            for query, (impressions, clicks) in sorted(queries.items(), key=lambda item: item[1][1], reverse=True):
                ctr = f"{clicks / impressions:.1%}" if impressions else "—"
                query_text = re.sub(r"[\x00-\x1f\x7f&|<>\\`\[\]*_]", lambda match: f"&#{ord(match[0])};", query)
                lines.append(f"| {safe_cell(path)} | {query_text} | {impressions} | {clicks} | {ctr} |")
    elif data.rows:
        lines.extend(["| ページ | 表示 | クリック |", "|---|---:|---:|"])
        lines.extend(f"| {safe_cell(path)} | {impressions} | {clicks} |"
                     for path, (impressions, clicks) in sorted(data.rows.items()))
    else:
        lines.append("取得行なし。この日の検索結果は確認できていません。")
    lines.extend(["", "検索APIは上位の行を返す仕様で全件取得は保証されません。",
                  "検索全体には生成AI面の表示とクリックも含まれます。"])
    if data.extended is not None:
        lines.append(render_extended(data.extended, safe_cell))
    if label == SEARCH_QUERIES:
        lines.append("匿名化された検索語は取得できません。検索語別の合計はページ別の合計と一致しない場合があります。")
    return "\n".join(lines)


def save_source(name, output, load):
    try:
        private_output(output)
        write_report(load(), output)
    except HTTPError as error:
        print(f"{name} は取得できませんでした（HTTP {error.code}）。既存の記録を保持しました。", file=sys.stderr)
        return False
    except ConnectionError:
        print(f"{name} は接続に失敗しました。Googleの読み取り用資格情報を確認してください。既存の記録を保持しました。", file=sys.stderr)
        return False
    except (ImportError, OSError, URLError, KeyError, ValueError, TimeoutError) as error:
        print(f"{name} は集計・保存に失敗しました（{type(error).__name__}）。既存の記録を保持しました。", file=sys.stderr)
        return False
    print(f"{name} の集計を保存しました。")
    return True


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--config", type=Path, required=True, help="計測プロパティと保存先を記載した非公開JSON")
    cli.add_argument("--date", type=date.fromisoformat, help="省略時はGA4のタイムゾーンで前日")
    cli.add_argument("--skip-unconfigured", action="store_true", help="定期実行で計測設定がまだない場合は未設定として終了する")
    cli.add_argument("--archive", action="store_true", help="リポジトリ内の非公開ナレッジに集計値を蓄積する")
    cli.add_argument("--source", choices=("ga4", "search"), help="指定した計測だけを再取得する")
    args = cli.parse_args()
    if args.skip_unconfigured and not args.config.expanduser().is_file():
        print("接続設定が未設定です。GA4・Search Consoleとも集計未実行です。")
        return 0
    try:
        config = json.loads(args.config.expanduser().read_text(encoding="utf-8"))
        if not isinstance(config, dict):
            raise ValueError("日次集計の設定はJSONオブジェクトで記載してください。")
        origin = config["origin"]
        if not isinstance(origin, str):
            raise ValueError("本番URLを確認してください。")
        parsed = urlsplit(origin)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or f"https://{parsed.netloc}" != origin):
            raise ValueError("本番URLを確認してください。")
        zone = ZoneInfo(config.get("timezone", "Asia/Tokyo"))
        day, search_day = reporting_dates(datetime.now(zone), zone.key, args.date)
        catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
        folder = Path(config["output_dir"]).expanduser()
        private_directory(folder)
        if credentials := config.get('credentials_file'):
            credential_path = Path(credentials).expanduser().resolve(strict=True)
            if not credential_path.is_file() or credential_path.is_relative_to(CATALOG.parents[3]):
                raise ValueError('リポジトリ外の認証ファイルを確認してください。')
            os.environ['GOOGLE_APPLICATION_CREDENTIALS'] = str(credential_path)
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(f"日次集計の設定を確認してください。{error}", file=sys.stderr)
        return 1

    ga_property = config.get("ga_property") if args.source != "search" else None
    search_property = config.get("search_property") if args.source != "ga4" else None
    if not ga_property and not search_property:
        print("GA4・Search Consoleのプロパティが未設定です。集計未実行です。")
        return 0 if args.skip_unconfigured else 1

    def fetcher(source):
        token = google_token(source)
        return lambda url, payload: request_api(url, payload, token)

    def load_ga():
        if not re.fullmatch(r"[0-9]+", str(ga_property)):
            raise ValueError("GA4の数値プロパティIDを確認してください。")
        daily = ga_daily(fetcher("analytics"), str(ga_property), parsed.hostname, day, catalog)
        if args.date is None and daily["timezones"] and daily["timezones"] != {zone.key}:
            raise ValueError("設定のタイムゾーンとGA4プロパティのタイムゾーンが一致しません。")
        report = render(day, origin, daily, catalog)
        if args.archive:
            sys.path.insert(0, str(CATALOG.parents[3] / 'tools/growth'))
            from knowledge import archive_ga
            archive_ga(day, origin, daily)
        return report

    success = []
    if ga_property:
        success.append(save_source("GA4", folder / f"日次 - {day} - senpai-labアクセス分析.md", load_ga))
    elif args.source != "search":
        print("GA4は未設定です。集計未実行です。")
    if search_property:
        for label, scope in ((SEARCH, "overall"), (SEARCH_AI, "generativeAi"), (SEARCH_QUERIES, "queries")):
            def load_search():
                if not isinstance(search_property, str):
                    raise ValueError("Search Consoleのプロパティ識別子を確認してください。")
                fetch = fetcher("search")
                data = search_report(fetch, search_property, origin, search_day.isoformat(), search_day.isoformat(), scope)
                if scope == 'overall' and config.get('search_extended') is True:
                    extended = collect_extended(fetch, search_property, origin, search_day.isoformat(),
                                                config.get('search_platform_properties', {}))
                    data = data._replace(extended=extended)
                report = render_search(search_day, origin, label, data)
                if args.archive:
                    sys.path.insert(0, str(CATALOG.parents[3] / 'tools/growth'))
                    from knowledge import archive_search
                    archive_search(search_day, origin, scope, data)
                return report

            output = folder / f"日次 - {search_day} - Search Console（{label}）.md"
            success.append(save_source(f"Search Console（{label}）", output, load_search))
    elif args.source != "ga4":
        print("Search Consoleは未設定です。集計未実行です。")
    return 0 if all(success) else 1


if __name__ == "__main__":
    raise SystemExit(main())
