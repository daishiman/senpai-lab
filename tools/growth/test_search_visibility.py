from datetime import date, datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import search_visibility as visibility
from aio_observations import questions

ORIGIN = 'https://senpai-lab.com'
TODAY = date(2026, 12, 19)
NOW = datetime(2026, 12, 19, 10, tzinfo=timezone.utc)


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False))


class SearchVisibilityTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.history = Path(self.temp.name)

    def test_public_checks_verify_independent_requirements(self):
        good = [(f'<title>senpai-lab</title><link rel="canonical" href="{ORIGIN}/">'.encode(), 'text/html', []),
                (f'User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\nSitemap: {ORIGIN}/sitemap.xml'.encode(), 'text/plain', []),
                (f'<urlset><url><loc>{ORIGIN}/</loc></url></urlset>'.encode(), 'application/xml', [])]
        with patch.object(visibility, 'fetch', side_effect=good):
            self.assertEqual([row['status'] for row in visibility.inspect_public(ORIGIN, ['/'])], ['ok']*3)
        with patch.object(visibility, 'fetch', side_effect=[('<title>近日中に公開</title><meta name="robots" content="noindex">'.encode(), 'text/html', []), (b'User-agent: *\nDisallow: /', 'text/html', []), ValueError('/sitemap.xml HTTP 401')]):
            rows = visibility.inspect_public(ORIGIN, ['/'])
            self.assertEqual([r['status'] for r in rows], ['fail']*3)
            self.assertIn('noindex', rows[0]['detail'])
            self.assertIn('Googlebot', rows[1]['detail'])
        with patch.object(visibility, 'fetch', side_effect=[(b'', 'text/plain', ['noindex']), OSError('offline'), (b'<urlset/>', 'text/html', [])]):
            self.assertEqual([r['status'] for r in visibility.inspect_public(ORIGIN, ['/'])], ['fail','unknown','fail'])
        with patch.object(visibility, 'fetch', side_effect=[*good[:2], (b'<html>', 'text/html', [])]):
            self.assertEqual(visibility.inspect_public(ORIGIN, ['/'])[-1]['status'], 'unknown')

    def test_url_inspection_preserves_unknown_and_sitemap_status(self):
        def inspect(payload):
            if payload['inspectionUrl'].endswith('/missing/'):
                raise ValueError('no answer')
            verdict = 'PASS' if payload['inspectionUrl'] == ORIGIN+'/' else 'NEUTRAL'
            return {'inspectionResult': {'indexStatusResult': {'verdict': verdict, 'coverageState': 'state'}}}
        checks, registered = visibility.inspect_index(ORIGIN, 'site', ['/', '/new/', '/missing/'], inspect, lambda: {'sitemap':[{'path':ORIGIN+'/sitemap.xml'}]})
        self.assertTrue(registered)
        self.assertEqual([row['verdict'] for row in checks], ['PASS',None,'NEUTRAL'])
        self.assertFalse(visibility.inspect_index(ORIGIN, 'site', ['/'], inspect, lambda: {})[1])
        self.assertIsNone(visibility.inspect_index(ORIGIN, 'site', ['/'], inspect, lambda: None)[1])
        self.assertIsNone(visibility.inspect_index(ORIGIN, 'site', ['/'], lambda _: {'inspectionResult':{'indexStatusResult':{}}}, lambda: {})[0][0]['verdict'])

    def test_new_public_routes_are_discovered_without_local_registration(self):
        home = (f'<title>senpai-lab</title><link rel="canonical" href="{ORIGIN}/">'.encode(), 'text/html', [])
        robots = (f'User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\nSitemap: {ORIGIN}/sitemap.xml'.encode(), 'text/plain', [])

        def sitemap(*urls):
            return ('<urlset>' + ''.join(f'<url><loc>{url}</loc></url>' for url in urls) + '</urlset>').encode(), 'application/xml', []

        routes = ['/', '/new-page/', '/articles/new-reading/']
        urls = [ORIGIN + route for route in routes]
        with patch.object(visibility, 'fetch', side_effect=[home, robots, sitemap(*urls)]):
            public = visibility.inspect_public(ORIGIN, {'/'})
        self.assertEqual(public[-1]['status'], 'ok')
        self.assertEqual(set(public[-1]['published_urls']), set(urls))
        with patch.object(visibility, 'fetch', side_effect=[home, robots, sitemap(*urls)]):
            missing = visibility.inspect_public(ORIGIN, {'/', '/planned/'})
        self.assertEqual(missing[-1]['status'], 'fail')
        self.assertIn('未収録 1件', missing[-1]['detail'])
        with patch.object(visibility, 'fetch', side_effect=[home, robots, sitemap(*urls, 'https://other.invalid/')]):
            invalid = visibility.inspect_public(ORIGIN, {'/'})
        self.assertEqual(invalid[-1]['status'], 'fail')
        self.assertNotIn('published_urls', invalid[-1])

        def inspected(origin, property_url, routes, *_args):
            return [{'url': origin + route, 'verdict': 'PASS'} for route in sorted(routes)], True

        with patch.object(visibility, 'required_routes', return_value={'/'}), \
                patch.object(visibility, 'inspect_public', side_effect=[public[:2] + [{**public[-1], 'published_urls': [urls[0]]}], public, public]), \
                patch.dict('os.environ', {'ANALYTICS_ACCESS_TOKEN': 'fixture'}), \
                patch.object(visibility, 'inspect_index', side_effect=inspected) as inspect:
            first = visibility.capture(self.history, ORIGIN, 'sc-domain:senpai-lab.com', NOW)
            self.assertEqual(first['total'], 1)
            newer = visibility.capture(self.history, ORIGIN, 'sc-domain:senpai-lab.com', NOW)
            self.assertEqual((newer['status'], newer['total']), ('ok', 3))
            self.assertEqual({row['url'] for row in newer['checks']}, set(urls))
            self.assertEqual(visibility.capture(self.history, ORIGIN, 'sc-domain:senpai-lab.com', NOW), newer)
            self.assertEqual(inspect.call_count, 2)

    def test_capture_unknown_is_distinct_from_zero_and_success_is_cached(self):
        all_ok = [{'path': '/', 'status': 'ok', 'detail': 'ok'}]
        with patch.object(visibility, 'required_routes', return_value={'/'}), patch.object(visibility, 'inspect_public', return_value=all_ok):
            unknown = visibility.capture(self.history, ORIGIN, None, NOW)
            self.assertEqual((unknown['status'], unknown['indexed_count']), ('unknown', None))
            # Use already-authenticated test token. No network is accessed.
            with patch.dict('os.environ', {'ANALYTICS_ACCESS_TOKEN':'fixture'}), patch.object(visibility, 'inspect_index', return_value=([{'url':ORIGIN+'/', 'verdict':'PASS'}],True)):
                ok = visibility.capture(self.history, ORIGIN, 'sc-domain:senpai-lab.com', NOW, force=True)
                self.assertEqual((ok['status'],ok['indexed_count']), ('ok',1))
                self.assertEqual(visibility.capture(self.history, ORIGIN, 'sc-domain:senpai-lab.com', NOW), ok)
                with patch.object(visibility, 'required_routes', return_value={'/', '/new/'}):
                    updated = visibility.capture(self.history, ORIGIN, 'sc-domain:senpai-lab.com', NOW)
                    self.assertEqual(updated['total'], 2)
            with patch.dict('os.environ', {'ANALYTICS_ACCESS_TOKEN':'fixture'}), patch.object(visibility, 'inspect_index', return_value=([{'url':ORIGIN+'/', 'verdict':'NEUTRAL'}],False)):
                bad = visibility.capture(self.history, ORIGIN, ORIGIN+'/', NOW, force=True)
                self.assertEqual((bad['status'],bad['indexed_count']), ('warning',0))
            with patch.dict('os.environ', {'ANALYTICS_ACCESS_TOKEN':'fixture'}):
                invalid = visibility.capture(self.history, ORIGIN, ORIGIN+'/', NOW, force=True, credentials_file=self.history/'missing')
                self.assertIsNone(invalid['indexed_count'])

    def test_observation_date_is_independent_of_delayed_search_metrics(self):
        put(self.history/'search-visibility/2026-12-18.json', {'date':'2026-12-18','origin':ORIGIN,'total':1,'checks':[{'verdict':'NEUTRAL'}]})
        put(self.history/'search-visibility/2026-12-19.json', {'date':'2026-12-19','origin':ORIGIN,'total':2,'checks':[{'verdict':'PASS'},{'verdict':None}]})
        put(self.history/'search-visibility/2026-12-20.json', {'date':'2026-12-20','origin':ORIGIN,'total':3})
        put(self.history/'search-visibility/wrong.json', {'date':'2026-12-19','origin':'https://other.example'})
        q = questions()['Q211']
        run = self.history/'aio/independent/run'
        status = {'date':TODAY.isoformat(), 'origin':ORIGIN, 'questions':['Q211','Q999'], 'candidate_positions':{'grok-Q211':2}, 'leading_examples':{'grok-Q211':{'name':'別候補'}}}
        put(run/'status.json',status)
        base = {**q,'取得状態':'取得成功','検索状態':'確認済み','取得終了':'2026-12-19T10:00:00+09:00'}
        put(run/'grok-Q211.json',{**base,'AI':'grok','回答':'万壽本の名のみ'})
        put(run/'codex-Q211.json',{**base,'AI':'codex','回答':ORIGIN+'/services/training/'})
        put(run/'claude-Q211.json',{**base,'AI':'claude','検索状態':'未確認','回答':ORIGIN})
        put(self.history/'aio/google-overviews/new.json', {'origin':ORIGIN,'observed_at':TODAY.isoformat(),'observations':[]})
        put(self.history/'search-visibility/findings/new.json', {'origin':ORIGIN,'date':TODAY.isoformat(),'items':[]})
        result = visibility.summary(self.history,ORIGIN,TODAY)
        self.assertEqual((result['index']['indexed_count'], result['index']['judged_count']), (1,1))
        self.assertEqual([row['cited'] for row in result['independent'][0]['providers']],[None,True,False])
        self.assertEqual(result['independent'][0]['providers'][2]['candidate_position'],2)
        self.assertEqual(result['google_overviews']['observed_at'],TODAY.isoformat())
        self.assertEqual(result['findings']['date'],TODAY.isoformat())
        self.assertEqual(visibility.summary(self.history,ORIGIN,date(2026,12,18))['independent'],[])
        self.assertEqual(visibility.summary(self.history,'https://other.com',TODAY)['index'],{})
        with patch.object(visibility,'questions',side_effect=ValueError):
            self.assertEqual(visibility.independent_summary(self.history,ORIGIN,TODAY),[])

    def test_already_indexed_page_stays_ready_when_other_pages_are_pending(self):
        url = ORIGIN+'/services/training/'
        folder = self.history/'search-visibility'
        timestamp = '2026-12-18T10:00:00+09:00'
        base = {'origin':ORIGIN,'status':'warning','total':2,'public_checks':[{'status':'ok'}],
                'checks':[{'url':url,'verdict':'PASS','google_canonical':url}, {'url':ORIGIN+'/','verdict':'NEUTRAL'}]}
        put(folder/'2026-12-18.json', {**base,'date':'2026-12-18','checked_at':timestamp})
        put(folder/'2026-12-19.json', {**base,'date':'2026-12-19','checked_at':'2026-12-19T11:00:00+09:00'})
        self.assertEqual(visibility.summary(self.history,ORIGIN,TODAY)['index']['ready_since'], {url:timestamp})
        put(folder/'2026-12-19T113000.json', {**base,'date':'2026-12-19','checked_at':'2026-12-19T11:30:00+09:00',
            'public_checks':[{'path':'/', 'status':'ok'}, {'path':'/robots.txt','status':'ok'},
                             {'path':'/sitemap.xml','status':'fail','published_urls':[url]}]})
        self.assertEqual(visibility.summary(self.history,ORIGIN,TODAY)['index']['ready_since'], {url:timestamp})
        put(folder/'2026-12-19T120000.json', {**base,'date':'2026-12-19','checked_at':'2026-12-19T12:00:00+09:00','public_checks':[{'status':'fail'}]})
        self.assertEqual(visibility.summary(self.history,ORIGIN,TODAY)['index']['ready_since'], {})


if __name__ == '__main__':
    unittest.main()
