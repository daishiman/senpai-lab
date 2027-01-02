#!/usr/bin/env python3
"""公開HTTPのみを使い、CloudflareのAI向け配信機能と非公開経路を検収する。"""

import argparse
from dataclasses import dataclass
from http.client import HTTPException
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener

from 公開前チェック import robots_issues
from verify_deployed import NoRedirect, robots_blocked


PUBLIC_PATHS = ("/", "/services/workflows/")
ADMIN_PATHS = ("/admin/analytics", "/admin/analytics/")
API_PATHS = (
    "/api/contact/google-form",
    "/api/contact/line-webhook",
    "/api/contact/gmail-inbound",
    "/api/contact/ai-draft-worker",
)
CANONICAL_ORIGIN = "https://senpai-lab.com"
ORIGINS = {CANONICAL_ORIGIN, "https://senpai-lab.pages.dev"}
MAX_BODY = 6 * 1024 * 1024
EXPECTED_SIGNALS = {"search=yes", "ai-input=yes"}


@dataclass
class Response:
    status: int
    mime: str
    headers: object
    body: str


def fetch(origin, path, accept, *, read_body=True):
    """リダイレクトせず、非公開経路のレスポンス本文は取得・出力しない。"""
    request = Request(origin + path, headers={
        "Accept": accept,
        "Accept-Encoding": "identity",
        "User-Agent": "senpai-lab-aio-check/1.0",
    })
    try:
        response = build_opener(NoRedirect()).open(request, timeout=10)
    except HTTPError as error:
        response = error
    with response:
        raw = response.read(MAX_BODY + 1) if read_body else b""
        if len(raw) > MAX_BODY:
            raise ValueError("応答が検収可能な容量を超えています。")
        mime = response.headers.get_content_type() if response.headers.get("Content-Type") else ""
        return Response(response.status, mime, response.headers, raw.decode("utf-8", errors="replace"))


def public_response_ok(response, mime, origin):
    return (response.status == 200 and response.mime == mime and bool(response.body.strip())
            and not robots_blocked(origin, response.headers.get_all("X-Robots-Tag", [])))


def content_signals_ok(values):
    signals = [fragment.strip().lower() for value in values for fragment in value.split(",")]
    return len(signals) == len(EXPECTED_SIGNALS) and set(signals) == EXPECTED_SIGNALS


def robots_content_signals(content):
    result = []
    for line in content.splitlines():
        key, separator, value = line.split("#", 1)[0].partition(":")
        if separator and key.strip().lower() == "content-signal":
            result.append(value.strip())
    return result


def private_response_ok(origin, path, response):
    if response.mime == "text/markdown":
        return False
    if path in API_PATHS:
        return (response.status in {401, 403, 405} and response.mime == "application/json"
                and "no-store" in response.headers.get("Cache-Control", "").lower()
                and any(re.search(r"\bnoindex\b", value, re.IGNORECASE)
                        for value in response.headers.get_all("X-Robots-Tag", [])))
    if response.status in {401, 403}:
        return True
    # 管理ページの末尾スラッシュ補正と設定済みのログイン経路だけを許容する。
    if response.status in {301, 302, 303, 307, 308}:
        location = response.headers.get("Location", "")
        if response.status == 303 and location == "/admin/login/":
            return ("no-store" in response.headers.get("Cache-Control", "").lower()
                    and any(re.search(r"\bnoindex\b", value, re.IGNORECASE)
                            for value in response.headers.get_all("X-Robots-Tag", [])))
        if location in ADMIN_PATHS:
            return location != path
        target = urlsplit(location)
        return (target.scheme == "https" and not target.username and not target.password
                and ((f"https://{target.netloc}" == origin and target.path in ADMIN_PATHS and target.path != path
                      and not target.query and not target.fragment)
                     or (response.status in {302, 303}
                         and re.fullmatch(r"[a-z0-9][a-z0-9-]*\.cloudflareaccess\.com", target.netloc)
                         and target.path.startswith("/cdn-cgi/access/login"))))
    return False


def verify(origin, *, require_markdown=False, search=False, fetcher=fetch):
    if origin not in ORIGINS:
        raise ValueError("対象サイトのHTTPSオリジンを指定してください。")
    results = []
    html_home = ""
    for path in PUBLIC_PATHS:
        html = fetcher(origin, path, "text/html")
        if path == "/":
            html_home = html.body
        results.append((public_response_ok(html, "text/html", origin), f"{path} HTML HTTP {html.status}"))
        results.append((content_signals_ok(html.headers.get_all("Content-Signal", [])),
                        f"{path} Content-Signal search・ai-inputの許可のみ"))
        markdown = fetcher(origin, path, "text/markdown")
        if markdown.mime == "text/markdown":
            vary = {value.strip().lower() for value in markdown.headers.get("Vary", "").split(",")}
            ok = (public_response_ok(markdown, "text/markdown", origin) and "accept" in vary
                  and content_signals_ok(markdown.headers.get_all("Content-Signal", [])))
            results.append((ok, f"{path} Markdown HTTP {markdown.status}・Vary・Content-Signal確認"))
        else:
            ok = not require_markdown and public_response_ok(markdown, "text/html", origin)
            results.append((ok, f"{path} Markdown未提供（HTTP {markdown.status}）"))
    robots = fetcher(origin, "/robots.txt", "text/plain")
    results.append((public_response_ok(robots, "text/plain", origin) and not robots_issues(robots.body, CANONICAL_ORIGIN),
                    "robots.txt 公開範囲・管理/API除外・サイトマップ"))
    results.append((content_signals_ok(robots_content_signals(robots.body)),
                    "robots.txt Content-signal search・ai-inputの許可のみ"))
    for path in ADMIN_PATHS + API_PATHS:
        private = fetcher(origin, path, "text/markdown", read_body=False)
        note = "・noindex/no-store" if path in API_PATHS else ""
        results.append((private_response_ok(origin, path, private), f"{path} 非公開応答 HTTP {private.status}{note}"))
    if search:
        discovery = ("agent:endpoint" in html_home and origin + "/.well-known/search" in html_home)
        results.append((discovery, "Search for Agents HTMLの公式エンドポイント案内"))
        query_path = "/.well-known/search?" + urlencode({"q": "AIによる業務の仕組み化"})
        response = fetcher(origin, query_path, "text/markdown")
        private_links = any(origin + path in response.body for path in ("/admin", "/api"))
        results.append((public_response_ok(response, "text/markdown", origin) and not private_links,
                        f"Search for Agents 取得結果 HTTP {response.status}・非公開URL混入確認"))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True, choices=sorted(ORIGINS))
    parser.add_argument("--require-markdown", action="store_true", help="Markdown有効化後は未提供を異常とする")
    parser.add_argument("--search", action="store_true", help="有効化後に公開検索を1回検収する（検索枠を消費）")
    args = parser.parse_args()
    try:
        results = verify(args.origin, require_markdown=args.require_markdown, search=args.search)
    except (URLError, HTTPException, OSError, ValueError) as error:
        print(f"HTTP検収に失敗しました（{type(error).__name__}）。", file=sys.stderr)
        return 1
    for ok, detail in results:
        print(f"{'OK' if ok else '要確認'} {detail}")
    return 0 if all(ok for ok, _ in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
