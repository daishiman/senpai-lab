from datetime import date, datetime, timezone
from email.message import Message
from http.client import IncompleteRead
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import search_visibility as visibility

ORIGIN = 'https://senpai-lab.com'
TODAY = date(2026, 12, 19)
NOW = datetime(2026, 12, 19, 10, tzinfo=timezone.utc)


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False))


def public_ok(*urls):
    return [{'path': '/', 'status': 'ok'}, {'path': '/robots.txt', 'status': 'ok'},
            {'path': '/sitemap.xml', 'status': 'ok', 'published_urls': list(urls)}]


class SearchVisibilityTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.history = Path(self.temp.name)
        opener = self.enterContext(patch.object(visibility, 'build_opener'))
        self.open = opener.return_value.open
        self.open.side_effect = OSError('offline')

    def test_profile_checks_include_old_records_without_adding_problems(self):
        presence = {'name': True, 'brand': False, 'link': False}
        row = {'label': '掲載先', 'url': 'https://media.example/', 'status': 'matched'}
        old = {**row, 'url': 'https://other.example/', 'detail': '以前の結果'}
        now = {**row, 'presence': presence, 'detail': '記載を確認'}
        put(self.history / 'external-profiles' / f'{TODAY}.json', {
            'origin': ORIGIN, 'date': TODAY.isoformat(), 'items': [now, old]})
        result = visibility.summary(self.history, ORIGIN, TODAY)
        self.assertEqual(result['external_profiles'], [])
        self.assertEqual(result['profile_checks']['items'], [
            {**row, 'presence': presence}, {**row, 'url': old['url'], 'presence': None}])

    def test_direct_responses_check_missing_path_and_aliases_without_following(self):
        def redirect(code, location):
            return HTTPError(ORIGIN, code, '', {'Location': location}, None)

        def page(*robots, code=200):
            headers = Message()
            for value in robots:
                headers['X-Robots-Tag'] = value
            response = MagicMock(status=code, headers=headers)
            response.__enter__.return_value = response
            return response

        def hidden(code, location):
            return HTTPError(ORIGIN, code, '', {'Location': location, 'X-Robots-Tag': 'noindex'}, None)

        for missing, www, pages, expected in [
            (404, redirect(301, ORIGIN + '/'), page('follow', 'NoIndex, nofollow'), ['ok']*3),
            (410, redirect(308, ORIGIN), redirect(302, ORIGIN), ['ok', 'ok', 'fail']),
            (404, redirect(301, ORIGIN + '/services/'), redirect(301, ORIGIN + '/?from=pages'), ['ok', 'fail', 'fail']),
            (404, redirect(301, ORIGIN), page('bingbot: noindex'), ['ok', 'ok', 'fail']),
            (404, redirect(301, ORIGIN), page('Googlebot: nofollow, noindex'), ['ok']*3),
            # noindexが付いていても、別サイトへの転送・一時的な転送・障害は正常にしない。
            (404, redirect(301, ORIGIN), hidden(302, 'http://other.test/'), ['ok', 'ok', 'fail']),
            (404, redirect(301, ORIGIN), hidden(301, ORIGIN + '/'), ['ok']*3),
            (404, redirect(301, ORIGIN), page('noindex', code=503), ['ok', 'ok', 'unknown']),
            # 値をコロンでつなぐ指定を、クローラー名と取り違えない。
            (404, redirect(301, ORIGIN), page('noindex, max-snippet:0'), ['ok']*3),
            (404, redirect(301, ORIGIN), page('max-snippet: 0, noindex'), ['ok']*3),
            (404, redirect(301, ORIGIN), page('none'), ['ok']*3),
            (404, redirect(301, ORIGIN), page('max-image-preview: none'), ['ok', 'ok', 'fail']),
            (200, page(), page('nosnippet'), ['fail']*3),
            (200, redirect(301, ORIGIN + '.invalid/'), page(), ['fail']*3),
            (404, redirect(302, ORIGIN), redirect(308, ORIGIN), ['ok', 'fail', 'ok']),
            (None, TimeoutError(), OSError(), ['unknown']*3),
        ]:
            with self.subTest(missing=missing, www=www, pages=pages):
                first = page() if missing == 200 else HTTPError(ORIGIN, missing, '', {}, None) if missing else OSError()
                self.open.side_effect = [first, www, pages]
                rows = visibility.inspect_responses(ORIGIN)
                self.assertEqual([row['status'] for row in rows], expected)
                self.assertIsInstance(visibility.build_opener.call_args.args[0], visibility.NoRedirect)
                urls = [call.args[0].full_url for call in self.open.call_args_list[-3:]]
                self.assertTrue(urls[0].startswith(ORIGIN + '/'))
                self.assertNotEqual(urls[0], ORIGIN + '/')
                self.assertEqual(urls[1:], ['https://www.senpai-lab.com/', 'https://senpai-lab.pages.dev/'])

    def test_public_checks_verify_independent_requirements(self):
        good = [(f'<title>senpai-lab</title><link rel="canonical" href="{ORIGIN}/">'.encode(), 'text/html', []),
                (f'User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\nContent-signal: search=yes, ai-input=yes\nSitemap: {ORIGIN}/sitemap.xml'.encode(), 'text/plain', []),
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

    def test_favicon_public_image_is_checked_without_claiming_search_display(self):
        page = visibility.Page('<title>SenpAI Lab</title><link rel="icon" href="/apple-touch-icon.png" type="image/png" sizes="180x180">')
        robots = visibility.RobotFileParser()
        robots.parse(['User-agent: *', 'Allow: /'])
        image = (Path(__file__).resolve().parents[2] / 'site/public/apple-touch-icon.png').read_bytes()
        with patch.object(visibility, 'read_response', return_value=(image, 'image/png', [])) as fetch:
            self.assertEqual(visibility.inspect_favicon(ORIGIN, page, robots)['status'], 'ok')
            fetch.assert_called_once_with(ORIGIN + '/apple-touch-icon.png', 1_000_000, user_agent='Googlebot-Image/1.0')
        self.assertEqual(visibility.inspect_favicon(ORIGIN, None, robots)['status'], 'unknown')
        self.assertEqual(visibility.inspect_favicon(ORIGIN, page, None)['status'], 'unknown')
        self.assertEqual(visibility.inspect_favicon(ORIGIN, visibility.Page('<title>未設定</title>'), robots)['status'], 'fail')
        for agent, path in [('Googlebot', '/'), ('Googlebot-Image', '/apple-touch-icon.png')]:
            blocked = visibility.RobotFileParser()
            blocked.parse(['User-agent: ' + agent, 'Disallow: ' + path])
            self.assertEqual(visibility.inspect_favicon(ORIGIN, page, blocked)['status'], 'fail')
        for error, expected in [(ValueError('HTTP 403'), 'fail'), (ValueError('HTTP応答を確認できません'), 'unknown')]:
            with patch.object(visibility, 'read_response', side_effect=error):
                self.assertEqual(visibility.inspect_favicon(ORIGIN, page, robots)['status'], expected)
        for response in [(image, 'text/html', []), (b'bad', 'image/png', []),
                         (image[:16], 'image/png', []), (image[:16] + bytes(8) + image[24:], 'image/png', []),
                         (image, 'image/png', ['noindex'])]:
            with patch.object(visibility, 'read_response', return_value=response):
                self.assertEqual(visibility.inspect_favicon(ORIGIN, page, robots)['status'], 'fail')

    def test_favicon_warning_does_not_invalidate_indexing_requirements(self):
        home = (f'<title>SenpAI Lab</title><link rel="canonical" href="{ORIGIN}/"><link rel="icon" href="/apple-touch-icon.png" type="image/png" sizes="180x180">'.encode(), 'text/html', [])
        robots = (f'User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\nContent-signal: search=yes, ai-input=yes\nSitemap: {ORIGIN}/sitemap.xml'.encode(), 'text/plain', [])
        sitemap = (f'<urlset><url><loc>{ORIGIN}/</loc></url></urlset>'.encode(), 'application/xml', [])
        with patch.object(visibility, 'fetch', side_effect=[home, robots, sitemap]), \
                patch.object(visibility, 'read_response', side_effect=ValueError('HTTP 403')):
            checks = visibility.inspect_public(ORIGIN, ['/'])
        self.assertEqual(checks[0]['favicon']['status'], 'fail')
        self.assertEqual([row['status'] for row in checks[0]['response_checks']], ['unknown']*3)
        self.assertEqual(visibility.confirmed_public_urls(checks, ORIGIN), {ORIGIN + '/'})

    def test_same_day_response_changes_keep_registration_and_ready_date(self):
        home = ORIGIN + '/'
        new = ORIGIN + '/new/'
        public = public_ok(home, new)
        checks = [{'url': home, 'verdict': 'PASS', 'google_canonical': home},
                  {'url': new, 'verdict': 'NEUTRAL', 'coverage': '検出 - インデックス未登録'}]
        previous = {'origin': ORIGIN, 'date': TODAY.isoformat(), 'checked_at': NOW.isoformat(),
                    'public_checks': public, 'checks': checks, 'total': 2, 'judged_count': 2, 'sitemap_registered': True}
        put(self.history/'search-visibility/old.json', previous)
        with patch.object(visibility, 'required_routes', return_value={'/', '/new/'}), \
                patch.object(visibility, 'inspect_public', return_value=public), \
                patch.dict('os.environ', {'ANALYTICS_ACCESS_TOKEN': 'fixture'}), \
                patch.object(visibility, 'inspect_index', return_value=(checks, True)) as inspect:
            for hour, state in [(11, 'fail'), (12, 'ok')]:
                public[0]['response_checks'] = [{'key': 'www', 'status': state}]
                visibility.capture(self.history, ORIGIN, home, NOW.replace(hour=hour))
                index = visibility.summary(self.history, ORIGIN, TODAY)['index']
                self.assertEqual(index['public_checks'], public)
                self.assertTrue(index['public_ready'])
                self.assertTrue(index['registration_waiting'])
                self.assertEqual(index['ready_since'], {home: NOW.isoformat()})
            visibility.capture(self.history, ORIGIN, home, NOW.replace(hour=13))
            self.assertEqual(inspect.call_count, 2)

    def test_response_warning_is_visible_even_when_all_pages_are_indexed(self):
        home = ORIGIN + '/'
        public = public_ok(home)
        checks = [{'url': home, 'verdict': 'PASS', 'google_canonical': home}]
        with patch.object(visibility, 'required_routes', return_value={'/'}), \
                patch.object(visibility, 'inspect_public', return_value=public), \
                patch.dict('os.environ', {'ANALYTICS_ACCESS_TOKEN': 'fixture'}), \
                patch.object(visibility, 'inspect_index', return_value=(checks, True)):
            for state, expected in [('fail', 'warning'), ('unknown', 'unknown'), ('ok', 'ok')]:
                public[0]['response_checks'] = [{'key': 'missing', 'status': state}]
                result = visibility.capture(self.history, ORIGIN, home, NOW)
                self.assertEqual((result['status'], result['indexed_count']), (expected, 1))
                self.assertEqual(visibility.confirmed_public_urls(result['public_checks'], ORIGIN), {home})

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

        def interrupted():
            raise IncompleteRead(b'{"result":', 90)
        checks, registered = visibility.inspect_index(ORIGIN, 'site', ['/', '/new/'],
            lambda payload: inspect(payload) if payload['inspectionUrl'] == ORIGIN + '/' else interrupted(), interrupted)
        self.assertEqual([row['verdict'] for row in checks], ['PASS', None])
        self.assertIsNone(registered)

    def test_new_public_routes_are_discovered_without_local_registration(self):
        home = (f'<title>senpai-lab</title><link rel="canonical" href="{ORIGIN}/">'.encode(), 'text/html', [])
        robots = (f'User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\nContent-signal: search=yes, ai-input=yes\nSitemap: {ORIGIN}/sitemap.xml'.encode(), 'text/plain', [])

        def sitemap(*urls):
            return ('<urlset>' + ''.join(f'<url><loc>{url}</loc></url>' for url in urls) + '</urlset>').encode(), 'application/xml', []

        routes = ['/', '/new-page/', '/articles/new-reading/']
        urls = [ORIGIN + route for route in routes]
        self.enterContext(patch.object(visibility, 'inspect_responses', return_value=[{'status': 'ok'}]*3))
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
                patch.object(visibility, 'inspect_public', side_effect=[public[:2] + [{**public[-1], 'published_urls': [urls[0]]}], public, public, public]), \
                patch.dict('os.environ', {'ANALYTICS_ACCESS_TOKEN': 'fixture'}), \
                patch.object(visibility, 'inspect_index', side_effect=inspected) as inspect:
            first = visibility.capture(self.history, ORIGIN, 'sc-domain:senpai-lab.com', NOW)
            self.assertEqual(first['total'], 1)
            newer = visibility.capture(self.history, ORIGIN, 'sc-domain:senpai-lab.com', NOW)
            self.assertEqual((newer['status'], newer['total']), ('ok', 3))
            self.assertIn('Google登録 3/3件', newer['detail'])
            self.assertEqual({row['url'] for row in newer['checks']}, set(urls))
            self.assertEqual(visibility.capture(self.history, ORIGIN, 'sc-domain:senpai-lab.com', NOW), newer)
            self.assertEqual(inspect.call_count, 2)
            # 新設ページだけ判定が取れない日は、既存ページだけで全件登録に見せない。
            checks = [*newer['checks'][:2], dict(newer['checks'][2], verdict=None)]
            inspect.side_effect = [(checks, True)]
            partial = visibility.capture(self.history, ORIGIN, ORIGIN+'/', NOW.replace(day=20))
            self.assertEqual((partial['status'], partial['detail']), ('unknown', 'Google登録 2件・判定未取得 1件・検査対象 3ページ'))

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
        put(self.history/'search-visibility/2026-12-19.json', {'date':'2026-12-19','origin':ORIGIN,'total':2,
            'checks':[{'verdict':'PASS'},{'verdict':None}],'detail':'Google登録 1/1件・検査対象 2ページ'})
        put(self.history/'search-visibility/2026-12-20.json', {'date':'2026-12-20','origin':ORIGIN,'total':3})
        put(self.history/'search-visibility/wrong.json', {'date':'2026-12-19','origin':'https://other.example'})
        put(self.history/'search-visibility/findings/new.json', {'origin':ORIGIN,'date':TODAY.isoformat(),'items':[]})
        result = visibility.summary(self.history,ORIGIN,TODAY)
        self.assertEqual((result['index']['indexed_count'], result['index']['judged_count']), (1,1))
        self.assertIn('判定未取得 1件', result['index']['detail'])
        self.assertEqual(result['findings']['date'],TODAY.isoformat())
        self.assertEqual(visibility.summary(self.history,'https://other.com',TODAY)['index'],{})

    def test_unreadable_checks_leave_the_target_count_intact(self):
        home = ORIGIN+'/'
        passed = {'url':home,'verdict':'PASS','google_canonical':home}
        put(self.history/'search-visibility/today.json', dict(origin=ORIGIN,date=TODAY.isoformat(),status='ok',
            public_checks=public_ok(home,ORIGIN+'/new/'),total=2,checks=[passed,None],detail='Google登録 2/2件'))
        index=visibility.summary(self.history,ORIGIN,TODAY)['index']
        self.assertEqual((index['checks'],index['indexed_count'],index['judged_count'],index['total']),([passed],1,1,2))
        self.assertEqual(index['status'],'unknown')
        self.assertNotIn('2/2',index['detail'])

    def test_already_indexed_page_stays_ready_when_other_pages_are_pending(self):
        url = ORIGIN+'/services/training/'
        folder = self.history/'search-visibility'
        timestamp = '2026-12-18T10:00:00+09:00'
        base = {'origin':ORIGIN,'status':'warning','total':2,'public_checks':public_ok(url, ORIGIN+'/'),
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

    def test_neutral_verdicts_distinguish_unrecognized_from_unindexed(self):
        folder = self.history/'search-visibility'
        base_checks = [
            {'url':ORIGIN+'/unrecognized/','verdict':'NEUTRAL','coverage':'URL が Google に認識されていません','google_canonical':None,'user_canonical':None,'last_crawl':None},
            {'url':ORIGIN+'/unindexed/','verdict':'NEUTRAL','coverage':'検出 - インデックス未登録','google_canonical':None,'user_canonical':None,'last_crawl':None},
            {'url':ORIGIN+'/indexed/','verdict':'PASS','coverage':'送信して登録されました','google_canonical':ORIGIN+'/indexed/','user_canonical':ORIGIN+'/indexed/','last_crawl':'2026-12-19T10:00:00Z'},
        ]
        base = {'origin':ORIGIN,'status':'warning','total':3,'judged_count':3,'indexed_count':1,'sitemap_registered':True,
                'public_checks':[{'path':'/','status':'ok'},{'path':'/robots.txt','status':'ok'},{'path':'/sitemap.xml','status':'ok','published_urls':[u['url'] for u in base_checks]}],
                'checks':base_checks}
        put(folder/'2026-12-19.json', {**base,'date':'2026-12-19','checked_at':'2026-12-19T10:00:00+09:00'})
        result = visibility.summary(self.history,ORIGIN,TODAY)
        checks = result['index']['checks']
        self.assertEqual(len(checks), 3)
        self.assertEqual(checks[0]['verdict'], 'NEUTRAL')
        self.assertEqual(checks[0]['coverage'], 'URL が Google に認識されていません')
        self.assertEqual(checks[1]['verdict'], 'NEUTRAL')
        self.assertEqual(checks[1]['coverage'], '検出 - インデックス未登録')
        self.assertEqual(checks[2]['verdict'], 'PASS')
        self.assertEqual(result['index']['indexed_count'], 1)
        self.assertEqual(result['index']['judged_count'], 3)
        self.assertNotIn(ORIGIN+'/unrecognized/', result['index'].get('ready_since', {}))
        self.assertNotIn(ORIGIN+'/unindexed/', result['index'].get('ready_since', {}))
        self.assertTrue(result['index']['registration_waiting'])

    def test_registration_wait_does_not_hide_fetch_or_indexing_errors(self):
        pending = {'url': ORIGIN + '/new/', 'verdict': 'NEUTRAL', 'coverage': '検出 - インデックス未登録',
                   'indexing_state': 'INDEXING_ALLOWED', 'page_fetch_state': 'PAGE_FETCH_STATE_UNSPECIFIED'}
        index = {'origin': ORIGIN, 'public_checks': public_ok(pending['url']), 'sitemap_registered': True, 'total': 1, 'checks': [pending]}
        self.assertTrue(visibility.registration_waiting(index))
        for changed in ({'indexing_state': 'BLOCKED_BY_META_TAG'}, {'robots_txt_state': 'DISALLOWED'},
                        {'page_fetch_state': 'SERVER_ERROR'}, {'coverage': 'noindex'}, {'verdict': None}, {'verdict': 'FAIL'}):
            self.assertFalse(visibility.registration_waiting({**index, 'checks': [{**pending, **changed}]}), changed)
        self.assertFalse(visibility.registration_waiting({**index, 'total': 2}))
        self.assertFalse(visibility.registration_waiting({**index, 'sitemap_registered': False}))
        self.assertFalse(visibility.registration_waiting({**index, 'total': 2, 'public_checks': public_ok(pending['url'], ORIGIN+'/old/'), 'checks': [pending,
            {'url': ORIGIN + '/old/', 'verdict': 'PASS', 'google_canonical': ORIGIN + '/other/'}]}))
        for public in ([{'status': 'ok'}], public_ok(pending['url'])[:2],
                       [*public_ok(pending['url']), {'path':'/','status':'ok'}],
                       public_ok(), public_ok(pending['url'],pending['url']), public_ok('https://other.invalid/'),
                       public_ok(ORIGIN+'/wrong/'), public_ok(None)):
            self.assertFalse(visibility.registration_waiting({**index, 'public_checks':public}), public)

    def test_transition_from_neutral_to_pass_updates_ready_since(self):
        folder = self.history/'search-visibility'
        url = ORIGIN+'/new-article/'
        timestamp_pass = '2026-12-19T14:00:00+09:00'
        checks_neutral = [{'url':url,'verdict':'NEUTRAL','coverage':'検出 - インデックス未登録','google_canonical':None,'user_canonical':None,'last_crawl':None}]
        checks_pass = [{'url':url,'verdict':'PASS','coverage':'送信して登録されました','google_canonical':url,'user_canonical':url,'last_crawl':'2026-12-19T14:30:00Z'}]
        base = lambda checks: {'origin':ORIGIN,'status':'warning' if any(c['verdict']!='PASS' for c in checks) else 'ok','total':1,'judged_count':1,'indexed_count':sum(1 for c in checks if c['verdict']=='PASS'),
                               'sitemap_registered':True,'public_checks':[{'path':'/','status':'ok'},{'path':'/robots.txt','status':'ok'},{'path':'/sitemap.xml','status':'ok','published_urls':[url]}],'checks':checks}
        put(folder/'2026-12-19T100000.json', {**base(checks_neutral),'date':'2026-12-19','checked_at':'2026-12-19T10:00:00+09:00'})
        self.assertEqual(visibility.summary(self.history,ORIGIN,TODAY)['index'].get('ready_since',{}), {})
        put(folder/'2026-12-19T140000.json', {**base(checks_pass),'date':'2026-12-19','checked_at':timestamp_pass})
        self.assertEqual(visibility.summary(self.history,ORIGIN,TODAY)['index'].get('ready_since',{}), {url:timestamp_pass})

    def test_unknown_observation_pauses_eligibility_without_resetting_registration_date(self):
        folder = self.history/'search-visibility'
        url = ORIGIN+'/services/training/'
        passed = {'url':url, 'verdict':'PASS', 'google_canonical':url}
        base = {'origin':ORIGIN, 'date':TODAY.isoformat(), 'total':1, 'public_checks':public_ok(url)}
        def observe(hour, checks, **extra):
            stamp = f'{TODAY.isoformat()}T{hour}:00:00+09:00'
            put(folder/f'{TODAY.isoformat()}T{hour}0000.json', {**base, 'checked_at':stamp, 'checks':checks, **extra})
            return stamp
        first = observe('10',[passed])
        observe('11',[])
        self.assertEqual(visibility.summary(self.history,ORIGIN,TODAY)['index']['ready_since'], {})
        observe('12',[passed])
        self.assertEqual(visibility.summary(self.history,ORIGIN,TODAY)['index']['ready_since'], {url:first})
        observe('12',[passed], public_checks=public_ok())
        self.assertEqual(visibility.summary(self.history,ORIGIN,TODAY)['index']['ready_since'], {})
        observe('13',[{**passed, 'verdict':'NEUTRAL'}])
        recovered = observe('14',[passed])
        self.assertEqual(visibility.summary(self.history,ORIGIN,TODAY)['index']['ready_since'], {url:recovered})


if __name__ == '__main__':
    unittest.main()
