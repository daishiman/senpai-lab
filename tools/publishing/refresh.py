"""公式の公開フィードから取得元と投稿の見出し・投稿日・リンクを保存する。"""

from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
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

from verify_deployed import read_response

SNAPSHOT = Path(__file__).resolve().parents[2] / "site" / "src" / "data" / "publishing.json"
SITE_CONFIG = SNAPSHOT.with_name("site.json")
VIDEO_THUMBNAILS = SNAPSHOT.parent.parent / "assets" / "youtube"
NOTE_THUMBNAILS = SNAPSHOT.parent.parent / "assets" / "note"
ATOM = "{http://www.w3.org/2005/Atom}"
YOUTUBE = "{http://www.youtube.com/xml/schemas/2015}"
MEDIA = "{http://search.yahoo.com/mrss/}"
NOTE_THUMBNAIL_URL = re.compile(r"https://assets\.st-note\.com/[^\s]+")
LIMIT = 1_048_576
VISIBLE_POSTS = 2
PUBLISHED_ORIGIN = "https://senpai-lab.pages.dev"
PUBLISHED_SNAPSHOT = "/publishing-snapshot.json"
THUMBNAIL_LIMIT = 150_000
PROFILE_URLS = {
    "youtube": r"https://www\.youtube\.com/channel/UC[a-zA-Z0-9_-]{22}",
    "note": r"https://note\.com/[a-zA-Z0-9_-]+",
}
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


def collect_posts(profiles: dict[str, str], *, production: bool = False) -> tuple[dict[str, list[dict[str, str]]], list[str]]:
    """照合と表示更新に共用する、その回の検証済み公開フィード。"""
    published = {}
    failed = []
    for key, profile_url in profiles.items():
        for attempt in range(2):
            try:
                published[key] = fetch_posts(key, profile_url)
            except FEED_ERRORS as error:
                transient = isinstance(error, (URLError, HTTPException, TimeoutError))
                if isinstance(error, HTTPError):
                    transient = error.code == 429 or 500 <= error.code < 600
                if transient and attempt == 0:
                    print(f"{key}: {error}。2秒後に再試行します。", file=sys.stderr, flush=True)
                    sleep(2)
                    continue
                if production and not transient:
                    raise
                print(f"{key}: {error}。公式フィードを取得できませんでした。", file=sys.stderr, flush=True)
                failed.append(key)
            else:
                print(f"{key}: 公式フィードから{len(published[key])}件を取得しました。", flush=True)
            break
    return published, failed


def validated_snapshot_posts(snapshot: dict, key: str, profile_url: str) -> list[dict[str, str]]:
    """公開スナップショットの投稿を公式フィードと同じ形式・発信元で照合する。"""
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("sources"), dict) or snapshot["sources"].get(key) != profile_url:
        raise ValueError(f"{key} の公開済み発信元が一致しません")
    rows = snapshot.get(key)
    if not isinstance(rows, list) or not 1 <= len(rows) <= VISIBLE_POSTS:
        raise ValueError(f"{key} の公開済み投稿件数を確認できません")
    url_pattern = (r"https://www\.youtube\.com/watch\?v=[a-zA-Z0-9_-]{11}" if key == "youtube"
                   else re.escape(profile_url) + r"/n/[a-zA-Z0-9_-]+")
    posts = []
    for item in rows:
        fields = {"title", "publishedAt", "url"}
        allowed = fields | ({"thumbnailUrl"} if key == "note" else set())
        if not isinstance(item, dict) or not fields <= item.keys() <= allowed or not all(isinstance(value, str) for value in item.values()):
            raise ValueError(f"{key} の公開済み投稿形式を確認できません")
        if not re.fullmatch(url_pattern, item["url"]):
            raise ValueError(f"{key} の公開済み投稿URLが一致しません")
        verified = post(item["title"], datetime.fromisoformat(item["publishedAt"]), item["url"])
        if "thumbnailUrl" in item:
            if not NOTE_THUMBNAIL_URL.fullmatch(item["thumbnailUrl"]):
                raise ValueError("noteの公開済みサムネイルの取得元が一致しません")
            verified["thumbnailUrl"] = item["thumbnailUrl"]
        posts.append(verified)
    if len({item["url"] for item in posts}) != len(posts) or posts != sorted(posts, key=lambda item: item["publishedAt"], reverse=True):
        raise ValueError(f"{key} の公開済み投稿の重複または順序を確認してください")
    return posts


class LegacyPublishing(HTMLParser):
    """旧公開版の発信欄だけから、投稿と発信元リンクを読む。"""

    def __init__(self):
        super().__init__()
        self.depth = 0
        self.sections = 0
        self.sources = {key: [] for key in PROFILE_URLS}
        self.posts = {key: [] for key in PROFILE_URLS}
        self.current = None
        self.channel = None
        self.title_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "section":
            if attrs.get("id") == "publishing":
                self.sections += 1
                self.depth = 1
            elif self.depth:
                self.depth += 1
        if not self.depth:
            return
        classes = (attrs.get("class") or "").split()
        if tag == "a" and attrs.get("data-publication-channel") in PROFILE_URLS:
            key = attrs["data-publication-channel"]
            if self.current is not None:
                raise ValueError("旧公開版の発信欄の構造が一致しません")
            if "text-link" in classes:
                self.sources[key].append(attrs.get("href"))
            elif ("video-link" if key == "youtube" else "note-link") in classes:
                self.current = {"url": attrs.get("href"), "title": ""}
                self.channel = key
            else:
                raise ValueError("旧公開版の発信欄の構造が一致しません")
        if self.current is None:
            return
        if tag == "span":
            if self.title_depth:
                self.title_depth += 1
            elif f"{'video' if self.channel == 'youtube' else 'note'}-title" in classes:
                self.title_depth = 1
        if tag == "time":
            if "publishedAt" in self.current:
                raise ValueError("旧公開版の投稿日時が重複しています")
            self.current["publishedAt"] = attrs.get("datetime")

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if tag == "span" and self.title_depth:
            self.title_depth -= 1
        if tag == "a" and self.current is not None:
            self.posts[self.channel].append(self.current)
            self.current = None
            self.channel = None
            self.title_depth = 0
        if tag == "section":
            self.depth -= 1

    def handle_data(self, data):
        if self.current is not None and self.title_depth:
            self.current["title"] += data


