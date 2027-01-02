"""公開前チェック.py を、一時フォルダに作った小さなサイトで通して確かめる統合テスト。"""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import 公開前チェック as check  # noqa: E402

ORIGIN = "https://example.invalid"
SITE = json.loads(check.SITE_CONFIG.read_text(encoding="utf-8"))
SITE_NAMES = {"name": SITE["searchName"], "alternateName": [SITE["brand"], "example.invalid"]}
SIGNAL = "Content-signal: search=yes, ai-input=yes\n"
PERSON = {"@type": "Person", "@id": f"{ORIGIN}/about/profile/#person", "name": SITE["profile"]["name"],
          "url": f"{ORIGIN}/about/profile/"}
CATALOG = {
    "links": {"header_contact": "ヘッダーの相談"},
    "sections": {"home_intro": "トップの紹介"},
    "articleSectionPrefix": "article_part_",
}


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
    description = "説明" if route == "/articles/a/" else f"説明{route}"
    head = [f"<title>{title}</title>", f'<meta name="description" content="{description}">']
    if origin:
        head.append(f'<link rel="canonical" href="{origin}{route}">')
        head.append(f'<link rel="alternate" type="application/rss+xml" href="{origin}/rss.xml">')
        for key, value in (("og:url", origin + route), ("og:title", title), ("og:description", description),
                           ("og:locale", "ja_JP"), ("og:image", origin + "/og.png"),
                           ("og:image:alt", "画像"), ("og:image:width", "1200"), ("og:image:height", "630")):
            head.append(f'<meta property="{key}" content="{value}">')
        entities = []
        if route == "/":
            entities.append({"@type": "WebSite", **SITE_NAMES, "url": origin + "/"})
            head.append(f'<meta property="og:site_name" content="{SITE_NAMES["name"]}">')
        if route == "/articles/a/":
            entities.append({"@type": "Article", "headline": "見出し", "description": "説明", "citation": ["https://other.example/article"],
                             "mainEntityOfPage": origin + route, "author": PERSON, "publisher": PERSON})
            entities.append({"@type": "BreadcrumbList", "itemListElement": [
                {"position": 1, "item": origin + "/"},
                {"position": 2, "item": origin + "/articles/"},
                {"position": 3, "item": origin + route},
            ]})
        if not entities:
            entities.append({"@type": "WebPage", "url": origin + route, "description": description})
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
        robots = "# 検索向け\nUser-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\n" + (f"{SIGNAL}Sitemap: {origin}/sitemap.xml\n" if origin else "")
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


ALIAS_RULES = ("https://:project.pages.dev/*\n  X-Robots-Tag: noindex\n"
               "https://:version.:project.pages.dev/*\n  X-Robots-Tag: noindex\n")


