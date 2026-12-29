from datetime import datetime, timedelta, timezone
from http.client import IncompleteRead
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import public_checks as checks

SITE = json.loads((Path(__file__).resolve().parents[2] / "site/src/data/site.json").read_text(encoding="utf-8"))


class PublicChecksTest(unittest.TestCase):
    origin = "https://example.invalid"
    routes = {"/", "/contact/"}
    website = {"@type": "WebSite", "name": SITE["searchName"], "alternateName": [SITE["brand"], "example.invalid"], "url": origin + "/"}
    config = {"brand": "senpai-lab", "contact": {"formUrl": "https://forms.gle/example"}}

    def html(self, route, extra=""):
        title = f"senpai-lab {route}"
        entity = self.website if route == '/' else {'@type': 'WebPage', 'url': self.origin + route, 'description': '説明'}
        return (f'<title>{title}</title><meta name="description" content="説明">'
                '<details data-analytics="G-SAMPLE"></details>'
                f'<h1>見出し</h1><link rel="canonical" href="{self.origin + route}">'
                f'<meta property="og:url" content="{self.origin + route}">'
                f'<meta property="og:title" content="{title}">'
                '<meta property="og:description" content="説明"><meta property="og:locale" content="ja_JP">'
                f'<meta property="og:image" content="{self.origin}/logo.svg">'
                '<meta property="og:image:alt" content="ロゴ"><meta property="og:image:width" content="1">'
                '<meta property="og:image:height" content="1">'
                f'<meta property="og:site_name" content="{SITE["searchName"]}">'
                f'<script type="application/ld+json">{json.dumps(entity)}</script>'
                '<link rel="icon" href="/favicon.svg"><link rel="stylesheet" href="/style.css">'
                '<script src="/app.js"></script><a href="/contact/#form">連絡先</a>'
                '<a id="form" href="https://forms.gle/example">相談</a>' + extra).encode()

    def respond(self, url):
        route = url.removeprefix(self.origin)
        if route == "/robots.txt":
            return f"User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\nContent-signal: search=yes, ai-input=yes\nSitemap: {self.origin}/sitemap.xml\n".encode(), "text/plain", []
        if route == "/sitemap.xml":
            return ("<urlset>" + "".join(f"<url><loc>{self.origin + path}</loc></url>" for path in sorted(self.routes)) + "</urlset>").encode(), "text/xml", []
        if route in self.routes:
            return self.html(route), "text/html", []
        if route in {"/logo.svg", "/favicon.svg", "/background.svg"}:
            return b"<svg/>", "image/svg+xml", []
        if route == "/style.css":
            return b'body{background-image:url("/background.svg")}', "text/css", []
        if route == "/app.js":
            return b'import(`./late.js`)', "text/javascript", []
        if route == "/late.js":
            return b"export {}", "application/javascript", []
        raise ValueError(f"{route}: HTTP 404")

    @patch("public_checks.required_routes", return_value=routes)
    def test_healthy_and_all_referenced_assets_checked(self, _):
        with patch("public_checks.fetch", side_effect=self.respond) as fetch:
            result, activated = checks.public_check(self.origin, False, self.config)
        self.assertEqual((result.status, activated), ("ok", True), result.detail)
        self.assertTrue({self.origin + name for name in ("/favicon.svg", "/logo.svg", "/background.svg", "/late.js")} <= {call.args[0] for call in fetch.call_args_list})

    @patch("public_checks.required_routes", return_value=routes)
    def test_new_sitemap_page_is_checked_without_local_route_list_entry(self, _):
        self.routes = self.routes | {"/new-page/"}
        with patch("public_checks.fetch", side_effect=self.respond) as fetch:
            result, activated = checks.public_check(self.origin, False, self.config)
        self.assertEqual((result.status, activated), ("ok", True), result.detail)
        self.assertIn(self.origin + "/new-page/", {call.args[0] for call in fetch.call_args_list})

    @patch("public_checks.required_routes", return_value=routes)
    def test_new_url_must_use_the_same_single_ga4_tag_without_sending_a_view(self, _):
        path = "/new-page/"
        self.routes = self.routes | {path}
        for value in (b'', b'data-analytics="G-OTHER"', b'data-analytics="G-SAMPLE" data-analytics="G-SAMPLE"'):
            html = self.html(path).replace(b'data-analytics="G-SAMPLE"', value)
            with self.subTest(value=value), patch('public_checks.fetch', side_effect=lambda url: (html, 'text/html', [])
                                                 if url == self.origin + path else self.respond(url)):
                result, _ = checks.public_check(self.origin, False, self.config)
                self.assertIn('/new-page/ GA4', result.detail)

    @patch("public_checks.required_routes", return_value=routes)
    def test_partial_publication_does_not_mark_live(self, _):
        issues = {
            "/robots.txt": (b"User-agent: *\nAllow: /\nDisallow: /  # comment\n", "text/plain", []),
            "/logo.svg": (b"<html/>", "text/html", []),
            "/contact/": (self.html("/contact/", '<a href="/missing/">リンク切れ</a>'), "text/html", []),
            "/late.js": (b"<html/>", "text/html", []),
        }
        for path, response in issues.items():
            with self.subTest(path=path), patch("public_checks.fetch", side_effect=lambda url: response if url == self.origin + path else self.respond(url)):
                result, activated = checks.public_check(self.origin, False, self.config)
                self.assertEqual((result.status, activated), ("fail", False))
                self.assertEqual(checks.public_check(self.origin, True, self.config)[1], True)

    def test_empty_or_non_html_public_response_is_rejected(self):
        with patch('public_checks.read_response', return_value=(b'', 'text/html', [])), self.assertRaisesRegex(ValueError, '空'):
            checks.fetch(self.origin + '/')
        with patch('public_checks.fetch', return_value=(b'plain', 'text/plain', [])), self.assertRaises(ValueError):
            checks.public_page(self.origin, '/')

    @patch('public_checks.required_routes', return_value=routes)
    def test_wrong_brand_or_contact_target_does_not_mark_site_as_healthy(self, _):
        with patch('public_checks.fetch', side_effect=self.respond):
            self.assertEqual(checks.public_check(self.origin, False, {**self.config, 'brand': 'other'})[0].status, 'pending')
            self.assertEqual(checks.public_check(self.origin, True, {**self.config, 'contact': {'formUrl': 'https://example.invalid/other'}})[0].status, 'fail')

    @patch('public_checks.required_routes', return_value=routes)
    def test_sitemap_wrong_type_fails(self, _):
        with patch('public_checks.fetch', side_effect=lambda url: (b'wrong', 'text/plain', []) if url.endswith('sitemap.xml') else self.respond(url)):
            self.assertEqual(checks.public_check(self.origin, False, self.config)[0].status, 'fail')

    @patch("public_checks.required_routes", return_value=routes)
    def test_optional_support_amount_and_terms_are_checked(self, _):
        support = SITE["operationSupport"]
        config = {**self.config, "services": [{"slug": "example"}], "operationSupport": support}
        for amount, extra, expected in (
            (support["amount"], support["extra"], "ok"),
            (support["amount"] + 1, support["extra"], "fail"),
            (support["amount"], "", "fail"),
        ):
            contact = self.html("/contact/", f"<main>{amount:,}円。{extra}</main>")
            with self.subTest(amount=amount, extra=extra), patch("public_checks.fetch", side_effect=lambda url:
                    (contact, "text/html", []) if url == self.origin + "/contact/" else self.respond(url)):
                result, _ = checks.public_check(self.origin, True, config)
                self.assertEqual(result.status, expected, result.detail)
                if expected == "fail":
                    self.assertIn("/contact/", result.detail)

    def test_first_home_failure_and_live_failure_are_distinct(self):
        response = self.html("/", '<meta name="robots" content="max-snippet: 0">'), "text/html", []
        with patch("public_checks.fetch", return_value=response):
            self.assertEqual(checks.public_check(self.origin, False, self.config)[0].status, "pending")
            self.assertEqual(checks.public_check(self.origin, True, self.config)[0].status, "fail")
        response = self.html("/", '<title>重複</title>'), "text/html", []
        with patch("public_checks.fetch", return_value=response):
            self.assertEqual(checks.public_check(self.origin, True, self.config)[0].status, "fail")

    @patch("verify_deployed.build_opener")
    def test_interrupted_http_response_is_failure(self, opener):
        response = opener.return_value.open.return_value.__enter__.return_value
        response.status = 200
        response.geturl.return_value = self.origin + "/"
        response.read.side_effect = IncompleteRead(b"x", 2)
        result, activated = checks.public_check(self.origin, True, self.config)
        self.assertEqual((result.status, activated), ("fail", True))
        self.assertIn("IncompleteRead", result.detail)

    @patch("public_checks.required_routes", return_value=routes | {"/articles/missing/"})
    def test_missing_article_in_sitemap_is_failure(self, _):
        with patch("public_checks.fetch", side_effect=self.respond):
            result, activated = checks.public_check(self.origin, False, self.config)
        self.assertEqual((result.status, activated), ("fail", False))
        self.assertIn("必須ページ", result.detail)


