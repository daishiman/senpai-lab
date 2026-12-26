from datetime import date, datetime, timedelta
import unittest

import operating_schedule as schedule


class OperatingScheduleTest(unittest.TestCase):
    def test_screen_searches_stop_and_one_daily_review_continues(self):
        stop = schedule.SCREEN_SEARCH_STOP.date()
        for offset in range(5):
            day = schedule.START + timedelta(days=offset)
            self.assertEqual((schedule.search_hours(day), schedule.review_hours(day)), ((7, 13, 19), (7, 13, 19)))
        # 止めた日は、止める前に終えた2回だけが記録に残る。
        self.assertEqual((schedule.search_hours(stop), schedule.review_hours(stop)), ((7, 13), (7, 13)))
        for offset in range(1, 90):
            day = stop + timedelta(days=offset)
            self.assertEqual((schedule.search_hours(day), schedule.review_hours(day)), ((), (11,)))
        self.assertEqual(schedule.search_rotation_index(schedule.START, 13), schedule.START.toordinal() * 3 + 1)

    def test_publication_week_runs_from_monday_to_sunday(self):
        week = date(2026, 12, 21), date(2026, 12, 27)
        for offset in range(7):
            self.assertEqual(schedule.publication_week(week[0] + timedelta(days=offset)), week)
        self.assertEqual(schedule.publication_week(date(2026, 12, 28)), (date(2026, 12, 28), date(2027, 1, 3)))

    def test_fixed_times_are_shared_by_the_registration_and_the_monitor(self):
        self.assertEqual(schedule.RETRY_TIMES, ((12, 30), (15, 30), (18, 30), (21, 30)))
        self.assertEqual((schedule.READINGS_TIME, schedule.COLLECT_TIME), ((8, 0), (10, 30)))
        # 集計の後に確認する。順番が逆になると、前日の数字で判断してしまう。
        self.assertLess(schedule.COLLECT_TIME, (schedule.REVIEW_HOUR, 0))
        at = datetime(2026, 12, 28)
        for now, expected in (((10, 59), (27, 21, 30)), ((11, 0), (28, 11, 0)), ((12, 29), (28, 11, 0)), ((12, 30), (28, 12, 30)),
                              ((18, 29), (28, 15, 30)), ((23, 59), (28, 21, 30))):
            last = schedule.last_review_run(at.replace(hour=now[0], minute=now[1]))
            self.assertEqual((last.day, last.hour, last.minute), expected, now)

    def test_waiting_for_the_lock_never_crosses_the_day_or_delays_a_past_round(self):
        before, after = datetime(2026, 12, 25), datetime(2026, 12, 28)
        for at, now, minutes in ((before, (8, 0), 90), (before, (11, 30), 60), (before, (12, 30), 0), (before, (6, 45), 0),
                                 (before, (18, 20), 10), (before, (23, 30), 30),
                                 (after, (10, 30), 90), (after, (12, 50), 90), (after, (18, 45), 90), (after, (23, 30), 30)):
            self.assertEqual(schedule.lock_wait_seconds(at.replace(hour=now[0], minute=now[1])), minutes * 60, (at, now))

    def test_google_conditions_alternate_from_the_confirmed_date(self):
        both = ('google-local', 'google')
        self.assertEqual(schedule.google_conditions(date(2026, 12, 22), 13), ('google',))
        for hour in schedule.SEARCH_HOURS:
            self.assertEqual(schedule.google_conditions(date(2026, 12, 24), hour), both)
        for day in (date(2026, 12, 25), date(2027, 6, 1)):
            self.assertEqual([schedule.google_conditions(day, hour) for hour in (7, 13, 19)],
                             [('google',), ('google-local',), ('google',)])

    def test_web_rotation_pairs_conditions_and_covers_every_word(self):
        start = schedule.ALTERNATE_LOCATION_START
        before = start - timedelta(days=1)
        self.assertEqual(schedule.web_rotation_index(before, 19, 5), schedule.search_rotation_index(before, 19))
        for steps in range(1, 80):
            tokyo, local = set(), set()
            for offset in range(steps):
                day = start + timedelta(days=offset)
                morning, noon, evening = (schedule.web_rotation_index(day, hour, steps) % steps for hour in (7, 13, 19))
                self.assertEqual(morning, noon)
                local.add(noon)
                if offset < (steps + 1) // 2:
                    tokyo |= {morning, evening}
            self.assertEqual((len(tokyo), len(local)), (steps, steps))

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

    def test_cycle_key_accepts_only_the_scheduled_rounds(self):
        self.assertEqual(schedule.cycle_key(date(2027, 1, 1), 7), '2027-01-01-07')
        self.assertEqual(schedule.cycle_key(date(2027, 1, 1), 11), '2027-01-01-11')
        self.assertEqual(schedule.cycle_key(date(2027, 1, 1)), '2027-01-01')
        with self.assertRaises(ValueError):
            schedule.cycle_key(date(2027, 1, 1), 8)


if __name__ == '__main__':
    unittest.main()
