from datetime import date, timedelta
import unittest

import operating_schedule as schedule


class OperatingScheduleTest(unittest.TestCase):
    def test_first_week_three_then_once_and_rotation_advances(self):
        start = schedule.START
        self.assertEqual(schedule.search_hours(start - timedelta(days=1)), (7, 13, 19))
        for offset in range(7):
            self.assertEqual(schedule.search_hours(start + timedelta(days=offset)), (7, 13, 19))
        for offset in range(7, 90):
            day = start + timedelta(days=offset)
            self.assertEqual(schedule.search_hours(day), (13,))
            self.assertEqual(schedule.search_rotation_index(day + timedelta(days=1), 13),
                             schedule.search_rotation_index(day, 13) + 1)
        self.assertEqual(schedule.search_rotation_index(start, 13), start.toordinal() * 3 + 1)

    def test_thirty_day_article_periods_then_weekly_without_gaps(self):
        start = schedule.START
        dates = [start + timedelta(days=offset) for offset in range(100)]
        runs = [day for day in dates if schedule.article_due(day)]
        self.assertEqual(runs[:10], [start + timedelta(days=3 * offset) for offset in range(10)])
        self.assertEqual(runs[10], date(2027, 1, 25))
        self.assertEqual(runs[11], date(2027, 2, 1))
        for previous, current in zip(runs, runs[1:]):
            self.assertEqual(schedule.article_period(current), (previous, current))
        self.assertEqual(schedule.article_period(start), (date(2026, 12, 14), start))
        self.assertEqual(schedule.article_period(date(2026, 12, 20)), (date(2026, 12, 7), date(2026, 12, 14)))
        self.assertEqual(schedule.article_period(date(2027, 1, 24)), (date(2027, 1, 14), date(2027, 1, 17)))
        for offset in (0, 7, 14, 21, 29):
            self.assertTrue(schedule.article_theme(start + timedelta(days=offset)))
        self.assertIsNone(schedule.article_theme(date(2027, 1, 20)))
        summary = schedule.schedule_summary(date(2027, 1, 20))
        self.assertEqual(summary['article_interval'], 7)
        self.assertEqual(summary['next_article'], '2027-01-25')
        self.assertEqual(summary['review_dates'], ['2027-01-20', '2027-02-19', '2027-03-21'])
        self.assertEqual(schedule.schedule_summary(start, article_decided_today=True)['next_article'], '2026-12-24')


if __name__ == '__main__':
    unittest.main()