class ReleasedConfigTest(unittest.TestCase):
    revision = "a" * 40

    def read(self, *results):
        """gh・git の応答を順に返し、設定と実行したコマンドを確かめる。"""
        responses = [result if isinstance(result, Exception) else subprocess.CompletedProcess([], result[0], result[1], "") for result in results]
        with patch("public_checks.subprocess.run", side_effect=responses) as run:
            config = checks.released_config("owner/repo")
        return config, [call.args[0][:2] for call in run.call_args_list]

    def runs(self, revision=None):
        return 0, json.dumps({"workflow_runs": [{"head_sha": revision or self.revision}]})

    def test_released_version_is_read_and_fetched_only_when_missing(self):
        show, api, fetch = ("git", "show"), ("gh", "api"), ("git", "fetch")
        self.assertEqual(self.read(self.runs(), (0, '{"brand": "配信済み"}')), ({"brand": "配信済み"}, [api, show]))
        self.assertEqual(self.read(self.runs(), (128, ""), (0, ""), (0, '{"brand": "配信済み"}')),
                         ({"brand": "配信済み"}, [api, show, fetch, show]))

    def test_unknown_released_version_is_not_guessed(self):
        cases = {
            "読取失敗": [(1, "")],
            "配信なし": [(0, '{"workflow_runs": []}')],
            "版の形式": [self.runs("--output=x")],
            "取得失敗": [self.runs(), (128, ""), (1, "")],
            "取得後も不明": [self.runs(), (128, ""), (0, ""), (128, "")],
            "設定の破損": [self.runs(), (0, "{")],
            "設定の形式": [self.runs(), (0, "[]")],
            "時間切れ": [subprocess.TimeoutExpired("gh", 30)],
        }
        for name, results in cases.items():
            with self.subTest(name):
                config, commands = self.read(*results)
                self.assertIsNone(config)
                self.assertEqual(len(commands), len(results))
        with patch("public_checks.subprocess.run") as run:
            self.assertIsNone(checks.released_config(None))
        run.assert_not_called()


