"""重点の地域比較、公式集計と過去のAI回答の境界。"""
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import regional_discovery as reg


class RegionalTest(unittest.TestCase):
    def test_web_and_ai_have_identical_topics_and_keep_old_terms(self):
        watch, prompts = reg.comparison_catalog()
        terms = {reg.normalized(row['term']) for row in watch}
        old = reg.web_catalog()
        self.assertTrue(all(reg.normalized(old[key]['検索語']) in terms for key in reg.FOCUSED_WEB_IDS | reg.TROUBLE_WEB_IDS))
        self.assertEqual(len(terms), len(watch))
        compared = [{reg.normalized(reg.PREFIX.fullmatch(row['term'])[2]) for row in watch if row.get('area') == region}
                    for region in reg.REGIONS]
        self.assertTrue(all(group == compared[0] for group in compared))
        self.assertEqual(len({sum(row.get('area') == place for row in watch) for place in reg.REGIONS}), 1)
        for topic in ('競合ai', '業務自動化'):
            self.assertIn(topic, terms)
            self.assertIn('明石 ' + topic, terms)
            self.assertIn('兵庫 ' + topic, terms)
        for term in terms:
            self.assertRegex(term, r'ai|業務自動化$')
            self.assertNotRegex(term, r'ツール連携|議事録|議事メモ|会議録|chatgpt|copilot|excel|転記ミス|見積書')
        self.assertEqual(reg.match_terms(watch, {'競合 ＡＩ', '明石競合AI', '兵庫県 業務 自動化'}),
                         {'競合 ai': '競合ai', '明石競合ai': '明石 競合ai', '兵庫県 業務 自動化': '兵庫 業務自動化'})
        self.assertIn('明石市 ai 業務自動化', terms)
        self.assertIn('神戸市 ai 業務自動化', terms)
        self.assertEqual(len({prompt['question'] for prompt in prompts}), len(prompts))
        self.assertEqual(len({prompt['id'] for prompt in prompts}), len(prompts))
        for place in reg.REGIONS:
            region = [row for row in prompts if row['region'] == place]
            self.assertEqual([row['topic'] for row in region], [row['topic'] for row in prompts if row['region'] == '明石'])
            for row in region:
                self.assertIn(reg.normalized(place + ' ' + row['topic']), terms)
                self.assertEqual(reg.region_of(row['question']), place)
                self.assertNotIn('SenpAI Lab',row['question'])
        for term in ('AI 業務効率化', 'AI 業務自動化', 'AI 自動化'):
            self.assertEqual([row['region'] for row in prompts if row['topic'] == term],list(reg.REGIONS))
        self.assertIsNone(reg.region_of('明石と神戸で相談できるのは？'))
        self.assertEqual(reg.region_of('兵庫県明石市でAIを導入したい'), '明石')

    def test_same_daily_topics_and_answer_pages(self):
        watch, prompts = reg.comparison_catalog()
        self.assertEqual(len({row['id'] for row in prompts}), 53 * 8)
        self.assertEqual(reg.region_of('兵庫県伊丹市の研修'), '伊丹')
        self.assertEqual(len(watch), 58 * 8 + 3)
        indexed = {item['term']:item for item in watch}
        for region in reg.REGIONS:
            self.assertEqual(sum(item.get('area') == region for item in watch), 58)
            for topic in ('AI 導入支援', 'AI 業務効率化', 'AI 無料相談', 'AI 社内研修', 'AI 業務自動化', 'AI 日報 自動化'):
                term = region + ' ' + topic
                target = next(row for row in prompts if row['region'] == region and row['topic'] == topic)
                self.assertEqual(indexed[term]['path'], target['path'])
            self.assertTrue(indexed[region + ' AI 業務効率化']['priority'])
        import free_rank
        self.assertEqual([row['term'] for row in watch[:100]], free_rank.schedule())
        self.assertEqual(prompts[0]['region'], '明石')
        self.assertEqual(reg.region_of('兵庫県加古川市の相談先は？'), '加古川')
        self.assertFalse(any('補助金' in term or '助成金' in term for term in indexed))

    def test_prefecture_and_city_prefixes_select_the_same_region(self):
        watch, _ = reg.comparison_catalog()
        from free_rank import PRIORITY
        from ranking_pages import REGION
        from site_text import protected_changes
        self.assertEqual(len(reg.REGIONS),8)
        self.assertEqual(PRIORITY, reg.REGIONS)
        for key, name in reg.REGION_NAMES.items():
            self.assertRegex(key,REGION)
            self.assertTrue(protected_changes(key + 'で相談','相談'))
            if name.endswith('市'):
                for prefix in ('兵庫県','兵庫県 ','兵庫県　'):
                    label = prefix + name + 'ＡＩ相談'
                    self.assertEqual(reg.region_of(label),key)
                    self.assertEqual(reg.match_terms(watch,[label]),{reg.normalized(label):key+' ai 相談'})
        self.assertIsNone(reg.region_of('兵庫県 西宮市と伊丹市の比較'))

    def test_aliases_count_each_search_term_once(self):
        actual = {'兵庫県ＡＩ導入支援', '兵庫 AI 導入支援', '神戸市AI導入支援', '神戸市AI導入支援事例', '補助金'}
        watch, _ = reg.comparison_catalog()
        aliases = reg.match_terms(watch, actual)
        self.assertEqual(aliases, {'兵庫県ai導入支援': '兵庫県 ai導入支援', '神戸市ai導入支援': '神戸市 ai導入支援'})
        with patch.object(reg, 'average_positions', return_value={
                '兵庫ai導入支援': {'position': 3, 'impressions': 2},
                '兵庫 ai 導入支援': {'position': 6, 'impressions': 1}}), patch.object(reg,'archived_answers',return_value=({},{})):
            terms, _ = reg.regional_report(Path('.'), 'https://test.example', {'current':{'/':dict.fromkeys(actual)}})
        target = next(row for row in terms if row['term'] == '兵庫 AI 導入支援')
        self.assertEqual(target['ranking'], {'impressions': 3, 'position': 4})

    def test_average_position_matches_only_measured_days_and_own_pages(self):
        origin = 'https://example.com'
        block = {'dimensions':['page','query'],'searchType':'web','scope':'overall','property':'website','status':'ok',
                 'rows':[{'keys':[origin+'/', '明石 ＡＩ'],'impressions':3,'position':3},
                         {'keys':[origin+'/works/', '明石 ai'],'impressions':1,'position':7},
                         {'keys':['https://else.test/', '明石 AI'],'impressions':36,'position':1},
                         {'keys':['a'],'impressions':1,'position':5},
                         {'keys':[origin+'/', '兵庫 AI'],'impressions':0,'position':4}]}
        scope = {'end':'2026-12-27', 'missing': [f'2026-12-{n}' for n in range(21,27)]}
        with patch.object(reg,'daily_report',return_value={'extended':[block]}) as read:
            self.assertEqual(reg.average_positions(Path('.'),origin,scope), {'明石 ai':{'impressions':4,'position':4}})
            read.assert_called_once_with(Path('.'),date(2026,12,27),origin,'overall')
            for broken in ([None], [{**block, 'rows': [None]}], [{**block, 'rows': [{'keys': None}]}]):
                read.return_value = {'extended': broken}
                self.assertEqual(reg.average_positions(Path('.'), origin, scope), {})
            read.return_value = {'extended': [block]}
            block['limited'] = True
            self.assertEqual(reg.average_positions(Path('.'), origin, scope),{})
            read.side_effect = OSError()
            self.assertEqual(reg.average_positions(Path('.'), origin, scope),{})

    def test_reuses_exact_question_only_and_keeps_manual_prompts_free_of_answer_text(self):
        prompts = reg.comparison_catalog()[1]
        text = prompts[0]['question']
        def example(key, event, query=text, slot=13):
            return {'kind':'ai','provider':key,'query':query,'date':'2026-12-26','slot':slot,
                    'hit':event in ('cited','linked'),'mentioned':event=='named',
                    'quality':{'branded':event=='brand','citation':{'unclear':None,'cited':True}.get(event,False),
                               'source_urls':[{'url':'https://example.com/services/?private=true','role':'citation','official':True}]},
                    'answer':'非公開回答'}
        rows = [example(key, state) for key, state in zip(reg.BROWSER_PROVIDERS,('named','linked','absent','cited','unclear'))]
        rows.extend([example('chatgpt-web','cited',slot=7),example('gemini-web','absent','兵庫県の別の質問'),
                     example('claude-web','brand'),example('claude-web','named','別の質問'),dict(rows[0],kind='web')])
        with TemporaryDirectory() as folder, patch.object(reg,'observations',return_value=rows):
            terms, report=reg.regional_report(Path(folder),'https://example.com',{'end':'2026-12-27','missing':[]})
        self.assertEqual(report['comparison']['questions'],1)
        focus = {row['region'] + ' ' + row['topic'] for row in report['prompts']
                 if row['topic'] in report['focus_topics']}
        self.assertEqual(focus, set(reg.free_rank.focus_terms({})))
        self.assertGreater(len(report['prompts']), len(focus))
        self.assertEqual(report['other'][0]['region'],'兵庫')
        selected=report['prompts'][0]['results']
        self.assertEqual(selected['grok-web']['cited_path'],'/services/')
        self.assertEqual(selected['chatgpt-web']['state'],'named')
        self.assertEqual(selected['google-ai-mode']['state'],'unclear')
        self.assertFalse(any(r['results'] for r in report['prompts'][1:]))
        self.assertNotIn('非公開回答',str(report))
        self.assertNotIn('private=true',str(report))
        self.assertTrue(terms)
