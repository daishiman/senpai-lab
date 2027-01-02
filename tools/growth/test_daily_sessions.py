"""tmuxの独立した担当と、通信しない公開HTML検査。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, MagicMock
import json
import os
import subprocess
import sys
import unittest

import search_cycle
import daily_sessions as jobs
import regional_pages


class DailySessionTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.servers = set()
        self.enterContext(patch('ai_review.subscription_env', return_value={'PATH': '/bin:/usr/bin'}))
        # 2つの担当は並行して動く。担当ごとに環境変数を書き換えて戻すと、もう片方の確認と競合する。
        self.enterContext(patch.dict(os.environ, TMUX='active'))

    def launch(self, args, **options):
        self.assertEqual(args[0:2], ['tmux','-L'])
        self.assertEqual(options['env'], {'PATH':'/bin:/usr/bin'})
        if 'kill-server' in args:
            return
        source, session = args[-2:]
        self.assertIn('new-session', args)
        self.assertEqual(args[2], session)
        self.assertNotIn('資料', args)
        self.assertNotIn(session, self.servers)
        self.servers.add(session)
        try:
            jobs.worker(Path(source), session)
        except (ValueError, RuntimeError):
            pass

    def test_two_new_servers_for_each_decision_and_each_review(self):
        def generate(folder, question, schema, settings, *, provider):
            folder.mkdir(parents=True,exist_ok=True)
            self.assertEqual(question,'資料')
            return {'verdict':provider}
        with patch('subprocess.run',side_effect=self.launch),patch.object(search_cycle,'daily_ai_json',side_effect=generate):
            for step in ('propose','review'):
                answers=jobs.pair(self.root/step,'資料',{}, {})
                self.assertEqual(answers,{'claude':{'verdict':'claude'},'codex':{'verdict':'codex'}})
        self.assertEqual(len(self.servers),4)
        self.assertEqual(len(list(self.root.glob('*/*/session.json'))),4)

    def test_partial_result_is_never_enough(self):
        def run():
            return jobs.in_tmux(self.root,'資料',{},{},provider='claude')
        with patch('subprocess.run',side_effect=self.launch):
            for error in (search_cycle.AIReviewUnavailable('待機'),search_cycle.AIReviewExecutionError('実行失敗')):
                with patch.object(search_cycle,'daily_ai_json',side_effect=error),self.assertRaises(type(error)):
                    run()
        with patch('subprocess.run'),patch('time.sleep'),self.assertRaises(search_cycle.AIReviewExecutionError):
            run()
        with self.assertRaises(ValueError):
            jobs.in_tmux(self.root,'資料',{},{},provider='other')
        source=self.root/'input.json'
        source.write_text(json.dumps([str(self.root),'資料',{},{},'claude']))
        with self.assertRaises(RuntimeError):
            jobs.worker(source,'seo-codex-invalid')
        with patch('subprocess.run',side_effect=OSError('tmux unavailable')),self.assertRaises(OSError):
            run()

    def test_static_comparison_queries_cdp_offline_and_closes_chromium(self):
        library = MagicMock()
        browser = library.sync_api.sync_playwright.return_value.__enter__.return_value.chromium.launch.return_value
        context = browser.new_context.return_value
        transport = context.new_cdp_session.return_value
        transport.send.side_effect = lambda method, *args: (
            {'root':{'nodeId':8}} if method == 'DOM.getDocument' else {'nodeIds':[19]})
        with patch.dict(sys.modules, {'playwright':library, 'playwright.sync_api':library.sync_api}):
            result = regional_pages.inspect_html('<h1>業務の相談</h1>')
            self.assertEqual(result['h1'],1)
            self.assertEqual(result['tables'],1)
            browser.new_context.assert_called_once_with(offline=True,java_script_enabled=False,service_workers='block')
            context.new_page.return_value.goto.assert_not_called()
            blocked = MagicMock()
            context.route.call_args.args[1](blocked)
            blocked.abort.assert_called_once()
            browser.close.assert_called_once()
            transport.send.side_effect = RuntimeError('CDP unavailable')
            with self.assertRaises(RuntimeError):
                regional_pages.inspect_html('<h1>確認待ち</h1>')
            self.assertEqual(browser.close.call_count,2)
            # ヘッドレス検査専用のCLI入口も、構造の件数だけを標準出力に返す。
            import io
            import runpy
            transport.send.side_effect = lambda method, *args: (
                {'root':{'nodeId':12}} if method == 'DOM.getDocument' else {'nodeIds':[]})
            with patch('sys.stdin',io.StringIO('<script>任意の文言</script>')),patch('sys.stdout',new_callable=io.StringIO) as output:
                runpy.run_path(regional_pages.__file__, run_name='__main__')
            self.assertEqual(json.loads(output.getvalue())['h1'],0)
            self.assertNotIn('任意の文言',output.getvalue())

    def test_chromium_checks_only_the_downloaded_document(self):
        doc = '<h1>確認すること</h1>'
        with patch.object(subprocess,'run',return_value=subprocess.CompletedProcess([],0,'{"h1":1}')) as launch:
            self.assertEqual(regional_pages.audit(doc),{'h1':1})
            self.assertEqual(launch.call_args.kwargs['input'],doc)
        with patch.object(subprocess,'run',side_effect=OSError('未起動')),self.assertRaises(ValueError):
            regional_pages.audit(doc)
        self.assertEqual(len(regional_pages.scheduled([{'url':next(iter(regional_pages.AREA))}],10)),4)
