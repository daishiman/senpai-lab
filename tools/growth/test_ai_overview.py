"""順位の送信を増やさず、概要の判定と停止条件を確かめる。"""
from datetime import datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import ai_overview as overview
import free_rank as rank
from test_free_rank import DOMAIN, KEY, NOW, ZONE, account, no_recharge, organic


class OverviewTest(unittest.TestCase):
    def test_only_whole_links_in_the_overview_count(self):
        def outcome(block):
            return overview.classify(dict(organic(), ai_overview=block), '明石', rank.ORIGIN)
        for link in (rank.ORIGIN, 'http://WWW.'+DOMAIN.upper()+'/a?b=c'):
            self.assertEqual(outcome([{'nested': {'items': [[{'target':link}]]}}]), 'cited')
        for link in ('https://other.'+DOMAIN, rank.ORIGIN+'.example/', 'https://example.org/?url='+rank.ORIGIN):
            self.assertEqual(outcome({'references':[{'href':link}]}), 'shown')
        self.assertEqual(outcome({'text':'本文中の言及 '+rank.ORIGIN}), 'shown')
        self.assertEqual(outcome([]), 'absent')
        # 画像の置き場所や本文中のURLは、出典として示されたことにならない。
        for block in ({'text':'概要', 'image':{'url':rank.ORIGIN+'/og.png'}}, {'text':'概要', 'thumbnail':rank.ORIGIN+'/'},
                      {'text':'概要', 'items':[{'type':'image', 'url':rank.ORIGIN+'/a'}]},
                      {'text':'概要', 'references':[{'url':rank.ORIGIN+'/og.png'}]},
                      {'references':[{'link':'https://example.org/', 'snippet':'言及 '+rank.ORIGIN}]}):
            self.assertEqual(outcome(block), 'shown', block)
        # 中継リンクと取得元のエラーは、行き先や中身を確定できない。
        for block in ({'text':'概要', 'references':[{'link':'https://www.google.com/url?q='+rank.ORIGIN}]},
                      {'text':'概要', 'error':'取得できません'}, {'error':'失敗','url':rank.ORIGIN},
                      {'text':'概要','references':[None]}, {'text':'概要','url':{}}):
            self.assertEqual(outcome(block), 'unknown', block)
        deep = {'link':rank.ORIGIN}
        for _ in range(24):
            deep = [deep]
        for block in (None, True, '例', {}, {'new':1}, deep, [rank.ORIGIN]*1001,
                      {'link':'https://['}, {'url':rank.ORIGIN+':bad'}, {'url':'https://other@'+DOMAIN},
                      {'text':'例','link':'/path'}):
            self.assertEqual(outcome(block), 'unknown')

    def test_empty_objects_count_as_unreadable(self):
        obs=overview.Observation({},NOW.date(),rank.TOPICS,5000,0)
        for term in obs.terms:
            obs.record(term,dict(organic(),ai_overview={}),rank.ORIGIN)
        self.assertIn('pause_until',obs.log)

    def test_missing_field_requires_a_confirmed_query(self):
        response = dict(organic(), general={'detected_query':'明石'})
        self.assertEqual(overview.classify(response, '明石', rank.ORIGIN), 'unknown')
        self.assertEqual(overview.classify(response, '明石', rank.ORIGIN, supported=True), 'absent')
        for result in (None, organic(), dict(response, organic=[]), dict(response, spelling={'original_empty':True}),
                       dict(response, general={'detected_query':'別の語'})):
            self.assertEqual(overview.classify(result, '明石', rank.ORIGIN, supported=True), 'unknown')

    def test_only_known_terms_and_decisions_reach_the_screen(self):
        day = NOW.date().isoformat()
        state = {'current':{'day':day}}
        term = rank.schedule()[0]
        for log in (None, {}, {'day':day, 'results':[]}, {'day':'2026-12-31','results':{term:'cited'}},
                    {'day':day, 'results':{'別の語':'cited', term:'応答本文'}}):
            state['ai_overview'] = log
            self.assertEqual(overview.summary(state, rank.TOPICS), {})


class CollectionTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        keyfile = self.root / rank.KEY_NAME
        keyfile.write_text(json.dumps({'key':KEY,'zone':ZONE}))
        keyfile.chmod(0o600)
        self.path = self.root / 'organic-ranks/latest.json'
        self.left = 1248
        self.failures = set()
        self.debit = 1
        self.lag = 0
        self.balances = []
        self.broken = False
        self.third = []
        self.offline = False
        self.calls = []
        self.sent = []
        self.selected = []

    def fetch(self, route, key, body=None):
        self.calls.append(route)
        if route == rank.CREDITS:
            if self.offline and self.selected:
                raise TimeoutError()
            # 直前の送信分は遅れて反映され、その分だけ多く見える。
            self.balances.append(self.left)
            return account(self.balances[max(0, len(self.balances)-1-self.lag)])
        if route == rank.BILLING:
            return no_recharge()
        self.assertEqual(route, rank.SEARCH)
        args = parse_qs(urlsplit(body['url']).query)
        term, place = args['q'][0], args['uule'][0]
        self.sent.append((term,place))
        data = dict(organic(), general={'detected_query':term})
        if 'brd_ai_overview' in args:
            self.assertEqual(args['brd_ai_overview'], ['2'])
            self.assertEqual(body['data_format'], 'parsed_light')
            self.assertEqual(place, rank.LOCATIONS['明石'])
            self.selected.append(term)
            if len(self.selected) in self.failures:
                return rank.notes.decode(b'',200,{'x-brd-error-code':'captcha'})
            self.left -= self.debit
            blocks = [{'text':'概要の本文', 'refs':[rank.ORIGIN+'/hidden']},
                      [{'url':'https://external.example/secret'}], self.third, []]
            if self.broken:
                data['ai_overview'] = {'error':'取得できません'}
            elif len(self.selected) <= len(blocks):
                data['ai_overview'] = blocks[len(self.selected)-1]
        else:
            self.left -= 1
        return data

    def collect(self, offset=0, **options):
        now = NOW + timedelta(days=offset)
        self.selected.clear()
        self.sent.clear()
        with patch.object(rank, 'japan_day', return_value=now.date()), patch.object(rank, 'datetime', wraps=datetime) as clock:
            clock.now.return_value = now
            rank.refresh(self.root, self.root, rank.ORIGIN, now, fetch=self.fetch, wait=lambda _:None, **options)
        return rank.summary(self.root)

    def test_rotation_keeps_the_original_requests_and_discards_raw_values(self):
        self.third = {}  # 読めない概要はこの1件だけ。
        planned = rank.stagger_locations(rank.plan(NOW.date(), self.left))
        report = self.collect()
        self.assertEqual(self.sent, [(q,rank.LOCATIONS[c]) for q,c in planned])
        self.assertEqual(self.calls, [rank.CREDITS,rank.BILLING] + [rank.SEARCH,rank.CREDITS]*40)
        self.assertEqual((report['used'],report['checked'],report['unconfirmed']), (40,40,0))
        first = set(self.selected)
        self.assertEqual(len(first), 5)
        self.assertEqual(first, overview.targets(NOW.date(), rank.TOPICS))
        self.assertEqual(report['ai_overview'], dict(zip(self.selected,['cited','shown','unknown','absent','absent'])))
        for value in ('概要の本文', '/hidden', 'external.example', KEY):
            self.assertNotIn(value, self.path.read_text())
            self.assertNotIn(value, str(report))
        self.assertEqual(self.collect(), report)
        self.assertFalse(self.sent)
        self.collect(1)
        self.assertEqual(len(self.selected), 5)
        self.assertEqual(first | set(self.selected), {'明石 '+topic for topic in rank.TOPICS})

    def test_retry_uses_plain_search_and_eighty_percent_continues(self):
        self.failures = {1}
        report = self.collect()
        self.assertEqual(self.sent[-1], (self.selected[0],rank.LOCATIONS['明石']))
        self.assertEqual(len(self.selected), 5)
        self.assertEqual((report['used'],report['checked'],report['unconfirmed'],report['rechecks']), (41,40,0,1))
        self.assertEqual(report['ai_overview'][self.selected[0]], 'unknown')
        self.failures.clear()
        self.collect(1)
        self.assertEqual(len(self.selected), 5)

    def test_poor_success_rate_suspends_only_the_option_for_seven_days(self):
        self.failures = {1,3}
        report = self.collect()
        self.assertEqual((len(self.selected),report['checked'],report['rechecks']), (5,40,2))
        self.failures.clear()
        for offset in (1,7):
            report = self.collect(offset)
            self.assertFalse(self.selected)
            self.assertEqual(report['ai_overview'], {})
            self.assertEqual(report['checked'], len(self.sent))
            self.assertGreater(report['checked'], 0)
        self.collect(8)
        self.assertEqual(len(self.selected), 5)

    def test_late_balance_updates_do_not_stop_the_option(self):
        self.debit = 2
        report = self.collect()
        self.assertEqual((len(self.selected), report['used'],report['checked'],report['left']), (5,40,40,1203))

    def test_large_debit_suspends_only_the_option_for_seven_days(self):
        self.debit = 7
        report = self.collect()
        self.assertEqual((len(self.selected), report['used'],report['checked'],report['left']), (1,40,40,1202))
        for offset in (1,7):
            self.collect(offset)
            self.assertFalse(self.selected)
            self.assertTrue(self.sent)
        self.debit = 1
        self.collect(8)
        self.assertEqual(len(self.selected), 5)

    def test_extra_debits_are_noticed_behind_a_delayed_balance(self):
        # 1件ごとの差は遅れに隠れるため、その日の累計で止める。
        for lag in (1, 2):
            with self.subTest(lag=lag):
                self.setUp()
                self.debit, self.lag = 4, lag
                report = self.collect()
                self.assertLess(len(self.selected), 5)
                self.assertEqual((report['used'],report['checked'],report['unconfirmed']), (40,40,0))
                self.collect(1)
                self.assertFalse(self.selected)
                self.debit = 1
                self.collect(9)
                self.assertEqual(len(self.selected), 5)

    def test_small_remainder_never_requests_the_option(self):
        self.left = overview.MIN_LEFT + 2
        report = self.collect()
        self.assertEqual(report['checked'], len(self.sent))
        self.assertLessEqual(len(self.selected), 2)
        self.assertGreater(len(self.sent), len(self.selected))
        self.left = overview.MIN_LEFT
        self.collect(1)
        self.assertFalse(self.selected)
        self.assertTrue(self.sent)

    def test_unreadable_overviews_suspend_the_option_without_losing_ranks(self):
        self.broken = True
        report = self.collect()
        self.assertEqual((len(self.selected),report['checked'],report['unconfirmed']), (5,40,0))
        self.assertEqual(set(report['ai_overview'].values()), {'unknown'})
        self.collect(1)
        self.assertFalse(self.selected)
        self.assertTrue(self.sent)

    def test_resume_keeps_the_same_five_terms(self):
        self.offline = True
        self.assertEqual(self.collect()['status'], 'paused')
        first = self.selected[:]
        self.offline = False
        report = self.collect(extend=True)
        self.assertEqual(len(first+self.selected), 5)
        self.assertEqual(set(first+self.selected), overview.targets(NOW.date(), rank.TOPICS))
        self.assertEqual((report['used'],report['checked']), (40,40))

    def test_resume_checks_the_missing_balance_before_the_next_selection(self):
        self.debit = 7
        self.offline = True
        self.assertEqual(self.collect()['status'], 'paused')
        first = self.selected[:]
        self.offline = False
        report = self.collect(extend=True)
        self.assertFalse(self.selected)
        self.assertEqual(list(report['ai_overview']), first)
        self.assertEqual((report['used'],report['checked'],report['unconfirmed']), (40,40,0))

    def test_broken_optional_record_cannot_stop_ranking(self):
        for log in ({'recent':[{}]}, {'balance':{'left':1248}}, {'balance':{'spent':1,'latest':2}}):
            self.left = 1248
            rank.store_json(self.path, {'ai_overview':log})
            report = self.collect()
            self.assertFalse(self.selected)
            self.assertEqual((report['checked'],report['unconfirmed']), (40,0))
