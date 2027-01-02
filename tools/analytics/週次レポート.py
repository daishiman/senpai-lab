#!/usr/bin/env python3
"""GA4とSearch Consoleの読み取り専用APIから同じ長さの2期間を比較する。"""

import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from typing import NamedTuple
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


WORKSPACE = Path(__file__).resolve().parents[2]
FORM_CLICK_EVENT = json.loads((WORKSPACE / "site/src/data/interest.json").read_text(encoding="utf-8"))["formClickEvent"]
PUBLICATIONS = {"YouTube": "youtube", "note": "note", "X": "x"}
PAGE_EVENT_LABELS = {
    "page_view": "閲覧",
    "faq_select": "FAQの選択",
    "faq_source_click": "FAQの出典",
    "contact_guide_click": "相談案内",
    "contact_channel_click": "相談窓口",
    FORM_CLICK_EVENT: "Googleフォームへのクリック",
    "sns_follow_prompt_view": "SNS案内の表示",
    "sns_follow_prompt_click": "SNS案内からの外部リンククリック",
}
PAGE_EVENTS = tuple(PAGE_EVENT_LABELS)
PUBLICATION_EVENTS = tuple(
    f"{channel}_{action}"
    for channel in PUBLICATIONS.values()
    for action in ("link_impression", "outbound_click")
)
SEARCH = "通常検索を含む全体"
SEARCH_AI = "Googleの生成AI"
SEARCH_QUERIES = "検索語とページ"
SEARCH_ROW_LIMIT = 25000
GA_PAGE_LIMIT = 250000


class GaReport(NamedTuple):
    totals: list[int]
    timezone: str
    activity: dict[str, dict[str, int]]
    totals_limited: bool
    activity_limited: bool


class SearchReport(NamedTuple):
    rows: dict[str, tuple[int, int] | dict[str, tuple[int, int]]]
    limited: bool
    extended: list[dict] | None = None


def ga_restricted(report):
    metadata = report.get("metadata", {})
    return bool(metadata.get("subjectToThresholding") or metadata.get("dataLossFromOtherRow")
                or metadata.get("samplingMetadatas") or metadata.get("schemaRestrictionResponse", {}).get("activeMetricRestrictions"))


def ga_limited(report):
    return ga_restricted(report) or report.get("rowCount", 0) > len(report.get("rows", []))


def ga_page_report(fetch, endpoint, payload):
    # 同数の行でも境界がぶれないように、既存の指標順に全ディメンションを加える。
    tie_breakers = [{"dimension": {"dimensionName": dim["name"]}} for dim in payload["dimensions"]]
    payload = payload | {"orderBys": payload.get("orderBys", []) + tie_breakers}
    first = fetch(endpoint, payload)
    rows = first.get("rows", [])
    total = first.get("rowCount")
    limit = int(payload["limit"])
    if not isinstance(rows, list):
        raise ValueError("GA4の取得行が不正です。")
    if total is None and len(rows) < limit:
        return first
    if type(total) is not int or total < len(rows) or len(rows) > limit:
        raise ValueError("GA4の行数が不正です。")
    if total == len(rows) or len(rows) < limit or ga_restricted(first):
        return first

    # 追加は1回まで。残りが多い場合は元の総行数で取得制限を判定する。
    limit = min(total - len(rows), GA_PAGE_LIMIT)
    second = fetch(endpoint, payload | {"offset": str(len(rows)), "limit": str(limit)})
    if ga_restricted(second):
        return first
    extra = second.get("rows", [])
    if (second.get("rowCount") != total or not isinstance(extra, list) or len(extra) != limit
            or second.get("metadata", {}).get("timeZone") != first.get("metadata", {}).get("timeZone")):
        raise ValueError("GA4の続きの取得結果が一致しません。")
    combined = rows + extra
    seen = set()
    for row in combined:
        key = tuple(dim["value"] for dim in row["dimensionValues"])
        if len(key) != len(payload["dimensions"]) or key in seen:
            raise ValueError("GA4の取得行に欠落または重複があります。")
        seen.add(key)
    return first | {"rows": combined}


def ga_metrics(report):
    return [int(metric["value"]) for row in report.get("rows", []) for metric in row["metricValues"]]


def request_api(url, payload, token):
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=15) as response:
        return json.load(response)


