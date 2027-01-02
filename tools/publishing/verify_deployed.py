"""本番URLから取得したHTTP応答を、検査済みの配信ファイルと照合する。"""

import argparse
from http.client import HTTPException
from mimetypes import guess_type
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


BLOCKED_ROBOTS = re.compile(r"\b(?:noindex|none|nosnippet|noarchive|nocache)\b|\bmax-snippet\s*:\s*0\b", re.IGNORECASE)
# Cloudflare Web Analyticsはプロキシ経由のHTMLに計測タグを自動挿入する。
# 標準の計測タグ1個の追加を許容し、その他の本文・属性・スクリプトはバイト一致を要求する。
CLOUDFLARE_BEACON = re.compile(
    rb'<script type="module" src="https://static\.cloudflareinsights\.com/beacon\.min\.js/[a-zA-Z0-9]+" '
    rb'integrity="sha512-[A-Za-z0-9+/]{86}==" '
    rb'''data-cf-beacon='\{"version":"[0-9.]+","token":"[a-f0-9]{32}","r":\d+,"spa":\d+\}' '''
    rb'crossorigin="anonymous"></script>\n'
)
MAX_BEACON_BYTES = 2048


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def matches_cloudflare_beacon(body, expected):
    prefix, closing, suffix = expected.rpartition(b"</body>")
    if not closing or b"static.cloudflareinsights.com/beacon.min.js" in expected:
        return False
    tail = closing + suffix
    if not body.startswith(prefix) or not body.endswith(tail):
        return False
    return CLOUDFLARE_BEACON.fullmatch(body[len(prefix):-len(tail)]) is not None


def robots_blocked(origin, values):
    """配信元のpages.devだけは、正規ドメインとの重複掲載を防ぐnoindexを許す。"""
    alias = (urlsplit(origin).hostname or "").endswith(".pages.dev")
    return any(BLOCKED_ROBOTS.search(re.sub(r"\bnoindex\b", "", value, flags=re.IGNORECASE) if alias else value)
               for value in values)


def verify_response(origin, route, expected, *, content_types, content_signal=None):
    html = "text/html" in content_types
    limit = len(expected) + (MAX_BEACON_BYTES if html else 0)
    body, content_type, robots = read_response(origin + route, limit, content_signal=content_signal)
    if content_type not in content_types:
        raise ValueError(f"{route} Content-Typeが配信ファイルの形式と一致しません。")
    if (html or route == "/sitemap.xml") and robots_blocked(origin, robots):
        raise ValueError(f"{route} X-Robots-Tagに検索掲載・スニペットを抑止する指定があります。")
    if body != expected and not (html and matches_cloudflare_beacon(body, expected)):
        raise ValueError(f"{route} 本番の応答が今回の検査済みファイルと一致していません。")
    detail = "（Cloudflare自動計測タグを確認）" if body != expected else ""
    print(f"{route} HTTP 200・配信内容一致{detail}", flush=True)


def verify_not_found(origin, expected):
    """存在しないURLが、トップページではなくHTTP 404と案内ページを返すことを確かめる。"""
    route = "/release-check-missing-page/"
    request = Request(origin + route, headers={"Accept-Encoding": "identity", "User-Agent": "senpai-lab-health-check/1.0"})
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            raise ValueError(f"{route} 存在しないURLがHTTP {response.status} を返しています。")
    except HTTPError as error:
        with error:
            body = error.read(len(expected) + MAX_BEACON_BYTES + 1)
        if error.code != 404 or (body != expected and not matches_cloudflare_beacon(body, expected)):
            raise ValueError(f"{route} 存在しないURLがHTTP 404と案内ページを返していません（HTTP {error.code}）。") from error
    except (URLError, HTTPException, OSError) as error:
        raise ValueError(f"{route} HTTP応答を確認できません（{type(error).__name__}）。") from error
    print(f"{route} HTTP 404・案内ページ一致", flush=True)


