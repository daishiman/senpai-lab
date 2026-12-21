import copy
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import brand_service_review as review


DAY = date(2026, 12, 21)
ORIGIN = 'https://senpai-lab.com'
ANSWER = 'SenpAI LabはAI業務改善、業務自動化、AI研修を提供します。'


class BrandReviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.history = self.root / 'history'
        config = self.root / 'site/src/data/site.json'
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({'brand':'SenpAI Lab','services':[]}))
        self.record = {'AI':'codex','質問ID':'Q101','質問':'SenpAI Labの支援内容は？',
                       '回答':ANSWER,'取得状態':'取得成功','検索状態':'確認済み','取得終了':'2026-12-21T13:00:00+09:00'}
        self.observation = review.record_for_review(self.record, ORIGIN)
        self.reference = {'pages':{path:{'text':ANSWER,'url':ORIGIN+path} for path in review.PATHS}, 'facts':{}}
        self.checks = [{'field':field,'status':'correct','answer_quote':ANSWER,'path':'/services/',
                        'public_status':'clear','public_quote':ANSWER,'reason':'根拠と一致','improvement':''}
                       for field in review.FIELDS]
        self.payload = {'results':[{'observation_id':self.observation['observation_id'],'checks':self.checks}]}

    def test_diagnosis_and_cache(self):
        self.checks[2].update(status='missing',answer_quote='',public_status='gap',public_quote='',improvement='提供範囲を明記')
        self.checks[3].update(status='incorrect',public_status='clear',improvement='出典を確認')
        calls = []
        def generator(*args):
            calls.append(args)
            return self.payload
        load = lambda *_: self.reference
        result = review.review_day(self.root,self.history,ORIGIN,DAY,[self.record,self.record],generator,load_reference=load)
        self.assertEqual(result['status'],'reviewed')
        self.assertEqual(result['observed'],1)
        self.assertEqual(review.review_day(self.root,self.history,ORIGIN,DAY,[self.record],generator,load_reference=load),result)
        self.assertEqual(len(calls),1)
        row = review.summary(self.history,DAY)['rows'][0]
        self.assertEqual(row['status'],'incorrect')
        self.assertEqual(row['checks'][2]['action'],'information')
        self.assertEqual(row['checks'][3]['action'],'source_check')
        raw = {'id':'Q101','query':'SenpAI Labの支援内容は？','quality':self.observation['quality'],'provider':'codex',
               'date':DAY.isoformat(),'answer':ANSWER,'official_urls':[],'target_hit':False}
        candidates = review.candidates(self.history,DAY,[raw])
        self.assertEqual({item['purpose'] for item in candidates},{'brand-description','brand-source-check'})
        self.assertEqual(len(review.candidates(self.history,DAY,[])), len(candidates))
        later = {**self.record,'取得終了':'2026-12-21T14:00:00+09:00'}
        self.assertEqual(review.review_day(self.root,self.history,ORIGIN,DAY,[later],lambda *a:None,load_reference=load),result)
        self.assertTrue(list(review.report_path(self.history,DAY).parent.glob('pending-*.json')))

    def test_invalid_results(self):
        self.assertTrue(review.valid_results(self.payload,[self.observation],self.reference))
        for result in (None,{},{'results':[]},{'results':[None]}, {'results':[{'observation_id':self.observation['observation_id'],'checks':[]}]}):
            self.assertFalse(review.valid_results(result,[self.observation],self.reference))
        for change in ({'field':'unknown'},{'field':'training'},{'status':'unknown'},{'answer_quote':'捏造'},
                       {'status':'correct','answer_quote':''},{'status':'missing'},{'status':'incorrect','answer_quote':''},
                       {'path':'/unknown/'},{'public_quote':'書かれていない'},{'public_status':'clear','public_quote':''},
                       {'public_status':'gap','improvement':''},{'reason':''},{'reason':False}):
            with self.subTest(change=change):
                payload=copy.deepcopy(self.payload); payload['results'][0]['checks'][0].update(change)
                self.assertFalse(review.valid_results(payload,[self.observation],self.reference))
        for check in (None,{}):
            payload=copy.deepcopy(self.payload); payload['results'][0]['checks'][0]=check
            self.assertFalse(review.valid_results(payload,[self.observation],self.reference))
        ref={'pages':{},'facts':{}}
        self.assertFalse(review.valid_results(self.payload,[self.observation],ref))
        payload=copy.deepcopy(self.payload)
        payload['results'][0]['checks'][4].update(answer_quote='')
        self.assertTrue(review.valid_results(payload,[self.observation],self.reference))

    def test_unobserved_pending_and_corrupt(self):
        for invalid in (None,{'質問ID':'Q106'},{**self.record,'検索状態':'未確認'}):
            self.assertIsNone(review.record_for_review(invalid,ORIGIN))
        self.assertEqual(review.review_day(self.root,self.history,ORIGIN,DAY,[],lambda *a:None)['status'],'unobserved')
        report=review.review_day(self.root,self.history,ORIGIN,DAY,[self.record],lambda *a:None,load_reference=lambda *_:{'pages':{}})
        self.assertEqual(report['status'],'pending')
        self.assertEqual(review.summary(self.history,DAY)['rows'],[])
        path=review.report_path(self.history,DAY)
        for content in ('{','[]'):
            path.write_text(content)
            self.assertEqual(review.read_report(self.history,DAY),{})

    def test_fetch_published_pages(self):
        def fetch(url):
            if url.endswith('/contact/'):
                raise OSError('network')
            if url.endswith('/about/approach/'):
                return b'bad','text/plain',[]
            return ANSWER.encode(),'text/html',[]
        with patch('public_checks.fetch',side_effect=fetch),patch('public_checks.Page',return_value=SimpleNamespace(main_text=[ANSWER])):
            ref = review.reference_data(self.root,ORIGIN)
        self.assertEqual(len(ref['pages']),len(review.PATHS)-2)
        self.assertEqual(ref['facts']['brand'],'SenpAI Lab')

    def test_status_missing_and_unconfirmed(self):
        self.checks[1].update(status='missing',answer_quote='')
        result=review.review_day(self.root,self.history,ORIGIN,DAY,[self.record],lambda *_:self.payload,load_reference=lambda *_:self.reference)
        self.assertEqual(review.summary(self.history,DAY)['rows'][0]['status'],'missing')
        result['rows'][0]['checks'][1]['status']='unconfirmed'
        review.write_json(review.report_path(self.history,DAY),result)
        self.assertEqual(review.summary(self.history,DAY)['rows'][0]['status'],'unconfirmed')
        result['rows'][0]['checks'][1]['status']='correct'
        review.write_json(review.report_path(self.history,DAY),result)
        self.assertEqual(review.summary(self.history,DAY)['rows'][0]['status'],'correct')


if __name__ == '__main__':
    unittest.main()
