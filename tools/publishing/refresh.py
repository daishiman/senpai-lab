"""公式の公開フィードから取得元と投稿の見出し・投稿日・リンクを保存する。"""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree
import json
import os
import re
import sys
from time import sleep
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'aio'))
from public_language import PERSONAL_REVENUE_GOAL, has_personal_revenue_goal

SNAPSHOT = Path(__file__).resolve().parents[2] / "site" / "src" / "data" / "publishing.json"
SITE_CONFIG = SNAPSHOT.with_name("site.json")
VIDEO_THUMBNAILS = SNAPSHOT.parent.parent / "assets" / "youtube"
NOTE_THUMBNAILS = SNAPSHOT.parent.parent / "assets" / "note"
ATOM = "{http://www.w3.org/2005/Atom}"
YOUTUBE = "{http://www.youtube.com/xml/schemas/2015}"
MEDIA = "{http://search.yahoo.com/mrss/}"
NOTE_THUMBNAIL_URL = re.compile(r"https://assets\.st-note\.com/[^\s]+")
LIMIT = 1_048_576
VISIBLE_POSTS = 10
THUMBNAIL_LIMIT = 150_000
PROFILE_URLS = {
    "youtube": r"https://www\.youtube\.com/channel/UC[a-zA-Z0-9_-]{22}",
    "note": r"https://note\.com/[a-zA-Z0-9_-]+",
}
POST_URLS = {
    "youtube": r"https://www\.youtube\.com/watch\?v=[a-zA-Z0-9_-]{11}",
    "note": r"https://note\.com/[a-zA-Z0-9_-]+/n/[a-zA-Z0-9_-]+",
}
# 一時的な障害のときに待つ秒数。続く障害では、本番に掲載中の一覧を引き継ぐ。
RETRY_WAITS = (2, 5, 10)
FEED_ERRORS = (URLError, HTTPException, TimeoutError, ElementTree.ParseError, ValueError)


def read_feed(url: str) -> ElementTree.Element:
    request = Request(url, headers={"Accept": "application/atom+xml, application/rss+xml, text/xml"})
    with urlopen(request, timeout=8) as response:
        final_url = urlsplit(response.geturl())
        if final_url.scheme != "https" or final_url.hostname != urlsplit(url).hostname:
            raise ValueError("公式フィードの配信元が変わっています")
        body = response.read(LIMIT + 1)
    if len(body) > LIMIT:
        raise ValueError("フィードの応答が想定より大きくなっています")
    return ElementTree.fromstring(body)


def post(title: str, published: datetime, url: str) -> dict[str, str]:
    if not title.strip() or published.utcoffset() is None:
        raise ValueError("見出しまたは投稿日を確認できません")
    return {
        "title": title.strip(),
        "publishedAt": published.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "url": url,
    }


def public_posts(posts: list[dict[str, str]]) -> list[dict[str, str]]:
    """公式フィードの取得結果は保全し、サイトで許可された見出しだけを掲載する。"""
    return [item for item in posts if not has_personal_revenue_goal(item["title"])][:VISIBLE_POSTS]


def youtube_posts(feed: ElementTree.Element, channel_url: str) -> list[dict[str, str]]:
    channel = feed.find(f"{ATOM}link[@rel='alternate']")
    if channel is None or channel.get("href") != channel_url:
        raise ValueError("YouTubeのチャンネルIDが一致しません")
    channel_id = channel_url.rsplit("/", 1)[-1]
    posts = []
    for entry in feed.findall(f"{ATOM}entry"):
        video_id = entry.findtext(f"{YOUTUBE}videoId", "")
        if entry.findtext(f"{YOUTUBE}channelId") != channel_id or not re.fullmatch(r"[\w-]{11}", video_id, re.ASCII):
            raise ValueError("YouTubeの動画IDまたは投稿者を確認できません")
        posts.append(post(
            entry.findtext(f"{ATOM}title", ""),
            datetime.fromisoformat(entry.findtext(f"{ATOM}published", "")),
            f"https://www.youtube.com/watch?v={video_id}",
        ))
    return posts


