import json
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aio_quality import REREAD
import aio_quality_review
import search_rounds as r
from monitor_common import JST, write_json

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

LOCAL = {**neutral_context(), 'city_requested': None, 'location_method': 'no-override', 'location_text': '明石市、兵庫県 - IP アドレスに基づく'}
TOKYO = {**neutral_context(), 'city_requested': '東京', 'location_method': 'simulated-device', 'location_text': '東京都新宿区 - デバイスに基づく'}
QUESTIONS = ['Q265', 'Q267', 'Q271']
QUERIES = ['S203', 'S135', 'S137']


def version(day):
    """止めるまでの回が、計画の版に残していた印。"""
    return 'plan' + '-tokyo-device' * (day >= r.TOKYO_SEARCH_START) + r.SIGNED_OUT_VERSION * (day >= r.SIGNED_OUT_START)


def web_result(identifier, query, provider, links, origin, at):
    """画面の自動検索が残していた、検索1件の記録の形。"""
    rows = [{'url': row['url'], 'title': row['title'], **({'page_confirmed': False} if row.get('page_confirmed') is False else {})} for row in links]
    positions = [index for index, row in enumerate(rows, 1) if r.official(row['url'], origin)]
    return {'query_id': identifier, 'query': query, 'provider': provider, 'observed_at': at, 'status': 'observed', 'displayed_source_count': len(rows),
            'official_link_observed': bool(positions), 'first_position': positions[0] if positions else None, 'results': rows}


class SearchRoundsTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.history = Path(tmp.name)
        self.target = self.history / 'target'
        self.target.mkdir()
        self.rows = r.questions()
        self.web = r.web_catalog()

    def save_round(self, day, slot, **fields):
        """止めるまでの1回分の記録を置き、そのフォルダーを返す。"""
        folder = r.folder_for(self.history, day, slot)
        folder.mkdir(parents=True, exist_ok=True)
        write_json(folder / 'status.json', {'origin': ORIGIN, 'date': day.isoformat(), 'slot': slot, 'status': 'partial', 'started_at': NOW.isoformat(),
                                            'plan_version': version(day), 'questions': [], 'providers': [], 'web_queries': [], **fields})
        return folder

    def put_web(self, folder, provider, sid, links, context=None, at=NOW):
        write_json(folder / f'{provider}-{sid}.json', {**web_result(sid, self.web[sid]['検索語'], provider, links, ORIGIN, at.isoformat()),
                                                      **({'search_context': context} if context else {})})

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
        self.assertTrue(version(day).endswith("-tokyo-device"))
        write_json(folder / "status.json", {"plan_version": version(day)})
        row = self.web["S203"]
        record = web_result("S203", row["検索語"], "google", [{"url": ORIGIN + "/", "title": "公式"}], ORIGIN, NOW.isoformat())
        observation = folder / "google-S203.json"
        for context in (neutral_context(), {**neutral_context(), "city_requested": "東京", "location_method": "simulated-device", "location_text": "明石市 - デバイスに基づく"}, {**neutral_context(), "city_requested": "東京", "location_method": "simulated-device", "location_text": "東京都新宿区 - IPアドレスに基づく"}):
            bad = {**record, "search_context": context}
            write_json(observation, bad)
            self.assertIsNone(r.observed_web_record(observation, row))
        (folder / "status.json").write_text("invalid", encoding="utf-8")
        self.assertIsNone(r.observed_web_record(observation, row))
        valid = {**record, "search_context": {**neutral_context(), "city_requested": "東京", "location_method": "simulated-device", "location_text": "西新宿、東京都新宿区 - デバイスに基づく"}}
        write_json(observation, valid)
        self.assertEqual(r.observed_web_record(observation, row), valid)
        self.assertFalse(r.tokyo_context({**neutral_context(), "city_requested": "東京", "location_method": "simulated-device", "location_text": None}))
        self.assertFalse(r.tokyo_context({**neutral_context(), "city_requested": "東京", "location_method": "physical-ip", "location_text": "東京都 - デバイスに基づく"}))

    def test_bing_record_without_visible_titles_is_not_evidence_of_absence(self):
        row = {'検索ID': 'S135', '検索語': '明石 AI 業務効率化'}
        context = {'session': 'fresh-browser-context', 'initial_cookie_count': 0, 'cache_disabled': True, 'account': 'signed-out',
                   'query_confirmed': True, 'language_requested': 'ja', 'region_requested': 'jp', 'personalization': 'fresh-session'}
        path = self.history / 'bing-S135.json'
        for titles, usable in ((['', ''], False), (['', '公式'], True)):
            links = [{'title': title, 'url': f'https://example.com/{number}'} for number, title in enumerate(titles)]
            write_json(path, {**web_result(row['検索ID'], row['検索語'], 'Bing通常検索（ブラウザ実画面）', links, ORIGIN, '2026-12-24T13:00:00+09:00'), 'search_context': context})
            self.assertEqual(r.observed_web_record(path, row) is not None, usable, titles)

    def test_answers_in_another_login_state_are_never_accepted(self):
        row = self.rows['Q305']
        def record(context):
            self.put_ai(provider, row, self.target, context=context)
            return r.read_json(self.target / f'{provider}-Q305.json')
        decided = {**dict.fromkeys(r.SIGNED_IN_PROVIDERS, SIGNED_IN), 'google-ai-mode': SIGNED_OUT}
        self.assertEqual(set(decided), set(r.BROWSER_PROVIDERS))
        folder = r.folder_for(self.history, date(2026, 12, 25), 7)
        folder.mkdir(parents=True)
        # 状態ファイルが読めない回でも、新しい日付なら確認のない記録を受理しない。
        for status in ({'plan_version': version(date(2026, 12, 25))}, None):
            if status:
                write_json(folder / 'status.json', status)
            else:
                (folder / 'status.json').write_text('{')
            for provider, valid in decided.items():
                path = folder / f'{provider}-Q305.json'
                other = SIGNED_IN if valid is SIGNED_OUT else SIGNED_OUT
                for context in (None, other, {**valid, 'account': None}, {**valid, 'session': 'work-chrome'}, {**valid, 'query_confirmed': False}):
                    with self.subTest(status=status, provider=provider, context=context):
                        write_json(path, record(context))
                        self.assertFalse(r.observed_ai_record(path, row))
                        path.unlink()
                write_json(path, record(valid))
                self.assertTrue(r.observed_ai_record(path, row))
                path.unlink()
        self.assertFalse(any(r.ai_context_ok('copilot-web', context) for context in (SIGNED_IN, SIGNED_OUT)))
        provider = 'gemini-web'
        # 条件を変える前の回は、当時の条件で保存した記録として読める。
        before = r.folder_for(self.history, date(2026, 12, 24), 19)
        before.mkdir(parents=True)
        write_json(before / 'status.json', {'plan_version': version(date(2026, 12, 24))})
        write_json(before / 'gemini-web-Q305.json', record(None))
        self.assertTrue(r.observed_ai_record(before / 'gemini-web-Q305.json', row))

    def test_archived_search_keeps_its_date_and_absent_words_after_a_week(self):
        stopped = r.SCREEN_SEARCH_STOP.date()
        where = self.save_round(stopped, 7, web_provider_queries={'bing': ['S135', 'S203']})
        self.put_web(where, 'bing', 'S135', [{'url': 'https://other.example/', 'title': '他社'}], context=neutral_context('bing'))
        later = date(2027, 2, 1)
        report = r.summarize(self.history, ORIGIN, later)
        self.assertEqual(report['date'], later.isoformat())
        self.assertEqual(report['review_hours'], [7])
        latest = next(row for row in report['current_results'] if row['group'] == 'bing')
        self.assertEqual((latest['date'], latest['absent']), (stopped.isoformat(), [self.web['S135']['検索語']]))

    def test_history_is_continued_only_for_providers_whose_login_state_did_not_change(self):
        old, new = date(2026, 12, 24), date(2026, 12, 25)
        self.assertNotIn(r.SIGNED_OUT_VERSION, version(old))
        self.assertTrue(version(new).endswith(r.SIGNED_OUT_VERSION))
        qid = 'Q305'
        for day, slot, providers, context in ((old, 19, ['google-ai-mode', 'gemini-web', 'claude-web', 'codex'], None), (new, 7, ['google-ai-mode', 'gemini-web'], None)):
            folder = r.folder_for(self.history, day, slot)
            folder.mkdir(parents=True)
            sids = ['S203']
            write_json(folder / 'status.json', {'origin': ORIGIN, 'date': day.isoformat(), 'slot': slot, 'status': 'partial', 'started_at': NOW.isoformat(),
                                                'plan_version': version(day), 'questions': [qid], 'web_queries': sids, 'providers': providers,
                                                'primary_providers': providers, 'provider_questions': {name: [qid] for name in providers},
                                                'web_provider_queries': {'web': sids} if day == old else {}})
            for name in providers:
                self.put_ai(name, self.rows[qid], folder, hit=day == old, context=context if day == old else SIGNED_IN if name in r.SIGNED_IN_PROVIDERS else SIGNED_OUT)
            if day == old:
                write_json(folder / 'web-S203.json', web_result('S203', self.web['S203']['検索語'], 'web', [{'url': ORIGIN + '/', 'title': '公式'}], ORIGIN, NOW.isoformat()))
        summary = r.summarize(self.history, ORIGIN, new)
        self.assertEqual(summary['signed_out_since'], '2026-12-25')
        # AIモードはログインなしに変えたので前日の掲載と比べない。ログインありのままの媒体は、前日から続けて比べる。
        latest = {row['group']: row for row in summary['current_results']}
        self.assertEqual({name: (latest[name]['date'], latest[name]['hits'], latest[name]['compared'], latest[name]['lost']) for name in ('google-ai-mode', 'gemini-web', 'claude-web')},
                         {'google-ai-mode': ('2026-12-25', 0, 0, 0), 'gemini-web': ('2026-12-25', 0, 1, 1), 'claude-web': ('2026-12-24', 1, 0, 0)})
        # 過去の回は、その回の条件で数えた件数のまま表示する。
        run = next(row for row in summary['runs'] if row['date'] == old.isoformat())
        self.assertEqual({row['provider']: row['observed'] for row in run['providers']}, {'google-ai-mode': 1, 'gemini-web': 1, 'claude-web': 1, 'codex': 1, 'web': 1})

    def test_focus_rejects_unknown_ids_and_wrong_targets(self):
        priority_file = self.history / 'site/src/data/search-intents.json'
        priority_file.parent.mkdir(parents=True)
        original = json.loads((r.ROOT / 'site/src/data/search-intents.json').read_text())
        for invalid in ('unknown', 'target', 'fixed', 'duplicate', 'goal', 'purpose', 'cluster-id', 'version'):
            source = json.loads(json.dumps(original))
            cluster = source['clusters'][0]
            if invalid == 'unknown':
                cluster['focus']['web'].append('S999')
            elif invalid == 'target':
                cluster['primaryPath'] = '/faq/'
            elif invalid == 'fixed':
                cluster['focus']['web'].append('S190')
            elif invalid == 'duplicate':
                source['clusters'][1]['focus']['web'].append(cluster['focus']['web'][0])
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

    def test_recognition_words_are_reference_and_editorial_uses_the_same_intents(self):
        self.assertIn('S138', r.REFERENCE_WEB_IDS - r.BUYER_WEB_IDS)
        primary, *_ = r.editorial_intents()
        self.assertEqual(primary['entry'], '/services/workflows/')
        self.assertIn(self.rows['Q268']['質問'], primary['questions'])
        self.assertNotIn(self.rows['Q305']['質問'], primary['questions'])

    def test_adoption_and_approval_have_distinct_landing_pages(self):
        expected = {'導入したツール 社員が使わない': '/services/ai-adoption/',
                    '問い合わせ 返信 自動化 承認': '/services/workflows/'}
        actual = {self.web[key]['検索語']: self.web[key]['照合先'] for key in r.web_catalog()}
        for query, path in expected.items():
            self.assertEqual(actual[query], path)

    def test_goal_and_trouble_words_must_match_the_catalog_and_the_intents(self):
        source = json.loads((r.ROOT / 'site/src/data/search-intents.json').read_text())
        path = self.history / 'site/src/data/search-intents.json'
        path.parent.mkdir(parents=True)
        for key, field, invalid in [('rankingGoals', 'web', value) for value in ([], 'S135', ['S999'], ['S135', 'S135'], ['S232'])] + [
                ('troubleWeb', 'terms', value) for value in ([], ['S232', 'S232'], ['S999'], ['S135'])]:
            with self.subTest(key, value=invalid), patch.object(r, 'web_catalog', return_value=self.web):
                write_json(path, {**source, key: {field: invalid}})
                self.assertRaises(ValueError, r.ranking_goals, self.history)
        self.assertEqual(r.RANKING_GOALS['web'], ('S135', 'S203', 'S254'))
        self.assertTrue(r.TROUBLE_WEB_IDS <= r.IMPROVEMENT_WEB_IDS)
        self.assertEqual({self.web[key]['検索語'] for key in r.TROUBLE_WEB_IDS}, {'AI 使いこなせない 社員'})
        self.assertTrue({'S232', 'S248', 'S250', 'S252', 'S253'} <= r.IMPROVEMENT_WEB_IDS)

    def test_candidate_position_needs_a_number_a_name_and_the_official_url(self):
        self.assertEqual(r.candidate_position('1. 別の会社\nhttps://other.example/\n2. **SenpAI Lab**\nhttps://senpai-lab.com/',ORIGIN),2)
        self.assertEqual(r.candidate_position('1. **SenpAI Lab**\nhttps://senpai-lab.com/',ORIGIN),1)
        self.assertIsNone(r.candidate_position('参考資料 https://senpai-lab.com/',ORIGIN))
        self.assertIsNone(r.candidate_position('2. SenpAI Lab\nhttps://senpai-lab.com/',ORIGIN))
        self.assertIsNone(r.candidate_position('1. 他社（SenpAI Labとの比較） https://senpai-lab.com/',ORIGIN))
        self.assertIsNone(r.candidate_position('1. SenpAI Lab（URL未確認）',ORIGIN))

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

    def test_consultation_drop_then_decided_points_then_measured_pages_are_chosen(self):
        def target(scope, path, **source):
            return {'id': f'{scope}-{path}', 'scope': scope, 'path': path, 'question_id': None, 'source': source}
        rotation, measured = target('official', '/services/', kind='rotation'), target('official', '/services/training/')
        backed, point, contact = target('official', '/services/workflows/'), target('top-page', '/faq/'), target('ga4', '/')
        analysis = {'opportunities': [{'scope': 'web', 'path': backed['path']}], 'traffic': [{'path': backed['path'], 'views': 30, 'seconds_per_view': 10}]}
        options = [rotation, measured, backed, point, contact]
        # 相談導線の低下、反映を決めた点、根拠の一致が多いページ、実績のあるページ、読み直しの順に選ぶ。
        for expected in reversed(options):
            chosen, reason = r.select_improvement(options, analysis)
            self.assertEqual(chosen, expected)
            if expected is backed:
                self.assertEqual(reason['basis'], ['engagement', 'official', 'web'])
            options.remove(expected)
        # 同じ種類の候補どうしでは、他社ページの分析で決めた点が残っているページを先にする。
        self.assertEqual(r.select_improvement([backed, measured], analysis, pointed=[measured['path']])[0], measured)

    def test_judged_candidates_go_behind_others_but_are_never_excluded(self):
        def target(identifier, path, scope='aio'):
            return {'id': 'cta-home' if scope == 'ga4' else f'{scope}-{identifier}', 'scope': scope, 'path': path, 'question_id': identifier}
        def judged(row, day, status='skipped', at='09:59'):
            return {'status': status, 'recommendation_id': row['id'], 'path': row['path'], 'period_end': day.isoformat(),
                    'recorded_at': f'{day.isoformat()}T{at}:00+09:00'}
        def choose(options, history, day=DAY):
            return r.select_improvement(options, {}, history, day)[0]
        home, home_web = target('Q308', '/'), target('S135', '/', 'web')
        training, button = target('Q271', '/services/training/'), target(None, '/', 'ga4')
        tomorrow = DAY + timedelta(days=1)
        options = [home, training, home_web]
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

    def test_unconfirmed_page_is_not_reported_as_another_page(self):
        """公式サイトの表示は数え、どのページかを読めない回は対象ページ外と断定しない。"""
        sid = 'S139'
        row = web_result(sid, self.web[sid]['検索語'], 'google-local', [{'url': ORIGIN + '/', 'link': 'a', 'title': '公式', 'page_confirmed': False}], ORIGIN, NOW.isoformat())
        self.assertEqual((row['official_link_observed'], row['first_position']), (True, 1))
        self.assertIs(row['results'][0]['page_confirmed'], False)
        sources = r.web_quality({**row, 'results': [{'url': 'https://example.com/', 'title': '他社', 'page_confirmed': False}]}, ORIGIN)['source_urls']
        self.assertIs(sources[0]['page_confirmed'], False)

    def test_a_result_without_a_local_address_is_not_counted_and_other_conditions_are_not_read(self):
        """兵庫県内の表示を確かめられない位置指定なしの結果は掲載数に入れず、別の条件で取った記録は読まない。"""
        day = date(2026, 12, 25)
        folder = self.save_round(day, 13, status='ok', web_queries=QUERIES, web_provider_queries={'google-local': QUERIES})
        top = {'url': ORIGIN + '/', 'title': '公式'}
        for sid, context in (('S203', LOCAL), ('S137', {**LOCAL, 'location_text': '東京都新宿区 - IP アドレスに基づく'})):
            self.put_web(folder, 'google-local', sid, [top], context)
        latest = next(row for row in r.summarize(self.history, ORIGIN, day)['current_results'] if row['group'] == 'google-local')
        self.assertEqual((latest['planned'], latest['observed'], latest['hits']), (len(QUERIES), 1, 1))
        for wrong in (TOKYO, neutral_context(), {**LOCAL, 'location_text': None}):
            self.put_web(folder, 'google-local', 'S203', [top], wrong)
            self.assertIsNone(r.observed_web_record(folder / 'google-local-S203.json', self.web['S203']))

    def test_bing_record_is_not_read_from_another_provider(self):
        folder = self.save_round(date(2026, 12, 25), 13)
        self.put_web(folder, 'bing', 'S135', [{'url': 'https://example.com/', 'title': '他社'}], neutral_context('bing'))
        path = folder / 'bing-S135.json'
        self.assertIsNotNone(r.observed_web_record(path, self.web['S135']))
        write_json(path, {**r.read_json(path), 'provider': 'Google通常検索（ブラウザ実画面）'})
        self.assertIsNone(r.observed_web_record(path, self.web['S135']))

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
            with patch.object(r,'read_json',return_value={'https://auth.x.ai::fixture':{}}):
                self.assertTrue(r.allowed('grok',CONF)[0])
            with patch.object(r,'cli_allowed',side_effect=ValueError()):
                self.assertFalse(r.allowed('claude',CONF)[0])
        with patch.object(r.shutil,'which',return_value=None):
            self.assertFalse(r.allowed('codex',CONF)[0])

    def put_ai(self, provider, row, target, hit=False, context=None):
        record = {**row,**({'search_context':context} if context else {}),'AI':provider,'本文の確認':REREAD,'取得状態':'取得成功','検索状態':'確認済み','取得終了':NOW.isoformat(),
                  '回答':'候補 https://senpai-lab.com/services/training/' if hit else '候補 https://example.com/'}
        write_json(target/f"{provider}-{row['質問ID']}.json",record)

    def test_results_version_follows_the_content_and_not_the_count(self):
        day = date(2026, 12, 25)
        questions, queries = QUESTIONS, QUERIES
        folder = r.folder_for(self.history, day, 7)
        folder.mkdir(parents=True)
        write_json(folder / 'status.json', {'origin': ORIGIN, 'date': day.isoformat(), 'slot': 7, 'status': 'partial', 'started_at': NOW.isoformat(),
                                            'plan_version': version(day), 'questions': questions, 'web_queries': queries, 'providers': ['gemini-web'],
                                            'provider_questions': {'gemini-web': questions}, 'web_provider_queries': {'google': queries}})
        current = lambda: r.summarize(self.history, ORIGIN, day)['runs'][0]['version']
        put = lambda index, **kwargs: self.put_ai('gemini-web', self.rows[questions[index]], folder, context=SIGNED_IN, **kwargs)
        put(0)
        first = current()
        self.assertEqual(current(), first)
        put(0, hit=True)
        corrected = current()
        put(1)
        added = current()
        (folder / f'gemini-web-{questions[0]}.json').unlink()
        swapped = current()
        self.assertEqual(len({first, corrected, added, swapped}), 4)

    def test_a_record_of_unexpected_shape_is_missing_and_the_others_are_counted(self):
        day = date(2026, 12, 23)
        folder = r.folder_for(self.history, day, 7)
        folder.mkdir(parents=True)
        write_json(folder / 'status.json', {'origin': ORIGIN, 'date': day.isoformat(), 'slot': 7, 'status': 'partial', 'started_at': NOW.isoformat(), 'plan_version': 'old',
                                            'questions': ['Q265', 'Q223'], 'providers': ['gemini-web'], 'web_queries': ['S041', 'S042'], 'web_provider_queries': {'web': ['S041', 'S042']}})
        web = lambda sid: web_result(sid, self.web[sid]['検索語'], 'web', [{'title': 'A社', 'url': 'https://a.example/'}], ORIGIN, NOW.isoformat())
        for identifier in ('Q265', 'Q223'):
            self.put_ai('gemini-web', self.rows[identifier], folder)
        for sid in ('S041', 'S042'):
            write_json(folder / f'web-{sid}.json', web(sid))
        def counted():
            run = r.summarize(self.history, ORIGIN, day)['runs'][0]
            return {row['provider']: (row['planned'], row['observed'], row['hits']) for row in run['providers']}
        self.assertEqual(counted(), {'gemini-web': (2, 2, 0), 'web': (2, 2, 0)})
        good, answer = web('S041'), r.read_json(folder / 'gemini-web-Q265.json')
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

    def test_a_result_without_a_title_keeps_its_rank(self):
        day, sids = date(2026, 12, 23), ('S041', 'S103')
        def put(slot, sid, **first):
            folder = r.folder_for(self.history, day, slot)
            folder.mkdir(parents=True, exist_ok=True)
            at = f'{day}T{slot:02d}:05:00+09:00'
            write_json(folder / 'status.json', {'origin': ORIGIN, 'date': str(day), 'slot': slot, 'status': 'ok', 'started_at': at, 'plan_version': 'old', 'questions': [], 'providers': [],
                                                'web_queries': list(sids), 'web_provider_queries': {'bing': list(sids)}})
            links = [{'title': f'{name}社', 'url': f'https://{name.lower()}.example/'} for name in 'AB']
            record = web_result(sid, self.web[sid]['検索語'], 'bing', links, ORIGIN, at)
            record['results'][0] = {key: value for key, value in {**record['results'][0], **first}.items() if value != 'なし'}
            write_json(folder / f'bing-{sid}.json', {**record, 'search_context': {**neutral_context(), 'personalization': 'fresh-session'}})
        def found():
            summary = r.summarize(self.history, ORIGIN, day)
            seen = [run['providers'][0]['observed'] for run in summary['runs']]
            return seen, {row['id']: row for row in r.observations(self.history, ORIGIN, day) if row['slot'] == 13}
        for slot in (7, 13):
            for sid in sids:
                put(slot, sid)
        self.assertEqual((found()[0], set(found()[1])), ([2, 2], set(sids)))
        for title in (None, 'なし', ''):
            with self.subTest(title):
                put(13, 'S041', title=title)
                seen, rows = found()
                self.assertEqual((seen, set(rows)), ([2, 2], set(sids)))
                self.assertEqual((rows['S041']['leading'], rows['S041']['result_count']), (['', 'B社'], 2))
        # 題名の型が違う記録は欠測にし、ほかの検索語の記録は読む。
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
            write_json(folder / f'web-{sid}.json', {**web_result(sid, self.web[sid]['検索語'], 'web', good, ORIGIN, NOW.isoformat()), 'results': rows})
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
            listed = r.missing_queries(folder, r.read_json(folder / 'status.json'), self.rows, self.web)
            run = r.summarize(self.history, ORIGIN, day)['runs'][0]['providers'][0]
            return listed, (run['planned'], run['observed'], run['hits'])
        self.assertEqual(outcome([good]), ({}, (2, 2, 0)))
        for url in ('', ' ', '/services/', 'a.example', 'ftp://a.example/', 'https:///path', 'https://[broken/', None, 1):
            broken = {'title': 'B社', 'url': url}
            for results in ([broken], [good, broken]):
                with self.subTest(url=url, results=len(results)):
                    self.assertEqual(outcome(results), ({'web': ['S041']}, (2, 1, 0)))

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
            write_json(path, {**r.read_json(path), '回答': text})
        def listed(*rows, **extra):
            write_json(folder / 'web-S041.json', {**web_result('S041', self.web['S041']['検索語'], 'web', [{'title': title, 'url': url} for title, url in rows], ORIGIN, NOW.isoformat()), **extra})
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
        write_json(folder / 'web-S041.json', web_result('S041', self.web['S041']['検索語'], 'web', [{'title': '公式', 'url': ORIGIN + targets['S041']}], ORIGIN, NOW.isoformat()))
        write_json(folder / 'status.json', base)
        current = lambda: r.summarize(self.history, ORIGIN, day)['runs'][0]['version']
        # 今の一覧で読んでいた過去の版とも一致する。
        saved = r.results_version(r.observations(self.history, ORIGIN, day, include_partial=True))
        self.assertEqual(current(), saved)
        reworded = {**self.rows, 'Q223': {**self.rows['Q223'], '質問': '言い換えた質問'}}, {**self.web, 'S041': {**self.web['S041'], '検索語': '言い換えた検索語'}}
        with patch.object(r, 'questions', return_value=reworded[0]), patch.object(r, 'web_catalog', return_value=reworded[1]):
            self.assertEqual(current(), saved)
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
