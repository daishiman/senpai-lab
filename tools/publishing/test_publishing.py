from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
import json
import os
import shutil
import subprocess
from email.message import Message
from html import escape
from io import BytesIO
from urllib.error import HTTPError, URLError
from xml.etree import ElementTree

import reconcile
import refresh
from reconcile import render_report
from refresh import note_posts, youtube_posts


class PublishingTest(unittest.TestCase):
    def test_feed_rejects_redirects_and_oversized_payloads(self):
        url = 'https://note.com/example/rss'
        for final, content in (('http://note.com/example/rss', b'<rss/>'),
                               ('https://other.invalid/rss', b'<rss/>'), (url, b'x' * 9)):
            response = BytesIO(content)
            response.geturl = lambda: final
            with patch.object(refresh, 'urlopen', return_value=response), patch.object(refresh, 'LIMIT', 8), self.assertRaises(ValueError):
                refresh.read_feed(url)

    def test_feed_dispatch_and_empty_post_handling(self):
        profile = 'https://note.com/example'
        with patch.object(refresh, 'read_feed', return_value=ElementTree.fromstring('<rss/>')):
            with self.assertRaises(ValueError):
                refresh.fetch_posts('note', profile)
            with self.assertRaises(ValueError):
                refresh.fetch_posts('rss', profile)
        with patch.object(refresh, 'read_feed'), patch.object(refresh, 'youtube_posts', return_value=[]), self.assertRaisesRegex(ValueError, '公開投稿'):
            refresh.fetch_posts('youtube', 'https://www.youtube.com/channel/UC' + 'a' * 22)
        with patch.object(refresh, 'read_feed'), patch.object(refresh, 'note_posts', return_value=[{'url': profile, 'publishedAt': '2026-12-01'}]):
            self.assertEqual(len(refresh.fetch_posts('note', profile)), 1)
        self.assertIsNone(reconcile.post_key('https://youtu.be/invalid'))

    def test_feed_retry_distinguishes_quota_and_permission_failures(self):
        profiles = {'note': 'https://note.com/example'}
        for code, expected in ((403, 1), (429, 2)):
            error = HTTPError(profiles['note'], code, 'fixture', {}, None)
            with patch.object(refresh, 'fetch_posts', side_effect=error) as fetch, patch.object(refresh, 'sleep'):
                self.assertEqual(refresh.collect_posts(profiles), ({}, ['note']))
                self.assertEqual(fetch.call_count, expected)

    def test_video_thumbnail_cache_uses_official_image_and_skips_existing(self):
        video = {"url": "https://www.youtube.com/watch?v=12345678901"}
        image = b"\xff\xd8sample\xff\xd9"
        response = BytesIO(image)
        response.headers = Message()
        response.headers["Content-Type"] = "image/jpeg"
        response.geturl = lambda: "https://i.ytimg.com/vi/12345678901/mqdefault.jpg"
        with TemporaryDirectory() as directory, patch.object(refresh, "VIDEO_THUMBNAILS", Path(directory)), \
                patch.object(refresh, "urlopen", return_value=response) as fetch:
            refresh.cache_video_thumbnails([video, video])
            self.assertEqual((Path(directory) / "12345678901.jpg").read_bytes(), image)
            self.assertEqual(fetch.call_count, 1)

    def test_reference_thumbnails_cover_evidence_and_weekly_readings(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "evidence.ts").write_text("url: 'https://www.youtube.com/watch?v=ABCDEFGHIJK&t=10s'", encoding="utf-8")
            (root / "weekly-readings.json").write_text(json.dumps({"url": "https://www.youtube.com/watch?v=12345678901"}), encoding="utf-8")
            with patch.object(refresh, "SNAPSHOT", root / "publishing.json"), patch.object(refresh, "cache_video_thumbnails") as cache:
                refresh.cache_reference_video_thumbnails()
            cache.assert_called_once_with([
                {"url": "https://www.youtube.com/watch?v=12345678901"},
                {"url": "https://www.youtube.com/watch?v=ABCDEFGHIJK"},
            ])

    def test_thumbnail_failure_keeps_video_available(self):
        with TemporaryDirectory() as directory, patch.object(refresh, "VIDEO_THUMBNAILS", Path(directory)), \
                patch.object(refresh, "urlopen", side_effect=URLError("取得失敗")):
            refresh.cache_video_thumbnails([{"url": "https://www.youtube.com/watch?v=12345678901"}])
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_youtube_checks_channel_and_author(self):
        profile = "https://www.youtube.com/channel/UC" + "a" * 22
        channel_id = profile.rsplit("/", 1)[-1]
        xml = f'''<feed xmlns="http://www.w3.org/2005/Atom"
          xmlns:yt="http://www.youtube.com/xml/schemas/2015">
          <link rel="alternate" href="{profile}"/>
          <entry><yt:videoId>12345678901</yt:videoId><yt:channelId>{channel_id}</yt:channelId>
          <title>公開動画</title><published>2026-12-17T09:05:00Z</published></entry>
        </feed>'''
        feed = ElementTree.fromstring(xml)
        self.assertEqual(youtube_posts(feed, profile)[0]["url"], "https://www.youtube.com/watch?v=12345678901")
        wrong_author = ElementTree.fromstring(xml.replace(f"{channel_id}</yt:channelId>", "other</yt:channelId>"))
        with self.assertRaises(ValueError):
            youtube_posts(wrong_author, profile)

    def test_note_checks_the_article_owner(self):
        profile = "https://note.com/example"
        xml = f'''<rss><channel><link>{profile}</link><item>
          <title>公開記事</title><link>{profile}/n/n123?utm_source=rss</link>
          <pubDate>Thu, 17 Dec 2026 09:05:00 +0000</pubDate></item></channel></rss>'''
        self.assertEqual(note_posts(ElementTree.fromstring(xml), profile)[0]["url"], f"{profile}/n/n123")
        with self.assertRaises(ValueError):
            note_posts(ElementTree.fromstring(xml.replace(f"{profile}/n/", "https://note.com/another/n/")), profile)

    def test_note_uses_official_thumbnail_from_feed(self):
        profile = "https://note.com/example"
        thumbnail = "https://assets.st-note.com/production/uploads/images/123/image.png?width=800"
        xml = f'''<rss xmlns:media="http://search.yahoo.com/mrss/"><channel><link>{profile}</link><item>
          <title>公開記事</title><link>{profile}/n/n123</link>
          <pubDate>Thu, 17 Dec 2026 09:05:00 +0000</pubDate>
          <media:thumbnail>{thumbnail}</media:thumbnail></item></channel></rss>'''
        self.assertEqual(note_posts(ElementTree.fromstring(xml), profile)[0]["thumbnailUrl"], thumbnail)
        for other in ("https://other.invalid/image.png", ""):
            article = note_posts(ElementTree.fromstring(xml.replace(thumbnail, other)), profile)[0]
            self.assertNotIn("thumbnailUrl", article)

    def test_note_thumbnail_cache_saves_matching_article_image(self):
        article = {"url": "https://note.com/example/n/n123", "thumbnailUrl": "https://assets.st-note.com/production/image.png?width=800"}
        image = b"\xff\xd8sample\xff\xd9"
        response = BytesIO(image)
        response.headers = Message()
        response.headers["Content-Type"] = "image/jpeg"
        response.geturl = lambda: "https://assets.st-note.com/production/image.png"
        with TemporaryDirectory() as directory, patch.object(refresh, "NOTE_THUMBNAILS", Path(directory)), \
                patch.object(refresh, "urlopen", return_value=response) as fetch:
            refresh.cache_note_thumbnails([article, article, {"url": article["url"]}])
            self.assertEqual((Path(directory) / "n123.jpg").read_bytes(), image)
            fetch.assert_called_once()
            self.assertIn("width=480&format=jpeg", fetch.call_args.args[0].full_url)

    def test_note_thumbnail_failure_keeps_article_available(self):
        article = {"url": "https://note.com/example/n/n123", "thumbnailUrl": "https://assets.st-note.com/image.png"}
        with TemporaryDirectory() as directory, patch.object(refresh, "NOTE_THUMBNAILS", Path(directory)), \
                patch.object(refresh, "urlopen", side_effect=URLError("取得失敗")):
            refresh.cache_note_thumbnails([article])
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_reconcile_keeps_private_text_out_of_candidates(self):
        with TemporaryDirectory() as directory:
            vault = Path(directory)
            youtube = vault / "05_Project/YouTube"
            note = vault / "05_Project/X"
            youtube.mkdir(parents=True)
            note.mkdir(parents=True)
            (youtube / "Y_2026-12-17_ＡＩの考え方.md").write_text(
                "# ＡＩの考え方\nhttps://youtu.be/12345678901\n本文の非公開メモ", encoding="utf-8",
            )
            (note / "X長文投稿-prompt作成 - 2026-12-17_仕組みづくりの話.md").write_text(
                "長文原稿の非公開メモ", encoding="utf-8",
            )
            rows = {
                "youtube": [{"title": "AIの考え方", "url": "https://www.youtube.com/watch?v=12345678901",
                             "publishedAt": "2026-12-17T09:05:00+00:00"}],
                "note": [{"title": "仕組みづくりの話", "url": "https://note.com/example/n/n123",
                         "publishedAt": "2026-12-17T09:05:00+00:00"}],
            }
            report = render_report(vault, rows, [])
            self.assertIn("題名と公開URLが一致", report)
            self.assertIn("題名が一致・投稿内容と照合", report)
            self.assertNotIn("非公開メモ", report)


