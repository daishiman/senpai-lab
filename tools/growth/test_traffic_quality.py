from datetime import date, timedelta
import unittest
from urllib.error import HTTPError

import traffic_quality as quality
from traffic_quality import (FIELDS, QUALITY_METRICS, QUALITY_REPORTS, assess, assess_day, build_quality,
                             collect_traffic_quality, decide_verdict, find_signs, quality_rows)

LINUX = ['Japan', 'Linux', 'Chrome', 'English']
PHONE = ['Japan', 'iOS', 'Safari', 'Japanese']


def row(sessions, engaged, users, new, views, seconds, keys=('Direct',)):
    return {'keys': list(keys), **dict(zip(FIELDS, (sessions, engaged, users, new, views, seconds)))}


def signs(*values):
    return {sign['key'] for sign in find_signs(row(*values))}


def record(rows, name='quality_environments', **extra):
    return {'visitor_profile': {name: {'status': 'ok', 'rows': rows, **extra}}}


class CollectionTest(unittest.TestCase):
    def test_reports_are_optional_and_limits_do_not_leak(self):
        limited = ['existing']

        def report(dimensions, metrics, **options):
            self.assertEqual(metrics, QUALITY_METRICS)
            if len(dimensions) == 1:
                limited.append('limit')
            return [(tuple(['x'] * len(dimensions)), (2.0, 1.0, 1.0, 1.0, 3.0, 9.0))]
        result = collect_traffic_quality(report, limited)
        self.assertEqual(limited, ['existing'])
        self.assertEqual(result['quality_channels'], {'status': 'limited', 'rows': []})
        self.assertEqual(result['quality_environments']['status'], 'ok')
        self.assertEqual(set(collect_traffic_quality(lambda *a, **k: [], [])), set(QUALITY_REPORTS))

    def test_failures_and_impossible_values_are_unavailable(self):
        def denied(*_args, **_options):
            raise HTTPError('https://example.com', 403, 'fixture', None, None)
        for report in (denied, lambda *a, **k: [(('x',), (1, 2, 1, 1, 1, 1))]):
            for value in collect_traffic_quality(report, []).values():
                self.assertEqual((value['status'], value['rows']), ('unavailable', []))

    def test_stored_rows_keep_missing_and_broken_apart(self):
        good = [LINUX, [4, 4, 1, 1, 60, 30]]
        for value, expected in (({}, 'missing'), ({'visitor_profile': None}, 'missing'),
                                ({'visitor_profile': {'quality_environments': []}}, 'unavailable'),
                                ({'visitor_profile': {'quality_environments': {'status': 'no_rows'}}}, 'no_rows'),
                                (record([]), 'unavailable'), (record([[LINUX, [1]]]), 'unavailable'),
                                (record([good]), 'ok'), (record([good], latest_status='limited'), 'retained')):
            with self.subTest(expected=expected, value=value):
                self.assertEqual(quality_rows(value, 'quality_environments')[0], expected)


class SignTest(unittest.TestCase):
    def test_bot_shape_from_the_reference_case(self):
        # 2万人・2.5万訪問・2.7万閲覧、1訪問4.7秒、反応率6.6%という事例の形。
        self.assertEqual(signs(25000, 1650, 20000, 19800, 27000, 117500), {'short', 'single', 'low_engagement'})

    def test_people_reading_the_site_have_no_signs(self):
        self.assertEqual(signs(60, 40, 50, 45, 150, 2400), set())

    def test_landing_page_with_real_reading_is_only_one_sign(self):
        self.assertEqual(signs(100, 60, 95, 90, 110, 6000), {'single'})

    def test_small_groups_are_not_judged_by_rate(self):
        self.assertEqual(signs(19, 0, 19, 19, 19, 0), set())
        self.assertEqual(signs(20, 0, 20, 20, 20, 0), {'short', 'single', 'low_engagement'})

    def test_crawl_is_found_in_few_sessions_but_a_careful_reader_is_not(self):
        self.assertEqual(signs(3, 3, 1, 0, 60, 30), {'crawl'})
        self.assertEqual(signs(3, 3, 1, 0, 60, 900), set())
        self.assertEqual(signs(1, 1, 1, 1, 19, 1), set())

    def test_zero_rows_do_not_divide(self):
        self.assertEqual(signs(0, 0, 0, 0, 30, 0), set())
        self.assertEqual(signs(20, 20, 0, 0, 20, 200), set())
        self.assertEqual(assess([row(0, 0, 0, 0, 0, 0)])['flagged'], [])


