from email.message import Message
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

from verify_deployed import asset_content_types, main, read_response, robots_blocked, verify, verify_not_found, verify_response


class VerifyDeployedTest(unittest.TestCase):
    origin = "https://example.invalid"

    def response(self, url, body, mime="text/html", robots=None):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status = 200
        response.geturl.return_value = url
        response.read.return_value = body
        response.headers = Message()
        response.headers["Content-Type"] = mime
        if robots:
            response.headers["X-Robots-Tag"] = robots
        return response

    @patch('verify_deployed.build_opener')
    def test_refuses_oversized_truncated_and_untyped_responses(self, opener):
        url = self.origin + '/'
        for body, mime, length, message in ((b'12345', 'text/html', None, '容量'),
                                            (b'12', 'text/html', '4', '長さ'),
                                            (b'12', None, '2', 'Content-Type')):
            response = self.response(url, body)
            if mime is None:
                del response.headers['Content-Type']
            if length is not None:
                response.headers['Content-Length'] = length
            opener.return_value.open.return_value = response
            with self.assertRaisesRegex(ValueError, message):
                read_response(url, 4)
        self.assertEqual(asset_content_types('favicon.ico'), {'image/vnd.microsoft.icon', 'image/x-icon'})

    def test_cli_refuses_missing_build_or_non_https_origin(self):
        with TemporaryDirectory() as tmp:
            with patch.object(sys, 'argv', ['verify', '--dist', tmp, '--origin', self.origin]):
                self.assertEqual(main(), 1)
            with patch.object(sys, 'argv', ['verify', '--dist', tmp, '--origin', 'http://example.invalid']), self.assertRaises(SystemExit):
                main()


    @patch("verify_deployed.build_opener")
    def test_checks_all_pages_robots_sitemap_and_assets(self, opener):
        with TemporaryDirectory() as directory:
            dist = Path(directory)
            files = {"robots.txt": ("/robots.txt", "text/plain"),
                     "sitemap.xml": ("/sitemap.xml", "text/xml"),
                     "rss.xml": ("/rss.xml", "application/rss+xml"),
                     "release-check.txt": ("/release-check.txt", "text/plain"),
                     "build-info.json": ("/build-info.json", "application/json"),
                     "index.html": ("/", "text/html"),
                     "services/workflows/index.html": ("/services/workflows/", "text/html"),
                     "contact/index.html": ("/contact/", "text/html"),
                     "articles/item/index.html": ("/articles/item/", "text/html"),
                     "_astro/main.js": ("/_astro/main.js", "application/javascript"),
                     "_astro/chunk.js": ("/_astro/chunk.js", "text/javascript"),
                     "_astro/main.css": ("/_astro/main.css", "text/css"),
                     "favicon.svg": ("/favicon.svg", "image/svg+xml"),
                     "images/logo.svg": ("/images/logo.svg", "image/svg+xml"),
                     "images/sub/photo.webp": ("/images/sub/photo.webp", "image/webp")}
            responses = {}
            for file, (route, mime) in files.items():
                path = dist / file
                path.parent.mkdir(parents=True, exist_ok=True)
                body = b"\x00\xff" + file.encode() if mime.startswith("image/") else file.encode()
                path.write_bytes(body)
                responses[self.origin + route] = self.response(self.origin + route, body, mime)
                if mime == 'text/html':
                    responses[self.origin + route].headers['Content-Signal'] = 'search=yes, ai-input=yes'
            (dist / '_headers').write_text('/*\n  Content-Signal: search=yes, ai-input=yes\n')
            (dist / '404.html').write_bytes(b'guidance')
            missing = self.origin + '/release-check-missing-page/'

            def fetch(request, **kwargs):
                if request.full_url == missing:
                    raise HTTPError(missing, 404, 'not found', {}, BytesIO(b'guidance'))
                return responses[request.full_url]
            opener.return_value.open.side_effect = fetch
            verify(dist, self.origin)
            del responses[self.origin + '/'].headers['Content-Signal']
            with self.assertRaisesRegex(ValueError, 'Content-Signal'):
                verify(dist, self.origin)
        self.assertEqual({call.args[0].full_url for call in opener.return_value.open.call_args_list}, {*responses, missing})

    @patch("verify_deployed.build_opener")
    def test_missing_urls_must_return_the_guidance_page_with_404(self, opener):
        guidance = b"<html><body>not found</body></html>"
        url = self.origin + "/release-check-missing-page/"
        fetch = opener.return_value.open
        fetch.side_effect = HTTPError(url, 404, "not found", {}, BytesIO(guidance))
        verify_not_found(self.origin, guidance)
        for response in (HTTPError(url, 404, "not found", {}, BytesIO(b"other")),
                         HTTPError(url, 500, "error", {}, BytesIO(guidance)), URLError("offline")):
            fetch.side_effect = response
            with self.assertRaises(ValueError):
                verify_not_found(self.origin, guidance)
        fetch.side_effect = None
        fetch.return_value = self.response(url, guidance)
        with self.assertRaisesRegex(ValueError, "HTTP 200"):
            verify_not_found(self.origin, guidance)

    def test_only_the_hosting_alias_may_be_noindex(self):
        for value, allowed in (("noindex", True), ("noindex, NOINDEX", True), ("noindex, nosnippet", False), ("none", False)):
            self.assertEqual(robots_blocked("https://senpai-lab.pages.dev", [value]), not allowed)
            self.assertTrue(robots_blocked("https://senpai-lab.com", [value]))

    @patch("verify_deployed.build_opener")
    def test_rejects_missing_corrupt_and_wrong_type_assets(self, opener):
        with TemporaryDirectory() as directory:
            dist = Path(directory)
            (dist / "_astro").mkdir()
            (dist / "images").mkdir()
            files = {"index.html": ("/", "text/html"), "robots.txt": ("/robots.txt", "text/plain"),
                     "sitemap.xml": ("/sitemap.xml", "text/xml"), "_astro/main.js": ("/_astro/main.js", "text/javascript"),
                     "rss.xml": ("/rss.xml", "application/rss+xml"),
                     "_astro/main.css": ("/_astro/main.css", "text/css"), "images/photo.webp": ("/images/photo.webp", "image/webp")}
            responses = {}
            for file, (route, mime) in files.items():
                body = file.encode()
                (dist / file).write_bytes(body)
                responses[self.origin + route] = self.response(self.origin + route, body, mime)

            def fetch(request, **kwargs):
                response = responses[request.full_url]
                if isinstance(response, HTTPError):
                    raise response
                return response
            opener.return_value.open.side_effect = fetch
            for file in ("_astro/main.js", "_astro/main.css", "images/photo.webp", "rss.xml"):
                route, mime = files[file]
                asset_url = self.origin + route
                original = responses[asset_url]
                for response in (
                    HTTPError(asset_url, 404, "not found", {}, None),
                    self.response(asset_url, b"corrupt", mime),
                    self.response(asset_url, file.encode(), "text/html"),
                ):
                    responses[asset_url] = response
                    with self.assertRaisesRegex(ValueError, route):
                        verify(dist, self.origin)
                responses[asset_url] = original

    @patch("verify_deployed.build_opener")
    def test_rejects_noindex_header_stale_page_and_redirect(self, opener):
        url = self.origin + "/contact/"
        fetch = opener.return_value.open
        for response in (
            self.response(url, b"new", robots="googlebot: NOINDEX"),
            self.response(url, b"new", robots="none"),
            self.response(url, b"old"),
            self.response(url, b"new", mime="text/plain"),
            self.response(self.origin + "/", b"new"),
        ):
            fetch.return_value = response
            with self.assertRaises(ValueError):
                verify_response(self.origin, "/contact/", b"new", content_types={"text/html"})
        fetch.side_effect = HTTPError(url, 302, "redirect", {}, None)
        with self.assertRaises(ValueError):
            verify_response(self.origin, "/contact/", b"new", content_types={"text/html"})

    @patch("verify_deployed.build_opener")
    def test_accepts_only_the_cloudflare_analytics_insertion(self, opener):
        url = self.origin + "/contact/"
        expected = b"<html><body>new</body></html>"
        beacon = (b'<script type="module" src="https://static.cloudflareinsights.com/beacon.min.js/version123" '
                  b'integrity="sha512-' + b'A' * 86 + b'==" '
                  b'''data-cf-beacon='{"version":"2024.11.0","token":"''' + b'a' * 32 +
                  b'''","r":1,"spa":2}' crossorigin="anonymous"></script>\n''')
        injected = expected.replace(b"</body>", beacon + b"</body>")
        fetch = opener.return_value.open
        fetch.return_value = self.response(url, injected)
        verify_response(self.origin, "/contact/", expected, content_types={"text/html"})

        for body in (
            injected.replace(b"new", b"old"),
            injected.replace(b"static.cloudflareinsights.com", b"other.invalid"),
            injected.replace(b'crossorigin=', b'onload="alert(1)" crossorigin='),
            injected.replace(beacon, beacon + beacon),
            injected.replace(beacon, beacon + b"<script>alert(1)</script>"),
            expected.replace(b"<body>", b"<body>" + beacon),
            b"x" * (len(expected) + 2049),
        ):
            fetch.return_value = self.response(url, body)
            with self.subTest(body=body[:60]), self.assertRaises(ValueError):
                verify_response(self.origin, "/contact/", expected, content_types={"text/html"})

        fetch.return_value = self.response(url, injected, robots="noindex")
        with self.assertRaisesRegex(ValueError, "X-Robots-Tag"):
            verify_response(self.origin, "/contact/", expected, content_types={"text/html"})
        sitemap = self.origin + "/sitemap.xml"
        for robots, allowed in (("noindex", False), (None, True)):
            fetch.return_value = self.response(sitemap, b"<urlset/>", mime="application/xml", robots=robots)
            if allowed:
                verify_response(self.origin, "/sitemap.xml", b"<urlset/>", content_types={"application/xml"})
            else:
                with self.assertRaisesRegex(ValueError, "X-Robots-Tag"):
                    verify_response(self.origin, "/sitemap.xml", b"<urlset/>", content_types={"application/xml"})
        fetch.return_value = self.response(url, injected, mime="text/plain")
        with self.assertRaises(ValueError):
            verify_response(self.origin, "/contact/", expected, content_types={"text/plain"})
        fetch.return_value = self.response(url, injected.replace(beacon, beacon + beacon))
        with self.assertRaises(ValueError):
            verify_response(self.origin, "/contact/", injected, content_types={"text/html"})


if __name__ == "__main__":
    unittest.main()
