import io
import json
from pathlib import Path
import struct
import subprocess
from contextlib import redirect_stdout, redirect_stderr
import importlib.util
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

import chrome_observation as bridge


class ChromeObservationTest(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        (self.root/'jobs').mkdir()
        self.account='work@example.com'
        self.extension_origin='chrome-extension://test/'
        bridge.write(self.root/'config.json',{'account':self.account,'extension_origin':self.extension_origin})
        self.job=self.root/'jobs'/uuid4().hex
        self.job.mkdir()
        bridge.write(self.job/'request.json',{'provider':'google-incognito','texts':['明石 AI','兵庫 AI'],'expires':500})
        bridge.write(self.job/'state.json',{'status':'pending','records':[],'claim':None})

    def message(self, action, now=1, **kwargs):
        return bridge.handle(self.root,{'action':action,'account':self.account,**kwargs},now=now)

    def result(self, task, result, now=2):
        return self.message('result',now=now,job=task['job'],token=task['token'],result=result)

    def test_wrong_profile_cannot_claim_or_send(self):
        self.assertIn('error',self.message('poll',account='other@example.com'))
        task=self.message('poll')['task']
        self.assertEqual(task['text'],'明石 AI')
        self.assertIn('error',self.message('result',job=task['job'],token=task['token'],account='other@example.com',result={}))
        self.assertEqual(self.message('poll'),{})
        self.assertIn('error',self.message('result',job='../config.json',token=task['token'],result={}))

    def test_leases_preserve_success_and_do_not_duplicate(self):
        task=self.message('poll')['task']
        first={'accountConfirmed':True,'results':[{'title':'公式','url':'https://senpai-lab.com/'}]}
        self.assertTrue(self.result(task,first)['ok'])
        self.assertIn('error',self.result(task,first))
        second=self.message('poll',now=3)['task']
        self.assertEqual(second['text'],'兵庫 AI')
        self.assertTrue(self.result(second,{'error':'本人確認'},now=4)['ok'])
        state=bridge.read(self.job/'state.json')
        self.assertEqual(state['records'],[{**first,'captured_at':2}])
        self.assertEqual(state['status'],'partial')
        self.assertNotIn('task',self.message('poll',now=5))

    def test_unconfirmed_location_skips_one_word_but_stops_after_two_in_a_row(self):
        def run(provider, results):
            bridge.write(self.job/'request.json',{'provider':provider,'texts':['語A','語B','語C','語D'],'expires':500})
            bridge.write(self.job/'state.json',{'status':'pending','records':[],'claim':None})
            for number, result in enumerate(results):
                task=self.message('poll',now=number*2+1).get('task')
                if not task:
                    break
                self.result(task,result,now=number*2+2)
            return bridge.read(self.job/'state.json')
        good={'signedOut':True,'results':[{'title':'公式','url':'https://senpai-lab.com/'}]}
        bad={'error':bridge.LOCATION_UNCONFIRMED,'diagnostic':'location-unconfirmed'}
        state=run('google-incognito-tokyo',[bad,good,bad,good])
        self.assertEqual([bool(row.get('error')) for row in state['records']],[True,False,True,False])
        self.assertEqual((state['status'],state['detail']),('partial','一部の検索語は東京のデバイス位置情報が未確認です'))
        state=run('google-incognito-tokyo',[good,bad,bad,good])
        self.assertEqual((state['status'],len(state['records'])),('partial',2))
        self.assertEqual(state['failure_diagnostic'],'location-unconfirmed')
        # 場所を指定しない検索と、本人確認の画面では続行しない。
        self.assertEqual(run('google-incognito',[bad,good])['records'],[])
        self.assertEqual(run('google-incognito-tokyo',[{'error':'ログイン・本人確認が必要'},good])['records'],[])
        # 位置の更新中に本人確認へ移ったときも、同じ診断名だけを理由に次の語を検索しない。
        blocked=run('google-incognito-tokyo',[{'error':'検索サービスが本人確認またはアクセス制限を要求しています','diagnostic':'location-unconfirmed'},good])
        self.assertEqual((blocked['records'],blocked['detail']),([],'検索サービスが本人確認またはアクセス制限を要求しています'))
        self.assertIn(bridge.LOCATION_UNCONFIRMED,(Path(bridge.__file__).parent/'chrome-observation-extension/worker.js').read_text(encoding='utf-8'))

    def test_unconfirmed_bing_results_skip_one_word_but_stop_after_two_in_a_row(self):
        good={'signedOut':True,'results':[{'title':'公式','url':'https://senpai-lab.com/'}]}
        def run(provider, results):
            bridge.write(self.job/'request.json',{'provider':provider,'texts':['語A','語B','語C','語D'],'expires':500})
            bridge.write(self.job/'state.json',{'status':'pending','records':[],'claim':None})
            for number, result in enumerate(results):
                task=self.message('poll',now=number*2+1).get('task')
                if not task:
                    break
                self.result(task,result,now=number*2+2)
            return bridge.read(self.job/'state.json')
        for diagnostic in ('search-results-unconfirmed','search-results-hidden'):
            bad={'error':bridge.RESULTS_UNCONFIRMED,'diagnostic':diagnostic}
            state=run('bing',[bad,good,bad,good])
            self.assertEqual([bool(row.get('error')) for row in state['records']],[True,False,True,False])
            self.assertEqual((state['status'],state['detail']),('partial','一部の検索語は検索表示が未確認です'))
            self.assertEqual(len(run('bing',[good,bad,bad,good])['records']),2)
            self.assertEqual(run('google-incognito',[bad,good])['records'],[])
        # ログイン状態を確認できない画面と本人確認では、次の語へ進まない。
        self.assertEqual(run('bing',[{'error':bridge.RESULTS_UNCONFIRMED,'diagnostic':'session-unconfirmed'},good])['records'],[])
        self.assertEqual(run('bing',[{'error':'ログイン・本人確認が必要','diagnostic':'search-results-unconfirmed'},good])['records'],[])
        self.assertIn(f"'{bridge.RESULTS_UNCONFIRMED}'",(Path(bridge.__file__).parent/'chrome-observation-extension/worker.js').read_text(encoding='utf-8'))

    def test_signed_in_google_search_is_no_longer_accepted(self):
        self.assertNotIn('google',bridge.PROVIDERS)

    def test_no_source_on_one_question_does_not_hide_following_question(self):
        bridge.write(self.job/'request.json',{'provider':'gemini-web','texts':['質問A','質問B'],'expires':500})
        first=self.message('poll')['task']
        self.assertTrue(self.result(first,{'error':bridge.NO_SOURCE})['ok'])
        second=self.message('poll',now=3)['task']
        self.assertEqual(second['text'],'質問B')
        self.assertTrue(self.result(second,{'text':'根拠付き回答','searchVisible':True,'links':['https://example.com/']},now=4)['ok'])
        state=bridge.read(self.job/'state.json')
        self.assertEqual(state['status'],'partial')
        self.assertEqual(state['records'][0]['error'],bridge.NO_SOURCE)
        self.assertEqual(state['records'][1]['text'],'根拠付き回答')

    def test_no_source_twice_does_not_discard_remaining_questions(self):
        bridge.write(self.job/'request.json',{'provider':'gemini-web','texts':['質問A','質問B','質問C'],'expires':500})
        first=self.message('poll')['task']
        self.result(first,{'error':bridge.NO_SOURCE,'diagnostic':'search-and-citation-unconfirmed'})
        second=self.message('poll',now=3)['task']
        self.result(second,{'error':bridge.NO_SOURCE,'diagnostic':'citation-links-unconfirmed'},now=4)
        third = self.message('poll',now=5)['task']
        self.assertEqual(third['text'], '質問C')
        self.result(third, {'text': '根拠付き回答', 'searchVisible': True, 'links': ['https://example.com/']}, now=6)
        state=bridge.read(self.job/'state.json')
        self.assertEqual(state['status'],'partial')
        self.assertEqual(len(state['records']),3)
        self.assertEqual(state['records'][2]['text'], '根拠付き回答')
        self.assertEqual(bridge.failure_diagnostics(state), '1問目: Web検索表示・引用元URLとも未確認、2問目: 引用元URL未確認')

    def test_answer_completion_failure_keeps_later_question_and_stops_on_login(self):
        bridge.write(self.job/'request.json',{'provider':'chatgpt-web','texts':['質問A','質問B','質問C','質問D'],'expires':500})
        task = self.message('poll')['task']
        self.result(task, {'error': '検索結果の回答完了または出典URLを確認できません',
                           'diagnostic': 'answer-completion-unconfirmed', 'text': '非確定の回答'})
        task = self.message('poll', now=3)['task']
        self.assertEqual(task['text'], '質問B')
        self.result(task, {'text': '根拠付き回答', 'searchVisible': True, 'links': ['https://example.com/']}, now=4)
        task = self.message('poll', now=5)['task']
        self.result(task, {'error':'ログイン・本人確認が必要', 'diagnostic': 'answer-unconfirmed'}, now=6)
        self.assertEqual(self.message('poll', now=7), {})
        state = bridge.read(self.job/'state.json')
        self.assertEqual(state['records'][1]['text'], '根拠付き回答')
        self.assertNotIn('非確定の回答', json.dumps(state, ensure_ascii=False))
        self.assertEqual(state['status'], 'partial')

    def test_stage_details_survive_failed_observations_without_sensitive_fields(self):
        results = [
            {'error': bridge.NO_SOURCE, 'diagnostic': 'search-display-unconfirmed', 'text': '保存してはいけない回答'},
            {'text': '確認済み回答', 'links': ['https://example.com/'], 'searchVisible': True},
            {'error': '検索結果の回答完了または出典URLを確認できません', 'diagnostic': 'answer-completion-unconfirmed'},
        ]
        def poll(seconds):
            task = self.message('poll', now=bridge.time()).get('task')
            if task:
                self.result(task, results.pop(0), now=bridge.time())
        with patch.object(bridge, 'sleep', side_effect=poll):
            state = bridge.run_request(self.root, 'chatgpt-web', ['質問A', '質問B', '質問C'], 60, lambda rows: None)
        self.assertEqual(state['status'], 'partial')
        self.assertEqual(len(state['records']), 3)
        self.assertEqual(state['records'][0]['error'], bridge.NO_SOURCE)
        self.assertEqual(state['records'][0]['diagnostic'], 'search-display-unconfirmed')
        self.assertEqual(state['records'][1]['text'], '確認済み回答')
        self.assertIn('1問目: Web検索表示未確認', state['detail'])
        self.assertIn('3問目: 回答生成完了・安定確認未達', state['detail'])
        self.assertNotIn('保存してはいけない回答', json.dumps(state, ensure_ascii=False))

    def test_only_fixed_diagnostic_codes_are_saved(self):
        bridge.write(self.job/'request.json', {'provider': 'gemini-web', 'texts': ['質問A', '質問B'], 'expires': 500})
        task = self.message('poll')['task']
        self.result(task, {'error': bridge.NO_SOURCE, 'diagnostic': 'private email@example.com'})
        second = self.message('poll', now=3)['task']
        self.result(second, {'error': bridge.NO_SOURCE, 'diagnostic': ['secret']}, now=4)
        state = bridge.read(self.job/'state.json')
        self.assertEqual(state['status'], 'partial')
        self.assertIn('未確認', state['detail'])
        self.assertEqual(bridge.failure_diagnostics(state), '')
        self.assertNotIn('diagnostic', state['records'][0])
        self.assertNotIn('private email@example.com', json.dumps(state))

    def test_browser_worker_stage_regressions(self):
        script = Path(__file__).with_name('chrome-observation-extension') / 'worker.test.mjs'
        run = subprocess.run(['node', '--test', str(script)], capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_expired_claim_stops_instead_of_resending(self):
        task=self.message('poll')['task']
        self.assertNotIn('task',self.message('poll',now=bridge.ROW_LEASE+2))
        self.assertEqual(bridge.read(self.job/'state.json')['status'],'partial')
        self.assertIn('error',self.result(task,{},now=bridge.ROW_LEASE+3))

    def test_native_protocol_requires_extension_origin(self):
        request=bridge.read(self.job/'request.json')
        request['expires']=bridge.time()+500
        bridge.write(self.job/'request.json',request)
        payload=json.dumps({'action':'poll','account':self.account}).encode()
        inp=io.BytesIO(struct.pack('=I',len(payload))+payload)
        out=io.BytesIO()
        self.assertEqual(bridge.native_main(self.root,'chrome-extension://other/',inp,out),1)
        self.assertEqual(out.getvalue(),b'')
        self.assertEqual(bridge.native_main(self.root,self.extension_origin,inp,out),0)
        length=struct.unpack('=I',out.getvalue()[:4])[0]
        self.assertEqual(length,len(out.getvalue()[4:]))
        self.assertIn('task',json.loads(out.getvalue()[4:]))

    def test_native_invalid_frames_and_messages_are_rejected(self):
        for payload in (b'', struct.pack('=I',1024*1024+1), struct.pack('=I',10)+b'{}'):
            self.assertEqual(bridge.native_main(self.root,self.extension_origin,io.BytesIO(payload),io.BytesIO()),1)
        malformed=b'{'
        out=io.BytesIO()
        self.assertEqual(bridge.native_main(self.root,self.extension_origin,io.BytesIO(struct.pack('=I',1)+malformed),out),0)
        self.assertIn('error',json.loads(out.getvalue()[4:]))
        self.assertIn('error',bridge.handle(self.root,None))
        self.assertIn('error',bridge.handle(self.root,{'action':'poll'}))
        self.assertIn('error',self.message('unknown'))
        task=self.message('poll')['task']
        self.assertIn('error',self.result(task,[]))

    def test_all_rows_can_complete(self):
        first=self.message('poll')['task']
        self.assertTrue(self.result(first,{'first':1})['ok'])
        second=self.message('poll',now=3)['task']
        self.assertTrue(self.result(second,{'second':2},now=4)['ok'])
        state=bridge.read(self.job/'state.json')
        self.assertEqual(state['status'],'ok')
        self.assertEqual(len(state['records']),2)
        self.assertEqual(self.message('poll',now=5),{})

    def test_expired_request_and_invalid_queue_entries(self):
        (self.root/'jobs'/'unexpected').mkdir()
        self.assertEqual(self.message('poll',now=600),{})
        self.assertEqual(bridge.read(self.job/'state.json')['status'],'partial')
        self.assertEqual(bridge.read(self.root/'missing','default'),'default')

    def test_request_runs_and_checkpoints_through_host(self):
        captured=[]
        # 待機処理のたびにホストの1行取得・返却を再現する。
        def poll(seconds):
            task=self.message('poll',now=bridge.time()).get('task')
            if task:
                self.result(task,{'text':task['text']},now=bridge.time())
        with patch.object(bridge,'sleep',side_effect=poll):
            state=bridge.run_request(self.root,'google-incognito',['明石 AI','兵庫 AI'],60,lambda rows: captured.append(list(rows)))
        self.assertEqual(state['status'],'ok')
        self.assertEqual(len(captured),2)
        self.assertEqual([row['text'] for row in captured[-1]],['明石 AI','兵庫 AI'])
        self.assertTrue(all(row['captured_at'] for row in captured[-1]))
        self.assertEqual(list((self.root/'jobs').iterdir()),[self.job])
        self.assertEqual(bridge.run_request(self.root,'google-incognito',[],5,captured.append)['status'],'ok')

    def test_request_times_out_without_browser_or_with_live_heartbeat(self):
        for heartbeat in (False,True):
            with self.subTest(heartbeat=heartbeat):
                clock=[1000]
                def wait(seconds):
                    clock[0]+=46
                    if heartbeat:
                        bridge.write(self.root/'heartbeat.json',{'at':clock[0]})
                with patch.object(bridge,'time',side_effect=lambda:clock[0]), patch.object(bridge,'sleep',side_effect=wait):
                    state=bridge.run_request(self.root,'google-incognito',['明石 AI'],100,lambda rows:None)
                self.assertEqual(state['status'],'partial')
                self.assertIn('期限' if heartbeat else '接続',state['detail'])

    def test_long_answer_is_not_mistaken_for_a_lost_connection(self):
        """1問に45秒以上かかっても、回答が届いた直後の確認で接続切れにしない。"""
        clock=[1000]
        tasks=[]
        def wait(seconds):
            # 1問ごとに、受け取り→長い回答→結果の返送→（次の受け取りの前に）接続の確認、の順に進む。
            tasks.append(self.message('poll',now=clock[0],build='1.4.0-aaaaaaaaaaaa')['task'])
            clock[0]+=100
            self.assertTrue(self.result(tasks[-1],{'text':'回答'},now=clock[0])['ok'])
            self.assertEqual(bridge.read(self.root/'heartbeat.json')['build'],'1.4.0-aaaaaaaaaaaa')
        (self.job/'request.json').unlink()
        with patch.object(bridge,'time',side_effect=lambda:clock[0]), patch.object(bridge,'sleep',side_effect=wait):
            state=bridge.run_request(self.root,'claude-web',['質問A','質問B','質問C'],1000,lambda rows:None)
        self.assertEqual((state['status'],len(state['records'])),('ok',3),state['detail'])

    def test_connection_lost_after_an_answer_is_still_detected(self):
        """結果を返した後に接続が途絶えた場合は、これまでどおり45秒で止める。"""
        clock=[1000]
        def wait(seconds):
            if clock[0]==1000:
                task=self.message('poll',now=clock[0])['task']
                clock[0]+=100
                self.assertTrue(self.result(task,{'text':'回答'},now=clock[0])['ok'])
            else:
                clock[0]+=10
        (self.job/'request.json').unlink()
        with patch.object(bridge,'time',side_effect=lambda:clock[0]), patch.object(bridge,'sleep',side_effect=wait):
            state=bridge.run_request(self.root,'claude-web',['質問A','質問B'],1000,lambda rows:None)
        self.assertEqual((state['status'],len(state['records'])),('partial',1))
        self.assertIn('接続を確認できません',state['detail'])
        self.assertLessEqual(clock[0],1160)

    def test_rejected_result_does_not_count_as_a_connection(self):
        self.message('poll',now=1)
        self.assertIn('error',self.message('result',now=90,job=self.job.name,token='別の照合ID',result={'text':'回答'}))
        self.assertEqual(bridge.read(self.root/'heartbeat.json')['at'],1)

    def test_next_request_waits_while_the_previous_question_is_still_running(self):
        """期限で打ち切った質問が拡張側で続いている間、次の媒体を接続切れにしない。"""
        for finishes in (True,False):
            with self.subTest(finishes=finishes):
                clock=[1000]
                claimed=[]
                def first(seconds):
                    if not claimed:
                        claimed.append(self.message('poll',now=clock[0])['task'])
                    clock[0]+=60
                (self.job/'request.json').unlink(missing_ok=True)
                with patch.object(bridge,'time',side_effect=lambda:clock[0]), patch.object(bridge,'sleep',side_effect=first):
                    state=bridge.run_request(self.root,'grok-web',['質問A'],50,lambda rows:None)
                self.assertIn('期限',state['detail'])
                begun=clock[0]
                def second(seconds):
                    clock[0]+=60
                    if finishes and clock[0]>=begun+120:
                        task=self.message('poll',now=clock[0])['task']
                        self.assertTrue(self.result(task,{'text':'回答'},now=clock[0])['ok'])
                with patch.object(bridge,'time',side_effect=lambda:clock[0]), patch.object(bridge,'sleep',side_effect=second):
                    state=bridge.run_request(self.root,'claude-web',['質問B'],1000,lambda rows:None)
                self.assertEqual(state['status'],'ok' if finishes else 'partial',state['detail'])
                if not finishes:
                    self.assertIn('接続を確認できません',state['detail'])
                    self.assertLessEqual(clock[0]-1000,bridge.ROW_LEASE+60)

    def test_request_expired_claim_returns_early(self):
        clock=[1000]
        def wait(seconds):
            task=self.message('poll',now=clock[0]).get('task')
            self.assertIsNotNone(task)
            clock[0]+=bridge.ROW_LEASE+1
        with patch.object(bridge,'time',side_effect=lambda:clock[0]),patch.object(bridge,'sleep',side_effect=wait):
            state=bridge.run_request(self.root,'google-incognito',['明石 AI'],1000,lambda rows:None)
        self.assertEqual(state['status'],'partial')
        self.assertIn('中断',state['detail'])
        self.assertLess(clock[0],2000)

    def test_install_reuses_extension_id_and_limits_origin(self):
        path=Path(__file__).with_name('install-chrome-observation.py')
        spec=importlib.util.spec_from_file_location('install_chrome',path)
        installer=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        host_dir=self.root/'chrome/NativeMessagingHosts'
        root=self.root/'setup'
        extension,first=installer.install(root,self.account,host_dir)
        _,second=installer.install(root,self.account,host_dir)
        self.assertEqual(first,second)
        manifest=bridge.read(extension/'manifest.json')
        self.assertNotIn('cookies',manifest['permissions'])
        self.assertNotIn('<all_urls>',manifest['host_permissions'])
        self.assertTrue({'https://www.bing.com/*','https://copilot.microsoft.com/*','https://copilot.com/*'} <= set(manifest['host_permissions']))
        # 観測する媒体の画面だけを開ける。観測をやめた媒体と、ログインしたGoogle検索は受け付けない。
        self.assertTrue({'https://chatgpt.com/*','https://gemini.google.com/*','https://claude.ai/*','https://grok.com/*'} <= set(manifest['host_permissions']))
        self.assertFalse({'copilot-web','google'} & bridge.PROVIDERS)
        config=bridge.read(root/'config.json')
        host=bridge.read(host_dir/(bridge.HOST+'.json'))
        self.assertEqual(host['allowed_origins'],[config['extension_origin']])
        self.assertTrue(Path(host['path']).is_file())
        # CLI入力はローカルに保存。再設定時も同一IDを使う。
        with patch.object(installer.Path,'home',return_value=self.root),patch('sys.argv',['install','--account',self.account]), redirect_stdout(io.StringIO()):
            installer.main()
        with patch('sys.argv',['install','--account','invalid']),redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                installer.main()


    def install_extension(self, **changes):
        """現在のソースから導入した状態を作り、必要な項目だけ旧版に変える。"""
        folder = self.root / 'extension'
        folder.mkdir(exist_ok=True)
        worker, manifest = bridge.extension_files('PUBLICKEY')
        bridge.write_extension(folder, worker, {**manifest, **changes})
        return folder, manifest['version_name']

    def test_extension_files_follow_source_and_keep_permission_changes_manual(self):
        self.assertFalse(bridge.sync_extension(self.root))  # 未導入なら作らない
        self.assertFalse((self.root / 'extension').exists())
        folder, current = self.install_extension(version_name='1.1.1')
        (folder / 'worker.js').write_text('// 旧版')
        self.assertRegex(current, bridge.BUILD)
        self.assertTrue(bridge.sync_extension(self.root))
        self.assertEqual((folder / 'worker.js').read_text(), (bridge.EXTENSION_SOURCE / 'worker.js').read_text())
        installed = bridge.read(folder / 'manifest.json')
        self.assertEqual((installed['key'], installed['version_name']), ('PUBLICKEY', current))
        self.assertEqual({path.name for path in folder.iterdir()}, {'worker.js', 'manifest.json'})
        self.assertFalse(bridge.sync_extension(self.root))
        for name in ('permissions', 'host_permissions'):
            self.install_extension(**{'version_name': '1.1.1', name: ['tabs']})
            self.assertFalse(bridge.sync_extension(self.root), name)
            self.assertEqual(bridge.read(folder / 'manifest.json')['version_name'], '1.1.1')

    def test_host_program_follows_the_copy_that_searches(self):
        host = self.root / 'native-host'
        self.assertFalse(bridge.sync_host(self.root))  # 未導入なら作らない
        self.assertFalse(host.exists())
        host.write_text('#!/bin/sh\nexec python3 /old/tools/growth/chrome_observation.py "$@"\n')
        # 検索の要求を出すと、拡張機能と同じ版のホストへそろう。
        with patch.object(bridge, 'sleep', side_effect=lambda seconds: None), patch.object(bridge, 'time', side_effect=iter(range(0, 10000, 50)).__next__):
            bridge.run_request(self.root, 'google-incognito', ['明石 AI'], 60, lambda rows: None)
        self.assertEqual(host.read_text(), bridge.host_command(self.root))
        self.assertIn(str(Path(bridge.__file__).resolve()), host.read_text())
        self.assertEqual(host.stat().st_mode & 0o777, 0o700)
        self.assertFalse(bridge.sync_host(self.root))
        self.assertEqual([path.name for path in self.root.iterdir() if path.name.startswith('.native-host')], [])

    def test_host_command_starts_the_program_with_the_given_arguments(self):
        bridge.write_host(self.root)
        body = json.dumps({'account': self.account, 'action': 'unknown'}).encode()
        result = subprocess.run([str(self.root / 'native-host'), self.extension_origin], input=struct.pack('=I', len(body)) + body, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout[4:]), {'error': '観測操作が不正です'})

    def test_build_changes_with_worker_even_when_version_number_is_unchanged(self):
        source = self.root / 'source'
        source.mkdir()
        (source / 'manifest.json').write_text((bridge.EXTENSION_SOURCE / 'manifest.json').read_text())
        (source / 'worker.js').write_text('// 変更後')
        changed = bridge.extension_files('PUBLICKEY', source)[1]
        current = bridge.extension_files('PUBLICKEY')[1]
        self.assertEqual(changed['version'], current['version'])
        self.assertNotEqual(changed['version_name'], current['version_name'])

    def test_old_build_reloads_before_claiming_and_at_most_once_an_hour(self):
        current = self.install_extension()[1]
        old = '1.1.9-' + 'a' * 12
        self.assertEqual(self.message('poll', now=10, build=old), {'reload': True})
        self.assertIsNone(bridge.read(self.job / 'state.json')['claim'])
        # 読み込み直しても版が変わらない場合は、繰り返さず観測を続ける。
        task = self.message('poll', now=11, build=old)['task']
        self.assertEqual(self.message('poll', now=11 + bridge.RELOAD_RETRY, build=old), {'reload': True})
        self.assertEqual(task['text'], '明石 AI')
        self.assertEqual(bridge.read(self.root / 'heartbeat.json')['build'], old)
        self.message('poll', now=20, build=current)
        self.assertEqual(bridge.read(self.root / 'heartbeat.json')['build'], current)

    def test_reload_waits_for_running_question_and_skips_current_or_unsupported_build(self):
        current = self.install_extension()[1]
        self.assertIn('task', self.message('poll', now=1, build=current))
        self.assertEqual(self.message('poll', now=2, build='1.1.9-' + 'a' * 12), {})  # 質問の実行中
        self.assertFalse((self.root / 'reload.json').exists())
        for build in (None, '', '1.1.1', ['x'], '../' + 'a' * 12):
            self.assertNotIn('reload', self.message('poll', now=400, build=build))
            self.assertIsNone(bridge.read(self.root / 'heartbeat.json')['build'])

    def test_question_goes_only_to_the_extension_build_with_the_requested_conditions(self):
        required = self.install_extension()[1]
        self.assertEqual(bridge.required_build(self.root), required)
        request = bridge.read(self.job / 'request.json')
        bridge.write(self.job / 'request.json', {**request, 'build': required})
        # 再読み込みの指示を出した直後で、まだ古い版が動いている間。
        bridge.write(self.root / 'reload.json', {'build': required, 'at': 1})
        for build in (None, '1.1.9-' + 'a' * 12):
            self.assertEqual(self.message('poll', now=2, build=build), {})
        self.assertIsNone(bridge.read(self.job / 'state.json')['claim'])
        self.assertEqual(self.message('poll', now=3, build=required)['task']['text'], '明石 AI')

    def test_request_without_the_right_build_is_not_searched(self):
        self.install_extension()
        clock = [1000]
        def wait(seconds):
            clock[0] += 30
            self.assertNotIn('task', self.message('poll', now=clock[0], build='1.1.9-' + 'a' * 12))
        bridge.finish(state := bridge.read(self.job / 'state.json'), '別の要求は終了済み')
        bridge.write(self.job / 'state.json', state)
        with patch.object(bridge, 'time', side_effect=lambda: clock[0]), patch.object(bridge, 'sleep', side_effect=wait):
            state = bridge.run_request(self.root, 'chatgpt-web', ['質問A'], 3000, lambda rows: None)
        self.assertEqual((state['status'], state['records']), ('partial', []))
        self.assertIn('検索条件に合う版の拡張機能が動いていない', state['detail'])
        self.assertLess(clock[0], 1000 + bridge.BUILD_WAIT + 60)

    def test_two_unanswered_questions_without_any_success_stop_the_rest(self):
        bad = {'error': bridge.ANSWER_UNCONFIRMED, 'diagnostic': 'answer-unconfirmed'}
        short = {**bad, 'diagnostic': 'answer-length-insufficient'}
        good = {'signedOut': False, 'text': '根拠付き回答', 'searchVisible': True, 'links': ['https://example.com/']}
        # 回答は見えていて条件に届かなかっただけなら、残りの質問も送る。
        for results, saved in (([bad, bad, good, good], 2), ([short, short, good, good], 4), ([bad, short, good, good], 4), ([bad, good, bad, bad], 4), ([good, bad, bad, bad], 4)):
            bridge.write(self.job / 'request.json', {'provider': 'grok-web', 'texts': ['A', 'B', 'C', 'D'], 'expires': 500})
            bridge.write(self.job / 'state.json', {'status': 'pending', 'records': [], 'claim': None})
            for number, result in enumerate(results):
                task = self.message('poll', now=number * 2 + 1).get('task')
                if not task:
                    break
                self.result(task, result, now=number * 2 + 2)
            state = bridge.read(self.job / 'state.json')
            self.assertEqual((state['status'], len(state['records'])), ('partial', saved))
            self.assertEqual('残りの質問は送りませんでした' in state['detail'], saved == 2)

    def test_failure_names_outdated_extension_only_when_it_is_connected_and_old(self):
        current = self.install_extension()[1]
        for build, expected in ((None, True), (current, False)):
            clock = [1000]
            def poll(seconds):
                clock[0] += 30
                task = self.message('poll', now=clock[0], build=build).get('task')
                if task:
                    self.result(task, {'error': '本人確認'}, now=clock[0])
            with patch.object(bridge, 'time', side_effect=lambda: clock[0]), patch.object(bridge, 'sleep', side_effect=poll):
                state = bridge.run_request(self.root, 'google-incognito', ['質問A'], 3000, lambda rows: None)
            self.assertEqual(state['status'], 'partial')
            self.assertEqual(bridge.STALE_EXTENSION in state['detail'], expected)
        self.assertFalse(bridge.stale_extension(self.root, {}))


if __name__=='__main__':
    unittest.main()
