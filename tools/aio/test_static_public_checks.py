import unittest

from 公開前チェック import Page, required_routes, robots_issues, service_content_issues, sitemap_urls


class StaticPublicChecksTest(unittest.TestCase):
    def test_service_intent_and_evidence_are_visible_in_service_heading(self):
        service = {"slug": "workflows", "headline": "AIハーネス構築・\n業務自動化支援"}
        route = "/services/workflows/"
        sections = ''.join(f'<section id="{id}"></section>' for id in ("scenarios", "support", "approach", "deliverables", "cases", "agreement", "related"))
        view = '<h1><span>AIハーネス構築・</span><span>業務自動化支援</span></h1><a href="/contact/">相談</a><a href="#cases">公開資料</a>' + sections
        self.assertFalse(service_content_issues({route: Page(view)}, [service]))
        self.assertTrue(service_content_issues({route: Page(view.replace("AIハーネス構築・", "一般的な見出し"))}, [service]))
        self.assertTrue(service_content_issues({route: Page(view.replace('href="#cases"', 'href="#related"'))}, [service]))

    def test_required_routes_include_article_pages(self):
        self.assertIn("/articles/ai-harness-design/", required_routes())
        self.assertTrue({"/works/akashi-ai-lab/", "/works/hyogo-ai/", "/works/practice/"} <= required_routes())

    def test_required_routes_include_all_activity_pages(self):
        self.assertTrue({"/works/hyogo-ai/", "/works/akashi-ai-lab/", "/works/practice/"} <= required_routes())

    def test_generated_prices_are_checked_against_the_service_data(self):
        price = {"name": "手順づくり", "amount": 300000, "unit": "month", "tax": "exclusive", "minimumMonths": 3}
        service = {"slug": "workflows", "prices": [price]}
        card = '<ul class="service-pricing"><li>手順づくり<strong>300,000円〜</strong>／月（税抜）<p>最低契約期間 3か月</p><ul><li>指示と資料</li><li>確認手順</li></ul></li></ul>'
        self.assertFalse(service_content_issues({"/services/": Page(card)}, [service]))
        self.assertTrue(service_content_issues({"/services/": Page(card.replace("300,000円", "800,000円"))}, [service]))
        self.assertTrue(service_content_issues({"/services/": Page(card.replace("（税抜）", "（税込）"))}, [service]))
        self.assertTrue(service_content_issues({"/services/": Page(card.replace("（税抜）", "（税抜）税込330,000円〜"))}, [service]))
        self.assertTrue(service_content_issues({"/services/": Page("")}, [service]))

    def test_project_price_uses_a_starting_amount_without_a_time_unit(self):
        price = {"name": "AI導入・業務改善支援", "amount": 200000, "unit": "project", "tax": "unspecified"}
        service = {"slug": "ai-adoption", "prices": [price]}
        card = '<ul class="service-pricing"><li>AI導入・業務改善支援<strong>200,000円〜</strong><p>税の扱いは見積もり時にご案内</p></li></ul>'
        self.assertFalse(service_content_issues({"/services/": Page(card)}, [service]))
        self.assertTrue(service_content_issues({"/services/": Page(card.replace("200,000円", "50,000円"))}, [service]))

    def test_common_contract_period_is_scoped_to_its_price_group(self):
        first = {"name": "手順づくり", "amount": 300000, "unit": "month", "tax": "exclusive", "minimumMonths": 3}
        second = {**first, "name": "機能連携", "amount": 600000}
        cards = '<p class="common-plan-term">共通の最低契約期間 3か月</p><ul class="service-pricing"><li>手順づくり300,000円〜／月（税抜）</li><li>機能連携600,000円〜／月（税抜）</li></ul>'
        service = {"slug": "workflows", "prices": [first, second]}
        self.assertFalse(service_content_issues({"/services/": Page(cards)}, [service]))
        self.assertTrue(service_content_issues({"/services/": Page(cards.replace("3か月", "4か月"))}, [service]))
        other = '<ul class="service-pricing"><li>手順づくり300,000円〜／月（税抜）</li></ul>'
        self.assertTrue(service_content_issues({"/services/": Page(cards + other)}, [service, {"slug": "other", "prices": [first]}]))

    def test_robots_directives_normalized_and_root_block_detected(self):
        origin = "https://example.invalid"
        allowed = f"USER-AGENT: *\nAllow: /  # all\nDisallow: /admin\nDisallow: /api\nSitemap: {origin}/sitemap.xml\n"
        self.assertFalse(robots_issues(allowed, origin))
        self.assertTrue(robots_issues(allowed + "dISAllow : /  # blocked\n", origin))
        self.assertTrue(robots_issues(allowed.replace("Disallow: /api\n", ""), origin))
        self.assertTrue(robots_issues(allowed.replace("Disallow: /api", "Disallow: /api/"), origin))
        self.assertTrue(robots_issues(allowed.replace("Disallow: /api", "User-agent: Cloudflare-AI-Search\nDisallow: /api"), origin))

    def test_duplicate_or_incomplete_sitemap_rejected(self):
        for xml in ("<sitemapindex/>", "<urlset><url/></urlset>", "<urlset><url><loc>/</loc></url><url><loc>/</loc></url></urlset>"):
            with self.assertRaises(ValueError):
                sitemap_urls(xml)


if __name__ == "__main__":
    unittest.main()