def legacy_published_posts(body: bytes, profiles: dict[str, str], failed: list[str]) -> dict[str, list[dict[str, str]]]:
    """新JSON未配置の公開版に限り、既存キャッシュと表示済みの全投稿の一致を要求する。"""
    parser = LegacyPublishing()
    parser.feed(body.decode("utf-8"))
    parser.close()
    if parser.sections != 1 or parser.depth or parser.current is not None:
        raise ValueError("旧公開版の発信欄を確認できません")
    previous = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    retained = {}
    for key in failed:
        profile = profiles[key]
        link = profile + "/videos" if key == "youtube" else profile
        if parser.sources[key] != [link]:
            raise ValueError(f"{key} の旧公開版の発信元が一致しません")
        cached = validated_snapshot_posts(previous, key, profile)
        shown = validated_snapshot_posts({"sources": profiles, key: parser.posts[key]}, key, profile)
        if shown != [{field: item[field] for field in ("title", "publishedAt", "url")} for item in cached]:
            raise ValueError(f"{key} の旧公開版と保存済みの投稿が一致しません")
        retained[key] = cached
    return retained


def published_fallback(profiles: dict[str, str], failed: list[str]) -> dict[str, list[dict[str, str]]]:
    """配信済みPagesの直接応答を照合し、失敗した媒体だけを保持する。"""
    try:
        body, content_type, _ = read_response(PUBLISHED_ORIGIN + PUBLISHED_SNAPSHOT, LIMIT)
    except ValueError as error:
        if not isinstance(error.__cause__, HTTPError) or error.__cause__.code != 404:
            raise
        body, content_type = None, "text/html"
    if content_type == "application/json":
        snapshot = json.loads(body)
        return {key: validated_snapshot_posts(snapshot, key, profiles[key]) for key in failed}
    if content_type != "text/html":
        raise ValueError("公開済みスナップショットの応答形式が一致しません")
    # Pagesは未配置のURLをトップHTMLで返すことがある。別内容なら対応しない。
    homepage, homepage_type, _ = read_response(PUBLISHED_ORIGIN + "/", LIMIT)
    if homepage_type != "text/html" or (body is not None and body != homepage):
        raise ValueError("旧公開版のトップページを確認できません")
    return legacy_published_posts(homepage, profiles, failed)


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


def cache_video_thumbnails(posts: list[dict[str, str]]) -> None:
    """公開動画の公式サムネイルを保存する。取得できない場合も動画リンクは表示できる。"""
    for post in posts:
        url = urlsplit(post["url"])
        video_id = parse_qs(url.query).get("v", [""])[0]
        if (url.scheme, url.hostname, url.path) != ("https", "www.youtube.com", "/watch") or not re.fullmatch(r"[\w-]{11}", video_id, re.ASCII):
            continue
        target = VIDEO_THUMBNAILS / f"{video_id}.jpg"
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


def save_snapshot(profiles: dict[str, str], published: dict[str, list[dict[str, str]]]) -> None:
    if publication_profiles() != profiles:
        raise ValueError("発信元の設定が取得中に変更されました。再取得してください。")
    previous = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    updated = previous.copy()
    previous_sources = previous.get("sources", {})
    sources = previous_sources.copy()
    for key, posts in published.items():
        updated[key] = posts[:VISIBLE_POSTS]
        sources[key] = profiles[key]
        updated["sources"] = sources
        changed = updated[key] != previous[key] or sources[key] != previous_sources.get(key)
        print(f"{key}: {'表示を更新します' if changed else '変更なし'}", flush=True)
    if "youtube" in published:
        cache_video_thumbnails(updated["youtube"])
    if "note" in published:
        cache_note_thumbnails(updated["note"])
    if published:
        if publication_profiles() != profiles:
            raise ValueError("発信元の設定が取得中に変更されました。再取得してください。")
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
        production = bool(os.environ.get("SENPAI_SITE_ORIGIN"))
        published, failed = collect_posts(profiles, production=production)
        if failed and production:
            published.update(published_fallback(profiles, failed))
            print(f"{', '.join(failed)}: 配信済み発信内容を照合して保持します。", flush=True)
        save_snapshot(profiles, published)
        cache_reference_video_thumbnails()
    except (*FEED_ERRORS, OSError, KeyError, TypeError) as error:
        print(f"発信欄の更新に失敗しました。{error}", file=sys.stderr)
        return 1
    if failed and not production:
        print(f"発信欄の取得に失敗した媒体: {', '.join(failed)}。保存済みのデータで確認用ビルドを続けられます。", file=sys.stderr)
    else:
        print("発信欄の更新確認が完了しました。", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
