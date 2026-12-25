"""aio調査.py と 公開前チェック.py の未測定分岐を補う統合テスト。

外部CLI・tmux・ネットワークはすべて mock し、ファイルは一時ディレクトリだけに書く。
"""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import runpy
import shlex
import subprocess
import sys
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import aio調査 as aio  # noqa: E402
sys.path.insert(0, str(HERE.parent / "monitoring"))
import ai_review  # noqa: E402
import 公開前チェック as check  # noqa: E402

ORIGIN = "https://example.invalid"
SITE = json.loads(check.SITE_CONFIG.read_text(encoding="utf-8"))
SITE_NAMES = {"name": SITE["searchName"], "alternateName": [SITE["brand"], "example.invalid"]}
CATALOG = {
    "links": {"header_contact": "ヘッダーの相談"},
    "sections": {"home_intro": "トップの紹介"},
    "articleSectionPrefix": "article_part_",
}


def no_external_process(*args, **kwargs):
    raise AssertionError(f"外部プロセスを起動しようとしました: {args}")


# ---------------------------------------------------------------- 公開前チェック

BODIES = {
    "/": ('<a href="/articles/a/#part" data-interest-link="header_contact">記事</a>'
          '<a href="https://other.example/">外部</a><script src="/app.js"></script>'
          '<img src="/img.png" srcset="/img.png 1x, /img2.png 2x">'
          '<object data="/img.png"></object><link rel="stylesheet" href="/app.js">'
          '<a href="/app.js">ファイル</a>'),
    "/articles/": '<a href="/">トップ</a>',
    "/articles/a/": ('<a href="/articles/">記事一覧</a>'
                     '<a href="https://other.example/article">記事の出典</a>'
                     '<section id="part" data-interest-section="article_part_2"></section>'),
}


def page_html(route, origin):
    title = f"ページ{route}"
    head = [f"<title>{title}</title>", '<meta name="description" content="説明">']
    if origin:
        head.append(f'<link rel="canonical" href="{origin}{route}">')
        head.append(f'<link rel="alternate" type="application/rss+xml" href="{origin}/rss.xml">')
        for key, value in (("og:url", origin + route), ("og:title", title), ("og:description", "説明"),
                           ("og:locale", "ja_JP"), ("og:image", origin + "/og.png"),
                           ("og:image:alt", "画像"), ("og:image:width", "1200"), ("og:image:height", "630")):
            head.append(f'<meta property="{key}" content="{value}">')
        entities = []
        if route == "/":
            entities.append({"@type": "WebSite", **SITE_NAMES, "url": origin + "/"})
            head.append(f'<meta property="og:site_name" content="{SITE_NAMES["name"]}">')
        if route == "/articles/a/":
            entities.append({"@type": "Article", "headline": "見出し", "description": "説明", "citation": ["https://other.example/article"]})
            entities.append({"@type": "BreadcrumbList", "itemListElement": [
                {"position": 1, "item": origin + "/"},
                {"position": 2, "item": origin + "/articles/"},
                {"position": 3, "item": origin + route},
            ]})
        head.extend(f'<script type="application/ld+json">{json.dumps(e)}</script>' for e in entities)
    else:
        head.append('<meta name="robots" content="noindex, nofollow">')
    return f"<html><head>{''.join(head)}</head><body><h1>見出し</h1>{BODIES[route]}</body></html>"


def build_site(dist, origin, pages=None, robots=None, sitemap=None):
    """正常な静的出力を作る。pages で route→HTML を差し替え、None なら出力しない。"""
    contents = {route: page_html(route, origin) for route in BODIES}
    contents.update(pages or {})
    for route, html in contents.items():
        if html is None:
            continue
        target = dist / route.lstrip("/") / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")
    for asset in ("og.png", "app.js", "img.png", "img2.png"):
        (dist / asset).write_bytes(b"x")
    if robots is None:
        robots = "# 検索向け\nUser-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\n" +(f"Sitemap: {origin}/sitemap.xml\n" if origin else "")
    if sitemap is None:
        urls = "".join(f"<url><loc>{origin}{route}</loc></url>" for route in contents
                       if origin and contents[route] is not None)
        sitemap = f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
    if robots is not False:
        (dist / "robots.txt").write_text(robots, encoding="utf-8")
    if sitemap is not False:
        (dist / "sitemap.xml").write_text(sitemap, encoding="utf-8")
    llms = "\n".join(f"- [案内]({origin}{route})" for route in contents
                     if origin and contents[route] is not None) if origin else "確認用プレビュー\n"
    (dist / "llms.txt").write_text(llms, encoding="utf-8")
    feed = dist / "rss.xml"
    if origin:
        items = (f'<item><title>見出し</title><link>{origin}/articles/a/</link><guid isPermaLink="true">{origin}/articles/a/</guid><description>説明</description></item>'
                 if contents.get("/articles/a/") is not None else "")
        feed.write_text(f'<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel><title>読みもの</title><link>{origin}/articles/</link><description>読みもの</description><atom:link href="{origin}/rss.xml" rel="self" type="application/rss+xml"/>{items}</channel></rss>', encoding="utf-8")
    else:
        feed.unlink(missing_ok=True)


