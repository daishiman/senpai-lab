from datetime import datetime, timedelta
from email.message import Message
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import open_items
import search_practices
import agent_access as access
from cloudflare_aio_check import CANONICAL_ORIGIN as ORIGIN, Response
from monitor_common import JST

NOW = datetime(2026, 12, 29, 7, 30, tzinfo=JST)
SAMPLE = '/articles/test/'
REQUIRED = access.required_services
ROUTES = ('/', '/services/workflows/', SAMPLE)


def response(mime, text):
    headers = Message()
    headers['Content-Signal'] = 'search=yes, ai-input=yes'
    return Response(200, mime, headers, text)


def pages(routes=ROUTES):
    paths = {route: response('text/html',
        f'<link rel="canonical" href="{ORIGIN}{route}"><main><h1>注文の見直し</h1><p>読み取って確認。</p></main>') for route in routes}
    paths['/robots.txt'] = response('text/plain',
        f'User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\nContent-Signal: search=yes, ai-input=yes\nSitemap: {ORIGIN}/sitemap.xml')
    paths['/sitemap.xml'] = response('application/xml',
        '<urlset>' + ''.join(f'<url><loc>{ORIGIN}{route}</loc></url>' for route in routes) + '</urlset>')
    paths['/llms.txt'] = response('text/plain', '\n'.join(f'- [案内]({ORIGIN}{route})' for route in routes))
    return paths


class AccessTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.history = Path(temp.name)
        self.paths = pages()
        self.required = self.enterContext(patch.object(access, 'required_services', return_value={'/services/workflows/'}))
        self.get = Mock(side_effect=lambda origin, route, accept: self.paths[route])

    def check(self, now=NOW):
        return access.refresh(self.history, ORIGIN, now, fetcher=self.get)

    def test_daily_and_recovery(self):
        good = self.check()
        self.assertEqual((good['status'], good['routes']), ('ok', 3))
        self.assertIn('OAI-SearchBot', good['agents'])
        self.assertTrue(all('GPTBot' != token for token in good['agents']))
        self.get.reset_mock()
        self.assertEqual(self.check(NOW + timedelta(hours=5)), good)
        self.get.assert_not_called()
        day = NOW + timedelta(days=1)
        self.paths['/llms.txt'].body = '- [注文](https://outside.invalid/)'
        self.assertEqual(self.check(day)['status'], 'fail')
        self.assertIn('agent-access:public', open_items._practices(self.history))
        self.get.side_effect = TimeoutError()
        later = day + timedelta(hours=1)
        result = self.check(later)
        self.assertEqual((result['status'], result['last_ok']), ('unknown', good['checked_at']))
        self.assertIn('agent-access:public', open_items._practices(self.history))
        self.get.reset_mock()
        self.assertEqual(self.check(later), result)
        self.get.assert_not_called()
        self.set_live()
        self.assertEqual(self.check(later + timedelta(hours=1))['status'], 'ok')
        self.assertNotIn('agent-access:public', open_items._practices(self.history))
        self.assertEqual(open_items._resolution(self.history, 'agent-access:public', later), 'done')
        self.assertEqual(search_practices.summary(self.history)['agent_access']['status'], 'ok')

    def set_live(self):
        self.get.reset_mock()
        self.paths = pages()
        self.get.side_effect = lambda origin, route, accept: self.paths[route]

    def test_all_services_and_one_daily_article(self):
        services = ('/services/', '/services/training/', '/services/ai-adoption/')
        other = '/articles/another/'
        self.paths = pages((*ROUTES, *services, other, '/contact/'))
        articles = []
        for offset in range(2):
            result = self.check(NOW + timedelta(days=offset))
            self.assertEqual(result['status'], 'ok')
            sample = result['samples']
            self.assertEqual(sample[:-1], ['/', *sorted((*services, '/services/workflows/'))])
            articles.append(sample[-1])
        self.assertCountEqual(articles, [SAMPLE, other])

    def test_service_recovery_takes_priority_within_limit(self):
        route = '/services/workflows/'
        self.paths['/'].status = 403
        self.paths[route].status = 503
        self.assertEqual(self.check()['retry_articles'], ['/', route])
        extra = [f'/services/a{i}/' for i in range(12)]
        self.paths = pages(('/', SAMPLE, *extra))
        self.get.reset_mock()
        missing = self.check(NOW + timedelta(days=1))
        self.assertEqual((missing['status'], missing['retry_articles']), ('fail', [route]))
        self.assertNotIn(route, [call.args[1] for call in self.get.call_args_list])
        self.paths = pages((*ROUTES, *extra))
        restored = self.check(NOW + timedelta(days=2))
        self.assertEqual((restored['status'], restored['retry_articles']), ('ok', []))
        self.assertIn(route, restored['samples'])
        self.assertEqual(len(restored['samples']), 12)
        self.required.return_value = set()
        self.assertNotIn(route, self.check(NOW + timedelta(days=3))['samples'])

    def test_a_required_service_missing_from_the_sitemap_is_reported_the_first_time(self):
        extra = [f'/services/a{i:02}/' for i in range(12)]
        self.paths = pages(('/', SAMPLE, *extra))
        result = self.check()
        self.assertEqual((result['status'], result['retry_articles']), ('fail', ['/services/workflows/']))
        self.assertIn('/services/workflows/ サイトマップ未掲載', result['issues'])
        self.assertEqual(result['samples'][1:-1], sorted([*extra[:9], '/services/workflows/']))

    def test_required_services_come_from_the_published_source(self):
        with patch.object(access, 'required_routes', return_value={'/', '/services/', '/services/a/', '/articles/b/'}):
            self.assertEqual(REQUIRED(), {'/services/a/'})
        self.assertIn('/services/workflows/', REQUIRED())

    def test_retries_outside_the_daily_sample_and_missing_home(self):
        self.required.return_value = set()
        services = [f'/services/a{i:02}/' for i in range(11)]
        self.paths = pages((SAMPLE, '/contact/', *services))
        result = access.inspect(ORIGIN, NOW.date(), self.get, retry_articles=[*services, '/contact/'])
        self.assertEqual(result['retry_articles'], [services[-1], '/'])
        self.assertIn('/contact/', result['samples'])
        self.assertNotIn(services[-1], result['samples'])
        self.assertIn('サイトマップ未掲載', str(result['issues']))

    def test_robots_forbidden_keeps_http_status_and_location(self):
        self.paths['/robots.txt'].status = 403
        result = self.check()
        self.assertNotEqual(result['status'], 'ok')
        self.assertIn('/robots.txt HTTP 403', str(result['issues']))
        self.assertEqual(self.get.call_count, 1)

    def test_agent_restrictions_and_nonpublic_sitemap(self):
        for bad in ('User-agent: Claude-SearchBot\nDisallow: /articles/',
                    'User-agent: ChatGPT-User\nAllow: /admin/', 'Content-Signal: ai-train=yes'):
            with self.subTest(rule=bad):
                self.set_live()
                self.paths['/robots.txt'].body += '\n'+bad
                self.assertEqual(self.check()['status'], 'fail')
                self.history.joinpath('agent-access.json').unlink()
        for route in ('/api/test/', '/admin/', '//other.test/', '/../'):
            with self.subTest(route=route):
                self.set_live()
                self.paths['/sitemap.xml'].body = self.paths['/sitemap.xml'].body.replace(SAMPLE, route)
                self.assertNotEqual(self.check()['status'], 'ok')
                self.assertLessEqual(self.get.call_count, 2)
                self.get.reset_mock()
                self.history.joinpath('agent-access.json').unlink()

    def test_malformed_and_missing_resources_do_not_pass(self):
        self.paths['/sitemap.xml'].body = '<?xml version="1.0" encoding="no-such"?><urlset/>'
        self.assertEqual(self.check()['status'], 'fail')
        self.history.joinpath('agent-access.json').unlink()
        for route in ('/robots.txt', '/sitemap.xml', '/llms.txt'):
            self.set_live()
            self.paths[route].body = '<broken'
            self.assertNotEqual(self.check()['status'], 'ok')
            self.history.joinpath('agent-access.json').unlink()
        self.set_live()
        del self.paths['/'].headers['Content-Signal']
        self.assertEqual(self.check()['status'], 'fail')
        self.set_live()
        self.paths[SAMPLE].body = ''
        self.assertEqual(self.check(NOW + timedelta(hours=1))['status'], 'fail')

    def test_communication_and_page_integrity(self):
        for attr, val in [('body', '<title>Just a moment</title>'),('status',403),('mime', 'text/plain'),
                          ('body', '<meta name="Claude-SearchBot" content="noindex">'),
                          ('body', '<meta name="OAI-SearchBot" content="nosnippet">')]:
            with self.subTest(attr=attr, val=val):
                self.set_live()
                article = self.paths[SAMPLE]
                setattr(article, attr, val+article.body if attr=='body' and val.startswith('<meta') else val)
                self.assertNotEqual(self.check()['status'], 'ok')
                self.history.joinpath('agent-access.json').unlink()
        self.set_live()
        self.paths['/'].headers['X-Robots-Tag'] = 'noindex'
        self.assertEqual(self.check()['status'], 'fail')
        self.get.reset_mock()
        self.assertRaises(ValueError, access.inspect, 'https://other.test', NOW.date(), self.get)
        self.get.assert_not_called()

    def test_persistent_failure_is_rechecked_on_the_same_article_before_closing(self):
        other = '/articles/another/'
        self.paths[other] = response('text/html', '<title>確認中</title>')
        for route, ending in [('/sitemap.xml', '</urlset>'), ('/llms.txt', '')]:
            raw = self.paths[route].body
            if ending:
                self.paths[route].body = raw.replace(ending, f'<url><loc>{ORIGIN}{other}</loc></url>'+ending)
            else:
                self.paths[route].body += f'\n- [記事]({ORIGIN}{other})'
        wrong = sorted((other, SAMPLE))[NOW.date().toordinal() % 2]
        right = next(name for name in (SAMPLE, other) if name != wrong)
        if wrong == SAMPLE:
            self.paths[right] = response('text/html', self.paths[SAMPLE].body.replace(SAMPLE, right))
        self.paths[wrong].body = f'<main><link rel="canonical" href="{ORIGIN}{wrong}"><h1>例</h1><meta name="robots" content="noindex"></main>'
        self.paths['/'].headers['X-Robots-Tag'] = 'noindex'
        first = self.check()
        self.assertEqual(first['status'], 'fail')
        self.assertIn('X-Robots-Tag', str(first['issues']))
        self.assertIn(wrong, str(first['issues']))
        del self.paths['/'].headers['X-Robots-Tag']
        self.paths[wrong].status = 403
        later = NOW + timedelta(days=1)
        blocked = self.check(later)
        self.assertIn("403", str(blocked["issues"]))
        self.assertIn(wrong, blocked['samples'])
        self.assertIn(right, blocked['samples'])
        self.assertEqual(blocked['retry_articles'], [wrong])
        self.assertEqual(blocked['status'], 'fail')
        self.assertEqual(open_items._practices(self.history)['agent-access:public']['owner'], 'manual')
        self.paths[wrong] = response('text/html', self.paths[right].body.replace(right, wrong))
        self.assertEqual(self.check(later + timedelta(hours=1))['status'], 'ok')

    def test_missing_route_does_not_clear_previous_error_or_fetch_it(self):
        self.paths[SAMPLE].status = 403
        self.assertEqual(self.check()['retry_articles'], [SAMPLE])
        self.get.reset_mock()
        for path in ['/sitemap.xml', '/llms.txt']:
            self.paths[path].body = self.paths[path].body.replace(SAMPLE, '/articles/new/')
        self.paths['/articles/new/'] = response('text/html', self.paths[SAMPLE].body.replace(SAMPLE, '/articles/new/'))
        result = self.check(NOW + timedelta(days=1))
        self.assertEqual((result['status'], result['retry_articles']), ('fail', [SAMPLE]))
        self.assertNotIn(SAMPLE, [call.args[1] for call in self.get.call_args_list])
        self.set_live()
        self.assertEqual(self.check(NOW + timedelta(days=2))['status'], 'ok')

    def test_excerpt_limits_in_body_and_bing_metadata(self):
        page = self.paths[SAMPLE]
        body = page.body
        for tag in ('<div data-nosnippet>抜粋なし</div>', '<meta name="bingbot" content="noarchive">'):
            page.body = body.replace('</main>', tag + '</main>')
            self.assertEqual(self.check(NOW + timedelta(hours=len(tag)))['status'], 'fail')

    def test_invalid_json_ld_cannot_close_failures(self):
        self.paths[SAMPLE].body += '<meta name="robots" content="noindex"><script type="application/ld+json">{</script>'
        status = self.check()
        self.assertEqual(status['status'], 'fail')
        self.assertEqual(status['retry_articles'], [SAMPLE])
        self.assertTrue(any('構造化' in issue for issue in status['issues']))
        self.assertIn('agent-access:public', open_items._practices(self.history))
