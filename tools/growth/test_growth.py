from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sqlite3
import subprocess
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import knowledge
import insights
import official_signals
import open_items
import owner_interview
from improve import Page, validate
from release import release, settle_pending, unpublished_paths


class GrowthTest(unittest.TestCase):
    def test_editorial_history_uses_actual_recorded_date(self):
        with TemporaryDirectory() as folder, patch.object(knowledge, 'HISTORY', Path(folder)):
            base = Path(folder) / 'improvements'
            knowledge.save(base / '2026-12-01/status.json', {'status': 'updated', 'path': '/services/workflows/',
                           'recorded_at': '2026-12-19T08:00:00+09:00'})
            knowledge.save(base / '2026-12-02/status.json', {'status': 'updated', 'path': '/services/training/'})
            knowledge.save(base / '2026-12-03/status.json', {'status': 'pending', 'recorded_at': '2026-12-19'})
            invalid = base / '2026-12-04/status.json'
            invalid.parent.mkdir(parents=True)
            invalid.write_text('invalid')
            broken = base / '2026-12-05/status.json'
            broken.parent.mkdir(parents=True)
            broken.write_text('[]')
            with patch.object(open_items, 'improvement_records', wraps=open_items.improvement_records) as records:
                changes = knowledge.content_changes('2026-12-18', '2026-12-20')
                official_signals.last_checked(knowledge.HISTORY)
                self.assertEqual(records.call_count, 2)
            self.assertEqual(changes['/services/workflows/'][0]['date'], '2026-12-19')
            self.assertNotIn('/services/training/', changes)

    def test_analytics_archive_is_private_even_if_existing_directory_was_public(self):
        with TemporaryDirectory() as folder:
            history = Path(folder) / 'local'
            history.mkdir(mode=0o755)
            report = history / 'daily' / 'report.json'
            with patch.object(knowledge, 'HISTORY', history):
                knowledge.save(report, {'sessions': 3})
            self.assertEqual(history.stat().st_mode & 0o777, 0o700)
            self.assertEqual(report.stat().st_mode & 0o777, 0o600)

    def test_form_referrals_keep_internal_origins_and_unknown_separate(self):
        origin = 'https://senpai-lab.com'
        for page, referrer, expected in (
            ('/contact/', origin + '/services/workflows/?email=private', '/services/workflows/'),
            ('/', origin + '/services/', '/'),
            ('/contact/', 'https://other.invalid/', '(不明)'),
            ('/contact/', origin + '/contact/', '(不明)'),
            ('/contact/', '', '(不明)'),
            ('/contact/', origin + '/admin/', '(不明)'),
            ('/contact/', origin + '/people/person%40example.com/', '(不明)'),
        ):
            self.assertEqual(knowledge.form_referral_path(page, referrer, origin), expected)
        with TemporaryDirectory() as folder:
            history = Path(folder) / 'local'
            day = date(2026, 12, 22)
            data = {'totals': [([day.strftime('%Y%m%d')], [4, 3, 2])], 'sources': [], 'entry': [], 'pages': [],
                    'events': [], 'limited': [], 'timezones': {'Asia/Tokyo'}, 'form_referrals_status': 'available',
                    'form_referrals': [(('/contact/', origin + '/services/?private=x'), (2,)),
                                       (('/contact/', 'https://other.invalid/private'), (1,)), (('/', ''), (3,))]}
            with patch.object(knowledge, 'HISTORY', history):
                knowledge.archive_ga(day, origin, data)
            archived = json.loads((history / 'daily' / day.isoformat() / 'ga4.json').read_text())
            result = knowledge.sum_ga([archived])
            self.assertEqual(result['form_referrals'], {'/services/': 2, '(不明)': 1, '/': 3})
            self.assertEqual(result['form_clicks'], 6)
            self.assertEqual(result['form_via_contact_clicks'], 3)
            self.assertEqual(result['form_referral_days'], 1)
            self.assertEqual(result['form_referral_full_days'], 0)
            self.assertEqual(knowledge.sum_ga([{**archived, 'date': '2026-12-23'}])['form_referral_full_days'], 1)
            self.assertIsNone(knowledge.sum_ga([])['form_clicks'])
            self.assertNotIn('other.invalid', json.dumps(archived))

    def test_ga_archive_retains_only_sanitized_click_destinations_and_upserts_sqlite(self):
        with TemporaryDirectory() as folder:
            history = Path(folder) / 'local'
            day = date(2026, 12, 19)
            data = {'totals': [([day.strftime('%Y%m%d')], [4, 3, 2])], 'sources': [], 'entry': [], 'pages': [],
                    'events': [(['/services/', 'interest_click_home_contact'], [2])], 'limited': [],
                    'timezones': {'Asia/Tokyo'}, 'audience_status': 'available',
                    'devices': [(['mobile'], [3, 2])], 'new_returning': [(['returning'], [3, 2])],
                    'destination_status': 'available',
                    'campaign_status': 'available', 'campaigns': [(['youtube','social','ai-intro'],[3]), (['note','social','person@example.com'],[1])],
                    'click_destinations': [(['/services/?email=private@example.com', 'interest_click_home_contact',
                                             'https://senpai-lab.com/contact/?email=private@example.com#form'], [2]),
                                           (['/services/', 'interest_click_contact_mail', 'mailto:person@example.com'], [1])]}
            with patch.object(knowledge, 'HISTORY', history):
                knowledge.archive_ga(day, 'https://senpai-lab.com', data)
                knowledge.archive_ga(day, 'https://senpai-lab.com', data)
            archived = json.loads((history / 'daily' / day.isoformat() / 'ga4.json').read_text())
            self.assertEqual(archived['totals'][0][1], [4, 3, 2])
            self.assertEqual(archived['click_destinations'][0][0][2], '/contact/')
            self.assertEqual(archived['click_destinations'][1][0][2], 'mailto:')
            self.assertEqual(archived['campaigns'], [[['youtube','social','ai-intro'],[3]]])
            self.assertEqual(knowledge.sum_ga([archived])['campaigns'], {'youtube / social / ai-intro': 3})
            self.assertEqual(knowledge.sum_ga([archived])['campaign_days'], 1)
            self.assertNotIn('private@example.com', json.dumps(archived))
            with sqlite3.connect(history / 'analytics-history.sqlite3') as connection:
                count, = connection.execute('SELECT count(*) FROM daily_aggregates WHERE scope="ga4"').fetchone()
                payload, = connection.execute('SELECT payload_json FROM daily_aggregates WHERE scope="ga4"').fetchone()
            self.assertEqual(count, 1)
            self.assertNotIn('private@example.com', payload)

    def test_profile_retry_keeps_measured_rows_in_json_and_sqlite(self):
        with TemporaryDirectory() as folder, patch.object(knowledge, 'HISTORY', Path(folder) / 'local'):
            day = date(2026, 12, 20)
            origin = 'https://senpai-lab.com'
            data = dict(totals=[], sources=[], entry=[], pages=[], events=[], limited=[], timezones={'Asia/Tokyo'})
            measured = {'status': 'ok', 'rows': [[['Chrome'], [3, 2]]]}
            knowledge.archive_ga(day, origin, {**data, 'visitor_profile': {'browsers': measured}})
            knowledge.archive_ga(day, origin, {**data, 'visitor_profile': {'browsers': {'status': 'unavailable', 'rows': []}}})
            knowledge.archive_ga(day, origin, data)
            extended = {'property': 'website', 'searchType': 'web', 'scope': 'overall', 'dimensions': ['country', 'device'],
                        'status': 'ok', 'rows': [{'keys': ['jpn', 'MOBILE'], 'impressions': 5, 'clicks': 1}]}
            knowledge.archive_search(day, origin, 'overall', SimpleNamespace(limited=False, rows=[], extended=[extended]))
            knowledge.archive_search(day, origin, 'overall', SimpleNamespace(limited=False, rows=[], extended=[{**extended, 'status': 'no_rows', 'rows': []}]))
            knowledge.archive_search(day, origin, 'overall', SimpleNamespace(limited=False, rows=[]))
            with sqlite3.connect(knowledge.HISTORY / 'analytics-history.sqlite3') as connection:
                records = dict(connection.execute('SELECT scope, payload_json FROM daily_aggregates'))
            self.assertEqual(json.loads(records['ga4'])['visitor_profile']['browsers'], {**measured, 'latest_status': 'unavailable'})
            self.assertEqual(json.loads(records['overall'])['extended'], [{**extended, 'latest_status': 'no_rows'}])
            for scope, payload in records.items():
                archived = json.loads((knowledge.HISTORY / 'daily' / day.isoformat() / f'{scope}.json').read_text())
                self.assertEqual(archived, json.loads(payload))

    def test_ga_empty_reports_remain_unknown_and_show_successful_collection(self):
        with TemporaryDirectory() as folder, patch.object(knowledge, 'HISTORY', Path(folder) / 'local'):
            day = date(2026, 12, 19)
            origin = 'https://senpai-lab.com'
            report = {'date':day.isoformat(),'origin':origin,'limited':[],'totals':[],
                      'destination_status':'available','destination_limited':False}
            knowledge.save(knowledge.HISTORY / 'daily' / day.isoformat() / 'ga4.json', report)
            collection = {'empty_days':[],'destination_api_days':0}
            rows, missing = knowledge.period(day, origin, 'ga4', collection)
            self.assertEqual(rows, [])
            self.assertIn(day.isoformat(), missing)
            self.assertEqual(collection, {'empty_days':[day.isoformat()],'destination_api_days':1})

    def test_click_destination_comparison_never_treats_uninstrumented_history_as_zero(self):
        with TemporaryDirectory() as folder, patch.object(knowledge, 'HISTORY', Path(folder) / 'local'):
            end = date(2026, 12, 19)
            origin = 'https://example.com'
            first_measured = end - timedelta(days=6)
            for offset in range(14):
                day = end - timedelta(days=offset)
                destinations = ([(['/services/', 'interest_click_home_contact', '/contact/'], [1])]
                                 if day == first_measured else [])
                knowledge.archive_ga(day, origin, {
                    'totals': [([day.strftime('%Y%m%d')], [3, 2, 1])], 'sources': [], 'entry': [], 'pages': [],
                    'events': [], 'limited': [], 'timezones': {'Asia/Tokyo'},
                    'destination_status': 'available', 'click_destinations': destinations,
                })
            result = knowledge.analyze(origin, end)
            current, previous = result['scopes']['ga4']['current'], result['scopes']['ga4']['previous']
            self.assertEqual(current['click_destination_days'], 7)
            self.assertEqual(current['click_destinations'], [
                {'source': '/services/', 'event': 'interest_click_home_contact', 'destination': '/contact/', 'clicks': 1},
            ])
            self.assertEqual(previous['click_destination_days'], 0)
            self.assertEqual(previous['destination_status'], 'unregistered_or_unavailable')
            self.assertIsNone(previous['click_destinations'])

    def test_incomplete_history_does_not_create_search_optimization(self):
        with TemporaryDirectory() as folder, patch.object(knowledge, 'HISTORY', Path(folder)):
            end = date(2026, 12, 13)
            knowledge.save(Path(folder) / 'daily' / end.isoformat() / 'overall.json', {
                'date': end.isoformat(), 'origin': 'https://example.com', 'limited': False, 'rows': {'/services/workflows/': [1000, 1]},
            })
            result = knowledge.analyze('https://example.com', end)
            self.assertEqual(result['opportunities'], [])
            # 直近日は検索全体しか取れていないため、この日も欠測。
            self.assertEqual(len(result['scopes']['overall']['missing']), 7)
            with sqlite3.connect(Path(folder) / 'analytics-history.sqlite3') as connection:
                self.assertEqual(connection.execute("SELECT count(*) FROM analyses WHERE kind='period'").fetchone()[0], 1)

    def test_recent_search_days_need_complete_and_settled_reports(self):
        with TemporaryDirectory() as folder, patch.object(knowledge, 'HISTORY', Path(folder) / 'local'):
            end, origin = date(2027, 1, 10), 'https://example.com'
            scopes = ('overall', 'generativeAi', 'queries')
            for offset in range(14):
                day = str(end - timedelta(days=offset))
                for scope in scopes:
                    if offset in (1, 9) and scope == 'queries':
                        continue
                    rows = {'/': [1, 0]} if offset == 2 and scope == 'overall' else {}
                    knowledge.save(knowledge.HISTORY / 'daily' / day / f'{scope}.json',
                                   {'date': day, 'origin': origin, 'limited': False, 'rows': rows})
            with patch.object(knowledge, 'daily_report', wraps=knowledge.daily_report) as read:
                result = knowledge.analyze(origin, end)
            for scope in scopes:
                self.assertEqual(result['scopes'][scope]['missing'], ['2027-01-09', '2027-01-10'])
                self.assertEqual(result['scopes'][scope]['previous_missing'], ['2027-01-01'])
            self.assertEqual(sum(call.args[-1] in scopes for call in read.call_args_list), 14 * 3)
            trend = insights.daily_trend(origin, end, history=knowledge.HISTORY)
            self.assertEqual(trend['impressions'][-4:], [0, 1, None, None])
            self.assertEqual(trend['ai_impressions'][-4:], [0, 0, None, None])

    def test_two_complete_periods_identify_ctr_decline(self):
        with TemporaryDirectory() as folder, patch.object(knowledge, 'HISTORY', Path(folder)):
            end = date(2026, 12, 13)
            for offset in range(14):
                day = end - timedelta(days=offset)
                knowledge.save(Path(folder) / 'daily' / day.isoformat() / 'overall.json', {
                    'date': day.isoformat(), 'origin': 'https://example.com', 'limited': False,
                    'rows': {'/services/workflows/': [100, 1 if offset < 7 else 5]},
                })
                for scope in ('generativeAi', 'queries'):
                    knowledge.save(Path(folder) / 'daily' / str(day) / f'{scope}.json',
                                   {'date': str(day), 'origin': 'https://example.com', 'limited': False, 'rows': {}})
            with patch.object(knowledge, 'sum_search', wraps=knowledge.sum_search) as total:
                result = knowledge.analyze('https://example.com', end)
            self.assertEqual(total.call_count, 4)
            self.assertEqual(result['opportunities'][0]['clicks'], 7)
            self.assertEqual(result['opportunities'][0]['previous_clicks'], 35)

    def test_metric_aggregation_and_link_rate(self):
        result = knowledge.sum_ga([{'pages': [[['/'], [10, 50]]], 'sources': [[['note', 'referral'], [3]]], 'entry': [[['/'], [4]]],
                                    'events': [[['/', 'interest_view_home_contact'], [8]], [['/', 'interest_click_home_contact'], [2]]]}])
        self.assertEqual(result['pages']['/']['seconds_per_view'], 5)
        self.assertEqual(result['link_rates']['/ / interest_view_home_contact']['rate'], 0.25)

    def test_active_users_are_daily_user_days_and_average_not_weekly_unique_people(self):
        reports = [
            {'date': '2026-12-18', 'totals': [[['20261218'], [4, 3, 2]]], 'pages': [], 'sources': [], 'entry': [], 'events': [],
             'audience_status': 'available', 'devices': [[['mobile'], [3, 2]]],
             'new_returning': [[['new'], [2, 2]], [['returning'], [2, 1]]]},
            {'date': '2026-12-19', 'totals': [[['20261219'], [5, 4, 1]]], 'pages': [], 'sources': [], 'entry': [], 'events': [],
             'audience_status': 'available', 'devices': [[['desktop'], [5, 4]]],
             'new_returning': [[['new'], [1, 1]], [['returning'], [4, 3]]]},
        ]
        result = knowledge.sum_ga(reports)
        self.assertEqual(result['active_user_days'], 7)
        self.assertEqual(result['active_users_daily_average'], 3.5)
        self.assertEqual(result['new_users'], 3)
        self.assertEqual(result['devices'], {'mobile': 3, 'desktop': 5})
        self.assertEqual(result['new_returning'], {'new': 3, 'returning': 6})
        self.assertEqual(result['device_active_user_days'], {'mobile': 2, 'desktop': 4})

    def test_page_attribution_and_search_terms_compare_only_complete_periods(self):
        with TemporaryDirectory() as folder, patch.object(knowledge, 'HISTORY', Path(folder)):
            end = date(2026, 12, 13)
            origin = 'https://example.com'
            for offset in range(14):
                day = end - timedelta(days=offset)
                views = 10 if offset < 7 else 4
                data = {'totals': [([day.strftime('%Y%m%d')], [views, views])], 'sources': [], 'entry': [],
                        'pages': [(['/works/'], [views, 30])], 'events': [(['/works/', 'interest_section_view_article_part_4'], [3]),
                                                                          (['/works/', 'interest_20s_article_part_4'], [2])],
                        'limited': [], 'timezones': {'Asia/Tokyo'}, 'attribution_limited': [],
                        'landing_sources': [(['/works/?private=value', 'google', 'organic'], [views])],
                        'page_sources': [(['/works/#fragment', 'google', 'organic'], [views]), (['(not set)', 'x', 'none'], [1])]}
                knowledge.archive_ga(day, origin, data)
                # 検索語の表示・クリックを含む全体の集計もそろえる。
                counts = [views, 2 if offset < 7 else 1]
                for scope in ('overall', 'generativeAi'):
                    knowledge.save(Path(folder) / 'daily' / str(day) / f'{scope}.json',
                                   {'date': str(day), 'origin': origin, 'limited': False, 'rows': {'/works/': counts} if scope == 'overall' else {}})
                knowledge.save(Path(folder) / 'daily' / day.isoformat() / 'queries.json',
                               {'date': day.isoformat(), 'origin': origin, 'limited': False,
                                'rows': {'/works/': {'AI`<検索>': counts}}})
            result = knowledge.analyze(origin, end)
            item = result['traffic'][0]
            self.assertEqual(item['change'], 42)
            self.assertEqual(item['sources'][0]['change'], 42)
            self.assertEqual(item['queries'][0]['change'], 7)
            self.assertEqual(item['sections'][0]['label'], '記事本文（計測節ID 4）')
            self.assertNotIn('private=value', (Path(folder) / 'daily' / end.isoformat() / 'ga4.json').read_text())
            report = (Path(folder) / 'analysis' / f'{end.isoformat()}.md').read_text()
            self.assertIn('AI｀＜検索＞', report)
            (Path(folder) / 'daily' / end.isoformat() / 'ga4.json').unlink()
            (Path(folder) / 'daily' / end.isoformat() / 'queries.json').unlink()
            partial = knowledge.analyze(origin, end)['traffic'][0]
            self.assertIsNone(partial['change'])
            self.assertIsNone(partial['sources'][0]['change'])
            self.assertIsNone(partial['queries'][0]['change'])

    def test_public_copy_cannot_change_unrelated_page_or_drop_business(self):
        page = Page('<title>AIによる業務の仕組み化｜明石 | senpai-lab</title><main>AIによる業務の仕組み化では仕事の流れを聞いて進めます。</main>')
        proposal = {'decision': 'apply', 'title': 'AIによる業務の仕組み化｜明石', 'description': '業務の流れを聞き、仕事に合う使い方を確認してAIを使った業務の仕組みを整備します。', 'quote': 'AIによる業務の仕組み化では仕事の流れを聞いて進めます。'}
        self.assertEqual(validate(proposal, page, '/services/workflows/'), {'description': proposal['description']})
        with self.assertRaises(ValueError):
            validate(proposal, page, '/privacy/')
        with self.assertRaises(ValueError):
            validate({**proposal, 'title': '業務の流れを聞く方法を考えます'}, page, '/services/workflows/')
        with self.assertRaises(ValueError):
            validate({**proposal, 'quote': 'この主張は元ページには存在しません'}, page, '/services/workflows/')

    def test_release_holds_preexisting_changes(self):
        with patch('release.command') as shell, patch('release.save') as record:
            release(False, 'https://example.com', date(2026, 12, 19))
            shell.assert_not_called()
            self.assertEqual(record.call_args.args[1]['status'], 'pending')
            self.assertTrue(record.call_args.args[1]['checkout'])

    def test_pending_release_settles_only_with_evidence_from_its_own_checkout(self):
        now = datetime(2026, 12, 23, 10, 30)
        with TemporaryDirectory() as folder:
            history, repo = Path(folder) / 'history', Path(folder) / 'repo'
            public = repo / 'site/src/data/weekly-readings.json'
            public.parent.mkdir(parents=True)
            public.write_text('[]')
            public.with_name('seo-overrides.json').write_text('{}')
            def git(*args):
                subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.com', *args], cwd=repo, check=True, capture_output=True)
            git('init', '-q')
            git('add', '.')
            git('commit', '-qm', 'base')
            path = history / 'releases/2026-12-20.json'
            pending = {'status': 'pending', 'detail': '当時の理由', 'checkout': str(repo)}
            self.assertFalse(settle_pending(history, now))  # 記録なし
            with patch.object(knowledge, 'HISTORY', history):
                knowledge.save(path, pending)
                self.assertFalse(settle_pending(history, now))  # origin/main を確認できない
                git('update-ref', 'refs/remotes/origin/main', 'HEAD')
                public.write_text('[1]')
                self.assertFalse(settle_pending(history, now))  # 未公開の更新が残る
                self.assertEqual(json.loads(path.read_text()), pending)
                public.write_text('[]')
                self.assertTrue(settle_pending(history, now))
                record = json.loads(path.read_text())
                self.assertEqual({key: record[key] for key in pending}, pending)
                self.assertEqual(record['resolution']['status'], 'no_unpublished_changes')
                self.assertEqual(record['resolution']['checked_at'], now.isoformat())
                self.assertFalse(settle_pending(history, now))  # 解消済みは書き換えない
                knowledge.save(path, {**pending, 'checkout': str(repo / 'missing')})
                self.assertFalse(settle_pending(history, now))
                knowledge.save(history / 'releases/2026-12-21.json', {'status': 'submitted'})
                knowledge.save(path, pending)
                self.assertTrue(settle_pending(history, now))  # 後の公開が進んでいても、残った保留を確かめる
                self.assertEqual(json.loads((history / 'releases/2026-12-21.json').read_text()), {'status': 'submitted'})
                # 作業場所が分からない準備中の記録は、変更が残っていないと判断しない。
                preparing = history / 'releases/2026-12-22-07-daily.json'
                knowledge.save(preparing, {'status': 'preparing'})
                self.assertFalse(settle_pending(history, now))
                knowledge.save(preparing, {'status': 'preparing', 'checkout': str(repo)})
                self.assertTrue(settle_pending(history, now))

    def test_held_daily_release_keeps_the_proof_to_resume_and_holds_only_its_page(self):
        seo = 'site/src/data/seo-overrides.json'
        def shell(*args):
            if args[:2] == ('git', 'status'):
                return f' M {seo}'
            if args[:2] == ('git', 'rev-parse'):
                return 'head'
            if args[:2] == ('git', 'hash-object'):
                return 'blob'
            if args[:2] == ('git', 'remote'):
                return 'https://github.com/daishiman/senpai-lab'
            if args[:2] == ('gh', 'api'):
                return json.dumps({'value': 'false'})
            raise AssertionError(args)
        with TemporaryDirectory() as folder:
            history = Path(folder)
            after = dict([('/services/', dict(description='改善'))])
            (history / seo).parent.mkdir(parents=True)
            (history / seo).write_text(json.dumps(after))
            knowledge.save(history / 'improvements/2026-12-24-13/status.json', dict(
                status='updated', path='/services/', before=None, after=after['/services/'], output_version=owner_interview.fingerprint(after)))
            with patch.object(knowledge, 'HISTORY', history), patch('release.HISTORY', history), patch('release.ROOT', history), \
                    patch('release.command', side_effect=shell), patch('release.subprocess.check_output', return_value='{}'):
                release(True, 'https://senpai-lab.com', date(2026, 12, 24), daily=True, slot=13)
                path = history / 'releases/2026-12-24-13-daily.json'
                record = json.loads(path.read_text())
                self.assertEqual({key: record[key] for key in ('status', 'branch', 'base', 'blob', 'slot')},
                                 {'status': 'pending', 'branch': 'feat/daily-2026-12-24-13', 'base': 'head', 'blob': 'blob', 'slot': 13})
                knowledge.save(history / 'improvements/2026-12-24-07/status.json', {'status': 'updated', 'path': '/'})
                knowledge.save(history / 'releases/2026-12-24-07-daily.json', {'status': 'published'})
                # 本番と照合した日時のない記録は、公開を確かめたことにしない。
                self.assertEqual(unpublished_paths(history), {'/', '/services/'})
                knowledge.save(history / 'releases/2026-12-24-07-daily.json', {'status': 'published', 'verified_at': '2026-12-24T07:40:00+09:00'})
                self.assertEqual(unpublished_paths(history), {'/services/'})
                # 壊れた公開記録も、公開を確かめたことにしない。
                (history / 'releases/2026-12-24-07-daily.json').write_text('{')
                self.assertEqual(unpublished_paths(history), {'/', '/services/'})
                knowledge.save(path, {**record, 'resolution': {'status': 'no_unpublished_changes'}})
                self.assertEqual(unpublished_paths(history), {'/'})


if __name__ == '__main__':
    unittest.main()
