import json
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import subprocess

from aio_quality import REREAD
import aio_quality_review
import search_rounds as r
from chrome_observation import UNREACHABLE, STALE_EXTENSION
from monitor_common import JST, write_json
import operating_schedule

ORIGIN = 'https://senpai-lab.com'
DAY = date(2026, 12, 19)
NOW = datetime(2026, 12, 19, 19, 1, tzinfo=JST)
CONF = {'enabled': True, 'subscription_only': True}

def neutral_context(provider='google'):
    return {'session':'fresh-browser-context','account':'signed-out','query_confirmed':True,
            'initial_cookie_count':0,'cache_disabled':True,'language_requested':'ja','region_requested':'jp',
            'personalization':'disabled-requested' if provider == 'google' else 'fresh-session'}

SIGNED_OUT = {'session': 'work-chrome-incognito', 'session_isolated': True, 'account': 'signed-out', 'query_confirmed': True}
SIGNED_IN = {'session': 'work-chrome-profile', 'session_isolated': False, 'account': 'signed-in', 'query_confirmed': True}

class SearchRoundsTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.history = Path(tmp.name)
        self.target = self.history / 'target'
        self.target.mkdir()
        self.rows = r.questions()
        self.web = r.web_catalog()
        # 画面の自動検索は2026-12-26に止めた。止めるまでの記録の形は、止める前の日程に戻して確かめる。
        self.stop = self.enterContext(patch.object(r, 'SCREEN_SEARCH_STOP', datetime.max))
        self.hours = self.enterContext(patch.object(r, 'search_hours', return_value=(7, 13, 19)))

    def test_screen_search_never_starts_after_the_stop(self):
        self.hours.side_effect, now = operating_schedule.search_hours, datetime(2026, 12, 26, 13, tzinfo=JST)
        with patch.object(r, 'SCREEN_SEARCH_STOP', operating_schedule.SCREEN_SEARCH_STOP), patch.object(r, 'browser_batch') as browser:
            for at, hour in ((now.replace(hour=15), 13), (now + timedelta(days=1), 13), (now + timedelta(days=2, hours=-6), 7), (now + timedelta(days=1, hours=-2), 11)):
                self.assertIsNone(r.round_capture(r.ROOT, self.history, self.history, ORIGIN, at, hour=hour, retry_missing=True))
        browser.assert_not_called()
        self.assertEqual(r.daily_candidates(self.history, ORIGIN, date(2026, 12, 27), {}, {}), [])
        self.assertEqual(list(self.history.rglob('status.json')), [])

    def test_aggregate_metrics_null_when_no_ga4_days_observed(self):
        scope = {'missing': ['2026-12-19'] * 7, 'previous_missing': ['2026-12-12'] * 7,
                 'current': {'sessions': 0, 'events': {}}, 'previous': {'sessions': 0}}
        metrics = r.aggregate_metrics({'scopes': {'ga4': scope}}, '/')['ga4']
        for period in ('current', 'previous'):
            self.assertTrue(all(value is None for value in metrics[period].values()))
        scope['missing'].pop()
        metrics = r.aggregate_metrics({'scopes': {'ga4': scope}}, '/')['ga4']
        self.assertEqual(metrics['current']['sessions'], 0)
        self.assertEqual(metrics['current']['contact_events'], {})

    def test_search_totals_distinguish_zero_records_from_missing_days(self):
        def totals(missing, data):
            scope = {'missing': [], 'previous_missing': missing, 'current': {'/': [212, 22]}, 'previous': data}
            metrics = r.aggregate_metrics({'scopes': {'overall': scope}}, '/')
            self.assertIsNone(metrics['generativeAi']['current_total'])  # 取得状況の記録がない
            self.assertEqual(metrics['overall']['current_total'], [212, 22])
            return metrics['overall']['previous_total']
        self.assertEqual(totals([], {}), [0, 0])
        self.assertIsNone(totals(['2026-12-08'], {}))
        self.assertIsNone(totals(None, {}))
        self.assertEqual(totals(['2026-12-08'], {'/': [3, 1]}), [3, 1])

    def test_summary_zeroes_saved_search_totals_only_when_all_days_observed(self):
        folder = self.history / 'search-cycle' / DAY.isoformat()
        folder.mkdir(parents=True)
        entry = {'missing': [], 'previous_missing': [], 'current_total': [212, 22], 'previous_total': None}
        stored = {'status': 'skipped', 'metrics': {'overall': entry, 'generativeAi': {**entry, 'previous_missing': ['2026-12-08']}}}
        write_json(folder / 'status.json', stored)
        metrics = r.summarize(self.history, ORIGIN, DAY)['improvement']['metrics']
        self.assertEqual(metrics['overall']['previous_total'], [0, 0])
        self.assertIsNone(metrics['generativeAi']['previous_total'])
        self.assertEqual(json.loads((folder / 'status.json').read_text()), stored)

    def test_summary_normalizes_saved_metrics_without_rewriting_observation(self):
        folder = self.history / 'search-cycle' / DAY.isoformat()
        folder.mkdir(parents=True)
        stored = {'status': 'skipped', 'metrics': {'ga4': {'missing': ['2026-12-19'] * 7,
                  'previous_missing': [], 'current': {'sessions': 0, 'contact_events': {}},
                  'previous': {'sessions': 0, 'contact_events': {}}}}}
        path = folder / 'status.json'
        write_json(path, stored)
        metrics = r.summarize(self.history, ORIGIN, DAY)['improvement']['metrics']['ga4']
        self.assertEqual(metrics['current'], {'sessions': None, 'contact_events': None})
        self.assertEqual(metrics['previous'], stored['metrics']['ga4']['previous'])
        self.assertEqual(json.loads(path.read_text()), stored)

    def test_google_tokyo_location_cannot_reuse_old_context(self):
        day = date(2026, 12, 23)
        folder = r.folder_for(self.history, day, 13)
        folder.mkdir(parents=True)
        self.assertTrue(r.plan_version_for(day).endswith("-tokyo-device"))
        write_json(folder / "status.json", {"plan_version": r.plan_version_for(day)})
        row = self.web["S203"]
        record = r.web_result("S203", row["検索語"], "google", [{"url": ORIGIN + "/", "title": "公式"}], ORIGIN, NOW.isoformat())
        observation = folder / "google-S203.json"
        for context in (neutral_context(), {**neutral_context(), "city_requested": "東京", "location_method": "simulated-device", "location_text": "明石市 - デバイスに基づく"}, {**neutral_context(), "city_requested": "東京", "location_method": "simulated-device", "location_text": "東京都新宿区 - IPアドレスに基づく"}):
            bad = {**record, "search_context": context}
            write_json(observation, bad)
            self.assertIsNone(r.observed_web_record(observation, row))
        (folder / "status.json").write_text("invalid", encoding="utf-8")
        self.assertIsNone(r.observed_web_record(observation, row))
        valid = {**record, "search_context": {**neutral_context(), "city_requested": "東京", "location_method": "simulated-device", "location_text": "西新宿、東京都新宿区 - デバイスに基づく"}}
        r.retain_browser_records(folder, "google", [row], {"records": [valid]})
        self.assertEqual(r.observed_web_record(observation, row), valid)
        self.assertFalse(r.tokyo_context({**neutral_context(), "city_requested": "東京", "location_method": "simulated-device", "location_text": None}))
        self.assertFalse(r.tokyo_context({**neutral_context(), "city_requested": "東京", "location_method": "physical-ip", "location_text": "東京都 - デバイスに基づく"}))

    def test_local_and_tokyo_are_planned_and_stored_separately(self):
        day = date(2026, 12, 23)
        now = datetime(2026, 12, 23, 13, tzinfo=JST)
        with patch.object(r, 'settings', return_value=CONF), patch.object(r, 'browser_batch',return_value={}) as batches:
            status = r.round_capture(r.ROOT,self.history,self.history,ORIGIN,now)
        self.assertEqual(status['web_provider_queries']['google-local'],status['web_provider_queries']['google'])
        order = [call.args[2] for call in batches.call_args_list]
        self.assertEqual((order[0],order[-1]),('google-local','google'))
        self.assertNotIn('google-signed-in',order)
        self.assertTrue(r.active_run(status,r.ROOT))
        folder = r.folder_for(self.history,day,13)
        row = self.web['S203']
        record = r.web_result('S203',row['検索語'],'google-local',[{'url':ORIGIN+'/','title':'公式'}],ORIGIN,now.isoformat())
        local = {**neutral_context(),'city_requested':None,'location_method':'no-override','location_text':'明石市、兵庫県 - IP アドレスに基づく'}
        tokyo = {**neutral_context(),'city_requested':'東京','location_method':'simulated-device','location_text':'東京都新宿区 - デバイスに基づく'}
        for wrong in (tokyo, neutral_context(), {**local,'location_text':None}):
            write_json(folder/'google-local-S203.json',{**record,'search_context':wrong})
            self.assertIsNone(r.observed_web_record(folder/'google-local-S203.json',row))
        write_json(folder/'google-local-S203.json',{**record,'search_context':local})
        write_json(folder/'google-S203.json',{**record,'provider':'google','search_context':tokyo})
        summary = r.summarize(self.history,ORIGIN,day)
        self.assertEqual(summary['google_location_conditions'],['no-override','simulated-device'])
        by_provider = {row['provider']:row for row in summary['latest'] if row['id']=='S203'}
        self.assertEqual(set(by_provider),{'google-local','google'})
        self.assertEqual(by_provider['google-local']['search_context'],local)
        compared = {row['id']:row for row in summary['location_comparisons']}
        self.assertEqual(set(compared),set(status['web_provider_queries']['google']))
        self.assertEqual((compared['S203']['no_location']['location'],compared['S203']['tokyo']['location']),(local['location_text'],tokyo['location_text']))
        # 取得できなかった語は、掲載なしではなく未取得として残す。
        missing = next(row for key,row in compared.items() if key!='S203')
        self.assertEqual((missing['no_location'],missing['tokyo']),(None,None))
        self.assertTrue(by_provider['google-local']['history'][0]['local_hyogo_confirmed'])
        self.assertEqual(by_provider['google']['search_context'],tokyo)
        self.assertTrue(r.hyogo_local_context(local))
        outside = {**local,'location_text':'東京都新宿区 - IP アドレスに基づく'}
        self.assertTrue(r.local_context(outside))
        self.assertFalse(r.hyogo_local_context(outside))
        write_json(folder/'google-local-S203.json',{**record,'search_context':outside})
        summary = r.summarize(self.history,ORIGIN,day)
        self.assertEqual(next(row['observed'] for row in summary['regional_results'] if row['provider']=='google-local' and row['region']=='兵庫県'),0)
        local_report = next(row for row in summary['latest'] if row['provider']=='google-local')
        self.assertFalse(local_report['local_hyogo_confirmed'])
        self.assertFalse(local_report['history'][0]['local_hyogo_confirmed'])
        with patch.object(r,'repeated_misses',return_value=[]) as missed:
            r.daily_candidates(self.history,ORIGIN,day,{}, {ORIGIN+'/':'2026-12-19T00:00:00+09:00'})
        self.assertFalse(any(row['provider']=='google-local' for row in missed.call_args.args[0]))

    def test_google_access_limit_keeps_both_plans_and_other_providers(self):
        now = datetime(2026,12,23,13,tzinfo=JST)
        def batch(root,target,mode,rows,origin,config,private):
            return {'google-local-S203':'本人確認が必要です'} if mode=='google-local' else {}
        with patch.object(r,'settings',return_value=CONF), patch.object(r,'browser_batch',side_effect=batch) as batches:
            status = r.round_capture(r.ROOT,self.history,self.history,ORIGIN,now)
        modes = [call.args[2] for call in batches.call_args_list]
        self.assertIn('google-local',modes)
        self.assertNotIn('google',modes)
        self.assertIn('bing',modes)
        self.assertEqual(status['web_provider_queries']['google-local'],status['web_provider_queries']['google'])
        self.assertIn('google',status['failures'])
        self.assertEqual(status['status'],'partial')
        self.assertTrue(r.active_run(status,r.ROOT))

    def google_batches(self, outcome):
        """Googleの各まとまりの結果を差し替えて1回分を実行し、呼び出し順と記録を返す。"""
        now, calls = datetime(2026,12,24,19,tzinfo=JST), []
        def batch(root,target,mode,rows,origin,config,private):
            calls.append((mode,[row.get('検索ID') for row in rows]))
            return outcome(mode, sum(call[0] == mode for call in calls))
        with patch.object(r,'settings',return_value=CONF), patch.object(r,'browser_batch',side_effect=batch):
            status = r.round_capture(r.ROOT,self.history,self.history,ORIGIN,now)
        return calls, status

    def test_both_google_conditions_take_priority_words_first(self):
        calls, status = self.google_batches(lambda mode, count: {})
        google = [call for call in calls if call[0] in ('google-local','google')]
        self.assertEqual([mode for mode,_ in google],['google-local','google','google-local','google'])
        first = r.fixed_web_for(date(2026,12,24))
        self.assertEqual([set(ids) for _,ids in google[:2]],[set(first)]*2)
        # Googleのまとまりは続けて実行せず、語の欠け・重複もない。
        positions = [index for index,call in enumerate(calls) if call in google]
        self.assertTrue(all(after - before > 1 for before,after in zip(positions,positions[1:])))
        for provider in ('google-local','google'):
            ids = [sid for mode,group in google if mode == provider for sid in group]
            self.assertEqual(sorted(ids),sorted(status['web_queries']))
        self.assertEqual(sorted(mode for mode,_ in calls if mode not in ('google-local','google')),sorted(['bing',*status['primary_providers']]))
        self.assertTrue(r.active_run(status,r.ROOT))

    def test_google_stops_both_conditions_after_challenge_and_keeps_reason(self):
        challenge = '検索サービスが本人確認またはアクセス制限を要求しています'
        # 位置指定なしの残りで止まった場合、東京は重点語まで取得済みで、残りは送らない。
        calls, status = self.google_batches(lambda mode, count: {mode: challenge} if (mode,count) == ('google-local',2) else {})
        self.assertEqual([mode for mode,_ in calls if mode in ('google-local','google')],['google-local','google','google-local'])
        self.assertEqual(status['failures']['google-local'],challenge)
        self.assertIn('未取得',status['failures']['google'])
        # 東京の重点語で止まった場合も、位置指定なしの残りは送らない。
        self.reset()
        calls, status = self.google_batches(lambda mode, count: {mode: challenge} if mode == 'google' else {})
        self.assertEqual([mode for mode,_ in calls if mode in ('google-local','google')],['google-local','google'])
        self.assertEqual(status['failures']['google'],challenge)
        self.assertIn('東京指定のGoogleで',status['failures']['google-local'])

    def test_later_challenge_is_not_hidden_by_earlier_temporary_failure(self):
        challenge, temporary = '検索サービスが本人確認またはアクセス制限を要求しています', '仕事用Chromeの検索期限を超過しました'
        calls, status = self.google_batches(lambda mode, count: {mode: temporary if count == 1 else challenge} if mode == 'google-local' else {})
        self.assertEqual(status['failures']['google-local'],challenge)
        self.assertEqual([mode for mode,_ in calls if mode in ('google-local','google')],['google-local','google','google-local'])
        self.reset()
        unread = 'サイト名を読めない検索結果が残り、公式サイトの有無を判定できません（1語）'
        _, status = self.google_batches(lambda mode, count: {mode: temporary if count == 1 else unread} if mode == 'google' else {})
        self.assertEqual(status['failures']['google'],f'{temporary}／{unread}')

    def test_tokyo_and_local_run_in_separate_rounds_with_every_word(self):
        day = date(2026,12,25)
        def capture(hour):
            calls = []
            def batch(root,target,mode,rows,origin,config,private):
                calls.append((mode,[row.get('検索ID') for row in rows]))
                return {}
            with patch.object(r,'settings',return_value=CONF), patch.object(r,'browser_batch',side_effect=batch):
                return calls, r.round_capture(r.ROOT,self.history,self.history,ORIGIN,datetime(2026,12,25,hour,tzinfo=JST))
        planned = {}
        for hour, used, unused in ((7,'google','google-local'),(13,'google-local','google'),(19,'google','google-local')):
            calls, status = capture(hour)
            groups = [ids for mode,ids in calls if mode == used]
            self.assertNotIn(unused,[mode for mode,_ in calls])
            self.assertNotIn(unused,status['web_provider_queries'])
            self.assertEqual(set(groups[0]),set(r.fixed_web_for(day)))
            self.assertEqual(sorted(sid for ids in groups for sid in ids),sorted(status['web_queries']))
            self.assertIn(len(status['web_queries']),(33,34,35))
            self.assertTrue(r.active_run(status,r.ROOT))
            # 予定と違う条件で行った回は、現行の計画として数えない。
            swapped = {**status,'web_provider_queries':{unused:status['web_queries']}}
            self.assertFalse(r.active_run(swapped,r.ROOT))
            planned[hour] = status['web_queries']
        self.assertEqual(planned[7],planned[13])

        def store(hour, provider, sid, links, location=None):
            context = {**neutral_context(),'city_requested':None,'location_method':'no-override','location_text':location or '明石市、兵庫県 - IP アドレスに基づく'} if provider == 'google-local' else \
                {**neutral_context(),'city_requested':'東京','location_method':'simulated-device','location_text':'東京都新宿区 - デバイスに基づく'}
            record = r.web_result(sid,self.web[sid]['検索語'],provider,links,ORIGIN,datetime(2026,12,25,hour,tzinfo=JST).isoformat())
            write_json(r.folder_for(self.history,day,hour)/f'{provider}-{sid}.json',{**record,'provider':provider,'search_context':context})
        top, other = {'url':ORIGIN+'/','title':'公式'}, {'url':'https://example.com/','title':'他社'}
        store(7,'google','S203',[top]); store(13,'google-local','S203',[other,top]); store(19,'google','S203',[other,top])
        store(7,'google','S135',[other]); store(13,'google-local','S135',[top])
        store(7,'google','S137',[top]); store(13,'google-local','S137',[top],'東京都新宿区 - IP アドレスに基づく')
        summary = r.summarize(self.history,ORIGIN,day)
        self.assertEqual(summary['google_hours'],{'google':[7,19],'google-local':[13]})
        rows = {(row['slot'],row['id']):row for row in summary['location_comparisons']}
        evening = set(planned[13]) & set(planned[19])
        self.assertEqual(len(rows),len(planned[13])+len(evening))
        self.assertTrue(set(r.fixed_web_for(day)) <= evening)
        morning = rows[(13,'S203')]
        self.assertEqual([(morning[side]['slot'],morning[side]['position']) for side in ('tokyo','no_location')],[(7,1),(13,2)])
        self.assertEqual([rows[(19,'S203')][side]['slot'] for side in ('tokyo','no_location')],[19,13])
        self.assertIsNone(rows[(19,'S135')]['tokyo'])
        self.assertEqual(summary['location_trend'],[{'date':'2026-12-25','planned':len(rows),'paired':4,'tokyo_higher':1,'same':1,
            'local_higher':0,'tokyo_only':0,'local_only':1,'neither':0,'unknown':1}])

    def reset(self):
        """同じ時間帯をもう一度初回として実行するため、この試験の記録だけを消す。"""
        (r.folder_for(self.history,date(2026,12,24),19)/'status.json').unlink()

    def test_tokyo_summary_keeps_old_location_in_legacy(self):
        day = date(2026, 12, 23)
        row = self.web['S203']
        for hour, context in ((7, neutral_context()), (13, {**neutral_context(), 'city_requested': '東京', 'location_method': 'simulated-device', 'location_text': '東京都新宿区 - デバイスに基づく'})):
            folder = r.folder_for(self.history, day, hour)
            folder.mkdir(parents=True)
            write_json(folder / 'status.json', {'origin': ORIGIN, 'date': day.isoformat(), 'slot': hour, 'questions': [], 'providers': [], 'web_queries': ['S203'], 'web_provider_queries': {'google': ['S203']}, 'started_at': NOW.isoformat(), 'plan_version': 'old-local' if hour == 7 else r.plan_version_for(day)})
            record = r.web_result('S203', row['検索語'], 'google', [{'url': ORIGIN + '/', 'title': '公式'}], ORIGIN, NOW.isoformat())
            write_json(folder / 'google-S203.json', {**record, 'search_context': context})
        summary = r.summarize(self.history, ORIGIN, day)
        self.assertEqual(summary['google_search_city'], '東京')
        current = [row for row in summary['latest'] if row['provider'] == 'google']
        legacy = [row for row in summary['legacy_latest'] if row['provider'] == 'google']
        self.assertEqual([item['slot'] for item in current[0]['history']], [13])
        self.assertEqual([item['slot'] for item in legacy[0]['history']], [7])
        self.assertEqual(next(row['observed'] for row in summary['regional_results'] if row['region'] == '兵庫県' and row['provider'] == 'google'), 1)

    def test_plan_is_broad_fixed_and_rotating(self):
        self.assertIn('Q267', r.QUESTION_FIXED)
        self.assertIn('Q305', r.QUESTION_FIXED)
        self.assertTrue({'S139', 'S190', 'S203', 'S204'} <= set(r.WEB_FIXED))
        self.assertIn('Q308', r.QUESTION_FIXED)
        self.assertEqual(r.QUESTION_ROUTES['Q308'], '/')
        self.assertEqual(r.QUESTION_ROUTES['Q283'], '/services/workflows/')
        self.assertEqual(r.focus_for('Q308')['primaryPath'], '/')
        self.assertTrue({'S139','S190','S135','S136','S111','S123','S041','S137'} <= set(r.WEB_FIXED))
        self.assertTrue({'Q305','Q265','Q267','Q271','Q281','Q308'} <= set(r.QUESTION_FIXED))
        self.assertEqual(self.web['S203']['検索語'], '兵庫 AI 業務効率化')
        self.assertEqual(self.web['S203']['照合先'], '/')
        self.assertEqual(self.web['S204']['検索語'], '兵庫 AI 業務効率化 導入支援')
        self.assertEqual(self.web['S204']['照合先'], '/services/ai-adoption/')
        self.assertEqual({self.web[key]['検索語'] for key in r.WEB_FIXED if key in ('S135', 'S136', 'S137')},
                         {'明石 AI 業務効率化', '明石 AI 導入支援', '明石 AI'})
        self.assertEqual(r.RANKING_WEB_IDS, ('S135', 'S203'))
        self.assertEqual(r.SECONDARY_WEB_IDS, ('S137', 'S027'))
        self.assertEqual({row['query'].lower() for row in r.RANKING_GOALS['web']}, {'明石 ai 業務効率化', '兵庫 ai 業務効率化'})
        seen_q, seen_s = set(), set()
        for offset in range(60):
            for hour in r.HOURS:
                qs, ss = r.plan(r.ROOT, DAY+timedelta(days=offset), hour)
                if DAY + timedelta(days=offset) >= r.BRAND_DAILY_START and hour == r.DAILY_HOUR:
                    self.assertIn('Q101', qs)
                    self.assertIn(len(set(qs)), (10, 11))
                else:
                    self.assertEqual(len(set(qs)), 10)
                if DAY + timedelta(days=offset) >= r.BUSINESS_WEB['startOn']:
                    self.assertIn(len(set(ss)), range(31, 36) if DAY + timedelta(days=offset) >= r.TROUBLE_WEB['startOn'] else (33, 34, 35))
                    self.assertEqual(tuple(ss[:2]), r.RANKING_WEB_IDS)
                    self.assertIn('S208', ss)
                    self.assertIn('S209', ss)
                elif DAY + timedelta(days=offset) >= r.RANKING_GOALS['startOn']:
                    self.assertIn(len(set(ss)), (14, 15))
                    self.assertEqual(tuple(ss[:2]), r.RANKING_WEB_IDS)
                else:
                    self.assertEqual(len(set(ss)), 14)
                self.assertTrue(set(r.QUESTION_FIXED) <= set(qs))
                self.assertTrue(r.fixed_web_for(DAY+timedelta(days=offset)) <= set(ss))
                for region, group in r.region_rotation(r.ROOT).items():
                    self.assertTrue(set(group['ai']) & set(qs), region)
                    self.assertTrue(set(group['web']) & set(ss), region)
                self.assertEqual(sum(r.region_label(self.rows[q]['質問']) == '明石' for q in r.QUESTION_FIXED),4)
                seen_q.update(qs)
                seen_s.update(ss)
        self.assertEqual(seen_q,r.MONITORED_QUESTION_IDS)
        self.assertEqual(seen_s,r.MONITORED_WEB_IDS)
        self.assertTrue({'Q305','Q306','Q307'} <= seen_q)
        self.assertTrue({'S190','S191','S201'} <= seen_s)
        self.assertNotIn('Q306', r.BUYER_QUESTION_IDS)
        self.assertNotIn('S201', r.BUYER_WEB_IDS)
        for identifier in seen_q & r.BUYER_QUESTION_IDS:
            self.assertRegex(self.rows[identifier]['質問'], '明石|神戸|兵庫|加古川|姫路')
        for identifier in seen_s & r.REGIONAL_WEB_IDS:
            self.assertRegex(self.web[identifier]['検索語'], '明石|神戸|兵庫|加古川|姫路')
        self.assertIsNone(r.slot(NOW.replace(hour=6)))
        self.assertEqual(r.slot(NOW.replace(hour=14)),13)

    def test_regional_business_and_trouble_terms_complete_every_two_days(self):
        pairs = {identifier for pair in r.BUSINESS_WEB['rotationPairs'] for identifier in pair}
        self.assertEqual((r.BUSINESS_WEB['pairsPerRound'], r.TROUBLE_WEB['businessPairsPerRound'], r.TROUBLE_WEB['perRound']), (10, 6, 6))
        # 東京指定（7時・19時）は2日、位置指定なし（13時）は4日で、企業向けの全組と困りごとの全語を確認する。
        for hours, days in (((7, 19), 2), ((13,), 4)):
            for start in range(7):
                seen = set()
                for offset in range(days):
                    day = r.TROUBLE_WEB['startOn'] + timedelta(days=start + offset)
                    for hour in hours:
                        _, web = r.plan(r.ROOT, day, hour)
                        self.assertTrue({'S208', 'S209'} <= set(web))
                        self.assertEqual(len(web), len(set(web)))
                        self.assertEqual(len(r.TROUBLE_WEB_IDS & set(web)), 6)
                        seen.update(web)
                self.assertTrue(pairs | r.TROUBLE_WEB_IDS <= seen, (hours, start))
        self.assertEqual(self.web['S208']['検索語'], '兵庫 AI 自動化')
        self.assertEqual(self.web['S209']['検索語'], '明石 AI 自動化')
        self.assertTrue(pairs | r.TROUBLE_WEB_IDS <= set(r.RANKING_GOALS['evaluationWeb']))
        self.assertFalse(r.BUSINESS_WEB['only'] & set(r.plan(r.ROOT, date(2026, 12, 22), 13)[1]))

    def test_trouble_terms_start_on_their_day_without_changing_the_plan_version(self):
        start = r.TROUBLE_WEB['startOn']
        for hour in r.HOURS:
            self.assertFalse(r.TROUBLE_WEB_IDS & set(r.plan(r.ROOT, start - timedelta(days=1), hour)[1]))
        self.assertEqual(r.plan_version_for(start), r.plan_version_for(start - timedelta(days=1)))
        self.assertTrue(r.TROUBLE_WEB_IDS <= r.IMPROVEMENT_WEB_IDS)
        texts = [self.web[identifier]['検索語'] for identifier in r.TROUBLE_WEB['terms']]
        self.assertTrue(any('明石' in text for text in texts) and any('兵庫' in text for text in texts))
        # AIと書かずに困りごとだけを入力する会社が対象。
        self.assertLessEqual(sum('AI' in text for text in texts), 1)

    def test_trouble_terms_reject_invalid_configuration(self):
        source = json.loads((r.ROOT / 'site/src/data/search-intents.json').read_text())
        trouble = source['troubleWeb']
        for invalid in ({'terms': []}, {'terms': ['S232', 'S232']}, {'terms': ['S999']}, {'terms': ['S135']}, {'perRound': 0},
                        {'perRound': 21}, {'perRound': True}, {'businessPairsPerRound': 0}, {'businessPairsPerRound': 21}):
            with self.subTest(invalid), self.assertRaises(ValueError):
                r.trouble_web({**source, 'troubleWeb': {**trouble, **invalid}}, self.web, 20)
        path = self.history / 'site/src/data/search-intents.json'
        path.parent.mkdir(parents=True)
        cluster = next(row for row in source['clusters'] if row['id'] == 'company-troubles')
        cluster['queries'].append(self.web['S135']['検索語'])
        write_json(path, {**source, 'troubleWeb': {**trouble, 'terms': [*trouble['terms'], 'S135']}})
        with patch.object(r, 'web_catalog', return_value=self.web), self.assertRaisesRegex(ValueError, '重複'):
            r.ranking_goals(self.history)

    def test_unlisted_trouble_term_becomes_an_improvement_candidate(self):
        day = r.TROUBLE_WEB['startOn'] + timedelta(days=3)
        ready = {ORIGIN + '/services/ai-adoption/': '2026-12-18T00:00:00+09:00'}
        tokyo = {**neutral_context(), 'city_requested': '東京', 'location_method': 'simulated-device', 'location_text': '東京都新宿区 - デバイスに基づく'}
        def candidates(sid):
            row = {'provider': 'google', 'kind': 'web', 'id': sid, 'query': self.web[sid]['検索語'], 'path': '/services/ai-adoption/', 'date': day.isoformat(),
                   'at': datetime.combine(day, NOW.timetz()).isoformat(), 'hit': False, 'target_hit': False, 'official_urls': [], 'result_count': 10, 'search_context': tokyo}
            with patch.object(r, 'observations', return_value=[{**row, 'slot': slot} for slot in (7, 19)]):
                return r.daily_candidates(self.history, ORIGIN, day, {}, ready)
        self.assertEqual([row['question_id'] for row in candidates('S234')], ['S234'])
        # 課題別の情報収集の語は、これまでどおり改善候補にしない。
        self.assertEqual(candidates('S147'), [])

    def test_ranking_goals_reject_invalid_configuration(self):
        path = self.history / 'site/src/data/search-intents.json'
        path.parent.mkdir(parents=True)
        source = json.loads((r.ROOT / 'site/src/data/search-intents.json').read_text())
        for invalid in ([], ['S999'], ['S137', 'S137'], 'S137'):
            with self.subTest(ids=invalid), patch.object(r, 'web_catalog', return_value=self.web):
                write_json(path, {**source, 'rankingGoals': {**source['rankingGoals'], 'web': invalid}})
                with self.assertRaises(ValueError):
                    r.ranking_goals(self.history)
        with patch.object(r, 'web_catalog', return_value=self.web):
            write_json(path, {**source, 'rankingGoals': {**source['rankingGoals'], 'stableDays': 0}})
            with self.assertRaises(ValueError):
                r.ranking_goals(self.history)

    def test_bing_uses_every_google_word_and_retired_providers_are_not_planned(self):
        day = date(2026, 12, 28)
        now = datetime(2026, 12, 28, 13, tzinfo=JST)
        def browser(root, target, mode, rows, origin, config, private):
            if mode == 'bing':
                for row in rows:
                    record = r.web_result(row['検索ID'], row['検索語'], 'Bing通常検索（ブラウザ実画面）', [{'url':'https://external.example/','title':'候補'}], origin, now.isoformat())
                    record['search_context'] = neutral_context('bing')
                    write_json(target / f"bing-{row['検索ID']}.json", record)
            if mode == 'gemini-web':
                self.put_ai(mode, rows[0], target, context=SIGNED_IN)
                self.put_ai(mode, rows[1], target)  # ログイン状態の確認がない記録
                return {mode:'回答の出典未確認'}
            return {}
        with patch.object(r, 'browser_batch', side_effect=browser) as capture:
            result = r.round_capture(r.ROOT, self.history, self.history, ORIGIN, now)
        self.assertEqual({call.args[2] for call in capture.call_args_list}, {'google-local', 'bing', *r.BROWSER_PROVIDERS})
        self.assertEqual(set(result['provider_questions']), set(r.BROWSER_PROVIDERS))
        self.assertFalse(set(result['providers']) & {'copilot-web', *r.CLI_PROVIDERS})
        self.assertNotIn('web', result['web_provider_queries'])
        self.assertEqual(result['web_provider_queries']['bing'], result['web_provider_queries']['google-local'])
        self.assertEqual(result['web_provider_queries']['bing'], result['web_queries'])
        self.assertEqual(result['status'], 'partial')
        summary = r.summarize(self.history, ORIGIN, day)
        providers = {v['provider']: v for v in summary['runs'][0]['providers']}
        self.assertEqual((providers['bing']['planned'], providers['bing']['observed'], providers['bing']['role']), (*[len(result['web_queries'])] * 2, 'primary'))
        self.assertEqual((providers['gemini-web']['planned'], providers['gemini-web']['observed']), (len(result['questions']), 1))
        row = next(x for x in summary['aio_quality']['groups'] if x['provider'] == 'gemini-web')
        self.assertGreater(row['planned'], 0)
        self.assertTrue(any(x['web_observations'] for x in summary['competitor_candidates']))
        # 別媒体のWebレコードをBingの観測として再利用しない。
        folder = r.folder_for(self.history, day, 13)
        sid = result['web_queries'][0]
        wrong = r.read(folder / f'bing-{sid}.json')
        write_json(folder/f'bing-{sid}.json', {**wrong, 'provider':'Google通常検索（ブラウザ実画面）'})
        self.assertIsNone(r.observed_web_record(folder/f'bing-{sid}.json', self.web[sid]))

    def test_bing_record_without_visible_titles_is_not_evidence_of_absence(self):
        row = {'検索ID': 'S135', '検索語': '明石 AI 業務効率化'}
        context = {'session': 'fresh-browser-context', 'initial_cookie_count': 0, 'cache_disabled': True, 'account': 'signed-out',
                   'query_confirmed': True, 'language_requested': 'ja', 'region_requested': 'jp', 'personalization': 'fresh-session'}
        path = self.history / 'bing-S135.json'
        for titles, usable in ((['', ''], False), (['', '公式'], True)):
            links = [{'title': title, 'url': f'https://example.com/{number}'} for number, title in enumerate(titles)]
            write_json(path, {**r.web_result(row['検索ID'], row['検索語'], 'Bing通常検索（ブラウザ実画面）', links, ORIGIN, '2026-12-24T13:00:00+09:00'), 'search_context': context})
            self.assertEqual(r.observed_web_record(path, row) is not None, usable, titles)

    def test_bing_is_planned_every_round_without_changing_a_started_round(self):
        for hour in (7, 13, 19):
            now = datetime(2026, 12, 28, hour, tzinfo=JST)
            with self.subTest(hour=hour), patch.object(r, 'browser_batch', return_value={}):
                status = r.round_capture(r.ROOT, self.history, self.history, ORIGIN, now)
            self.assertEqual(status['web_provider_queries']['bing'], status['web_queries'])
        # 始めた回の取り直しは、その回の計画のまま。以前の少ない語数へ足さず、計画になかった回にも後から加えない。
        path = r.folder_for(self.history, date(2026, 12, 28), 19) / 'status.json'
        started = r.read(path)
        for before in (started['web_queries'][:3], None):
            plans = {**started['web_provider_queries'], 'bing': before}
            write_json(path, {**started, 'web_provider_queries': {k: v for k, v in plans.items() if v}})
            with patch.object(r, 'browser_batch', return_value={}):
                again = r.round_capture(r.ROOT, self.history, self.history, ORIGIN, datetime(2026, 12, 28, 19, 40, tzinfo=JST), hour=19, retry_missing=True)
            self.assertEqual(again['web_provider_queries'].get('bing'), before)

    def test_answers_in_another_login_state_are_never_accepted(self):
        row = self.rows['Q305']
        def record(context):
            self.put_ai(provider, row, self.target, context=context)
            return r.read(self.target / f'{provider}-Q305.json')
        decided = {**dict.fromkeys(r.SIGNED_IN_PROVIDERS, SIGNED_IN), 'google-ai-mode': SIGNED_OUT}
        self.assertEqual(set(decided), set(r.BROWSER_PROVIDERS))
        folder = r.folder_for(self.history, date(2026, 12, 25), 7)
        folder.mkdir(parents=True)
        # 状態ファイルが読めない回でも、新しい日付なら確認のない記録を受理しない。
        for status in ({'plan_version': r.plan_version_for(date(2026, 12, 25))}, None):
            if status:
                write_json(folder / 'status.json', status)
            else:
                (folder / 'status.json').write_text('{')
            for provider, valid in decided.items():
                path = folder / f'{provider}-Q305.json'
                other = SIGNED_IN if valid is SIGNED_OUT else SIGNED_OUT
                for context in (None, other, {**valid, 'account': None}, {**valid, 'session': 'work-chrome'}, {**valid, 'query_confirmed': False}):
                    with self.subTest(status=status, provider=provider, context=context):
                        r.retain_browser_records(folder, provider, [row], {'records': [record(context)]})
                        self.assertFalse(path.exists())
                        write_json(path, record(context))
                        self.assertFalse(r.observed_ai_record(path, row))
                        path.unlink()
                r.retain_browser_records(folder, provider, [row], {'records': [record(valid)]})
                self.assertTrue(r.observed_ai_record(path, row))
                path.unlink()
        self.assertFalse(any(r.ai_context_ok('copilot-web', context) for context in (SIGNED_IN, SIGNED_OUT)))
        provider = 'gemini-web'
        # 条件を変える前の回は、当時の条件で保存した記録として読める。
        before = r.folder_for(self.history, date(2026, 12, 24), 19)
        before.mkdir(parents=True)
        write_json(before / 'status.json', {'plan_version': r.plan_version_for(date(2026, 12, 24))})
        write_json(before / 'gemini-web-Q305.json', record(None))
        self.assertTrue(r.observed_ai_record(before / 'gemini-web-Q305.json', row))

    def test_history_is_continued_only_for_providers_whose_login_state_did_not_change(self):
        old, new = date(2026, 12, 24), date(2026, 12, 25)
        self.assertNotIn(r.SIGNED_OUT_VERSION, r.plan_version_for(old))
        self.assertTrue(r.plan_version_for(new).endswith(r.SIGNED_OUT_VERSION))
        qid = r.QUESTION_FIXED[0]
        for day, slot, providers, context in ((old, 19, ['google-ai-mode', 'gemini-web', 'claude-web', 'codex'], None), (new, 7, ['google-ai-mode', 'gemini-web'], None)):
            folder = r.folder_for(self.history, day, slot)
            folder.mkdir(parents=True)
            sids = ['S203']
            write_json(folder / 'status.json', {'origin': ORIGIN, 'date': day.isoformat(), 'slot': slot, 'status': 'partial', 'started_at': NOW.isoformat(),
                                                'plan_version': r.plan_version_for(day), 'questions': [qid], 'web_queries': sids, 'providers': providers,
                                                'primary_providers': providers, 'provider_questions': {name: [qid] for name in providers},
                                                'web_provider_queries': {'web': sids} if day == old else {}})
            for name in providers:
                self.put_ai(name, self.rows[qid], folder, hit=day == old, context=context if day == old else SIGNED_IN if name in r.SIGNED_IN_PROVIDERS else SIGNED_OUT)
            if day == old:
                write_json(folder / 'web-S203.json', r.web_result('S203', self.web['S203']['検索語'], 'web', [{'url': ORIGIN + '/', 'title': '公式'}], ORIGIN, NOW.isoformat()))
        summary = r.summarize(self.history, ORIGIN, new)
        self.assertEqual(summary['signed_out_since'], '2026-12-25')
        latest = {(row['provider'], row['id']): row for row in summary['latest']}
        self.assertEqual(set(latest), {('google-ai-mode', qid), ('gemini-web', qid), ('claude-web', qid)})
        # AIモードはログインなしに変えたので推移に混ぜない。ログインありのままの媒体は前日から続ける。
        self.assertEqual([len(latest[name, qid]['history']) for name in ('google-ai-mode', 'gemini-web')], [1, 2])
        self.assertFalse(latest['google-ai-mode', qid]['hit'])
        self.assertEqual({row['provider'] for row in summary['legacy_latest']}, {'google-ai-mode', 'codex', 'web'})
        self.assertFalse(any(row['provider'] in ('codex', 'web') for row in (*summary['focus_results'], *summary['regional_results'])))
        # 過去の回は、その回の条件で数えた件数のまま表示する。
        run = next(row for row in summary['runs'] if row['date'] == old.isoformat())
        self.assertEqual({row['provider']: row['observed'] for row in run['providers']}, {'google-ai-mode': 1, 'gemini-web': 1, 'claude-web': 1, 'codex': 1, 'web': 1})
        groups = {row['provider']: row for row in summary['aio_quality']['groups']}
        self.assertEqual(set(groups), {'google-ai-mode', 'gemini-web', 'claude-web'})
        self.assertEqual([groups[name]['planned'] for name in ('google-ai-mode', 'gemini-web')], [1, 2])
        # ログイン状態を記録していない回は、続けての未掲載の根拠にしない。
        pair = [row for row in r.observations(self.history, ORIGIN, new) if row['provider'] == 'gemini-web']
        self.assertEqual(len(pair), 2)
        self.assertEqual(list(r.repeated_misses([{**row, 'hit': False} for row in pair])), [])
    def test_focus_rejects_unknown_ids_and_wrong_targets(self):
        priority_file = self.history / 'site/src/data/search-intents.json'
        priority_file.parent.mkdir(parents=True)
        original = json.loads((r.ROOT / 'site/src/data/search-intents.json').read_text())
        for invalid in ('unknown', 'target', 'fixed', 'duplicate', 'goal', 'purpose', 'cluster-id', 'version'):
            source = json.loads(json.dumps(original))
            cluster = source['clusters'][0]
            if invalid == 'unknown':
                cluster['focus']['web']['S999'] = 'rotation'
            elif invalid == 'target':
                cluster['relatedPaths'].remove('/services/ai-adoption/')
            elif invalid == 'fixed':
                cluster['focus']['web']['S190'] = 'rotation'
            elif invalid == 'duplicate':
                source['clusters'][1]['focus']['web']['S190'] = 'rotation'
            elif invalid == 'goal':
                cluster['focus']['goal'] = ''
            elif invalid == 'purpose':
                cluster['focus']['purpose'] = 'recognition'
            elif invalid == 'cluster-id':
                source['clusters'][1]['id'] = cluster['id']
            else:
                source['version'] = 2
            write_json(priority_file, source)
            with patch.object(r, 'web_catalog', return_value=self.web), patch.object(r, 'questions', return_value=self.rows):
                with self.assertRaises(ValueError):
                    r.priority_intents(self.history)

    def test_past_catchup_and_supplemental_records_are_still_read(self):
        """過去記録用の区分を読めること。新しい回は、どの時刻もその回の計画で始める。"""
        day = date(2026, 12, 28)
        version, (qids, sids) = r.plan_version_for(day), r.plan(r.ROOT, day, 13)
        catchup = {'date': str(day), 'slot': 19, 'mode': 'catchup', 'plan_version': version, 'questions': qids, 'web_queries': sids,
                   'web_provider_queries': {'google-local': sids}}
        extra = {**catchup, 'mode': 'supplemental', 'questions': ['Q308'], 'web_queries': ['S203'], 'web_provider_queries': {'google': ['S203']}}
        for status, active in ((catchup, True), ({**catchup, 'mode': 'routine'}, False), (extra, True),
                               ({**extra, 'web_queries': sids}, False), ({**extra, 'slot': 13}, False)):
            self.assertEqual(r.active_run(status, r.ROOT), active)
        with patch.object(r, 'browser_batch', return_value={}):
            started = r.round_capture(r.ROOT, self.history, self.history, ORIGIN, datetime(2026, 12, 28, 19, tzinfo=JST))
        self.assertEqual((started['mode'], started['questions']), ('routine', r.plan(r.ROOT, day, 19)[0]))

    def test_focus_resolution_and_recognition_policy_share_catalog(self):
        self.assertEqual(r.focus_for('S138')['focus']['purpose'], 'recognition')
        self.assertNotIn('S138', r.BUYER_WEB_IDS)
        self.assertIn('S138', r.REFERENCE_WEB_IDS)
        self.assertIsNone(r.focus_for('S001'))
        primary, *_ = r.editorial_intents()
        self.assertEqual(primary['entry'], '/services/workflows/')
        self.assertIn(self.rows['Q305']['質問'], primary['questions'])

    def test_confirmed_top_rank_and_region_priority(self):
        self.assertEqual(r.candidate_position('1. 別の会社\nhttps://other.example/\n2. **SenpAI Lab**\nhttps://senpai-lab.com/',ORIGIN),2)
        self.assertEqual(r.candidate_position('1. **SenpAI Lab**\nhttps://senpai-lab.com/',ORIGIN),1)
        self.assertIsNone(r.candidate_position('参考資料 https://senpai-lab.com/',ORIGIN))
        self.assertIsNone(r.candidate_position('2. SenpAI Lab\nhttps://senpai-lab.com/',ORIGIN))
        self.assertIsNone(r.candidate_position('1. 他社（SenpAI Labとの比較） https://senpai-lab.com/',ORIGIN))
        self.assertIsNone(r.candidate_position('1. SenpAI Lab（URL未確認）',ORIGIN))
        for query,region in [('明石 AI','明石'),('神戸 AI','神戸'),('兵庫県 AI','兵庫県'),('大阪 AI','その他')]:
            self.assertEqual(r.region_label(query),region)
        base={'provider':'google','id':'S041','query':'明石 AI 研修','search_context':neutral_context(),'result_count':9,'path':'/services/training/','date':DAY.isoformat(),'kind':'web','hit':True,'position':2,'plan_version':'v'}
        a,b=({**base,'slot':hour} for hour in (7,13))
        self.assertEqual(list(r.repeated_misses([a,b])),[[a,b]])
        self.assertEqual(list(r.repeated_misses([{**a,'search_context':{'account':'signed-in'}},{**b,'search_context':{'account':'signed-in'}}])),[])
        self.assertEqual(list(r.repeated_misses([a,{**b,'search_context':{'query_confirmed':False}}])),[])
        self.assertEqual(list(r.repeated_misses([a,{**b,'search_context':{'query_confirmed':True,'account':'signed-out'}}])),[])
        self.assertEqual(list(r.repeated_misses([a,{**b,'query':'別の語'}])),[])
        self.assertEqual(list(r.repeated_misses([a,{**b,'position':1}])),[])
        # 検索語一覧の版と、画面に出た結果の件数は、観測の条件に含めない。
        self.assertEqual(len(list(r.repeated_misses([a,{**b,'result_count':1,'plan_version':'old'}]))),1)
        self.assertEqual(len(list(r.repeated_misses([{**a,'hit':False},{**b,'hit':False}]))),1)
        options=[{'scope':'aio','path':'/services/training/','source':{'region':region}} for region in ('神戸','明石')]
        self.assertEqual(r.select_improvement(options,[],{})[0],options[1])
        other = {**options[0], 'path':'/services/workflows/'}
        self.assertEqual(r.select_improvement([other,options[1]], [{**other,'scope':'aio'},{**other,'scope':'web'}],{})[0],options[1])
        hyogo = {**other, 'source': {'region': '兵庫県'}}
        self.assertEqual(r.select_improvement([options[1], hyogo], [hyogo, {**hyogo, 'scope':'web'}], {})[0], hyogo)

    def test_regional_final_search_console_position_is_weighted_and_unknown_is_not_zero(self):
        folder=self.history/'daily'/DAY.isoformat();folder.mkdir(parents=True)
        self.assertEqual(r.regional_gsc_positions(self.history,ORIGIN,DAY),[])
        record={'property':'website','scope':'overall','searchType':'web','dimensions':['page','query'],'status':'ok','rows':[
            {'keys':[ORIGIN+'/','兵庫県 神戸 AI'], 'impressions':3,'position':2},
            {'keys':[ORIGIN+'/','神戸 AI研修'], 'impressions':1,'position':6},
            {'keys':['https://other.example/','神戸 AI'], 'impressions':9,'position':1},
            {'keys':[ORIGIN+'/','神戸 AI'], 'impressions':0,'position':1}]}
        write_json(folder/'overall.json',{'origin':ORIGIN,'extended':[record]})
        rows={row['region']:row for row in r.regional_gsc_positions(self.history,ORIGIN,DAY)}
        self.assertEqual((rows['神戸']['average_position'],rows['神戸']['impressions'],rows['神戸']['days']),(3.0,4,1))
        self.assertIsNone(rows['明石']['average_position'])
        self.assertIsNone(rows['兵庫県']['average_position'])
        write_json(folder/'overall.json',{'origin':ORIGIN,'extended':[{**record,'limited':True}]})
        self.assertEqual(r.regional_gsc_positions(self.history,ORIGIN,DAY)[1]['days'],0)

    def test_repeated_misses_require_latest_two_distinct_slots_of_same_provider(self):
        sample = {'id': 'Q305', 'path': '/services/workflows/', 'date': DAY.isoformat(), 'hit': False}
        a, b = ({**sample, 'provider': 'claude-web', 'search_context': SIGNED_IN, 'slot': hour} for hour in (7, 13))
        c = {**a, 'provider': 'chatgpt-web'}
        self.assertEqual(list(r.repeated_misses([a, a, c])), [])
        self.assertEqual(list(r.repeated_misses([b, c, a])), [[a, b]])
        self.assertEqual(list(r.repeated_misses([a, b, {**a, 'slot': 19, 'hit': True}])), [])
        self.assertEqual(list(r.repeated_misses([a, {**b, 'search_context': None}])), [])

    def test_alternating_google_locations_are_compared_within_the_same_condition(self):
        """7・19時の東京と13時の明石は別の条件。取れなかった回は飛ばし、同じ条件の直近2回を比べる。"""
        day, sid = date(2026, 12, 26), 'S203'
        base = {**SIGNED_OUT, 'language_requested': 'ja', 'region_requested': 'jp', 'personalization': 'disabled-requested'}
        tokyo = {**base, 'city_requested': '東京', 'location_method': 'simulated-device', 'location_text': '西新宿、東京都新宿区 - デバイスに基づく'}
        akashi = {**base, 'city_requested': None, 'location_method': 'no-override', 'location_text': '明石市、兵庫県 - IP アドレスに基づく'}

        def observe(when, slot, provider, context, results, version=None):
            folder = r.folder_for(self.history, when, slot)
            folder.mkdir(parents=True)
            at = f'{when}T{slot:02d}:00:00+09:00'
            write_json(folder / 'status.json', {'origin': ORIGIN, 'date': str(when), 'slot': slot, 'status': 'ok', 'started_at': at, 'plan_version': version or r.plan_version_for(when),
                                                'questions': [], 'web_queries': [sid], 'providers': [], 'web_provider_queries': {provider: [sid]}})
            if results is not None:
                links = [{'url': f'https://other{n}.example/', 'title': '他社'} for n in range(results)]
                write_json(folder / f'{provider}-{sid}.json', {**r.web_result(sid, self.web[sid]['検索語'], provider, links, ORIGIN, at), 'search_context': context})

        def found():
            ready = {ORIGIN + self.web[sid]['照合先']: '2026-12-24T00:00:00+09:00'}
            rows = [row for row in r.daily_candidates(self.history, ORIGIN, day, {}, ready) if row['question_id'] == sid]
            return [[(item['provider'], item['observed_on']) for item in row['observations']] for row in rows]
        before = day - timedelta(days=1)
        observe(before, 7, 'google', tokyo, 9, version='以前の検索語一覧-dual-location-tokyo-device')
        observe(before, 13, 'google-local', akashi, 10)
        observe(before, 19, 'google', tokyo, None)
        self.assertEqual(found(), [])
        observe(day, 7, 'google', tokyo, 8)
        self.assertEqual(found(), [[('google', str(before)), ('google', str(day))]])
        # 表示された場所が違う2回は比べない。
        observe(day, 13, 'google-local', {**akashi, 'location_text': '神戸市、兵庫県 - IP アドレスに基づく'}, 10)
        self.assertEqual(len(found()), 1)

    def test_candidate_distinguishes_no_observation_from_zero_hits(self):
        row={'provider':'claude-web','search_context':SIGNED_IN,'kind':'ai','id':'Q265','query':'明石のAI導入','path':'/services/ai-adoption/','date':DAY.isoformat(),'at':NOW.isoformat(),'hit':False,'target_hit':False,'official_urls':[],'answer':'候補他社'}
        observed=[{**row,'slot':slot} for slot in (7,13)]
        ready={ORIGIN+row['path']:'2026-12-18T00:00:00+09:00'}
        with patch.object(r,'observations',return_value=observed):
            result=r.daily_candidates(self.history,ORIGIN,DAY,{},ready)[0]
        comparison={item['kind']:item for item in result['combined']['search']}
        self.assertEqual(comparison['ai']['hits'],0)
        self.assertIsNone(comparison['web']['hits'])

    def test_focus_is_a_tiebreaker_after_consultation_and_observation(self):
        training = {'scope':'aio','path':'/services/training/','question_id':'Q287'}
        workflow = {'scope':'aio','path':'/services/workflows/','question_id':'Q305'}
        contact = {'scope':'ga4','path':'/','question_id':None}
        result, reason = r.select_improvement([training, workflow], [], {})
        self.assertEqual(result, workflow)
        self.assertEqual(reason['focus'], 'regional-automation')
        result, _ = r.select_improvement([workflow, training, contact], [], {})
        self.assertEqual(result, contact)
        from insights import improvement_targets
        signal = {'scope': 'web', 'path': '/', 'question_id': 'S203', 'reason': '同条件で未掲載',
                  'observations': [{'provider': 'google', 'question': '兵庫 AI 業務効率化',
                                    'observed_on': DAY.isoformat(), 'target_cited': False, 'official_urls': []}] * 2}
        candidates = improvement_targets([], [signal], [], DAY)
        self.assertTrue(candidates[0]['executable'])
        self.assertEqual(r.select_improvement([workflow, *candidates], [signal], {})[0], candidates[0])
        for identifier in ('S135', 'S203', 'Q267', 'Q308'):
            focus = {'scope':'aio','path':'/','question_id':identifier}
            target, reason = r.select_improvement([workflow, training, focus], [], {})
            self.assertEqual(target, focus)
            self.assertTrue(reason['primary_goal'])
            self.assertEqual(r.select_improvement([focus, contact], [], {})[0], contact)

    def test_judged_candidates_go_behind_others_but_are_never_excluded(self):
        def target(identifier, path, scope='aio'):
            return {'id': 'cta-home' if scope == 'ga4' else f'{scope}-{identifier}', 'scope': scope, 'path': path, 'question_id': identifier}
        def judged(row, day, status='skipped', at='09:59'):
            return {'status': status, 'recommendation_id': row['id'], 'path': row['path'], 'period_end': day.isoformat(),
                    'recorded_at': f'{day.isoformat()}T{at}:00+09:00'}
        def choose(options, history, day=DAY):
            return r.select_improvement(options, [], {}, history, day)[0]
        home, home_web = target('Q308', '/'), target('S135', '/', 'web')
        training, button = target('Q271', '/services/training/'), target(None, '/', 'ga4')
        tomorrow = DAY + timedelta(days=1)
        options = [training, home, home_web]
        self.assertEqual(choose(options, []), home)
        morning = [judged(home, DAY)]
        # 同じ日は、別の候補でも同じページの説明文なら後ろへ回す。相談ボタンは別の変更として扱う。
        self.assertEqual(choose(options, morning), training)
        self.assertEqual(choose([training, home, button], morning), button)
        self.assertEqual(choose([training, home, button], [*morning, judged(button, DAY, 'rejected')]), training)
        # 全ページを判断済みでも評価を止めず、まだ判断していない候補を選ぶ。
        noon = [*morning, judged(training, DAY, 'rejected')]
        self.assertEqual(choose(options, noon), home_web)
        self.assertEqual(choose([home], noon), home)
        # 翌日はページを戻し、判断済みの候補だけを後ろに置く。期間を過ぎれば本来の優先順に戻す。
        self.assertEqual(choose(options, noon, tomorrow), home_web)
        self.assertEqual(choose(options, noon, DAY + timedelta(days=r.JUDGMENT_DAYS)), home)
        # 更新後の本文に、更新前の見送りを当てはめない。更新前後の28日を比べている間は、ほかのページを先にする。
        updated = [*morning, judged(home, DAY, 'updated', '13:30')]
        self.assertEqual(r.recent_judgments(updated, tomorrow), [])
        self.assertEqual(choose(options, updated, tomorrow), training)
        self.assertEqual(choose([home], updated, tomorrow), home)
        self.assertEqual(choose([training, button], updated, tomorrow), button)
        self.assertEqual(choose(options, updated, DAY + timedelta(days=28)), home)
        # 決めたまま反映していない点は、比べている間でも先に進める。決着しなければ翌日はほかの候補へ譲る。
        point = target('P1', '/', 'top-page')
        self.assertEqual(choose([training, point], updated, tomorrow), point)
        self.assertEqual(choose([training, point], [judged(point, DAY)], tomorrow), training)
        # 保留・失敗をここでは判断に数えない。呼び出し側が、後ろへ回す記録だけを見送りとして渡す。
        self.assertEqual(choose(options, [judged(home, DAY, state) for state in ('pending', 'failed')]), home)

    def test_ai_url_sequence_uses_distinct_links_in_answer(self):
        folder = r.folder_for(self.history, DAY, 19)
        folder.mkdir(parents=True)
        write_json(folder/'status.json', {'origin':ORIGIN,'date':DAY.isoformat(),'slot':19,'providers':['claude'],
                                         'questions':['Q305'],'web_queries':[],'started_at':NOW.isoformat()})
        self.put_ai('claude', self.rows['Q305'], folder)
        file = folder/'claude-Q305.json'
        record = json.loads(file.read_text())
        record['回答'] = 'https://example.com/ https://example.com/ https://senpai-lab.com/services/workflows/。'
        write_json(file, record)
        row = next(r.observations(self.history, ORIGIN, DAY))
        self.assertTrue(row['target_hit'])
        self.assertEqual(row['citation_position'], 2)

    def test_tokyo_only_setting_does_not_stop_the_search_without_location(self):
        def blocked(**failures):
            return r.same_day_blocked({'failures': {key.replace('_', '-'): value for key, value in failures.items()}})
        self.assertEqual(blocked(google=r.connection_state.INCOGNITO_WAIT), {'google'})
        self.assertEqual(blocked(google='検索サービスが本人確認またはアクセス制限を要求しています'), {'google', 'google-local'})
        self.assertEqual(blocked(google_local='検索サービスが本人確認またはアクセス制限を要求しています'), {'google', 'google-local'})
        self.assertEqual(blocked(google='一部の検索語は東京のデバイス位置情報が未確認です'), set())

    def test_unconfirmed_page_is_not_reported_as_another_page(self):
        """公式サイトの表示は数え、どのページかを読めない回は対象ページ外と断定しない。"""
        sid = 'S139'
        row = r.web_result(sid, self.web[sid]['検索語'], 'google-local', [{'url': ORIGIN + '/', 'link': 'a', 'title': '公式', 'page_confirmed': False}], ORIGIN, NOW.isoformat())
        self.assertEqual((row['official_link_observed'], row['first_position']), (True, 1))
        self.assertIs(row['results'][0]['page_confirmed'], False)
        sources = r.web_quality({**row, 'results': [{'url': 'https://example.com/', 'title': '他社', 'page_confirmed': False}]}, ORIGIN)['source_urls']
        from aio_competitor import candidates_for_observation
        found = {'hit': False, 'kind': 'web', 'buyer_query': True, 'query': self.web[sid]['検索語'], 'web_sources': sources}
        self.assertEqual(candidates_for_observation(found), [])
        self.assertEqual(len(candidates_for_observation({**found, 'web_sources': [{k: v for k, v in sources[0].items() if k != 'page_confirmed'}]})), 1)

    def test_subscription_gate(self):
        with patch.object(r.shutil,'which',return_value='/bin/cli'):
            self.assertFalse(r.allowed('claude',{})[0])
            with patch.object(r,'included_allowance',return_value=(False,'上限')):
                self.assertEqual(r.allowed('codex',CONF),(False,'上限'))
            with patch.object(r.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps({'loggedIn':True,'authMethod':'claude.ai','subscriptionType':'max'}))):
                self.assertTrue(r.allowed('claude',CONF)[0])
            with patch.object(r.subprocess,'run',return_value=SimpleNamespace(returncode=1,stdout='')):
                self.assertFalse(r.allowed('claude',CONF)[0])
            self.assertEqual(r.allowed('gemini',CONF),(False,'gemini CLIは定期処理で使わない'))
            with patch.object(r,'read',return_value={'https://auth.x.ai::fixture':{}}):
                self.assertTrue(r.allowed('grok',CONF)[0])
            with patch.object(r,'cli_allowed',side_effect=ValueError()):
                self.assertFalse(r.allowed('claude',CONF)[0])
        with patch.object(r.shutil,'which',return_value=None):
            self.assertFalse(r.allowed('codex',CONF)[0])

    def put_ai(self, provider, row, target, hit=False, context=None):
        record = {**row,**({'search_context':context} if context else {}),'AI':provider,'本文の確認':REREAD,'取得状態':'取得成功','検索状態':'確認済み','取得終了':NOW.isoformat(),
                  '回答':'候補 https://senpai-lab.com/services/training/' if hit else '候補 https://example.com/'}
        write_json(target/f"{provider}-{row['質問ID']}.json",record)

    def test_browser_batch_only_verified_records(self):
        def browser(cmd,**kwargs):
            out=Path(cmd[cmd.index('--output')+1])
            record=r.web_result('S041',self.web['S041']['検索語'],'Google通常検索（ブラウザ実画面）',[{'title':'a','url':'https://example.com'}],ORIGIN,NOW.isoformat())
            write_json(out,{'status':'ok','records':[record],'detail':'ok'})
            return SimpleNamespace(returncode=0)
        with patch.object(r.subprocess,'run',side_effect=browser):
            self.assertEqual(r.browser_batch(r.ROOT,self.target,'google',[self.web['S041']],ORIGIN,CONF,self.history),{})
            self.assertEqual(r.browser_batch(r.ROOT,self.target,'google',[self.web['S041']],ORIGIN,CONF,self.history),{})
        self.assertIn('claude-web',r.browser_batch(r.ROOT,self.target,'claude-web',[self.rows['Q223']],ORIGIN,{},self.history))
        with patch.object(r.subprocess,'run',side_effect=subprocess.TimeoutExpired('browser',1)):
            self.assertIn('google',r.browser_batch(r.ROOT,self.target,'google',[self.web['S044']],ORIGIN,CONF,self.history))

    def test_browser_timeout_imports_checkpoint_and_retries_only_missing_rows(self):
        attempts=[]
        def browser(cmd,**kwargs):
            out=Path(cmd[cmd.index('--output')+1])
            attempts.append(out)
            row=self.web['S041']
            record=r.web_result('S041',row['検索語'],'google',[{'title':'a','url':'https://example.com'}],ORIGIN,NOW.isoformat())
            record['search_context'] = neutral_context()
            write_json(out,{'status':'partial','records':[record],'detail':'検索の途中経過'})
            raise subprocess.TimeoutExpired('browser',1)
        rows=[self.web['S041'],self.web['S044']]
        with patch.object(r.subprocess,'run',side_effect=browser):
            failure=r.browser_batch(r.ROOT,self.target,'google',rows,ORIGIN,CONF,self.history)
        self.assertIn('制限時間',failure['google'])
        self.assertIsNotNone(r.observed_web_record(self.target/'google-S041.json',rows[0]))
        self.assertFalse((self.target/'google-S044.json').exists())
        def retry(cmd,**kwargs):
            pending=json.loads(Path(cmd[cmd.index('--input')+1]).read_text())
            self.assertEqual(pending,[rows[1]])
            new_out=Path(cmd[cmd.index('--output')+1])
            self.assertNotEqual(new_out,attempts[0])
            self.assertTrue(attempts[0].exists())
            raise subprocess.TimeoutExpired('browser',1)
        with patch.object(r.subprocess,'run',side_effect=retry):
            self.assertIn('google',r.browser_batch(r.ROOT,self.target,'google',rows,ORIGIN,CONF,self.history))
        self.assertIsNotNone(r.observed_web_record(self.target/'google-S041.json',rows[0]))

    def test_browser_recovers_checkpoint_before_restarting_process(self):
        row=self.rows['Q223']
        self.put_ai('claude-web',row,self.target)
        path=self.target/'claude-web-Q223.json'
        observation=json.loads(path.read_text())
        path.unlink()
        checkpoint=self.target/'claude-web-result.json'
        write_json(checkpoint,{'status':'partial','records':[None, {**observation,'AI':'grok-web'},
                   {**observation,'質問':'旧質問'},observation]})
        with patch.object(r.subprocess,'run') as run:
            self.assertEqual(r.browser_batch(r.ROOT,self.target,'claude-web',[row],ORIGIN,CONF,self.history),{})
            run.assert_not_called()
        self.assertTrue(r.reusable(path,row))

    def test_round_and_summary_partial_and_candidates(self):
        def browser(root,target,mode,rows,origin,config,private):
            if mode=='gemini-web':
                for row in rows:
                    self.put_ai(mode,row,target,context=SIGNED_IN)
                return {}
            if mode=='google':
                for row in rows:
                    record=r.web_result(row['検索ID'],row['検索語'],mode,[{'title':'a','url':'https://example.com'}],origin,NOW.isoformat())
                    write_json(target/f"{mode}-{row['検索ID']}.json",{**record,'search_context':neutral_context()})
                return {}
            return {mode:'回答完了を確認できません'}
        def save(path,value):
            write_json(path,value)
        with patch.object(r,'settings',return_value=CONF),patch.object(r,'browser_batch',side_effect=browser),patch.object(r,'save',side_effect=save):
            for hour in (7,13):
                status=r.round_capture(r.ROOT,self.history,self.history,ORIGIN,NOW.replace(hour=hour))
                self.assertEqual(status['status'],'partial')
            self.assertEqual(r.round_capture(r.ROOT,self.history,self.history,ORIGIN,NOW.replace(hour=13))['status'],'partial')
        result=r.summarize(self.history,ORIGIN,DAY)
        self.assertEqual(len(result['runs']),2)
        self.assertGreater(len(result['latest']),8)
        self.assertTrue(any(x['id']=='Q271' and len(x['history'])==2 for x in result['latest']))
        self.assertEqual(len(result['plan']['questions']),len(r.MONITORED_QUESTION_IDS))
        self.assertEqual(len(result['plan']['web_queries']),len(r.MONITORED_WEB_IDS))
        self.assertTrue(any(x['id']=='S137' and len(x['history'])==2 for x in result['latest']))
        self.assertTrue(all(row['active'] for row in result['runs']))
        regional = next(row for row in result['regional_results'] if row['region']=='明石' and row['provider']=='google')
        self.assertGreater(regional['unlisted'],0)
        self.assertEqual(regional['rank_checked'],0)
        self.assertIsNone(regional['top'])
        focus = [row for row in result['focus_results'] if row['provider']=='gemini-web' and row['path']=='/services/workflows/'][0]
        self.assertGreater(focus['observed'], 0)
        self.assertEqual((focus['hits'], focus['target_hits'], focus['target_unconfirmed'], focus['first']), (0, 0, 0, 0))
        missing = next(row for row in result['focus_results'] if row['provider']=='grok-web' and row['path']=='/services/workflows/')
        self.assertEqual((missing['observed'], missing['hits'], missing['first']), (0, None, None))
        ready={ORIGIN+'/services/training/':'2026-12-18T07:00:00+09:00'}
        analysis={'scopes':{'ga4':{'current':{'pages':{'/services/training/': [10,2]},'sessions':20}}},'opportunities':[],'traffic':[]}
        candidates=r.daily_candidates(self.history,ORIGIN,DAY,analysis,ready)
        self.assertTrue(any(x['scope']=='aio' and x['question_id']=='Q271' for x in candidates))
        self.assertTrue(any(x['scope']=='web' and x['question_id']=='S041' for x in candidates))
        home_ready = {ORIGIN+'/':'2026-12-18T07:00:00+09:00'}
        home_candidates = r.daily_candidates(self.history,ORIGIN,DAY,analysis,home_ready)
        self.assertTrue(any(x['question_id']=='S135' for x in home_candidates))
        self.assertFalse(any(x['question_id']=='S137' for x in home_candidates))
        choice,reason=r.select_improvement([{'scope':'aio','path':'/services/training/'}],candidates,analysis)
        self.assertEqual(choice['path'],'/services/training/')
        self.assertEqual(set(reason['basis']),{'aio','web'})
        self.assertEqual(reason['metrics']['ga4']['current']['sessions'],20)
        self.assertEqual(r.daily_candidates(self.history,ORIGIN,DAY,analysis,{}),[])
        # 検索語一覧の版が変わった前後でも、条件が同じ観測は続けて比べる。
        status_path = r.folder_for(self.history, DAY, 7) / 'status.json'
        write_json(status_path, {**r.read(status_path), 'plan_version': 'old-plan'})
        self.assertEqual([x['question_id'] for x in r.daily_candidates(self.history,ORIGIN,DAY,analysis,ready)],[x['question_id'] for x in candidates])
        # ログイン状態を確認できない観測からは、改善候補を作らない。
        for file in (*status_path.parent.glob('gemini-web-Q*.json'), *status_path.parent.glob('google-S*.json')):
            write_json(file, {key: value for key, value in r.read(file).items() if key != 'search_context'})
        self.assertEqual(r.daily_candidates(self.history,ORIGIN,DAY,analysis,ready),[])
        self.assertTrue(list(r.observations(self.history,ORIGIN,DAY)))
        self.assertIsNone(r.round_capture(r.ROOT,self.history,self.history,ORIGIN,NOW.replace(hour=6)))

    def test_retry_keeps_saved_records_and_sends_only_the_missing_ones(self):
        day, now = date(2026, 12, 25), datetime(2026, 12, 25, 7, 30, tzinfo=JST)
        questions, queries = r.plan(r.ROOT, day, 7)
        folder = r.folder_for(self.history, day, 7)
        folder.mkdir(parents=True)
        write_json(folder/'status.json',{'origin':ORIGIN,'date':day.isoformat(),'slot':7,'status':'partial','started_at':now.isoformat(),
                                         'plan_version':r.plan_version_for(day),'questions':questions,'web_queries':queries,
                                         'web_provider_queries':{'google':queries},'providers':list(r.BROWSER_PROVIDERS)})
        self.put_ai('gemini-web', self.rows[questions[0]], folder, context=SIGNED_IN)
        kept = folder / f'gemini-web-{questions[0]}.json'
        before, sent = kept.read_text(), {}
        def run(cmd, **kwargs):
            mode = cmd[cmd.index('--provider') + 1]
            sent.setdefault(mode, []).extend(row.get('質問ID') or row['検索ID'] for row in json.loads(Path(cmd[cmd.index('--input') + 1]).read_text()))
            write_json(Path(cmd[cmd.index('--output') + 1]), {'status': 'partial', 'records': [], 'detail': '回答完了を確認できません'})
            return SimpleNamespace(returncode=0)
        with patch.object(r,'settings',return_value=CONF), patch.object(r.subprocess,'run',side_effect=run):
            status = r.round_capture(r.ROOT,self.history,self.history,ORIGIN,now,hour=7,retry_missing=True)
        self.assertEqual(set(sent), {'google', *r.BROWSER_PROVIDERS})
        self.assertEqual(sent['gemini-web'], questions[1:])
        self.assertEqual(sent['chatgpt-web'], questions)
        self.assertEqual(kept.read_text(), before)
        self.assertEqual(status['attempt_count'], 2)
        # 観測した時点の照合先を、回の記録に残す。
        self.assertEqual(status['targets'], {**{qid: r.QUESTION_ROUTES[qid] for qid in questions}, **{sid: self.web[sid]['照合先'] for sid in queries}})
        # 取り直しの間に一覧の照合先が変わっても、最初に観測した時点の値を保つ。
        with patch.object(r,'settings',return_value=CONF), patch.object(r.subprocess,'run',side_effect=run), patch.dict(r.QUESTION_ROUTES,{questions[0]:'/contact/'}):
            again = r.round_capture(r.ROOT,self.history,self.history,ORIGIN,now,hour=7,retry_missing=True)
        self.assertEqual((again['attempt_count'], again['targets']), (3, status['targets']))
        self.assertIn(f'Web版AI 1/{len(questions) * len(r.BROWSER_PROVIDERS)}', status['detail'])
        # 取れなかった質問・検索語を、媒体ごとに残す。
        self.assertEqual(status['missing'], {**{provider: questions for provider in r.BROWSER_PROVIDERS}, 'gemini-web': questions[1:], 'google': queries})

    def test_attempts_with_chrome_closed_are_not_counted(self):
        day, now = date(2026, 12, 25), datetime(2026, 12, 25, 19, tzinfo=JST)
        questions, _ = r.plan(r.ROOT, day, 19)
        folder = r.folder_for(self.history, day, 19)
        def attempt(batch, **options):
            with patch.object(r, 'settings', return_value=CONF), patch.object(r, 'browser_batch', side_effect=batch):
                return r.round_capture(r.ROOT, self.history, self.history, ORIGIN, now, hour=19, **options)
        def closed(root, target, mode, *rest):
            return {mode: UNREACHABLE}
        def closed_after_one(root, target, mode, *rest):
            if mode == 'gemini-web':
                self.put_ai('gemini-web', self.rows[questions[0]], folder, context=SIGNED_IN)
            return closed(root, target, mode)
        def mixed(root, target, mode, *rest):
            return {mode: '制限時間内に完了しません' if mode == 'gemini-web' else UNREACHABLE}
        first = attempt(closed)
        self.assertEqual((first['status'], first['attempt_count']), ('partial', 0))
        # 1件でも取れた試行と、ほかの理由で終わった媒体がある試行は数える。
        def stale(root, target, mode, *rest):
            return {mode: f'{UNREACHABLE}（{STALE_EXTENSION}）'}
        for batch, count in ((closed, 0), (stale, 0), (closed_after_one, 1), (closed, 1), (mixed, 2), (closed, 2)):
            self.assertEqual(attempt(batch, retry_missing=True, transient_only=True)['attempt_count'], count)

    def test_interrupted_round_is_settled_with_its_missing_queries(self):
        import fcntl
        day, now = date(2026, 12, 25), datetime(2026, 12, 25, 9, tzinfo=JST)
        questions, queries = r.plan(r.ROOT, day, 7)
        folder = r.folder_for(self.history, day, 7)
        folder.mkdir(parents=True)
        path = folder / 'status.json'
        write_json(path, {'origin': ORIGIN, 'date': day.isoformat(), 'slot': 7, 'status': 'running', 'started_at': now.isoformat(), 'attempt_count': 3,
                          'plan_version': r.plan_version_for(day), 'questions': questions, 'web_queries': queries, 'providers': ['gemini-web'],
                          'provider_questions': {'gemini-web': questions}, 'web_provider_queries': {'google': queries}})
        self.put_ai('gemini-web', self.rows[questions[0]], folder, context=SIGNED_IN)
        settle = lambda: r.settle_interrupted(self.history, ORIGIN, now, private=self.history) or r.read(path)
        # 検索が動いている間は、途中の回を終えたことにしない。
        with (self.history / 'run.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(settle()['status'], 'running')
        status = settle()
        self.assertEqual((status['status'], status['missing']), ('partial', {'gemini-web': questions[1:], 'google': queries}))
        self.assertIn(f'1/{len(questions) + len(queries)}件', status['detail'])
        run = r.summarize(self.history, ORIGIN, day)['runs'][0]
        self.assertEqual((run['status'], next(row['observed'] for row in run['providers'] if row['provider'] == 'gemini-web')), ('partial', 1))

    def test_interrupted_round_ends_as_ok_only_when_nothing_is_missing_failed_or_blocked(self):
        day, now = date(2026, 12, 25), datetime(2026, 12, 25, 9, tzinfo=JST)
        folder = r.folder_for(self.history, day, 7)
        folder.mkdir(parents=True)
        path = folder / 'status.json'
        questions = ['Q223', 'Q265']
        def settle(**fields):
            write_json(path, {'origin': ORIGIN, 'date': day.isoformat(), 'slot': 7, 'status': 'running', 'started_at': now.isoformat(), 'plan_version': r.plan_version_for(day),
                              'questions': questions, 'web_queries': [], 'providers': ['gemini-web'], 'provider_questions': {'gemini-web': questions}, 'web_provider_queries': {}, **fields})
            r.settle_interrupted(self.history, ORIGIN, now, private=self.history)
            status = r.read(path)
            return status['status'], status['missing']
        self.put_ai('gemini-web', self.rows['Q223'], folder, context=SIGNED_IN)
        self.assertEqual(settle(), ('partial', {'gemini-web': ['Q265']}))
        self.put_ai('gemini-web', self.rows['Q265'], folder, context=SIGNED_IN)
        self.assertEqual(settle(), ('ok', {}))
        self.assertEqual(settle(blocked_providers=['bing']), ('partial', {}))
        self.assertEqual(settle(failures={'gemini-web': '制限時間に到達'}), ('partial', {}))
        # 予定の記録がない回と、一覧から消えて確かめられない質問は、取得できたことにしない。
        self.assertEqual(settle(provider_questions={}), ('partial', {}))
        self.assertEqual(settle(provider_questions={'gemini-web': [*questions, 'Q999']}), ('partial', {'gemini-web': ['Q999']}))

    def test_interrupted_round_takes_in_only_the_valid_checkpoints_of_that_round(self):
        day, started, now = date(2026, 12, 25), datetime(2026, 12, 25, 7, 1, tzinfo=JST), datetime(2026, 12, 25, 9, tzinfo=JST)
        questions, queries = r.plan(r.ROOT, day, 7)
        folder = r.folder_for(self.history, day, 7)
        folder.mkdir(parents=True)
        write_json(folder / 'status.json', {'origin': ORIGIN, 'date': day.isoformat(), 'slot': 7, 'status': 'running', 'started_at': started.isoformat(),
                                            'plan_version': r.plan_version_for(day), 'questions': questions, 'web_queries': queries, 'providers': ['gemini-web'],
                                            'provider_questions': {'gemini-web': questions}, 'web_provider_queries': {'google': queries}})
        inside = (started + timedelta(minutes=5)).isoformat()
        def ai(index, at=inside, context=SIGNED_IN, **fields):
            self.put_ai('gemini-web', self.rows[questions[index]], self.target, context=context)
            return {**json.loads((self.target / f'gemini-web-{questions[index]}.json').read_text()), '取得終了': at, **fields}
        tokyo = {**neutral_context(), 'city_requested': '東京', 'location_method': 'simulated-device', 'location_text': '東京都新宿区 - デバイスに基づく'}
        def web(index, context=tokyo):
            row = self.web[queries[index]]
            return {**r.web_result(row['検索ID'], row['検索語'], 'google', [{'url': ORIGIN + '/', 'title': '公式'}], ORIGIN, inside), 'search_context': context}
        earlier, later = started - timedelta(minutes=1), now + timedelta(minutes=1)
        # 質問・ログイン状態・取得時刻のどれかが合わない記録は、途中保存にあっても使わない。
        for name, records in (('gemini-web--a', [ai(0), ai(1, context=SIGNED_OUT), ai(2, 質問='別の質問')]), ('gemini-web--b', [ai(3), ai(4, at=earlier.isoformat()), ai(5, at=later.isoformat()), ai(6, at=None)]),
                              ('google--c', [web(0), web(1, neutral_context())])):
            place = folder / f'attempts/browser-{name}'
            place.mkdir(parents=True)
            write_json(place / 'result.json', {'status': 'partial', 'records': records})
        with patch.object(r.subprocess, 'run') as process:
            r.settle_interrupted(self.history, ORIGIN, now, private=self.history)
        process.assert_not_called()
        status = r.read(folder / 'status.json')
        self.assertEqual(status['status'], 'partial')
        self.assertEqual(status['missing'], {'gemini-web': [qid for index, qid in enumerate(questions) if index not in (0, 3)], 'google': queries[1:]})
        self.assertIn(f'3/{len(questions) + len(queries)}件', status['detail'])
        self.assertEqual(sorted(path.name for path in folder.glob('g*.json')), sorted([f'gemini-web-{questions[0]}.json', f'gemini-web-{questions[3]}.json', f'google-{queries[0]}.json']))

    def test_results_version_follows_the_content_and_not_the_count(self):
        day = date(2026, 12, 25)
        questions, queries = r.plan(r.ROOT, day, 7)
        folder = r.folder_for(self.history, day, 7)
        folder.mkdir(parents=True)
        write_json(folder / 'status.json', {'origin': ORIGIN, 'date': day.isoformat(), 'slot': 7, 'status': 'partial', 'started_at': NOW.isoformat(),
                                            'plan_version': r.plan_version_for(day), 'questions': questions, 'web_queries': queries, 'providers': ['gemini-web'],
                                            'provider_questions': {'gemini-web': questions}, 'web_provider_queries': {'google': queries}})
        version = lambda: r.summarize(self.history, ORIGIN, day)['runs'][0]['version']
        put = lambda index, **kwargs: self.put_ai('gemini-web', self.rows[questions[index]], folder, context=SIGNED_IN, **kwargs)
        put(0)
        first = version()
        self.assertEqual(version(), first)
        put(0, hit=True)
        corrected = version()
        put(1)
        added = version()
        (folder / f'gemini-web-{questions[0]}.json').unlink()
        swapped = version()
        self.assertEqual(len({first, corrected, added, swapped}), 4)

    def test_a_record_of_unexpected_shape_is_missing_and_the_others_are_counted(self):
        day = date(2026, 12, 23)
        folder = r.folder_for(self.history, day, 7)
        folder.mkdir(parents=True)
        write_json(folder / 'status.json', {'origin': ORIGIN, 'date': day.isoformat(), 'slot': 7, 'status': 'partial', 'started_at': NOW.isoformat(), 'plan_version': 'old',
                                            'questions': ['Q265', 'Q223'], 'providers': ['gemini-web'], 'web_queries': ['S041', 'S042'], 'web_provider_queries': {'web': ['S041', 'S042']}})
        web = lambda sid: r.web_result(sid, self.web[sid]['検索語'], 'web', [{'title': 'A社', 'url': 'https://a.example/'}], ORIGIN, NOW.isoformat())
        for identifier in ('Q265', 'Q223'):
            self.put_ai('gemini-web', self.rows[identifier], folder)
        for sid in ('S041', 'S042'):
            write_json(folder / f'web-{sid}.json', web(sid))
        def counted():
            run = r.summarize(self.history, ORIGIN, day)['runs'][0]
            self.assertEqual(r.daily_candidates(self.history, ORIGIN, day, {}, {}), [])
            return {row['provider']: (row['planned'], row['observed'], row['hits']) for row in run['providers']}
        self.assertEqual(counted(), {'gemini-web': (2, 2, 0), 'web': (2, 2, 0)})
        good, answer = web('S041'), r.read(folder / 'gemini-web-Q265.json')
        shapes = {'配列': ([1], ['x']), '文字列': ('x', 'x'), '検索語が空': ({**good, 'query': ' '}, {**answer, '質問': ''}),
                  '検索語が文字列でない': ({**good, 'query': ['x']}, {**answer, '質問': 1}), '条件の形が違う': ({**good, 'search_context': 'x'}, {**answer, 'search_context': ['x']}),
                  '日時・結果の形が違う': ({**good, 'results': [{'title': 'A社'}, 'x']}, {**answer, '取得終了': 1})}
        for name, (searched, answered) in shapes.items():
            with self.subTest(name):
                write_json(folder / 'web-S041.json', searched)
                write_json(folder / 'gemini-web-Q265.json', answered)
                # 欠測として残し、掲載0件には数えない。未取得の一覧とも同じ結論にする。
                self.assertEqual(counted(), {'gemini-web': (2, 1, 0), 'web': (2, 1, 0)})
                self.assertIsNone(r.observed_web_record(folder / 'web-S041.json', self.web['S041']))
                self.assertFalse(r.observed_ai_record(folder / 'gemini-web-Q265.json', self.rows['Q265']))
        # 回の記録の形が違うときは、その回だけを除く。
        broken = r.folder_for(self.history, day, 13)
        broken.mkdir(parents=True)
        write_json(broken / 'status.json', ['x'])
        self.assertEqual(len(r.summarize(self.history, ORIGIN, day)['runs']), 1)

    def test_a_result_without_a_title_keeps_its_rank_and_does_not_stop_the_candidates(self):
        day, sids = date(2026, 12, 23), ('S041', 'S103')
        ready = {ORIGIN + self.web[sid]['照合先']: '2026-12-18T00:00:00+09:00' for sid in sids}
        def put(slot, sid, **first):
            folder = r.folder_for(self.history, day, slot)
            folder.mkdir(parents=True, exist_ok=True)
            at = f'{day}T{slot:02d}:05:00+09:00'
            write_json(folder / 'status.json', {'origin': ORIGIN, 'date': str(day), 'slot': slot, 'status': 'ok', 'started_at': at, 'plan_version': 'old', 'questions': [], 'providers': [],
                                                'web_queries': list(sids), 'web_provider_queries': {'bing': list(sids)}})
            links = [{'title': f'{name}社', 'url': f'https://{name.lower()}.example/'} for name in 'AB']
            record = r.web_result(sid, self.web[sid]['検索語'], 'bing', links, ORIGIN, at)
            record['results'][0] = {key: value for key, value in {**record['results'][0], **first}.items() if value != 'なし'}
            write_json(folder / f'bing-{sid}.json', {**record, 'search_context': {**neutral_context(), 'personalization': 'fresh-session'}})
        def found():
            summary = r.summarize(self.history, ORIGIN, day)
            seen = [run['providers'][0]['observed'] for run in summary['runs']]
            return seen, {row['question_id']: row['observations'][-1] for row in r.daily_candidates(self.history, ORIGIN, day, {}, ready)}
        for slot in (7, 13):
            for sid in sids:
                put(slot, sid)
        self.assertEqual((found()[0], set(found()[1])), ([2, 2], set(sids)))
        for title in (None, 'なし', ''):
            with self.subTest(title):
                put(13, 'S041', title=title)
                seen, rows = found()
                self.assertEqual((seen, set(rows)), ([2, 2], set(sids)))
                self.assertEqual((rows['S041']['answer'], rows['S041']['result_count']), ('検索結果の冒頭: 、B社', 2))
        # 題名の型が違う記録は欠測にし、ほかの検索語の候補は残す。
        for title in (0, 1, False, [], ['A社'], {}):
            with self.subTest(title):
                put(13, 'S041', title=title)
                seen, rows = found()
                self.assertEqual((seen, set(rows)), ([2, 1], {'S103'}))

    def web_round(self, results):
        """S041の結果だけを差し替えた、2語の回。"""
        day = date(2026, 12, 23)
        folder = r.folder_for(self.history, day, 7)
        folder.mkdir(parents=True, exist_ok=True)
        write_json(folder / 'status.json', {'origin': ORIGIN, 'date': str(day), 'slot': 7, 'status': 'ok', 'started_at': NOW.isoformat(), 'plan_version': 'old', 'questions': [], 'providers': [],
                                            'web_queries': ['S041', 'S042'], 'web_provider_queries': {'web': ['S041', 'S042']}})
        good = [{'title': 'A社', 'url': 'https://a.example/'}]
        for sid, rows in (('S041', results), ('S042', good)):
            write_json(folder / f'web-{sid}.json', {**r.web_result(sid, self.web[sid]['検索語'], 'web', good, ORIGIN, NOW.isoformat()), 'results': rows})
        return day, folder

    def test_a_manual_review_of_a_result_without_a_title_is_found_by_the_summary(self):
        url = 'https://a.example/'
        for title in ({'title': None}, {}, {'title': ''}, {'title': 'A社'}):
            with self.subTest(title):
                day, folder = self.web_round([{'url': url, **title}])
                path, review = folder / 'web-S041.json', self.history / 'review.json'
                raw = path.read_bytes()
                write_json(review, {'sources': [{'url': url, 'status': 'verified', 'scope': '照合した範囲', 'evidence': '照合メモ'}]})
                with patch('builtins.print'):
                    aio_quality_review.main(['--history', str(self.history), '--observation', str(path), '--review', str(review)])
                found = {row['id']: row for row in r.observations(self.history, ORIGIN, day)}
                self.assertEqual([source['verification'] for source in found['S041']['web_sources']], ['verified'])
                self.assertEqual([source['verification'] for source in found['S042']['web_sources']], ['unreviewed'])
                self.assertEqual((found['S041']['leading'], path.read_bytes()), ([title.get('title') or ''], raw))

    def test_a_saved_result_without_a_usable_address_is_missing_everywhere(self):
        good = {'title': 'A社', 'url': 'https://a.example/'}

        def outcome(results):
            day, folder = self.web_round(results)
            listed = r.missing_queries(folder, r.read(folder / 'status.json'), self.rows, self.web)
            run = r.summarize(self.history, ORIGIN, day)['runs'][0]['providers'][0]
            return listed, (run['planned'], run['observed'], run['hits'])
        self.assertEqual(outcome([good]), ({}, (2, 2, 0)))
        for url in ('', ' ', '/services/', 'a.example', 'ftp://a.example/', 'https:///path', 'https://[broken/', None, 1):
            broken = {'title': 'B社', 'url': url}
            for results in ([broken], [good, broken]):
                with self.subTest(url=url, results=len(results)):
                    self.assertEqual(outcome(results), ({'web': ['S041']}, (2, 1, 0)))
            # 新しく取得するときも、同じ結果を使わない。
            self.assertEqual([row['url'] for row in r.web_result('S041', 'x', 'web', [good, broken], ORIGIN, NOW.isoformat())['results']], [good['url']])

    def test_results_version_follows_the_answer_and_listing_but_not_later_reviews(self):
        day = date(2026, 12, 23)
        folder = r.folder_for(self.history, day, 7)
        folder.mkdir(parents=True)
        question = self.rows['Q265']
        write_json(folder / 'status.json', {'origin': ORIGIN, 'date': day.isoformat(), 'slot': 7, 'status': 'partial', 'started_at': NOW.isoformat(), 'plan_version': 'old',
                                            'questions': ['Q265'], 'providers': ['gemini-web'], 'web_queries': ['S041'], 'web_provider_queries': {'web': ['S041']}})
        def observed():
            return list(r.observations(self.history, ORIGIN, day, include_partial=True))
        versions = []
        def changed():
            versions.append(r.summarize(self.history, ORIGIN, day)['runs'][0]['version'])
            self.assertEqual(len(set(versions)), len(versions))
        def answer(text):
            self.put_ai('gemini-web', question, folder)
            path = folder / 'gemini-web-Q265.json'
            write_json(path, {**r.read(path), '回答': text})
        def listed(*rows, **extra):
            write_json(folder / 'web-S041.json', {**r.web_result('S041', self.web['S041']['検索語'], 'web', [{'title': title, 'url': url} for title, url in rows], ORIGIN, NOW.isoformat()), **extra})
        first, others = ('A社', 'https://a.example/'), [(f'{name}社', f'https://{name.lower()}.example/') for name in 'BCD']
        answer('候補はA社です。 https://a.example/')
        listed(first, *others)
        self.assertEqual({row['kind'] for row in observed()}, {'ai', 'web'})
        changed()
        # 公式サイトの掲載が同じでも、回答の本文・掲載されたページ・題名・AI概要の表示が変われば別の版にする。
        answer('候補はB社です。 https://a.example/')
        changed()
        listed(first, *others[:2], ('D社', 'https://d.example/other/'))
        changed()
        listed(('A社の新しい題名', first[1]), *others)
        changed()
        listed(first, *others, overview_seen=True)
        changed()
        # 同じ観測を後から照合しただけでは、版を変えない。
        rows = observed()
        web = next(row for row in rows if row['kind'] == 'web')
        web['web_sources'][0].update(verification='verified', competitor_reviewed_at=NOW.isoformat())
        for row in rows:
            if row['kind'] == 'ai':
                row.update(quality={**row['quality'], 'accuracy': 'correct', 'reviewed_at': NOW.isoformat()}, candidate_position=1)
        self.assertEqual(r.results_version(rows), versions[-1])

    def test_results_version_ignores_edits_of_the_question_and_search_lists(self):
        day = date(2026, 12, 23)
        folder = r.folder_for(self.history, day, 7)
        folder.mkdir(parents=True)
        base = {'origin': ORIGIN, 'date': day.isoformat(), 'slot': 7, 'status': 'ok', 'started_at': NOW.isoformat(), 'plan_version': 'old',
                'questions': ['Q223'], 'providers': ['gemini-web'], 'web_queries': ['S041'], 'web_provider_queries': {'web': ['S041']}}
        targets = {'Q223': r.QUESTION_ROUTES['Q223'], 'S041': self.web['S041']['照合先']}
        self.put_ai('gemini-web', self.rows['Q223'], folder, hit=True)
        write_json(folder / 'web-S041.json', r.web_result('S041', self.web['S041']['検索語'], 'web', [{'title': '公式', 'url': ORIGIN + targets['S041']}], ORIGIN, NOW.isoformat()))
        write_json(folder / 'status.json', base)
        version = lambda: r.summarize(self.history, ORIGIN, day)['runs'][0]['version']
        # 今の一覧で読んでいた過去の版とも一致する。
        saved = r.results_version(r.observations(self.history, ORIGIN, day, include_partial=True))
        self.assertEqual(version(), saved)
        reworded = {**self.rows, 'Q223': {**self.rows['Q223'], '質問': '言い換えた質問'}}, {**self.web, 'S041': {**self.web['S041'], '検索語': '言い換えた検索語'}}
        with patch.object(r, 'questions', return_value=reworded[0]), patch.object(r, 'web_catalog', return_value=reworded[1]):
            self.assertEqual(version(), saved)
            # 今の結果の集計には、言い換える前の観測を混ぜない。
            self.assertEqual(list(r.observations(self.history, ORIGIN, day, include_partial=True)), [])
        # 照合先の変更と一覧からの削除は、回の記録に残る照合先で確かめる。
        write_json(folder / 'status.json', {**base, 'targets': targets})
        moved = self.rows, {**self.web, 'S041': {**self.web['S041'], '照合先': '/contact/'}}
        removed = ({key: row for key, row in rows.items() if key not in targets} for rows in (self.rows, self.web))
        for name, (questions, web) in (('照合先', moved), ('削除', removed)):
            with self.subTest(name), patch.object(r, 'questions', return_value=questions), patch.object(r, 'web_catalog', return_value=web), \
                    patch.dict(r.QUESTION_ROUTES, {'Q223': '/contact/'}):
                rows = list(r.observations(self.history, ORIGIN, day, include_partial=True, recorded=True))
                self.assertEqual({row['id']: row['path'] for row in rows}, targets)
                self.assertEqual(r.results_version(rows), saved)

    def test_incognito_context_requires_isolation_and_signed_out(self):
        base = {'session': 'work-chrome-incognito', 'account': 'signed-out', 'session_isolated': True, 'query_confirmed': True,
                'language_requested': 'ja', 'region_requested': 'jp', 'personalization': 'disabled-requested'}
        self.assertTrue(r.clean_web_context(base, 'google-local'))
        for change in ({'session_isolated': False}, {'account': 'signed-in'}, {'query_confirmed': False}, {'session': 'work-chrome'}):
            self.assertFalse(r.clean_web_context({**base, **change}, 'google-local'), change)
        # 東京指定の条件として読み替えない。
        self.assertFalse(r.clean_web_context(base, 'google'))
        self.assertTrue(r.clean_web_context({**base, 'city_requested': '東京'}, 'google'))
        self.assertFalse(r.clean_web_context({**base, 'city_requested': '東京', 'account': 'signed-in'}, 'google'))
        # Bingも1語ごとに開き直したシークレットの画面だけを認める。Googleの指定（pws=0）とは混ぜない。
        bing = {**base, 'personalization': 'fresh-session'}
        self.assertTrue(r.clean_web_context(bing, 'bing'))
        for change in ({'personalization': 'disabled-requested'}, {'session_isolated': False}, {'account': 'signed-in'}, {'session': 'work-chrome'}):
            self.assertFalse(r.clean_web_context({**bing, **change}, 'bing'), change)

if __name__=='__main__':
    unittest.main()
