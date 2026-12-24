from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, MagicMock
from types import SimpleNamespace
import json
import sqlite3
import sys
from urllib.error import HTTPError

import cloud_improvement as cloud
import knowledge
import daily_editorial
from test_hourly_remote import Store, DB
from test_hourly_measurements import CONFIG, NOW, CATALOG
from 週次レポート import SearchReport

DAY = date(2026, 12, 20)


class DailyStore(Store):
    def __init__(self):
        super().__init__()
        self.db.execute('CREATE TABLE daily_aggregates(day TEXT,origin TEXT,scope TEXT,payload_json TEXT,updated_at TEXT,PRIMARY KEY(day,origin,scope))')
        self.db.execute('CREATE TABLE analyses(end TEXT,origin TEXT,kind TEXT,payload_json TEXT,updated_at TEXT,PRIMARY KEY(end,origin,kind))')


def ga_record(day, origin=cloud.ORIGIN):
    return {'date': day.isoformat(), 'origin': origin, 'limited': [],
            'totals': [[[day.strftime('%Y%m%d')],[3,2,2]]], 'pages': [], 'sources': [], 'entry': [], 'events': []}


def search_record(day, origin=cloud.ORIGIN):
    return {'date': day.isoformat(), 'origin': origin, 'limited': False, 'rows': {'/': [5,1]}}