def publication_profiles() -> dict[str, str]:
    config = json.loads(SITE_CONFIG.read_text(encoding="utf-8"))
    profiles = config["profile"]["profiles"]
    urls = {}
    for key, pattern in PROFILE_URLS.items():
        matches = [profile.get("url") for profile in profiles if profile.get("id") == key]
        if len(matches) != 1 or not isinstance(matches[0], str) or not re.fullmatch(pattern, matches[0]):
            raise ValueError(f"サイト設定の発信元URLを確認してください（{key}）")
        urls[key] = matches[0]
    return urls


def note_posts(feed: ElementTree.Element, profile_url: str) -> list[dict[str, str]]:
    if feed.findtext("channel/link") != profile_url:
        raise ValueError("noteのクリエイターページが一致しません")
    profile = urlsplit(profile_url)
    article_path = re.compile(rf"{re.escape(profile.path)}/n/[a-zA-Z0-9_-]+")
    posts = []
    for entry in feed.findall("channel/item"):
        url = urlsplit(entry.findtext("link", ""))
        if (url.scheme, url.netloc) != (profile.scheme, profile.netloc) or not article_path.fullmatch(url.path):
            raise ValueError("noteの公開記事URLを確認できません")
        article = post(
            entry.findtext("title", ""),
            parsedate_to_datetime(entry.findtext("pubDate", "")),
            url._replace(query="", fragment="").geturl(),
        )
        thumbnail = entry.find(f"{MEDIA}thumbnail")
        if thumbnail is not None:
            thumbnail_url = (thumbnail.get("url") or thumbnail.text or "").strip()
            if NOTE_THUMBNAIL_URL.fullmatch(thumbnail_url):
                article["thumbnailUrl"] = thumbnail_url
        posts.append(article)
    return posts


def fetch_posts(key: str, profile_url: str) -> list[dict[str, str]]:
    if key == "youtube":
        channel_id = profile_url.rsplit("/", 1)[-1]
        feed = read_feed(f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}")
        posts = youtube_posts(feed, profile_url)
    elif key == "note":
        posts = note_posts(read_feed(f"{profile_url}/rss"), profile_url)
    else:
        raise ValueError(f"未対応の発信媒体です（{key}）")
    if not posts:
        raise ValueError("公開投稿が見つかりません")
    distinct = {item["url"]: item for item in posts}
    return sorted(distinct.values(), key=lambda item: item["publishedAt"], reverse=True)


def collect_posts(profiles: dict[str, str], *, transient_failures: set[str] | None = None) -> tuple[dict[str, list[dict[str, str]]], list[str]]:
    """照合と表示更新に共用する、その回の検証済み公開フィード。"""
    published = {}
    failed = []
    for key, profile_url in profiles.items():
        for wait in (*RETRY_WAITS, None):
            try:
                published[key] = fetch_posts(key, profile_url)
            except FEED_ERRORS as error:
                transient = isinstance(error, (URLError, HTTPException, TimeoutError))
                if isinstance(error, HTTPError):
                    transient = error.code == 429 or 500 <= error.code < 600
                if transient and wait is not None:
                    print(f"{key}: {error}。{wait}秒後に再試行します。", file=sys.stderr, flush=True)
                    sleep(wait)
                    continue
                print(f"{key}: {error}。前回確認した投稿を保持します。", file=sys.stderr, flush=True)
                failed.append(key)
                if transient and transient_failures is not None:
                    transient_failures.add(key)
            else:
                print(f"{key}: 公式フィードから{len(published[key])}件を取得しました。", flush=True)
            break
    return published, failed


def live_post(key: str, item: dict) -> dict[str, str]:
    """本番の公開一覧の1件を、フィードと同じ形式の検査に通す。"""
    if not re.fullmatch(POST_URLS[key], item["url"]):
        raise ValueError("掲載中の投稿URLを確認できません")
    checked = post(item["title"], datetime.fromisoformat(item["publishedAt"]), item["url"])
    if key == "note" and NOTE_THUMBNAIL_URL.fullmatch(item.get("thumbnailUrl", "")):
        checked["thumbnailUrl"] = item["thumbnailUrl"]
    return checked


