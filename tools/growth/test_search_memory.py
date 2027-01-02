"""日次の再構成で古い記録を持ち越さず、原本を保つ。"""
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import search_memory as memory
import search_visibility


DAY = date(2026, 12, 26)
ORIGIN = 'https://example.invalid'


class SearchMemoryTest(unittest.TestCase):
    def setUp(self):
        self.row = dict(kind='web', provider='bing', id=next(iter(memory.ARCHIVE_WEB_IDS)),
                        path='/faq/', slot=7, date=DAY.isoformat(), target_hit=True, query='外部の非公開文')
        quality = patch.object(memory.rounds, 'comparable', return_value=True)
        context = patch.object(memory.rounds, 'observation_condition', side_effect=lambda row: (row.get('query'),))
        quality.start()
        context.start()
        self.addCleanup(quality.stop)
        self.addCleanup(context.stop)

    def test_web_gap_requires_consistent_destination_and_rechecks_after_publication(self):
        sources = [{'official': False, 'url': f'https://{host}.example/blog/'} for host in ('a', 'b', 'c')]
        today = dict(self.row, hit=True, target_hit=False, web_sources=sources)
        prior = dict(today, date='2026-12-25', web_sources=[sources[1], sources[1], dict(sources[2], page_confirmed=False)])
        active, review = memory.search_results([today, prior], DAY, {})
        self.assertFalse(review)
        self.assertEqual((active[0]['placement'], active[0]['shared_hosts']), ('other', 1))
        self.assertNotIn('example', str(active))
        checks = memory.confirmed_web({'active': active})
        baseline = {'question_id': today['id'], 'observations': [{'provider': 'bing'}],
                    'web_check': {'condition': active[0]['condition'], 'placement': 'outside'}}
        for publication in ('2026-12-25', '2026-12-26'):
            self.assertIsNone(memory.follow_up(checks, baseline, today['path'], publication))
        published = '2026-12-24'
        self.assertIsNone(memory.follow_up(checks, baseline, '/other/', published))
        self.assertIsNone(memory.follow_up(checks, dict(baseline, web_check={'condition':'別の地域'}), today['path'], published))
        later = memory.follow_up(checks, baseline, today['path'], published)
        self.assertTrue(later['official_hit'])
        self.assertFalse(later['target_cited'])
        for field in (dict(hit=False), dict(target_hit=True), dict(query='別の語'), dict(target_hit=None)):
            good, pending = memory.search_results([prior, dict(today, **field)], DAY, {})
            self.assertFalse(good)
            self.assertNotIn('condition', pending[0])
            if 'query' in field:
                self.assertNotIn('shared_hosts', pending[0])
            elif field.get('hit') is False:
                self.assertEqual((pending[0]['previous_placement'],pending[0]['placement']),('other','outside'))
        self.assertFalse(memory.search_results([prior, today], DAY, {}, missing=[('bing', today['id'], DAY.isoformat())])[0])
        self.assertFalse(memory.search_results([today, dict(today, slot=13)], DAY, {})[0])
        active, review = memory.search_results([prior, today], DAY, {today['path']:today['date']})
        self.assertFalse(active)
        self.assertEqual((review[0]['state'], review[0]['placement']), ('waiting', 'other'))
        self.assertFalse(memory.confirmed_web({'active': active}))

    def test_latest_two_distinct_days_and_retirement(self):
        today = self.row
        yesterday = dict(today, date='2026-12-25')
        old = dict(today, date='2026-12-19')
        current, review = memory.search_results([old, yesterday, today, today], DAY, {})
        self.assertEqual(len(current), 1)
        self.assertEqual(current[0]['dates'], [today['date'], yesterday['date']])
        self.assertNotIn(today['query'], str(current))
        self.assertFalse(review)
        for row in (dict(today, target_hit=None), dict(today, target_hit=False), dict(today, query='別条件')):
            self.assertFalse(memory.search_results([yesterday, today, row], DAY, {})[0])
            self.assertFalse(memory.search_results([yesterday, row], DAY, {})[0])
        self.assertFalse(memory.search_results([today, old], DAY, {})[0])
        self.assertFalse(memory.search_results([yesterday, today], DAY, {'/faq/': yesterday['date']})[0])
        missing = [('bing', today['id'], today['date'])]
        self.assertFalse(memory.search_results([yesterday, today], DAY, {}, missing=missing)[0])
        self.assertFalse(memory.search_results([yesterday, dict(today, path='/other/')], DAY, {})[0])

    def test_manual_updates_wait_and_a_rebuild_after_a_correction_forgets_the_old_finding(self):
        rows = [self.row, dict(self.row, date='2026-12-25')]
        with TemporaryDirectory() as folder:
            root = Path(folder)
            catalog = root / 'site/src/data/search-intents.json'
            catalog.parent.mkdir(parents=True)
            def capture():
                return memory.collect(root, ORIGIN, DAY, DAY, root, [])
            with patch.object(memory.rounds, 'round_records', return_value=[(root, {})]), patch.object(
                    memory.rounds, 'observations', side_effect=lambda *args, **kwargs: iter(rows)):
                before = capture()
                self.assertEqual(len(before['active']), 1)
                self.assertEqual(before, capture())
                catalog.write_text(json.dumps({'manualPageUpdates': [{'path': '/faq/', 'date': DAY.isoformat()}]}))
                self.assertFalse(capture()['active'])
                catalog.write_text('{}')
                rows[1]['target_hit'] = False
                self.assertFalse(capture()['active'])
                self.assertEqual(len(before['active']), 1)
        self.assertEqual(memory.revision_dates([{'path': '/faq/', 'status': 'updated',
            'publication': {'state': 'verified', 'verified_at': '2026-12-25T19:00:00+00:00'}}])['/faq/'], DAY.isoformat())

    def test_new_target_invalidates_both_old_dates_even_when_original_plan_was_fulfilled(self):
        rows = [dict(self.row, date='2026-12-24'), dict(self.row, date='2026-12-25'),
                dict(self.row, path='/other/')]
        active, review = memory.search_results(rows, DAY, {})
        self.assertFalse(active)
        self.assertEqual([item['path'] for item in review], ['/other/'])

    def test_no_cross_page_limit_and_no_unreleased_copy(self):
        history = [dict(path='/other/', status='skipped')] * 13 + [
            dict(path='/faq/', status='updated', period_end='2026-12-24', reason='旧原稿')]
        self.assertEqual(memory.previous_changes(history, '/faq/'), [
            dict(path='/faq/', status='updated', period_end='2026-12-24')])
        current = history[-1]
        self.assertFalse(memory.revision_dates([dict(current, publication={'state': 'withdrawn'})]))
        self.assertGreater(memory.revision_dates([dict(current, publication={'state': 'waiting'})])['/faq/'], DAY.isoformat())
        confirmed = dict(current, publication={'state': 'verified', 'verified_at': DAY.isoformat()})
        self.assertEqual(memory.revision_dates([confirmed, current])['/faq/'], DAY.isoformat())

    def test_return_only_the_direction_of_a_comparable_page_observation(self):
        effect = {'path': '/', 'scope': 'official', 'difference': -0.01, 'observed_rate': 0.05}
        def label(**fields):
            row = {'path': '/', 'status': 'updated', 'subsequent_observation': {**effect, **fields}}
            return memory.previous_changes([row], '/')[0].get('search_ctr')
        self.assertEqual(label(), '低下')
        self.assertEqual(label(difference=0), '同率')
        self.assertEqual(label(difference=.02), '上昇')
        for fields in ({'path': '/other/'}, {'difference': None}, {'difference': True}, {'difference': float('nan')},
                       {'overlapping_updates': ['other']}, {'reference': '自社の検索を止める前を含むため参考'}, {'scope': 'ga4'}):
            self.assertIsNone(label(**fields))
        item = {'status': 'rejected', 'path': '/', 'checks': {'任意の文字列': False}, 'feedback_checks': {}}
        self.assertNotIn('failed_checks', memory.previous_changes([item] * 15, '/', checks=['readability'])[0])
        self.assertEqual(len(memory.previous_changes([item] * 15, '/')), 12)

    def test_fresh_periods_do_not_add_ai_to_overall(self):
        with patch('knowledge.daily_report', return_value={'rows': {'/': [100, 5], '/faq/': [1, 0]}}):
            rows, missing = memory.search_metrics(None, DAY, ORIGIN, {})
            self.assertEqual(len(rows), 2)
            self.assertFalse(missing)
            for row in rows:
                self.assertEqual(row['current'], [700, 35])
            self.assertFalse(memory.search_metrics(None, DAY, ORIGIN, {'/': DAY.isoformat()})[0])
        with patch('knowledge.daily_report', return_value={'rows': {}}):
            self.assertEqual(memory.search_metrics(Path('.'), DAY, ORIGIN, {})[1], ['overall', 'generativeAi'])
        with patch('knowledge.daily_report', side_effect=ValueError):
            self.assertEqual(len(memory.search_metrics(None, DAY, ORIGIN, {})[1]), 2)

    def test_both_weeks_must_follow_the_search_policy(self):
        with TemporaryDirectory() as tmp, patch('knowledge.daily_report', return_value={'rows': {'/': [100, 5]}}) as report:
            root = Path(tmp)
            history = root / 'history'
            (root / 'monitoring').mkdir()
            (root / 'monitoring/catalog.json').write_text(json.dumps({
                'search_comparison_policy': {'origin': ORIGIN, 'from': DAY.isoformat()}}))
            early = DAY + timedelta(days=2 * memory.WINDOW - 2)
            held = memory.collect(history, ORIGIN, early, early, root, [])
            self.assertEqual(held['missing_periods'], ['overall', 'generativeAi'])
            self.assertFalse(held['metrics'])
            report.assert_not_called()
            ready = early + timedelta(days=1)
            self.assertEqual(len(memory.collect(history, ORIGIN, ready, ready, root, [])['metrics']), 2)

    def test_report_keeps_only_confirmed_data_and_surfaces_missing_tracking(self):
        rows = [self.row, dict(self.row, date='2026-12-25')]
        plan = {'date': DAY.isoformat(), 'slot': 7, 'web_provider_queries': {
            'bing': [self.row['id'], 'bad'], 'other': ['invalid']}}
        root = Path('missing-fixture')
        with patch.object(memory.rounds, 'round_records', return_value=[(None, plan)]), patch.object(
                memory.rounds, 'observations', return_value=rows), patch(
                'knowledge.daily_report', return_value={'rows': {'/faq/': [100, 0], '/hidden/?a=1': [1, 1]}}):
            live = memory.collect(root, ORIGIN, DAY, DAY, root, [])
            self.assertEqual(len(live['active']), 1)
            self.assertTrue(memory.for_page(live, '/faq/'))
            self.assertFalse(memory.for_page(live, '/else/'))
            live['pages'] = [{'path': '/new/', 'ga4': 'unseen', 'indexed': False}]
            lines = '\n'.join(memory.report(live))
            self.assertIn('/new/', lines)
            self.assertIn('GA4', lines)
            self.assertNotIn('/hidden/', lines)
            self.assertNotIn(self.row['query'], lines)
            self.assertIn('生成AI', lines)
            plan['slot'] = 13
            later = memory.collect(root, ORIGIN, DAY, DAY, root, [])
            self.assertFalse(later['active'])
            self.assertEqual(later['missing_by_scope'], {'web': 1})
            self.assertTrue(memory.report(later))
            unavailable = memory.collect(root, ORIGIN, DAY, DAY - timedelta(days=8), root, [])
            self.assertEqual(len(unavailable['missing_periods']), 2)
            self.assertTrue(memory.report(unavailable))
            limited = memory.collect(root, ORIGIN, DAY, DAY, root, [{'path': '/faq/', 'status': 'updated',
                                                                   'period_end': 'invalid'}])
            self.assertFalse(limited['metrics'])
            self.assertTrue(memory.report(limited))
        with patch('knowledge.daily_report', return_value={'rows': {'/': [0, 22]}}):
            self.assertFalse(memory.search_metrics(root, DAY, ORIGIN, {})[0])

    def test_new_public_url_without_a_ga_row_is_visible(self):
        index = {'date': DAY.isoformat(), 'public_ready': True, 'ready_since': {ORIGIN + '/': 'today'}}
        with patch.object(search_visibility, 'confirmed_public_urls', return_value={ORIGIN + '/', ORIGIN + '/new/'}):
            with patch.object(memory, 'daily_report', return_value={'pages': [(['/'], [1, 1])]}):
                pages = memory.coverage(None, ORIGIN, DAY, index)
                self.assertEqual(pages[1], {'path': '/new/', 'indexed': False, 'ga4': 'unseen'})
                self.assertEqual(memory.coverage(None, ORIGIN, DAY + timedelta(days=1), index), [])
            with patch.object(memory, 'daily_report', side_effect=FileNotFoundError):
                self.assertEqual(memory.coverage(None, ORIGIN, DAY, index)[1]['ga4'], 'incomplete')