class GithubChecksTest(unittest.TestCase):
    def response(self, data):
        return subprocess.CompletedProcess([], 0, json.dumps({"workflow_runs": data} if isinstance(data, list) else data), "")

    def enabled_workflows(self):
        return self.response({"workflows": [{"path": f".github/workflows/{name}", "state": "active"}
                                            for name in ("publishing-refresh.yml",)]})

    def scheduled(self, hours=0, conclusion="success", status="completed"):
        return self.response([{"status": status, "conclusion": conclusion,
                               "created_at": (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()}])

    def test_fresh_and_stale_scheduled_runs(self):
        for hours, expected in ((0, "ok"), (48, "fail")):
            responses = [self.enabled_workflows(), self.response({"value": "true"}), self.scheduled(hours), self.response([]), self.response([])]
            with patch("public_checks.subprocess.run", side_effect=responses) as gh:
                result = checks.github_check("repo/example")
                self.assertEqual(result.status, expected)
                for call, event in zip(gh.call_args_list[2:], ("schedule", "push", "workflow_dispatch")):
                    self.assertEqual(call.args[0], ["gh", "api", f"repos/repo/example/actions/workflows/publishing-refresh.yml/runs?branch=main&event={event}&per_page=1"])

    def test_latest_main_push_or_dispatch_failure_is_not_hidden_by_daily_success(self):
        success = self.scheduled(hours=2)
        failure = self.scheduled(conclusion='failure')
        for event, push, dispatch in (("push", failure, self.response([])), ("workflow_dispatch", self.response([]), failure)):
            with self.subTest(event=event), patch("public_checks.subprocess.run", side_effect=[self.enabled_workflows(), self.response({"value": "true"}), success, push, dispatch]):
                result = checks.github_check("repo/example")
                self.assertEqual(result.status, 'fail')
                self.assertIn(f'最新main（{event}） 終了結果 failure', result.detail)
                self.assertIn('日次配信 成功確認', result.detail)

    def test_newer_success_recovers_latest_main_but_daily_freshness_is_independent(self):
        for daily_hours, expected in ((1, 'ok'), (48, 'fail')):
            responses = [self.enabled_workflows(), self.response({"value": "true"}), self.scheduled(hours=daily_hours), self.scheduled(hours=2, conclusion='failure'), self.scheduled()]
            with self.subTest(daily_hours=daily_hours), patch("public_checks.subprocess.run", side_effect=responses):
                result = checks.github_check("repo/example")
                self.assertEqual(result.status, expected)
                self.assertIn('最新main（workflow_dispatch） 成功確認', result.detail)

    def test_stalled_latest_main_runs_and_disabled_workflow(self):
        workflow_disabled = self.response({'workflows': [{'path': '.github/workflows/publishing-refresh.yml', 'state': 'disabled_manually'}]})
        with patch("public_checks.subprocess.run", side_effect=[workflow_disabled, self.response({"value": "true"})]):
            self.assertEqual(checks.github_check("repo/example").status, 'fail')
        for hours, expected in ((0.1, 'pending'), (1, 'fail')):
            with self.subTest(hours=hours), patch("public_checks.subprocess.run", side_effect=[self.enabled_workflows(), self.response({"value": "true"}), self.scheduled(hours=2), self.scheduled(hours=hours, status='in_progress'), self.response([])]):
                self.assertEqual(checks.github_check("repo/example").status, expected)

    def test_setting_waiting_and_previously_active_failure(self):
        with patch("public_checks.subprocess.run", side_effect=[self.enabled_workflows(), self.response({"value": "false"}), self.response([]), self.response([])]) as gh:
            self.assertEqual(checks.github_check("repo/example").status, "pending")
            self.assertTrue(all('event=schedule' not in call.args[0][-1] for call in gh.call_args_list[2:]))
        with patch("public_checks.subprocess.run", side_effect=[self.enabled_workflows(), self.response({"value": "false"}), self.scheduled(conclusion='failure'), self.response([])]):
            result = checks.github_check("repo/example")
            self.assertEqual(result.status, "fail")
            self.assertIn('本番配信の有効化待ち', result.detail)
            self.assertIn('最新main（push） 終了結果 failure', result.detail)
        with patch("public_checks.subprocess.run", return_value=subprocess.CompletedProcess([], 1, "", "error")):
            self.assertEqual(checks.github_check("repo/example").status, "pending")
            self.assertEqual(checks.github_check("repo/example", previously_active=True).status, "fail")

    def test_missing_disabled_failed_and_running_workflows(self):
        self.assertEqual(checks.github_check('').status, 'pending')
        cases = [
            ([self.response({'workflows': []})], 'pending'),
            ([self.enabled_workflows(), subprocess.CompletedProcess([], 1, '', 'error')], 'pending'),
            ([self.enabled_workflows(), self.response({'value': 'true'}), self.response([]), self.scheduled(), self.response([])], 'pending'),
            ([self.enabled_workflows(), self.response({'value': 'true'}), self.scheduled(status='in_progress'), self.scheduled(), self.response([])], 'pending'),
            ([self.enabled_workflows(), self.response({'value': 'true'}), self.scheduled(conclusion='failure'), self.scheduled(), self.response([])], 'fail'),
            ([self.enabled_workflows(), self.response({'value': 'true'}), subprocess.CompletedProcess([], 1, '', 'error'), self.scheduled(), self.response([])], 'fail'),
            ([self.enabled_workflows(), self.response({'value': 'true'}), self.response([]), self.response([]), self.response([])], 'pending'),
        ]
        for responses, expected in cases:
            with self.subTest(expected=expected), patch('public_checks.subprocess.run', side_effect=responses):
                self.assertEqual(checks.github_check('owner/repo').status, expected)


if __name__ == "__main__":
    unittest.main()
