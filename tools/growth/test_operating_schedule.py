from datetime import date, datetime, timedelta
import unittest

import operating_schedule as schedule


class OperatingScheduleTest(unittest.TestCase):
    def test_three_observations_continue_every_day(self):
        start = schedule.START
        self.assertEqual(schedule.search_hours(start - timedelta(days=1)), (7, 13, 19))
        for offset in range(7):
            self.assertEqual(schedule.search_hours(start + timedelta(days=offset)), (7, 13, 19))
        for offset in range(7, 90):
            day = start + timedelta(days=offset)
            self.assertEqual(schedule.search_hours(day), (7, 13, 19))
            self.assertEqual(schedule.search_rotation_index(day + timedelta(days=1), 7),
                             schedule.search_rotation_index(day, 19) + 1)
        self.assertEqual(schedule.search_rotation_index(start, 13), start.toordinal() * 3 + 1)

    def test_fixed_times_are_shared_by_the_registration_and_the_monitor(self):
        self.assertEqual(schedule.RETRY_TIMES, tuple((hour, 30) for hour in range(7, 21)))
        self.assertEqual((schedule.RESUME_TIME, schedule.READINGS_TIME, schedule.COLLECT_TIME), ((21, 30), (8, 0), (10, 30)))
        at = datetime(2026, 12, 26)
        for now, expected in (((6, 59), (25, 21, 30)), ((7, 0), (26, 7, 0)), ((7, 31), (26, 7, 30)), ((12, 59), (26, 12, 30)),
                              ((13, 5), (26, 13, 0)), ((21, 29), (26, 20, 30)), ((23, 59), (26, 21, 30))):
            last = schedule.last_search_run(at.replace(hour=now[0], minute=now[1]))
            self.assertEqual((last.day, last.hour, last.minute), expected, now)

    def test_waiting_for_the_lock_never_delays_the_next_round(self):
        at = datetime(2026, 12, 26)
        for now, minutes in (((8, 0), 90), ((10, 30), 90), ((11, 30), 60), ((12, 30), 0), ((12, 50), 0), ((6, 45), 0), ((13, 0), 90),
                             ((18, 20), 10), ((19, 0), 90), ((23, 30), 30)):
            self.assertEqual(schedule.lock_wait_seconds(at.replace(hour=now[0], minute=now[1])), minutes * 60, now)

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

    def test_each_round_improvement_has_no_end_date(self):
        self.assertFalse(schedule.improve_each_round(date(2026, 12, 23)))
        for day in (date(2026, 12, 24), date(2027, 1, 1), date(2028, 12, 31)):
            self.assertTrue(schedule.improve_each_round(day))
            self.assertEqual(schedule.search_hours(day), (7, 13, 19))
        self.assertEqual(schedule.cycle_key(date(2027, 1, 1), 7), '2027-01-01-07')
        self.assertEqual(schedule.cycle_key(date(2027, 1, 1)), '2027-01-01')
        with self.assertRaises(ValueError):
            schedule.cycle_key(date(2027, 1, 1), 8)


if __name__ == '__main__':
    unittest.main()