class PublicCheckFixture(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="aio-public-check-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        catalog = self.root / "interest.json"
        catalog.write_text(json.dumps(CATALOG), encoding="utf-8")
        patcher = patch.object(check, "INTEREST_CATALOG", catalog)
        patcher.start()
        self.addCleanup(patcher.stop)
        intents = self.root / "search-intents.json"
        intents.write_text(json.dumps({"manualPageUpdates": []}), encoding="utf-8")
        patcher = patch.object(check, "SEARCH_INTENTS", intents)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dist = self.root / "dist"
        self.dist.mkdir()

    def run_verify(self, origin, expected=("/",), **site):
        build_site(self.dist, origin, **site)
        return check.verify(self.dist, origin, expected)


class PublicCheckVerifyTest(PublicCheckFixture):
    def test_rss_requires_exact_article_data_and_is_absent_in_preview(self):
        routes = ("/", "/articles/", "/articles/a/")
        self.assertFalse(self.run_verify(ORIGIN, expected=routes)[0])
        feed = self.dist / "rss.xml"
        original = feed.read_text(encoding="utf-8")
        for content in (original.replace("<title>見出し</title>", "<title>別の記事</title>"),
                        original.replace("<description>説明</description>", "<description>古い説明</description>"),
                        original.replace("<item>", "<item><pubDate>Mon, 21 Dec 2026 00:00:00 GMT</pubDate>"),
                        original.replace("item>", "item-old>")):
            feed.write_text(content, encoding="utf-8")
            failures, _ = check.verify(self.dist, ORIGIN, routes)
            self.assertTrue(any("RSS" in issue for issue in failures), failures)
        self.assertFalse(self.run_verify(None, expected=routes)[0])
        feed.write_text(original, encoding="utf-8")
        failures, _ = check.verify(self.dist, None, routes)
        self.assertIn("プレビューに公開RSSがあります。", failures)

    def test_valid_production_and_preview_builds_pass(self):
        failures, count = self.run_verify(ORIGIN, expected=("/", "/articles/", "/articles/a/"))
        self.assertEqual(failures, [])
        self.assertEqual(count, 3)
        preview = self.root / "preview"
        preview.mkdir()
        build_site(preview, None)
        self.assertEqual(check.verify(preview, None), ([], 3))

    def test_wrong_delivered_html_is_rejected(self):
        cases = [
            ("/", "<head>", '<head><meta name="robots" content="noindex">', "検索掲載・スニペットを抑止"),
            ("/", "<head>", '<head><meta name="googlebot" content="max-snippet:0">', "検索掲載・スニペットを抑止"),
            ("/", f'<link rel="canonical" href="{ORIGIN}/">',
             f'<link rel="canonical" href="{ORIGIN}/other/">', "本番の正規URLが一致していません"),
            ("/", f'content="{ORIGIN}/"', 'content="https://wrong.invalid/"', "og:url がHTMLの内容と一致"),
            ("/", f'content="{ORIGIN}/og.png"', 'content="https://cdn.invalid/og.png"', "共有画像が同一オリジンにありません"),
            ("/", '<meta property="og:image:alt" content="画像">', "", "og:image:alt を1件設定"),
            ("/", '{"@type": "WebSite", ', '{"@type": "Thing", ', "WebSite の構造化データがありません"),
            ("/", '{"@type": "WebSite", ', '{"@type": "WebSite", "publisher": {"address": {"@type": "PostalAddress", "streetAddress": "1-2-3"}}, ',
             "所在地の構造化データは市まで"),
            ("/", f'"name": "{SITE_NAMES["name"]}"', '"name": "example.invalid"', "検索結果に出すサイト名"),
            ("/", '"example.invalid"]', '"other.invalid"]', "検索結果に出すサイト名"),
            ("/", f'site_name" content="{SITE_NAMES["name"]}"', 'site_name" content="別の名前"', "検索結果に出すサイト名"),
            ("/articles/a/", '"@type": "Article"', '"@type": "Thing"', "Article の構造化データがありません"),
            ("/articles/a/", f'"{ORIGIN}/articles/"', f'"{ORIGIN}/wrong/"', "パンくずリストの階層"),
            ("/articles/a/", '"position": 1', '"position": 9', "パンくずリストの順番"),
            ("/articles/a/", '"itemListElement": [', '"itemListElement": ["bad", ', "パンくずリストの階層"),
            ("/articles/a/", '<a href="/articles/">記事一覧</a>', "", "パンくずリストの順番とページ内のリンク"),
            ("/", "<h1>見出し</h1>", "<h1>見出し</h1><h1>二つ目</h1>", "タイトル・主見出し・ページ説明"),
            ("/", '<meta name="description" content="説明">', "", "タイトル・主見出し・ページ説明"),
            ("/articles/a/", "</section>", '</section><p id="part"></p>', "IDが重複しています。part"),
            ("/", '<a href="/articles/a/#part" data-interest-link="header_contact">',
             '<button data-interest-link="header_contact">', "計測リンクの識別子またはリンク先"),
            ("/", 'data-interest-link="header_contact"', 'data-interest-link="unknown"', "計測リンクの識別子"),
            ("/articles/a/", 'data-interest-section="article_part_2"', 'data-interest-section="article_part_0"',
             "計測セクションの識別子が未定義"),
            ("/", '{"@type": "WebSite", ', '{"@type": ', "構造化データのJSONを読めません"),
            ("/", "#part", "#missing", "リンク先のIDが見つかりません"),
            ("/articles/", '<a href="/">', '<a href="/missing/">', "リンク先が見つかりません"),
            ("/articles/", '<a href="/">', '<a href="../../../../etc/passwd">', "リンク先が見つかりません"),
            ("/", '<script src="/app.js">', '<script src="/gone.js">', "資産が静的出力にありません。/gone.js"),
            ("/", "/img2.png 2x", "/gone.png 2x", "資産が静的出力にありません。/gone.png"),
        ]
        for route, old, new, expected in cases:
            with self.subTest(route=route, expected=expected, new=new):
                html = page_html(route, ORIGIN)
                self.assertIn(old, html)
                failures, _ = self.run_verify(ORIGIN, pages={route: html.replace(old, new, 1)})
                self.assertTrue(any(expected in failure for failure in failures), failures)

    def test_preview_build_with_public_data_is_rejected(self):
        for injected in (f'<link rel="canonical" href="{ORIGIN}/">', '<meta property="og:title" content="x">',
                         '<script type="application/ld+json">{"@type": "WebSite"}</script>'):
            with self.subTest(injected=injected):
                html = page_html("/", None).replace("<head>", "<head>" + injected)
                failures, _ = self.run_verify(None, pages={"/": html})
                self.assertIn("/ プレビューの検索除外と公開用データを確認してください。", failures)
        html = page_html("/", None).replace("noindex, nofollow", "nofollow")
        failures, _ = self.run_verify(None, pages={"/": html})
        self.assertIn("/ プレビューの検索除外と公開用データを確認してください。", failures)

    def test_site_level_build_failures(self):
        failures, _ = self.run_verify(ORIGIN, expected=("/", "/faq/"), pages={"/": None, "/articles/": None})
        self.assertIn("トップの静的HTMLが見つかりません。先にサイトをビルドしてください。", failures)
        self.assertIn("/faq/ 必須ページの静的HTMLが見つかりません。", failures)

    def test_duplicate_titles_across_pages(self):
        html = page_html("/articles/", ORIGIN).replace("ページ/articles/", "ページ/")
        failures, _ = self.run_verify(ORIGIN, pages={"/articles/": html})
        self.assertIn("ページのタイトルが重複しています。ページ/", failures)

    def test_robots_and_sitemap_failures(self):
        cases = [
            ({"robots": False}, "robots.txtとサイトマップをビルドに含めてください。"),
            ({"sitemap": False}, "robots.txtとサイトマップをビルドに含めてください。"),
            ({"robots": "User-agent: *\nAllow: /\nDisallow: /private\n"}, "robots.txtのアクセス指定を確認してください。"),
            ({"robots": "User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\n"}, "robots.txtのサイトマップ指定が公開モードと一致していません。"),
            ({"sitemap": "<urlset><url><loc>x"}, "サイトマップを読み込めません。"),
            ({"sitemap": "<sitemapindex/>"}, "サイトマップを読み込めません。"),
            ({"sitemap": f"<urlset><url><loc>{ORIGIN}/</loc></url></urlset>"},
             "サイトマップのURLと静的HTMLの出力が一致していません。"),
        ]
        for site, expected in cases:
            with self.subTest(expected=expected, site=site):
                for name in ("robots.txt", "sitemap.xml"):
                    (self.dist / name).unlink(missing_ok=True)
                failures, _ = self.run_verify(ORIGIN, **site)
                self.assertTrue(any(failure.startswith(expected) for failure in failures), failures)

    def test_preview_must_not_publish_sitemap_entry(self):
        failures, _ = self.run_verify(None, robots=f"User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\nSitemap: {ORIGIN}/sitemap.xml\n")
        self.assertIn("robots.txtのサイトマップ指定が公開モードと一致していません。", failures)
        failures, _ = self.run_verify(None, sitemap=f"<urlset><url><loc>{ORIGIN}/</loc></url></urlset>")
        self.assertIn("サイトマップのURLと静的HTMLの出力が一致していません。", failures)


class PublicCheckHelpersTest(unittest.TestCase):
    def test_service_page_requires_service_structured_data(self):
        route = "/services/s/"
        html = page_html("/articles/a/", ORIGIN).replace("/articles/a/", route).replace("/articles/", "/services/")
        issues = check.verify_public_page(check.Page(html.replace('og:title" content="ページ/services/s/"', 'og:title" content="x"')), route, ORIGIN)
        self.assertIn(f"{route} Service の構造化データがありません。", issues)
        self.assertIn(f"{route} og:title がHTMLの内容と一致していません。", issues)

    def test_same_origin_reference_rejects_other_hosts_ports_and_userinfo(self):
        for reference in ("https://other.invalid/", "http://example.invalid/", "https://example.invalid:8443/",
                          "https://user@example.invalid/", "mailto:a@example.invalid"):
            with self.subTest(reference=reference):
                self.assertIsNone(check.same_origin_reference(ORIGIN, "/", reference))
        target = check.same_origin_reference(ORIGIN, "/a/", "https://EXAMPLE.invalid:443/b/?q#f")
        self.assertEqual((target.netloc, target.path, target.fragment), ("example.invalid", "/b/", "f"))
        self.assertEqual(check.same_origin_reference(None, "/a/", "b/").path, "/a/b/")

    def test_required_routes_from_temp_site_data(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            site, articles, weekly = root / "site.json", root / "articles.ts", root / "weekly.json"
            pages = root / "pages"
            (pages / "works").mkdir(parents=True)
            for name in ("works/new-activity.astro", "works/[slug].astro", "404.astro", "index.astro"):
                (pages / name).touch()

            def run(services, article_text, weekly_items):
                site.write_text(json.dumps(services), encoding="utf-8")
                articles.write_text(article_text, encoding="utf-8")
                weekly.write_text(json.dumps(weekly_items), encoding="utf-8")
                with patch.multiple(check, SITE_CONFIG=site, ARTICLE_SOURCE=articles, WEEKLY_SOURCE=weekly, PAGES_SOURCE=pages):
                    return check.required_routes()

            routes = run({"services": [{"slug": "s1"}]}, "  slug: 'a1',\n    slug: \"a2\",\n",
                         [{"slug": "w1", "target": None}, {"slug": "draft", "target": "2027-01-01"}])
            self.assertTrue({"/services/s1/", "/articles/a1/", "/articles/a2/", "/articles/w1/", "/faq/"} <= routes)
            self.assertNotIn("/articles/draft/", routes)
            self.assertIn("/works/new-activity/", routes)
            self.assertNotIn("/404/", routes)
            self.assertNotIn("/works/[slug]/", routes)
            for services in ([], {"services": []}, {"services": [{"slug": ""}]}, {"services": ["x"]}):
                with self.subTest(services=services), self.assertRaisesRegex(ValueError, "サービスのスラッグ"):
                    run(services, "slug: 'a',\n", [])
            for text, items in (("", []), ("slug: 'a',\n", [{"slug": "a"}])):
                with self.subTest(text=text), self.assertRaisesRegex(ValueError, "公開記事のスラッグ"):
                    run({"services": [{"slug": "s"}]}, text, items)


class PublicCheckEntryTest(PublicCheckFixture):
    def call_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["公開前チェック.py", *argv]), redirect_stdout(out), redirect_stderr(err):
            try:
                code = check.main()
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    def test_invalid_origin_is_rejected_before_inspection(self):
        for origin in ("http://example.invalid", f"{ORIGIN}/", f"{ORIGIN}/path", "https://"):
            with self.subTest(origin=origin), patch.object(check, "required_routes") as routes:
                code, _, err = self.call_main("--dist", str(self.dist), "--origin", origin)
                self.assertEqual(code, 2)
                self.assertIn("末尾スラッシュなしのHTTPS URL", err)
                routes.assert_not_called()

    def test_unreadable_site_config_exits_1(self):
        with patch.object(check, "required_routes", side_effect=ValueError("壊れた設定")):
            code, _, err = self.call_main("--dist", str(self.dist))
        self.assertEqual(code, 1)
        self.assertIn("必須ページを検査するためのサイト設定を確認してください。壊れた設定", err)

    def test_main_reports_success_and_failure(self):
        build_site(self.dist, ORIGIN)
        with patch.object(check, "required_routes", return_value={"/", "/articles/", "/articles/a/"}):
            code, out, err = self.call_main("--dist", str(self.dist), "--origin", ORIGIN)
            self.assertEqual((code, err), (0, ""))
            self.assertIn("本番設定の3ページを検査しました。", out)
            code, out, err = self.call_main("--dist", str(self.dist))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("プレビューの検索除外", err)

    def test_script_entry_point(self):
        out = io.StringIO()
        with patch.object(sys, "argv", ["公開前チェック.py", "--help"]), redirect_stdout(out), \
                self.assertRaises(SystemExit) as raised:
            runpy.run_path(str(HERE / "公開前チェック.py"), run_name="__main__")
        self.assertEqual(raised.exception.code, 0)
        self.assertIn("--origin", out.getvalue())


# ---------------------------------------------------------------- aio調査

QUESTIONS = "質問ID,観点,質問\nQ01,指名,質問1\nQ02,非指名,質問2\n"


class AioFixture(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="aio-observe-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "out"
        self.output.mkdir()
        self.questions = self.root / "質問.csv"
        self.questions.write_text(QUESTIONS, encoding="utf-8-sig")
        self.row = {"質問ID": "Q01", "観点": "指名", "質問": "質問1"}
        for name in ("run", "check_output", "Popen"):
            patcher = patch.object(aio.subprocess, name, side_effect=no_external_process)
            patcher.start()
            self.addCleanup(patcher.stop)
        # 利用枠の確認もCodexを起動するため、既定では余裕がある答えを返す。
        self.used = 20
        patcher = patch.object(ai_review.launcher, "codex_allowance", side_effect=lambda decide, env: decide(
            {"ordinaryUsageAllowed": True, "rateLimits": {"primary": {"usedPercent": self.used}, "secondary": {"usedPercent": 10}}}))
        self.allowance = patcher.start()
        self.addCleanup(patcher.stop)

    def observe(self, provider, *, result=None, effect=None):
        out = io.StringIO()
        with patch.object(aio.subprocess, "run", return_value=result, side_effect=effect) as run, redirect_stdout(out):
            captured = aio.observe(provider, self.row, self.output, 5)
        record = json.loads((self.output / f"{provider}-Q01.json").read_text(encoding="utf-8"))
        return captured, record, run, out.getvalue()


class AioReadQuestionsTest(AioFixture):
    def test_reads_all_or_selected_questions(self):
        self.assertEqual([row["質問ID"] for row in aio.read_questions(self.questions, None)], ["Q01", "Q02"])
        self.assertEqual([row["質問ID"] for row in aio.read_questions(self.questions, ["Q02"])], ["Q02"])

    def test_invalid_question_sets_rejected(self):
        cases = [
            ("質問ID,観点,質問\n", None, "質問ID・観点・質問"),
            ("質問ID,観点,質問\nX1,観点,質問\n", None, "質問ID・観点・質問"),
            ("質問ID,観点,質問\nQ01,観点, \n", None, "質問ID・観点・質問"),
            ("質問ID,観点,質問\nQ01,,質問\n", None, "質問ID・観点・質問"),
            ("質問ID,観点,質問\nQ01,観点,質問\nQ01,観点,質問\n", None, "一意"),
            (QUESTIONS, ["Q99"], "一意"),
        ]
        for text, selection, message in cases:
            with self.subTest(text=text, selection=selection):
                self.questions.write_text(text, encoding="utf-8-sig")
                with self.assertRaisesRegex(ValueError, message):
                    aio.read_questions(self.questions, selection)


class AioProviderCommandTest(unittest.TestCase):
    def test_each_provider_is_search_only_and_isolated(self):
        with TemporaryDirectory() as directory:
            isolated = Path(directory)
            command, stdin = aio.provider_command("codex", "P", isolated)
            self.assertEqual(stdin, "P")
            self.assertIn("read-only", command)
            self.assertIn("--ephemeral", command)
            self.assertEqual(command[command.index("--model") + 1], "gpt-6-luna")
            self.assertIn('model_reasoning_effort="low"', command)
            command, stdin = aio.provider_command("claude", "P", isolated)
            self.assertEqual(stdin, "P")
            self.assertEqual(command[command.index("--model") + 1], "sonnet")
            self.assertEqual(command[command.index("--effort") + 1], "low")
            self.assertEqual(command[command.index("--tools") + 1], "WebSearch,WebFetch")
            self.assertEqual(command[command.index("--mcp-config") + 1], '{"mcpServers":{}}')
            command, stdin = aio.provider_command("grok", "P", isolated)
            self.assertIsNone(stdin)
            self.assertEqual((isolated / "prompt.txt").read_text(encoding="utf-8"), "P")
            self.assertIn("--no-memory", command)
            self.assertEqual(command[command.index("--model") + 1], "grok-4.7-build-fast")
            self.assertEqual(command[command.index("--reasoning-effort") + 1], "low")
            command, stdin = aio.provider_command("gemini", "P", isolated)
            self.assertIsNone(stdin)
            self.assertEqual(command[command.index("--model") + 1], "gemini-2.5-flash")
            self.assertEqual(command[command.index("--prompt") + 1], "P")
            settings = json.loads((isolated / ".gemini" / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(settings["tools"]["core"], ["google_web_search", "web_fetch"])


class AioDecodeTest(AioFixture):
    def test_codex_turn_failed_and_search_error(self):
        stdout = "\n".join(map(json.dumps, [
            {"type": "item.completed", "item": {"type": "web_search", "error": "blocked"}},
            {"type": "item.completed", "item": {"type": "web_search", "action": "search"}},
            {"type": "turn.failed"},
        ]))
        answer, names, _, error, searched = aio.decode_answer("codex", "ログ\n" + stdout, None)
        self.assertEqual((answer, names, error, searched), (None, ["web_search"], True, False))

    def test_gemini_models_and_invalid_success_metrics(self):
        for stats, searched in (({"success": "1"}, False),("壊れた値", False), ({"success": 2}, True)):
            stdout = "警告\n" + json.dumps({"response": "回答", "error": None, "stats": {
                "models": {"gemini-a": {}, "gemini-b": {}},
                "tools": {"byName": {"google_web_search": stats, "shell": {}}}}})
            with self.subTest(stats=stats):
                answer, names, model, error, found = aio.decode_answer("gemini", stdout, None)
                self.assertEqual((answer, names, model, error, found),
                                 ("回答", ["google_web_search"], "gemini-a, gemini-b", False, searched))
        _, _, model, error, _ = aio.decode_answer("gemini", json.dumps({"error": {"message": "x"}}), None)
        self.assertEqual((model, error), (None, True))

    def test_grok_without_session_or_failed_export_is_unconfirmed(self):
        self.assertEqual(aio.decode_answer("grok", json.dumps({"text": "回答"}), self.root),
                         ("回答", [], None, False, False))
        stdout = json.dumps({"text": "回答", "sessionId": "s", "modelUsage": {"grok-x": 1}})
        for effect in (subprocess.TimeoutExpired("grok", 15), OSError("no grok")):
            with self.subTest(effect=effect), patch.object(aio.subprocess, "run", side_effect=effect):
                self.assertEqual(aio.decode_answer("grok", stdout, self.root), ("回答", [], "grok-x", False, False))


class AioObserveTest(AioFixture):
    def claude_stdout(self, *, search_error=False, is_error=False, result="  候補A  "):
        return "\n".join(map(json.dumps, [
            {"type": "system", "subtype": "init", "model": "sonnet-x"},
            {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "WebSearch"}, "x"]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": search_error}]}},
            {"type": "result", "result": result, "is_error": is_error},
        ]))

    def test_success_with_confirmed_search_is_counted(self):
        captured, record, run, out = self.observe("claude", result=CompletedProcess([], 0, self.claude_stdout(), ""))
        self.assertTrue(captured)
        self.assertEqual((record["取得状態"], record["検索状態"], record["回答"], record["モデル"]),
                         ("取得成功", "確認済み", "候補A", "sonnet-x"))
        self.assertEqual(record["検索操作記録"], ["WebSearch"])
        self.assertEqual((record["指定モデル"], record["推論設定"]), ("sonnet", "low"))
        self.assertIn("取得開始", record)
        self.assertIn("取得終了", record)
        self.assertIn("claude Q01 取得成功 検索確認済み", out)
        kwargs = run.call_args.kwargs
        self.assertIn("質問1", kwargs["input"])
        self.assertIn(aio.INSTRUCTIONS, kwargs["input"])
        self.assertTrue(Path(kwargs["cwd"]).name.startswith("aio-public-"))
        self.assertFalse(Path(kwargs["cwd"]).exists())
        self.assertEqual(list(self.output.glob(".pending-*")), [])

    def test_answer_with_failed_search_is_not_counted(self):
        captured, record, _, out = self.observe(
            "claude", result=CompletedProcess([], 0, self.claude_stdout(search_error=True), ""))
        self.assertFalse(captured)
        self.assertEqual((record["取得状態"], record["検索状態"]), ("取得成功", "未確認"))
        self.assertIn("検索未確認", out)

    def test_cli_errors_and_empty_answers_are_failures(self):
        cases = [
            ("claude", CompletedProcess([], 0, self.claude_stdout(is_error=True), ""), "有効な回答本文を取得できず"),
            ("claude", CompletedProcess([], 0, self.claude_stdout(result="   "), ""), "有効な回答本文を取得できず"),
            ("claude", CompletedProcess([], 0, self.claude_stdout(result=["x"]), ""), "有効な回答本文を取得できず"),
            ("gemini", CompletedProcess([], 1, "", "ProjectIdRequiredError"), "Google Cloudプロジェクト"),
            ("gemini", CompletedProcess([], 1, "code #3501", ""), "ライセンスがない（3501）"),
            ("gemini", CompletedProcess([], 41, "", "other"), "終了コード 41"),
            ("codex", CompletedProcess([], 2, "", "ProjectIdRequiredError"), "終了コード 2"),
        ]
        for provider, result, reason in cases:
            with self.subTest(provider=provider, reason=reason):
                for file in self.output.glob("*.json"):
                    file.unlink()
                captured, record, _, out = self.observe(provider, result=result)
                self.assertFalse(captured)
                self.assertEqual(record["取得状態"], "取得失敗")
                self.assertIn(reason, record["失敗理由"])
                self.assertNotIn("回答", record)
                self.assertIn(f"{provider} Q01 取得失敗", out)

    def test_timeout_and_environment_errors_are_recorded(self):
        cases = [
            (subprocess.TimeoutExpired("codex", 5), "制限時間内に回答を取得できず"),
            (FileNotFoundError("codex"), "（FileNotFoundError）"),
            (None, "（JSONDecodeError）"),
        ]
        for effect, reason in cases:
            with self.subTest(reason=reason):
                for file in self.output.glob("*.json"):
                    file.unlink()
                if effect is None:
                    captured, record, _, _ = self.observe("gemini", result=CompletedProcess([], 0, "{壊れた", ""))
                else:
                    captured, record, _, _ = self.observe("codex", effect=effect)
                self.assertFalse(captured)
                self.assertIn(reason, record["失敗理由"])
                self.assertEqual(record["検索状態"], "未確認")

    def test_codex_never_starts_at_the_shared_usage_limit(self):
        self.used = ai_review.launcher.USAGE_LIMIT
        captured, record, run, _ = self.observe("codex", effect=AssertionError("Codexを起動した"))
        self.assertFalse(captured)
        run.assert_not_called()
        self.assertEqual((record["取得状態"], record["検索状態"]), ("取得失敗", "未確認"))
        self.assertIn("Codexを起動せず", record["失敗理由"])
        (self.output / "codex-Q01.json").unlink()
        # 余裕があるときは、APIキーを渡さない共通の環境で起動する。
        self.used = ai_review.launcher.USAGE_LIMIT - 1
        stdout = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "回答"}})
        with patch.dict("os.environ", {"OPENAI_API_KEY": "test-only"}):
            _, record, run, _ = self.observe("codex", result=CompletedProcess([], 0, stdout, ""))
        self.assertEqual(record["取得状態"], "取得成功")
        self.assertNotIn("OPENAI_API_KEY", run.call_args.kwargs["env"])
        # ほかのAIの起動では、Codexの利用枠を確かめない。
        self.allowance.reset_mock()
        self.observe("claude", result=CompletedProcess([], 0, self.claude_stdout(), ""))
        self.allowance.assert_not_called()

    def test_grok_success_uses_exported_transcript(self):
        def fake_run(command, **kwargs):
            if command[:2] == ["grok", "export"]:
                Path(command[3]).write_text("- Web Search: 検索\n- Read: x\n", encoding="utf-8")
                return CompletedProcess(command, 0)
            self.assertTrue((Path(kwargs["cwd"]) / "prompt.txt").is_file())
            return CompletedProcess(command, 0, json.dumps({"text": "回答", "sessionId": "s1"}), "")

        captured, record, run, _ = self.observe("grok", effect=fake_run)
        self.assertTrue(captured)
        self.assertEqual(record["検索操作記録"], ["Web Search"])
        self.assertEqual(run.call_count, 2)

    def test_existing_result_is_never_overwritten(self):
        target = self.output / "codex-Q01.json"
        target.write_text("既存", encoding="utf-8")
        stdout = json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "新"}})
        with patch.object(aio.subprocess, "run", return_value=CompletedProcess([], 0, stdout, "")), \
                redirect_stdout(io.StringIO()), self.assertRaises(FileExistsError):
            aio.observe("codex", self.row, self.output, 5)
        self.assertEqual(target.read_text(encoding="utf-8"), "既存")
        self.assertEqual(list(self.output.glob(".pending-*")), [])


