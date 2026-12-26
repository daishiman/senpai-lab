from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import plistlib
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import improve
import insights
import search_cycle as c
import daily_editorial
from monitor_common import JST, write_json

NOW = datetime(2026,12,19,21,30,tzinfo=JST)
ORIGIN='https://senpai-lab.com'
CONF={'enabled':True,'subscription_only':True}

class CycleTest(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name);self.private=self.path/'private';self.private.mkdir()
        self.history=self.path/'history';self.history.mkdir()
        self.analysis={'origin':ORIGIN,'end':'2026-12-16','opportunities':[], 'scopes':{},'traffic':[]}

    def folder(self):
        path=self.history/'search-cycle'/NOW.date().isoformat()/'editorial'
        path.mkdir(parents=True,exist_ok=True)
        return path

    def observed(self, status='ok'):
        path=self.history/'aio/intraday'/NOW.date().isoformat()/'19/status.json'
        path.parent.mkdir(parents=True,exist_ok=True)
        write_json(path,{'status':status})

    def publication_fixture(self, decision='existing_article', path='/articles/example/'):
        text='確認した情報から成果物を考え、完成の条件を決めてから業務を進めます。'
        source={'medium':'note','status':'confirmed','key':'note:/owner/n/n123456',
                'url':'https://note.com/owner/n/n123456','title':'仕事を確認する','publishedAt':NOW.replace(hour=7).isoformat(),
                'text':text,'textHash':sha256(text.encode()).hexdigest()}
        snapshot={'observed_at':NOW.isoformat(),'window_days':30,'status':'complete','media':{},'sources':[source],
                  'missing':[],'excluded':[]}
        proposal={'decision':decision,'recommendation_id':'r1','path':path,'gap':'仕事の進め方の条件が不足しています。',
                  'proposal':'業務を進める前に完成条件と成果物を確認し、判断の手順を明確にしておきます。',
                  'heading':'仕事の完成条件を確認する','question':'','faq_id':'',
                  'faq_reason':'既存本文に具体的な進め方を追記する方が適しています。','reason':'原典に具体的な手順がある。',
                  'evidence':[{'key':source['key'],'quote':text}]}
        review={'passed':True,'reason':'公開原典との一致を確認した。','checks':dict.fromkeys(daily_editorial.CHECKS,True)}
        return snapshot,proposal,review

    def put_attempt(self, folder, proposal, review):
        for role,value,provider in (('proposal',proposal,'codex'),('review',review,'claude')):
            place=folder/'attempts/1'/role
            place.mkdir(parents=True,exist_ok=True)
            write_json(place/'result.json',value)
            write_json(place/'provider.json',{'provider':provider})

    def ready_record(self, proposal, review, snapshot):
        folder=self.folder()
        record={'status':'ready','reviewed_by':['codex','claude'],'proposal':proposal,'review':review,'attempt':1,
                'observed_at':snapshot['observed_at'],'input_version':'a'*64,
                'evidence':[{'url':snapshot['sources'][0]['url']}]}
        self.put_attempt(folder,proposal,review)
        write_json(folder/'status.json',record)
        return record

    def test_subscription_fallback_is_structured(self):
        folder=self.path/'draft'
        with patch.object(c,'allowed',side_effect=[(False,'上限'),(True,'Max')]),              patch.object(c.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout='{"structured_output":{"decision":"skip"}}')):
            self.assertEqual(c.daily_ai_json(folder,'public facts',{},CONF),{'decision':'skip'})
        self.assertEqual(json.loads((folder/'provider.json').read_text())['provider'],'claude')
        with patch.object(c,'allowed',return_value=(False,'未確認')),self.assertRaisesRegex(ValueError,'未確認'):
            c.daily_ai_json(folder,'public',{},CONF)
        with patch.object(c,'allowed',side_effect=[(False,'上限'),(True,'Max')]),              patch.object(c.subprocess,'run',return_value=SimpleNamespace(returncode=1,stdout='')),self.assertRaises(ValueError):
            c.daily_ai_json(folder,'public',{},CONF)
        with patch.object(c,'allowed',return_value=(True,'確認済み')),patch('weekly_readings.ai_json',return_value={'decision':'apply'}):
            self.assertEqual(c.daily_ai_json(folder,'public',{},CONF),{'decision':'apply'})
        self.assertEqual(json.loads((folder/'provider.json').read_text())['provider'],'codex')

    def test_daily_improvement_once_records_combined_evidence(self):
        def run(origin,day,**kwargs):
            self.assertTrue(kwargs['daily']['settings']['subscription_only'])
            path=self.history/'improvements'/f'{day}-19'/'status.json'
            path.parent.mkdir(parents=True,exist_ok=True)
            write_json(path,{'status':'updated','path':'/services/training/','detail':'改善','next_evaluation':'2027-01-09'})
        def release(*args, **kwargs):
            p=self.history/'releases'/'2026-12-19-19-daily.json';p.parent.mkdir()
            write_json(p,{'status':'pending','detail':'変更はローカル'})
        with patch.object(c,'practice_snapshot',return_value=[]),patch.object(c,'settings',return_value=CONF),patch.object(c,'visibility_summary',return_value={'index':{}}),              patch.object(c,'daily_candidates',return_value=[]),patch.object(c,'summarize',return_value={'runs':[]}),              patch.object(c,'allowed',return_value=(True,'通常枠')),patch.object(improve,'run',side_effect=run) as actual,              patch('release.clean_start',return_value=False),patch('release.release',side_effect=release):
            result=c.improve_day(self.path,self.history,self.private,ORIGIN,NOW,self.analysis,slot=19)
            self.assertEqual(result['status'],'updated')
            self.assertEqual(result['release']['status'],'pending')
            self.assertEqual(result['planned_rounds'],3)
            self.assertEqual(c.improve_day(self.path,self.history,self.private,ORIGIN,NOW,self.analysis,slot=19),result)
            self.assertEqual(actual.call_count,1)

    def test_sync_and_commands(self):
        self.observed()
        with patch('knowledge.analyze',return_value=self.analysis),patch('insights.build',return_value={'origin':ORIGIN}),              patch('admin_analytics.sync',return_value=True) as sync:
            # 台帳を更新できたかどうかを、同期の成否の記録へ渡す。
            for progress in ({'rounds':[]},None):
                with patch.object(c,'refresh_progress',return_value=progress):
                    _, result=c.sync_dashboard(self.path,self.history,self.private,ORIGIN,NOW)
                self.assertTrue(result)
                self.assertIs(sync.call_args.kwargs['progressed'],progress is not None)
            self.assertEqual(sync.call_count,2)
            _, result=c.sync_dashboard(self.path,self.history,self.private,ORIGIN,NOW,do_sync=False)
            self.assertIsNone(result)
        with patch.object(c,'settings',return_value=CONF),patch.object(c,'round_capture',return_value={'status':'partial','detail':'一部取得'}),              patch.object(c,'sync_dashboard',return_value=(self.analysis,None)) as sync,patch.object(c,'improve_day',return_value={'status':'skipped','detail':'保留'}),patch.object(c,'collect_publications',return_value={'status':'partial'}):
            self.assertEqual(c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW,'search-round',no_sync=True),1)
            self.assertEqual(c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW,'search-improve',slot=19,prepare_only=True),0)
            self.assertEqual(sync.call_count,3)
        with patch.object(c,'settings',return_value={}):
            self.assertEqual(c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW,'search-round'),1)

    def test_failed_dashboard_sync_is_never_a_success(self):
        self.observed()
        done={'status':'skipped','detail':'見送り'}
        with patch.object(c,'settings',return_value=CONF),patch.object(c,'round_capture',return_value={'status':'ok','detail':'完了','mode':'supplemental'}), \
                patch('measurements.refresh_search',return_value=0),patch.object(c,'improve_day',return_value=done), \
                patch.object(c,'evaluate_service_answers'),patch.object(c,'review_external_sources'),patch.object(c,'collect_publications',return_value={}):
            for synced,code in ((True,0),(False,1)):
                with self.subTest(synced=synced),patch.object(c,'sync_dashboard',return_value=(self.analysis,synced)):
                    self.assertEqual(c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW,'search-round'),code)
                    self.assertEqual(c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW,'search-improve',slot=19),code)

    def test_unset_dashboard_is_a_failure_that_stays_open_until_it_is_set(self):
        # 同期先の設定ファイルがないまま、実際の同期の処理まで通す。
        run=lambda **kwargs: c.run_cycle(insights.ROOT,self.history,self.private,ORIGIN,NOW,'search-round',**kwargs)
        opened=lambda: {row['key']:row for row in c.open_items.update(self.history,NOW)['open']}
        with patch.object(c,'settings',return_value=CONF),patch.object(c,'round_capture',return_value={'status':'ok','detail':'完了','mode':'supplemental'}), \
                patch('knowledge.analyze',return_value=self.analysis),patch('insights.build',return_value={'origin':ORIGIN}),patch('admin_analytics.urlopen') as network:
            self.assertEqual(run(no_sync=True),0)
            self.assertNotIn('sync',opened())
            self.assertEqual(run(),1)
            network.assert_not_called()
        self.assertEqual((opened()['sync']['owner'],opened()['sync']['reason_code']),('owner','unset'))
        c.open_items.record_sync(self.history,NOW,True)
        self.assertNotIn('sync',opened())

    def test_saved_round_result_is_unsent_until_the_next_sync(self):
        c.open_items.record_sync(self.history,NOW,True)
        c.save_cycle_status(self.history,NOW.date(),{'origin':ORIGIN,'date':NOW.date().isoformat(),'status':'skipped'},19)
        self.assertEqual(c.open_items.latest_sync(self.history)['status'],'失敗')

    def test_interrupted_or_failed_analysis_leaves_the_sync_open(self):
        (self.private/'admin-analytics.json').write_text('{}')
        root=self.history.parent.parent
        with patch('knowledge.analyze',return_value=self.analysis),patch('insights.build',side_effect=ValueError('broken')),patch('admin_analytics.urlopen') as opened:
            analysis,synced=c.sync_dashboard(root,self.history,self.private,ORIGIN,NOW)
            self.assertEqual((analysis,synced),(self.analysis,False))
            opened.assert_not_called()
        self.assertEqual(c.open_items.latest_sync(self.history)['status'],'失敗')
        c.open_items.record_sync(self.history,NOW,True)
        with patch('knowledge.analyze',side_effect=OSError('disk')),self.assertRaises(OSError):
            c.sync_dashboard(root,self.history,self.private,ORIGIN,NOW)
        self.assertEqual(c.open_items.latest_sync(self.history)['status'],'失敗')

    def test_unavailable_round_and_generation_invalid(self):
        with patch.object(c,'settings',return_value=CONF),patch.object(c,'round_capture',return_value=None):
            self.assertEqual(c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW,'search-round'),0)
        with patch.object(c,'allowed',side_effect=[(False,'上限'),(True,'Max')]),              patch.object(c.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout='{"structured_output":null}')),self.assertRaises(ValueError):
            c.daily_ai_json(self.path/'invalid','public',{},CONF)
        with patch.object(c,'settings',return_value=CONF),patch.object(c,'visibility_summary',return_value={'index':{}}),              patch.object(c,'daily_candidates',return_value=[]),patch.object(c,'summarize',return_value={'runs':[]}),              patch.object(c,'allowed',return_value=(False,'上限')),patch.object(improve,'run',side_effect=ValueError('failure')),patch('release.clean_start',return_value=False):
            result=c.improve_day(self.path,self.history,self.private,ORIGIN,NOW,self.analysis,slot=19)
            self.assertEqual(result['status'],'failed')

    def test_failed_search_refresh_does_not_use_stale_data_for_improvement(self):
        self.observed()
        with patch.object(c, 'settings', return_value=CONF), patch('measurements.refresh_search', return_value=1), \
                patch.object(c, 'sync_dashboard', return_value=(self.analysis, True)), patch.object(c, 'improve_day') as improve_day, \
                patch.object(c,'collect_publications',return_value={'status':'partial'}) as collect, patch.object(c,'review_publications') as review, \
                patch.object(c,'review_external_sources') as external:
            self.assertEqual(c.run_cycle(self.path, self.history, self.private, ORIGIN, NOW, 'search-improve', slot=19), 1)
            # 検索集計が失敗した回でも、他社の原文と公式更新の照合は続ける。
            external.assert_called_once()
            external.reset_mock()
            self.assertEqual(c.run_cycle(self.path, self.history, self.private, ORIGIN, NOW, 'search-improve', slot=19, prepare_only=True), 1)
            external.assert_not_called()
            review.reset_mock(); collect.reset_mock()
            self.assertEqual(c.run_cycle(self.path, self.history, self.private, ORIGIN, NOW, 'search-improve', slot=19), 1)
            improve_day.assert_not_called()
            collect.assert_called_once()
            self.assertTrue(review.call_args.kwargs['prepare_only'])
        status = json.loads((self.history / 'search-cycle' / NOW.date().isoformat() / 'status.json').read_text())
        self.assertEqual(status['status'], 'pending')

    def test_editorial_completion_requires_public_text_and_source_link(self):
        folder = self.folder()
        path = folder/'status.json'
        snapshot,proposal,review=self.publication_fixture()
        url=snapshot['sources'][0]['url']
        self.ready_record(proposal,review,snapshot)
        body = f'<link rel="canonical" href="{ORIGIN}/articles/example/"><main><section><p>{proposal["proposal"]}</p></section></main>'
        with patch('public_checks.fetch',return_value=(body.encode(),'text/html',{})):
            c.reconcile_published_editorial(self.history,ORIGIN,NOW)
        self.assertEqual(json.loads(path.read_text())['status'],'ready')
        wrong=body.replace('</main>',f'<section><a href="{url}">別の話の出典</a></section></main>')
        with patch('public_checks.fetch',return_value=(wrong.encode(),'text/html',{})):
            c.reconcile_published_editorial(self.history,ORIGIN,NOW)
        self.assertEqual(json.loads(path.read_text())['status'],'ready')
        nested=wrong.replace('<main>','<main><section>').replace('</main>','</section></main>')
        hidden=body.replace('</section>',f'<div hidden><a href="{url}">非表示の原典</a></div></section>')
        for misleading in (nested,hidden):
            with patch('public_checks.fetch',return_value=(misleading.encode(),'text/html',{})):
                c.reconcile_published_editorial(self.history,ORIGIN,NOW)
            self.assertEqual(json.loads(path.read_text())['status'],'ready')
        body = body.replace('</section>',f'<a href="{url}">原典</a></section>')
        with patch('public_checks.fetch',return_value=(body.encode(),'text/html',{})):
            c.reconcile_published_editorial(self.history,ORIGIN,NOW)
        self.assertEqual(json.loads(path.read_text())['status'],'published')
        action = json.loads(next((self.history/'operations').glob('action-*.json')).read_text())
        self.assertEqual((action['status'],action['input_version']),('completed','a'*64))

    def test_shortened_public_text_is_matched_only_after_both_ai_confirm_it(self):
        path=self.folder()/'status.json'
        snapshot,proposal,review=self.publication_fixture()
        url=snapshot['sources'][0]['url'];final='完成条件と成果物を先に確認し、判断の手順を決めます。'
        record={**self.ready_record(proposal,review,snapshot),'published_text':final}
        write_json(path,record)
        # 古い候補も、件数で照合の対象から外さない。
        for day in range(1,32):
            later=self.history/f'search-cycle/2027-01-{day:02d}/editorial/status.json'
            later.parent.mkdir(parents=True);write_json(later,{'status':'skipped'})
        page=lambda text:f'<link rel="canonical" href="{ORIGIN}/articles/example/"><main><section><p>{text}</p><a href="{url}">原典</a></section></main>'.encode()
        answers=lambda *passed:dict(zip(('codex','claude'),({'passed':value,'reason':'照合した'} for value in passed)))
        def check(text,judge):
            with patch('public_checks.fetch',return_value=(page(text),'text/html',{})):
                c.reconcile_published_editorial(self.history,ORIGIN,NOW,judge)
            return json.loads(path.read_text())
        # 公開ページにない文では、AIへ聞かない。
        judge=Mock(return_value=answers(True,True))
        self.assertEqual(check('別の説明です。',judge)['status'],'ready');judge.assert_not_called()
        self.assertEqual(check(final,None)['status'],'ready')
        self.assertEqual(check(final,Mock(side_effect=ValueError('利用枠')))['status'],'ready')
        judge=Mock(return_value=answers(True,False))
        held=check(final,judge)
        self.assertEqual(held['status'],'ready');self.assertIn('両AIで確かめられません',held['detail'])
        # 同じ文の同じ判断は繰り返さず、文を直した版だけを確かめ直す。
        check(final,judge);judge.assert_called_once()
        final='先に完成条件と成果物を確認し、判断の手順を決めます。'
        write_json(path,{**held,'published_text':final})
        done=check(final,Mock(return_value=answers(True,True)))
        self.assertEqual((done['status'],done['published_text']),('published',final))

    def test_only_transient_editorial_failures_are_retried_with_a_limit(self):
        snapshot,proposal,review=self.publication_fixture()
        pages={'/articles/example/':{'title':'既存記事','content':'現在の説明です。','faq':[]}}
        def run(model,prepare_only=False,capture=None):
            with patch.object(c,'settings',return_value=CONF),patch.object(c,'allowed',return_value=(True,'許可')), \
                    patch.object(c,'publication_pages',side_effect=capture,return_value=pages),patch.object(c,'publication_candidates',return_value=[{'id':'r1','path':'/articles/example/'}]), \
                    patch.object(c,'daily_ai_json',side_effect=model),patch.object(c,'reconcile_published_editorial'):
                return c.review_publications(self.history,self.private,ORIGIN,NOW,snapshot,self.analysis,[],prepare_only=prepare_only)
        broken=Mock(side_effect=OSError('一時的な失敗'))
        self.assertEqual([run(broken)['status'] for _ in range(4)],['failed']*4)
        self.assertEqual(broken.call_count,c.EDITORIAL_ATTEMPTS)
        self.assertEqual({row['key']:row['reason_code'] for row in c.open_items.update(self.history,NOW)['open']}['editorial:2026-12-19'],'failed')
        write_json(self.folder()/'status.json',{'status':'pending'})
        rejected=Mock(side_effect=lambda where,*_,**__:review|{'passed':False} if where.name=='review' else proposal)
        self.assertEqual([run(rejected)['status'] for _ in range(2)],['rejected']*2)
        self.assertEqual(rejected.call_count,2)
        # 判断できない回が、同じ原典・同じ対象ページに出ている結論を未完了へ戻さない。
        self.assertEqual(run(rejected,prepare_only=True)['status'],'rejected')
        self.assertEqual(rejected.call_count,2)
        action=[json.loads(file.read_text()) for file in (self.history/'operations').glob('action-*.json')]
        self.assertIn(('completed','rejected'),{(row['status'],row['editorial_status']) for row in action})
        c.hold_editorial(self.history,NOW,'障害')
        status=self.folder()/'status.json';saved=json.loads(status.read_text())
        self.assertEqual(saved['status'],'rejected')
        # 本文・URL・対象ページのどれかが変わるか、対象ページを読めなければ、以前の結論を使わない。
        source=snapshot['sources'][0];page=pages['/articles/example/']
        for name,given,shown,capture in (('本文',{**source,'textHash':sha256('直した本文'.encode()).hexdigest(),'text':'直した本文'},page,None),
                                         ('別の原典',{**source,'key':'note:/owner/n/n999999','url':'https://note.com/owner/n/n999999'},page,None),
                                         ('対象ページ',source,{**page,'content':'直した説明です。'},None),('読めない',source,page,OSError('offline'))):
            with self.subTest(name):
                write_json(status,saved)
                snapshot['sources'],pages['/articles/example/']=[given],shown
                self.assertEqual(run(rejected,prepare_only=True,capture=capture)['status'],'pending')
        self.assertEqual(rejected.call_count,2)

    def test_failed_editorial_stays_open_until_the_same_source_is_judged_on_a_later_day(self):
        from datetime import timedelta
        snapshot,proposal,review=self.publication_fixture()
        first,later=snapshot['sources'][0],NOW+timedelta(days=1)
        other={**first,'key':'note:/owner/n/n999999','url':'https://note.com/owner/n/n999999'}
        pages={'/articles/example/':{'title':'既存記事','content':'現在の説明です。','faq':[]}}
        def run(now,sources,model,status='complete'):
            with patch.object(c,'settings',return_value=CONF),patch.object(c,'allowed',return_value=(True,'許可')),patch.object(c,'publication_pages',return_value=pages), \
                    patch.object(c,'publication_candidates',return_value=[{'id':'r1','path':'/articles/example/'}]),patch.object(c,'daily_ai_json',side_effect=model), \
                    patch.object(c,'reconcile_published_editorial'):
                c.review_publications(self.history,self.private,ORIGIN,now,{**snapshot,'observed_at':now.isoformat(),'status':status,'sources':sources},self.analysis,[])
            ledger=c.open_items.update(self.history,now)
            return {row['key'] for row in ledger['open'] if row['key'].startswith('editorial')}
        broken,rejected=Mock(side_effect=OSError('失敗')),Mock(side_effect=lambda where,*_,**__:review|{'passed':False} if where.name=='review' else {**proposal,'evidence':[{**proposal['evidence'][0],'key':other['key']}]})
        self.assertEqual(run(NOW,[first],broken),{'editorial:2026-12-19'})
        # 翌日に別の原典だけを判断しても、前日に終わらなかった原典は残る。取得できなかった発信があることも残す。
        self.assertEqual(run(later,[other],rejected,'partial'),{'editorial:2026-12-19','editorial-sources:unread'})
        self.assertEqual(run(later+timedelta(days=1),[first,other],rejected),set())
        self.assertEqual({row['key']:row['resolution'] for row in c.open_items.load(self.history)['resolved'] if row['key'].startswith('editorial')},
                         {'editorial:2026-12-19':'carried','editorial-sources:unread':'done'})

    def test_changed_results_after_publication_are_reconsidered_without_publishing_again(self):
        folder=self.history/'improvements/2026-12-19-13';folder.mkdir(parents=True)
        item={'status':'updated','path':'/services/','before':{'description':'前'},'after':{'description':'後'},'detail':'改善','observation_version':'v1'}
        quality={'mention':False,'citation':False,'accuracy':'not_applicable','evidence':['長い根拠'],'source_urls':[]}
        found=[{'provider':'claude-web','query':'相談先は？','path':'/services/','hit':False,'answer':'訂正後の回答','quality':quality,'at':'2026-12-19T15:00:00+09:00'},
               {'provider':'gemini-web','query':'費用は？','path':'/services/','hit':True,'answer':'変わらない回答','quality':quality,'at':'2026-12-19T13:05:00+09:00'},
               {'provider':'google','query':'明石 AI','path':'/','hit':False,'leading':['他社の題名'],'at':'2026-12-19T13:06:00+09:00'}]
        item['recorded_at']='2026-12-19T14:00:00+09:00'
        rows=lambda:found
        review=lambda:json.loads((folder/'rereview.json').read_text())
        self.assertEqual(c.rereview(folder,item,'v1',rows,None),{})
        # 版を残していない過去の公開は、やり直さない。
        self.assertEqual(c.rereview(folder,{**item,'observation_version':None},'v2',rows,None),{})
        self.assertEqual(c.rereview(folder,item,'v2',rows,None)['status'],'pending')
        answer=lambda *decisions:Mock(return_value=dict(zip(('codex','claude'),({'decision':value,'reason':'照合した'} for value in decisions))))
        unavailable=c.rereview(folder,item,'v2',rows,Mock(side_effect=c.AIReviewUnavailable('利用枠')))
        self.assertEqual((unavailable['status'],unavailable['unavailable']),('pending',True))
        self.assertEqual(review()['waiting']['reason'],c.open_items.AI_WAIT)
        self.assertEqual(c.rereview(folder,item,'v2',rows,answer('keep','不明'))['status'],'pending')
        # 判断待ちを結論と取り違えない形で残し、試していない確認では書き直さない。
        held=review()
        self.assertEqual((held['status'],held['waiting']['version'],held.get('decision'),held.get('observation_version')),('pending','v2',None,None))
        c.rereview(folder,item,'v2',rows,None)
        self.assertEqual(review(),held)
        judge=answer('keep','keep')
        self.assertEqual(c.rereview(folder,item,'v2',rows,judge)['decision'],'keep')
        # 変わった質問の訂正後の回答と判定だけを、本文まで渡す。
        given=json.loads(judge.call_args.args[1].split('DATA:\n',1)[1])['observations']
        self.assertEqual([row.get('answer') for row in given],['訂正後の回答',None,None])
        self.assertEqual((given[0]['quality']['accuracy'],'evidence' in given[0]['quality'],'quality' in given[1]),('not_applicable',False,False))
        # 変わった質問を特定できない回は、変更したページに関わる質問の本文を渡す。
        shown=c.rereview_rows(item,'2026-12-19T16:00:00+09:00',found)
        self.assertEqual([('answer' in row,'leading' in row) for row in shown],[(True,False),(True,False),(False,False)])
        self.assertNotIn('waiting',review())
        c.rereview(folder,item,'v2',rows,judge);judge.assert_called_once()
        self.assertEqual(c.rereview(folder,item,'v3',rows,answer('keep','revisit'))['decision'],'revisit')
        self.assertEqual(json.loads((folder/'previous-rereview.json').read_text())['observation_version'],'v2')
        # 判断待ちの間も前の結論を残し、結果が元の版に戻れば、判断待ちだけを取り消す。
        c.rereview(folder,item,'v4',rows,None)
        self.assertEqual((review()['status'],review()['decision'],review()['waiting']['version']),('pending','revisit','v4'))
        self.assertEqual(c.rereview(folder,item,'v3',rows,None)['decision'],'revisit')
        self.assertEqual((review()['status'],'waiting' in review()),('done',False))

    def test_changed_past_rounds_wait_in_the_ledger_and_are_reconsidered_a_few_at_a_time(self):
        import search_rounds as r
        now=datetime(2026,12,26,13,40,tzinfo=JST);question,other=(r.questions()[identifier] for identifier in ('Q223','Q265'))
        def answer(day,text,at='07:05'):
            folder=self.history/f'aio/intraday/2026-12-{day}/07';folder.mkdir(parents=True,exist_ok=True)
            write_json(folder/'status.json',{'origin':ORIGIN,'date':f'2026-12-{day}','slot':7,'status':'ok','started_at':f'2026-12-{day}T07:00:00+09:00','providers':['claude'],
                                             'provider_questions':{'claude':['Q223','Q265']},'web_provider_queries':{},'plan_version':'x'})
            for asked,time,value in ((question,at,text),(other,'07:06','変わらない回答')):
                write_json(folder/f'claude-{asked["質問ID"]}.json',{**asked,'AI':'claude','取得状態':'取得成功','検索状態':'確認済み','取得終了':f'2026-12-{day}T{time}:00+09:00','回答':value})
        def improvement(day,**fields):
            path=self.history/f'improvements/2026-12-{day}-07/status.json';path.parent.mkdir(parents=True,exist_ok=True)
            rows=r.observations(self.history,ORIGIN,now.date(),days=30,include_partial=True)
            write_json(path,{'status':'updated','origin':ORIGIN,'path':'/services/','cycle_id':f'2026-12-{day}-07','recommendation_id':f'ctr-{day}','before':{'description':'前'},'after':{'description':'後'},'detail':'改善',
                             'recorded_at':f'2026-12-{day}T08:00:00+09:00','observation_version':r.results_version(row for row in rows if row['date']==f'2026-12-{day}'),**fields})
        def ledger():
            return {row['key']:row for row in c.open_items.update(self.history,now)['open'] if row['key'].startswith('rereview')}
        keep=dict.fromkeys(('codex','claude'),{'decision':'keep','reason':'変更の理由は変わらない'})
        root=c.open_items.Path(r.ROOT)
        def check(permitted=True,config=CONF,answers=keep):
            with patch.object(c,'allowed',return_value=(permitted,'枠')),patch.object(c,'both_ai_json',return_value=answers) as judge:
                c.review_changed_rounds(root,self.history,ORIGIN,now,config,skip='2026-12-26-07')
            return [call.args[0].parts[-3] for call in judge.call_args_list],[call.args[1] for call in judge.call_args_list]
        for day in (18,22,23,24,25,26):
            answer(day,'前の回答');improvement(day)
        self.assertEqual((check()[0],ledger()),([],{}))
        # 質問の一覧を編集しただけでは、観測が変わったとみなさない。
        with patch.object(r,'questions',return_value={**r.questions(),'Q265':{**other,'質問':'言い換えた質問'}}):
            self.assertEqual((check()[0],ledger()),([],{}))
        for day in (18,22,23,24,26):
            answer(day,f'訂正した{day}日の回答','10:00')
        # AIを使わない確認でも、過ぎた回の判断待ちを残す。遡る日数より前の回は新しく開かない。
        c.review_changed_rounds(root,self.history,ORIGIN,now)
        names=lambda *days:{f'rereview:2026-12-{day}-07' for day in days}
        self.assertEqual(set(ledger()),names(22,23,24,26))
        self.assertEqual(check(False)[0],[])
        self.assertEqual(ledger()['rereview:2026-12-22-07']['owner'],'auto')
        judged,prompts=check()
        self.assertEqual(judged,['2026-12-22-07','2026-12-23-07'])
        self.assertIn('訂正した22日の回答',prompts[0])
        self.assertEqual(set(ledger()),names(24,26))
        self.assertEqual({row['resolution'] for row in c.open_items.load(self.history)['resolved'] if row['key'] in names(22,23)},{'done'})
        # 見直すと決まった変更は、次の改善の候補として残る。この後に自分で判断する回は扱わない。
        self.assertEqual(check(answers={**keep,'claude':{'decision':'revisit','reason':'説明が合わない'}})[0],['2026-12-24-07'])
        self.assertEqual({key:row['reason_code'] for key,row in ledger().items()},{'rereview:2026-12-24-07':'revisit','rereview:2026-12-26-07':'pending'})
        self.assertEqual([row['cycle_id'] for row in c.open_items.rereviews(self.history)],['2026-12-24-07'])
        # 結果がもう一度変わったら、前の「見直す」を候補に出さず、判断待ちだけを示す。前の結論は記録に残す。
        answer(24,'もう一度変わった回答','11:00')
        c.review_changed_rounds(root,self.history,ORIGIN,now)
        self.assertEqual((c.open_items.rereviews(self.history),ledger()['rereview:2026-12-24-07']['reason_code']),([],'pending'))
        self.assertEqual(json.loads((self.history/'improvements/2026-12-24-07/rereview.json').read_text())['decision'],'revisit')
        # 公開せずに終わった変更は、再検討しない。
        write_json(self.history/'improvements/2026-12-25-07/rereview.json',{'status':'pending','decision':'keep','waiting':{'version':'x','detail':'待ち','recorded_at':'2026-12-26T08:00:00+09:00'}})
        self.assertIn('rereview:2026-12-25-07',ledger())
        release=self.history/'releases/2026-12-25-07-daily.json';release.parent.mkdir()
        write_json(release,{'status':'pending','resolution':{'status':'no_unpublished_changes'}})
        self.assertNotIn('rereview:2026-12-25-07',ledger())
        self.assertEqual([row['resolution'] for row in c.open_items.load(self.history)['resolved'] if row['key']=='rereview:2026-12-25-07'],['withdrawn'])

    def test_digest_reviews_only_actual_same_question_records(self):
        folder = self.history / 'aio/intraday/2026-12-19/13'
        folder.mkdir(parents=True)
        question = 'SenpAI Labの支援内容は？'
        record = {'AI':'codex','質問ID':'Q101','質問':question,'回答':'観測した回答'}
        write_json(folder/'codex-Q101.json', record)
        write_json(folder/'claude-Q101.json', {**record,'AI':'claude','質問':'別の質問'})
        write_json(folder/'grok-Q101.json', {**record,'AI':'違う媒体'})
        status = {'date':'2026-12-19','slot':13,'provider_questions':{'codex':['Q101'],'claude':['Q101'],'grok':['Q101'],'gemini':['Q102']}}
        with patch.object(c,'round_records',return_value=[(folder,status)]), \
                patch('aio_observations.questions',return_value={'Q101':{'質問':question}}), \
                patch.object(c.brand_service_review,'review_day',return_value={'status':'reviewed'}) as run, \
                patch.object(c.brand_service_review,'confirm_cited_sources') as cited, \
                patch.object(c.brand_service_review,'confirm_sources') as confirm:
            self.assertEqual(c.evaluate_service_answers(self.path,self.history,ORIGIN,NOW,CONF),{'status':'reviewed'})
        self.assertEqual(run.call_args.args[4],[record])
        confirm.assert_called_once_with(self.path,self.history,ORIGIN,NOW.date(),{'status':'reviewed'})
        cited.assert_called_once_with(self.history,NOW.date(),run.call_args.args[5])

    def test_unjudged_past_rounds_are_given_to_the_next_evaluation_and_recorded(self):
        now=datetime(2026,12,26,7,40,tzinfo=JST);question='SenpAI Labの支援内容は？'
        # 25日の13時は評価済み、19時は評価待ち、24日の7時は引き継ぐ日数の中の評価待ち。
        for day,hour in ((24,7),(25,13),(25,19),(26,7)):
            folder=self.history/f'aio/intraday/2026-12-{day}/{hour:02d}';folder.mkdir(parents=True)
            write_json(folder/'status.json',{'origin':ORIGIN,'date':f'2026-12-{day}','slot':hour,'status':'ok','provider_questions':{'claude':['Q101']}})
            write_json(folder/'claude-Q101.json',{'AI':'claude','質問ID':'Q101','質問':question,'回答':f'{day}日{hour}時'})
        judged=self.history/'search-cycle/2026-12-25/rounds/13/status.json';judged.parent.mkdir(parents=True)
        write_json(judged,{'status':'skipped','rounds':[{'date':'2026-12-25','slot':13,'status':'ok'}]})
        def answers():
            with patch('aio_observations.questions',return_value={'Q101':{'質問':question}}),patch.object(c.brand_service_review,'confirm_cited_sources'), \
                    patch.object(c.brand_service_review,'confirm_sources'),patch.object(c.brand_service_review,'review_day',return_value={}) as review:
                c.evaluate_service_answers(self.path,self.history,ORIGIN,now,CONF)
            return [row['回答'] for row in review.call_args.args[4]]
        self.assertEqual(answers(),['26日7時','25日19時','24日7時'])
        runs=[{'date':f'2026-12-{day}','slot':hour,'status':'ok','version':f'{day}-{hour}'} for day,hour in ((24,7),(25,13),(25,19),(26,7))]
        def run(origin,day,**kwargs):
            self.assertEqual(kwargs['daily']['observation_version'],'26-7')
            path=self.history/'improvements/2026-12-26-07/status.json';path.parent.mkdir(parents=True)
            write_json(path,{'status':'skipped','detail':'見送り'})
        waiting=lambda: [key for key in (row['key'] for row in c.open_items.update(self.history,now)['open']) if key.startswith('evaluation')]
        self.assertEqual(sorted(waiting()),['evaluation:2026-12-24-07','evaluation:2026-12-25-19','evaluation:2026-12-26-07'])
        with patch.object(c,'practice_snapshot',return_value=[]),patch.object(c,'settings',return_value=CONF),patch.object(c,'visibility_summary',return_value={'index':{}}), \
                patch.object(c,'daily_candidates',return_value=[]),patch.object(c,'summarize',return_value={'runs':runs}),patch.object(c,'allowed',return_value=(True,'通常枠')), \
                patch.object(improve,'run',side_effect=run),patch('release.clean_start',return_value=True):
            result=c.improve_day(self.path,self.history,self.private,ORIGIN,now,self.analysis,slot=7)
        self.assertEqual([(row['date'],row['slot']) for row in result['rounds']],[('2026-12-24',7),('2026-12-25',19),('2026-12-26',7)])
        self.assertEqual(waiting(),[])
        # 一度評価に使った回は、次の評価に重ねて含めない。
        self.assertEqual(answers(),['26日7時'])

    def test_brand_answers_left_waiting_on_past_days_are_judged_a_few_at_a_time(self):
        from datetime import timedelta
        now=datetime(2026,12,26,13,40,tzinfo=JST);question='SenpAI Labの支援内容は？';review=c.brand_service_review
        (self.path/'site/src/data').mkdir(parents=True);(self.path/'site/src/data/site.json').write_text('{"services":[]}')
        text='SenpAI LabはAI業務改善、業務自動化、AI研修を提供します。'
        reference={'pages':{path:{'text':text,'url':ORIGIN+path} for path in review.PATHS},'facts':{}}
        def put(day):
            folder=self.history/f'aio/intraday/2026-12-{day}/13';folder.mkdir(parents=True)
            write_json(folder/'status.json',{'origin':ORIGIN,'date':f'2026-12-{day}','slot':13,'status':'ok','provider_questions':{'claude':['Q101']}})
            write_json(folder/'claude-Q101.json',{'AI':'claude','質問ID':'Q101','質問':question,'回答':text,'取得状態':'取得成功','検索状態':'確認済み','取得終了':f'2026-12-{day}T13:00:00+09:00'})
            # その回の改善判断は終わっているため、次の日の入力には自動では入らない。
            judged=self.history/f'search-cycle/2026-12-{day}/rounds/13/status.json';judged.parent.mkdir(parents=True)
            write_json(judged,{'status':'skipped'})
        def both(folder,prompt,schema,config):
            checks=[{'field':field,'status':'correct','answer_quote':text,'path':'/services/','public_status':'clear','public_quote':text,'reason':'一致','improvement':''} for field in review.FIELDS]
            rows=json.loads(prompt.split(review.PROMPT+'\n',1)[1])['observations']
            # 22日の回答だけに、公式ページの説明不足がある。
            gap=[{**checks[0],'status':'missing','answer_quote':'','path':'/services/workflows/','public_status':'gap','public_quote':'','improvement':'提供範囲を明記'},*checks[1:]]
            return dict.fromkeys(('codex','claude'),{'results':[{'observation_id':row['observation_id'],'checks':gap if row['observed_at'].startswith('2026-12-22') else checks} for row in rows]})
        original=review.review_day
        def evaluate(at,permitted):
            with patch('aio_observations.questions',return_value={'Q101':{'質問':question}}),patch.object(c,'allowed',return_value=(permitted,'枠')), \
                    patch.object(c,'both_ai_json',side_effect=both),patch.object(review,'review_day',side_effect=lambda *args:original(*args,load_reference=lambda *_:reference)) as run:
                c.evaluate_service_answers(self.path,self.history,ORIGIN,at,CONF)
            waiting={row['key'] for row in c.open_items.update(self.history,at)['open'] if row['key'].startswith('brand-review')}
            return [str(call.args[3])[-2:] for call in run.call_args_list],waiting
        for day in (22,23,24):
            put(day);evaluate(now.replace(day=day),False)
        days=lambda *names:{f'brand-review:2026-12-{name}' for name in names}
        self.assertEqual(evaluate(now.replace(day=25),False),(['25'],days(22,23,24)))
        # 1回に判断する過去の日は少数に抑え、残りは台帳に残して次の回で続ける。
        import search_rounds
        def found():
            with patch.object(search_rounds,'questions',return_value={}),patch.object(search_rounds,'web_catalog',return_value={}):
                return [(row['path'],row['purpose'],[seen['observed_on'] for seen in row['observations']]) for row in c.daily_candidates(self.history,ORIGIN,now.date(),self.analysis,{},self.path)]
        self.assertEqual(found(),[])
        self.assertEqual(evaluate(now,True),(['26','22','23'],days(24)))
        # 過ぎた日の評価で見つけた説明不足を、その回の改善候補と管理画面の両方へ渡す。
        self.assertEqual(found(),[('/services/workflows/','brand-description',['2026-12-22'])])
        self.assertEqual([row['date'] for row in review.summary(self.history,now.date(),self.path)['late_reviews']],['2026-12-22','2026-12-23'])
        self.assertEqual(evaluate(now+timedelta(hours=6),True),(['26','24'],set()))
        self.assertEqual(review.read_report(self.history,now.date()-timedelta(days=2))['status'],'reviewed')
        self.assertEqual(evaluate(now+timedelta(hours=7),True),(['26'],set()))

    def test_explicit_provider_does_not_replace_independent_evaluation(self):
        where=self.path/'codex'
        def write_model(folder,*_):
            folder.mkdir(parents=True,exist_ok=True)
            write_json(folder/'result.json',{'decision':'apply'})
            return {'decision':'apply'}
        with patch.object(c,'allowed',return_value=(True,'通常契約')) as allowance,patch('weekly_readings.ai_json',side_effect=write_model):
            c.daily_ai_json(where,'public facts',{},CONF,provider='codex')
            allowance.assert_called_once_with('codex',CONF)
        self.assertEqual(json.loads((where/'provider.json').read_text())['provider'],'codex')
        with patch.object(c,'allowed',return_value=(False,'未確認')) as allowance,self.assertRaises(ValueError):
            c.daily_ai_json(where,'public facts',{},CONF,provider='codex')
        allowance.assert_called_once_with('codex',CONF)
        with patch.object(c,'allowed',return_value=(True,'通常契約')) as allowance, \
                patch.object(c.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout='{"structured_output":{"passed":true}}')):
            c.daily_ai_json(self.path/'claude','public facts',{},CONF,provider='claude')
            allowance.assert_called_once_with('claude',CONF)
        with self.assertRaises(ValueError):
            c.daily_ai_json(where,'public facts',{},CONF,provider='grok')

    def test_publication_vault_resolves_existing_weekly_agent_and_missing_setting(self):
        vault=self.path/'vault'
        vault.mkdir()
        with patch.object(c,'settings',return_value={'vault':str(vault)}):
            self.assertEqual(c.publication_vault(self.private),vault)
        agent=self.path/'Library/LaunchAgents/jp.senpai-lab.weekly-readings.plist'
        agent.parent.mkdir(parents=True)
        with patch.object(c,'settings',return_value={}),patch.object(Path,'home',return_value=self.path):
            self.assertIsNone(c.publication_vault(self.private))
            agent.write_bytes(plistlib.dumps({'ProgramArguments':['python','--vault',str(vault)]}))
            self.assertEqual(c.publication_vault(self.private),vault)
            agent.write_bytes(plistlib.dumps({'ProgramArguments':['python','--vault','/missing/vault']}))
            self.assertIsNone(c.publication_vault(self.private))

    def test_publication_collection_error_and_storage_error_are_non_blocking(self):
        for patcher in (patch('daily_sources.collect_latest',side_effect=OSError('network')),
                        patch('daily_sources.collect_latest',return_value={})):
            with patcher,patch.object(c,'publication_vault',return_value=None):
                self.assertEqual(c.collect_publications(self.history,self.private,NOW)['status'],'unavailable')
        snapshot,_,_=self.publication_fixture()
        with patch('daily_sources.collect_latest',return_value=snapshot),patch.object(c,'publication_vault',return_value=None), \
                patch.object(c,'save',side_effect=sqlite3.Error('db')):
            self.assertEqual(c.collect_publications(self.history,self.private,NOW),snapshot)

    def test_publication_same_day_versions_are_preserved(self):
        snapshot,_,_=self.publication_fixture()
        newer={**snapshot,'observed_at':NOW.replace(hour=22).isoformat(),'missing':[{'reason':'再取得待ち'}]}
        with patch('daily_sources.collect_latest',side_effect=[snapshot,newer]),patch.object(c,'publication_vault',return_value=None):
            c.collect_publications(self.history,self.private,NOW)
            c.collect_publications(self.history,self.private,NOW.replace(hour=22))
        self.assertEqual(len(list((self.folder()/'snapshots').glob('*.json'))),2)
        self.assertEqual(json.loads((self.folder()/'snapshot.json').read_text()),newer)

    def test_publication_pages_and_recommendations_only_use_actual_related_targets(self):
        question={'@id':ORIGIN+'/services/workflows/#faq-step','name':'何を依頼できますか？','acceptedAnswer':{'text':'業務を確認。'}}
        raw={'/services/workflows/':{'title':['service'],'text':['本文'],'structured_data':[{},'unknown',
              {'@type':'FAQPage','mainEntity':[question,{'name':'未確認'}]}]}}
        with patch('site_consistency.capture',return_value=raw):
            self.assertEqual(c.publication_pages(ORIGIN)['/services/workflows/']['faq'],
                             [{'id':'step','question':'何を依頼できますか？','answer':'業務を確認。'}])
        (self.history/'insights').mkdir()
        write_json(self.history/'insights/2026-12-19.json',{'origin':ORIGIN,'recommendations':[
            {'id':'regional-search-reach','title':'地域検索'},{'id':'other','title':'その他'}]})
        entry={'entry':'/services/workflows/','related':['/articles/example/','/works/practice/']}
        focus={'primaryPath':'/services/workflows/','relatedPaths':['/articles/example/']}
        with patch('search_rounds.editorial_intents',return_value=[entry]),patch('search_rounds.focus_for',side_effect=[focus,None]), \
                patch('insights.recommendation_id',side_effect=['s1','s2']):
            candidates=c.publication_candidates(self.history,ORIGIN,{'opportunities':[{'path':'/','reason':'改善根拠'}]},
                [{'path':'/services/workflows/','question_id':'Q1'},{'path':None}])
        self.assertEqual({row['id'] for row in candidates},{'s1','s2','regional-search-reach'})
        self.assertEqual(candidates[0]['paths'],['/services/workflows/','/articles/example/'])

    def test_same_attempt_independent_results_and_one_editorial_candidate_per_day(self):
        snapshot,proposal,review=self.publication_fixture()
        pages={'/articles/example/':{'title':'既存記事','content':'現在の説明です。','faq':[]}}
        candidates=[{'id':'r1','path':'/articles/example/'}]
        def generate(where,prompt,schema,config,provider=None):
            value=proposal if provider=='codex' else review
            where.mkdir(parents=True,exist_ok=True)
            write_json(where/'result.json',value)
            write_json(where/'provider.json',{'provider':provider})
            return value
        with patch.object(c,'settings',return_value=CONF),patch.object(c,'allowed',return_value=(True,'許可')), \
                patch.object(c,'publication_pages',return_value=pages) as capture,patch.object(c,'publication_candidates',return_value=candidates), \
                patch.object(c,'daily_ai_json',side_effect=generate) as model,patch.object(c,'reconcile_published_editorial'):
            result=c.review_publications(self.history,self.private,ORIGIN,NOW,snapshot,self.analysis,[])
            self.assertEqual(result['status'],'ready')
            self.assertEqual(result['reviewed_by'],['codex','claude'])
            self.assertEqual([call.kwargs['provider'] for call in model.call_args_list],['codex','claude'])
            repeated=c.review_publications(self.history,self.private,ORIGIN,NOW.replace(hour=22),{**snapshot,'sources':[]},self.analysis,[])
            self.assertEqual(repeated['input_version'],result['input_version'])
            self.assertEqual(model.call_count,2)
            self.assertEqual(capture.call_count,1)
            published={**result,'status':'published','verified_at':NOW.isoformat(),'published_path':'/articles/example/'}
            write_json(self.folder()/'status.json',published)
            again=c.review_publications(self.history,self.private,ORIGIN,NOW.replace(hour=22),snapshot,self.analysis,[])
            self.assertEqual(again['status'],'published')
            self.assertEqual(model.call_count,2)

    def test_owner_hold_reaches_editor_and_reviewer_without_private_evidence(self):
        snapshot,proposal,review=self.publication_fixture()
        from owner_interview import record_facts
        record_facts(self.history,{
            'held':{'text':'未確定の催しは掲載しない','evidence':'非公開の確認経緯','public':False,'hold':True},
            'private':{'text':'別の非公開事実','evidence':'本人確認','public':False}})
        prompts=[]
        def generate(where,prompt,schema,config,provider=None):
            prompts.append(prompt)
            where.mkdir(parents=True,exist_ok=True)
            value=proposal if provider=='codex' else review
            write_json(where/'result.json',value)
            write_json(where/'provider.json',{'provider':provider})
            return value
        with patch.object(c,'settings',return_value=CONF),patch.object(c,'allowed',return_value=(True,'許可')), \
                patch.object(c,'publication_pages',return_value={'/articles/example/':{'title':'既存記事','content':'現在の説明です。','faq':[]}}), \
                patch.object(c,'publication_candidates',return_value=[{'id':'r1','path':'/articles/example/'}]), \
                patch.object(c,'daily_ai_json',side_effect=generate),patch.object(c,'reconcile_published_editorial'):
            c.review_publications(self.history,self.private,ORIGIN,NOW,snapshot,self.analysis,[])
        self.assertEqual(len(prompts),2)
        for prompt in prompts:
            instruction,context=prompt.rsplit('\n',1)
            self.assertIn('publication_holds',instruction)
            self.assertEqual(json.loads(context)['business']['publication_holds'],['未確定の催しは掲載しない'])
            self.assertNotIn('非公開の確認経緯',prompt)
            self.assertNotIn('別の非公開事実',prompt)

    def test_mismatched_provider_or_result_cannot_be_exported_as_ready(self):
        snapshot,proposal,review=self.publication_fixture()
        folder=self.folder()
        ready=self.ready_record(proposal,review,snapshot)
        write_json(folder/'attempts/1/review/result.json',{**review,'reason':'別の候補'})
        self.assertFalse(c.verified_editorial_attempt(folder,ready))
        with patch.object(c,'settings',return_value={}),patch.object(c,'reconcile_published_editorial'), \
                patch.object(c,'publication_candidates',return_value=[]),patch('daily_editorial.review_day',return_value=ready):
            result=c.review_publications(self.history,self.private,ORIGIN,NOW,snapshot,self.analysis,[])
        self.assertEqual(result['status'],'pending')
        self.assertEqual(result['reviewed_sources'],[])
        self.assertNotIn('reviewed_by',result)

    def test_verified_skip_with_missing_publication_keeps_review_open(self):
        snapshot,proposal,review=self.publication_fixture()
        snapshot.update(status='partial',missing=[{'medium':'youtube','reason':'公式フィード未取得'}])
        proposal={key:[] if key=='evidence' else '' for key in proposal}
        proposal.update(decision='skip',reason='確認済み原典は既存本文で説明済み')
        skipped={**self.ready_record(proposal,review,snapshot),'status':'skipped','detail':'確認済み原典の見送り',
                 'reviewed_sources':[{'key':snapshot['sources'][0]['key'],'textHash':snapshot['sources'][0]['textHash']}]}
        write_json(self.folder()/'status.json',skipped)
        offline=patch.object(c,'publication_pages',side_effect=OSError('offline'));offline.start();self.addCleanup(offline.stop)
        with patch.object(c,'settings',return_value={}),patch.object(c,'reconcile_published_editorial'), \
                patch.object(c,'publication_candidates',return_value=[]),patch('daily_editorial.review_day',return_value=skipped) as evaluate:
            result=c.review_publications(self.history,self.private,ORIGIN,NOW,snapshot,self.analysis,[])
        self.assertEqual(result['status'],'skipped')
        self.assertFalse(evaluate.call_args.kwargs['retry'])
        action=json.loads(next((self.history/'operations').glob('action-*.json')).read_text())
        self.assertEqual(action['status'],'waiting')
        self.assertIn('確認済み原典の編集判断は完了',action['detail'])
        self.assertIn('未取得の発信は再確認待ち',action['detail'])
        unreviewed={**skipped,'review':None,'reviewed_by':None,'reviewed_sources':[]}
        with patch.object(c,'settings',return_value={}),patch.object(c,'reconcile_published_editorial'), \
                patch.object(c,'publication_candidates',return_value=[]),patch('daily_editorial.review_day',return_value=unreviewed):
            c.review_publications(self.history,self.private,ORIGIN,NOW,snapshot,self.analysis,[])
        action=json.loads(next((self.history/'operations').glob('action-*.json')).read_text())
        self.assertEqual(action['status'],'waiting')
        self.assertNotIn('編集判断は完了',action['detail'])
        published={**skipped,'status':'published','verified_at':NOW.isoformat(),'published_path':'/articles/example/'}
        write_json(self.folder()/'status.json',published)
        with patch.object(c,'settings',return_value={}),patch.object(c,'reconcile_published_editorial'):
            c.review_publications(self.history,self.private,ORIGIN,NOW,snapshot,self.analysis,[])
        action=json.loads(next((self.history/'operations').glob('action-*.json')).read_text())
        self.assertEqual(action['status'],'partial')
        self.assertEqual(action['editorial_status'],'published')

    def test_public_page_capture_failure_is_recorded_not_promoted(self):
        snapshot,_,_=self.publication_fixture()
        with patch.object(c,'settings',return_value=CONF),patch.object(c,'reconcile_published_editorial'), \
                patch.object(c,'allowed',return_value=(True,'許可')),patch.object(c,'publication_pages',side_effect=OSError('offline')), \
                patch.object(c,'publication_candidates',return_value=[{'id':'r1','path':'/articles/example/'}]),patch.object(c,'daily_ai_json') as model:
            result=c.review_publications(self.history,self.private,ORIGIN,NOW,snapshot,self.analysis,[])
        self.assertEqual(result['status'],'pending')
        self.assertIn('既存公開ページの照合待ち',json.loads((self.folder()/'status.json').read_text())['detail'])
        self.assertIn('editorial:2026-12-19',{row['key'] for row in c.open_items.update(self.history,NOW)['open']})
        model.assert_not_called()

    def test_faq_completion_requires_visible_question_answer_structured_answer_and_same_source(self):
        snapshot,proposal,_=self.publication_fixture('existing_faq','/services/workflows/')
        proposal.update(question='業務を始める前に何を確認しますか？',faq_id='step')
        source=snapshot['sources'][0]['url']; key=snapshot['sources'][0]['key']
        path=proposal['path']; answer=proposal['proposal']; question=proposal['question']
        structured={'@type':'FAQPage','mainEntity':[{'@id':ORIGIN+path+'#faq-step','name':question,'acceptedAnswer':{'text':answer}}]}
        def html(entity,links):
            return (f'<link rel="canonical" href="{ORIGIN}{path}"><script type="application/ld+json">{json.dumps(entity)}</script>'
                    f'<main><section><details id="faq-step"><summary>{question}</summary><p>{answer}</p>{links}</details></section></main>')
        self.assertFalse(c.editorial_content_matches(html(structured,''),ORIGIN,path,proposal,{key}))
        links=f'<a href="{source}">原典</a>'
        wrong={**structured,'mainEntity':[{**structured['mainEntity'][0],'acceptedAnswer':{'text':'別の回答'}}]}
        self.assertFalse(c.editorial_content_matches(html(wrong,links),ORIGIN,path,proposal,{key}))
        self.assertTrue(c.editorial_content_matches(html(structured,links),ORIGIN,path,proposal,{key}))
        self.assertFalse(c.editorial_content_matches(html(structured,links),ORIGIN,path,{**proposal,'faq_id':'different'},{key}))
        self.assertTrue(c.editorial_content_matches(html(structured,links),ORIGIN,path,{**proposal,'decision':'new_faq','faq_id':''},{key}))

    def test_new_article_requires_public_route_canonical_and_main_evidence(self):
        snapshot,proposal,review=self.publication_fixture('new_article','/services/workflows/')
        folder=self.folder()
        record=self.ready_record(proposal,review,snapshot)
        path='/articles/new/'
        with patch('site_consistency.routes',side_effect=OSError('未公開')):
            c.reconcile_published_editorial(self.history,ORIGIN,NOW)
        self.assertEqual(json.loads((folder/'status.json').read_text()),record)
        url=snapshot['sources'][0]['url']
        body=f'<link rel="canonical" href="{ORIGIN}{path}"><main><section>{proposal["proposal"]}<a href="{url}">出典</a></section></main>'
        with patch('site_consistency.routes',return_value=['/',path]),patch('public_checks.fetch',return_value=(body.encode(),'text/html',{})):
            c.reconcile_published_editorial(self.history,ORIGIN,NOW)
        self.assertEqual(json.loads((folder/'status.json').read_text())['published_path'],path)

    def test_publications_and_answers_are_judged_only_by_the_evaluation(self):
        self.observed()
        with patch.object(c,'settings',return_value=CONF),patch.object(c,'evaluate_service_answers') as answers, \
                patch('measurements.refresh_search',side_effect=[0,0,0,1]) as measured,patch.object(c,'sync_dashboard',return_value=(self.analysis,True)), \
                patch.object(c,'review_external_sources'),patch.object(c,'improve_day',return_value={'status':'skipped','detail':'見送り'}) as improve_day, \
                patch.object(c,'collect_publications',return_value={'status':'partial'}) as collect,patch.object(c,'review_publications') as review:
            for slot,mode,code in ((7,'routine',0),(13,'routine',0),(19,'routine',0),(13,'routine',1),(19,'supplemental',0)):
                with patch.object(c,'round_capture',return_value={'slot':slot,'mode':mode,'status':'ok','detail':'完了'}):
                    self.assertEqual(c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW.replace(hour=slot),'search-round'),code)
            self.assertEqual(measured.call_count,4)
            for unused in (answers,collect,review):
                unused.assert_not_called()
            measured.side_effect=None;measured.return_value=0
            self.assertEqual(c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW,'search-improve',slot=19),0)
            answers.assert_called_once();collect.assert_called_once()
            self.assertEqual(improve_day.call_args.kwargs['publications'],{'status':'partial'})

    def test_unfinished_observation_is_not_evaluated(self):
        for status in (None,'running'):
            if status:
                self.observed(status)
            with self.subTest(status=status),patch.object(c,'settings',return_value=CONF),patch.object(c,'collect_publications') as collect:
                self.assertEqual(c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW,'search-improve',slot=19),1)
                collect.assert_not_called()

    def test_independent_rejection_is_a_normal_conclusion(self):
        self.observed()
        for status,code in (('updated',0),('skipped',0),('rejected',0),('pending',1),('failed',1)):
            with self.subTest(status=status),patch.object(c,'settings',return_value=CONF),patch('measurements.refresh_search',return_value=0), \
                    patch.object(c,'collect_publications',return_value={}),patch.object(c,'evaluate_service_answers'),patch.object(c,'review_external_sources'), \
                    patch.object(c,'sync_dashboard',return_value=(self.analysis,True)),patch.object(c,'improve_day',return_value={'status':status,'detail':'結果'}):
                self.assertEqual(c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW,'search-improve',slot=19),code)

    def test_changed_observations_are_evaluated_again_without_publishing_twice(self):
        now=NOW.replace(hour=13);day=now.date();given=[]
        runs=[{'date':str(day),'slot':13,'status':'partial','version':'v1','providers':[{'provider':'google','observed':35,'planned':35}]}]
        improvement=self.history/'improvements'/f'{day}-13'/'status.json';improvement.parent.mkdir(parents=True)
        def run(origin,when,**kwargs):
            given.append(kwargs['daily']['observation_version'])
            if not improvement.is_file():
                write_json(improvement,{'status':'updated','path':'/services/','detail':'改善','recommendation_id':'ctr-1','interview_id':'x','observation_version':'v1'})
        def release(*args,**kwargs):
            path=self.history/'releases'/f'{day}-13-daily.json';path.parent.mkdir()
            write_json(path,{'status':'submitted','detail':'送信','pr':'https://example.com/1'})
        def evaluate():
            return c.improve_day(self.path,self.history,self.private,ORIGIN,now,self.analysis,slot=13)
        folder=self.history/'search-cycle'/str(day)/'rounds/13'
        def observe():
            c.refresh_progress(self.path,self.history,ORIGIN,now)
            return json.loads((folder/'status.json').read_text())
        keep=dict.fromkeys(('codex','claude'),{'decision':'keep','reason':'変更の理由は変わらない'})
        with patch.object(c,'practice_snapshot',return_value=[]),patch.object(c,'settings',return_value=CONF),patch.object(c,'visibility_summary',return_value={'index':{}}), \
                patch.object(c,'daily_candidates',return_value=[]),patch.object(c,'summarize',side_effect=lambda *_: {'runs':runs}),patch.object(c,'allowed',return_value=(True,'通常枠')), \
                patch.object(improve,'run',side_effect=run),patch('release.clean_start',return_value=True),patch('release.release',side_effect=release) as published:
            self.assertEqual(evaluate()['status'],'updated')
            write_json(folder/'scheduler.json',{'count':3})
            # 観測の版が同じ間は、終えた評価を開き直さない。
            self.assertEqual(observe()['status'],'updated')
            # 件数が同じでも、結果の中身が変わればもう一度評価する。
            runs=[{**runs[0],'version':'v2'}]
            reopened=observe()
            self.assertEqual((reopened['status'],reopened['recommendation_id'],reopened['interview_id']),('pending',None,None))
            self.assertEqual(json.loads((folder/'scheduler.json').read_text())['count'],0)
            corrected=[{'provider':'claude-web','query':'相談先は？','path':'/services/','slot':slot,'hit':False,'answer':f'{slot}時の回答'} for slot in (7,13)]
            with patch.object(c,'both_ai_json',side_effect=c.AIReviewUnavailable('利用枠')),patch.object(c,'observations',return_value=corrected):
                waiting=evaluate()
            self.assertEqual((waiting['status'],waiting['pending_reason']),('pending',c.open_items.AI_WAIT))
            self.assertEqual(json.loads((improvement.parent/'rereview.json').read_text())['waiting']['version'],'v2')
            with patch.object(c,'both_ai_json',return_value=keep) as judge,patch.object(c,'observations',return_value=corrected):
                result=evaluate()
            self.assertIn('13時の回答',judge.call_args.args[1]);self.assertNotIn('7時の回答',judge.call_args.args[1])
            self.assertEqual((result['status'],result['release']['pr']),('updated','https://example.com/1'))
            self.assertIn('変更を維持します',result['detail'])
            self.assertEqual(observe()['status'],'updated')
            published.assert_called_once()
            # 版を残していない過去の評価は、開き直さない。
            write_json(folder/'status.json',{**result,'rounds':[{key:value for key,value in result['rounds'][0].items() if key!='version'}]})
            self.assertEqual(observe()['status'],'updated')
        self.assertEqual(given,['v1','v2','v2'])
        self.assertEqual(json.loads((improvement.parent/'rereview.json').read_text())['decision'],'keep')

    def test_a_sentence_already_applied_by_editing_is_not_released_again(self):
        now=NOW.replace(hour=13);day=now.date()
        def run(origin,when,**kwargs):
            path=self.history/'improvements'/f'{day}-13'/'status.json';path.parent.mkdir(parents=True,exist_ok=True)
            write_json(path,{'status':'updated','origin':ORIGIN,'path':'/services/','detail':'編集で反映','recommendation_id':'ctr-1'})
            proof=self.history/'search-cycle/publication'/f'{day}-13.json';proof.parent.mkdir(parents=True,exist_ok=True)
            write_json(proof,{'origin':ORIGIN,'path':'/services/','verified_at':now.isoformat()})
        with patch.object(c,'practice_snapshot',return_value=[]),patch.object(c,'settings',return_value=CONF),patch.object(c,'visibility_summary',return_value={'index':{}}), \
                patch.object(c,'daily_candidates',return_value=[]),patch.object(c,'summarize',return_value={'runs':[]}),patch.object(c,'allowed',return_value=(True,'通常枠')), \
                patch.object(improve,'run',side_effect=run),patch('release.clean_start',return_value=True),patch('release.release') as release:
            result=c.improve_day(self.path,self.history,self.private,ORIGIN,now,self.analysis,slot=13)
        release.assert_not_called()
        self.assertEqual((result['status'],result.get('release')),('updated',None))

    def test_a_finished_supplement_is_not_reported_as_waiting_again(self):
        snapshot,proposal,review=self.publication_fixture('existing_faq','/faq/')
        record=self.ready_record({**proposal,'faq_id':'scope','question':'何を頼めますか？'},review,snapshot)
        action=self.history/'operations'/f'action-{NOW.date()}-daily-publication-review-{record["input_version"]}.json'
        def again():
            with patch.object(c,'settings',return_value=CONF),patch.object(c,'allowed',return_value=(True,'許可')),patch.object(c,'reconcile_published_editorial'), \
                    patch.object(c,'publication_pages',return_value={}),patch.object(c,'publication_candidates',return_value=[]):
                return c.review_publications(self.history,self.private,ORIGIN,NOW.replace(hour=22),{**snapshot,'sources':[]},self.analysis,[])
        self.assertEqual(again()['status'],'ready')
        self.assertTrue(action.is_file())
        action.unlink()
        source={'editorial_observed_on':str(NOW.date()),'input_version':record['input_version'],'path':'/faq/','question':'何を頼めますか？'}
        daily_editorial.withdraw_supplement(self.history,source,'2回とも不合格',NOW.replace(hour=22).isoformat())
        self.assertEqual(again()['status'],'ready')
        self.assertFalse(action.exists())

    def test_a_machine_rejected_candidate_waits_in_the_ledger_and_in_the_action(self):
        snapshot,proposal,review=self.publication_fixture()
        pages={'/articles/example/':{'title':'既存記事','content':'現在の説明です。','faq':[]}}
        def run(given,passed):
            with patch.object(c,'settings',return_value=CONF),patch.object(c,'allowed',return_value=(True,'許可')),patch.object(c,'publication_pages',return_value=pages), \
                    patch.object(c,'publication_candidates',return_value=[{'id':'r1','path':'/articles/example/'}]),patch.object(c,'reconcile_published_editorial'), \
                    patch.object(c,'daily_ai_json',side_effect=lambda where,*_,**__:{**review,'passed':passed} if where.name=='review' else given):
                result=c.review_publications(self.history,self.private,ORIGIN,NOW,snapshot,self.analysis,[])
            action,=(json.loads(file.read_text()) for file in (self.history/'operations').glob('action-*.json'))
            opened='editorial:2026-12-19' in {row['key'] for row in c.open_items.update(self.history,NOW)['open']}
            return result['status'],action['status'],opened,bool(insights.daily_publication_candidate([action]))
        unfounded={**proposal,'evidence':[{**proposal['evidence'][0],'quote':'原典のどこにも書かれていない引用の文'}]}
        self.assertEqual(run(unfounded,True),('rejected','waiting',True,True))
        # 独立した検収まで進んだ不合格は、台帳でも施策でも結論とする。
        (self.folder()/'status.json').unlink()
        self.assertEqual(run(proposal,False),('rejected','completed',False,False))

    def test_a_supplement_whose_source_changed_leaves_the_same_conclusion_everywhere(self):
        snapshot,proposal,review=self.publication_fixture('existing_faq','/faq/')
        source=snapshot['sources'][0]
        record={**self.ready_record({**proposal,'faq_id':'scope','question':'何を頼めますか？'},review,snapshot),'evidence':[{**source,'quote':'引用'}]}
        write_json(self.folder()/'status.json',record)
        with patch.object(c,'settings',return_value=CONF),patch.object(c,'allowed',return_value=(True,'許可')),patch.object(c,'reconcile_published_editorial'):
            c.review_publications(self.history,self.private,ORIGIN,NOW,{**snapshot,'sources':[]},self.analysis,[])
        def refresh(digest):
            write_json(self.folder()/'snapshot.json',{'status':'complete','sources':[{**source,'textHash':digest}]})
            with patch.object(c,'summarize',return_value={'runs':[]}):
                ledger=c.refresh_progress(self.path,self.history,ORIGIN,NOW)
            actions=c.open_items.editorial_actions(self.history)
            return 'editorial:2026-12-19' in {row['key'] for row in ledger['open']},bool(insights.daily_publication_candidate(actions)),[row for row in actions if row['status']=='withdrawn']
        self.assertEqual(refresh(source['textHash']),(True,True,[]))
        # 公開を始めた補足は、PRを閉じて公開を終えるまで取り下げを記録しない。
        improvement=self.history/'improvements/2026-12-19-19/status.json';improvement.parent.mkdir(parents=True)
        write_json(improvement,{'status':'updated','path':'/faq/','baseline':{'editorial_observed_on':'2026-12-19','input_version':record['input_version']}})
        self.assertEqual(refresh('changed')[1:],(True,[]))
        release=self.history/'releases/2026-12-19-19-daily.json';release.parent.mkdir()
        write_json(release,{'status':'submitted','resolution':{'status':'supplement_closed'}})
        for _ in range(2):
            opened,waiting,(withdrawn,)=refresh('changed')
            self.assertEqual((opened,waiting,withdrawn['editorial_observed_on'],withdrawn['input_version']),(False,False,'2026-12-19',record['input_version']))
        self.assertEqual([row['resolution'] for row in c.open_items.load(self.history)['resolved'] if row['key']=='editorial:2026-12-19'],['withdrawn'])
        # PRを作っていない補足も、原典が変わった時点で同じ結論にする。
        improvement.unlink();release.unlink()
        for file in (self.history/'operations').glob('*-editorial-*.json'):
            file.unlink()
        ended=lambda: [row['resolution'] for row in c.open_items.load(self.history)['resolved'] if row['key']=='editorial:2026-12-19'][0]
        self.assertEqual(refresh(source['textHash'])[:2],(True,True))
        self.assertEqual((refresh('changed')[:2],ended()),((False,False),'withdrawn'))
        # 公開を確かめた後に原典が変わっても、完了のまま示す。
        action,=(self.history/'operations').glob('*-editorial-*.json')
        saved=json.loads(action.read_text());action.unlink()
        self.assertTrue(refresh(source['textHash'])[0])
        write_json(action,{**saved,'status':'completed','editorial_status':'published'})
        self.assertEqual((refresh('changed')[:2],ended()),((False,False),'done'))

    def test_public_data_is_rewritten_only_from_a_clean_workspace_with_both_ai(self):
        def judged(clean,ready):
            def run(origin,day,**kwargs):
                path=self.history/'improvements'/f'{day}-19'/'status.json';path.parent.mkdir(parents=True,exist_ok=True)
                write_json(path,{'status':'pending','detail':kwargs['daily']['hold'] or '判断可'})
            with patch.object(c,'practice_snapshot',return_value=[]),patch.object(c,'settings',return_value=CONF),patch.object(c,'visibility_summary',return_value={'index':{}}), \
                    patch.object(c,'daily_candidates',return_value=[]),patch.object(c,'summarize',return_value={'runs':[]}),patch.object(c,'allowed',return_value=(ready,'枠')), \
                    patch.object(improve,'run',side_effect=run) as actual,patch('release.clean_start',return_value=clean):
                detail=c.improve_day(self.path,self.history,self.private,ORIGIN,NOW,self.analysis,slot=19)['detail']
            return actual.call_args.kwargs['prepare_only'],detail
        self.assertEqual(judged(True,True),(False,'判断可'))
        for clean,ready,word in ((False,True,'未処理の変更'),(True,False,'利用枠')):
            held,detail=judged(clean,ready)
            self.assertTrue(held);self.assertIn(word,detail)

    def test_service_answers_wait_until_both_ai_are_available(self):
        def ask():
            with patch.object(c,'round_records',return_value=[]),patch('aio_observations.questions',return_value={}), \
                    patch.object(c.brand_service_review,'review_day') as run,patch.object(c.brand_service_review,'confirm_cited_sources'),patch.object(c.brand_service_review,'confirm_sources'):
                c.evaluate_service_answers(self.path,self.history,ORIGIN,NOW,CONF)
            return run.call_args.args[5]
        with patch.object(c,'allowed',side_effect=lambda provider,config:(provider=='codex','枠')),patch.object(c,'daily_ai_json') as ai:
            with self.assertRaises(c.AIReviewUnavailable):
                ask()(self.path/'評価','資料',{})
            ai.assert_not_called()
        with patch.object(c,'allowed',return_value=(True,'枠')),patch.object(c,'daily_ai_json',side_effect=lambda *_,provider: {'by':provider}):
            self.assertEqual(ask()(self.path/'評価','資料',{}),{'codex':{'by':'codex'},'claude':{'by':'claude'}})

    def test_editorial_unavailable_does_not_block_existing_daily_seo_review(self):
        def run(origin,day,**kwargs):
            path=self.history/'improvements'/f'{day}-19'/'status.json'
            path.parent.mkdir(parents=True,exist_ok=True)
            write_json(path,{'status':'skipped','detail':'既存SEO判断完了'})
        with patch.object(c,'practice_snapshot',return_value=[]),patch.object(c,'settings',return_value=CONF), \
                patch.object(c,'visibility_summary',return_value={'index':{}}),patch.object(c,'daily_candidates',return_value=[]), \
                patch.object(c,'summarize',return_value={'runs':[]}),patch.object(c,'allowed',return_value=(True,'通常枠')), \
                patch.object(c,'review_publications',side_effect=sqlite3.Error('db')) as review,patch.object(improve,'run',side_effect=run) as actual, \
                patch('release.clean_start',return_value=True):
            result=c.improve_day(self.path,self.history,self.private,ORIGIN,NOW,self.analysis,slot=19,publications={'status':'partial'})
            self.assertEqual(result['status'],'skipped')
            self.assertEqual(result['editorial']['status'],'pending')
            again=c.improve_day(self.path,self.history,self.private,ORIGIN,NOW.replace(hour=22),self.analysis,slot=19,publications={'status':'partial'})
            self.assertEqual(again['status'],'skipped')
            self.assertEqual(actual.call_count,1)
            self.assertEqual(review.call_count,2)

    def test_generation_switches_provider_only_when_not_designated(self):
        from weekly_readings import AIReviewExecutionError
        reply=SimpleNamespace(returncode=0,stdout='{"structured_output":{"decision":"skip"}}')
        with patch.object(c,'allowed',return_value=(True,'確認済み')),patch('weekly_readings.ai_json',side_effect=AIReviewExecutionError('失敗')), \
                patch.object(c.subprocess,'run',return_value=reply) as claude:
            self.assertEqual(c.daily_ai_json(self.path/'switch','public',{},CONF),{'decision':'skip'})
            self.assertEqual(json.loads((self.path/'switch/provider.json').read_text())['provider'],'claude')
            # 独立検収で担当を指定したときは、別のAIで代用しない。
            with self.assertRaises(AIReviewExecutionError):
                c.daily_ai_json(self.path/'fixed','public',{},CONF,provider='codex')
            self.assertEqual(claude.call_count,1)
        with patch.object(c,'allowed',side_effect=[(True,'確認済み'),(False,'上限')]), \
                patch('weekly_readings.ai_json',side_effect=AIReviewExecutionError('元の失敗')),self.assertRaisesRegex(AIReviewExecutionError,'元の失敗'):
            c.daily_ai_json(self.path/'none','public',{},CONF)

    def test_public_copy_is_reviewed_by_the_other_ai(self):
        generate=c.independent_generator(CONF)
        for author,reviewer in (('codex','claude'),('claude','codex')):
            run=self.path/author
            (run/'draft').mkdir(parents=True)
            write_json(run/'draft/provider.json',{'provider':author})
            with patch.object(c,'daily_ai_json',return_value={}) as ai:
                generate(run/'draft','案',{})
                self.assertNotIn('provider',ai.call_args.kwargs)
                generate(run/'review','評価',{})
                self.assertEqual(ai.call_args.kwargs['provider'],reviewer)
        with patch.object(c,'daily_ai_json') as ai,self.assertRaisesRegex(ValueError,'独立した評価'):
            generate(self.path/'unknown/review','評価',{})
        ai.assert_not_called()

    def test_both_ai_results_are_required(self):
        with patch.object(c,'daily_ai_json',side_effect=lambda where,*_,provider: {'by':provider,'at':where.name}):
            self.assertEqual(c.both_ai_json(self.path,'資料',{},CONF),{name:{'by':name,'at':name} for name in ('codex','claude')})
        def one_fails(where,*_,provider):
            if provider=='claude': raise ValueError('上限')
            return {}
        with patch.object(c,'daily_ai_json',side_effect=one_fails),self.assertRaisesRegex(ValueError,'上限'):
            c.both_ai_json(self.path,'資料',{},CONF)
        for ready in ((True,False),(False,True)):
            with patch.object(c,'allowed',side_effect=[(value,'') for value in ready]):
                self.assertFalse(c.both_ready(CONF))
        with patch.object(c,'allowed',return_value=(True,'')):
            self.assertTrue(c.both_ready(CONF))
            self.assertFalse(c.both_ready({**CONF,'subscription_only':False}))

    def test_external_review_failure_does_not_stop_the_other_review(self):
        found={'inspected_now':1,'inspected_total':1,'waiting':0,'traits':[]}
        refresh=patch.object(c.search_practices,'refresh',return_value={'a':{'read_at':'2026-12-24','error':None}})
        practices=patch.object(c.search_practices,'review',side_effect=ValueError('回答不正'))
        refresh,practices=refresh.start(),practices.start()
        self.addCleanup(patch.stopall)
        # 公開ページや掲載先へは、テストから通信しない。
        with patch.object(c,'allowed',return_value=(True,'')),patch.object(c,'summarize',side_effect=OSError('記録なし')), \
                patch.object(c.external_profiles,'check',return_value={'items':[]}),patch.object(c,'publication_pages',return_value={'/':{'title':'トップ'}}), \
                patch('cloudflare_review.review_changes',return_value={'a':'planned'}) as cloudflare:
            c.review_external_sources(self.path,self.history,ORIGIN,NOW,13,CONF)
            self.assertEqual(cloudflare.call_args.args[-1],self.history/'cloudflare-updates/reviews'/NOW.date().isoformat()/'13')
        # AIの利用枠がない回でも、AIを使わない掲載の照合は続ける。
        with patch.object(c,'allowed',return_value=(False,'')),patch('cloudflare_review.review_changes') as cloudflare, \
                patch.object(c.external_profiles,'check',return_value={'items':[{'status':'matched'}]}) as profiles, \
                patch.object(c,'summarize',return_value={'competitor_candidates':['候補']}),patch.object(c,'publication_pages',return_value={'/':{}}), \
                patch.object(c.ranking_pages,'review',return_value=found) as pages,patch.object(c.ranking_pages,'judge_fit') as fit:
            c.review_external_sources(self.path,self.history,ORIGIN,NOW,19,CONF)
            pages.assert_called_once_with(self.history,ORIGIN,NOW,['候補'],{'/':{}},refetch=True)
            fit.assert_not_called()
            cloudflare.assert_not_called()
            # 検索技術の情報源の確認は続け、両AIの判断だけを次の回へ残す。
            self.assertEqual((refresh.call_count,practices.call_count),(2,1))
            profiles.assert_called_once_with(self.path,self.history,ORIGIN,NOW)
        result={'sources':[1],'unavailable':[],'retry':[],'adoptions':[]}
        refresh.side_effect=OSError('保存できない')
        with patch.object(c,'allowed',return_value=(True,'')),patch.object(c,'summarize',return_value={}),patch.object(c,'observations',return_value=[]), \
                patch.object(c,'publication_pages',return_value={'/':{'title':'トップ'}}) as pages,patch('competitor_review.review_round',return_value=result) as review, \
                patch.object(c.ranking_pages,'review',return_value=found),patch.object(c.ranking_pages,'judge_fit',side_effect=ValueError('回答不正')) as fit, \
                patch.object(c.daily_top_pages,'review',side_effect=ValueError('読めるページなし')) as top, \
                patch.object(c.external_profiles,'check',return_value={'items':[]}),patch('cloudflare_review.review_changes',return_value={}):
            c.review_external_sources(self.path,self.history,ORIGIN,NOW,19,CONF)
            # 適合の判定に失敗しても、他社原文の照合は続ける。公開ページの取得は1回だけ。
            fit.assert_called_once()
            top.assert_called_once()
            self.assertEqual(practices.call_args.args[-1],{'/':'トップ'})
            self.assertEqual(review.call_args.args[-1].name,'19')
            pages.assert_called_once()

    def test_after_the_search_stopped_only_pages_chosen_by_the_owner_are_read(self):
        now=datetime(2026,12,28,11,5,tzinfo=c.JST)
        found={'inspected_now':0,'inspected_total':1,'waiting':0,'traits':[]}
        for chosen in ([],[{'url':'https://example.com/'}]):
            with patch.object(c,'allowed',return_value=(True,'')),patch.object(c,'summarize',return_value={'competitor_candidates':['自動検索の一覧']}), \
                    patch.object(c,'publication_pages',return_value={'/':{'title':'トップ'}}),patch('competitor_review.review_round') as review, \
                    patch.object(c.ranking_pages,'ranked_candidates',return_value=[]) as ranked, \
                    patch.object(c.ranking_pages,'review',return_value=found) as pages,patch.object(c.ranking_pages,'judge_fit',return_value={}), \
                    patch.object(c.daily_top_pages,'chosen',return_value=chosen),patch.object(c.daily_top_pages,'review',side_effect=ValueError('確認はここまで')) as top, \
                    patch.object(c.external_profiles,'check',return_value={'items':[]}),patch('cloudflare_review.review_changes',return_value={}), \
                    patch.object(c.search_practices,'refresh',return_value={}),patch.object(c.search_practices,'review',return_value={}):
                c.review_external_sources(self.path,self.history,ORIGIN,now,11,CONF)
            review.assert_not_called()
            self.assertEqual((ranked.call_args.args[-1],pages.call_args.kwargs['refetch']),(False,False))
            self.assertEqual((top.call_args.args[2],top.call_args.kwargs['requested']),(chosen,len(chosen)))

    def test_top_pages_are_analysed_before_the_improvement_that_uses_them(self):
        self.observed()
        order=[]
        with patch.object(c,'settings',return_value=CONF),patch.object(c,'sync_dashboard',return_value=(self.analysis,True)), \
                patch.object(c,'collect_publications',return_value={}),patch.object(c,'evaluate_service_answers'),patch('measurements.refresh_search',return_value=0), \
                patch.object(c,'review_external_sources',side_effect=lambda *args: order.append('分析')), \
                patch.object(c,'improve_day',side_effect=lambda *args,**kwargs: order.append('改善') or {'status':'skipped','detail':'見送り'}):
            c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW,'search-improve',slot=19,no_sync=True)
        self.assertEqual(order,['分析','改善'])

    def test_failed_round_is_retried_and_finished_round_is_not(self):
        outcomes=iter((ValueError('一時的な失敗'),None))
        def run(origin,day,**kwargs):
            self.assertEqual(kwargs['daily']['slot'],13)
            error=next(outcomes)
            if error: raise error
            path=self.history/'improvements'/f'{day}-13'/'status.json'
            path.parent.mkdir(parents=True,exist_ok=True)
            write_json(path,{'status':'skipped','detail':'根拠を確認して見送り'})
        with patch.object(c,'practice_snapshot',return_value=[]),patch.object(c,'settings',return_value=CONF), \
                patch.object(c,'visibility_summary',return_value={'index':{}}),patch.object(c,'daily_candidates',return_value=[]), \
                patch.object(c,'summarize',return_value={'runs':[]}),patch.object(c,'allowed',return_value=(True,'通常枠')), \
                patch.object(improve,'run',side_effect=run) as actual,patch('release.clean_start',return_value=True):
            call=lambda: c.improve_day(self.path,self.history,self.private,ORIGIN,NOW.replace(hour=13),self.analysis,slot=13)['status']
            self.assertEqual([call(),call(),call()],['failed','skipped','skipped'])
            self.assertEqual(actual.call_count,2)

    def test_progress_error_keeps_previous_ledger_and_does_not_stop(self):
        ledger=self.history/'search-cycle'/c.open_items.FILE
        ledger.parent.mkdir(parents=True,exist_ok=True)
        ledger.write_text('{"open":["前回"]}')
        with patch.object(c,'summarize',side_effect=ValueError('壊れた記録')):
            self.assertIsNone(c.refresh_progress(self.path,self.history,ORIGIN,NOW))
        self.assertEqual(ledger.read_text(),'{"open":["前回"]}')

if __name__=='__main__':
    unittest.main()
