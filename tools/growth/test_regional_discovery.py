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
        self.assertEqual(compared[0], compared[1])
        self.assertEqual(compared[1], compared[2])
        self.assertEqual(len({sum(row.get('area') == place for row in watch) for place in reg.REGIONS}), 1)
        self.assertIn('明石市 ai 業務自動化', terms)
        self.assertIn('神戸市 ai 業務自動化', terms)
        self.assertGreaterEqual(len(prompts), 150)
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
        self.assertEqual(report['other'][0]['region'],'兵庫')
        selected=report['prompts'][0]['results']
        self.assertEqual(selected['grok-web']['cited_path'],'/services/')
        self.assertEqual(selected['chatgpt-web']['state'],'named')
        self.assertEqual(selected['google-ai-mode']['state'],'unclear')
        self.assertFalse(any(r['results'] for r in report['prompts'][1:]))
        self.assertNotIn('非公開回答',str(report))
        self.assertNotIn('private=true',str(report))
        self.assertTrue(terms)