class AioMainTest(AioFixture):
    def call_main(self, *argv, which="/usr/bin/fake", flags=(aio.SIGNED_IN_FLAG,)):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["aio調査.py", *flags, "--質問", str(self.questions), *argv]), \
                patch.object(aio.shutil, "which", return_value=which), redirect_stdout(out), redirect_stderr(err):
            try:
                code = aio.main()
            except SystemExit as exit_:
                code = exit_.code
        return code, out.getvalue(), err.getvalue()

    def test_invalid_runs_exit_2_without_starting_ai(self):
        (self.output / "claude-Q01.json").write_text("{}", encoding="utf-8")
        new = str(self.root / "new")
        cases = [
            (["--出力", new, "--ai", "codex", "--制限秒", "0"], {}, "制限秒は正数"),
            (["--出力", new, "--ai", "codex", "codex"], {}, "重複させない"),
            (["--出力", str(self.output), "--ai", "claude", "--対象", "Q01"], {}, "既存の観測結果"),
            (["--出力", new, "--ai", "codex"], {"which": None}, "codex のCLIが見つかりません"),
            (["--出力", new, "--対象", "Q99", "--ai", "codex"], {}, "存在するID"),
            (["--出力", new, "--ai", "claude", "codex"], {}, "AIを1種類指定"),
            (["--出力", new, "--ai", "codex", "--セッション", "bad name"], {}, "セッション名は半角英数"),
        ]
        with patch.object(aio, "observe", side_effect=AssertionError("観測を開始しました")) as observe:
            for argv, options, message in cases:
                with self.subTest(message=message):
                    code, _, err = self.call_main(*argv, **options)
                    self.assertEqual(code, 2)
                    self.assertIn("実行できませんでした。", err)
                    self.assertIn(message, err)
            observe.assert_not_called()
        self.assertFalse((self.root / "new").exists() and any((self.root / "new").iterdir()))

    def test_signed_in_survey_needs_explicit_flag(self):
        with patch.object(aio, "observe", side_effect=AssertionError("観測を開始しました")):
            code, _, err = self.call_main("--出力", str(self.root / "new"), "--ai", "codex", flags=())
        self.assertEqual(code, 2)
        self.assertIn("検索の観測には使いません", err)
        self.assertFalse((self.root / "new").exists())

    def test_argparse_rejects_unknown_provider_and_parallelism(self):
        for argv in (["--出力", "x", "--ai", "chatgpt"], ["--出力", "x", "--並列", "4"], []):
            with self.subTest(argv=argv):
                code, _, err = self.call_main(*argv)
                self.assertEqual(code, 2)
                self.assertIn("usage:", err)

    def test_direct_run_returns_0_only_when_all_captured(self):
        for results, expected_code, summary in (((True, True), 0, "完了 2 / 2"), ((True, False), 1, "完了 1 / 2")):
            with self.subTest(results=results), patch.object(aio, "observe", side_effect=results) as observe:
                output = self.root / f"run-{expected_code}"
                code, out, _ = self.call_main("--出力", str(output), "--ai", "codex", "--並列", "1", "--制限秒", "7")
                self.assertEqual(code, expected_code)
                self.assertIn(summary, out)
                self.assertTrue(output.is_dir())
                self.assertEqual([call.args[0] for call in observe.call_args_list], ["codex", "codex"])
                self.assertEqual({call.args[1]["質問ID"] for call in observe.call_args_list}, {"Q01", "Q02"})
                self.assertEqual({call.args[3] for call in observe.call_args_list}, {7})

    def test_session_mode_launches_tmux_per_provider(self):
        calls = []

        def fake_run(command, **kwargs):
            calls.append(command)
            return CompletedProcess(command, 0, "other\n" if command[1] == "list-sessions" else "")

        with patch.object(aio.subprocess, "run", side_effect=fake_run), \
                patch.object(aio.subprocess, "check_output", side_effect=["@1\n", "@2\n"]) as check_output:
            code, out, _ = self.call_main("--出力", str(self.output), "--ai", "claude", "codex",
                                          "--セッション", "aio_1", "--対象", "Q02")
        self.assertEqual(code, 0)
        self.assertIn("開始 aio_1-claude", out)
        self.assertIn("開始 aio_1-codex", out)
        launched = [call.args[0] for call in check_output.call_args_list]
        self.assertEqual([command[command.index("-s") + 1] for command in launched], ["aio_1-claude", "aio_1-codex"])
        for command, provider in zip(launched, ("claude", "codex")):
            self.assertEqual(command[command.index("-c") + 1], str(self.output.resolve()))
            child = shlex.split(command[-1])
            self.assertEqual(child[:2], [sys.executable, str(HERE / "aio調査.py")])
            self.assertIn(aio.SIGNED_IN_FLAG, child)
            self.assertEqual(child[child.index("--ai") + 1], provider)
            self.assertEqual(child[child.index("--出力") + 1], str(self.output.resolve()))
            self.assertEqual(child[-2:], ["--対象", "Q02"])
        self.assertEqual([call[-1] for call in calls if call[1] == "set-option"], ["on", "on"])
        self.assertEqual([call[-2] for call in calls if call[1] == "set-option"], ["remain-on-exit", "remain-on-exit"])

    def test_session_mode_refuses_existing_tmux_session(self):
        with patch.object(aio.subprocess, "run", return_value=CompletedProcess([], 0, "aio-codex\n")):
            code, _, err = self.call_main("--出力", str(self.output), "--ai", "codex", "--セッション", "aio")
        self.assertEqual(code, 2)
        self.assertIn("同名のtmuxセッション", err)

    def test_session_launch_failure_exits_2(self):
        with patch.object(aio.subprocess, "run", return_value=CompletedProcess([], 0, "")), \
                patch.object(aio.subprocess, "check_output",
                             side_effect=subprocess.CalledProcessError(1, ["tmux"])):
            code, _, err = self.call_main("--出力", str(self.output), "--ai", "codex", "--セッション", "aio")
        self.assertEqual(code, 2)
        self.assertIn("実行できませんでした。", err)

    def test_script_entry_point(self):
        out = io.StringIO()
        with patch.object(sys, "argv", ["aio調査.py", "--help"]), redirect_stdout(out), \
                self.assertRaises(SystemExit) as raised:
            runpy.run_path(str(HERE / "aio調査.py"), run_name="__main__")
        self.assertEqual(raised.exception.code, 0)
        self.assertIn("--セッション", out.getvalue())


if __name__ == "__main__":
    unittest.main()
