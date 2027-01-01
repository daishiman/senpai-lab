from datetime import date, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from insights import visitor_candidates
from visitor_profile import (GA_METRICS, GA_REPORTS, SEARCH_REPORTS, build_profile, collect_ga_profile,
                             ga_rows, numbers_valid, retain_measurement, search_rows, summarize_rows,
                             weekday_hours)


ORIGIN = 'https://senpai-lab.com'
END = date(2026, 12, 20)


def ga_report(name, rows, **extra):
    return {'visitor_profile': {name: {'status': 'ok', 'rows': rows, **extra}}, 'timezones': ['Asia/Tokyo']}


def search_report(name, rows, **extra):
    return {'property': 'website', 'searchType': 'web', 'scope': 'overall',
            'dimensions': list(SEARCH_REPORTS[name]), 'status': 'ok', 'rows': rows, **extra}


class VisitorCollectionTest(unittest.TestCase):
    def test_collection_keeps_day_and_metric_scopes_independent(self):
        limited = ['existing']
        calls = []

        def report(dimensions, metrics, **options):
            calls.append((dimensions, metrics, options))
            if dimensions == ['browser']:
                limited.append('browser limit')
                return [[['Chrome'], [9, 3]]]
            if dimensions == ['operatingSystem']:
                raise HTTPError('https://example.com', 403, 'fixture', None, None)
            if dimensions == ['sessionDefaultChannelGroup']:
                return []
            if dimensions == ['sessionSource', 'sessionMedium']:
                return [[['google', 'organic'], [4, 5]]]
            if dimensions == ['country', 'region', 'city']:
                raise OSError('fixture')
            if dimensions == ['pageReferrer','pagePath']:
                return [[['note.com','/services/'],[6]]]
            if dimensions == ['hour']:
                return [[['00'], [4]], [['23'], [3]]]
            keys = ['Japan'] * len(dimensions)
            if dimensions == ['sessionSource', 'sessionMedium', 'landingPage']:
                keys[-1] = 123
            elif dimensions[-1] == 'landingPage':
                keys[-1] = '/services/?private=fixture#fragment'
            return [[keys, [4, 3]]]

        result = collect_ga_profile(report, limited)
        self.assertEqual(set(result), set(GA_REPORTS))
        self.assertEqual(limited, ['existing'])
        self.assertEqual(result['browsers'], {'status': 'limited', 'rows': []})
        self.assertEqual(result['operating_systems']['detail'], 'HTTPError')
        self.assertEqual(result['cities']['detail'], 'OSError')
        self.assertEqual(result['channels'], {'status': 'no_rows', 'rows': []})
        self.assertEqual(result['sources']['detail'], 'ValueError')
        self.assertEqual(result['source_landings']['detail'], 'ValueError')
        self.assertEqual(result['landings']['rows'], [[['/services/'], [4, 3]]])
        self.assertEqual(result['region_landings']['rows'][0][0][-1], '/services/')
        self.assertEqual(result['hours']['rows'], [[['00'], [4]], [['23'], [3]]])
        self.assertEqual(set(tuple(dimensions) for dimensions, _, _ in calls), set(GA_REPORTS.values()))
        for dimensions, metrics, options in calls:
            if dimensions == ['hour']:
                self.assertEqual(metrics, ['eventCount'])
                self.assertEqual(options, {'events': ('session_start',), 'article_sections': False, 'limit': 24})
            elif dimensions == ['pageReferrer','pagePath']:
                self.assertEqual(metrics, ['eventCount'])
                self.assertEqual(options, {'events': ('page_view',), 'article_sections': False, 'limit': 5000})
                self.assertEqual(result['referrals']['rows'], [[['note.com','/services/'],[6]]])
            else:
                self.assertEqual(metrics, GA_METRICS)
                self.assertEqual(options['limit'], 5000)

    def test_retry_keeps_previous_valid_value_and_clears_failure_after_recovery(self):
        old = {'status': 'ok', 'rows': [[['Chrome'], [8, 6]]]}
        for status in ('unavailable', 'limited', 'no_rows'):
            with self.subTest(status=status):
                attempt = {'status': status, 'rows': []}
                self.assertEqual(retain_measurement(old, attempt), {**old, 'latest_status': status})
                self.assertEqual(retain_measurement({}, attempt), attempt)
                self.assertEqual(retain_measurement({**old, 'limited': True}, attempt), attempt)
        self.assertEqual(retain_measurement(old, {**old, 'limited': True})['latest_status'], 'limited')
        latest = {'status': 'ok', 'rows': [[['Chrome'], [9, 7]]]}
        self.assertEqual(retain_measurement({**old, 'latest_status': 'unavailable'}, latest), latest)

    def test_invalid_numeric_values_are_never_treated_as_measurements(self):
        for invalid in (None, '3', [3], [True, 0], [3, -1], [float('inf'), 1], [0, float('nan')]):
            with self.subTest(invalid=invalid):
                self.assertFalse(numbers_valid(invalid))
        self.assertTrue(numbers_valid([0, 0]))

    def test_ga_row_read_validates_archives_and_preserves_status(self):
        self.assertEqual(ga_rows({}, 'browsers'), ('missing', []))
        self.assertEqual(ga_rows({'visitor_profile': {'browsers': 'bad'}}, 'browsers'), ('unavailable', []))
        self.assertEqual(ga_rows(ga_report('browsers', [], status='no_rows'), 'browsers'), ('no_rows', []))
        for invalid in (None, [], ['x'], [[['Chrome']]], [[[], [3, 1]]], [[[9], [3, 1]]], [[['Chrome'], [3, 4]]]):
            with self.subTest(invalid=invalid):
                self.assertEqual(ga_rows(ga_report('browsers', invalid), 'browsers'), ('unavailable', []))
        rows = [[['12'], [0]]]
        self.assertEqual(ga_rows(ga_report('hours', rows), 'hours'), ('ok', rows))
        self.assertEqual(ga_rows(ga_report('hours', rows, latest_status='unavailable'), 'hours'), ('retained', rows))

    def test_hour_collection_and_archives_merge_padded_and_unpadded_hours(self):
        raw = [[[str(hour)], [1]] for hour in range(24)]
        raw.extend([[['03'], [2]], [['00'], [1]]])
        expected = [[[f'{hour:02}'], [1]] for hour in range(24)]
        expected[0] = [['00'], [2]]
        expected[3] = [['03'], [3]]
        result = collect_ga_profile(lambda dims, *args, **opts: raw if dims == ['hour'] else [], [])
        self.assertEqual(result['hours'], {'status': 'ok', 'rows': expected})
        archived = ga_report('hours', raw, latest_status='limited')
        self.assertEqual(ga_rows(archived, 'hours'), ('retained', expected))
        self.assertEqual(raw[3], [['3'], [1]])
        self.assertEqual(len(raw), 26)

    def test_bad_hour_rejects_only_that_breakdown_and_preserves_previous_measurement(self):
        old = {'status': 'ok', 'rows': [[['3'], [7]]]}

        def report(dims, *args, **opts):
            return rows if dims == ['hour'] else [[['x'] * len(dims), [2, 1]]]

        for value in ('24', '99', '', ' ', ' 3', '3 ', '+3', '-1', '３', '3.0', '003', 'bad', 3, None):
            with self.subTest(hour=value):
                rows = [[['12'], [1]], [[value], [3]]]
                result = collect_ga_profile(report, [])
                self.assertEqual(result['hours']['status'], 'invalid')
                self.assertEqual(result['hours']['rows'], [])
                self.assertEqual(result['browsers']['status'], 'ok')
                self.assertEqual(ga_rows(ga_report('hours', rows), 'hours'), ('invalid', []))
                saved = retain_measurement(old, result['hours'])
                self.assertEqual(ga_rows({'visitor_profile': {'hours': saved}}, 'hours'), ('retained', [[['03'], [7]]]))
        for row in (['3', [1]], [['12'], [3, 1]], [['1'], [-1]], [['2'], [True]],
                    [['3'], [float('nan')]], [['4'], [float('inf')]]):
            with self.subTest(row=row):
                rows = [row]
                self.assertEqual(collect_ga_profile(report, [])['hours'], {'status': 'invalid', 'rows': []})
                self.assertEqual(ga_rows(ga_report('hours', rows), 'hours'), ('invalid', []))

    def test_search_row_read_filters_scopes_and_rejects_bad_rows(self):
        name = 'country_device_queries'
        keys = ['jpn', 'MOBILE', '明石 AI 研修']
        row = {'keys': keys, 'impressions': 10, 'clicks': 2}
        valid = search_report(name, [row])

        def extract(*reports):
            return search_rows({'extended': list(reports)}, name)

        self.assertEqual(search_rows({}, name), ('missing', []))
        self.assertEqual(search_rows({'extended': 'bad'}, name), ('unavailable', []))
        self.assertEqual(extract(None, {**valid, 'property': 'youtube'}, {**valid, 'searchType': 'image'},
                                 {**valid, 'scope': 'generativeAi'}, {**valid, 'dimensions': ['country', 'device']}), ('missing', []))
        self.assertEqual(extract(valid), ('ok', [[keys, [10, 2]]]))
        self.assertEqual(extract({**valid, 'latest_status': 'unavailable'}), ('retained', [[keys, [10, 2]]]))
        self.assertEqual(extract({**valid, 'limited': True}), ('limited', []))
        self.assertEqual(extract({**valid, 'status': 'no_rows', 'rows': []}), ('no_rows', []))
        for invalid in (None, [], [None], [{**row, 'keys': []}], [{**row, 'clicks': 11}], [{**row, 'impressions': '10'}]):
            self.assertEqual(extract({**valid, 'rows': invalid}), ('unavailable', []))

    def test_summary_counts_distinguish_zero_missing_and_failed_and_limit_display_rows(self):
        rows = [[[f'Browser{index:03}'], [1, 0]] for index in range(101)]
        daily = [(END, ga_report('browsers', rows)),
                 (END, ga_report('browsers', [[['Browser010'], [2, 1]]], latest_status='unavailable')),
                 (END, ga_report('browsers', [[['Zero'], [0, 0]]])),
                 (END, ga_report('browsers', [], status='no_rows')),
                 (END, ga_report('browsers', [], status='limited')),
                 (END, ga_report('browsers', [], status='unavailable')),
                 (END, ga_report('browsers', [], status='unexpected')),
                 (END, {})]
        metrics = ('sessions', 'engaged_sessions')
        result = summarize_rows(daily, 'browsers', ga_rows, metrics)
        self.assertEqual(result['days'], {'ok': 3, 'retained': 1, 'no_rows': 1, 'limited': 1, 'unavailable': 2,
                                          'missing': 1, 'excluded': 0, 'invalid': 0})
        self.assertEqual(result['total'], 103)
        self.assertEqual(result['row_count'], 102)
        self.assertEqual(len(result['rows']), 100)
        self.assertEqual(result['rows'][0], {'keys': ['Browser010'], 'sessions': 3, 'engaged_sessions': 1})
        self.assertEqual(result['rows'][1]['keys'], ['Browser000'])

    def test_weekday_hour_measurement_and_timezone_boundaries(self):
        readings = ga_report('hours', [[['00'], [1]], [['05'], [2]], [['06'], [3]], [['12'], [4]], [['23'], [5]]])
        later = ga_report('hours', [[['06'], [2]]], latest_status='unavailable')
        daily = [(END, readings), (END - timedelta(days=7), later), (END - timedelta(days=1), {})]
        result = weekday_hours(daily)
        self.assertEqual(result['timezone'], 'Asia/Tokyo')
        self.assertEqual(result['weekdays'][6], {'weekday': 6, 'days': 2, 'slots': [3, 5, 4, 5]})
        self.assertEqual(result['weekdays'][5]['days'], 0)
        for timezones in ([], 'Asia/Tokyo', [1], ['Asia/Tokyo', 'America/Los_Angeles'], ['America/Los_Angeles']):
            with self.subTest(timezones=timezones):
                invalid = weekday_hours(daily + [(END, {**readings, 'timezones': timezones})])
                self.assertIsNone(invalid['timezone'])
                self.assertTrue(all(row['days'] == 0 for row in invalid['weekdays']))
        self.assertIsNone(weekday_hours([])['timezone'])


class VisitorProfileTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.history = Path(folder.name)

    def save(self, day, scope, data):
        path = self.history / 'daily' / day.isoformat() / f'{scope}.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'date': day.isoformat(), 'origin': ORIGIN, **data}, ensure_ascii=False))

    def test_page_routes_use_view_counts_and_keep_daily_history_when_retry_fails(self):
        from knowledge import archive_ga
        profile = {'status':'ok', 'rows':[[['note.com', '/services/'], [3]], [['/services/', '/contact/'], [2]]]}
        data = dict(totals=[], sources=[], entry=[], pages=[], events=[], limited=[], timezones={'Asia/Tokyo'})
        with patch('knowledge.HISTORY', self.history):
            for offset in (0, 6, 7, 27, 28):
                day = END - timedelta(days=offset)
                archive_ga(day, ORIGIN, {**data, 'visitor_profile':{'referrals':profile}})
            archive_ga(END, ORIGIN, {**data, 'visitor_profile':{'referrals':{'status':'limited','rows':[]}}})
        periods = build_profile(self.history, ORIGIN, END, END)['periods']
        for days, samples in ((7,2),(28,4)):
            routes = periods[str(days)]['ga']['referrals']
            self.assertEqual(routes['days']['retained'], 1)
            self.assertEqual(routes['days']['missing'], days-samples)
            self.assertEqual(routes['total'], 5*samples)
            self.assertEqual(routes['rows'], [
                {'keys':['note.com','/services/'], 'views':3*samples},
                {'keys':['/services/','/contact/'], 'views':2*samples}])

    def test_build_keeps_independent_ga_and_search_windows_and_legacy_records(self):
        ga_end = END + timedelta(days=2)
        for offset in (0, 6, 7, 27, 28):
            day = ga_end - timedelta(days=offset)
            self.save(day, 'ga4', ga_report('landings', [[['/services/'], [3, 2]]]))
            day = END - timedelta(days=offset)
            self.save(day, 'overall', {'extended': [search_report('country_devices', [
                {'keys': ['jpn', 'MOBILE'], 'impressions': 12, 'clicks': 1}])]})
        self.save(ga_end - timedelta(days=1), 'ga4', {'devices': [[['desktop'], [2, 1]]]})
        self.save(ga_end - timedelta(days=2), 'ga4', {'origin': 'https://example.com', **ga_report('landings', [[['/'], [9, 1]]])})
        self.save(ga_end - timedelta(days=3), 'ga4', {'date': '2026-12-01', **ga_report('landings', [[['/'], [9, 1]]])})
        unreadable = self.history / 'daily' / (ga_end - timedelta(days=4)).isoformat() / 'ga4.json'
        unreadable.parent.mkdir(parents=True)
        unreadable.write_text('not json')
        profile = build_profile(self.history, ORIGIN, ga_end, END)['periods']
        for days, total in ((7, 2), (28, 4)):
            period = profile[str(days)]
            self.assertEqual(period['ga_end'], ga_end.isoformat())
            self.assertEqual(period['ga_start'], (ga_end - timedelta(days=days-1)).isoformat())
            self.assertEqual(period['search_end'], END.isoformat())
            self.assertEqual(period['search_start'], (END - timedelta(days=days-1)).isoformat())
            self.assertEqual(period['ga']['landings']['total'], total*3)
            self.assertEqual(period['search']['country_devices']['total'], total*12)
            self.assertEqual(period['ga']['landings']['days']['missing'], days-total)
            self.assertEqual(period['ga']['browsers']['days']['missing'], days)

    def test_comparison_windows_count_each_day_once_across_all_reports(self):
        ga_end = date(2026, 12, 27)
        search_end = date(2026, 12, 25)
        for offset in range(7):
            day = ga_end - timedelta(days=offset)
            hour = '3' if offset in (1, 2, 3) else '03'
            data = ga_report('hours', [[[hour], [1]], [['12'], [2]]])
            if offset == 0:
                data['visitor_profile']['hours']['latest_status'] = 'unavailable'
            data['visitor_profile']['quality_channels'] = {'status': 'ok', 'rows': [[['Direct'], [3, 1, 2, 1, 4, 10]]]}
            data['visitor_profile']['regions'] = {'status': 'ok', 'rows': [[['Japan', 'Hyogo'], [3, 1]]]}
            data['visitor_profile']['landings'] = {'status': 'ok', 'rows': [[['/services/'], [3, 1]]]}
            self.save(day, 'ga4', data)
            self.save(search_end - timedelta(days=offset), 'overall', {'extended': [
                search_report('country_devices', [{'keys': ['jpn', 'MOBILE'], 'impressions': 8, 'clicks': 1}])]})

        with patch('measurement_policy.ga4_comparison_start', return_value=date(2026, 12, 23)), \
             patch('measurement_policy.search_comparison_start', return_value=date(2026, 12, 26)):
            periods = build_profile(self.history, ORIGIN, ga_end, search_end)['periods']
        for length in (7, 28):
            period = periods[str(length)]
            self.assertEqual(period['ga_comparison_start'], '2026-12-23')
            self.assertEqual(period['search_comparison_start'], '2026-12-26')
            for source in ('ga', 'search', 'quality'):
                for name, report in period[source].items():
                    counts = report['days']
                    self.assertEqual(counts['excluded'], length if source == 'search' else length - 5, name)
                    self.assertEqual(counts['missing'], 0 if source == 'search' or counts['ok'] else 5, name)
                    self.assertEqual(sum(counts.values()) - counts['retained'], length, name)
            self.assertEqual(period['quality']['quality_channels']['days']['ok'], 5)
            self.assertEqual(period['ga']['regions']['total'], 15)
            self.assertEqual(period['ga']['landings']['total'], 15)
            self.assertEqual(period['search']['country_devices']['total'], 0)
            hours = period['ga']['hours']
            self.assertEqual((hours['days']['ok'], hours['days']['retained']), (5, 1))
            self.assertEqual(hours['rows'], [{'keys': ['12'], 'sessions': 10}, {'keys': ['03'], 'sessions': 5}])
            weekdays = period['timing']['weekdays']
            self.assertEqual(sum(row['days'] for row in weekdays), 5)
            self.assertEqual(sum(sum(row['slots']) for row in weekdays), hours['total'])

    def test_partial_window_separates_missing_invalid_and_failed_days(self):
        for offset, status in enumerate(('ok', 'ok', 'unavailable', 'no_rows', 'limited')):
            hour = '24' if offset == 1 else '9'
            self.save(END - timedelta(days=offset), 'ga4', ga_report('hours', [[[hour], [4]]], status=status))
            reports = []
            for name, keys in (('country_devices', ['jpn', 'MOBILE']), ('country_device_queries', ['jpn', 'MOBILE', 'AI'])):
                row = {'keys': keys, 'impressions': 8, 'clicks': 1}
                reports.append(search_report(name, [row], status=status, latest_status='limited' if offset == 0 else None))
            self.save(END - timedelta(days=offset), 'overall', {'extended': reports})
        start = END - timedelta(days=5)
        with patch('measurement_policy.ga4_comparison_start', return_value=start), \
             patch('measurement_policy.search_comparison_start', return_value=start):
            periods = build_profile(self.history, ORIGIN, END, END)['periods']
        for length in (7, 28):
            period = periods[str(length)]
            expected = {'ok': 1, 'retained': 0, 'no_rows': 1, 'limited': 1, 'unavailable': 1,
                        'missing': 1, 'excluded': length - 6, 'invalid': 1}
            self.assertEqual(period['ga']['hours']['days'], expected)
            for report in period['search'].values():
                self.assertEqual(report['days'], {**expected, 'ok': 2, 'invalid': 0, 'retained': 1})
                self.assertEqual(report['total'], 16)

    def test_candidates_require_configured_source_and_sufficient_independent_evidence(self):
        for offset in range(7):
            day = END - timedelta(days=offset)
            data = {'visitor_profile': {
                'region_landings': {'status': 'ok', 'rows': [[['Japan', 'Hyogo', '/services/'], [3, 2]]]},
                'channel_landings': {'status': 'ok', 'rows': [[['Organic Search', '/services/'], [3, 1]]]},
                'hours': {'status': 'ok', 'rows': [[['13'], [3]]]},
            }, 'timezones': ['Asia/Tokyo']}
            self.save(day, 'ga4', data)
            self.save(day, 'overall', {'extended': [search_report('country_device_queries', [
                {'keys': ['jpn', 'MOBILE', '兵庫 AI 導入'], 'impressions': 8, 'clicks': 1}])]})

        profile = build_profile(self.history, ORIGIN, END, END)
        configured = ('GA4', 'Search Console')
        expected = {'audience-region_landings', 'audience-channel_landings', 'audience-publishing-time', 'audience-search-intent'}
        result = {row['id']: row for row in visitor_candidates(profile, configured)}
        self.assertEqual(set(result), expected)
        self.assertTrue(all(row['automation'] == 'manual' for row in result.values()))
        self.assertIn('12〜18時の訪問開始は21件', result['audience-publishing-time']['why'])
        self.assertIn('兵庫 AI 導入', result['audience-search-intent']['why'])
        self.assertIn('検索表示56回、クリック7回', result['audience-search-intent']['why'])
        self.assertEqual({row['id'] for row in visitor_candidates(profile, ('GA4',))}, expected - {'audience-search-intent'})
        self.assertEqual({row['id'] for row in visitor_candidates(profile, ('Search Console',))}, {'audience-search-intent'})
        self.assertEqual(visitor_candidates(profile, ()), [])

        ga = profile['periods']['28']['ga']
        search = profile['periods']['28']['search']['country_device_queries']
        ga['region_landings']['rows'][0]['keys'][1] = '(not set)'
        ga['channel_landings']['rows'][0]['engaged_sessions'] = 0
        profile['periods']['28']['timing']['timezone'] = None
        search['rows'][0]['keys'][2] = ' '
        self.assertEqual(visitor_candidates(profile, configured), [])

        # 日数の要件に届かない場合も、施策には昇格させない。
        short_profile = build_profile(self.history, ORIGIN, END - timedelta(days=1), END - timedelta(days=1))
        self.assertEqual(visitor_candidates(short_profile, configured), [])


if __name__ == '__main__':
    unittest.main()
