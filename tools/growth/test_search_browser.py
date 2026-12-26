import json
import base64
import re
from urllib.parse import urlencode
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch, MagicMock
import unittest

from aio_quality import evaluate
import search_browser as browser
import search_rounds

ORIGIN='https://senpai-lab.com'
class SearchBrowserTest(unittest.TestCase):
    def setUp(self):
        # 停止前の記録の読み方を確かめるため、停止の判定だけを外す。
        self.stopped = patch.object(browser, 'search_stopped', return_value=False).start()
        self.addCleanup(patch.stopall)

    def test_nothing_is_searched_after_the_owner_stopped_it(self):
        self.stopped.return_value = True
        with TemporaryDirectory() as temp, patch.object(browser, 'execute_work_chrome') as chrome, patch.object(browser, 'execute_clean_web') as clean:
            for provider in (*browser.WEB_UI_PROVIDERS, *browser.AI_PROVIDERS):
                self.assertEqual(browser.execute([{}], provider, Path(temp) / 'search-browser', ORIGIN), {'status': 'partial', 'records': [], 'detail': browser.STOPPED})
        chrome.assert_not_called()
        clean.assert_not_called()

    def test_the_stop_follows_the_recorded_moment(self):
        patch.stopall()
        for minute, stopped in ((14, False), (15, True)):
            with patch.object(browser, 'datetime') as clock:
                clock.now.return_value = browser.SCREEN_SEARCH_STOP.replace(minute=minute, tzinfo=browser.JST)
                self.assertIs(browser.search_stopped(), stopped)

    def tokyo_page(self, footer_text='日本\n西新宿、東京都新宿区 - デバイスに基づく\n現在地を更新'):
        page=Mock()
        row={'検索ID':'S041','検索語':'明石 AI 研修'}
        page.url='https://www.google.com/search?'+urlencode({'q':row['検索語'],'pws':'0'})
        page.title.return_value='Google検索'
        page.get_by_role.return_value.count.return_value=1
        page.get_by_text.return_value.count.return_value=0
        footers=Mock()
        footer=footers.nth.return_value
        footers.count.return_value=1
        footer.is_visible.return_value=True
        footer.inner_text.return_value=footer_text
        controls=footers.get_by_text.return_value
        controls.count.return_value=1
        controls.nth.return_value.is_visible.return_value=True
        results=Mock()
        results.evaluate_all.return_value=[{'title':'公式','url':ORIGIN+'/'}]
        page.locator.side_effect=lambda selector: footers if selector==browser.GOOGLE_FOOTER else results
        return page,row,footers,footer,controls,results

    def test_local_google_uses_actual_footer_without_location_update(self):
        page,row,_,footer,controls,_ = self.tokyo_page('日本\n明石市、兵庫県 - IP アドレスに基づく\n現在地を更新')
        result,error = browser.google_search(page,row,ORIGIN,local=True)
        self.assertIsNone(error)
        self.assertEqual(result['provider'],'google-local')
        self.assertEqual(result['search_context']['location_method'],'no-override')
        self.assertEqual(result['search_context']['location_text'],'明石市、兵庫県 - IP アドレスに基づく')
        self.assertIsNone(result['search_context']['city_requested'])
        controls.nth.return_value.click.assert_not_called()
        page.reload.assert_not_called()
        footer.inner_text.side_effect = ['日本\n現在地を更新','明石市、兵庫県 - IP アドレスに基づく']
        self.assertIsNotNone(browser.google_search(page,row,ORIGIN,local=True)[0])
        page.wait_for_timeout.assert_called()
        footer.inner_text.side_effect = None
        footer.inner_text.return_value = '日本\n現在地を更新'
        self.assertIsNone(browser.google_search(page,row,ORIGIN,local=True)[0])

    def test_local_context_does_not_request_or_grant_geolocation(self):
        from playwright import sync_api
        with TemporaryDirectory() as temp:
            engine = MagicMock()
            manager = MagicMock()
            manager.__enter__.return_value = engine
            context = engine.chromium.launch.return_value.new_context.return_value
            context.cookies.return_value = []
            with patch.object(sync_api,'sync_playwright',return_value=manager), patch.object(browser,'google_search',return_value=({'query_id':'S041'},None)) as search:
                self.assertEqual(browser.execute([{}],'google-local',Path(temp),ORIGIN)['status'],'ok')
            self.assertNotIn('geolocation',engine.chromium.launch.return_value.new_context.call_args.kwargs)
            context.grant_permissions.assert_not_called()
            self.assertEqual(search.call_args.kwargs,{'local':True})
            context.new_cdp_session.return_value.send.assert_any_call('Network.setCacheDisabled',{'cacheDisabled':True})
            context.close.assert_called_once()

    def test_local_location_missing_keeps_following_searches(self):
        from playwright import sync_api
        with TemporaryDirectory() as temp:
            engine = MagicMock()
            manager = MagicMock()
            manager.__enter__.return_value = engine
            context = engine.chromium.launch.return_value.new_context.return_value
            context.cookies.return_value = []
            with patch.object(sync_api,'sync_playwright',return_value=manager), patch.object(browser,'google_search',side_effect=[(None,browser.LOCAL_LOCATION_UNCONFIRMED),({'query_id':'S203'},None)]):
                result = browser.execute([{},{}],'google-local',Path(temp),ORIGIN)
            self.assertEqual(result['status'],'partial')
            self.assertEqual(result['records'],[{'query_id':'S203'}])
            self.assertIn('現在地表示',result['detail'])

    def test_tokyo_google_reloads_search_after_actual_location_update(self):
        page,row,_,footer,controls,results=self.tokyo_page()
        footer.inner_text.side_effect=['明石市、兵庫県 - IP アドレスに基づく','西新宿、東京都新宿区 - デバイスに基づく','西新宿、東京都新宿区 - デバイスに基づく']
        def scan(script):
            page.reload.assert_called_once_with(wait_until='domcontentloaded',timeout=25000)
            controls.nth.return_value.click.assert_called_once_with(timeout=5000)
            return [{'title':'公式','url':ORIGIN+'/'}]
        results.evaluate_all.side_effect=scan
        result,error=browser.google_search(page,row,ORIGIN,tokyo=True)
        self.assertIsNone(error)
        context=result['search_context']
        self.assertEqual(context['city_requested'],'東京')
        self.assertEqual(context['location_method'],'simulated-device')
        self.assertEqual(context['location_text'],'西新宿、東京都新宿区 - デバイスに基づく')
        self.assertEqual(context['location_coordinates'],browser.TOKYO_GEOLOCATION)
        self.assertEqual(context['location_check'],'google-footer-after-reload')
        self.assertEqual(footer.inner_text.call_count,3)
        self.assertEqual(context['initial_cookie_count'],0)
        self.assertEqual(context['account'],'signed-out')

    def test_tokyo_already_recognized_without_update_button_is_rechecked(self):
        page,row,_,footer,controls,_=self.tokyo_page()
        controls.count.return_value=0
        record,error=browser.google_search(page,row,ORIGIN,tokyo=True)
        self.assertIsNone(error)
        self.assertEqual(record['search_context']['city_requested'],'東京')
        page.reload.assert_called_once()
        controls.nth.return_value.click.assert_not_called()

    def test_tokyo_footer_only_accepts_visible_device_derived_location(self):
        page,_,footers,footer,_,_=self.tokyo_page()
        for text in ('西新宿、東京都新宿区 - IP アドレスに基づく',
                     '明石市、兵庫県 - デバイスに基づく',
                     '東京の情報を調べる\n現在地を更新',
                     '東京 - IP address\nFrom your device',
                     '東京\n兵庫県明石市 - デバイスに基づく'):
            footer.inner_text.return_value=text
            self.assertIsNone(browser.tokyo_footer_text(page),text)
        footer.inner_text.return_value='西新宿、東京都新宿区\n- デバイスに基づく'
        self.assertIn('東京都',browser.tokyo_footer_text(page))
        footer.inner_text.return_value='西新宿、東京都新宿区\n-\nお使いのデバイスに基づく'
        self.assertIn('東京都',browser.tokyo_footer_text(page))
        footer.inner_text.return_value='Shinjuku, Tokyo - From your device'
        self.assertEqual(browser.tokyo_footer_text(page),'Shinjuku, Tokyo - From your device')
        footer.is_visible.return_value=False
        self.assertIsNone(browser.tokyo_footer_text(page))
        footers.count.return_value=0
        self.assertIsNone(browser.tokyo_footer_text(page))

    def test_tokyo_unconfirmed_update_or_changed_location_never_extracts_results(self):
        page,row,_,footer,controls,results=self.tokyo_page()
        footer.inner_text.return_value='明石市、兵庫県 - IP アドレスに基づく'
        controls.count.return_value=0
        result,error=browser.google_search(page,row,ORIGIN,tokyo=True)
        self.assertIsNone(result);self.assertIn('現在地更新',error)
        controls.count.return_value=1
        controls.nth.return_value.is_visible.return_value=False
        self.assertIsNone(browser.google_search(page,row,ORIGIN,tokyo=True)[0])
        controls.nth.return_value.is_visible.return_value=True
        footer.inner_text.return_value='明石市、兵庫県 - デバイスに基づく'
        result,error=browser.google_search(page,row,ORIGIN,tokyo=True)
        self.assertIsNone(result);self.assertIn('東京',error)
        page.reload.assert_not_called()
        footer.inner_text.side_effect=['東京都新宿区 - デバイスに基づく']+['東京都新宿区 - IPアドレスに基づく']*12
        result,error=browser.google_search(page,row,ORIGIN,tokyo=True)
        self.assertIsNone(result);self.assertIn('再検索後',error)
        results.evaluate_all.assert_not_called()
        footer.inner_text.side_effect=None
        controls.nth.return_value.click.side_effect=TimeoutError('更新できない')
        self.assertIn('東京',browser.google_search(page,row,ORIGIN,tokyo=True)[1])

    def test_tokyo_confirmation_does_not_bypass_challenges_or_query_changes(self):
        page,row,_,footer,controls,results=self.tokyo_page('明石市、兵庫県 - IP アドレスに基づく')
        page.url='https://www.google.com/sorry/index'
        self.assertIn('本人確認',browser.google_search(page,row,ORIGIN,tokyo=True)[1])
        controls.nth.return_value.click.assert_not_called()
        page.url='https://www.google.com/search?'+urlencode({'q':row['検索語'],'pws':'0'})
        def challenged(*args,**kwargs):
            page.url='https://www.google.com/sorry/index'
        controls.nth.return_value.click.side_effect=challenged
        self.assertIn('本人確認',browser.google_search(page,row,ORIGIN,tokyo=True)[1])
        page.url='https://www.google.com/search?'+urlencode({'q':row['検索語'],'pws':'0'})
        controls.nth.return_value.click.side_effect=lambda *a,**k:setattr(footer.inner_text,'return_value','東京都新宿区 - デバイスに基づく')
        def wrong_query(*args,**kwargs):
            page.url='https://www.google.com/search?q=other&pws=0'
        page.reload.side_effect=wrong_query
        self.assertIn('検索語',browser.google_search(page,row,ORIGIN,tokyo=True)[1])
        results.evaluate_all.assert_not_called()

    def test_google_result_and_challenge(self):
        row={'検索ID':'S041','検索語':'明石 AI 研修'}
        address=lambda **extra:'https://www.google.com/search?'+urlencode({'q':row['検索語'],**extra})
        page=Mock()
        page.url=address(pws='0')
        page.title.return_value='Google 検索'
        page.get_by_role.return_value.count.return_value=1
        links=page.locator.return_value.evaluate_all
        links.return_value=[{'title':'公式','url':'https://www.google.com/url?q=https%3A%2F%2Fsenpai-lab.com%2F'}]
        overview=page.get_by_text.return_value
        overview.count.return_value=1
        overview.first.is_visible.return_value=True
        overview.first.locator.return_value.count.return_value=0
        result,error=browser.google_search(page,row,ORIGIN)
        self.assertIsNone(error)
        self.assertTrue(result['official_link_observed'])
        self.assertTrue(result['overview_seen'])
        self.assertEqual((result['search_context']['account'],result['search_context']['initial_cookie_count'],result['search_context']['scope']),
                         ('signed-out',0,'observed-results-only'))
        self.assertTrue(result['search_context']['query_confirmed'])
        # ログインのリンクが見えない画面は、ログイン済みの可能性があるため採用しない。
        page.get_by_role.return_value.count.return_value=0
        self.assertIn('未ログイン',browser.google_search(page,row,ORIGIN)[1])
        page.get_by_role.return_value.count.return_value=1
        for url in (address(),address(pws='0',udm='50'),'https://www.google.com/search?q=other&pws=0','https://www.google.com/sorry/index'):
            page.url=url
            self.assertIsNone(browser.google_search(page,row,ORIGIN)[0],url)
        page.url='https://accounts.google.com/signin'
        self.assertEqual(browser.google_search(page,row,ORIGIN),(None,browser.LOGIN_REQUESTED))
        page.url=address(pws='0')
        page.title.return_value='Access denied'
        self.assertTrue(browser.browser_blocked(page))
        page.title.return_value='Google検索'
        links.return_value=[]
        self.assertIsNone(browser.google_search(page,row,ORIGIN)[0])
        self.assertEqual(browser.direct_url('https://example.com/a'),'https://example.com/a')

    def test_bing_search_decodes_only_verified_real_result_links(self):
        page=Mock(); row={'検索ID':'S135','検索語':'明石 AI 業務効率化'}
        page.url='https://www.bing.com/search?'+urlencode({'q':row['検索語']});page.title.return_value='Bing'
        def redirect(url): return 'https://www.bing.com/ck/a?u=a1'+base64.urlsafe_b64encode(url.encode()).decode().rstrip('=')
        correct=redirect(ORIGIN+'/services/workflows/')
        page.locator.return_value.evaluate_all.return_value=[{'title':'公式','url':correct},{'title':'検索内','url':'https://www.bing.com/search?q=internal'},{'title':'不明','url':'https://www.bing.com/ck/a?u=unknown'}]
        record,error=browser.bing_search(page,row,ORIGIN)
        self.assertIsNone(error)
        self.assertEqual(record['provider'],'Bing通常検索（ブラウザ実画面）')
        self.assertEqual(record['displayed_source_count'],1)
        self.assertTrue(record['official_link_observed'])
        self.assertEqual(browser.direct_url(redirect('file:///private')), '')
        self.assertEqual(browser.direct_url('https://www.bing.com/ck/a?u=a1!'), '')
        page.locator.return_value.evaluate_all.return_value=[]
        self.assertIsNone(browser.bing_search(page,row,ORIGIN)[0])
        page.url='https://www.bing.com/search?q=違う'
        self.assertIsNone(browser.bing_search(page,row,ORIGIN)[0])
        page.title.return_value='Access denied'
        self.assertIsNone(browser.bing_search(page,row,ORIGIN)[0])
        raw={'signedOut':True,'searchConfirmed':True,'results':[{'url':correct,'title':'公式'}]}
        self.assertEqual(browser.work_chrome_record('bing',row,raw,ORIGIN)['provider'],record['provider'])
        self.assertEqual(record['search_context']['account'],'signed-out')
        self.assertIsNone(browser.work_chrome_record('bing',row,{},ORIGIN))
        self.assertIsNone(browser.work_chrome_record('bing',row,{**raw,'signedOut':False},ORIGIN))
        self.assertIsNone(browser.work_chrome_record('bing',row,{**raw,'results':[]},ORIGIN))
        with patch.object(browser,'run_request',return_value={'status':'ok','records':[raw],'detail':'確認済み'}) as native:
            self.assertEqual(browser.execute_work_chrome([row],'bing',Path('/unused'),ORIGIN)['status'],'ok')
        self.assertEqual(native.call_args.args[2],[row['検索語']])

    def test_only_answers_in_the_decided_login_state_are_saved(self):
        row={'質問ID':'Q223','質問':'会社のAI研修先','観点':'研修'}
        base={'text':'公開情報から回答','links':['https://example.com/','https://www.google.com/settings'],'searchVisible':True}
        self.assertEqual(set(browser.AI_PROVIDERS),{'google-ai-mode','chatgpt-web','gemini-web','claude-web','grok-web'})
        for provider in browser.AI_PROVIDERS:
            signed_out=provider=='google-ai-mode'
            raw={**base,'signedOut':signed_out,'reloaded':provider=='grok-web'}
            record=browser.work_chrome_record(provider,row,raw,ORIGIN)
            self.assertEqual(record['search_context'],browser.SIGNED_OUT_CONTEXT if signed_out else browser.SIGNED_IN_CONTEXT,provider)
            self.assertTrue(search_rounds.ai_context_ok(provider,record['search_context']))
            self.assertEqual(record['login_state'],'unconfirmed')
            for state in browser.LOGIN_STATES:
                self.assertEqual(browser.work_chrome_record(provider,row,{**raw,'loginState':state},ORIGIN)['login_state'],state)
            self.assertEqual(browser.work_chrome_record(provider,row,{**raw,'loginState':'利用者の名前'},ORIGIN)['login_state'],'unconfirmed')
            for change in ({'signedOut':not signed_out},{'signedOut':None},{'signedOut':'true'},{'links':[]}):
                self.assertIsNone(browser.work_chrome_record(provider,row,{**raw,**change},ORIGIN),(provider,change))
            self.assertIsNone(browser.work_chrome_record(provider,row,{key:value for key,value in raw.items() if key!='signedOut'},ORIGIN),provider)
        self.assertNotIn('https://www.google.com/settings',browser.work_chrome_record('google-ai-mode',row,{**base,'signedOut':True},ORIGIN)['回答'])

    def test_no_other_screen_is_used_when_the_extension_is_not_available(self):
        """接続設定がなければ検索しない。別の画面や条件で代わりに検索しない。"""
        import connection_state
        from playwright import sync_api
        with TemporaryDirectory() as temp, patch.object(sync_api,'sync_playwright') as engine, patch.object(browser,'run_request') as native:
            for provider in browser.AI_PROVIDERS:
                self.assertEqual(browser.execute([{}],provider,Path(temp)/'search-browser',ORIGIN),{'status':'partial','records':[],'detail':browser.BRIDGE_WAIT})
            engine.assert_not_called()
            native.assert_not_called()
        self.assertEqual(connection_state.classify(browser.BRIDGE_WAIT,'chatgpt-web'),'config')
        folder=Path(browser.__file__).parent
        self.assertNotIn('launch_persistent_context',(folder/'search_browser.py').read_text(encoding='utf-8'))
        worker=(folder/'chrome-observation-extension/worker.js').read_text(encoding='utf-8')
        for text in (connection_state.SIGNED_OUT_UNCONFIRMED,browser.LOGIN_REQUESTED):
            self.assertIn(text,worker)
        # 通常タブで開くのは、ログインありと決めた4媒体だけ。
        apps=worker[worker.index('const APPS = {'):worker.index('};')]
        self.assertEqual(set(re.findall(r"^  '([a-z-]+)':",apps,re.M)),set(search_rounds.SIGNED_IN_PROVIDERS))

    def test_parse_cli_and_browser_failure(self):
        with TemporaryDirectory() as temp:
            path=Path(temp)
            inp=path/'input.json'
            inp.write_text('[]')
            out=path/'out.json'
            args=['search_browser','--profile',temp,'--input',str(inp),'--output',str(out)]
            with patch('sys.argv',args),patch.object(browser,'execute',return_value={'status':'ok','records':[]}):
                self.assertEqual(browser.main(),0)
            with patch('sys.argv',args),patch.object(browser,'execute',side_effect=ValueError()):
                self.assertEqual(browser.main(),1)
            self.assertEqual(json.loads(out.read_text())['status'],'partial')

    def test_output_path_is_required(self):
        with patch('sys.argv',['search_browser','--profile','/tmp/profile']),patch('sys.stderr'):
            with self.assertRaises(SystemExit):browser.main()

    def test_execute_records_completed_rows_before_block(self):
        from playwright import sync_api
        with TemporaryDirectory() as temp:
            engine=MagicMock()
            mock=Mock()
            mock.__enter__=Mock(return_value=engine)
            mock.__exit__=Mock(return_value=False)
            page=Mock()
            clean = engine.chromium.launch.return_value
            contexts = [MagicMock(), MagicMock()]
            for context in contexts:
                context.cookies.return_value = []
                context.new_page.return_value = page
            clean.new_context.side_effect = contexts
            with patch.object(sync_api,'sync_playwright',return_value=mock),                  patch.object(browser,'google_search',side_effect=[({'query_id':'S041'},None),(None,'本人確認')]):
                result=browser.execute([{},{}],'google',Path(temp),ORIGIN)
                self.assertEqual(result['records'],[{'query_id':'S041'}])
                self.assertEqual(result['status'],'partial')
            self.assertEqual(clean.new_context.call_count,2)
            for call in clean.new_context.call_args_list:
                self.assertEqual(call.kwargs['geolocation'],browser.TOKYO_GEOLOCATION)
            for context in contexts:
                context.close.assert_called_once()
                context.grant_permissions.assert_called_once_with(['geolocation'],origin='https://www.google.com')
                context.new_cdp_session.return_value.send.assert_any_call('Network.setCacheDisabled',{'cacheDisabled':True})
            clean.new_context.side_effect = None
            clean.new_context.return_value = contexts[0]
            mock=MagicMock();mock.__enter__.return_value=engine
            with patch.object(sync_api,'sync_playwright',return_value=mock),patch.object(browser,'google_search',return_value=({'query_id':'S041'},None)):
                self.assertEqual(browser.execute([{}],'google',Path(temp),ORIGIN)['status'],'ok')

    def test_clean_search_missing_links_does_not_discard_other_queries(self):
        from playwright import sync_api
        engine = MagicMock()
        context = engine.chromium.launch.return_value.new_context.return_value
        context.cookies.return_value = []
        mock = MagicMock()
        mock.__enter__.return_value = engine
        rows = [{'検索ID': 'S041', '検索語': '未確認'}, {'検索ID': 'S044', '検索語': '観測済み'}]
        with patch.object(sync_api, 'sync_playwright', return_value=mock), patch.object(
                browser, 'google_search', side_effect=[(None, 'Google通常検索の結果リンクが確認できません'), ({'query_id': 'S044'}, None)]):
            result = browser.execute_clean_web(rows, 'google', ORIGIN)
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['records'], [{'query_id': 'S044'}])

    def test_mid_execute_exception_keeps_partial_records(self):
        from playwright import sync_api
        with TemporaryDirectory() as temp:
            profile=Path(temp)
            engine=MagicMock()
            context=MagicMock()
            mock=Mock()
            mock.__enter__=Mock(return_value=engine)
            mock.__exit__=Mock(return_value=False)
            context.pages=[Mock()]
            context.cookies.return_value=[]
            engine.chromium.launch.return_value.new_context.return_value=context
            rows=[{'検索ID':'S041','検索語':'明石 AI 研修'},{'検索ID':'S044','検索語':'未取得'}]
            done=({'query_id':'S041'},None)
            with patch.object(sync_api,'sync_playwright',return_value=mock), \
                 patch.object(browser,'google_search',side_effect=[done,ConnectionError('disconnected')]):
                result=browser.execute(rows,'google',profile,ORIGIN)
            self.assertEqual(result['status'],'partial')
            self.assertEqual(result['records'],[{'query_id':'S041'}])

            self.assertIn('ConnectionError',result['detail'])
            out=profile/'out.json'
            inp=profile/'in.json'
            inp.write_text(json.dumps(rows))
            args=['search_browser','--profile',str(profile),'--provider','google','--input',str(inp),'--output',str(out)]
            with patch('sys.argv',args),patch.object(sync_api,'sync_playwright',return_value=mock), \
                 patch.object(browser,'google_search',side_effect=[done,ConnectionError('disconnected')]):
                self.assertEqual(browser.main(),1)
            saved=json.loads(out.read_text())
            self.assertEqual(saved['records'],[{'query_id':'S041'}])
            self.assertNotIn('S044',{row.get('query_id') for row in saved['records']})
            self.assertEqual(saved['status'],'partial')
            context.close.side_effect=RuntimeError('close')
            with patch.object(sync_api,'sync_playwright',return_value=mock), \
                 patch.object(browser,'google_search',return_value=done):
                result=browser.execute(rows[:1],'google',profile,ORIGIN)
            self.assertEqual(result['status'],'partial')
            self.assertEqual(result['records'],[{'query_id':'S041'}])
            self.assertIn('RuntimeError',result['detail'])
            context.close.side_effect=None
            with patch('sys.argv',args),patch.object(sync_api,'sync_playwright',return_value=mock), \
                 patch.object(browser,'google_search',side_effect=ConnectionError('disconnected')):
                self.assertEqual(browser.main(),1)
            self.assertEqual(json.loads(out.read_text())['records'],[])
            mock.__exit__.side_effect=ConnectionError('playwright stopped')
            with patch.object(sync_api,'sync_playwright',return_value=mock), \
                 patch.object(browser,'google_search',side_effect=[done,(None,'本人確認')]):
                result=browser.execute(rows,'google',profile,ORIGIN)
            self.assertEqual(result['records'],[{'query_id':'S041'}])
            self.assertEqual(result['detail'],'本人確認')
            mock.__exit__.side_effect=None
            def checkpoint(page, row, origin, *, tokyo=False):
                self.assertTrue(tokyo)
                if row['検索ID']=='S041':
                    return done
                saved=json.loads(out.read_text())
                self.assertEqual(saved['records'],[{'query_id':'S041'}])
                self.assertEqual(saved['status'],'partial')
                raise ConnectionError('disconnected')
            with patch.object(sync_api,'sync_playwright',return_value=mock), \
                 patch.object(browser,'google_search',side_effect=checkpoint):
                result=browser.execute(rows,'google',profile,ORIGIN,output=out)
            self.assertEqual(result['records'],[{'query_id':'S041'}])

    def test_invalid_native_row_does_not_discard_verified_next_answer(self):
        with TemporaryDirectory() as temp:
            rows = [{'質問ID': 'Q001', '質問': '未確認'}, {'質問ID': 'Q002', '質問': '確認済み'}]
            raw = [{'captured_at': 'invalid'}, {'signedOut': False, 'captured_at': 1797724800, 'text': '確認済み回答', 'searchVisible': True, 'links': ['https://example.com/']}]
            def native(root, provider, texts, deadline, checkpoint):
                checkpoint(raw)
                return {'status': 'ok', 'records': raw, 'detail': '取得'}
            path = Path(temp) / 'checkpoint.json'
            with patch.object(browser, 'run_request', side_effect=native):
                result = browser.execute_work_chrome(rows, 'chatgpt-web', Path(temp), ORIGIN, output=path)
            self.assertEqual(result['status'], 'partial')
            self.assertEqual([record['質問ID'] for record in result['records']], ['Q002'])
            self.assertEqual(json.loads(path.read_text())['records'], result['records'])

    def test_work_chrome_keeps_partial_records_and_does_not_launch_other_profile(self):
        with TemporaryDirectory() as temp:
            private=Path(temp)
            bridge=private/'chrome-observation'
            bridge.mkdir()
            (bridge/'config.json').write_text('{}')
            path=private/'checkpoint.json'
            rows=[{'検索ID':'S041','検索語':'明石 AI 研修'}, {'検索ID':'S044','検索語':'未取得'}]
            raw={'signedOut':True,'query':'明石 AI 研修','language':'ja','region':'jp','footer':'東京都新宿区 - デバイスに基づく',
                 'results':[{'title':'公式','url':'https://senpai-lab.com/'}],
                 'overviewSeen':True,'overviewLinks':['https://senpai-lab.com/']}
            def native(root, provider, texts, deadline, checkpoint):
                self.assertEqual(texts,['明石 AI 研修','未取得'])
                checkpoint([raw])
                self.assertEqual(json.loads(path.read_text())['records'][0]['first_position'],1)
                return {'status':'partial','records':[raw],'detail':'本人確認待ち'}
            with patch.object(browser,'run_request',side_effect=native):
                result=browser.execute_work_chrome(rows,'google-incognito-tokyo',bridge,ORIGIN,output=path)
            for detail in ('検索サービスの本人確認が必要です','検索観測の拡張機能のシークレット許可の設定待ち'):
                primary={'status':'partial','records':[],'detail':detail}
                with patch.object(browser,'execute_clean_web') as clean, patch.object(browser,'execute_work_chrome',return_value=primary) as work:
                    self.assertEqual(browser.execute(rows,'google',private/'search-browser',ORIGIN,output=path),primary)
                self.assertEqual(work.call_args.args[1],'google-incognito-tokyo')
                clean.assert_not_called()
            self.assertEqual(result['status'],'partial')
            self.assertEqual(len(result['records']),1)
            self.assertEqual(result['records'][0]['browser_profile'],'work-chrome')
            self.assertTrue(result['records'][0]['overview_official_link_observed'])
            self.assertIsNone(browser.work_chrome_record('google-incognito-tokyo',rows[0],{**raw,'signedOut':False},ORIGIN))

    def test_work_chrome_ai_requires_visible_sources(self):
        row={'質問ID':'Q223','質問':'会社のAI研修先','観点':'研修'}
        raw={'signedOut':True,'text':'公開情報から回答','links':['https://www.google.com/settings'],'searchVisible':True}
        self.assertIsNone(browser.work_chrome_record('google-ai-mode',row,raw,ORIGIN))
        raw['links']=['https://senpai-lab.com/']
        raw['signedOut']=False
        self.assertIsNone(browser.work_chrome_record('chatgpt-web',row,{**raw,'searchVisible':False},ORIGIN))
        record=browser.work_chrome_record('chatgpt-web',row,raw,ORIGIN)
        self.assertEqual(record['検索状態'],'確認済み')
        self.assertIn('https://senpai-lab.com/',record['回答'])

    def test_ai_mode_keeps_sources_whose_destination_is_unknown(self):
        row={'質問ID':'Q223','質問':'会社のAI研修先','観点':'研修'}
        relay='https://www.google.com/goto?url='
        raw={'signedOut':True,'text':'公開情報から回答','links':[],'searchVisible':True,
             'sources':[{'url':relay+'A','title':'会社A','site':'example.com'},{'url':relay+'B','title':'会社B'},{'url':relay+'C','title':''}]}
        record=browser.work_chrome_record('google-ai-mode',row,raw,ORIGIN)
        self.assertEqual((record['回答'],record['参照先不明']),('公開情報から回答\n参照リンク: https://example.com/',['会社B','表示名なし']))
        # 公式サイトが見当たらなくても、行き先不明の参照先が残る間は「引用なし」と決めない。
        self.assertIsNone(evaluate(record,ORIGIN)['citation'])
        unknown=browser.work_chrome_record('google-ai-mode',row,{**raw,'sources':raw['sources'][1:2]},ORIGIN)
        self.assertEqual(unknown['回答'],'公開情報から回答')
        self.assertIn('行き先のURLは不明',unknown['検索操作記録'][0])
        known=browser.work_chrome_record('google-ai-mode',row,{**raw,'sources':raw['sources'][:1]},ORIGIN)
        self.assertNotIn('参照先不明',known)
        self.assertIs(evaluate(known,ORIGIN)['citation'],False)
        official=browser.work_chrome_record('google-ai-mode',row,{**raw,'sources':[{**raw['sources'][0],'site':'senpai-lab.com'},raw['sources'][1]]},ORIGIN)
        self.assertIn('https://senpai-lab.com/',official['回答'])
        for sources in ([],None):
            self.assertIsNone(browser.work_chrome_record('google-ai-mode',row,{**raw,'sources':sources},ORIGIN))
        self.assertIsNone(browser.work_chrome_record('chatgpt-web',row,{**raw,'signedOut':False},ORIGIN))

    def test_grok_answers_are_saved_only_after_the_screen_was_read_again(self):
        row={'質問ID':'Q223','質問':'会社のAI研修先','観点':'研修'}
        raw={'signedOut':False,'text':'公開情報から回答','links':['https://example.com/'],'searchVisible':True}
        for reloaded in ({},{'reloaded':False}):
            self.assertIsNone(browser.work_chrome_record('grok-web',row,{**raw,**reloaded},ORIGIN))
        record=browser.work_chrome_record('grok-web',row,{**raw,'reloaded':True},ORIGIN)
        self.assertEqual(evaluate(record,ORIGIN)['coverage'],'complete')
        # 読み込み直す前の仕組みで残した記録は途中で切れているため、「掲載なし」の根拠にしない。
        old=evaluate({key:value for key,value in record.items() if key!='本文の確認'},ORIGIN)
        self.assertEqual((old['coverage'],old['citation'],old['mention']),('partial',None,None))
        self.assertNotIn('本文の確認',browser.work_chrome_record('chatgpt-web',row,raw,ORIGIN))

    def test_work_chrome_keeps_question_mapping_after_no_source(self):
        rows=[{'質問ID':'Q265','質問':'質問A'},{'質問ID':'Q281','質問':'質問B'}]
        raw=[{'error':'回答出典未確認','captured_at':1},
             {'signedOut':False,'text':'検証済みの回答','searchVisible':True,'links':['https://example.com/'],'captured_at':2}]
        with patch.object(browser,'run_request',return_value={'status':'partial','detail':'一部未確認','records':raw}):
            result=browser.execute_work_chrome(rows,'chatgpt-web',Path('/unused'),ORIGIN)
        self.assertEqual(result['status'],'partial')
        self.assertEqual([row['質問ID'] for row in result['records']],['Q281'])

    def test_work_chrome_record_validation_and_provider_prompt(self):
        web={'検索ID':'S041','検索語':'明石 AI 研修'}
        raw={'signedOut':True,'query':web['検索語'],'language':'ja','region':'jp','footer':'兵庫県明石市 - IP アドレスに基づく','results':[]}
        self.assertIsNone(browser.work_chrome_record('google-incognito',web,raw,ORIGIN))
        raw['results']=[{'url':'https://example.com/','title':'候補'}]
        raw['captured_at']=0
        record=browser.work_chrome_record('google-incognito',web,raw,ORIGIN)
        self.assertEqual(record['observed_at'],'1970-01-01T09:00:00+09:00')
        self.assertEqual(record['search_context']['account'], 'signed-out')
        self.assertTrue(record['search_context']['query_confirmed'])
        self.assertIsNone(record['overview_seen'])
        self.assertIsNone(record['overview_official_link_observed'])
        row={'質問ID':'Q267','質問':'AI研修先','観点':'研修'}
        for provider in ('google-ai-mode','chatgpt-web'):
            ai={'signedOut':provider=='google-ai-mode','text':'公開情報の回答','links':['https://example.com/'],'searchVisible':True}
            with self.subTest(provider=provider):
                def native(root, mode, texts, deadline, checkpoint):
                    expected = row['質問'] if provider=='google-ai-mode' else row['質問']+'\n\n'+browser.BUYER_INSTRUCTIONS
                    self.assertEqual(texts,[expected])
                    checkpoint([ai])
                    return {'status':'ok','records':[ai],'detail':'検索結果取得済み'}
                with patch.object(browser,'run_request',side_effect=native):
                    result=browser.execute_work_chrome([row],provider,Path('/unused'),ORIGIN)
                self.assertEqual(result['status'],'ok')
        row['質問ID']='Q001'
        with patch.object(browser,'run_request',return_value={'status':'ok','records':[{}],'detail':'検索結果取得済み'}) as native:
            result=browser.execute_work_chrome([row],'chatgpt-web',Path('/unused'),ORIGIN)
        self.assertEqual(result['status'],'partial')
        self.assertEqual(native.call_args.args[2],[browser.PROMPT+row['質問']])

    def test_incognito_google_never_retries_after_bot_check(self):
        rows = [{'検索ID': 'S041', '検索語': '明石 AI 研修'}]
        with TemporaryDirectory() as temp:
            private = Path(temp)
            (private / 'chrome-observation').mkdir()
            (private / 'chrome-observation/config.json').write_text('{}')
            fallback = {'status': 'ok', 'records': [{'query_id': 'S041'}], 'detail': '新規画面'}
            for detail, records, used in (('検索サービスの本人確認が必要です', [], 0),
                                          ('検索表示・出典・観測条件を確認できた記録のみ保存しました', [], 0),
                                          ('シークレットウィンドウが開いているため、独立した検索環境を確認できません', [], 1),
                                          ('シークレットの許可を確認できません。接続設定待ち', [], 1),
                                          ('一部取得', [{'query_id': 'S041'}], 0)):
                primary = {'status': 'partial', 'records': records, 'detail': detail}
                with patch.object(browser, 'execute_work_chrome', return_value=primary) as work, \
                     patch.object(browser, 'execute_clean_web', return_value=fallback) as clean:
                    result = browser.execute(rows, 'google-local', private / 'search-browser', ORIGIN)
                self.assertEqual(work.call_args.args[1], 'google-incognito')
                self.assertEqual(clean.call_count, used, detail)
                self.assertEqual(result, fallback if used else primary)

    def test_bing_uses_the_incognito_window_and_keeps_its_real_reason(self):
        rows = [{'検索ID': 'S041', '検索語': '明石 AI 研修'}]
        with TemporaryDirectory() as temp:
            private = Path(temp)
            fallback = {'status': 'ok', 'records': [{'query_id': 'S041'}], 'detail': '新規画面'}
            stopped = {'status': 'partial', 'records': [], 'detail': '検索画面・回答を確認できません'}
            with patch.object(browser, 'execute_work_chrome', return_value=stopped) as work, \
                 patch.object(browser, 'execute_clean_web', return_value=fallback) as clean:
                # 仕事用Chromeとつながっていないときだけ、自動操作専用の画面を使う。
                self.assertEqual(browser.execute(rows, 'bing', private / 'search-browser', ORIGIN), fallback)
                self.assertEqual((work.call_count, clean.call_count), (0, 1))
                (private / 'chrome-observation').mkdir()
                (private / 'chrome-observation/config.json').write_text('{}')
                self.assertEqual(browser.execute(rows, 'bing', private / 'search-browser', ORIGIN), stopped)
                self.assertEqual((work.call_args.args[1], work.call_count, clean.call_count), ('bing', 1, 1))
            found = {'signedOut': True, 'searchConfirmed': True, 'results': [{'title': '公式', 'url': 'https://senpai-lab.com/'}]}
            with patch.object(browser, 'run_request', return_value={'status': 'ok', 'records': [found], 'detail': '検索結果取得済み'}):
                record = browser.execute_work_chrome(rows, 'bing', Path('/unused'), ORIGIN)['records'][0]
        from search_rounds import clean_web_context
        # 取得した記録の条件が、集計側の受け取り条件とも一致する。
        self.assertTrue(clean_web_context(record['search_context'], 'bing'))

    def test_incognito_permission_is_named_only_when_it_is_off(self):
        import connection_state
        rows = [{'検索ID': 'S041', '検索語': '明石 AI 研修'}]
        with TemporaryDirectory() as folder:
            private = Path(folder)
            (private / 'chrome-observation').mkdir()
            (private / 'chrome-observation/config.json').write_text('{}')
            for detail, expected in (('検索観測の拡張機能のシークレット許可の設定待ち', True), ('仕事用Chromeと接続を確認できません', False)):
                with patch.object(browser, 'execute_work_chrome', return_value={'status': 'partial', 'records': [], 'detail': detail}), \
                     patch.object(browser, 'execute_clean_web', return_value={'status': 'partial', 'records': [], 'detail': '検索サービスの本人確認が必要です'}):
                    result = browser.execute(rows, 'google-local', private / 'search-browser', ORIGIN)
                self.assertEqual(connection_state.INCOGNITO_OFF in result['detail'], expected, detail)
        worker = (Path(browser.__file__).parent / 'chrome-observation-extension/worker.js').read_text(encoding='utf-8')
        self.assertIn(connection_state.INCOGNITO_WAIT, worker)

    def test_current_google_location_wording_is_accepted(self):
        # 2026-12-24の実画面のフッター。文言が変わり、取得できた検索を記録できなかった。
        footer = 'フッターのリンク\n日本\n明石市、兵庫県 - ソース: あなたの IP アドレス\n - 現在地を更新\nヘルプ'
        row = {'検索ID': 'S041', '検索語': '明石 AI 研修'}
        raw = {'signedOut': True, 'query': row['検索語'], 'language': 'ja', 'region': 'jp', 'captured_at': 1797724800,
               'footer': footer, 'results': [{'title': '公式', 'url': 'https://senpai-lab.com/'}]}
        record = browser.work_chrome_record('google-incognito', row, raw, ORIGIN)
        self.assertEqual(record['search_context']['location_text'], '明石市、兵庫県 - ソース: あなたの IP アドレス')
        import search_rounds
        self.assertTrue(search_rounds.hyogo_local_context(record['search_context']))
        self.assertFalse(search_rounds.tokyo_location_proof('東京都新宿区 - ソース: あなたの IP アドレス'))
        # 場所の名前がない表示は、位置の証拠にしない。
        self.assertIsNone(browser.work_chrome_record('google-incognito', row, {**raw, 'footer': '- ソース: あなたの IP アドレス'}, ORIGIN))

    def test_tokyo_record_requires_device_location_in_tokyo(self):
        import search_rounds
        row = {'検索ID': 'S041', '検索語': '明石 AI 研修'}
        raw = {'signedOut': True, 'query': row['検索語'], 'language': 'ja', 'region': 'jp', 'captured_at': 1797724800,
               'footer': '日本\n東京都新宿区 - ソース: あなたのデバイス\n - 現在地を更新', 'results': [{'title': '公式', 'url': 'https://senpai-lab.com/'}]}
        context = browser.work_chrome_record('google-incognito-tokyo', row, raw, ORIGIN)['search_context']
        self.assertEqual((context['city_requested'], context['location_method']), ('東京', 'simulated-device'))
        self.assertTrue(search_rounds.tokyo_context(context))
        self.assertTrue(search_rounds.clean_web_context(context, 'google'))
        # 東京の回線からの表示・別の都市・場所の表示なしを、東京指定の成功に数えない。
        for change in ({'footer': '東京都新宿区 - ソース: あなたの IP アドレス'}, {'footer': '明石市、兵庫県 - ソース: あなたのデバイス'},
                       {'footer': ''}, {'signedOut': False}, {'query': '別の語'}, {'results': []}):
            self.assertIsNone(browser.work_chrome_record('google-incognito-tokyo', row, {**raw, **change}, ORIGIN), change)

    def test_incognito_record_requires_signed_out_same_query_and_location(self):
        row = {'検索ID': 'S041', '検索語': '明石 AI 研修'}
        raw = {'signedOut': True, 'query': row['検索語'], 'language': 'ja', 'region': 'jp', 'captured_at': 1797724800,
               'footer': '兵庫県明石市 - IP アドレスに基づく', 'results': [{'title': '公式', 'url': 'https://senpai-lab.com/'}]}
        record = browser.work_chrome_record('google-incognito', row, raw, ORIGIN)
        self.assertIsNotNone(record)
        self.assertEqual(record['search_context']['session'], 'work-chrome-incognito')
        import search_rounds
        self.assertTrue(search_rounds.clean_web_context(record['search_context'], 'google-local'))
        for change in ({'signedOut': False}, {'query': '別の語'}, {'footer': ''}, {'results': []}):
            self.assertIsNone(browser.work_chrome_record('google-incognito', row, {**raw, **change}, ORIGIN), change)

    def test_redirect_links_are_judged_by_the_displayed_site(self):
        """未ログインの検索では中継URLしか渡らない。表示されたサイト名で判定し、読めない回を表示なしにしない。"""
        import search_rounds
        row = {'検索ID': 'S139', '検索語': '明石 AI 業務自動化'}
        goto = lambda name: 'https://www.google.com/goto?url=' + name
        def record(results):
            raw = {'signedOut': True, 'query': row['検索語'], 'language': 'ja', 'region': 'jp', 'footer': '明石市、兵庫県 - ソース: あなたの IP アドレス', 'results': results}
            return browser.work_chrome_record('google-incognito', row, raw, ORIGIN)
        shown = record([{'title': '他社', 'url': goto('A'), 'site': 'https://example.com › お役立ちコラム'},
                        {'title': '公式', 'url': goto('B'), 'site': ORIGIN},
                        {'title': '他社の別ページ', 'url': goto('C'), 'site': 'https://example.com › 料金'},
                        {'title': '公式の支援内容', 'url': goto('D'), 'site': ORIGIN + ' › 支援内容'}])
        self.assertEqual((shown['official_link_observed'], shown['first_position'], shown['displayed_source_count']), (True, 2, 4))
        self.assertEqual([item['url'] for item in shown['results']], ['https://example.com/', ORIGIN + '/', 'https://example.com/', ORIGIN + '/'])
        self.assertEqual([item.get('page_confirmed') for item in shown['results']], [False, None, False, False])
        absent = record([{'title': '他社', 'url': goto('A'), 'site': 'https://example.com'}, {'title': '動画', 'url': goto('B'), 'site': 'YouTube · 別の会社'}])
        self.assertEqual((absent['official_link_observed'], absent['first_position']), (False, None))
        # 自社名が題名にあっても、似たドメインや表示のない行からは公式と判定しない。
        for item in ({'title': 'SenpAI Lab', 'url': goto('A')}, {'title': 'SenpAI Lab', 'url': goto('A'), 'site': 'senpai-lab'}):
            unknown = record([{'title': '他社', 'url': goto('Z'), 'site': 'https://example.com'}, item])
            self.assertEqual((unknown['official_link_observed'], unknown['first_position']), (None, None))
            with TemporaryDirectory() as folder:
                path = Path(folder) / 'google-local-S139.json'
                path.write_text(json.dumps(unknown), encoding='utf-8')
                self.assertIsNone(search_rounds.observed_web_record(path, row))
                # 修正前に「表示なし」と保存した記録も、判定できない回として取り直す。
                path.write_text(json.dumps({**unknown, 'official_link_observed': False}), encoding='utf-8')
                self.assertIsNone(search_rounds.observed_web_record(path, row))
        self.assertFalse(record([{'title': '類似', 'url': goto('A'), 'site': 'https://senpai-lab.com.example.net'}])['official_link_observed'])
        # 実画面にあり得る表記（日本語ドメイン・ポート・接頭辞なし・投稿サービス）は、他社として読み取れる。
        for site, url in {'https://相談.jp › 料金': 'https://相談.jp/', 'https://example.com:8443 › a': 'https://example.com/', 'example.co.jp › a': 'https://example.co.jp/',
                          'Facebook · 明石の会社': 'https://www.facebook.com/', 'Instagram · name': 'https://www.instagram.com/'}.items():
            other = record([{'title': '他社', 'url': goto('A'), 'site': site}])
            self.assertEqual((other['official_link_observed'], other['results'][0]['url']), (False, url), site)
        self.assertTrue(record([{'title': '公式', 'url': goto('A'), 'site': 'senpai-lab.com › 支援内容'}])['official_link_observed'])
        # 2026-12-24の実画面の表記。サイト名の欄は評価数と日付だけで、サービス名は別の行にある。
        for name, site, url in (('note\xa0·\xa0あき / 明石の人', '高評価 2 件 · 10 か月前', 'https://note.com/'), ('Instagram\xa0·\xa0name', '6 か月前', 'https://www.instagram.com/')):
            post = record([{'title': '投稿', 'url': goto('A'), 'site': site, 'name': name}])
            self.assertEqual((post['official_link_observed'], post['results'][0]['url'], post['results'][0]['page_confirmed']), (False, url, False))
        unread = record([{'title': '投稿', 'url': goto('A'), 'site': '6 か月前', 'name': '知らないサービス · 名前'}])
        self.assertEqual((unread['official_link_observed'], unread['results'][0]['site_label']), (None, '知らないサービス · 名前｜6 か月前'))
        for site in ('知らないサービス · 名前', 'SenpAI Lab'):
            self.assertIsNone(record([{'title': '不明', 'url': goto('A'), 'site': site}])['official_link_observed'], site)
        # 行き先のない従来の中継リンクも消さずに、サイト名で判定する。
        empty = 'https://www.google.com/url?sa=t'
        self.assertIsNone(record([{'title': '他社', 'url': 'https://example.com/'}, {'title': '不明', 'url': empty}])['official_link_observed'])
        self.assertTrue(record([{'title': '公式', 'url': empty, 'site': ORIGIN}])['official_link_observed'])
        # 公式より上に判定できない結果が残れば、掲載だけを確定して順位は決めない。
        above = record([{'title': '不明', 'url': goto('A')}, {'title': '公式', 'url': goto('B'), 'site': ORIGIN}])
        self.assertEqual((above['official_link_observed'], above['first_position']), (True, None))
        below = record([{'title': '公式', 'url': goto('B'), 'site': ORIGIN}, {'title': '不明', 'url': goto('A')}])
        self.assertEqual((below['official_link_observed'], below['first_position']), (True, 1))

    def test_unreadable_site_names_are_left_as_a_reason(self):
        """取得できても公式サイトの有無を判定できない語は、成功にせず理由と語数を残す。"""
        import connection_state
        rows = [{'検索ID': 'S139', '検索語': '明石 AI 業務自動化'}, {'検索ID': 'S135', '検索語': '明石 AI 業務効率化'}]
        def run(second):
            raw = [{'signedOut': True, 'query': row['検索語'], 'language': 'ja', 'region': 'jp', 'footer': '明石市、兵庫県 - ソース: あなたの IP アドレス',
                    'results': [{'title': '結果', 'url': 'https://www.google.com/goto?url=A', 'site': site}]} for row, site in zip(rows, ('https://example.com', second))]
            with patch.object(browser, 'run_request', return_value={'status': 'ok', 'records': raw, 'detail': '取得しました'}):
                return browser.execute_work_chrome(rows, 'google-incognito', None, ORIGIN)
        self.assertEqual((run('https://example.net')['status'], run('https://example.net')['detail']), ('ok', '取得しました'))
        result = run('読めない表示')
        self.assertEqual((result['status'], len(result['records'])), ('partial', 2))
        self.assertIn('（1語）', result['detail'])
        self.assertFalse(connection_state.limited(result['detail'], 'google-local'))
        self.assertEqual(connection_state.classify(result['detail'], 'google-local'), 'answer')


if __name__=='__main__':
    unittest.main()
