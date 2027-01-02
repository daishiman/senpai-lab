from datetime import date, datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import improve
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
        self.assertEqual(self.state()['changes'], [{'path': '/', 'fields': ['title'], 'checked_at': later.isoformat(),
                                                  'previous_at': (later - timedelta(days=1)).isoformat(),
                                                  'observed': {'title': changes.fingerprint('題名を変更')}}])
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

    def test_manual_change_seen_the_next_morning_is_counted_once(self):
        store_json(self.manual, {'manualPageUpdates': [{'path': '/', 'date': '2027-02-02', 'fields': ['body']}]})
        days = lambda: [row['date'] for row in changes.timeline(self.history, ORIGIN, self.root, [])]
        # 2日の朝に確認した後の手動変更を、3日の朝に見つける。
        for offset, text in enumerate(('前', '手動変更', '別の再編集')):
            changes.record(self.history, ORIGIN, NOW + timedelta(days=offset), {'/': source(text)})
            self.assertEqual(days(), [['2027-02-02'], ['2027-02-02'], ['2027-02-04', '2027-02-02']][offset])

    def test_each_detected_change_explains_only_one_manual_change(self):
        for edits, checks, expected in (
                # 2日続けて手動で直し、それぞれ翌朝に見つける。
                ((2, 3), (2, 3, 4), ['2027-02-03', '2027-02-02']),
                # 3日分を見つけた後の変化は、別の再編集として残す。
                ((2, 3), (2, 3, 4, 5), ['2027-02-05', '2027-02-03', '2027-02-02']),
                # 確認が空いた間の2回は、1度にまとめて見つかる。
                ((2, 3), (2, 6), ['2027-02-03', '2027-02-02']),
                ((2, 3), (2, 6, 7), ['2027-02-07', '2027-02-03', '2027-02-02']),
                # 1回目はその日のうちに、2回目は翌朝に見つける。
                ((2, 3), (1, 2, 4), ['2027-02-03', '2027-02-02'])):
            with self.subTest(edits=edits, checks=checks):
                self.path.unlink(missing_ok=True)
                store_json(self.manual, {'manualPageUpdates': [{'path': '/', 'date': f'2027-02-0{day}', 'fields': ['body']} for day in edits]})
                for day in checks:
                    changes.record(self.history, ORIGIN, NOW + timedelta(days=day - 2), {'/': source(f'{day}日の本文')})
                self.assertEqual([row['date'] for row in changes.timeline(self.history, ORIGIN, self.root, [])], expected)

    def test_publication_and_manual_change_are_each_counted_once(self):
        # 前夜か当日の朝に自動公開し、同じ日に手動でも直す。その後の記録のない変化は残す。
        for verified in ('2027-02-01T21:15:00+09:00', '2027-02-02T06:15:00+09:00', '2027-02-02T07:35:00+09:00'):
            for field, after in (('description', '公開した説明'), ('body', '公開した本文')):
                with self.subTest(verified=verified, field=field):
                    self.path.unlink(missing_ok=True)
                    store_json(self.manual, {'manualPageUpdates': [{'path': '/', 'date': '2027-02-02', 'fields': [field]}]})
                    page = lambda text: source(text) if field == 'body' else source(description=text)
                    for offset, text in enumerate(('前', after, '手動変更', '記録のない再編集'), -1):
                        changes.record(self.history, ORIGIN, NOW + timedelta(days=offset), {'/': page(text)})
                    item = {'status': 'updated', 'path': '/', 'after': {field: after}, 'publication': {
                        'state': 'verified', 'verified_at': verified, 'body_fingerprint': changes.body_fingerprint(page(after)[0])}}
                    self.assertEqual([row['date'] for row in changes.timeline(self.history, ORIGIN, self.root, [item])],
                                     sorted({'2027-02-04', '2027-02-02', verified[:10]}, reverse=True))

    def test_manual_change_does_not_hide_another_field_or_a_second_edit(self):
        store_json(self.manual, {'manualPageUpdates': [{'path': '/', 'date': '2027-02-02', 'fields': ['body']}]})
        # 2日の朝に見つけた変更が手動の分なので、3日の変化は別の再編集として残す。
        for offset, page in ((-1, source('前')), (0, source('手動変更')), (1, source('再編集', title='別の題名'))):
            changes.record(self.history, ORIGIN, NOW + timedelta(days=offset), {'/': page})
        rows = changes.timeline(self.history, ORIGIN, self.root, [])
        self.assertEqual([(row['date'], row['fields']) for row in rows], [('2027-02-03', ['title', 'body']), ('2027-02-02', ['body'])])

    def test_only_the_observed_value_published_since_the_last_check_is_counted_once(self):
        at = '2027-02-01T20:00:00+09:00'
        item = {'status': 'updated', 'path': '/', 'after': {'description': '公開した説明'},
                'publication': {'state': 'verified', 'verified_at': at}}
        changes.record(self.history, ORIGIN, NOW - timedelta(days=1), {'/': source()})
        changes.record(self.history, ORIGIN, NOW, {'/': source(description='公開した説明')})
        rows = lambda: changes.timeline(self.history, ORIGIN, self.root, [item])
        self.assertEqual(rows(), [{'path': '/', 'date': str(DAY), 'verified_at': at, 'fields': ['description']}])
        # 日次観測の後に公開を確認しても、同じ値なら公開確認の日時だけを残す。
        for delay in (timedelta(minutes=5), timedelta(days=1)):
            verified = NOW + delay
            item['publication']['verified_at'] = verified.isoformat()
            self.assertEqual(rows(), [{'path': '/', 'date': str(verified.date()), 'verified_at': verified.isoformat(), 'fields': ['description']}])
        # 同じ日本日付でも、公開した値と違う再編集は別に数える。
        item['publication']['verified_at'] = '2027-02-02T06:00:00+09:00'
        item['after']['description'] = '別の説明'
        self.assertEqual(rows()[0]['verified_ats'], ['2027-02-02T06:00:00+09:00', NOW.isoformat()])
        item['publication']['verified_at'], item['after']['description'] = at, '公開した説明'
        for offset, text in enumerate(('再編集', '公開した説明'), 1):
            changes.record(self.history, ORIGIN, NOW + timedelta(days=offset), {'/': source(description=text)})
        self.assertEqual([row['date'] for row in rows()], ['2027-02-04', '2027-02-03', str(DAY)])
        item['publication']['verified_at'] = '2027-02-05T07:35:00+09:00'
        self.assertEqual([row['date'] for row in rows()], ['2027-02-05', '2027-02-03', '2027-02-02'])
        item['publication']['verified_at'] = '2027-02-06T07:35:00+09:00'
        store_json(self.manual, {'manualPageUpdates': [{'path': '/', 'date': '2027-02-05', 'fields': ['description']}]})
        self.assertEqual([row['date'] for row in rows()], ['2027-02-06', '2027-02-05', '2027-02-04', '2027-02-03', '2027-02-02'])

    def test_publication_matches_the_whole_body_only_until_it_is_edited_again(self):
        at = datetime(2027, 2, 1, 20, tzinfo=JST)
        path = '/services/workflows/'
        page = source('見出し<p>公開した一文</p>ほかの本文')
        changes.record(self.history, ORIGIN, NOW - timedelta(days=1), {path: source('見出し<p>前</p>ほかの本文')})
        changes.record(self.history, ORIGIN, NOW, {path: page})
        file = self.history / f'improvements/{DAY}/status.json'
        for field in ('body', 'intro'):
            with self.subTest(field=field):
                store_json(file, {'status': 'pending', 'path': path, 'origin': ORIGIN, 'period_end': str(DAY),
                                  'interview_id': 'I', 'recommendation_id': 'R', 'baseline': {'scope': 'overall'},
                                  'owner_change': [{'field': field, 'before': '前', 'after': '公開した一文'}]})
                with patch.object(improve, 'HISTORY', self.history), patch.object(improve, 'datetime') as clock, \
                        patch.object(improve.owner_interview, 'list_requests', return_value=[{'id': 'I', 'status': 'approved'}]), \
                        patch.object(improve, 'fetch', return_value=(page[0].encode(), 'text/html', [])):
                    clock.now.return_value = at
                    improve.settle_owner_changes(ORIGIN, DAY)
                item = json.loads(file.read_text())
                rows = self.report(DAY + timedelta(days=28), [item])['rows']
                self.assertEqual([(row['verified_at'], row['reference']) for row in rows], [(at.isoformat(), '')])
                # 旧記録は一文だけで同じ公開と決めない。
                old = dict(item, publication={'state': 'verified', 'verified_at': at.isoformat()})
                self.assertEqual(len(changes.timeline(self.history, ORIGIN, self.root, [old])), 2)
                state = self.state()
                state['changes'][0]['observed']['body'] = changes.fingerprint('見出し公開した一文再編集')
                self.assertEqual(len(changes.timeline(self.history, ORIGIN, self.root, [item], state)), 2)

    def test_bad_rows_keep_valid_changes_as_reference(self):
        store_json(self.path, {'origin': ORIGIN, 'checked_at': NOW.isoformat(), 'changes': [
            None, {}, {'path': '/', 'fields': ['body'], 'checked_at': NOW.isoformat()}]})
        row, = self.report(DAY + timedelta(days=28))['rows']
        self.assertEqual((row['path'], row['reference']), ('/', '変更履歴が未確認のため参考'))

    def report(self, end, items=()):
        return comparisons.build(self.history, ORIGIN, self.root, items, end, end + timedelta(days=4))

    def fill(self, offset, scope, rows):
        day = (DAY + timedelta(days=offset)).isoformat()
        store_json(self.history / 'daily' / day / f'{scope}.json', {'date': day, 'origin': ORIGIN, 'limited': False, 'rows': rows})

    def complete(self, offset, rows):
        self.fill(offset, 'overall', rows)
        self.fill(offset, 'generativeAi', {})
        self.fill(offset, 'queries', {})

    def test_same_query_on_same_page_and_no_change_day_or_missing_reports(self):
        store_json(self.manual, {'manualPageUpdates': [{'date': str(DAY), 'path': '/', 'fields': ['body']}]})
        waiting = self.report(DAY + timedelta(days=27))
        self.assertEqual(waiting['next'], '2027-03-05')
        self.assertEqual(waiting['rows'][0]['status'], 'waiting')
        for offset in range(-7, 8):
            values = [10, 1] if offset < 0 else [20, 4] if offset else [999, 999]
            self.complete(offset, {'/': values, '/faq/': [999, 999]})
            self.fill(offset, 'queries', {'/': {'両方': values, '少数': [1, 0], '前' if offset < 0 else '後': [8, 1]},
                                           '/faq/': {'別ページ': [999, 999]}})
        self.fill(8, 'queries', {'/': {'両方': [999, 999]}})
        self.fill(-8, 'overall', {'/': [10, 1]})
        result = self.report(DAY + timedelta(days=28))
        self.assertIsNone(result['next'])
        row, = result['rows']
        # 前後の8日目は一部の集計しかないので、ページと検索語の両方から除く。
        self.assertEqual((row['baseline_views'], row['views'], row['query_days'], row['reference']), (70, 140, [7, 7], ''))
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

    def test_same_day_check_fills_only_pages_that_were_not_confirmed(self):
        changes.record(self.history, ORIGIN, NOW - timedelta(days=1), {'/': source(), '/faq/': source('質問')})
        changes.record(self.history, ORIGIN, NOW, {'/': source(), '/faq/': None})
        later = NOW + timedelta(hours=5)
        changes.record(self.history, ORIGIN, later, {'/': source('別の本文'), '/faq/': source('質問追加')})
        state = self.state()
        self.assertEqual(state['changes'], [{'path': '/faq/', 'fields': ['body'], 'checked_at': later.isoformat(),
                                             'previous_at': (NOW - timedelta(days=1)).isoformat(),
                                             'observed': {'body': changes.fingerprint('質問追加')}}])
        self.assertEqual(state['unconfirmed'], [])
        changes.record(self.history, ORIGIN, later + timedelta(hours=3), {'/': source('別の本文')})
        self.assertEqual(self.state(), state)

    def test_changes_on_two_search_days_of_one_local_day_overlap(self):
        # 日本の2月1日13時と20時は、検索の集計では1月31日と2月1日に分かれる。
        ats = ['2027-02-01T13:00:00+09:00', '2027-02-01T20:00:00+09:00']
        store_json(self.path, {'origin': ORIGIN, 'checked_at': ats[1], 'fingerprints': {}, 'changes': [
            {'path': '/', 'fields': ['body'], 'checked_at': at} for at in reversed(ats)]})
        row, = changes.timeline(self.history, ORIGIN, self.root, [])
        self.assertEqual((row['verified_at'], row['verified_ats']), (ats[1], ats))
        for offset in range(-9, 9):
            self.complete(offset, {'/': [999, 999] if offset in (-1, 0) else [10, 1] if offset < 0 else [20, 4]})
        row, = self.report(DAY + timedelta(days=28))['rows']
        self.assertEqual(row['reference'], 'ほかの変更と重なるため参考')
        self.assertEqual((row['baseline_days'], row['baseline_views'], row['views']), (8, 80, 160))
        # 同日の再編集で、先に公開した改善の集計日をずらさない。
        item = {'status': 'updated', 'path': '/', 'baseline': {'scope': 'overall'},
                'publication': {'state': 'verified', 'verified_at': ats[0]}}
        later = dict(item, publication={'state': 'verified', 'verified_at': ats[1]})
        self.report(DAY + timedelta(days=28), [later, item])
        self.assertEqual(later['effect']['observation_end'], str(DAY + timedelta(days=28)))
        self.assertEqual(item['effect']['observation_end'], str(DAY + timedelta(days=27)))
        self.assertEqual(item['effect']['reference'], row['reference'])

    def effect(self, difference):
        item = {'status': 'updated', 'path': '/', 'publication': {'state': 'verified', 'verified_at': '2027-02-02T07:30:00+09:00'},
                'effect': {'scope': 'overall', 'difference': difference, 'views': 1}}
        self.report(DAY + timedelta(days=28), [item])
        return item['effect']

    def test_recovered_and_reversed_effects_use_one_comparison(self):
        import search_memory
        for offset in range(-7, 8):
            self.complete(offset, {'/': [10, 2 if offset < 0 else 1]})
        for saved, expected in (({'status': 'unmeasurable', 'reason': '不足'}, '低下'), ({'difference': .1}, None)):
            item = {'status': 'updated', 'path': '/', 'publication': {'state': 'verified', 'verified_at': NOW.isoformat()},
                    'effect': {'scope': 'overall', **saved}}
            with patch.object(comparisons.official, 'comparison_days', wraps=comparisons.official.comparison_days) as days:
                row, = self.report(DAY + timedelta(days=28), [item])['rows']
            self.assertEqual(days.call_count, 1)
            self.assertEqual(item['effect']['difference'], row['difference'])
            self.assertEqual(item['effect'].get('reference', ''), row['reference'])
            self.assertNotIn('reason', item['effect'])
            self.assertEqual(search_memory.previous_changes([item], '/')[0].get('search_ctr'), expected)

    def test_saved_effect_follows_the_filled_reports(self):
        # 測れない状態へ戻った効果は、保存した値のまま成功に数えない。
        self.assertIn('一致しない', self.effect(.1)['reference'])
        for offset in range(-8, 9):
            self.complete(offset, {'/': [10, 1] if offset < 0 else [20, 4]})
        current = self.effect(.5)
        self.assertNotIn('reference', current)
        self.assertEqual((round(current['difference'], 6), current['views']), (.1, 160))
        reversed_sign = self.effect(-.1)
        # 保存値は原本に残し、参考表示にも最新の比較を使う。
        self.assertEqual((reversed_sign['difference'], reversed_sign['views']), (.1, 160))
        self.assertIn('一致しない', reversed_sign['reference'])

    def test_broken_change_history_is_not_read_as_no_changes(self):
        for content in ('{', json.dumps({'origin': ORIGIN, 'changes': [{}]})):
            with self.subTest(content=content):
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(content)
                self.assertEqual(self.effect(.1)['reference'], '変更履歴が未確認のため参考')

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