class CloudImprovementTests(TestCase):
    def setUp(self):
        self.store = DailyStore()
        self.addCleanup(self.store.db.close)
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.history = Path(self.tmp.name) / 'local'
        patcher = patch.object(knowledge, 'HISTORY', self.history)
        patcher.start()
        self.addCleanup(patcher.stop)

    def insert(self, day, scope, record):
        self.store.db.execute('INSERT INTO daily_aggregates VALUES(?,?,?,?,?)', (day.isoformat(), cloud.ORIGIN, scope, json.dumps(record), '2026-12-21T00:00:00+00:00'))

    def source_fixture(self):
        note_text='先に必要な成果物を明確にしてから作業を見直すと、業務の確認が進みます。'
        video_text='担当者が確認する条件を決めてから、業務を進める仕組みを試しています。'
        published=NOW.replace(hour=7).isoformat()
        confirmed=NOW.replace(hour=13).isoformat()
        note={'key':'note:/owner/n/n123','medium':'note','title':'成果物を確認する','url':'https://note.com/owner/n/n123',
              'publishedAt':published,'status':'confirmed','sourceKind':'公開note','text':note_text,
              'textHash':sha256(note_text.encode()).hexdigest(),'confirmed_at':NOW.isoformat()}
        video={'key':'youtube:12345678901','medium':'youtube','title':'仕事の条件を揃える','url':'https://www.youtube.com/watch?v=12345678901',
               'publishedAt':published,'status':'confirmed','sourceKind':'公開動画','text':video_text,
               'textHash':sha256(video_text.encode()).hexdigest(),'confirmed_at':confirmed}
        fresh={'observed_at':NOW.isoformat(),'window_days':30,'status':'partial',
               'media':{'youtube':{'status':'partial','feed_count':1,'selected_count':1,'confirmed_count':0,'missing_count':1,'excluded_count':0},
                        'note':{'status':'complete','feed_count':1,'selected_count':1,'confirmed_count':1,'missing_count':0,'excluded_count':0}},
               'sources':[note],'missing':[{**{field:video[field] for field in ('key','medium','title','url','publishedAt')},
                                            'reason':'文字起こし未確認'}]}
        prior={'origin':cloud.ORIGIN,'date':NOW.date().isoformat(),'observed_at':confirmed,'status':'complete','sources':[video]}
        return fresh,prior,note,video

    def editorial_fixture(self, source, *, status='ready', observed_at=None):
        evidence={**{field:source[field] for field in ('key','medium','title','url','publishedAt','textHash')},
                  'quote':source['text']}
        proposal={'decision':'existing_article','recommendation_id':'r1','path':'/articles/example/',
                  'gap':'既存の説明に完成条件を確認する具体的な手順が不足しています。',
                  'proposal':'業務を始める前に必要な成果物と完成条件を確認します。',
                  'heading':'完成条件を決める','question':'','faq_id':'','faq_reason':'既存記事の説明へ追記します。',
                  'reason':'原典の説明を具体化する。','evidence':[{'key':evidence['key'],'quote':evidence['quote']}]}
        return {'status':status,'source_status':'partial','observed_at':(observed_at or NOW).isoformat(),
                'input_version':'a'*64,'reviewed_by':['codex','claude'],'proposal':proposal,'evidence':[evidence],
                'review':{'passed':True,'reason':'原典を照合した。','checks':dict.fromkeys(daily_editorial.CHECKS,True)}}

    def put_publication(self, kind, day, value):
        suffix='cloud-sources.json' if kind=='publication-sources' else 'status.json'
        key=f'search-cycle/{day.isoformat()}/editorial/{suffix}'
        self.store.db.execute('INSERT OR REPLACE INTO monitor_snapshots VALUES(?,?,?,?)',
                              (kind,key,json.dumps(value),NOW.isoformat()))

    def test_publication_evidence_merges_only_verified_video_and_ready_queue(self):
        fresh,prior,note,video=self.source_fixture()
        self.put_publication('publication-sources',NOW.date(),prior)
        self.put_publication('publication-editorial',NOW.date(),self.editorial_fixture(video))
        old=NOW-timedelta(days=1)
        self.put_publication('publication-editorial',old.date(),
                             {'status':'pending','observed_at':old.isoformat(),'detail':'取得待ち'})
        with patch.object(cloud,'collect_latest',return_value=fresh):
            result=cloud.publication_evidence(self.store,DB,NOW)
        self.assertEqual(result['status'],'complete')
        self.assertEqual({row['key'] for row in result['sources']},{note['key'],video['key']})
        self.assertEqual(result['missing'],[])
        self.assertEqual(result['video_history_status'],'complete')
        self.assertEqual(result['editorial_queue_status'],'complete')
        self.assertEqual(result['editorial_queue'][0]['source_confirmation'],'confirmed')
        self.assertEqual(result['editorial_queue'][1]['status'],'pending')
        self.assertEqual(len(result['editorial_candidates']),1)
        self.assertEqual(result['editorial_candidates'][0]['evidence'][0]['key'],video['key'])

    def test_publication_queue_rechecks_changed_missing_or_unmatched_source(self):
        fresh,_,note,video=self.source_fixture()
        observed=NOW-timedelta(hours=1)
        for source,reason in ((video,'今回の公開原典'),({**note,'textHash':'different'},'原典の版')):
            value=self.editorial_fixture(source,observed_at=observed)
            self.put_publication('publication-editorial',NOW.date(),value)
            with patch.object(cloud,'collect_latest',return_value=fresh):
                result=cloud.publication_evidence(self.store,DB,NOW)
            self.assertEqual(result['status'],'partial')
            self.assertEqual(result['editorial_candidates'],[])
            self.assertEqual(result['editorial_queue'][0]['source_confirmation'],'pending')
            self.assertIn(reason,result['editorial_queue'][0]['missing_sources'][0]['reason'])
        value=self.editorial_fixture(note)
        value['evidence'][0]['quote']='原典本文に存在しない架空の説明を追記します。'
        value['proposal']['evidence'][0]['quote']=value['evidence'][0]['quote']
        self.put_publication('publication-editorial',NOW.date(),value)
        with patch.object(cloud,'collect_latest',return_value=fresh):
            result=cloud.publication_evidence(self.store,DB,NOW)
        self.assertIn('原文抜粋',result['editorial_queue'][0]['missing_sources'][0]['reason'])
        self.assertEqual(result['editorial_candidates'],[])
        self.assertEqual(result['missing'],fresh['missing'])

    def test_publication_queue_retains_published_and_invalid_records_without_reusing_candidate(self):
        fresh,_,note,_=self.source_fixture()
        old=NOW-timedelta(days=1)
        original=self.editorial_fixture(note)
        published={**original,'status':'published','verified_at':NOW.isoformat(),'published_path':'/articles/example/'}
        self.put_publication('publication-editorial',NOW.date(),published)
        self.put_publication('publication-editorial',old.date(),{'status':'failed','observed_at':old.isoformat()})
        older=old-timedelta(days=1)
        self.put_publication('publication-editorial',older.date(),{'status':'ready','observed_at':older.isoformat()})
        with patch.object(cloud,'collect_latest',return_value=fresh):
            result=cloud.publication_evidence(self.store,DB,NOW)
        self.assertEqual([row['status'] for row in result['editorial_queue']],['published','failed','invalid'])
        self.assertEqual(result['editorial_queue_status'],'partial')
        self.assertEqual(result['editorial_candidates'],[])
        self.assertNotIn('proposal',result['editorial_queue'][0])

    def test_publication_collection_or_history_failure_does_not_remove_other_evidence(self):
        fresh,prior,_,_=self.source_fixture()
        with patch.object(cloud,'collect_latest',return_value=fresh),patch.object(cloud,'query',side_effect=OSError('D1')):
            result=cloud.publication_evidence(self.store,DB,NOW)
        self.assertEqual(result['sources'],fresh['sources'])
        self.assertEqual(result['missing'],fresh['missing'])
        self.assertEqual((result['video_history_status'],result['editorial_queue_status']),('unavailable','unavailable'))
        self.put_publication('publication-sources',NOW.date(),prior)
        with patch.object(cloud,'collect_latest',side_effect=OSError('公開フィード')):
            result=cloud.publication_evidence(self.store,DB,NOW)
        self.assertEqual(result['status'],'unavailable')
        self.assertEqual(result['sources'],[])
        self.assertEqual(result['editorial_queue_status'],'complete')
        with patch.object(cloud,'collect_latest',return_value={}):
            self.assertEqual(cloud.publication_evidence(self.store,DB,NOW)['status'],'unavailable')

    def test_invalid_old_publication_history_does_not_block_other_verified_video(self):
        fresh,prior,_,video=self.source_fixture()
        old=NOW-timedelta(days=1)
        self.put_publication('publication-sources',NOW.date(),{**prior,'origin':'https://another.invalid'})
        earlier={**prior,'date':old.date().isoformat(),'observed_at':old.isoformat(),
                 'sources':[{**video,'confirmed_at':old.isoformat(),'publishedAt':old.replace(hour=10).isoformat()}]}
        # 取得した公開日時が変わるので古い動画の本文を流用せず、理由を保持する。
        self.put_publication('publication-sources',old.date(),earlier)
        with patch.object(cloud,'collect_latest',return_value=fresh):
            result=cloud.publication_evidence(self.store,DB,NOW)
        self.assertEqual(result['video_history_status'],'partial')
        self.assertEqual(result['missing'],fresh['missing'])
        self.assertEqual(result['status'],'partial')

    def test_cloud_audience_review_is_deduplicated_and_respects_comparison_start(self):
        later = DAY + timedelta(days=1)
        self.insert(DAY, 'ga4', ga_record(DAY))
        self.insert(later, 'ga4', ga_record(later))
        cloud.restore_daily(self.store, DB, self.history, DAY, later)
        policy = self.history.parent / 'monitoring/catalog.json'
        policy.parent.mkdir()
        policy.write_text(json.dumps({'ga4_comparison_policy': {'origin':cloud.ORIGIN,'from':later.isoformat()}}))
        cloud.publish_audience_reviews(self.store, DB, self.history, NOW, later, later)
        cloud.publish_audience_reviews(self.store, DB, self.history, NOW, later, later)
        rows = self.store.db.execute("SELECT record_key,payload_json FROM monitor_snapshots WHERE kind='admin_review_event'").fetchall()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0][0],'audience:'+later.isoformat())
        self.assertEqual(json.loads(rows[0][1])['detail']['revision'],'1')

    def test_restore_validate_and_upload(self):
        self.insert(DAY, 'ga4', ga_record(DAY))
        cloud.restore_daily(self.store, DB, self.history, DAY, DAY)
        self.assertTrue(cloud.valid_daily(self.history, DAY, 'ga4'))
        self.assertFalse(cloud.valid_daily(self.history, DAY, 'overall'))
        cloud.upload_daily(self.store, DB, self.history, DAY, 'ga4')
        path = self.history / 'daily' / DAY.isoformat() / 'ga4.json'
        path.write_text(json.dumps(dict(ga_record(DAY), totals=[])))
        self.assertFalse(cloud.valid_daily(self.history, DAY, 'ga4'))
        with self.assertRaises(ValueError):
            cloud.upload_daily(self.store, DB, self.history, DAY, 'ga4')
        self.insert(DAY, 'overall', search_record(DAY, 'https://another.invalid'))
        with self.assertRaises(ValueError):
            cloud.restore_daily(self.store, DB, self.history, DAY, DAY)

    def test_restore_preserves_existing_valid_aggregate(self):
        self.insert(DAY, 'ga4', ga_record(DAY))
        path = self.history / 'daily' / DAY.isoformat() / 'ga4.json'
        path.parent.mkdir(parents=True)
        existing = dict(ga_record(DAY), totals=[[[DAY.strftime('%Y%m%d')],[99,50,20]]])
        path.write_text(json.dumps(existing))
        cloud.restore_daily(self.store, DB, self.history, DAY, DAY)
        self.assertEqual(json.loads(path.read_text()), existing)

    def test_backfill_uses_recent_and_old_missing(self):
        start = date(2026, 12, 19)
        self.assertEqual(cloud.collection_dates(self.history, DAY, 'ga4', start), [DAY, start])
        self.assertEqual(cloud.collection_dates(self.history, DAY, 'overall', start), [DAY, start])
        self.assertEqual(cloud.collection_dates(self.history, start, 'overall', DAY), [])
        self.assertEqual(len(cloud.collection_dates(self.history, date(2027,1,1), 'ga4', start)), 3)

    def test_backfill_reaches_older_gap_without_fetching_saved_days(self):
        start = date(2026, 12, 19)
        end = date(2027, 1, 12)
        known = set()
        for offset in range((end - start).days + 1):
            day = start + timedelta(days=offset)
            if offset not in (2, 3, 18):
                self.insert(day, 'overall', search_record(day))
                if day < end - timedelta(days=13):
                    known.add(day)
        cloud.restore_daily(self.store, DB, self.history, end - timedelta(days=13), end)
        available = cloud.older_history(self.store, DB, 'overall', start, end)
        self.assertEqual(available, known)
        recent_gap = start + timedelta(days=18)
        older_gap = start + timedelta(days=3)
        oldest_gap = start + timedelta(days=2)
        for cursor, expected in ((None, recent_gap), (recent_gap, older_gap),
                                 (older_gap, oldest_gap), (oldest_gap, recent_gap)):
            self.assertEqual(cloud.collection_dates(self.history, end, 'overall', start,
                             older_available=available, cursor=cursor), [end, expected])
        cloud.remember_backfill(self.store, DB, 'overall', older_gap, NOW)
        self.assertEqual(cloud.previous_backfill(self.store, DB, 'overall'), older_gap)

    def test_confirmed_collection_independent_and_preserves_existing(self):
        self.insert(DAY, 'ga4', ga_record(DAY))
        # 12/25ならGSCも既存サイトの計測開始日より後。
        now = NOW.replace(day=25)
        cfg = dict(CONFIG, measurement_started_on='2026-12-19')
        def ga(*_args):
            raise HTTPError('https://fixture', 403, 'failure', {}, None)
        with patch.object(cloud, 'ga_daily', side_effect=ga), patch.object(cloud, 'search_report', return_value=SearchReport({'/': (1,1)}, False)):
            ge, se, calls = cloud.collect_confirmed(self.store, DB, self.history, cfg, now, None, CATALOG)
        self.assertTrue(any(k.startswith('ga4:') and v=='unavailable' for k,v in calls.items()))
        self.assertTrue(any(k.startswith('overall:') and v=='ok' for k,v in calls.items()))
        self.assertEqual(json.loads((self.history / 'daily' / DAY.isoformat() / 'ga4.json').read_text()), ga_record(DAY))
        self.assertTrue(cloud.valid_daily(self.history, se, 'overall'))
        def archive(day, origin, data):
            path = self.history / 'daily' / day.isoformat() / 'ga4.json';path.parent.mkdir(parents=True, exist_ok=True);path.write_text(json.dumps(ga_record(day)))
        with patch.object(cloud, 'ga_daily', return_value={'timezones': {'Asia/Tokyo'}}), patch.object(cloud, 'archive_ga', side_effect=archive), patch.object(cloud, 'search_report', return_value=SearchReport({'/': (2,1)}, False)):
            _, _, calls = cloud.collect_confirmed(self.store, DB, self.history, cfg, now, None, CATALOG)
        self.assertEqual(calls['ga4:'+ge.isoformat()], 'ok')
        with patch.object(cloud, 'ga_daily', return_value={'timezones': {'UTC'}}), patch.object(cloud, 'search_report', side_effect=ValueError):
            _, _, calls = cloud.collect_confirmed(self.store, DB, self.history, cfg, now, None, CATALOG)
        self.assertEqual(calls['ga4:'+ge.isoformat()], 'unavailable')
        self.assertTrue(cloud.valid_daily(self.history, ge, 'ga4'))

    def test_packet_reads_round_keys_as_dates(self):
        analysis = {'scopes': {'overall': {'end': DAY.isoformat(), 'missing': [], 'previous_missing': []}},
                    'opportunities': [{'scope': 'overall', 'path': '/services/training/', 'views': 200, 'clicks': 1, 'previous_views': 200, 'previous_clicks': 20}]}
        self.store.db.execute('INSERT INTO monitor_snapshots VALUES(?,?,?,?)',('improvements','improvements/2026-12-20-07/status.json',json.dumps({'status':'updated','path':'/services/training/'}),'fixture'))
        self.assertEqual(cloud.packet(self.store, DB, NOW, analysis, {}, 'fixture')['status'], 'observation')

    def test_cloud_packet_contains_observed_form_journey_and_shared_recommendation(self):
        current = {'form_clicks': 3, 'form_referrals': {'/services/': 3}, 'form_via_contact': {'/services/': 2},
                   'form_via_contact_clicks': 2, 'form_referral_days': 7, 'form_referral_full_days': 7,
                   'events': {'/services/ / contact_guide_click': 8}}
        analysis = {'scopes': {'ga4': {'end': DAY.isoformat(), 'missing': [], 'previous_missing': [], 'current': current, 'previous': {}}}, 'opportunities': []}
        journey = cloud.packet(self.store, DB, NOW, analysis, {}, 'fixture')['form_journey']
        self.assertEqual(journey['current']['form_referrals'], {'/services/': 3})
        self.assertEqual(journey['current']['guide_clicks'], {'/services/': 8})
        self.assertIsNone(journey['previous']['form_clicks'])
        self.assertEqual(journey['recommendation']['id'], 'form-journey-review')

    def test_packet_uses_existing_eligibility_and_no_raw_search_terms(self):
        analysis = {'scopes': {'overall': {'end': DAY.isoformat(), 'missing': [], 'previous_missing': []}},
                    'opportunities': [{'scope': 'overall', 'path': '/services/training/', 'views': 200, 'clicks': 1, 'previous_views': 200, 'previous_clicks': 20}]}
        self.assertEqual(cloud.packet(self.store, DB, NOW, analysis, {}, 'fixture')['status'], 'candidates')
        self.store.db.execute('INSERT INTO monitor_snapshots VALUES(?,?,?,?)',('improvements','improvements/2026-12-20/status.json',json.dumps({'status':'updated','path':'/services/training/'}),'fixture'))
        self.assertEqual(cloud.packet(self.store, DB, NOW, analysis, {}, 'fixture')['status'], 'observation')

    def test_admin_observations_are_dated_filtered_and_optional(self):
        self.assertEqual(cloud.admin_observations(self.store, DB, NOW)['status'], 'unavailable')
        source = {'origin': cloud.ORIGIN, 'end': DAY.isoformat(),
                  'recommendations': [{'id': 'monitor-failure', 'why': '非公開の詳細'},
                                      {'id': 'search-availability'}, {'id': 'unknown'}],
                   'owner_interviews': [{'status':'pending', 'questions': ['非公開の質問']}],
                  'aio': {'visibility':{'index':{'date':DAY.isoformat(),'indexed_count':32,'judged_count':33,'total':34,'status':'warning'}},
                          'cycle': {'date': DAY.isoformat(), 'runs':[{'date':DAY.isoformat(),'slot':19,'active':False,'providers':[{'role':'primary','observed':0,'planned':9}]}],
                                    'competitor_review_queue':[{'url':'非公開の出典'}]}},
                  'history':{'monitoring':{'latest':{'checked_at':NOW.isoformat(),'checks':[{'status':'fail','detail':'非公開の詳細'}]}}},
                  'system':{'days':{'ga4':6}}, 'cloudflare':{'pending_count':1}}
        self.store.db.execute('INSERT INTO analyses VALUES(?,?,?,?,?)',
                              (DAY.isoformat(), cloud.ORIGIN, 'insights', json.dumps(source), NOW.isoformat()))
        result = cloud.admin_observations(self.store, DB, NOW)
        self.assertEqual(result['status'], 'current')
        self.assertEqual(result['actions'], ['監視失敗を確認', '検索登録の状態を確認'])
        self.assertEqual(result['owner_confirmation_pending'], 1)
        self.assertEqual(result['index']['indexed_count'], 32)
        self.assertEqual(result['monitor']['failed'], 1)
        self.assertEqual(result['measurement_days']['ga4'], 6)
        self.assertEqual(result['primary_observations']['incomplete_providers'], 1)
        self.assertFalse(result['primary_observations']['active'])
        self.assertIsNone(result['competitor_pending'])
        self.assertEqual(result['competitor_prioritized'], 1)
        source['aio']['cycle'].update(competitor_pending_total=25, competitor_reviewed_total=8)
        self.store.db.execute('UPDATE analyses SET payload_json=?', (json.dumps(source),))
        updated = cloud.admin_observations(self.store, DB, NOW)
        self.assertEqual(updated['competitor_pending'], 25)
        self.assertEqual(updated['competitor_reviewed_sources'], 8)
        self.assertEqual(result['official_pending'], 1)
        self.assertNotIn('非公開', json.dumps(result, ensure_ascii=False))
        self.assertEqual(cloud.admin_observations(self.store, DB, NOW + timedelta(days=1))['status'], 'prior')
        self.assertEqual(cloud.admin_observations(self.store, DB, NOW - timedelta(days=1))['status'], 'unavailable')
        source['origin'] = 'https://another.invalid'
        self.store.db.execute('UPDATE analyses SET payload_json=?', (json.dumps(source),))
        self.assertEqual(cloud.admin_observations(self.store, DB, NOW)['status'], 'unavailable')

    def test_priority_search_only_reports_named_queries_and_confirmed_dates(self):
        request = []
        def fetch(url, body):
            request.append((url, body))
            return {'rows': [{'keys': [DAY.isoformat(), '明石ai業務効率化'], 'impressions': 5, 'clicks': 1, 'position': 1.2},
                             {'keys': [DAY.isoformat(), '兵庫 AI 業務効率化'], 'impressions': 4, 'clicks': 0, 'position': 3},
                             {'keys': [DAY.isoformat(), '明石 AI'], 'impressions': 2, 'clicks': 0, 'position': 9},
                             {'keys': [DAY.isoformat(), '兵庫 AI 自動化'], 'impressions': 3, 'clicks': 1, 'position': 6},
                             {'keys': [DAY.isoformat(), '明石 AI 自動化'], 'impressions': 4, 'clicks': 0, 'position': 7}]}
        report = cloud.priority_search(fetch, 'sc-domain:senpai-lab.com', DAY)
        self.assertEqual(report['status'], 'ok')
        self.assertEqual(report['metric'], 'average_position')
        self.assertEqual(report['aggregation'], 'page-filtered')
        self.assertEqual(report['search_scope'], 'overall-includes-generative-ai')
        self.assertEqual({row['id']: row['average_position'] for row in report['rows']}, {'S135': 1.2, 'S203': 3, 'S137': 9, 'S208': 6, 'S209': 7})
        self.assertEqual({row['id'] for row in report['rows'] if row['primary_goal']}, {'S135','S203'})
        self.assertEqual({row['id'] for row in report['secondary_targets']}, set(cloud.ranking_goals()['evaluationWeb']))
        self.assertEqual(request[0][1]['dataState'], 'final')
        self.assertEqual(request[0][1]['dimensions'], ['date', 'query'])
        self.assertEqual(request[0][1]['startDate'], '2026-12-14')
        self.assertEqual(cloud.priority_search(lambda *_: {}, 'sc-domain:senpai-lab.com', DAY)['status'], 'no_rows')
        invalid = {'keys': [DAY.isoformat(), '無関係な検索語'], 'impressions': 3, 'clicks': 1, 'position': 1}
        for rows in ([invalid], [{'keys': [DAY.isoformat(), '明石 AI 業務効率化'], 'impressions': 0, 'clicks': 0, 'position': 1}],
                     [invalid] * 1000, 'invalid'):
            with self.subTest(rows_type=type(rows)):
                result = cloud.priority_search(lambda *_: {'rows': rows}, 'sc-domain:senpai-lab.com', DAY)
                self.assertEqual((result['status'], result['rows']), ('unavailable', []))
        actual = {'keys': [DAY.isoformat(), '明石 AI 業務効率化'], 'impressions': 3, 'clicks': 1, 'position': 1}
        duplicate = cloud.priority_search(lambda *_: {'rows': [actual, actual]}, 'sc-domain:senpai-lab.com', DAY)
        self.assertEqual(duplicate['status'], 'unavailable')

    def test_rank_observations_keeps_confirmed_sources_and_staleness(self):
        clean = {'session':'fresh-browser-context','account':'signed-out','query_confirmed':True,
                 'initial_cookie_count':0,'cache_disabled':True,'language_requested':'ja','region_requested':'jp',
                 'personalization':'disabled-requested','scope':'observed-results-only'}
        source = {'origin': cloud.ORIGIN, 'aio': {'cycle': {'date': DAY.isoformat(),
            'runs': [{'date': DAY.isoformat(), 'slot': 19, 'status': 'partial', 'finished_at': NOW.isoformat()}],
            'latest': [
                {'id': 'S135', 'query': '明石 AI 業務効率化', 'kind': 'web', 'provider': 'google', 'date': DAY.isoformat(), 'position': 3,
                 'history': [{'date': DAY.isoformat(), 'position': 3}], 'leading': ['private irrelevant'], 'search_context':clean},
                {'id': 'S203', 'query': '兵庫 AI 業務効率化', 'kind': 'web', 'provider': 'web', 'date': DAY.isoformat(), 'position': 1},
                {'id': 'Q265', 'query': cloud.questions()['Q265']['質問'], 'kind': 'ai', 'provider': 'google-ai-mode',
                 'date': (DAY - timedelta(days=1)).isoformat(), 'candidate_position': None, 'quality': {'recommendation': False, 'citation': False, 'coverage': 'complete', 'observation_id': 'q-fixture'}},
                {'id': 'S135', 'query': '別の検索語', 'kind': 'web', 'provider': 'google', 'date': DAY.isoformat(), 'position': 1},
                {'id': 'S137', 'query': '明石 AI', 'kind': 'web', 'provider': 'google', 'date': DAY.isoformat(), 'position': 4, 'search_context':clean},
                {'id': 'S208', 'query': '兵庫 AI 自動化', 'kind': 'web', 'provider': 'google', 'date': DAY.isoformat(), 'position': 7, 'search_context':clean},
                {'id': 'S203', 'query': '兵庫 AI 業務効率化', 'kind': 'web', 'provider': 'google', 'date': DAY.isoformat(), 'position': 1, 'search_context':{'account':'signed-in'}},
            ]}}}
        self.assertEqual(cloud.rank_observations(self.store, DB, DAY)['status'], 'unavailable')
        self.store.db.execute('INSERT INTO analyses VALUES(?,?,?,?,?)', (DAY.isoformat(), cloud.ORIGIN, 'insights', json.dumps(source), NOW.isoformat()))
        report = cloud.rank_observations(self.store, DB, DAY)
        self.assertEqual((report['status'], len(report['google']), len(report['ai'])), ('current', 3, 1))
        self.assertEqual({row['id']: row['primary_goal'] for row in report['google']}, {'S135': True, 'S137': False, 'S208': False})
        self.assertEqual(report['google'][0]['position'], 3)
        self.assertEqual(report['google'][0]['position_kind'], 'retrieved-link-order')
        self.assertEqual(report['google'][0]['search_context']['account'], 'signed-out')
        self.assertEqual(report['google'][0]['search_context']['scope'], 'observed-results-only')
        self.assertFalse(report['ai'][0]['quality']['citation'])
        self.assertEqual(report['ai'][0]['quality']['coverage'], 'complete')
        self.assertEqual(report['google'][0]['observation_status'], 'current')
        self.assertEqual(report['ai'][0]['observation_status'], 'prior')
        self.assertNotIn('leading', report['google'][0])
        self.assertIsNone(report['ai'][0]['candidate_position'])
        self.assertEqual(report['runs'][0]['status'], 'partial')
        self.assertEqual(cloud.rank_observations(self.store, DB, DAY + timedelta(days=1))['status'], 'prior')
        self.assertEqual(cloud.rank_observations(self.store, DB, DAY - timedelta(days=1))['status'], 'unavailable')
        cycle = source['aio']['cycle']
        cycle['google_search_city'] = '東京'
        tokyo = {**clean, 'city_requested': '東京', 'location_method': 'simulated-device', 'location_text': '東京都新宿区 - デバイスに基づく'}
        cycle['latest'][0]['search_context'] = tokyo
        cycle['latest'][0]['history'].append({'date': DAY.isoformat(), 'position': 3, 'search_context': tokyo})
        self.store.db.execute('UPDATE analyses SET payload_json=?', (json.dumps(source),))
        tokyo_report = cloud.rank_observations(self.store, DB, DAY)
        self.assertEqual(tokyo_report['google_search_city'], '東京')
        self.assertEqual([row['id'] for row in tokyo_report['google']], ['S135'])
        self.assertEqual(len(tokyo_report['google'][0]['history']), 1)
        local = {**clean, 'city_requested': None, 'location_method': 'no-override', 'location_text': '明石市、兵庫県 - IP アドレスに基づく'}
        cycle['google_location_conditions'] = ['no-override','simulated-device']
        local_row = {**cycle['latest'][0], 'provider': 'google-local', 'search_context': local,
                     'history': [{'date': DAY.isoformat(), 'position': 2, 'search_context': local},
                                 {'date': DAY.isoformat(), 'position': 1, 'search_context': {**local,'location_text':'東京都新宿区 - IP アドレスに基づく'}}]}
        cycle['latest'].append(local_row)
        self.store.db.execute('UPDATE analyses SET payload_json=?', (json.dumps(source),))
        both = cloud.rank_observations(self.store, DB, DAY)
        self.assertEqual(both['google_location_conditions'], ['no-override','simulated-device'])
        self.assertEqual({(row['provider'],row['id']) for row in both['google']}, {('google','S135'),('google-local','S135')})
        self.assertTrue(next(row['local_hyogo_confirmed'] for row in both['google'] if row['provider']=='google-local'))
        local_report = next(row for row in both['google'] if row['provider']=='google-local')
        self.assertEqual([entry['local_hyogo_confirmed'] for entry in local_report['history']], [True,False])
        # 仕事用Chromeのシークレット画面で取得した記録も、2つの条件とも採用する。
        incognito = {'session':'work-chrome-incognito','session_isolated':True,'initial_cookie_count':None,'cache_disabled':None}
        local_row['search_context'] = {**local, **incognito}
        cycle['latest'][0]['search_context'] = {**tokyo, **incognito}
        self.store.db.execute('UPDATE analyses SET payload_json=?', (json.dumps(source),))
        self.assertEqual({row['provider'] for row in cloud.rank_observations(self.store, DB, DAY)['google']}, {'google','google-local'})
        cycle['latest'][0]['search_context'] = tokyo
        local_row['search_context'] = {**local,'location_text':'東京都新宿区 - IP アドレスに基づく'}
        self.store.db.execute('UPDATE analyses SET payload_json=?', (json.dumps(source),))
        outside = next(row for row in cloud.rank_observations(self.store, DB, DAY)['google'] if row['provider']=='google-local')
        self.assertFalse(outside['primary_goal'])
        self.assertFalse(outside['local_hyogo_confirmed'])
        local_row['search_context'] = tokyo
        self.store.db.execute('UPDATE analyses SET payload_json=?', (json.dumps(source),))
        self.assertEqual([row['provider'] for row in cloud.rank_observations(self.store, DB, DAY)['google']], ['google'])

        self.store.db.execute('UPDATE analyses SET payload_json=?', ('{}',))
        self.assertEqual(cloud.rank_observations(self.store, DB, DAY)['status'], 'unavailable')

    def test_brand_service_observation_current_basis_only(self):
        brand = {'date': DAY.isoformat(), 'status': 'reviewed', 'observed': 1,
                 'basis_version': cloud.brand_service_review.basis_version(cloud.ROOT),
                 'rows': [{'provider':'google-ai-mode','status':'incorrect','checks':[]}]}
        source = {'origin': cloud.ORIGIN, 'aio':{'cycle':{'date':DAY.isoformat(),'runs':[],
                  'latest':[{'id':'Q101','query':cloud.questions()['Q101']['質問'],'provider':'google-ai-mode',
                             'date':DAY.isoformat(),'kind':'ai','quality':{'coverage':'complete'}}],
                  'brand_service_review':brand}}}
        self.store.db.execute('INSERT INTO analyses VALUES(?,?,?,?,?)',(DAY.isoformat(), cloud.ORIGIN,'insights',json.dumps(source),NOW.isoformat()))
        report = cloud.rank_observations(self.store, DB, DAY)
        self.assertEqual(report['ai'][0]['id'], 'Q101')
        self.assertEqual(report['brand_service']['rows'][0]['status'], 'incorrect')
        brand['basis_version'] = 'outdated'
        self.store.db.execute('UPDATE analyses SET payload_json=?',(json.dumps(source),))
        report = cloud.rank_observations(self.store, DB, DAY)
        self.assertEqual(report['brand_service']['status'], 'unavailable')
        self.assertEqual(report['brand_service']['rows'], [])

    def test_notification_is_self_only_idempotent_and_holds_uncertain(self):
        creds = {'type':'authorized_user','scopes': list(cloud.MAIL_SCOPES)}
        evidence = {'date': DAY.isoformat(), 'checked_at': NOW.isoformat()}
        body = []
        def deliver(url, headers, data):
            self.assertTrue(url.startswith('https://gmail.googleapis.com/'))
            body.append(json.loads(data)['raw'])
            return {'id':'fixture-email'}
        with patch.object(cloud, 'google_gmail_headers', return_value={'Authorization':'dummy'}):
            self.assertEqual(cloud.send_packet(self.store,DB,evidence,creds,deliver),'sent')
            self.assertEqual(cloud.send_packet(self.store,DB,evidence,creds,deliver),'sent')
        from base64 import urlsafe_b64decode
        self.assertIn(f'To: {cloud.OWNER}', urlsafe_b64decode(body[0]).decode())
        self.assertEqual(len(body),1)
        other = dict(evidence,date='2026-12-22')
        with self.assertRaises(ValueError):
            cloud.send_packet(self.store,DB,other,{'type':'authorized_user','scopes':[]},deliver)
        with patch.object(cloud,'google_gmail_headers',return_value={}):
            with self.assertRaises(ValueError):
                cloud.send_packet(self.store,DB,other,creds,lambda *args:{})
            self.assertEqual(cloud.send_packet(self.store,DB,other,creds,deliver),'pending')

    def test_notification_same_day_new_version_and_unknown_delivery(self):
        creds = {'type':'authorized_user','scopes':list(cloud.MAIL_SCOPES)}
        evidence = {'date': DAY.isoformat(), 'checked_at': NOW.isoformat(), 'coverage': {'ga4': {'missing':1}}}
        same = dict(evidence, checked_at=(NOW + timedelta(minutes=1)).isoformat())
        changed = dict(same, coverage={'ga4': {'missing':0}})
        body = []
        def deliver(url, headers, data):
            body.append(json.loads(data)['raw'])
            return {'id': str(len(body))}
        with patch.object(cloud, 'google_gmail_headers', return_value={}):
            self.assertEqual(cloud.send_packet(self.store, DB, evidence, creds, deliver), 'sent')
            self.assertEqual(cloud.send_packet(self.store, DB, same, creds, deliver), 'sent')
            self.assertEqual(cloud.send_packet(self.store, DB, changed, creds, deliver), 'sent')
            self.assertEqual(cloud.send_packet(self.store, DB, changed, creds, deliver), 'sent')
            self.assertEqual(len(body), 2)
            self.assertNotEqual(cloud.packet_version(evidence), cloud.packet_version(changed))
            self.assertNotEqual(cloud.packet_version(dict(evidence, monitor={'checked_at':NOW.isoformat()})),
                                cloud.packet_version(dict(evidence, monitor={'checked_at':same['checked_at']})))
            next_version = dict(changed, coverage={'ga4': {'missing':2}})
            with self.assertRaises(ValueError):
                cloud.send_packet(self.store, DB, next_version, creds, lambda *args: {})
            self.assertEqual(cloud.send_packet(self.store, DB, dict(next_version, coverage={}), creds, deliver), 'pending')
            self.assertEqual(len(body), 2)

    def test_run_and_main(self):
        from hourly_remote import SCOPES
        creds = MagicMock();creds.token = 'fixture'
        cls = MagicMock();cls.from_authorized_user_info.return_value = creds
        env = {'SENPAI_HOURLY_GOOGLE':json.dumps({'config': CONFIG,'credentials': {'type':'authorized_user','scopes': SCOPES}}), 'HISTORY_DATABASE_ID':DB,'SENPAI_IMPROVEMENT_MAIL':'{}'}
        with patch.dict(sys.modules, {'google.oauth2.credentials': SimpleNamespace(Credentials=cls),'google.auth.transport.requests':SimpleNamespace(Request=MagicMock())}), \
             patch.object(cloud, 'Cloudflare', return_value=self.store), patch.object(cloud, 'collect_confirmed', return_value=(DAY, DAY, {})), \
             patch.object(cloud, 'practice_snapshot', return_value=[]), patch.object(cloud, 'weekly_snapshot', return_value={'date': '2026-12-22', 'sources': []}), patch.object(cloud, 'analyze',return_value={'opportunities':[], 'scopes':{}}), patch.object(cloud, 'priority_search', return_value={'status':'no_rows'}), patch.object(cloud, 'publication_evidence', return_value={'status':'partial','sources':[]}), patch.object(cloud, 'send_packet',return_value='sent'):
            self.assertEqual(cloud.run(env),0)
            with patch.object(cloud, 'publish_audience_reviews', side_effect=ValueError('fixture')):
                self.assertEqual(cloud.run(env),0)
            packet_row = self.store.db.execute("SELECT payload_json FROM monitor_snapshots WHERE kind='cloud_improvement' AND record_key LIKE 'evidence:%'").fetchone()
            self.assertEqual(json.loads(packet_row[0])['audience_review_state'],'unavailable')
            self.assertEqual(json.loads(packet_row[0])['publication_sources']['status'],'partial')
            bad = dict(env, SENPAI_HOURLY_GOOGLE=json.dumps({'config': CONFIG,'credentials': {'type':'authorized_user','scopes': []}}))
            with self.assertRaises(ValueError):cloud.run(bad)
        with patch.object(cloud,'run',return_value=0):self.assertEqual(cloud.main(),0)
        with patch.object(cloud,'run',side_effect=ValueError):self.assertEqual(cloud.main(),1)

    def test_indexnow_only_does_not_send_a_daily_packet(self):
        output = Path(self.tmp.name) / 'github_output'
        env = {'SENPAI_INDEXNOW_ONLY': 'true', 'HISTORY_DATABASE_ID': DB,
               'SENPAI_INDEXNOW_KEY': 'a' * 32, 'GITHUB_OUTPUT': str(output)}
        with patch.object(cloud, 'Cloudflare', return_value=self.store), \
             patch.object(cloud, 'notify_indexnow', return_value={'status': 'received', 'count': 34}), \
             patch.object(cloud, 'send_packet') as send:
            self.assertEqual(cloud.run(env), 0)
            send.assert_not_called()
            self.assertEqual(json.loads(output.read_text().split('=', 1)[1]), {'status': 'received', 'count': 34})
        with patch.object(cloud, 'Cloudflare', return_value=self.store), \
             patch.object(cloud, 'notify_indexnow', return_value={'status': 'unavailable', 'count': 0}):
            self.assertEqual(cloud.run(env), 1)