class AssessmentTest(unittest.TestCase):
    def test_flagged_rows_show_share_and_never_remove_data(self):
        rows = [row(16, 12, 15, 15, 40, 500, PHONE), row(4, 4, 1, 1, 60, 30, LINUX)]
        result = assess(rows)
        self.assertEqual((result['checked'], result['insufficient']), (2, 2))
        self.assertEqual([item['keys'] for item in result['flagged']], [LINUX])
        self.assertEqual((result['flagged'][0]['session_share'], result['flagged'][0]['view_share']), (0.2, 0.6))
        self.assertEqual(len(rows), 2)

    def test_verdict_needs_review_for_crawl_or_three_signs(self):
        def verdict(*keys):
            return decide_verdict([{'key': key, 'label': '', 'evidence': ''} for key in keys])
        self.assertEqual(verdict('crawl'), '要確認')
        self.assertEqual(verdict('surge', 'crawl'), '要確認')
        self.assertEqual(verdict('short', 'single', 'low_engagement'), '要確認')
        for keys in (('surge',), ('short',), ('short', 'low_engagement'), ('single', 'surge')):
            self.assertEqual(verdict(*keys), '経過観察', keys)

    def test_verdict_follows_the_measured_rows(self):
        # 動画の事例に近い形（短い・1ページだけ・反応なし）と、反応率だけが低い人の訪問を区別する。
        bot, person = row(100, 5, 95, 95, 105, 300, LINUX), row(100, 15, 70, 40, 180, 3000, PHONE)
        result = {tuple(item['keys']): item['verdict'] for item in assess([bot, person])['flagged']}
        self.assertEqual(result, {tuple(LINUX): '要確認', tuple(PHONE): '経過観察'})

    def test_day_status_is_kept(self):
        self.assertEqual(assess_day({}, 'quality_channels')['status'], 'missing')
        self.assertEqual(assess_day(record([[LINUX, [4, 4, 1, 1, 60, 30]]]), 'quality_environments')['flagged'][0]['signs'][0]['key'], 'crawl')


class SurgeTest(unittest.TestCase):
    def daily(self, before, after):
        end = date(2027, 1, 31)
        return [(end - timedelta(days=offset), before if offset >= 7 else after) for offset in range(27, -1, -1)]

    def flagged(self, before, after):
        return build_quality(self.daily(before, after), 7)['quality_environments']['flagged']

    def test_share_jump_is_found_but_overall_growth_is_not(self):
        def day(phone, linux):
            return record([[PHONE, [phone, phone, phone, phone, phone * 3, phone * 60]],
                           [LINUX, [linux, linux, linux, linux, linux * 3, linux * 60]]])
        found = self.flagged(day(19, 1), day(10, 10))
        self.assertEqual([(item['keys'], item['signs'][0]['key']) for item in found], [(LINUX, 'surge')])
        self.assertIn('5.0%→50.0%', found[0]['signs'][0]['evidence'])
        self.assertEqual(self.flagged(day(9, 1), day(90, 10)), [])

    def test_no_baseline_is_not_a_surge_and_complete_large_baselines_are_compared(self):
        new = record([[LINUX, [10, 10, 10, 10, 30, 600]]])
        self.assertEqual(self.flagged({}, new), [])
        crowded = record([[[str(index), 'OS', 'B', 'L'], [5, 5, 5, 5, 15, 300]] for index in range(101)])
        self.assertEqual(self.flagged(crowded, new)[0]['signs'][0]['key'], 'surge')
        incomplete = {'visitor_profile': {'quality_environments': {'status': 'limited', 'rows': []}}}
        self.assertEqual(self.flagged(incomplete, new), [])
        self.assertEqual(self.flagged(record([[PHONE, [5, 5, 5, 5, 15, 300]]]), new)[0]['signs'][0]['key'], 'surge')

    def test_low_visit_high_view_group_is_checked_with_the_full_population(self):
        normal = [[[str(index), 'OS', 'B', 'L'], [10, 10, 10, 2, 10, 600]] for index in range(101)]
        daily = record(normal + [[LINUX, [3, 3, 1, 0, 100, 30]]])
        result = build_quality(self.daily({}, daily), 7)['quality_environments']
        self.assertEqual(result['checked'], 102)
        self.assertEqual(result['flagged_count'], 1)
        self.assertEqual(result['flagged'][0]['keys'], LINUX)
        self.assertAlmostEqual(result['flagged'][0]['view_share'], 100 / 1110)

    def test_all_groups_are_checked_before_limiting_the_display(self):
        flagged = record([[[str(index), 'OS', 'B', 'L'], [20, 0, 20, 20, 20, 0]] for index in range(115)])
        result = build_quality(self.daily({}, flagged), 7)['quality_environments']
        self.assertEqual((result['checked'], result['flagged_count'], len(result['flagged'])), (115, 115, 100))

    def test_missing_days_are_reported(self):
        result = build_quality(self.daily({}, {}), 28)['quality_channels']
        self.assertEqual((result['days']['missing'], result['checked'], result['flagged']), (28, 0, []))


if __name__ == '__main__':
    unittest.main()
