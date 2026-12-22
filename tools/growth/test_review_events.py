from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
from unittest import TestCase
from review_events import record_events, candidates

class ReviewEventTests(TestCase):
    def test_published_and_failed_improvement_results(self):
        rows = list(candidates({'improvements':[
            {'period_end':'2026-12-22','status':'updated','path':'/','after':{'description':'修正'}},
            {'period_end':'2026-12-21','status':'failed'}, {'period_end':'2026-12-20','status':'skipped'},
            {'period_end':'2026-12-19','status':'rejected'}]},'2026-12-22'))
        self.assertEqual([row['kind'] for row in rows], ['improvements']*3)
        self.assertEqual([row['key'] for row in rows],['2026-12-22','2026-12-21','2026-12-19'])

    def test_new_counts_and_times_are_not_new_confirmation_targets(self):
        item = {'id':'search-observation-recovery','automation':'semi','title':'検索観測の再確認',
                'why':'定点観測 2026-12-22 7時で4件未確認。','review_basis':['Google','Claude']}
        profile = {'recommendations':[item]}
        first = list(candidates(profile,'2026-12-22'))[0]
        item['why'] = '定点観測 2026-12-23 19時で3件未確認。'
        later = list(candidates(profile,'2026-12-23'))[0]
        self.assertEqual(first['revision'],later['revision'])
        item['review_basis'] = ['Google','Gemini']
        self.assertNotEqual(first['revision'],list(candidates(profile,'2026-12-23'))[0]['revision'])
        del item['review_basis']
        first = list(candidates(profile,'2026-12-23'))[0]
        item['why'] = '定点観測 2026-12-24 13時で1件未確認。'
        self.assertEqual(first['revision'],list(candidates(profile,'2026-12-24'))[0]['revision'])

    def test_different_problems_with_same_counts_are_new_confirmation_targets(self):
        item = {'id':'measurement-diagnosis','automation':'manual','title':'計測の確認','why':'1件の不備があります。',
                'evidence':['クリック先の定義']}
        data = {'recommendations':[item]}
        first = list(candidates(data,'2026-12-22'))[0]
        item['evidence'] = ['GA4の測定ID']
        self.assertNotEqual(first['revision'],list(candidates(data,'2026-12-22'))[0]['revision'])
        item.update(id='monitor-failure',evidence=['公開監視: HTTP 403（120ms）'])
        first = list(candidates(data,'2026-12-22'))[0]
        item['evidence'] = ['公開監視: HTTP 403（200ms）']
        self.assertEqual(first['revision'],list(candidates(data,'2026-12-22'))[0]['revision'])
        item['evidence'] = ['公開監視: HTTP 503（200ms）']
        self.assertNotEqual(first['revision'],list(candidates(data,'2026-12-22'))[0]['revision'])

    def test_only_measured_and_actionable_items(self):
        data = {'trend': {'days': ['2026-12-19','2026-12-20','2026-12-21','2026-12-22'],
                          'sessions': [None,0,3,False]},
                'recommendations': [
                    {'id':'auto','automation':'auto','title':'自動','why':'自動'},
                    {'id':'audience-region','automation':'manual','title':'地域','why':'確認'},
                    {'id':'monitor-failure','automation':'manual','title':'監視','why':'時刻','evidence':['失敗','ローカル監視記録 1']},
                    {'id':'search','automation':'semi','title':'検索','why':'根拠'}],
                'owner_interviews':[{'id':'owner-1','status':'pending','purpose':'本人確認'},{'id':'done','status':'done'}]}
        rows = list(candidates(data,'2026-12-22'))
        self.assertEqual([(row['kind'],row['key']) for row in rows],
                         [('audience','2026-12-21'),('audience','audience-region'),('system','monitor-failure'),('actions','search'),('actions','interview-owner-1')])
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            record_events(history,data,'2026-12-22')
            first_version = rows[2]['revision']
            data['recommendations'][2]['evidence'][-1] = 'ローカル監視記録 2'
            self.assertEqual(list(candidates(data,'2026-12-22'))[2]['revision'],first_version)
            data['recommendations'][3]['why'] = '新しい根拠'
            data['recommendations'].pop(1)
            record_events(history,data,'2026-12-23')
            with sqlite3.connect(history/'analytics-history.sqlite3') as db:
                stored = dict(db.execute("SELECT record_key,payload_json FROM monitor_snapshots WHERE kind='admin_review_event'"))
            self.assertEqual(len(stored),5)
            self.assertEqual(json.loads(stored['system:monitor-failure'])['detail']['revision'],first_version)
            self.assertNotEqual(json.loads(stored['actions:search'])['detail']['revision'],rows[3]['revision'])
            self.assertIn('audience:audience-region',stored)
            gone = json.loads(stored['audience:audience-region'])['detail']
            self.assertFalse(gone['active'])
            data['recommendations'].append({'id':'audience-region','automation':'manual','title':'地域','why':'確認'})
            record_events(history,data,'2026-12-24')
            with sqlite3.connect(history/'analytics-history.sqlite3') as db:
                again = json.loads(db.execute("SELECT payload_json FROM monitor_snapshots WHERE kind='admin_review_event' AND record_key='audience:audience-region'").fetchone()[0])['detail']
            self.assertTrue(again['active'])
            self.assertNotEqual(again['revision'],gone['revision'])
