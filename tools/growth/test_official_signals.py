from copy import deepcopy
from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import insights
import official_signals as official

ORIGIN = 'https://example.com'
END = date(2027, 2, 20)
START = date(2026, 12, 26)
PAGES = {path: {'title': title, 'content': content} for path, title, content in (
    ('/services/', '支援内容', '業務の相談を受けます'), ('/services/workflows/', '業務改善', '転記を減らします'),
    ('/articles/a/', '記事', '日報の話'), ('/about/', '紹介', '紹介文'))}
ALLOWED = ['/services/', '/services/workflows/', '/articles/a/']
INTENTS = {'clusters': [
    {'intent': '転記をなくしたい', 'primaryPath': '/services/workflows/', 'relatedPaths': ['/services/'], 'queries': ['兵庫 転記 自動化']},
    {'intent': '費用を知りたい', 'primaryPath': '/services/workflows/', 'relatedPaths': [], 'queries': ['業務改善 費用']}],
    'manualPageUpdates': [{'path': '/articles/a/', 'date': '2027-02-01'}]}


class OfficialSignalsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.history = self.root / 'history'
        self.write(self.root / 'site/src/data/search-intents.json', INTENTS)
        self.data = {}
        for target in (patch.object(official, 'daily_report', self.report), patch('knowledge.daily_report', self.report),
                       patch.object(official, 'search_comparison_start', return_value=START)):
            target.start()
            self.addCleanup(target.stop)

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')

    def report(self, history, day, origin, scope):
        found = self.data.get((day, scope))
        if found is None:
            raise ValueError('未取得')
        return found

    def fill(self, scope, first, last, rows, **extra):
        for offset in range((last - first).days + 1):
            self.data[(first + timedelta(days=offset), scope)] = deepcopy({'rows': rows, **extra})

    def ranks(self, *rows, scope='overall', kind='web'):
        return [{'property': 'website', 'status': 'ok', 'scope': scope, 'dimensions': ['page', 'query'], 'searchType': kind,
                 'rows': [{'keys': [ORIGIN + path, query], 'impressions': views, 'position': position} for path, query, views, position in rows]}]

    def refresh(self, references=(), end=END, allowed=ALLOWED):
        return official.refresh(self.history, ORIGIN, end + timedelta(days=3), end, PAGES, allowed, references, self.root)

    def kinds(self, found):
        return [(row['kind'], row['path']) for row in found['signals']]

    def test_only_reported_recent_ai_citations_for_an_exact_public_page_count(self):
        path = '/services/workflows/'
        end = END + timedelta(days=3)
        page = {'label': ORIGIN + path, 'citations': 4}
        data = {'source': 'bing_ai_performance_csv', 'status': 'observed', 'start': END.isoformat(),
                'end': end.isoformat(), 'pages': [page, {}, None, {**page, 'citations': True},
                        {**page, 'citations': 0}, {**page, 'label': ORIGIN + '/private/'},
                        {**page, 'label': ORIGIN + path + '?q=1'}, {**page, 'label': ORIGIN + '.example.org' + path}]}
        with patch('bing_webmaster.load_summary', return_value={'ai_performance': data}):
            result = self.refresh()
            self.assertEqual(self.kinds(result).count(('citation', path)), 1)
            row = next(row for row in result['signals'] if row['kind'] == 'citation')
            self.assertIsNone(row['impressions'])
            self.assertEqual(row['citations'], 4)
            self.assertNotIn('4', str(official.focus(row)))
            self.assertIn(path, insights._official_item(row, None)['title'])
            for change in ({'end': (end + timedelta(days=1)).isoformat()}, {'start': end.isoformat(), 'end': END.isoformat()},
                           {'start': (end - timedelta(days=28)).isoformat()}, {'end': None}, {'pages': None},
                           {'status': 'unavailable'}, {'source': 'bing_webmaster_ui'}):
                with self.subTest(change=change), patch.dict(data, change):
                    self.assertNotIn(('citation', path), self.kinds(self.refresh()))

    def test_days_with_our_own_automatic_searches_are_never_used(self):
        self.complete(date(2026, 12, 1), date(2026, 12, 27), {'/services/': [900, 0]})
        found = self.refresh(end=date(2026, 12, 25))
        self.assertEqual((found['days'], found['from']), (0, None))
        self.assertEqual({kind for kind, _ in self.kinds(found)}, {'rotation'})
        found = self.refresh(end=date(2026, 12, 27))
        self.assertEqual((found['days'], found['from']), (2, '2026-12-26'))
        self.complete(date(2026, 12, 28), date(2026, 12, 28), {})
        self.assertEqual(self.refresh(end=date(2026, 12, 28))['days'], 2)
        with patch.object(official, 'search_comparison_start', return_value=None):
            self.assertEqual(len(official.usable_days(self.history, ORIGIN, date(2026, 12, 1), date(2026, 12, 3))), 3)

    def test_query_needs_repeated_views_a_reachable_position_and_a_word_missing_from_the_page(self):
        days = END - timedelta(days=1), END
        self.fill('queries', *days, {'/services/': {'兵庫 転記': [2, 1], '業務 相談': [9, 0], '圏外 語': [9, 0], '順位不明 語': [9, 0]}, '/about/': {'兵庫 転記': [9, 0]}})
        self.data[(END, 'queries')]['rows']['/services/']['一日 だけ'] = [9, 0]
        self.fill('overall', *days, {'/services/': [30, 1]}, extended=[
            *self.ranks(('/services/', '兵庫 転記', 1, 4), ('/services/', '兵庫 転記', 3, 8), ('/services/', '業務 相談', 1, 3), ('/services/', '圏外 語', 1, 40), ('/services/', '一日 だけ', 1, 3),
                        ('/services/', '順位不明 語', 1, None)),
            *self.ranks(('/services/', '順位不明 語', 1, 3), kind='image'), '壊れた行'])
        self.data[(END, 'overall')]['extended'][0]['rows'].append(None)
        found = [row for row in self.refresh()['signals'] if row['kind'] == 'query']
        self.assertEqual([row['path'] for row in found], ['/services/'])
        self.assertEqual(found[0]['evidence'], ['「兵庫 転記」表示 4回・クリック 2回・2日・平均順位 7.0'])
        self.assertEqual((found[0]['impressions'], found[0]['intents']), (4, ['転記をなくしたい']))
        self.assertNotIn('兵庫', json.dumps(official.focus(found[0]), ensure_ascii=False))

    def test_words_written_without_spaces_are_compared_word_by_word(self):
        words = official.vocabulary([{'queries': ['兵庫 AI 業務効率化', 'AI業務効率化 事例']}])
        text = official.normalized('兵庫県の会社で、AIを使い業務効率化を進めます')
        for query, missing in (('兵庫AI業務効率化', False), ('AIの業務効率化', False), ('AI業務効率化', False),
                               ('AI業務効率化事例', True), ('AI業務効率化の事例', True), ('兵庫 事例', True),
                               # 1語に続けて書かれ、登録済みの単語に分けられない語は、公開文にないと言い切れない。
                               ('AI配車表作成', False), ('のに', False), ('兵庫 配車', True)):
            with self.subTest(query):
                self.assertIs(official.lacks(query, text, words), missing)

    def test_searches_made_by_the_owner_do_not_become_evidence(self):
        days = END - timedelta(days=1), END
        self.fill('queries', *days, {'/services/': {'兵庫　転記': [5, 0]}})
        self.fill('overall', *days, {}, extended=self.ranks(('/services/', '兵庫　転記', 5, 4)))
        self.assertIn(('query', '/services/'), self.kinds(self.refresh([{'query': '別の語', 'searched_on': END.isoformat()}, {'query': '', 'searched_on': END.isoformat()}])))
        # 日本時間で検索した日は、米国太平洋時間では前日にもまたがる。
        self.assertNotIn(('query', '/services/'), self.kinds(self.refresh([{'query': '兵庫 転記', 'searched_on': END.isoformat()}])))

    def test_rank_rotation_requires_current_and_resumable_measurements(self):
        import free_rank, rank_review
        with patch.object(free_rank,'summary',return_value={}) as fetch:
            for day, status, resume in [(END,'blocked',True),(END,'paused',False),(END-timedelta(days=1),'ok',True)]:
                fetch.return_value = {'day':day.isoformat(),'status':status,'can_resume':resume}
                self.assertEqual(rank_review.for_rotation(self.history,END), [])
            fetch.return_value={'day':END.isoformat(),'status':'paused','can_resume':True,'rows':[]}
            self.assertEqual(rank_review.for_rotation(self.history,END), [])

    def test_akashi_is_first_and_all_repeated_topics_keep_their_evidence(self):
        import free_rank, rank_review
        terms = ['神戸 AI 業務自動化','明石 AI 業務自動化','西宮 AI 業務自動化']
        rows = [{'city': city, 'term':term, 'day':END.isoformat(), 'depth':8, 'position':6,
                 'results':[], 'samples':[{'day':(END - timedelta(days=1)).isoformat(),'depth':8,'position':4}]}
                for term in terms for city in free_rank.LOCATIONS]
        with patch.object(free_rank, 'schedule', return_value=terms):
            review, = rank_review.findings({'rows':rows,'day':END.isoformat()})
        self.assertEqual(review['term'],terms[1])
        self.assertEqual([row['term'] for row in review['observations']],terms)

    def test_regional_query_with_a_complete_page_still_gets_a_review_when_not_clicked(self):
        data = deepcopy(INTENTS)
        data['clusters'][0]['focus'] = {'purpose': 'consultation'}
        self.write(self.root / 'site/src/data/search-intents.json', data)
        days = END - timedelta(days=1), END
        path = '/services/workflows/'
        self.fill('queries', *days, {path: {'兵庫県転記自動化': [4, 0], '神戸 相談': [8, 2], '兵庫 補助金': [8, 0], '神戸 助成 金': [10, 0]}})
        self.fill('overall', *days, {}, extended=self.ranks((path, '兵庫県転記自動化', 4, 12),
                                                              (path, '兵庫 補助金', 8, 2), (path, '神戸 助成 金', 10, 2)))
        signals = self.refresh()['signals']
        self.assertNotIn(('query', path), [(row['kind'], row['path']) for row in signals])
        rows = [row for row in signals if row['kind'] == 'regional']
        self.assertEqual([(row['path'], row['impressions']) for row in rows], [(path, 8)])
        self.assertNotIn('兵庫県転記', str(official.focus(rows[0])))
        self.assertIn('対応地域', official.focus(rows[0])['aim'])
        self.fill('queries', *days, {path: {'兵庫県転記自動化': [4, 1]}})
        self.assertNotIn(('regional', path), self.kinds(self.refresh()))

    def test_regional_variants_share_days_but_not_page_metrics(self):
        data = deepcopy(INTENTS)
        data['clusters'][0]['focus'] = {'purpose': 'consultation'}
        self.write(self.root / 'site/src/data/search-intents.json', data)
        first, last = END - timedelta(days=1), END
        primary, related, other = '/services/workflows/', '/services/', '/articles/a/'
        for day, query in [(first, '兵庫県転記自動化'), (last, '兵庫 転記 自動化')]:
            self.fill('queries', day, day, {path: {query: [n, 0]} for path, n in [(primary, 2), (related, 6), (other, 5)]})
            self.fill('overall', day, day, {}, extended=self.ranks((primary, query, 2, 6), (related, query, 6, 4), (other, query, 5, 3)))
        result = self.refresh()
        self.assertEqual({r['role'] for r in result['regional_routes']}, {'主ページ', '関連ページ', '想定外'})
        region = [row for row in result['signals'] if row['kind'] == 'regional']
        self.assertEqual([(r['path'], r['impressions']) for r in region], [(primary, 4)])
        self.assertEqual(region[0]['intents'], [INTENTS['clusters'][0]['intent']])
        self.assertNotIn(('query', other), self.kinds(result))
        self.assertFalse(self.refresh([{'query': '兵庫 転記 自動化', 'searched_on': last.isoformat()}])['regional_routes'])
        self.data[(first, 'overall')]['extended'] = []
        self.assertFalse(self.refresh()['regional_routes'])

    def test_all_daily_combinations_have_destinations_and_keep_local_only_topics(self):
        import free_rank, rank_review
        indexed = official.regional_targets(official.clusters())
        targets = rank_review.destinations()
        for term in free_rank.schedule():
            self.assertIn(targets[term], rank_review.CHECKS)
            self.assertIn(targets[term], indexed[official.regional_key(term)], term)
        self.assertEqual(official.regional_key('兵庫県西宮市 AI導入'), '西宮ai導入')
        self.assertNotIn('伊丹転記自動化', official.regional_targets(INTENTS['clusters']))

    def test_kobe_efficiency_has_one_primary_destination_in_the_live_config(self):
        matches = {entry['primaryPath'] for entry in official.clusters()
                   for term in entry['queries'] if official.regional_key(term) == official.regional_key('神戸市AI業務効率化')}
        self.assertEqual(matches, {'/'})

    def test_related_click_even_on_one_day_blocks_zero_click_suggestion(self):
        day = END - timedelta(days=1)
        path, related = '/services/workflows/', '/services/'
        query = '姫路 転記 自動化'
        data = deepcopy(INTENTS)
        data['clusters'][0]['queries'] = [query]
        file = self.root / 'site/src/data/search-intents.json'
        self.write(file, data)
        self.fill('queries', day, END, {path: {'姫路市転記自動化': [4, 0]}})
        self.fill('overall', day, END, {}, extended=self.ranks((path, '姫路市転記自動化', 4, 8)))
        self.assertIn(('regional', path), self.kinds(self.refresh()))
        self.data[(END, 'queries')]['rows'][related] = {query: [1, 1]}
        self.assertNotIn(('regional', path), self.kinds(self.refresh()))
        data['clusters'][1]['queries'] = [query]
        data['clusters'][1]['primaryPath'] = related
        self.write(file, data)
        self.data[(END, 'queries')]['rows'].pop(related)
        result = self.refresh()
        self.assertEqual(result['regional_routes'][0]['role'], '要確認')
        self.assertNotIn(('regional', path), self.kinds(result))

    def test_unclicked_pages_and_ai_appearances_become_candidates(self):
        self.fill('overall', END - timedelta(days=1), END, {'/services/': [25, 0], '/services/workflows/': [40, 1], '/articles/a/': [24, 0], '/about/': [90, 0]}, extended=None)
        self.fill('generativeAi', END - timedelta(days=1), END, {'/services/workflows/': [1, 0]})
        self.data[(END, 'generativeAi')] = {'rows': {'/services/workflows/': [1, 0], '/articles/a/': [1, 0], '/services/': [0, 0]}}
        found = self.refresh()
        self.assertEqual(self.kinds(found), [('page', '/services/'), ('ai', '/services/workflows/'), ('rotation', '/articles/a/')])
        self.assertEqual(found['signals'][1]['intents'], ['転記をなくしたい', '費用を知りたい'])

    def test_turn_comes_sooner_for_pages_with_more_intents_and_never_skips_the_rest(self):
        for name, row in {'a': {'status': 'updated', 'path': '/services/', 'recorded_at': '2027-02-10T11:00:00+09:00'},
                          'b': {'status': 'skipped', 'path': '/services/', 'period_end': '2027-01-01'},
                          'c': {'status': 'pending', 'path': '/services/workflows/', 'period_end': '2027-02-19'},
                          'd': {'status': 'pending', 'path': '/articles/a/', 'period_end': '2027-02-03', 'page_missing': True},
                          'e': {'status': 'failed', 'path': '/articles/a/', 'period_end': '2027-02-05'}}.items():
            self.write(self.history / 'improvements' / name / 'status.json', row)
        found = self.refresh()
        self.assertEqual({path: row['evidence'][0] for (_, path), row in zip(self.kinds(found), found['signals'])},
                         {'/services/workflows/': '最後の確認 記録なし', '/services/': '最後の確認 2027-02-10', '/articles/a/': '最後の確認 2027-02-05'})
        # 同じ日に確認したページは意図の多い方が先。意図のないページも、日数がたてば先に回る。
        entries = [{'primaryPath': '/x/', 'relatedPaths': ['/y/'], 'queries': [], 'intent': '目的'}]
        for checked, order in (({'/x/': '2027-02-10', '/y/': '2027-02-10', '/z/': '2027-02-10'}, ['/x/', '/y/', '/z/']),
                               ({'/x/': '2027-02-18', '/y/': '2027-02-18', '/z/': '2027-02-01'}, ['/z/', '/x/', '/y/'])):
            with patch.object(official, 'last_checked', return_value=checked):
                self.assertEqual([row['path'] for row in official.rotation_signals(self.history, date(2027, 2, 20), ['/z/', '/y/', '/x/'], set(), entries)], order)
                # 管理画面の推奨と自動改善も、同じ順番で並ぶ。
                rows = official.rotation_signals(self.history, date(2027, 2, 20), ['/z/', '/y/', '/x/'], set(), entries)
                self.assertEqual([row['path'] for row in insights.rank([insights._official_item(row, None) | {'path': row['path']} for row in rows])], order)

    def test_valid_two_city_pairs_are_still_reviewable_after_a_partial_outage(self):
        import rank_review
        import free_rank
        stamp=END.isoformat()
        rows=[]
        for j,term in enumerate(free_rank.schedule()[:4]):
            for city in free_rank.LOCATIONS:
                previous={'day':(END-timedelta(days=1)).isoformat(),'position':6,'depth':8}
                row={'term':term,'city':city,'day':stamp,'depth':9,'position':4,'samples':[],'results':[]}
                if j==1:
                    row['position']=1
                if j>=2:
                    row['samples']=[previous]
                rows.append(row)
        report={'day':stamp,'rows':rows,'status':'paused','can_resume':True}
        with patch.object(free_rank,'summary',return_value=report), patch.object(rank_review,'destinations',return_value={r['term']:'/'for r in rows}):
            selected=rank_review.for_rotation(self.history,END)
            self.assertEqual((selected[0]['term'],selected[0]['count']),(rows[4]['term'],3))
            report['status']='blocked'
            self.assertEqual(rank_review.for_rotation(self.history,END),[])
            self.assertEqual(rank_review.findings({**report,'day':'broken'}),[])
            self.assertEqual(rank_review.findings({**report,'rows':[]}),[])
        self.assertFalse(rank_review.outside_top_three({'depth':3,'position':None}))
        self.assertTrue(rank_review.outside_top_three({'depth':10,'position':None}))
        self.assertIn('取得6件',rank_review.observation({'city':'明石','depth':6,'position':None}))

    def test_organic_review_requires_consecutive_days_and_both_cities(self):
        import rank_review
        import free_rank
        day = END
        yesterday = (day - timedelta(days=1)).isoformat()
        target = '/services/workflows/'
        terms = ['明石 AI 業務自動化','兵庫 AI 業務自動化']
        links = [{'host':'example.org', 'page':'/', 'title':'他社の見出し'}] * 7
        sample = {'day':yesterday, 'depth':7, 'position':5}
        row = {'day':day.isoformat(), 'links':links, 'samples':[sample]}
        state = {'current':{'day':day.isoformat(), 'status':'partial'}, 'locations':{
            '明石':{term:row for term in terms}, '東京':{term:row for term in terms}}}
        file = self.history / 'organic-ranks/latest.json'
        self.write(file,state)
        catalog = rank_review.destinations()
        self.assertEqual(set(free_rank.schedule()) - set(catalog),set())
        items = rank_review.for_rotation(self.history, day)
        self.assertEqual(len(items),1)
        self.assertEqual((items[0]['count'],items[0]['path'],items[0]['sites']),(2,target,['example.org']))
        self.assertIn('取得7件に掲載なし',items[0]['evidence'])
        with patch.object(official,'last_checked',return_value={}):
            rows = official.rotation_signals(self.history, day, ['/', '/a/', '/b/', target], set(), [])
            self.assertEqual([s['path'] for s in rows], ['/',target,'/a/'])
            self.assertIn(terms[0],rows[1]['evidence'][1])
            self.assertIn('AIに任せる',official.focus(rows[1])['aim'])
            self.assertNotIn('他社の見出し',str(rows))
            self.assertEqual(official.rotation_signals(self.history,day,[target],set(),[])[0]['path'],target)
            self.assertFalse(official.rotation_signals(self.history,day,[target],{target},[]))
        with patch.object(official,'last_checked',return_value={target:yesterday}):
            self.assertNotIn('rank_review',official.rotation_signals(self.history, day,[target],set(),[])[0])
        self.assertFalse(rank_review.for_rotation(self.history,day+timedelta(days=1)))
        state['current']['status']='paused'
        self.write(file,state)
        self.assertFalse(rank_review.for_rotation(self.history,day))
        state['current']['can_resume']=True
        self.write(file,state)
        self.assertEqual(len(rank_review.for_rotation(self.history,day)),1)
        self.assertFalse(rank_review.outside_top_three({'depth':2,'position':None}))
        self.assertFalse(rank_review.outside_top_three({'depth':7,'position':3}))
        report=free_rank.summary(self.history)
        self.assertFalse(rank_review.findings({'rows':[]}))
        self.assertFalse(rank_review.findings({**report,'day':'unknown'}))
        report['rows'][0].update(samples=[],position=6)
        report['rows'][2]['day']=yesterday
        single=rank_review.findings(report)[0]
        self.assertIn('明石 6位',single['evidence'])
        self.assertFalse(single['repeat'])
        self.assertEqual(single['count'],1)

    def test_every_page_gets_its_turn(self):
        """毎日1ページずつ見送っても、意図のないページが後回しのまま残らない。"""
        names = [f'/{number}/' for number in range(17)]
        entries = [{'primaryPath': path, 'relatedPaths': names[:4], 'queries': [], 'intent': '目的'} for path in names[:6] for _ in range(3)]
        checked, turns = {}, []
        with patch.object(official, 'last_checked', return_value=checked):
            for offset in range(180):
                day = date(2026, 12, 27) + timedelta(days=offset)
                path = official.rotation_signals(self.history, day, names, set(), entries)[0]['path']
                checked[path] = day.isoformat()
                turns.append(path)
        self.assertEqual(set(turns), set(names))
        self.assertGreater(turns.count('/0/'), turns.count('/16/'))

    def test_only_a_wait_for_the_owner_puts_a_page_behind_others(self):
        waiting = {'status': 'pending', 'interview_id': 'a' * 64}
        self.assertTrue(official.set_aside({**waiting, 'pending_reason': official.OWNER_CONFIRMATION}))
        # AIの利用枠を待っただけの日は、判断していないため、確かめた日に数えない。
        self.assertFalse(official.set_aside(waiting))
        self.assertFalse(official.set_aside({**waiting, 'pending_reason': 'ai_wait'}))

    def test_edits_close_only_the_existing_rotation_for_the_same_page(self):
        item = {'kind':'rotation', 'path':'/articles/a/'}
        query = {**item, 'kind':'query'}
        other = {**item, 'path':'/services/'}
        settings = self.root / 'site/src/data/search-intents.json'
        self.write(settings, {'manualPageUpdates':[{'path':item['path'], 'date':END.isoformat()}]})
        report = {'date':END.isoformat(), 'signals':[item, other, query]}
        with patch.object(official, 'ROOT', self.root), patch.object(official, 'latest', return_value=report):
            self.assertEqual(official.signals(self.history, END), [other, query])
            report['date'] = (END + timedelta(days=1)).isoformat()
            self.assertEqual(official.signals(self.history, END + timedelta(days=1)), [item, other, query])

    def test_candidates_are_not_made_without_public_pages(self):
        with self.assertRaises(ValueError):
            self.refresh(allowed=['/missing/'])
        self.assertEqual(official.signals(self.history, END), [])

    def test_latest_record_is_reused_only_for_a_week(self):
        saved = self.refresh()
        day = END + timedelta(days=3)
        self.assertEqual(official.latest(self.history, day + timedelta(days=official.KEEP_DAYS - 1)), saved)
        self.assertEqual(official.signals(self.history, day), saved['signals'])
        self.assertEqual(official.latest(self.history, day + timedelta(days=official.KEEP_DAYS)), {})

    def complete(self, first, last, rows):
        self.fill('overall', first, last, rows)
        for scope in ('queries', 'generativeAi'):
            self.fill(scope, first, last, {})

    def test_effect_waits_for_28_days_then_compares_the_same_page(self):
        verified, changed = '2027-01-23T11:00:00+09:00', date(2027, 1, 22)
        compare = lambda end=changed + timedelta(days=28): official.compare(self.history, ORIGIN, '/services/', verified, end)
        self.assertIsNone(compare(changed + timedelta(days=27)))
        self.complete(changed - timedelta(days=10), changed - timedelta(days=1), {'/services/': [10, 1]})
        self.complete(changed, changed, {'/services/': [999, 999]})
        self.complete(changed + timedelta(days=1), changed + timedelta(days=10), {'/services/': [20, 4]})
        found = compare()
        self.assertEqual((found['baseline_days'], found['observed_days'], found['baseline_views'], found['views']), (10, 10, 100, 200))
        self.assertAlmostEqual(found['difference'], 0.1)
        self.assertNotIn('status', found)

    def test_recent_empty_days_are_not_counted_as_zero_views(self):
        verified, changed = '2027-01-23T11:00:00+09:00', date(2027, 1, 22)
        end = changed + timedelta(days=28)
        self.complete(changed - timedelta(days=10), changed - timedelta(days=1), {'/services/': [10, 1]})
        self.complete(changed + timedelta(days=1), end - timedelta(days=5), {'/services/': [10, 2]})
        for scope in ('overall', 'generativeAi', 'queries'):
            self.fill(scope, end - timedelta(days=4), end, {})
        days = lambda until: official.compare(self.history, ORIGIN, '/services/', verified, until)['observed_days']
        # 直近3日の空は数えない。それより前の空と、3日たった後の空は0回として数える。
        self.assertEqual((days(end), days(end + timedelta(days=3))), (25, 28))
        self.fill('generativeAi', end, end, {'/services/': [1, 0]})
        # 生成AI面の表示だけがあり検索全体が空の日も未確定。
        self.assertEqual((days(end), days(end + timedelta(days=3))), (25, 27))
        self.fill('overall', end, end, {'/services/': [1, 0]})
        self.assertEqual(days(end), 26)

    def test_partial_empty_day_cannot_complete_a_comparison(self):
        changed = END - timedelta(days=28)
        self.complete(changed - timedelta(days=7), changed - timedelta(days=1), {'/': [10, 2]})
        self.complete(changed + timedelta(days=1), changed + timedelta(days=6), {'/': [10, 1]})
        self.fill('overall', END, END, {})
        result = official.compare(self.history, ORIGIN, '/', str(changed), END)
        self.assertEqual((result['observed_days'], result.get('status')), (6, official.UNMEASURABLE))
        self.assertNotIn('difference', result)

    def test_effect_without_enough_records_is_unmeasurable_not_zero(self):
        verified, changed = '2027-01-23T11:00:00+09:00', date(2027, 1, 22)
        end = changed + timedelta(days=28)
        self.complete(changed + timedelta(days=1), end, {'/services/': [10, 1]})
        self.complete(changed - timedelta(days=3), changed - timedelta(days=1), {'/services/': [100, 1]})
        found = official.compare(self.history, ORIGIN, '/services/', verified, end)
        self.assertEqual(found['status'], official.UNMEASURABLE)
        self.assertIn('変更前 3日・300表示', found['reason'])
        self.assertNotIn('difference', found)
        # 集計はあるがページの行がない日は、0回として日数に数える。
        self.complete(changed - timedelta(days=10), changed - timedelta(days=1), {})
        found = official.compare(self.history, ORIGIN, '/services/', verified, end)
        self.assertEqual((found['baseline_days'], found['baseline_views'], found['status']), (10, 0, official.UNMEASURABLE))


if __name__ == '__main__':
    unittest.main()
