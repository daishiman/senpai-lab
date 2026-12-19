import unittest

from 公開前チェック import required_routes, robots_issues, sitemap_urls


class StaticPublicChecksTest(unittest.TestCase):
    def test_required_routes_include_article_pages(self):
        self.assertIn("/articles/ai-harness-design/", required_routes())
        self.assertTrue({"/works/akashi-ai-lab/", "/works/hyogo-ai/", "/works/practice/"} <= required_routes())

    def test_robots_directives_normalized_and_root_block_detected(self):
        origin = "https://example.invalid"
        allowed = f"USER-AGENT: *\nAllow: /  # all\nSitemap: {origin}/sitemap.xml\n"
        self.assertFalse(robots_issues(allowed, origin))
        self.assertTrue(robots_issues(allowed + "dISAllow : /  # blocked\n", origin))

    def test_duplicate_or_incomplete_sitemap_rejected(self):
        for xml in ("<sitemapindex/>", "<urlset><url/></urlset>", "<urlset><url><loc>/</loc></url><url><loc>/</loc></url></urlset>"):
            with self.assertRaises(ValueError):
                sitemap_urls(xml)


if __name__ == "__main__":
    unittest.main()