def ga_reports(fetch, property_id, hostname, start, end):
    endpoint = f"https://analyticsdata.googleapis.com/v1beta/properties/{property_id}:runReport"
    base = {
        "dateRanges": [{"startDate": start, "endDate": end}],
        "dimensionFilter": {"filter": {
            "fieldName": "hostName",
            "stringFilter": {"matchType": "EXACT", "value": hostname},
        }},
    }
    totals_report = fetch(endpoint, base | {"metrics": [{"name": "activeUsers"}, {"name": "sessions"}]})
    totals = ga_metrics(totals_report)
    collected_events = (*PAGE_EVENTS, *PUBLICATION_EVENTS)
    activity_report = ga_page_report(fetch, endpoint, base | {
        "dimensions": [{"name": "pagePath"}, {"name": "eventName"}],
        "metrics": [{"name": "eventCount"}],
        "dimensionFilter": {"andGroup": {"expressions": [
            base["dimensionFilter"],
            {"filter": {"fieldName": "eventName", "inListFilter": {"values": collected_events}}},
        ]}},
        "limit": str(GA_PAGE_LIMIT),
    })
    activity = defaultdict(dict)
    for row in activity_report.get("rows", []):
        path, event = (item["value"] for item in row["dimensionValues"])
        if path.startswith("/") and event in collected_events:
            activity[path][event] = int(row["metricValues"][0]["value"])
    metadata = activity_report.get("metadata", {})
    return GaReport(totals, metadata.get("timeZone", ""), dict(activity),
                    ga_limited(totals_report), ga_limited(activity_report))


def ga_publication_referrals(fetch, property_id, hostname, start, end):
    endpoint = f"https://analyticsdata.googleapis.com/v1beta/properties/{property_id}:runReport"
    sources = {channel: label for label, channel in PUBLICATIONS.items()} | {
        "youtube.com": "YouTube", "youtu.be": "YouTube",
        "note.com": "note", "x.com": "X", "twitter.com": "X", "t.co": "X",
    }
    known_sources = [*sources, *("www." + source for source in sources if "." in source)]
    report = fetch(endpoint, {
        "dateRanges": [{"startDate": start, "endDate": end}],
        "dimensions": [{"name": "sessionSource"}],
        "metrics": [{"name": "sessions"}],
        "dimensionFilter": {"andGroup": {"expressions": [
            {"filter": {"fieldName": "hostName", "stringFilter": {"matchType": "EXACT", "value": hostname}}},
            {"filter": {"fieldName": "sessionSource", "inListFilter": {"values": known_sources}}},
        ]}},
        "limit": "100",
    })
    result = defaultdict(int)
    for row in report.get("rows", []):
        source = row["dimensionValues"][0]["value"].lower().removeprefix("www.")
        if source in sources:
            result[sources[source]] += int(row["metricValues"][0]["value"])
    return dict(result), ga_limited(report)


def search_report(fetch, property_url, origin, start, end, scope):
    queries = scope == "queries"
    endpoint = "https://www.googleapis.com/webmasters/v3/sites/" + quote(property_url, safe="") + "/searchAnalytics/query"
    payload = {
        "startDate": start,
        "endDate": end,
        "type": "web",
        "scope": "overall" if queries else scope,
        "dataState": "final",
        "dimensions": ["page", "query"] if queries else ["page"],
        "dimensionFilterGroups": [{"filters": [{
            "dimension": "page",
            "operator": "includingRegex",
            "expression": "^" + re.escape(origin) + "/",
        }]}],
        "rowLimit": SEARCH_ROW_LIMIT,
    }
    result = {}
    seen = set()
    limited = False
    for offset in (0, SEARCH_ROW_LIMIT):
        request = payload | {"startRow": offset} if offset else payload
        response = fetch(endpoint, request)
        if offset and "rows" not in response and "responseAggregationType" not in response:
            raise ValueError("検索の続きの取得結果が不完全です。")
        rows = response.get("rows", [])
        if not isinstance(rows, list) or len(rows) > SEARCH_ROW_LIMIT:
            raise ValueError("検索の取得行が不正です。")
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("keys"), list) or len(row["keys"]) != len(payload["dimensions"]):
                raise ValueError("検索の取得キーが不正です。")
            url = row["keys"][0]
            if not url.startswith(origin + "/"):
                continue
            # パラメータ違いは従来どおり合算し、同一URLの再取得だけを除く。
            if not queries:
                if url in seen:
                    limited = True
                    continue
                seen.add(url)
            path = urlsplit(url).path
            target, key = (result.setdefault(path, {}), row["keys"][1]) if queries else (result, path)
            impressions, clicks = target.get(key, (0, 0))
            target[key] = impressions + int(row["impressions"]), clicks + int(row["clicks"])
        full = len(rows) == SEARCH_ROW_LIMIT
        if not full or queries or limited or offset:
            limited = limited or full
            break
    return SearchReport(result, limited)