class PublicCheckFixture(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="aio-public-check-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.overrides = self.root / "seo-overrides.json"
        self.overrides.write_text("{}", encoding="utf-8")
        patcher = patch.object(check, "SEO_OVERRIDES", self.overrides)
        patcher.start()
        self.addCleanup(patcher.stop)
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
            ("/articles/a/", f'"mainEntityOfPage": "{ORIGIN}/articles/a/"', f'"mainEntityOfPage": "{ORIGIN}/articles/"',
             "記事の構造化データのURLが正規URLと一致していません"),
            ("/articles/a/", f'"author": {json.dumps(PERSON)}', '"author": "別の人"', "記事の著者が代表紹介の人物情報と一致していません"),
            ("/articles/a/", f'"{ORIGIN}/articles/"', f'"{ORIGIN}/wrong/"', "パンくずリストの階層"),
            ("/articles/a/", '"position": 1', '"position": 9', "パンくずリストの順番"),
            ("/articles/a/", '"itemListElement": [', '"itemListElement": ["bad", ', "パンくずリストの階層"),
            ("/articles/a/", '<a href="/articles/">記事一覧</a>', "", "パンくずリストの順番とページ内のリンク"),
            ("/", "<h1>見出し</h1>", "<h1>見出し</h1><h1>二つ目</h1>", "タイトル・主見出し・ページ説明"),
            ("/", '<meta name="description" content="説明/">', "", "タイトル・主見出し・ページ説明"),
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

    def test_search_crawler_specific_blocks_are_rejected_on_public_pages(self):
        def failures_with(meta, route="/articles/a/", origin=ORIGIN):
            html = page_html(route, origin).replace("<head>", "<head>" + meta, 1)
            return self.run_verify(origin, pages={route: html})[0]

        for name in ("OAI-SearchBot", "ChatGPT-User", "Claude-SearchBot", "Claude-User", "Claude-Agent", "meta-webindexer",
                     "meta-externalfetcher", "PerplexityBot", "Perplexity-User", "Bingbot", "Applebot"):
            with self.subTest(name=name):
                for directive in ("noindex", "follow, NOSNIPPET"):
                    self.assertEqual(failures_with(f'<meta name="{name.lower()}" content="{directive}">'),
                                     [f"/articles/a/ {name}宛てに検索掲載・スニペットを抑止する指定があります。"])
                self.assertEqual(failures_with(f'<meta name="{name}" content="index, follow">'), [])
        self.assertTrue(failures_with('<meta name="bingbot" content="noarchive">'))
        route = "/articles/a/"
        html = page_html(route, ORIGIN).replace("</body>", '<main><div data-nosnippet>非表示</div></main></body>')
        self.assertTrue(any('スニペット' in issue for issue in self.run_verify(ORIGIN, pages={route: html})[0]))
        for directive in ("noindex", "nosnippet"):
            with self.subTest(name="Googlebot", directive=directive):
                self.assertEqual(failures_with(f'<meta name="Googlebot" content="{directive}">'),
                                 ["/articles/a/ 検索掲載・スニペットを抑止する指定があります。"])
        # 学習専用のクローラ宛ての拒否は、検索掲載の抑止として扱わない。
        for name in ("GPTBot", "ClaudeBot", "CCBot", "Google-Extended", "Applebot-Extended", "meta-externalagent"):
            with self.subTest(name=name):
                self.assertEqual(failures_with(f'<meta name="{name}" content="noindex, nosnippet">'), [])

    def test_crawler_specific_noindex_does_not_replace_preview_noindex(self):
        html = page_html("/", None).replace('name="robots"', 'name="OAI-SearchBot"')
        failures, _ = self.run_verify(None, pages={"/": html})
        self.assertIn("/ プレビューの検索除外と公開用データを確認してください。", failures)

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
            ({"robots": f"User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\nSitemap: {ORIGIN}/sitemap.xml\n"}, "robots.txtのContent-signalは"),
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


@patch.object(check, "policy_routes", return_value=set())
class PublicMetadataTest(PublicCheckFixture):
    def test_extra_page_metadata(self, _policies):
        self.overrides.write_text('{"/extra/": {}, "/unknown/": {}}', encoding="utf-8")
        html = page_html("/", ORIGIN) + "<svg><title>図</title></svg>"
        issues, _ = self.run_verify(ORIGIN, pages={"/extra/": html})
        self.assertIn("ページのタイトルが重複しています。ページ/", issues)
        self.assertIn("ページの説明（meta description）が重複しています。説明/", issues)
        self.assertEqual(check.Page(html).titles, ["ページ/"])
        self.assertEqual([issue for issue in issues if "seo-overrides" in issue],
                         ["seo-overrides.jsonに未知のパスがあります。/unknown/"])
        for empty in ("<title>　</title>", '<meta name="description" content=" ">'):
            head = '<meta name="description" content="別">' if empty.startswith("<title") else "<title>別</title>"
            issues, _ = self.run_verify(ORIGIN, pages={"/extra/": head + empty + "<h1>見出し</h1>"})
            self.assertIn("/extra/ タイトル・主見出し・ページ説明を各1件設定してください。", issues)

    def test_measurement_on_every_page(self, _policies):
        tag = '<details data-analytics="G-TEST"></details>'
        pages = {route: page_html(route, ORIGIN) + tag for route in BODIES}
        for markup in (tag, "", tag * 2, tag.replace("G-TEST", "G-OTHER"), tag + tag.replace("G-TEST", "G-OTHER")):
            with self.subTest(markup=markup):
                pages["/extra/"] = page_html("/", ORIGIN) + markup
                build_site(self.dist, ORIGIN, pages=pages)
                issues, _ = check.verify(self.dist, ORIGIN, measurement_id="G-TEST")
                self.assertEqual([issue.split()[0] for issue in issues if "GA4" in issue],
                                 [] if markup == tag else ["/extra/"])
        issues, _ = check.verify(self.dist, None, measurement_id="G-TEST")
        self.assertFalse(any("GA4" in issue for issue in issues))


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
            self.assertIn("404.htmlがありません", self.call_main("--dist", str(self.dist), "--origin", ORIGIN)[2])
            (self.dist / "404.html").write_text('<meta name="robots" content="noindex">', encoding="utf-8")
            (self.dist / "_headers").write_text(ALIAS_RULES, encoding="utf-8")
            code, out, err = self.call_main("--dist", str(self.dist), "--origin", ORIGIN)
            self.assertEqual((code, err), (0, ""))
            self.assertIn("本番設定の3ページを検査しました。", out)
            code, out, err = self.call_main("--dist", str(self.dist))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("プレビューの検索除外", err)

    def test_missing_urls_and_hosting_aliases_stay_out_of_search(self):
        page, headers = self.dist / "404.html", self.dist / "_headers"
        good = '<meta name="robots" content="noindex">'
        page.write_text(good, encoding="utf-8")
        self.assertEqual(check.not_found_issues(self.dist, None), [])
        self.assertIn("pages.dev", check.not_found_issues(self.dist, ORIGIN)[0])
        for rules, count in ((ALIAS_RULES, 0), ("/build-info.json\n  X-Robots-Tag: noindex\n" + ALIAS_RULES, 0),
                             ("/search-index.json\n  X-Robots-Tag: noindex\n/search-choices.json\n  X-Robots-Tag: noindex\n" + ALIAS_RULES, 0),
                             ("/faq/\n  X-Robots-Tag: noindex\n" + ALIAS_RULES, 1),
                             ("/*\n  X-Robots-Tag: noindex\n" + ALIAS_RULES, 1),
                             (ALIAS_RULES.replace("noindex", "none"), 1)):
            headers.write_text(rules, encoding="utf-8")
            self.assertEqual(len(check.not_found_issues(self.dist, ORIGIN)), count, rules)
        for html in ('<meta name="robots" content="index, follow">', good + '<details data-analytics="G-LOCALTEST"></details>', good + f'<link rel="canonical" href="{ORIGIN}/404/">'):
            page.write_text(html, encoding="utf-8")
            self.assertEqual(len(check.not_found_issues(self.dist, None)), 1, html)

    def test_script_entry_point(self):
        out = io.StringIO()
        with patch.object(sys, "argv", ["公開前チェック.py", "--help"]), redirect_stdout(out), \
                self.assertRaises(SystemExit) as raised:
            runpy.run_path(str(HERE / "公開前チェック.py"), run_name="__main__")
        self.assertEqual(raised.exception.code, 0)
        self.assertIn("--origin", out.getvalue())


    def test_measurement_cli(self):
        with patch.object(check, "os") as system, patch.object(check, "required_routes", return_value={"/"}), \
                patch.object(check, "not_found_issues", return_value=[]), \
                patch.object(check, "verify", return_value=([], 1)) as verify:
            system.getenv.return_value = "G-ENV"
            self.assertEqual(self.call_main("--measurement-id", "G-TEST")[0], 0)
            self.assertIsNone(verify.call_args.kwargs["measurement_id"])
            self.assertEqual(self.call_main("--origin", ORIGIN, "--ga4-measurement-id", "G-TEST")[0], 0)
            self.assertEqual(verify.call_args.kwargs["measurement_id"], "G-TEST")
            system.getenv.assert_not_called()
            self.assertEqual(self.call_main("--origin", ORIGIN)[0], 0)
            system.getenv.assert_called_once_with("GA4_MEASUREMENT_ID")
            self.assertEqual(verify.call_args.kwargs["measurement_id"], "G-ENV")
            system.getenv.return_value = None
            self.assertEqual(self.call_main("--origin", ORIGIN)[0], 0)
            self.assertIsNone(verify.call_args.kwargs["measurement_id"])

if __name__ == "__main__":
    unittest.main()
