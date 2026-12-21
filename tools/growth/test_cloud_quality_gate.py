import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import sys

import improve
import cloud_quality_gate as gate

BASE, HEAD, RULE = 'a'*40, 'b'*40, 'c'*40
PATH = '/services/workflows/'
QUOTE = 'AIによる業務の仕組み化では仕事の流れを聞いて進めます。'
HTML = f'<title>AIによる業務の仕組み化｜明石 | senpai-lab</title><meta name="description" content="概要"><main>{QUOTE}</main>'


class CloudQualityGateTests(unittest.TestCase):
    def setUp(self):
        self.rules = gate.editorial_feedback.load_rules(gate.ROOT, 'copy')
        self.before = {'/': {'title':'維持するページ'}}
        self.proposal = {'decision': 'apply', 'reason': '仕事の流れを説明するため',
                         'title': 'AIによる業務の仕組み化｜明石',
                         'description': '仕事の流れを聞き取り、課題に合わせてAIを使った業務の仕組みを整備する支援です。',
                         'quote': QUOTE, 'cta': '', 'elegant_plan': '原本全文と提案を照合しL1～L4で確認',
                         'thinking': {key: {'finding': f'{key}の個別発見', 'evidence': QUOTE} for key in improve.THINKING_IDS}}
        self.review = {'passed': True, 'reason': '原典と比較した', 'checks': {key: True for key in improve.CHECKS},
                       'thinking_review': {'passed': True, 'evidence': '30件の結果を照合'},
                       'elegant_checks': {key: {'status': 'PASS', 'evidence': '元ページと候補を確認', 'scope': key} for key in improve.QUALITY_IDS},
                       'feedback_checks': {rule['id']: {'passed': True, 'evidence': '公開本文確認'} for rule in self.rules}}
        self.pages = {'/': {'text': ['公開済みの事業方針を紹介します。']}, PATH: {'text': [QUOTE]}}
        self.review['site_consistency'] = {path: {'status': 'PASS', 'evidence': '候補と公開内容を照合', 'quote': self.pages[path]['text'][0]} for path in self.pages}
        self.after = {**self.before, PATH: {'description': self.proposal['description']}}
        self.proof = {'version':1, 'base_sha':BASE,'head_sha':HEAD,'rules_sha':RULE,'path':PATH,'scope':'overall',
                      'proposal': self.proposal,'review': self.review,
                      'approval': {'head_sha':HEAD,'fields':['description'],'reference':'abcdef0123456789'}}

    def check(self, proof=None, after=None, page=None):
        return gate.check_proof(self.proof if proof is None else proof, base=BASE, head=HEAD, rules_sha=RULE,
                                before=self.before, after=self.after if after is None else after,
                                page=gate.Page(HTML if page is None else page), rules=self.rules, pages=self.pages)

    def test_valid_and_public_diff(self):
        result=self.check()
        self.assertEqual(result['thinking'],30)
        self.assertEqual(result['quality'],8)
        self.assertEqual(result['fields'],['description'])
        with self.assertRaises(ValueError):self.check(after={**self.after,'/about/':{'title':'変更'}})
        with self.assertRaises(ValueError):self.check(after=self.before)
        with self.assertRaises(ValueError):self.check(page='<title>明石</title><main>異なる本⽂</main>')

    def test_all_pages_must_have_literal_evidence_and_pass(self):
        for invalid in (None, {'status': 'FAIL', 'evidence': '条件の矛盾', 'quote': QUOTE},
                        {'status': 'PASS', 'evidence': '確認', 'quote': '実際には存在しない引用です。'}):
            proof = copy.deepcopy(self.proof)
            if invalid is None:
                del proof['review']['site_consistency']['/']
            else:
                proof['review']['site_consistency']['/'] = invalid
            with self.assertRaises(ValueError):
                self.check(proof)

    def test_existing_title_cannot_change_even_after_owner_approval(self):
        proof = copy.deepcopy(self.proof)
        proof['proposal']['title'] = '調査して変更したAIのタイトル'
        proof['approval']['fields'].append('title')
        with self.assertRaisesRegex(ValueError, '公開済みタイトル'):
            self.check(proof, {**self.after, PATH: {**self.after[PATH], 'title': proof['proposal']['title']}})

    def test_intro_only_preserves_title_and_description(self):
        existing = self.proposal['description']
        page = gate.Page(HTML.replace('content="概要"', f'content="{existing}"'))
        proposal = dict(self.proposal, intro='既存の仕事の流れに合う追加説明')
        self.assertEqual(improve.validate(proposal, page, PATH), {})

    def test_rejects_stale_public_page(self):
        self.before[PATH] = {'title': '現在の承認済みタイトル'}
        with self.assertRaisesRegex(ValueError, '公開ページに現行版'):
            self.check()

    def test_rejects_missing_proof_stale_and_unconfirmed(self):
        for key, value in [('head_sha','x'),('base_sha','x'),('rules_sha','x'),('scope','unknown'),('path','/private/'),('review',None)]:
            with self.subTest(key=key), self.assertRaises(ValueError):self.check(dict(self.proof,**{key:value}))
        for field, value in [('elegant_plan',''),('thinking',{}),('reason','')]:
            with self.subTest(field=field), self.assertRaises(ValueError):self.check(dict(self.proof,proposal=dict(self.proposal,**{field:value})))
        duplicate = {key:{'finding':'同じ','evidence':'同じ'} for key in improve.THINKING_IDS}
        with self.assertRaises(ValueError):self.check(dict(self.proof,proposal=dict(self.proposal,thinking=duplicate)))
        for field, value in [('passed', False),('checks',{}),('feedback_checks',{}),('elegant_checks',{}),('reason','')]:
            with self.subTest(field=field),self.assertRaises(ValueError):self.check(dict(self.proof,review=dict(self.review,**{field:value})))
        for status in ('FAIL','未確認'):
            r=copy.deepcopy(self.review);r['elegant_checks']['G1']['status']=status
            with self.assertRaises(ValueError):self.check(dict(self.proof,review=r))
        for field,value in [('head_sha','x'),('fields',['title']),('reference','')]:
            with self.subTest(field=field),self.assertRaises(ValueError):self.check(dict(self.proof,approval=dict(self.proof['approval'],**{field:value})))
        with self.assertRaises(ValueError):self.check(dict(self.proof,proposal=dict(self.proposal,cta='無料相談')))

    def test_aio_requires_actual_distinct_same_question_answers(self):
        observations = [{'question_id':'Q101','provider':'chatgpt-cloud','checked_at':f'2026-12-{day}T22:00:00+09:00',
                         'kind':'ai_answer','search_confirmed':True,'answer_confirmed':True,'reference':f'private-{day}'} for day in (20,21)]
        self.assertTrue(gate.valid_aio_observations(observations))
        self.assertEqual(self.check(dict(self.proof,scope='aio',observations=observations))['quality'],8)
        for bad in (None, [observations[0]], [observations[0]]*2, [dict(observations[0],kind='search_list'),observations[1]],
                    [dict(observations[0],question_id='Q102'),observations[1]], [dict(observations[0],reference=observations[1]['reference']),observations[1]], [dict(observations[0],answer_confirmed=False),observations[1]],
                    [{}, observations[1]], [dict(observations[0],checked_at='2026-12-20T00:00:00'), observations[1]]):
            with self.subTest(bad=bad):
                self.assertFalse(gate.valid_aio_observations(bad))
                with self.assertRaises(ValueError):self.check(dict(self.proof,scope='aio',observations=bad))

    def test_intro_approval_and_cta(self):
        p=copy.deepcopy(self.proof);p['proposal']['intro']='仕事の流れと現場での困りごとを聞き取り、AIを活用することで業務がどのように進むか、一緒に確かめながら仕組みを整えます。'
        p['approval']['fields'].append('intro');a=copy.deepcopy(self.after);a[PATH]['intro']=p['proposal']['intro']
        self.assertIn('intro',self.check(p,a)['fields'])
        p['proposal']['intro']='短すぎる'
        with self.assertRaises(ValueError):self.check(p,a)
        p=copy.deepcopy(self.proof);p.update(path='/',scope='ga4');p['proposal'].update(title='',description='',cta='無料相談を申し込む');p['approval']['fields']=['cta'];a={'/':{'title':'維持するページ','cta':'無料相談を申し込む'}}
        self.assertEqual(self.check(p,a,page=f'<title>維持するページ</title><main>{QUOTE}</main>')['fields'],['cta'])
        p['proposal']['title']='余計なタイトル'
        with self.assertRaises(ValueError):self.check(p,a)

    def test_body_and_pr_event_gate(self):
        body=gate.MARKER+'\n```json\n'+json.dumps(self.proof,ensure_ascii=False)+'\n```'
        self.assertEqual(gate.proof_from_body(body),self.proof)
        for malformed in ['',gate.MARKER,body+body,gate.MARKER+'\n```json\n{}\n```']:
            with self.assertRaises(ValueError):gate.proof_from_body(malformed)
        event={'pull_request':{'title':'[クラウド改善] テスト','head':{'ref':'feat/cloud-seo-20261221','sha':HEAD,'repo':{'full_name':'daishiman/senpai-lab'}},'base':{'ref':'main','sha':BASE},'body':body}}
        def git(root,*args):
            if args[0]=='merge-base':return BASE
            if args[0]=='diff':return gate.FILE
            if args[0]=='rev-parse':return RULE
            return json.dumps(self.before if args[1].startswith(BASE) else self.after)
        with patch.object(gate,'git',side_effect=git), patch.object(gate.site_consistency,'capture',return_value=self.pages):
            self.assertEqual(gate.check_event(event,fetch_page=lambda url:(HTML.encode(),'text/html',[]))['quality'],8)
            with self.assertRaises(ValueError):gate.check_event(event,fetch_page=lambda url:(b'x','text/plain',[]))
        for kind, val in [('merge-base','wrong'),('diff','other.json')]:
            with patch.object(gate,'git',side_effect=lambda root,*args: val if args[0]==kind else git(root,*args)):
                with self.assertRaises(ValueError):gate.check_event(event)
        for field,val in [('ref','feat/bad'),('sha','bad'),('repo',{'full_name':'other/repo'})]:
            e=copy.deepcopy(event);e['pull_request']['head'][field]=val
            with self.assertRaises(ValueError):gate.check_event(e)
        event['pull_request']['title']='通常の変更';event['pull_request']['head']['ref']='feat/other'
        self.assertIsNone(gate.check_event(event))

    def test_main(self):
        with TemporaryDirectory() as t:
            p=Path(t)/'event.json';p.write_text('{}')
            with patch.object(sys,'argv',['gate','--event',str(p)]), patch.object(gate,'check_event',return_value={'quality':8}):self.assertEqual(gate.main(),0)
            with patch.object(sys,'argv',['gate','--event',str(p)]), patch.object(gate,'check_event',return_value=None):self.assertEqual(gate.main(),0)
            with patch.object(sys,'argv',['gate','--event',str(p)]), patch.object(gate,'check_event',side_effect=ValueError('fixture')):self.assertEqual(gate.main(),1)
            with patch.object(sys,'argv',['gate','--event',str(p)]), patch.object(gate,'check_event',side_effect=KeyError('fixture')):self.assertEqual(gate.main(),1)
        with patch('subprocess.check_output',return_value=' fixture '):self.assertEqual(gate.git(gate.ROOT,'status'),'fixture')

    def test_home_search_allows_meta_only_with_primary_terms(self):
        page = gate.Page('<title>明石・兵庫のAI業務効率化支援 | SenpAI Lab</title><meta name="description" content="企業の日々の仕事を改善する支援を行います。"><main>明石・兵庫の企業のAI業務効率化を支援し、日々の仕事の手順を整理します。</main>')
        proposal = dict(self.proposal, title='明石・兵庫のAI業務効率化支援',
                        description='明石と兵庫の企業の業務効率化を支援し、日々の仕事の手順を整理して改善を進めます。',
                        quote='明石・兵庫の企業のAI業務効率化を支援', cta='')
        result = improve.validate(proposal, page, '/', 'overall')
        self.assertEqual(set(result), {'description'})
        with self.assertRaises(ValueError):
            improve.validate(dict(proposal, intro='冒頭の説明'), page, '/', 'overall')
        with self.assertRaises(ValueError):
            improve.validate(dict(proposal, title='明石・兵庫の企業に向けたAI研修'), page, '/', 'overall')