def collect(args, fetch, start, end):
    start_text, end_text = start.isoformat(), end.isoformat()
    hostname = urlsplit(args.origin).hostname
    sources = []
    if args.ga_property:
        sources.extend([
            ("GA4", lambda: ga_reports(fetch, args.ga_property, hostname, start_text, end_text)),
            ("発信経由の訪問", lambda: ga_publication_referrals(fetch, args.ga_property, hostname, start_text, end_text)),
        ])
    if args.search_property:
        sources.extend([
            (SEARCH, lambda: search_report(fetch, args.search_property, args.origin, start_text, end_text, "overall")),
            (SEARCH_AI, lambda: search_report(fetch, args.search_property, args.origin, start_text, end_text, "generativeAi")),
        ])
    results = {}
    errors = []
    for name, load in sources:
        try:
            results[name] = load()
        except HTTPError as error:
            errors.append(f"{name} は取得できませんでした（HTTP {error.code}）。")
        except (OSError, HTTPException, URLError, TimeoutError, ValueError, KeyError) as error:
            errors.append(f"{name} は取得できませんでした（{type(error).__name__}）。")
    return results, errors


def safe_cell(value):
    return re.sub(r"[^\x20-\x7e]|[|<>\\`]", lambda match: quote(match[0], safe=""), value)


def event_total(activity, event):
    observed = [events[event] for events in activity.values() if event in events]
    return str(sum(observed)) if observed else "—"


def report_period(name, start, end, data, errors):
    lines = [f"## {name} {start}〜{end}", ""]
    ga = data.get("GA4")
    referrals = data.get("発信経由の訪問")
    if ga:
        totals, timezone, activity, totals_limited, activity_limited = ga
        user_summary = f"アクティブユーザー {totals[0]}、セッション {totals[1]}" if len(totals) == 2 else "利用者数・セッションの取得行なし"
        lines.extend([f"GA4のサイト全体は {user_summary}。プロパティのタイムゾーンは {timezone or '応答に記載なし'}。", ""])
        if totals_limited:
            lines.extend(["GA4のサイト全体の集計に取得制限があります。", ""])
        if activity_limited:
            lines.extend(["GA4のページ別集計には、しきい値や件数上限等による取得制限があります。", ""])
    else:
        activity = {}

    if ga or referrals:
        observed_sessions, referral_limited = referrals or ({}, False)
        lines.extend([
            "| 発信媒体 | 発信からサイトへのセッション | サイト内リンク表示 | サイトから発信へのクリック |",
            "|---|---:|---:|---:|",
        ])
        for label, channel in PUBLICATIONS.items():
            lines.append(
                f"| {label} | {observed_sessions.get(label, '—')} | "
                f"{event_total(activity, f'{channel}_link_impression')} | "
                f"{event_total(activity, f'{channel}_outbound_click')} |"
            )
        if referral_limited:
            lines.append("\n発信経由のセッションには、しきい値や集計上限で取得されない行があります。")
        lines.append("")

    overall, generative = (data.get(label, SearchReport({}, False)).rows for label in (SEARCH, SEARCH_AI))
    for label in (SEARCH, SEARCH_AI):
        if label in data and data[label].limited:
            lines.extend([f"{label}は取得上限に達したため、表示・クリックの全行がそろっていない可能性があります。", ""])
    paths = sorted(activity.keys() | overall.keys() | generative.keys())
    if paths:
        columns = ("ページ", *PAGE_EVENT_LABELS.values(), "検索全体の表示／クリック", "生成AIの表示／クリック")
        lines.extend(["| " + " | ".join(columns) + " |", "|---" + "|---:" * (len(columns) - 1) + "|"])
        for path in paths:
            events = activity.get(path, {})
            fields = [str(events.get(event, "—")) for event in PAGE_EVENTS]
            searches = ["／".join(str(i) for i in result[path]) if path in result else "—" for result in (overall, generative)]
            lines.append("| " + " | ".join([safe_cell(path), *fields, *searches]) + " |")
        lines.append("")
    else:
        lines.extend(["ページ別の取得行はありません。", ""])
    if errors:
        lines.extend(f"- {error}" for error in errors)
        lines.append("")
    return "\n".join(lines)


def review_candidates(current, previous):
    lines = ["## 次の改善で確認するページ", ""]
    comparable = False
    for label in (SEARCH, SEARCH_AI):
        if label not in current or label not in previous:
            continue
        if current[label].limited or previous[label].limited:
            lines.append(f"- {label}は取得上限に達した期間があるため、変化の比較を省略します。")
            continue
        now, before = current[label].rows, previous[label].rows
        changes = [(now[path][0] - before[path][0], path) for path in now.keys() & before.keys()]
        comparable = comparable or bool(changes)
        changed = sorted((item for item in changes if item[0]), key=lambda item: (-abs(item[0]), item[1]))
        for delta, path in changed[:2]:
            lines.append(f"- {label}で表示回数が {delta:+,} 回変化した `{safe_cell(path)}` の見出しと本文を確認する。")
        for path in sorted(now.keys() ^ before.keys()):
            period = "今回" if path in now else "比較期間"
            lines.append(f"- {label}で{period}のみに取得行がある `{safe_cell(path)}` の掲載状況と取得条件を確認する。")
    if len(lines) == 2:
        lines.append("両期間で取得したページに表示回数の差はありません。" if comparable else "両期間を比較できる検索データがそろっていません。")
    return "\n".join(lines)