class RefreshTest(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.profiles = {"youtube": "https://www.youtube.com/channel/UC" + "a" * 22,
                         "note": "https://note.com/example"}
        self.snapshot = self.root / "publishing.json"
        self.config = self.root / "site.json"
        self.config.write_text(json.dumps({"profile": {"profiles": [
            {"id": key, "url": url} for key, url in self.profiles.items()
        ]}}), encoding="utf-8")
        self.posts = {
            "youtube": [{"title": "新しい動画", "publishedAt": "2026-12-17T09:05:00+00:00",
                         "url": "https://www.youtube.com/watch?v=12345678901"}],
            "note": [{"title": "新しい記事", "publishedAt": "2026-12-17T09:05:00+00:00",
                      "url": "https://note.com/example/n/new"}],
        }
        self.previous = {"sources": self.profiles, **{
            key: [{**posts[0], "title": "前回"}] for key, posts in self.posts.items()
        }}
        self.snapshot.write_text(json.dumps(self.previous), encoding="utf-8")
        self.original = self.snapshot.read_bytes()
        for name, path in (("SNAPSHOT", self.snapshot), ("SITE_CONFIG", self.config)):
            patcher = patch.object(refresh, name, path)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(refresh, "cache_video_thumbnails")
        self.thumbnail_cache = patcher.start()
        self.addCleanup(patcher.stop)

    def test_production_failure_preserves_both_media(self):
        with patch.dict("os.environ", {"SENPAI_SITE_ORIGIN": "https://example.invalid"}), \
                patch.object(refresh, "fetch_posts", side_effect=[self.posts["youtube"], ValueError("出典違い")]) as fetch:
            self.assertEqual(refresh.main(), 1)
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(self.snapshot.read_bytes(), self.original)

    def test_production_transient_failure_uses_latest_deployed_json(self):
        deployed = {**self.previous, "youtube": [{**self.posts["youtube"][0],
            "url": "https://www.youtube.com/watch?v=abcdefghijk", "title": "配信済みの最新動画"}]}
        unavailable = HTTPError(self.profiles["youtube"], 503, "fixture", {}, None)
        with patch.dict("os.environ", {"SENPAI_SITE_ORIGIN": "https://example.invalid"}), \
                patch.object(refresh, "fetch_posts", side_effect=[unavailable, unavailable, self.posts["note"]]), \
                patch.object(refresh, "sleep"), patch.object(refresh, "read_response", return_value=(
                    json.dumps(deployed).encode(), "application/json", [])) as read:
            self.assertEqual(refresh.main(), 0)
        self.assertEqual(json.loads(self.snapshot.read_text()), {**deployed, "note": self.posts["note"]})
        read.assert_called_once_with(refresh.PUBLISHED_ORIGIN + refresh.PUBLISHED_SNAPSHOT, refresh.LIMIT)

    def test_terminal_feed_failure_does_not_use_deployed_cache(self):
        for error in (HTTPError(self.profiles["youtube"], 403, "fixture", {}, None), ValueError("出典違い")):
            with self.subTest(error=error), patch.dict("os.environ", {"SENPAI_SITE_ORIGIN": "https://example.invalid"}), \
                    patch.object(refresh, "fetch_posts", side_effect=error), patch.object(refresh, "read_response") as read:
                self.assertEqual(refresh.main(), 1)
            read.assert_not_called()
            self.assertEqual(self.snapshot.read_bytes(), self.original)

    def legacy_html(self, snapshot=None):
        data = snapshot or self.previous
        parts = ['<section id="other"><a data-publication-channel="youtube" href="invalid">外部</a></section>',
                 '<section id="publishing"><section></section>']
        for key, profile in data["sources"].items():
            label = "video" if key == "youtube" else "note"
            link = profile + "/videos" if key == "youtube" else profile
            for post in data[key]:
                parts.append(f'<a data-publication-channel="{key}" class="{label}-link" href="{escape(post["url"])}">'
                             f'<span class="{label}-title"><span>{escape(post["title"])}</span></span>'
                             f'<time datetime="{escape(post["publishedAt"])}"></time></a>')
            parts.append(f'<a data-publication-channel="{key}" class="text-link" href="{link}">一覧</a>')
        return ("".join(parts) + "</section>").encode()

    def test_initial_deploy_uses_matching_legacy_html_for_failed_media(self):
        html = self.legacy_html()
        unavailable = HTTPError(self.profiles["youtube"], 503, "fixture", {}, None)
        legacy_missing = ValueError("HTTP 404")
        legacy_missing.__cause__ = HTTPError(refresh.PUBLISHED_ORIGIN + refresh.PUBLISHED_SNAPSHOT, 404, "fixture", {}, None)
        for response in (legacy_missing, (html, "text/html", [])):
            self.snapshot.write_bytes(self.original)
            with self.subTest(response=type(response)), patch.dict("os.environ", {"SENPAI_SITE_ORIGIN": "https://example.invalid"}), \
                    patch.object(refresh, "fetch_posts", side_effect=[unavailable, unavailable, self.posts["note"]]), \
                    patch.object(refresh, "sleep"), patch.object(refresh, "read_response", side_effect=[response, (html, "text/html", [])]) as read:
                self.assertEqual(refresh.main(), 0)
            self.assertEqual(json.loads(self.snapshot.read_text()), {**self.previous, "note": self.posts["note"]})
            self.assertEqual(read.call_count, 2)

    def test_deployed_json_rejects_invalid_posts_and_source(self):
        row = self.previous["youtube"][0]
        invalid_rows = [[], [row, row], [dict(row, url="https://example.invalid/watch?v=12345678901")],
                        [dict(row, title=" ")], [dict(row, publishedAt="bad")],
                        [dict(row, publishedAt="2026-12-17T09:05:00")], [dict(row, title=None)],
                        [dict(row, private_body="fixture")], [dict(row, publishedAt="2026-12-17T09:05:00+00:00"),
                            dict(row, publishedAt="2026-12-18T09:05:00+00:00", url="https://www.youtube.com/watch?v=abcdefghijk")]]
        invalid = [{**self.previous, "youtube": rows} for rows in invalid_rows]
        invalid.extend([[], {**self.previous, "sources": {}}, {**self.previous, "sources": {**self.profiles, "youtube": "wrong"}}])
        for value in invalid:
            with self.subTest(snapshot=value), patch.object(refresh, "read_response", return_value=(
                    json.dumps(value).encode(), "application/json", [])), self.assertRaises(ValueError):
                refresh.published_fallback(self.profiles, ["youtube"])
        self.assertEqual(self.snapshot.read_bytes(), self.original)

    def test_deployed_note_rejects_other_author_and_thumbnail_source(self):
        row = self.previous["note"][0]
        for invalid in (dict(row, url="https://note.com/other/n/new"), dict(row, thumbnailUrl="https://other.invalid/image.jpg")):
            with self.subTest(post=invalid), self.assertRaises(ValueError):
                refresh.validated_snapshot_posts({**self.previous, "note": [invalid]}, "note", self.profiles["note"])
        valid = dict(row, thumbnailUrl="https://assets.st-note.com/production/image.jpg")
        self.assertEqual(refresh.validated_snapshot_posts({**self.previous, "note": [valid]}, "note", self.profiles["note"]), [valid])

    def test_invalid_legacy_html_and_unavailable_snapshot_stop_production(self):
        html = self.legacy_html()
        unavailable = HTTPError(self.profiles["youtube"], 503, "fixture", {}, None)
        bad_html = [html.replace(b'id="publishing"', b'id="none"'),
                    html.replace(b'12345678901', b'abcdefghijk'), html.replace(b'2026-12-17T09:05:00', b'2026-12-16T09:05:00'),
                    html.replace(self.profiles['youtube'].encode(), b'https://www.youtube.com/channel/other'),
                    html.replace('前回'.encode(), '別タイトル'.encode()),
                    html.replace(b'<time datetime=', b'<time datetime="duplicate"></time><time datetime='),
                    html.replace(b'class="video-link"', b'class="other"')]
        for body in bad_html:
            with self.subTest(body=body), self.assertRaises(ValueError):
                refresh.legacy_published_posts(body, self.profiles, ["youtube"])
        for responses in ([(html, "text/html", []), (b'other', "text/html", [])],
                          [(b'{}', "text/plain", [])], [(b'{', "application/json", [])],
                          [ValueError("公開先の接続失敗")], [(b'{"sources":{}}', "application/json", [])]):
            with self.subTest(responses=responses), patch.dict("os.environ", {"SENPAI_SITE_ORIGIN": "https://example.invalid"}), \
                    patch.object(refresh, "fetch_posts", side_effect=[unavailable, unavailable, self.posts["note"]]), \
                    patch.object(refresh, "sleep"), patch.object(refresh, "read_response", side_effect=responses):
                self.assertEqual(refresh.main(), 1)
            self.assertEqual(self.snapshot.read_bytes(), self.original)

    def test_preview_preserves_failed_medium(self):
        with patch.dict("os.environ", {"SENPAI_SITE_ORIGIN": ""}), \
                patch.object(refresh, "fetch_posts", side_effect=[ValueError("出典違い"), self.posts["note"]]):
            self.assertEqual(refresh.main(), 0)
        self.assertEqual(json.loads(self.snapshot.read_text()), {**self.previous, "note": self.posts["note"]})

    def test_preview_keeps_snapshot_if_both_fail(self):
        with patch.dict("os.environ", {"SENPAI_SITE_ORIGIN": ""}), \
                patch.object(refresh, "fetch_posts", side_effect=ValueError("出典違い")):
            self.assertEqual(refresh.main(), 0)
        self.assertEqual(self.snapshot.read_bytes(), self.original)

    def test_transient_failure_retries_once(self):
        with patch.object(refresh, "fetch_posts", side_effect=[URLError("一時障害"), self.posts["youtube"], self.posts["note"]]) as fetch, \
                patch.object(refresh, "sleep") as wait:
            published, failed = refresh.collect_posts(self.profiles)
        self.assertEqual(published, self.posts)
        self.assertEqual(failed, [])
        self.assertEqual(fetch.call_count, 3)
        wait.assert_called_once_with(2)

    def test_profile_change_prevents_saving_the_fetched_posts(self):
        changed = {**self.profiles, "note": "https://note.com/different"}
        with patch.object(refresh, "publication_profiles", return_value=changed):
            with self.assertRaises(ValueError):
                refresh.save_snapshot(self.profiles, self.posts)
        self.assertEqual(self.snapshot.read_bytes(), self.original)

    def test_local_reconciliation_reuses_fetched_posts(self):
        vault = self.root / "vault"
        for directory in reconcile.NOTE_DIRS.values():
            (vault / directory).mkdir(parents=True)
        (vault / reconcile.NOTE_DIRS["youtube"] / "新しい動画.md").write_text("非公開の本文", encoding="utf-8")
        report = vault / "report.md"
        arguments = ["reconcile.py", "--vault", str(vault), "--output", str(report), "--refresh-preview"]
        with patch("sys.argv", arguments), patch.object(refresh, "fetch_posts", side_effect=list(self.posts.values())) as fetch:
            self.assertEqual(reconcile.main(), 0)
        self.assertEqual(fetch.call_count, 2)
        self.assertIn("新しい動画", report.read_text())
        self.assertEqual(json.loads(self.snapshot.read_text()), {"sources": self.profiles, **self.posts})
        self.thumbnail_cache.assert_called_once_with(self.posts["youtube"])
        snapshot_before = self.snapshot.read_bytes()
        report_before = report.read_bytes()
        with patch("sys.argv", arguments), patch.object(refresh, "fetch_posts", side_effect=[self.posts["youtube"], ValueError("出典違い")]):
            self.assertEqual(reconcile.main(), 1)
        self.assertEqual(self.snapshot.read_bytes(), snapshot_before)
        self.assertEqual(report.read_bytes(), report_before)

    def test_daily_shell_logs_original_failure_status_and_skips_build(self):
        publishing = self.root / "tools/publishing"
        publishing.mkdir(parents=True)
        (self.root / "site").mkdir()
        commands = self.root / "bin"
        commands.mkdir()
        script = publishing / "update-local.sh"
        shutil.copy(Path(refresh.__file__).with_name(script.name), script)
        for name, body in (("python3", 'exit "${TEST_FAILURE:-0}"'), ("npm", 'echo "npm $*"')):
            command = commands / name
            command.write_text(f"#!/bin/bash\n{body}\n", encoding="utf-8")
            command.chmod(0o755)
        env = {**os.environ, "PATH": str(commands) + os.pathsep + os.environ["PATH"]}
        args = ["bash", str(script), "vault", "report"]
        failure = subprocess.run(args, env={**env, "TEST_FAILURE": "4"}, capture_output=True, text=True)
        self.assertEqual(failure.returncode, 4)
        self.assertIn("発信日次更新 失敗（終了コード 4）", failure.stderr)
        self.assertNotIn("npm", failure.stdout)
        success = subprocess.run(args, env=env, capture_output=True, text=True)
        self.assertEqual(success.returncode, 0)
        self.assertIn("npm run build\n", success.stdout)
        self.assertIn("発信日次更新 完了", success.stdout)

    def test_reconcile_rejects_report_in_public_repo(self):
        arguments = ["reconcile.py", "--vault", str(self.root), "--output", str(self.root / "report.md")]
        with patch("sys.argv", arguments), patch.object(reconcile, "PUBLIC_REPO", self.root.resolve()), \
                patch.object(refresh, "fetch_posts") as fetch:
            with self.assertRaises(SystemExit) as error:
                reconcile.main()
        self.assertEqual(error.exception.code, 2)
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
