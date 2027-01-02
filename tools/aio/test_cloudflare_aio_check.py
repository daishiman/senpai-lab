from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
from io import BytesIO, StringIO
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.response import addinfourl

from cloudflare_aio_check import (
    ADMIN_PATHS, API_PATHS, NoRedirect, Response, content_signals_ok, fetch,
    main, private_response_ok, public_response_ok, robots_content_signals, verify,
)


ORIGIN = "https://senpai-lab.com"
SIGNALS = "search=yes, ai-input=yes"


def response(status=200, mime="text/html", body="senpai-lab", **headers):
    metadata = Message()
    for name, value in headers.items():
        metadata[name.replace("_", "-")] = value
    return Response(status, mime, metadata, body)


class CloudflareAioCheckTest(unittest.TestCase):
    def test_http_fetch_requests_public_content_and_decodes_response(self):
        headers = Message()
        headers['Content-Type'] = 'text/markdown; charset=utf-8'
        with patch('cloudflare_aio_check.build_opener') as opener:
            opener.return_value.open.return_value = addinfourl(
                BytesIO(b'# senpai-lab\xff'), headers, ORIGIN + '/', 200)
            actual = fetch(ORIGIN, '/', 'text/markdown')
            self.assertEqual((actual.status, actual.mime, actual.body),
                             (200, 'text/markdown', '# senpai-lab\ufffd'))
            self.assertIsInstance(opener.call_args.args[0], NoRedirect)
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, ORIGIN + '/')
            self.assertEqual(request.get_method(), 'GET')
            self.assertEqual(request.get_header('Accept'), 'text/markdown')
            self.assertEqual(request.get_header('Accept-encoding'), 'identity')
            self.assertEqual(opener.return_value.open.call_args.kwargs['timeout'], 10)

    def test_http_fetch_denial_keeps_metadata_without_reading_private_body(self):
        headers = Message()
        headers['Cache-Control'] = 'no-store'
        body = BytesIO(b'private response')
        body.read = Mock(side_effect=AssertionError('private response body read'))
        error = HTTPError(ORIGIN + ADMIN_PATHS[0], 403, 'Forbidden', headers, body)
        with patch('cloudflare_aio_check.build_opener') as opener:
            opener.return_value.open.side_effect = error
            actual = fetch(ORIGIN, ADMIN_PATHS[0], 'text/markdown', read_body=False)
        self.assertEqual((actual.status, actual.mime, actual.body), (403, '', ''))
        self.assertEqual(actual.headers['Cache-Control'], 'no-store')
        body.read.assert_not_called()
        self.assertTrue(body.closed)

    def test_http_fetch_limits_response_size_and_propagates_transport_error(self):
        with patch('cloudflare_aio_check.MAX_BODY', 4), patch('cloudflare_aio_check.build_opener') as opener:
            opener.return_value.open.return_value = addinfourl(BytesIO(b'12345'), Message(), ORIGIN, 200)
            with self.assertRaisesRegex(ValueError, '容量'):
                fetch(ORIGIN, '/', 'text/html')
            opener.return_value.open.side_effect = URLError('connection failed')
            with self.assertRaises(URLError):
                fetch(ORIGIN, '/', 'text/html')

    def test_public_and_private_response_boundaries(self):
        for value in (response(503), response(mime='text/plain'), response(body=' '),
                      response(X_Robots_Tag='noindex, noarchive')):
            self.assertFalse(public_response_ok(value, 'text/html', ORIGIN))
        self.assertTrue(public_response_ok(response(X_Robots_Tag='index, follow'), 'text/html', ORIGIN))
        alias = 'https://senpai-lab.pages.dev'
        for value, allowed in (('noindex', True), ('noindex, noindex', True), ('noindex, nosnippet', False), ('none', False)):
            self.assertEqual(public_response_ok(response(X_Robots_Tag=value), 'text/html', alias), allowed)
            self.assertFalse(public_response_ok(response(X_Robots_Tag=value), 'text/html', ORIGIN))
        for path in ADMIN_PATHS:
            self.assertFalse(private_response_ok(ORIGIN, path, response()))
            self.assertFalse(private_response_ok(ORIGIN, path, response(302, Location=path)))
        path, other = ADMIN_PATHS
        for target in (other, ORIGIN + other):
            self.assertTrue(private_response_ok(ORIGIN, path, response(301, Location=target)))
        for target in (ORIGIN + other + '?secret=example', 'http://senpai-lab.com' + other,
                       'https://user@senpai-lab.com' + other, ORIGIN + '/unrelated',
                       'https://example.cloudflareaccess.com/unrelated'):
            self.assertFalse(private_response_ok(ORIGIN, path, response(302, Location=target)))

    def test_public_html_and_private_denial_pass_before_markdown_is_enabled(self):
        calls = []

        def fetch(origin, path, accept, *, read_body=True):
            calls.append((path, accept, read_body))
            if path == "/robots.txt":
                return response(mime="text/plain", body=f"User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\nContent-signal: {SIGNALS}\nSitemap: {origin}/sitemap.xml\n")
            if path in ADMIN_PATHS:
                return response(403, body="")
            if path in API_PATHS:
                return response(405, "application/json", "", Cache_Control="no-store", X_Robots_Tag="noindex, nofollow, noarchive")
            return response(Content_Signal=SIGNALS)

        self.assertTrue(all(ok for ok, _ in verify(ORIGIN, fetcher=fetch)))
        self.assertTrue(all(not read_body for path, _, read_body in calls if path in ADMIN_PATHS + API_PATHS))
        self.assertFalse(any(path.startswith("/.well-known/search") for path, _, _ in calls))
        self.assertFalse(all(ok for ok, _ in verify(ORIGIN, require_markdown=True, fetcher=fetch)))

    def test_pages_alias_keeps_the_canonical_sitemap_of_the_production_domain(self):
        alias = 'https://senpai-lab.pages.dev'
        def fixture(sitemap_origin):
            def get(origin, path, accept, *, read_body=True):
                if path == '/robots.txt':
                    return response(mime='text/plain', body=f"User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\nContent-signal: {SIGNALS}\nSitemap: {sitemap_origin}/sitemap.xml")
                if path in ADMIN_PATHS:
                    return response(403, body='')
                if path in API_PATHS:
                    return response(405, 'application/json', '', Cache_Control='no-store', X_Robots_Tag='noindex')
                return response(Content_Signal=SIGNALS)
            return get
        for request_origin in (ORIGIN, alias):
            self.assertTrue(all(ok for ok, _ in verify(request_origin, fetcher=fixture(ORIGIN))))
            self.assertEqual(sum(not ok for ok, _ in verify(request_origin, fetcher=fixture(alias))), 1)

    def test_markdown_and_search_validate_discovery_variant_and_private_exclusion(self):
        def fetch(origin, path, accept, *, read_body=True):
            if path == "/robots.txt":
                return response(mime="text/plain", body=f"User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\nContent-signal: {SIGNALS}\nSitemap: {origin}/sitemap.xml")
            if path in ADMIN_PATHS:
                return response(302, body="", Location="https://example.cloudflareaccess.com/cdn-cgi/access/login/?credential=example")
            if path in API_PATHS:
                return response(405, "application/json", "", Cache_Control="no-store", X_Robots_Tag="noindex, nofollow, noarchive")
            if path.startswith("/.well-known/search?"):
                return response(mime="text/markdown", body=f"AIによる業務の仕組み化 {origin}/services/workflows/")
            if accept == "text/markdown":
                return response(mime="text/markdown", body="# senpai-lab", Vary="Accept-Encoding, Accept", Content_Signal=SIGNALS)
            return response(body=f'<meta name="agent:endpoint" content="{origin}/.well-known/search?q={{query}}">', Content_Signal=SIGNALS)

        self.assertTrue(all(ok for ok, _ in verify(ORIGIN, require_markdown=True, search=True, fetcher=fetch)))
        self.assertFalse(private_response_ok(ORIGIN, ADMIN_PATHS[0], response(403, "text/markdown")))
        self.assertFalse(private_response_ok(ORIGIN, API_PATHS[0], response(200, "application/json")))
        self.assertFalse(private_response_ok(ORIGIN, API_PATHS[0], response(405, "application/json")))
        self.assertFalse(private_response_ok(ORIGIN, API_PATHS[0], response(405, "application/json", Cache_Control="no-store")))
        self.assertFalse(private_response_ok(ORIGIN, ADMIN_PATHS[0], response(302, Location="https://outside.example/login")))
        self.assertTrue(private_response_ok(ORIGIN, ADMIN_PATHS[0], response(303, Location="/admin/login/", Cache_Control="no-store", X_Robots_Tag="noindex")))
        self.assertFalse(private_response_ok(ORIGIN, ADMIN_PATHS[0], response(303, Location="/admin/login/")))
        self.assertFalse(private_response_ok(ORIGIN, ADMIN_PATHS[0], response(303, Location="/admin/login/", Cache_Control="no-store")))

    def test_content_signals_grant_search_and_ai_input_without_specifying_training(self):
        self.assertTrue(content_signals_ok(["ai-input=yes", "search=yes"]))
        self.assertTrue(content_signals_ok(robots_content_signals("#Content-signal: ai-train=yes\nContent-Signal: ai-input=yes, search=yes")))
        for values in ([], ["search=yes"], ["search=yes, ai-input=no"], [SIGNALS + ", ai-train=yes"], [SIGNALS, "search=no"]):
            self.assertFalse(content_signals_ok(values))

    def test_verify_rejects_unknown_origin_and_reports_unusable_public_variants(self):
        fetcher = Mock()
        with self.assertRaisesRegex(ValueError, 'HTTPSオリジン'):
            verify('https://outside.example', fetcher=fetcher)
        fetcher.assert_not_called()

        def variants(origin, path, accept, *, read_body=True):
            if path == '/robots.txt':
                return response(mime='text/plain', body=f'User-agent: *\nDisallow: /\nSitemap: {origin}/sitemap.xml')
            if path in ADMIN_PATHS + API_PATHS:
                return response(200, 'text/markdown', 'private content')
            if path.startswith('/.well-known/search?'):
                return response(mime='text/markdown', body=f'{origin}/admin/analytics/')
            if accept == 'text/markdown':
                return response(mime='text/markdown', body='# senpai-lab', Content_Signal=SIGNALS)
            return response(Content_Signal='ai-train=yes')

        results = verify(ORIGIN, require_markdown=True, search=True, fetcher=variants)
        failures = [detail for ok, detail in results if not ok]
        self.assertEqual(len(failures), len(results) - 2)
        for description in ('Content-Signal', 'Markdown', 'robots.txt', '非公開応答', 'エンドポイント案内', '非公開URL混入'):
            self.assertTrue(any(description in detail for detail in failures), description)

    def test_main_reports_check_results_and_errors_without_sensitive_details(self):
        arguments = ['cloudflare_aio_check.py', '--origin', ORIGIN, '--require-markdown', '--search']
        with patch('sys.argv', arguments), patch('cloudflare_aio_check.verify') as verifier:
            for results, status in (([(True, '公開確認')], 0), ([(False, '公開確認')], 1)):
                verifier.return_value = results
                stdout = StringIO()
                with redirect_stdout(stdout):
                    self.assertEqual(main(), status)
                self.assertIn('OK 公開確認' if status == 0 else '要確認 公開確認', stdout.getvalue())
                verifier.assert_called_with(ORIGIN, require_markdown=True, search=True)
            verifier.side_effect = URLError('sensitive Location value')
            stderr = StringIO()
            with redirect_stderr(stderr):
                self.assertEqual(main(), 1)
            self.assertIn('URLError', stderr.getvalue())
            self.assertNotIn('sensitive Location value', stderr.getvalue())
