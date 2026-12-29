"""tmuxの独立した担当と、通信しない公開HTML検査。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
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
        with patch.dict(os.environ, TMUX='active'):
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

    def test_chromium_checks_only_the_downloaded_document(self):
        doc = '<h1>確認すること</h1>'
        with patch.object(subprocess,'run',return_value=subprocess.CompletedProcess([],0,'{"h1":1}')) as launch:
            self.assertEqual(regional_pages.audit(doc),{'h1':1})
            self.assertEqual(launch.call_args.kwargs['input'],doc)
        with patch.object(subprocess,'run',side_effect=OSError('未起動')),self.assertRaises(ValueError):
            regional_pages.audit(doc)
        self.assertEqual(len(regional_pages.scheduled([{'url':next(iter(regional_pages.AREA))}],10)),4)
