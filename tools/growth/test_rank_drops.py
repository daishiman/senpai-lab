"""架空の語で、同じ条件の確認日だけをつなぐ。"""
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import insights
import free_rank
import rank_drops
import rank_review


TERM = '星の砂時計'
UNCHECKED = {'lost':0, 'new':0, 'returned':0, 'returned_or_new':0, 'watch':0, 'down':0}


def sample(day, position, depth=10):
    return {'day': f'2027-02-{day:02}', 'position': position, 'depth': depth}


def row(*positions, term=TERM, city='北町', device='mobile'):
    samples = [sample(day, pos) for day, pos in enumerate(positions, 1)]
    return dict(samples[-1], term=term, city=city, device=device, samples=samples)


class RankDropsTest(unittest.TestCase):
    def setUp(self):
        catalog = patch.object(rank_review, 'destinations', return_value={TERM: '/'})
        catalog.start()
        self.addCleanup(catalog.stop)

    def test_same_term_city_device_and_day(self):
        rows = [row(2), row(None, city='南町'), row(None, device='desktop'),
                row(None, term='月の砂時計'), row(3, None, term='古い語')]
        report = {'daily': [TERM, '未送信'], 'related': [TERM, '月の砂時計'], 'rows': rows}
        self.assertEqual(rank_drops.summary(report), {'checked': 0, 'checked_by_kind': UNCHECKED, 'total': 3, 'items': []})
        rows.extend([dict(rows[0], **sample(3, None)), row(4, None, city='東町')])
        result = rank_drops.summary(report)
        self.assertEqual(result['checked'], 1)
        self.assertEqual([(item['city'], item['kind'], item['investigate']) for item in result['items']],
                         [('北町', 'lost', False), ('東町', 'lost', False)])

    def test_latest_sample_does_not_also_count_as_a_mobile_result(self):
        mixed = row(2, None)
        del mixed['device']
        mixed['samples'][-1]['device'] = 'desktop'
        self.assertEqual(rank_drops.summary({'rows': [mixed]}),
                         {'checked': 0, 'checked_by_kind': UNCHECKED, 'total': 1, 'items': []})

    def test_review_requires_mobile_on_both_days(self):
        rows = [dict(row(5, 6, city=city), results=[]) for city in free_rank.LOCATIONS]
        report = {'day': rows[0]['day'], 'rows': rows}
        with patch.object(free_rank, 'schedule', return_value=[TERM]):
            for entry in rows:
                entry['samples'][0]['device'] = 'desktop'
            self.assertEqual(rank_drops.summary(report)['checked'], 0)
            self.assertFalse(rank_review.findings(report)[0]['repeat'])
            for entry in rows:
                del entry['device']
                entry['samples'][-1]['device'] = 'desktop'
            self.assertEqual(rank_review.findings(report), [])

    def saved(self, samples):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        history = Path(folder.name)
        record = {'day': '2027-02-02', 'links': [{'host':'example.org','page':'/','title':'他社'}]*10, 'samples':samples}
        state = {'current': {'day':'2027-02-09','status':'partial','used':2,'sent':[[TERM,'明石'],['欠損','明石']],
                             'issues':[dict(seq=1,term=TERM,city='明石',cause='timeout')]},
                 'last': {TERM:record, '欠損':None, '読めない語':dict(record,links=[None])},
                 'diagnostics': {'2027-02-01': {'issues':[dict(seq=1,term=TERM,city='明石',cause='不明')]}}}
        free_rank.store_json(history / 'organic-ranks/latest.json', state)
        with patch.object(free_rank,'schedule',return_value=[TERM]):
            return free_rank.summary(history)

    def test_lost_skips_shallow_and_unconfirmed_days(self):
        first = row(3, None)
        old = {'day':'2027-02-08', 'position':7}
        first['samples'] += [sample(3, None, 4), sample(4, 2, 3), sample(5, 0), sample(6, 12),
                             {'day': '2027-02-07', 'depth': 8}, old]
        # 壊れた標本は、各判定に渡す前に保存記録の入口で除く。
        report = self.saved(first['samples'])
        first, = report['rows']
        self.assertIn(old, first['samples'])
        item, = rank_drops.summary(report)['items']
        self.assertEqual(item['latest'], sample(2, None))
        self.assertFalse(item['investigate'])
        self.assertNotIn('check', item)
        first.update(sample(10, None, 5))
        first['samples'].reverse()
        item, = rank_drops.summary(report)['items']
        self.assertEqual(item['kind'], 'lost')
        self.assertTrue(item['investigate'])
        self.assertEqual(item['last_listed'], sample(1, 3))
        self.assertEqual(item['previous'], sample(2, None))
        self.assertEqual(item['latest'], sample(10, None, 5))
        self.assertEqual(item['path'], '/')
        check = item['check']
        self.assertLess(check.index('公開'), check.index(rank_review.CHECKS['/']))
        self.assertLess(check.index(rank_review.CHECKS['/']), check.index('重なって'))
        self.assertNotRegex(check, '題名|説明文')

    def test_absence_is_known_only_down_to_the_depth_that_was_read(self):
        def found(*samples):
            return rank_drops.summary({'rows': [dict(samples[-1], term=TERM, city='北町', device='mobile', samples=list(samples))]})['items']

        # 10位だった語は、5位までの結果だけでは掲載なしと言えない。
        self.assertEqual(found(sample(1, 10), sample(2, None, 5), sample(3, None, 5)), [])
        self.assertEqual(found(sample(1, None, 5), sample(2, 10)), [])
        # 直前の回が浅ければ、掲載なしが2回続いたとは数えない。
        item, = found(sample(1, 8), sample(2, None, 5), sample(3, None))
        self.assertEqual((item['kind'], item['investigate']), ('lost', False))
        item, = found(sample(1, 5), sample(2, None, 5), sample(3, None, 5))
        self.assertEqual((item['kind'], item['investigate']), ('lost', True))

    def test_unreadable_samples_do_not_hide_the_other_days(self):
        first = row(2, None)
        first['samples'] += [None, '不正', dict(sample(3, None), day='unknown'), dict(sample(4, None), day=20270204), dict(sample(5, 1), day=None)]
        report = self.saved(first['samples'] + [dict(sample(6, 3), device=[])])
        self.assertEqual(report['rows'][0]['samples'], [sample(1, 2), sample(2, None)])
        item, = rank_drops.summary(report)['items']
        self.assertEqual((item['kind'], item['latest']), ('lost', sample(2, None)))
        self.assertEqual(rank_drops.summary(self.saved(None)),
                         {'checked': 0, 'checked_by_kind': UNCHECKED, 'total': 1, 'items': []})

    def test_two_drops_share_the_previous_seven_checks(self):
        base = [10, 10, 10, 10, 2, 2, 2, 2]
        def changes(*positions):
            return rank_drops.summary({'rows': [row(*positions)]})['items']

        self.assertFalse(changes(*base, 4, 4))
        self.assertFalse(changes(*base, 5, 4))
        watch, = changes(*base, 5)
        self.assertEqual((watch['kind'], watch['investigate'], watch['median']), ('watch', False, 2))
        down, = changes(*base, 5, 6)
        self.assertEqual((down['kind'], down['investigate'], down['median']), ('down', True, 2))
        self.assertEqual((down['previous'], down['latest']), (sample(9, 5), sample(10, 6)))
        self.assertEqual(down['path'], '/')
        self.assertFalse(changes(2, 5, 6))
        self.assertFalse(changes(*([None] * 7), 5, 6))

    def test_checked_by_kind_requires_enough_history_for_each_change(self):
        rows = [row(2, None), row(2, None, city='南町'), row(None, 4, term='月'), row(2, 5, 6, term='星')]
        result = rank_drops.summary({'rows': rows})
        self.assertEqual(result['checked'], 3)
        self.assertEqual(result['checked_by_kind'], {'lost':2, 'new':1, 'returned':0, 'returned_or_new':1, 'watch':0, 'down':0})
        rows.extend([row(*([3]*8), term='星', city='南町'), row(*([3]*9), term='空'),
                     row(2, None, 3, term='風'), row(None, None, term='雲')])
        self.assertEqual(rank_drops.summary({'rows': rows})['checked_by_kind'],
                         {'lost':4, 'new':2, 'returned':1, 'returned_or_new':3, 'watch':2, 'down':1})

    def test_gaps_do_not_break_a_pair_or_supply_a_rank(self):
        history = row(2, 2, 2, None, 3, 3, 3, 6, None, 6)
        history['samples'][8]['depth'] = 4
        item, = rank_drops.summary({'rows': [history]})['items']
        self.assertEqual((item['kind'], item['median']), ('down', 2.5))
        self.assertEqual(item['previous'], sample(8, 6))

    def test_returned_and_new_need_a_confirmed_absence(self):
        rows = [row(5, None, None, 2), row(None, 7, city='南町'), row(None, None, city='東町'),
                row(1, city='西町'), row(3, 3, city='中町')]
        result = rank_drops.summary({'rows': rows})
        # 地点によって復帰と新規に分かれても、画面の「戻った」の分母は1語。
        self.assertEqual(result['checked_by_kind']['returned_or_new'], 1)
        back, new = result['items']
        self.assertEqual((back['kind'], back['last_listed']), ('returned', sample(1, 5)))
        self.assertEqual((new['kind'], new['last_listed']), ('new', None))
        self.assertFalse(back['investigate'] or new['investigate'])

    def test_saved_successes_only_and_no_automatic_rotation(self):
        with TemporaryDirectory() as folder, patch.object(free_rank, 'schedule', return_value=[TERM]):
            history = Path(folder)
            day = '2027-02-05'
            state = {'current': {'day': day, 'status': 'partial', 'sent': [[TERM, '明石']], 'used': 1,
                                 'issues': [{'seq': 1, 'term': TERM, 'city': '明石', 'cause': 'timeout'}]},
                     'locations': {'明石': {TERM: {'day': '2027-02-04', 'device': 'mobile',
                         'samples': [sample(1, 3), sample(2, None), sample(4, None)],
                         'links': [{'host': 'example.org', 'page': '/other/', 'title': '外部の文'}] * 8}}}}
            path = history / 'organic-ranks/latest.json'
            path.parent.mkdir()
            path.write_text(json.dumps(state))
            report = free_rank.summary(history)
            self.assertEqual(report['issues'][0]['day'], day)
            item, = rank_drops.summary(report)['items']
            self.assertEqual(item['latest'], sample(4, None, 8))
            self.assertEqual(item['device'], 'mobile')
            self.assertTrue(item['investigate'])
            self.assertNotIn('外部の文', str(item))
            self.assertFalse(rank_review.for_rotation(history, date.fromisoformat(day)))

    def test_existing_review_is_marked_for_the_same_card(self):
        source = {'scope': 'official', 'kind': 'rotation', 'path': '/', 'rank_review': True,
                  'reason': '確認', 'evidence': [], 'order': 0}
        marked, plain = insights.improvement_targets([], [source, dict(source, rank_review=False)],
                                                    [], date(2027, 2, 5))
        self.assertTrue(marked['recommendation']['rank_review'])
        self.assertNotIn('rank_review', plain['recommendation'])