def read_response(url, limit, *, content_signal=None, user_agent="senpai-lab-health-check/1.0"):
    """直接応答の検査と読み取り上限を配信後照合・定期監視で共有する。"""
    route = urlsplit(url).path
    request = Request(url, headers={"Accept-Encoding": "identity", "User-Agent": user_agent})
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            if response.status != 200 or response.geturl() != url:
                raise ValueError(f"{route} 本番URLの直接応答がHTTP 200になっていません。")
            body = response.read(limit + 1)
            if len(body) > limit:
                raise ValueError(f"{route} 応答が確認可能な容量を超えています。")
            length = response.headers.get("Content-Length")
            if length is not None and (not str(length).isdigit() or len(body) != int(length)):
                raise ValueError(f"{route} HTTP応答の長さが一致しません。")
            if not response.headers.get("Content-Type"):
                raise ValueError(f"{route} HTTP応答にContent-Typeがありません。")
            if content_signal is not None:
                actual = {value.strip().lower() for header in response.headers.get_all("Content-Signal", []) for value in header.split(",")}
                expected = {value.strip().lower() for value in content_signal.split(",")}
                if actual != expected:
                    raise ValueError(f"{route} Content-Signalが検査済みの公開設定と一致しません。")
            return body, response.headers.get_content_type(), response.headers.get_all("X-Robots-Tag", [])
    except HTTPError as error:
        raise ValueError(f"{route} HTTP {error.code} のため直接応答を確認できません。") from error
    except (URLError, HTTPException, OSError) as error:
        raise ValueError(f"{route} HTTP応答を確認できません（{type(error).__name__}）。") from error


def asset_content_types(path):
    mime, _ = guess_type(path)
    if Path(path).name == "rss.xml":
        return {"application/rss+xml"}
    if Path(path).suffix.lower() in {".js", ".mjs"}:
        return {"text/javascript", "application/javascript"}
    if Path(path).suffix.lower() == ".ico":
        return {"image/vnd.microsoft.icon", "image/x-icon"}
    return {mime} if mime else set()


def verify(dist, origin):
    pages = sorted(dist.rglob("index.html"))
    if not pages or not (dist / "index.html").is_file():
        raise ValueError("検査済みの配信ファイルがありません。")
    content_types = {"robots.txt": {"text/plain"}, "sitemap.xml": {"application/xml", "text/xml"}, "index.html": {"text/html"}}
    headers_file = dist / "_headers"
    # Pagesの設定ファイルはHTTP資産ではない。適用された公開レスポンスで設定値を確認する。
    content_signal = None
    if headers_file.is_file():
        signal = re.search(r"^\s*Content-Signal:\s*([^\r\n]+)$", headers_file.read_text(encoding="utf-8"), re.MULTILINE | re.IGNORECASE)
        if signal:
            content_signal = signal.group(1)
    for file in [dist / "robots.txt", dist / "sitemap.xml", *pages]:
        route = "/" + file.relative_to(dist).as_posix().removesuffix("index.html")
        verify_response(origin, route, file.read_bytes(), content_types=content_types[file.name],
                        content_signal=content_signal if file.name == "index.html" else None)

    if (dist / "build-info.json").is_file():
        verify_response(origin, "/build-info.json", (dist / "build-info.json").read_bytes(), content_types={"application/json"})
    if (dist / "release-check.txt").is_file():
        verify_response(origin, "/release-check.txt", (dist / "release-check.txt").read_bytes(), content_types={"text/plain"})

    # Pagesは/404.htmlを/404へ転送するため、資産としてではなく未知のURLの応答で確かめる。
    if (dist / "404.html").is_file():
        verify_not_found(origin, (dist / "404.html").read_bytes())

    verified = set(pages) | {dist / name for name in ("robots.txt", "sitemap.xml", "build-info.json", "release-check.txt", "_headers", "404.html")}
    assets = sorted(file for file in dist.rglob("*") if file.is_file() and file not in verified)
    for file in assets:
        route = "/" + quote(file.relative_to(dist).as_posix())
        allowed = asset_content_types(file.name)
        if not allowed:
            raise ValueError(f"{route} 配信ファイルの形式を判別できません。")
        verify_response(origin, route, file.read_bytes(), content_types=allowed)
    print(f"本番の{len(pages)}ページ・robots.txt・サイトマップ・資産{len(assets)}件の反映を確認しました。")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dist", required=True, type=Path)
    cli.add_argument("--origin", required=True)
    args = cli.parse_args()
    parsed = urlsplit(args.origin)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or args.origin != f"https://{parsed.netloc}":
        cli.error("本番オリジンは末尾スラッシュなしのHTTPS URLを指定してください。")
    try:
        verify(args.dist, args.origin)
    except (URLError, HTTPException, OSError, ValueError) as error:
        print(f"本番URLの確認に失敗しました。{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