def live_posts(origin: str, profiles: dict[str, str], failed: list[str], previous: dict) -> dict[str, list[dict[str, str]]] | None:
    """一時障害の媒体に使う投稿。本番に掲載中の一覧と保存済みの一覧のうち、新しい投稿を含む方を返す。本番を確かめられなければNone。"""
    try:
        parsed = urlsplit(origin)
        if parsed.scheme != "https" or not parsed.hostname or origin != f"https://{parsed.netloc}" or parsed.username is not None:
            return None
        url = f"{origin}/publishing-snapshot.json"
        request = Request(url, headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0 (compatible; SenpAI-Lab-Publishing/1.0)",
                                        "Cache-Control": "no-cache"})
        with urlopen(request, timeout=8) as response:
            if response.geturl() != url:
                return None
            body = response.read(LIMIT + 1)
        if len(body) > LIMIT:
            return None
        current = json.loads(body)
        result = {}
        for key in failed:
            if not current["sources"][key] == previous["sources"][key] == profiles[key]:
                return None
            live = [live_post(key, item) for item in current[key]]
            newest = [max(datetime.fromisoformat(item["publishedAt"]) for item in posts) for posts in (live, previous[key])]
            result[key] = live if newest[0] >= newest[1] else previous[key]
        return result
    except (*FEED_ERRORS, OSError, KeyError, TypeError, AttributeError):
        return None


def cache_jpeg_thumbnail(url: str, target: Path) -> None:
    if target.is_file():
        return
    request = Request(url, headers={"Accept": "image/jpeg"})
    with urlopen(request, timeout=4) as response:
        final_url = urlsplit(response.geturl())
        if (final_url.scheme, final_url.hostname) != ("https", urlsplit(url).hostname) or response.headers.get_content_type() != "image/jpeg":
            raise ValueError("サムネイルの取得元または形式が一致しません")
        body = response.read(THUMBNAIL_LIMIT + 1)
    if len(body) > THUMBNAIL_LIMIT or not body.startswith(b"\xff\xd8") or not body.endswith(b"\xff\xd9"):
        raise ValueError("JPEG画像の形式または容量を確認してください")
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(body)
            file.close()
            temporary.chmod(0o644)
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)


def video_thumbnail(address: str) -> Path | None:
    """公開動画のサムネイルを保存する場所。動画のURLでなければ None。"""
    url = urlsplit(address)
    video_id = parse_qs(url.query).get("v", [""])[0]
    if (url.scheme, url.hostname, url.path) != ("https", "www.youtube.com", "/watch") or not re.fullmatch(r"[\w-]{11}", video_id, re.ASCII):
        return None
    return VIDEO_THUMBNAILS / f"{video_id}.jpg"