def latest_report_week(today):
    available = today - timedelta(days=3)
    sunday = available - timedelta(days=(available.weekday() + 1) % 7)
    return sunday - timedelta(days=6), sunday


def private_output(output):
    output = output.expanduser()
    private_directory(output.parent)
    if output.resolve().is_relative_to(WORKSPACE) or output.is_symlink() or output.is_dir():
        raise ValueError("公開作業ツリーの外に、運営者専用の集計ファイルを指定してください。")
    return output


def private_directory(folder):
    if not folder.is_dir() or folder.resolve().is_relative_to(WORKSPACE):
        raise ValueError("公開作業ツリーの外に、運営者専用の集計フォルダを指定してください。")


def write_report(report, output):
    if not output:
        print(report)
        return
    output = private_output(output)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(report + "\n")
        temporary.replace(output)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ga-property", help="GA4の数値プロパティID")
    parser.add_argument("--search-property", help="Search Consoleのプロパティ識別子")
    parser.add_argument("--origin", required=True, help="対象サイトのHTTPSオリジン")
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--output", type=Path, help="全項目を取得できた場合の非公開保存先。未指定時と取得失敗時は標準出力")
    args = parser.parse_args()
    origin = urlsplit(args.origin)
    if not args.ga_property and not args.search_property:
        parser.error("GA4またはSearch Consoleのプロパティを指定してください。")
    if ((args.ga_property and not re.fullmatch(r"[0-9]+", args.ga_property))
            or origin.scheme != "https" or not origin.hostname
            or args.origin != f"https://{origin.netloc}" or origin.username is not None):
        parser.error("数値のGA4プロパティIDと、末尾スラッシュなしのHTTPSオリジンを指定してください。")
    if (args.start is None) != (args.end is None):
        parser.error("開始日と終了日は両方指定してください。")
    if args.start is None:
        args.start, args.end = latest_report_week(datetime.now(ZoneInfo("America/Los_Angeles")).date())
    if args.start > args.end:
        parser.error("開始日は終了日以前を指定してください。")
    if args.output:
        try:
            args.output = private_output(args.output)
        except (OSError, ValueError) as error:
            parser.error(str(error))
    token = os.environ.get("ANALYTICS_ACCESS_TOKEN")
    if not token:
        parser.error("読み取り権限を持つOAuthアクセストークンを ANALYTICS_ACCESS_TOKEN に設定してください。")

    def fetch(url, data):
        return request_api(url, data, token)

    length = (args.end - args.start).days + 1
    earlier_start = args.start - timedelta(days=length)
    earlier_end = args.start - timedelta(days=1)
    current, current_issues = collect(args, fetch, args.start, args.end)
    previous, previous_issues = collect(args, fetch, earlier_start, earlier_end)
    enabled = "、".join(f"{name} {'設定済み' if configured else '未設定'}" for name, configured in (
        ("GA4", args.ga_property), ("Search Console", args.search_property),
    ))
    report = "\n\n".join([
        "# ホームページ週次レポート\n\n対象 " + args.origin + "（" + enabled + "）",
        report_period("今回", args.start, args.end, current, current_issues),
        report_period("比較期間", earlier_start, earlier_end, previous, previous_issues),
        review_candidates(current, previous),
        "— は取得行がない項目です。検索全体には生成AI面が含まれます。検索の日付は米国太平洋時間です。検索APIは上位の行を返す仕様で全件取得は保証されません。\n"
        "FAQ・出典・相談窓口の識別子別分析にはGA4のカスタムディメンション登録が必要です。登録状態はこのレポートでは未確認です。\n"
        "発信リンクの表示・クリックはサイト内の操作です。媒体内の表示回数はYouTube Studioやnoteの管理画面で確認します。\n"
        "相談窓口のクリックと、相談台帳の受付・有効相談件数は別に記録します。",
    ])
    incomplete = bool(current_issues or previous_issues)
    try:
        write_report(report, None if incomplete else args.output)
    except (OSError, ValueError):
        print("指定した保存先に書き込めませんでした。", file=sys.stderr)
        return 1
    if incomplete:
        print("一部のデータを取得できませんでした。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
