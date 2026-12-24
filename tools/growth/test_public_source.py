from email.message import Message
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import socket
from threading import Event, Thread
import time
import unittest
from unittest.mock import Mock, patch

import public_source as p


BODY = '<html><head><title>支援サービス</title><script>秘密</script></head><body><h1>対象</h1><p>' + '中小企業向けの支援です。' * 30 + '</p></body></html>'


def headers(kind='text/html; charset=utf-8', **extra):
    message = Message()
    message['Content-Type'] = kind
    for key, value in extra.items():
        message[key.replace('_', '-')] = value
    return message


def site(pages, seen=None):
    def send(url):
        if seen is not None:
            seen.append(url)
        return pages.get(url, (404, headers(), b''))
    return send


class PublicSourceTest(unittest.TestCase):
    def test_reads_visible_text_and_checks_robots_once_per_site(self):
        seen = []
        send = site({'https://a.example/one': (200, headers(), BODY.encode()), 'https://a.example/two': (200, headers(), BODY.encode())}, seen)
        permitted = p.robots_checker(send)
        result = p.fetch_text('https://a.example/one', permitted, send=send)
        self.assertTrue(result['text'].startswith('支援サービス\n対象\n中小企業向け'))
        self.assertNotIn('秘密', result['text'])
        p.fetch_text('https://a.example/two', permitted, send=send)
        self.assertEqual(seen.count('https://a.example/robots.txt'), 1)

    def test_robots_refusal_and_blocked_pages_are_not_retried(self):
        pages = {'https://a.example/robots.txt': (200, headers('text/plain'), b'User-agent: *\nDisallow: /private'),
                 'https://a.example/private': (200, headers(), BODY.encode()), 'https://a.example/blocked': (403, headers(), b''),
                 'https://a.example/short': (200, headers(), b'<p>short</p>'), 'https://a.example/image': (200, headers('image/png'), b'x' * 500),
                 'https://a.example/packed': (200, headers(Content_Encoding='gzip'), BODY.encode())}
        for name in ('private', 'blocked', 'short', 'image', 'packed'):
            with self.subTest(name), self.assertRaises(p.SourceUnavailable):
                p.fetch_text(f'https://a.example/{name}', send=site(pages))

    def test_temporary_failures_are_left_for_the_next_round(self):
        for status in (429, 503):
            with self.subTest(status), self.assertRaises(p.SourceRetry):
                p.fetch_text('https://a.example/x', send=site({'https://a.example/x': (status, headers(), b'')}))
        with self.assertRaises(p.SourceRetry):
            p.fetch_text('https://a.example/x', send=site({'https://a.example/robots.txt': (500, headers(), b'')}))

    def test_redirects_are_rechecked_and_bounded(self):
        moved = lambda target: (302, headers(Location=target), b'')
        result = p.fetch_text('https://a.example/x', send=site({'https://a.example/x': moved('/y'), 'https://a.example/y': (200, headers(), BODY.encode())}))
        self.assertEqual(result['url'], 'https://a.example/y')
        for target in ('http://[bad', 'http://bad host/', 'http://.a.example/', 'http://' + 'a' * 70 + '.example/', 'http://a\x7f.example/', 'ftp://a.example/', 'http://user:pass@a.example/', 'http://a.example:8080/', '/x'):
            with self.subTest(target), self.assertRaises(p.SourceUnavailable):
                p.fetch_text('https://a.example/x', send=site({'https://a.example/x': moved(target)}))
        with self.assertRaises(p.SourceUnavailable):
            p.follow('https://a.example/x', send=lambda url: (301, headers(), b''))

    def test_only_public_addresses_are_connected(self):
        row = lambda value: (socket.AF_INET, socket.SOCK_STREAM, 6, '', (value, 443))
        for addresses in (['127.0.0.1'], ['8.8.8.8', '192.168.0.1'], ['169.254.169.254'], []):
            with self.subTest(addresses), patch.object(socket, 'getaddrinfo', return_value=[row(value) for value in addresses]), \
                    patch.object(socket, 'create_connection') as connect, self.assertRaises(p.SourceUnavailable):
                p.public_connection(('a.example', 443))
            connect.assert_not_called()
        with patch.object(socket, 'getaddrinfo', return_value=[row('8.8.8.8')]), patch.object(socket, 'create_connection', return_value=Mock()) as connect:
            self.assertIs(p.public_connection(('a.example', 443)), connect.return_value)
            self.assertEqual(connect.call_args.args[0], ('8.8.8.8', 443))
        with patch.object(socket, 'getaddrinfo', side_effect=socket.gaierror), self.assertRaises(p.SourceRetry):
            p.public_connection(('a.example', 443))

    def test_slow_name_resolution_ends_within_the_limit(self):
        stop = Event()
        self.addCleanup(stop.set)
        with patch.object(socket, 'getaddrinfo', side_effect=lambda *args, **kwargs: stop.wait(10)), patch.object(p, 'TOTAL_SECONDS', 0.2):
            start = time.monotonic()
            with self.assertRaises(p.SourceRetry):
                p.request('http://a.example/')
            self.assertLess(time.monotonic() - start, 2)

    def test_compressed_responses_are_read_or_reported(self):
        packed = lambda body, kind='text/html': (200, headers(kind, Content_Encoding='gzip'), body)
        page = gzip.compress(BODY.encode())
        rules = gzip.compress('User-agent: *\nDisallow: /private'.encode())
        pages = {'https://a.example/robots.txt': packed(rules, 'text/plain'), 'https://a.example/x': packed(page),
                 'https://a.example/private': packed(page), 'https://a.example/cut': packed(page[:-12]),
                 'https://a.example/br': (200, headers(Content_Encoding='br'), page)}
        self.assertIn('中小企業向け', p.fetch_text('https://a.example/x', send=site(pages))['text'])
        for name in ('private', 'cut', 'br'):
            with self.subTest(name), self.assertRaises(p.SourceUnavailable):
                p.fetch_text(f'https://a.example/{name}', send=site(pages))
        # 規則が2つ目以降の圧縮データにあっても、禁止を見落とさない。
        split = gzip.compress(b'User-agent: *\n') + gzip.compress(b'Disallow: /private') + b'\0' * 8
        with self.assertRaisesRegex(p.SourceUnavailable, 'robots'):
            p.fetch_text('https://a.example/private', send=site({**pages, 'https://a.example/robots.txt': packed(split, 'text/plain')}))
        for body in (rules + b'x', rules * (p.MAX_MEMBERS + 1), b''):
            with self.subTest(len(body)), self.assertRaises(p.SourceUnavailable):
                p.fetch_text('https://a.example/x', send=site({**pages, 'https://a.example/robots.txt': packed(body, 'text/plain')}))
        with patch.object(p, 'MAX_BYTES', 100), self.assertRaises(p.SourceUnavailable):
            p.fetch_text('https://a.example/x', send=site(pages))

    def test_private_values_are_removed_and_public_addresses_remain(self):
        text = p.redact('HTTPS://user:pw@a.example/doc?token=abc#x）と b.example/?key=def、person@example.com。https://a.example/plain です')
        for value in ('user:pw', 'abc', 'def', 'person@example.com'):
            self.assertNotIn(value, text)
        self.assertIn('HTTPS://a.example/doc）と', text)
        self.assertIn('https://a.example/plain です', text)
        self.assertEqual(p.redacted({'n': 1, 'rows': ['a@b.example', None]}), {'n': 1, 'rows': ['［連絡先］', None]})

    def test_private_values_in_paths_and_phone_numbers_are_removed(self):
        token = 'Abc123SampleSecretToken999999999999'
        for text, secret in ((f'https://a.example/reset/{token}/ です', token), (f'a.example/files/{token}', token), ('https://a.example/invite/ab12cd34ef', 'ab12cd34ef'),
                             ('https://a.example/u/person%40example.com/', 'person'), ('person＠example.com', 'person'), ('電話090-0000-0000まで', '0000'),
                             ('TEL：03（0000）0000', '0000'), ('+81 90 0000 0000', '0000'), ('０９０－００００－００００', '００００'), ('0312345678', '12345'), ('TEL.078-000-1234', '1234'), ('TEL/078-000-1234', '1234'),
                             ('TEL・FAX=078-000-1234', '1234'), ('Phone078-000-1234', '1234'), ('078 - 000 - 1234', '1234'), ('078.000.1234', '1234'),
                             ('090.0000.1234', '1234'), ('+81 (0)78-000-1234', '1234'), ('電話：078（000）1234', '1234'),
                             ('https://auth.example.com/reset/ab12cd34', 'ab12cd34'), ('https://a.example/verify/48291034', '48291034')):
            with self.subTest(text):
                self.assertNotIn(secret, p.redact(text))
        for text in ('https://a.example/articles/9f86d081884c7d659a2feaa0c55ad015a3bf4f1b', 'https://a.example/how-to-reset/guide', '/services/ai-adoption/',
                     'https://www.nikkei.com/article/DGXZQOUC2200A0S6A220C2000000/', '2026-12-24T09:00:00+09:00', '月額0円、初期費用100,000円', '0.05 1200 3000',
                     'a.example/channel/UCabcdefghij0123456789XY', '〒673-0000',
                     'https://a.example/session/2026-ai-seminar', 'https://a.example/blog/password-reset/20260110', 'https://auth.example.com/guide-2026',
                     'https://a.example/session/2026年の研修案内', '2026-01-10', '営業 09:00-18:00', '会期 01-10-2026', '期間 01/10-01/20'):
            with self.subTest(text):
                self.assertEqual(p.redact(text), text)
        for path in ('/session/2026-ai-seminar', '/blog/password-reset/20260110'):
            with self.subTest(path):
                self.assertEqual(p.checked_url('https://a.example' + path).path, path)
        for path in (f'/reset/{token}', '/verify/ab12cd34', '/verify/550e8400-e29b-41d4-a716-446655440000', '/u/person%40example.com'):
            with self.subTest(path), self.assertRaises(p.SourceRefused):
                p.checked_url('https://a.example' + path)

    def test_long_text_is_processed_in_proportion_to_its_length(self):
        for text in ('a' * 400000, 'a@' * 200000, '0' * 400000, '0 ' * 200000, '/reset' * 60000, '/' * 400000, 'http://' * 60000, '&a' * 200000):
            with self.subTest(text[:8]):
                start = time.monotonic()
                p.redact(text)
                self.assertLess(time.monotonic() - start, 3)

    def test_ip_addresses_and_urls_with_private_values_are_refused(self):
        for url in ('https://8.8.8.8/', 'https://[2606:4700::1111]/', 'https://a.example/?token=x', 'https://a.example/?X-Amz-Signature=x',
                    'https://a.example/?email=x', 'https://a.example/?to=someone@example.com', 'https://a.example/?key=' + 'a1' * 20,
                    'https://a.example/?sessionid=1'):
            with self.subTest(url), self.assertRaises(p.SourceUnavailable):
                p.checked_url(url)
            with self.subTest('転送先 ' + url), self.assertRaises(p.SourceUnavailable):
                p.fetch_text('https://a.example/x', send=site({'https://a.example/x': (302, headers(Location=url), b'')}))
        for url in ('https://a.example/item?code=12&page=2', 'https://a.example/?utm_source=openai', 'https://a.example/?q=AI%20活用&key=news'):
            with self.subTest(url):
                self.assertEqual(p.checked_url(url).hostname, 'a.example')

    def test_robots_uses_the_most_specific_rule(self):
        text = ('\ufeffUser-agent: other\nDisallow: /\n\nUser-agent: *\nUser-agent: another\nAllow: /shop/open\nDisallow: /shop/\nDisallow: /*.pdf$\n'
                'Disallow: /*?print=\nDisallow:\nDisallow: /%E7%A7%98 # 注記\n')
        permitted = p.robots_checker(site({'https://a.example/robots.txt': (200, headers('text/plain'), text.encode())}))
        for path, expected in (('/', True), ('/shop/', False), ('/shop/open/1', True), ('/a.pdf', False), ('/a.pdf?x=1', True),
                               ('/a?print=1', False), ('/秘密', False), ('/%E7%A7%98', False)):
            with self.subTest(path):
                self.assertIs(permitted('https://a.example' + path), expected)
        own = 'User-agent: *\nDisallow: /\nUser-agent: public-source-check\nDisallow: /x\n'
        self.assertTrue(p.robots_allow(p.robots_rules(own), '/y'))
        self.assertFalse(p.robots_allow(p.robots_rules(own), '/x'))
        self.assertTrue(p.robots_allow([(False, '/x'), (True, '/x')], '/x'))
        start = time.monotonic()
        self.assertFalse(p.rule_matches('/' + '*a' * 500 + 'b$', '/' + 'a' * 2000))
        self.assertLess(time.monotonic() - start, 1)

    def test_hidden_text_is_not_treated_as_the_page(self):
        for hidden in ('<div hidden>隠し<div>隠し</div>隠し</div>', '<div style="color:red; display: none">隠し<br>隠し</div>', '<p hidden>隠し<p>',
                       '<span style="visibility:hidden">隠し</span>', '<svg><title>隠し</title><path/></svg>', '<template><p>隠し</p></template>',
                       '<div hidden/>隠し</div>'):
            with self.subTest(hidden):
                text = p.html_text(f'<p>前</p>{hidden}<p>後</p>'.encode())
                self.assertNotIn('隠し', text)
                self.assertEqual(text.split(), ['前', '後'])
        self.assertIn('見える', p.html_text('<p aria-hidden="true">見える</p><svg/><input hidden><p>続き</p>'.encode()))
        self.assertIn('続き', p.html_text('<svg/><input hidden><p>続き</p>'.encode()))

    def test_text_hidden_by_the_page_styles_is_excluded(self):
        css = '''<style>/* .open{display:none} */ .off, p.gone{color:red;display:none} #secret{visibility:hidden} .back{display:none} .back{display:block}
                 @media (max-width:600px){.narrow{display:none}} .menu .item{display:none}
                 .clear{opacity:0} .fade{opacity:0;transition:opacity .3s} .forced{display:none!important} #top{display:none} .gap{font-size:0}</style>'''
        for hidden in ('<p class="a off">隠し</p>', '<p class="gone">隠し</p>', '<div id="secret">隠し</div>', '<p style="opacity:0">隠し</p>',
                       '<p style="color:red;font-size:0px">隠し</p>', '<p class="clear">隠し</p>', '<p style="opacity:0;transition:color 1s">隠し</p>',
                       '<p class="forced" style="display:block">隠し</p>', '<p class="off" style="display:unknown value here">隠し</p>', '<p id="top" class="back">隠し</p>',
                       '<p style="opacity:0;transform:none">隠し</p>', '<p style="display:none!important;display:block">隠し</p>'):
            with self.subTest(hidden):
                self.assertNotIn('隠し', p.html_text(f'{css}{hidden}<p>後</p>'.encode()))
        for shown in ('<p class="open">見える</p>', '<div class="gone">見える</div>', '<p class="back">見える</p>', '<p class="narrow">見える</p>',
                      '<p class="item">見える</p>', '<p class="off" style="display:block">見える</p>', '<p style="opacity:0.5">見える</p>',
                      '<p style="opacity:0;transform:translateY(20px)">見える</p>', '<p class="fade">見える</p>', '<p class="clear" style="opacity:1">見える</p>',
                      '<p class="clear" style="transition:.3s">見える</p>', '<ul class="gap"><li>見える</li></ul>'):
            with self.subTest(shown):
                self.assertIn('見える', p.html_text(f'{css}{shown}'.encode()))

    def test_conditional_styles_do_not_hide_the_page(self):
        rule = '.main{display:none}'
        for styles in (f'<style media="print">{rule}</style>', f'<style media="screen and (max-width:1px)">{rule}</style>', f'<!-- <style>{rule}</style> -->',
                       f'<noscript><style>{rule}</style></noscript>', f'<template><style>{rule}</style></template>', f'<script>"<style>{rule}</style>"</script>'):
            with self.subTest(styles):
                self.assertIn('本文', p.html_text(f'{styles}<div class="main">本文</div>'.encode()))
        for styles in (f'<style media="">{rule}</style>', f'<style media="print, screen">{rule}</style>', f'<noscript></noscript><STYLE>{rule}</STYLE>'):
            with self.subTest(styles):
                self.assertNotIn('隠し', p.html_text(f'{styles}<div class="main">隠し</div>'.encode()))

    def test_omitted_end_tags_do_not_hide_the_rest(self):
        for hidden in ('<ul><li hidden>隠し<li>見える</ul>', '<ul><li hidden>隠し<ul><li>隠し<li>隠し</ul>隠し<li>見える</ul>', '<ul><li>見える<li hidden>隠し</ul>',
                       '<dl><dt hidden>隠し<dd hidden>隠し<dt>見える</dl>', '<table><tr hidden><td>隠し<tr><td>見える</table>',
                       '<table><tr><td hidden>隠し<table><tr><td>隠し</table>隠し<td>見える</table>', '<table><tr><td>見える<td hidden>隠し</table>',
                       '<select><option hidden>隠し<option>見える</select>', '<div><p hidden>隠し</div>見える', '<ul><li hidden>隠し</li></ul>見える',
                       '<table><tbody hidden><tr><td>隠し</td></tr></tbody></table>見える', '<div hidden>隠し<p>隠し</div>見える'):
            with self.subTest(hidden):
                text = p.html_text(f'{hidden}<p>末尾</p>'.encode())
                self.assertNotIn('隠し', text)
                self.assertIn('見える', text)
                self.assertIn('末尾', text)

    def test_broken_markup_is_reported_instead_of_stopping_the_round(self):
        with patch.object(p.PageText, 'feed', side_effect=AssertionError), self.assertRaises(p.SourceUnavailable):
            p.html_text(b'<![broken]>')

    def test_retry_tells_whether_the_site_responded(self):
        for pages in ({'https://a.example/x': (503, headers(), b'')}, {'https://a.example/robots.txt': (429, headers(), b'')}):
            with self.assertRaises(p.SourceRetry) as caught:
                p.fetch_text('https://a.example/x', send=site(pages))
            self.assertTrue(caught.exception.reached)
        self.assertFalse(p.SourceRetry('接続できません').reached)

    def test_slow_or_truncated_response_ends_within_the_limit(self):
        stop = Event()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Length', '1000')
                self.end_headers()
                self.wfile.write(b'x')
                while self.path == '/slow' and not stop.wait(0.05):
                    try:
                        self.wfile.write(b'x')
                    except OSError:
                        return

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(stop.set)
        with patch.object(p, 'public_connection', side_effect=lambda *args: socket.create_connection(server.server_address)), \
                patch.object(p, 'TOTAL_SECONDS', 0.4):
            start = time.monotonic()
            with self.assertRaisesRegex(p.SourceRetry, '時間内'):
                p.request('http://a.example/slow')
            self.assertLess(time.monotonic() - start, 3)
            with self.assertRaisesRegex(p.SourceRetry, '途中で切れて') as caught:
                p.request('http://a.example/short')
            self.assertTrue(caught.exception.reached)

    def test_declared_charset_is_used(self):
        page = '<meta charset="shift_jis"><p>業務効率化</p>'.encode('shift_jis')
        self.assertEqual(p.html_text(page), '業務効率化')
        self.assertIn('abc', p.html_text(b'<meta charset="unknown-x"><p>abc</p>'))


if __name__ == '__main__':
    unittest.main()
