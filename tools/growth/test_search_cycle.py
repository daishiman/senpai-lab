from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import improve
import insights
import search_cycle as c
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

    def test_daily_improvement_once_records_combined_evidence(self):
        def run(origin,day,**kwargs):
            self.assertTrue(kwargs['daily']['settings']['subscription_only'])
            path=self.history/'improvements'/day.isoformat()/'status.json'
            path.parent.mkdir(parents=True,exist_ok=True)
            write_json(path,{'status':'updated','path':'/services/training/','detail':'改善','next_evaluation':'2027-01-09'})
        def release(*args, **kwargs):
            p=self.history/'releases'/'2026-12-19-daily.json';p.parent.mkdir()
            write_json(p,{'status':'pending','detail':'変更はローカル'})
        with patch.object(c,'practice_snapshot',return_value=[]),patch.object(c,'settings',return_value=CONF),patch.object(c,'visibility_summary',return_value={'index':{}}),              patch.object(c,'daily_candidates',return_value=[]),patch.object(c,'summarize',return_value={'runs':[]}),              patch.object(c,'allowed',return_value=(True,'通常枠')),patch.object(improve,'run',side_effect=run) as actual,              patch('release.clean_start',return_value=False),patch('release.release',side_effect=release):
            result=c.improve_day(self.path,self.history,self.private,ORIGIN,NOW,self.analysis)
            self.assertEqual(result['status'],'updated')
            self.assertEqual(result['release']['status'],'pending')
            self.assertEqual(result['planned_rounds'],3)
            self.assertEqual(c.improve_day(self.path,self.history,self.private,ORIGIN,NOW,self.analysis),result)
            self.assertEqual(actual.call_count,1)

    def test_sync_and_commands(self):
        with patch('knowledge.analyze',return_value=self.analysis),patch('insights.build',return_value={'origin':ORIGIN}),              patch('admin_analytics.sync',return_value=True) as sync:
            _, result=c.sync_dashboard(self.path,self.history,self.private,ORIGIN,NOW)
            self.assertTrue(result)
            self.assertEqual(sync.call_count,1)
            _, result=c.sync_dashboard(self.path,self.history,self.private,ORIGIN,NOW,do_sync=False)
            self.assertIsNone(result)
        with patch.object(c,'settings',return_value=CONF),patch.object(c,'round_capture',return_value={'status':'partial','detail':'一部取得'}),              patch.object(c,'sync_dashboard',return_value=(self.analysis,None)) as sync,patch.object(c,'improve_day',return_value={'status':'skipped','detail':'保留'}):
            self.assertEqual(c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW,'search-round',no_sync=True),1)
            self.assertEqual(c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW,'search-improve',prepare_only=True),0)
            self.assertEqual(sync.call_count,3)
        with patch.object(c,'settings',return_value={}):
            self.assertEqual(c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW,'search-round'),1)

    def test_unavailable_round_and_generation_invalid(self):
        with patch.object(c,'settings',return_value=CONF),patch.object(c,'round_capture',return_value=None):
            self.assertEqual(c.run_cycle(self.path,self.history,self.private,ORIGIN,NOW,'search-round'),0)
        with patch.object(c,'allowed',side_effect=[(False,'上限'),(True,'Max')]),              patch.object(c.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout='{"structured_output":null}')),self.assertRaises(ValueError):
            c.daily_ai_json(self.path/'invalid','public',{},CONF)
        with patch.object(c,'settings',return_value=CONF),patch.object(c,'visibility_summary',return_value={'index':{}}),              patch.object(c,'daily_candidates',return_value=[]),patch.object(c,'summarize',return_value={'runs':[]}),              patch.object(c,'allowed',return_value=(False,'上限')),patch.object(improve,'run',side_effect=ValueError('failure')),patch('release.clean_start',return_value=False):
            result=c.improve_day(self.path,self.history,self.private,ORIGIN,NOW,self.analysis)
            self.assertEqual(result['status'],'failed')

    def test_failed_search_refresh_does_not_use_stale_data_for_improvement(self):
        with patch.object(c, 'settings', return_value=CONF), patch('measurements.refresh_search', return_value=1), \
                patch.object(c, 'sync_dashboard', return_value=(self.analysis, True)), patch.object(c, 'improve_day') as improve_day:
            self.assertEqual(c.run_cycle(self.path, self.history, self.private, ORIGIN, NOW, 'search-improve'), 1)
            improve_day.assert_not_called()
        status = json.loads((self.history / 'search-cycle' / NOW.date().isoformat() / 'status.json').read_text())
        self.assertEqual(status['status'], 'pending')

    def test_digest_reviews_only_actual_same_question_records(self):
        folder = self.history / 'aio/intraday/2026-12-19/13'
        folder.mkdir(parents=True)
        question = 'SenpAI Labの支援内容は？'
        record = {'AI':'codex','質問ID':'Q101','質問':question,'回答':'観測した回答'}
        write_json(folder/'codex-Q101.json', record)
        write_json(folder/'claude-Q101.json', {**record,'AI':'claude','質問':'別の質問'})
        write_json(folder/'grok-Q101.json', {**record,'AI':'違う媒体'})
        status = {'provider_questions':{'codex':['Q101'],'claude':['Q101'],'grok':['Q101'],'gemini':['Q102']}}
        with patch.object(c,'round_records',return_value=[(folder,status)]), \
                patch('aio_observations.questions',return_value={'Q101':{'質問':question}}), \
                patch.object(c.brand_service_review,'review_day',return_value={'status':'reviewed'}) as run:
            self.assertEqual(c.evaluate_service_answers(self.path,self.history,ORIGIN,NOW,CONF),{'status':'reviewed'})
        self.assertEqual(run.call_args.args[4],[record])

if __name__=='__main__':
    unittest.main()
