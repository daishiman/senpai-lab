from datetime import date, datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import page_changes as changes
import page_comparisons as comparisons
import search_cycle
import site_consistency
from monitor_common import JST, store_json

ORIGIN = 'https://example.com'
NOW = datetime(2027, 2, 2, 7, 30, tzinfo=JST)
DAY = date(2027, 2, 1)


def source(body='主な本文', title='題名', description='説明文'):
    return (f'<title>{title}</title><meta name="description" content="{description}"><main>{body}</main>', [title], [description])


class PageChangesTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.history = self.root / 'knowledge/local'
        self.path = changes.history_file(self.history)
        self.manual = self.root / 'site/src/data/search-intents.json'

    def state(self):
        return json.loads(self.path.read_text())

    def test_baseline_once_a_day_and_only_changed_fields(self):
        def page(day):
            return source(f'主な<span>本文</span>2027年1月{day}日<nav>案内{day}</nav><footer>{day}</footer>'
                          f'<div class="side-news"><div>新着</div>{day}</div><ul class="news-list">{day}</ul>'
                          f'<p class="article-dates">更新日{day}</p><time>{day}</time><script>{day}</script>')
        changes.record(self.history, ORIGIN, NOW, {'/': page(1)})
        self.assertEqual(self.state()['changes'], [])
        changes.record(self.history, ORIGIN, NOW, {'/': source('別の本文')})
        changes.record(self.history, ORIGIN, NOW + timedelta(days=1), {'/': page(2)})
        self.assertEqual(self.state()['changes'], [])
        later = NOW + timedelta(days=2)
        changes.record(self.history, ORIGIN, later, {'/': source(title='題名を変更'), '/faq/': source()})
        self.assertEqual(self.state()['changes'], [{'path': '/', 'fields': ['title'], 'checked_at': later.isoformat()}])
        changes.record(self.history, ORIGIN, later + timedelta(days=1), {'/': source('本文変更', '題名を変更', '説明変更')})
        self.assertEqual(self.state()['changes'][-1]['fields'], ['description', 'body'])
        for word in ('主な本文', '本文変更', '説明変更', '題名を変更'):
            self.assertNotIn(word, self.path.read_text())

    def test_partial_failure_keeps_last_success_and_does_not_fetch_again(self):
        routes = ['/', '/faq/']
        visited = []
        pages = {'/': '最初', '/faq/': '質問'}

        def reader(url):
            visited.append(url)
            if url.endswith('.xml'):
                return ('<urlset>' + ''.join(f'<url><loc>{ORIGIN}{p}</loc></url>' for p in routes) + '</urlset>').encode(), 'text/xml', []
            text = pages[url.removeprefix(ORIGIN)]
            if not text:
                raise OSError('取得失敗')
            return source(text)[0].encode(), 'text/html', []

        capture = site_consistency.capture
        with patch.object(site_consistency, 'required_routes', return_value=set(routes)), \
                patch.object(site_consistency, 'capture', side_effect=lambda origin, **kw: capture(origin, reader, **kw)):
            found = search_cycle.publication_pages(ORIGIN, self.history, NOW)
            self.assertEqual(found['/']['content'][-1], '最初')
            self.assertCountEqual(visited, [ORIGIN + route for route in [*routes, '/sitemap.xml']])
            pages.update({'/': None, '/faq/': '質問追加'})
            with self.assertRaises(OSError):
                changes.capture(self.history, ORIGIN, NOW + timedelta(days=1))
            self.assertEqual(self.state()['unconfirmed'], ['/'])
            self.assertEqual(self.state()['changes'][0]['path'], '/faq/')
            pages['/'] = '修正'
            changes.capture(self.history, ORIGIN, NOW + timedelta(days=2))
            self.assertEqual(self.state()['changes'][-1]['path'], '/')
            self.assertEqual(self.state()['unconfirmed'], [])
            self.path.write_text('不正')
            self.assertEqual(len(changes.capture(self.history, ORIGIN, NOW)), 2)
            self.assertEqual(self.path.read_text(), '不正')

    def test_manual_verified_and_detected_changes_are_combined_by_local_day(self):
        store_json(self.manual, {'manualPageUpdates': [
            {'path': '/', 'date': '2027-02-02', 'fields': ['intro', 'description']},
            {'path': '/', 'date': '2027-02-02', 'fields': ['body']},
            {'path': '/faq/', 'date': '2027-02-01'}]})
        changes.record(self.history, ORIGIN, NOW - timedelta(days=1), {'/': source()})
        changes.record(self.history, ORIGIN, NOW, {'/': source('本文変更')})
        item = {'status': 'updated', 'path': '/', 'period_end': '2027-01-30', 'origin': ORIGIN,
                'before': {'description': '同じ'}, 'after': {'title': '変更', 'description': '同じ'}}
        at = '2027-02-01T21:00:00+00:00'
        store_json(self.history / 'search-cycle/publication/2027-01-30.json', {'origin': ORIGIN, 'path': '/', 'verified_at': at})
        rows = changes.timeline(self.history, ORIGIN, self.root, [item, dict(item, path='/other/'), {'status': 'skipped'}])
        self.assertEqual(rows, [{'path': '/', 'date': '2027-02-02', 'fields': list(changes.FIELDS), 'verified_at': at},
                                {'path': '/faq/', 'date': '2027-02-01', 'fields': []}])

    def report(self, end, items=()):
        return comparisons.build(self.history, ORIGIN, self.root, items, end, end + timedelta(days=4))

    def fill(self, offset, scope, rows):
        day = (DAY + timedelta(days=offset)).isoformat()
        store_json(self.history / 'daily' / day / f'{scope}.json', {'date': day, 'origin': ORIGIN, 'limited': False, 'rows': rows})

    def test_same_query_on_same_page_and_no_change_day_or_missing_reports(self):
        store_json(self.manual, {'manualPageUpdates': [{'date': str(DAY), 'path': '/', 'fields': ['body']}]})
        waiting = self.report(DAY + timedelta(days=27))
        self.assertEqual(waiting['next'], '2027-03-05')
        self.assertEqual(waiting['rows'][0]['status'], 'waiting')
        for offset in range(-7, 8):
            values = [10, 1] if offset < 0 else [20, 4] if offset else [999, 999]
            self.fill(offset, 'overall', {'/': values, '/faq/': [999, 999]})
            self.fill(offset, 'queries', {'/': {'両方': values, '少数': [1, 0], '前' if offset < 0 else '後': [8, 1]},
                                           '/faq/': {'別ページ': [999, 999]}})
        self.fill(8, 'queries', {'/': {'両方': [999, 999]}})
        self.fill(-8, 'overall', {'/': [10, 1]})
        result = self.report(DAY + timedelta(days=28))
        self.assertIsNone(result['next'])
        row, = result['rows']
        self.assertEqual((row['baseline_views'], row['views'], row['query_days'], row['reference']), (80, 140, [7, 7], ''))
        self.assertAlmostEqual(row['difference'], .1)
        terms = {term['query']: term for term in row['queries']}
        self.assertEqual(set(terms), {'両方', '少数', '前', '後'})
        self.assertEqual((terms['両方']['baseline_rate'], terms['両方']['observed_rate']), (.1, .2))
        self.assertEqual(terms['少数']['status'], 'unmeasurable')
        self.assertEqual(terms['前']['status'], 'unmatched')
        self.assertIsNone(terms['前']['after'])
        self.assertIsNone(terms['後']['before'])

    def test_stop_and_other_changes_on_either_side_are_reference_only(self):
        at = '2026-12-30T09:00:00+09:00'
        item = {'status': 'updated', 'path': '/', 'publication': {'state': 'verified', 'verified_at': at},
                'effect': {'scope': 'overall', 'difference': -.1}}
        store_json(self.manual, {'manualPageUpdates': [{'date': day, 'path': '/'} for day in ('2026-12-01', '2027-01-26')]})
        report = self.report(DAY, [item])
        row = report['rows'][1]
        self.assertEqual(row['status'], 'unmeasurable')
        self.assertIsNone(row['baseline_views'])
        self.assertIsNone(row['views'])
        self.assertIn('変更前 未確認、変更後 未確認', row['reason'])
        self.assertIn('未確認', comparisons.reference(None, '/', at))
        self.assertEqual(row['reference'], 'ほかの変更と重なるため参考。自社の検索を止める前を含むため参考')
        self.assertEqual(row['reference'], item['effect']['reference'])
        self.assertEqual(row['query_days'], [0, 0])
        for edge in (0, 2):
            self.assertIn('ほかの変更', report['rows'][edge]['reference'])
        self.assertEqual(comparisons.reference([{'date': '2027-01-27', 'path': '/'}], '/', at), '自社の検索を止める前を含むため参考')
        self.assertEqual(comparisons.reference([], '/', '2027-01-23T20:00:00+09:00'), '')
        self.assertEqual(comparisons.reference([], '/', '2026-11-27T20:00:00+09:00'), '')

    def test_recent_results_and_failure(self):
        changes.record(self.history, ORIGIN, NOW, {'/': None})
        report = self.report(NOW.date() - timedelta(days=4))
        self.assertEqual(report['unconfirmed'], ['/'])
        report['rows'] = [{'date': i, 'status': 'waiting' if i < 11 else 'compared'} for i in range(20)]
        summary = comparisons.summary(report)
        self.assertEqual(summary['count'], 20)
        self.assertEqual([row['date'] for row in summary['rows']], [*range(10), *range(11, 16)])
        with patch.object(changes, 'timeline', side_effect=ValueError):
            self.assertIsNone(self.report(DAY))