def cache_video_thumbnails(posts: list[dict[str, str]]) -> None:
    """公開動画の公式サムネイルを保存する。取得できない場合も動画リンクは表示できる。"""
    for post in posts:
        target = video_thumbnail(post["url"])
        if target is None:
            continue
        video_id = target.stem
        try:
            cache_jpeg_thumbnail(f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg", target)
        except (URLError, HTTPException, TimeoutError, OSError, ValueError) as error:
            print(f"YouTubeサムネイル {video_id}: {error}。動画リンクを表示します。", file=sys.stderr, flush=True)


def cache_reference_video_thumbnails() -> None:
    """公開済みの資料・読みものから参照される動画も、公式の画像を取得する。"""
    video_urls = set()
    for source in (SNAPSHOT.with_name("evidence.ts"), SNAPSHOT.with_name("weekly-readings.json")):
        if source.is_file():
            video_urls.update(re.findall(r"https://www\.youtube\.com/watch\?v=[a-zA-Z0-9_-]{11}(?![a-zA-Z0-9_-])", source.read_text(encoding="utf-8")))
    if video_urls:
        cache_video_thumbnails([{"url": url} for url in sorted(video_urls)])


def cache_note_thumbnails(posts: list[dict[str, str]]) -> None:
    """noteの公式フィードに掲載された記事サムネイルを保存する。"""
    for post in posts:
        article = re.fullmatch(r"https://note\.com/[a-zA-Z0-9_-]+/n/([a-zA-Z0-9_-]+)", post["url"])
        thumbnail_url = post.get("thumbnailUrl", "")
        if not article or not NOTE_THUMBNAIL_URL.fullmatch(thumbnail_url):
            continue
        article_id = article.group(1)
        try:
            url = urlsplit(thumbnail_url)._replace(query="width=480&format=jpeg&quality=80", fragment="").geturl()
            cache_jpeg_thumbnail(url, NOTE_THUMBNAILS / f"{article_id}.jpg")
        except (URLError, HTTPException, TimeoutError, OSError, ValueError) as error:
            print(f"noteサムネイル {article_id}: {error}。記事リンクを表示します。", file=sys.stderr, flush=True)


def save_snapshot(profiles: dict[str, str], published: dict[str, list[dict[str, str]]], *,
                  expected_previous: dict | None = None) -> None:
    if publication_profiles() != profiles:
        raise ValueError("発信元の設定が取得中に変更されました。再取得してください。")
    previous = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    if expected_previous is not None and expected_previous != previous:
        raise ValueError("公開一覧の照合後に保存済みのデータが変わりました。再取得してください。")
    updated = previous.copy()
    previous_sources = previous.get("sources", {})
    sources = previous_sources.copy()
    for key in profiles:
        if key not in published and isinstance(previous.get(key), list):
            updated[key] = public_posts(previous[key])
    for key, posts in published.items():
        updated[key] = public_posts(posts)
        sources[key] = profiles[key]
        updated["sources"] = sources
        changed = updated[key] != previous[key] or sources[key] != previous_sources.get(key)
        print(f"{key}: {'表示を更新します' if changed else '変更なし'}", flush=True)
    if "youtube" in published:
        cache_video_thumbnails(updated["youtube"])
    if "note" in published:
        cache_note_thumbnails(updated["note"])
    if publication_profiles() != profiles:
        raise ValueError("発信元の設定が取得中に変更されました。再取得してください。")
    if json.loads(SNAPSHOT.read_text(encoding="utf-8")) != previous:
        raise ValueError("保存済みの発信一覧が更新中に変更されました。再取得してください。")
    if updated == previous:
        return
    with NamedTemporaryFile(
        dir=SNAPSHOT.parent, mode="w", encoding="utf-8", delete=False,
    ) as file:
        temporary = Path(file.name)
        try:
            file.write(json.dumps(updated, ensure_ascii=False, indent=2) + "\n")
            file.close()
            temporary.chmod(0o644)
            temporary.replace(SNAPSHOT)
        finally:
            temporary.unlink(missing_ok=True)


def main() -> int:
    try:
        profiles = publication_profiles()
        transient_failures: set[str] = set()
        published, failed = collect_posts(profiles, transient_failures=transient_failures)
        origin = os.environ.get("SENPAI_SITE_ORIGIN")
        expected_previous = None
        if failed and origin:
            expected_previous = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
            live = live_posts(origin, profiles, failed, expected_previous) if set(failed) == transient_failures else None
            if live is None:
                print("公開済みの新着を古い版で上書きしないよう、再配信を止めました。", file=sys.stderr)
                return 1
            published |= live
            print("一時障害の媒体は、本番に掲載中の投稿を引き継いで配信を続けます。", flush=True)
        save_snapshot(profiles, published, expected_previous=expected_previous)
        cache_reference_video_thumbnails()
    except (*FEED_ERRORS, OSError, KeyError, TypeError) as error:
        print(f"発信欄の更新に失敗しました。{error}", file=sys.stderr)
        return 1
    if failed:
        print(f"発信欄の取得に失敗した媒体: {', '.join(failed)}。保存済みのデータを維持します。", file=sys.stderr)
    else:
        print("発信欄の更新確認が完了しました。", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
