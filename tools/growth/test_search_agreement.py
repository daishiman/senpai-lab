"""検索画面と許可済みの出力を混ぜずに比較する。"""
import json
from datetime import date
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory

import search_agreement as agreement
from test_search_rounds import neutral_context, ORIGIN


class SearchAgreementTest(unittest.TestCase):
    def setUp(self):
        context = dict(neutral_context(), city_requested='東京', location_method='simulated-device',
                       location_text='西新宿、東京都新宿区 - デバイスに基づく', device='desktop')
        self.urls = [ORIGIN + '/faq/', 'https://example.org/', 'https://example.net/']
        self.screen = dict(kind='web', search_context=context, query='相談', provider='google', id='S208',
                           date='2026-12-26', slot=7, at='2026-12-26T07:00:00+09:00', path='/faq/',
                           web_sources=[{'url':url} for url in self.urls])
        self.sample = dict(profile='test-1', query='相談', provider='google', id='S208', slot=7,
                           location='西新宿、東京都新宿区', country='jp', language='ja', device='desktop',
                           at='2026-12-26T07:15:00+09:00', category='organic', personalized=False,
                           complete=True, urls=list(reversed(self.urls)))

    def test_same_depth_and_own_vs_target(self):
        def check(**changes):
            return agreement.compare(self.screen, dict(self.sample, **changes), ORIGIN)
        self.assertTrue(check()['target_known'])
        self.assertTrue(check()['target_same'])
        self.assertFalse(check(urls=[ORIGIN, *self.urls[1:]])['target_same'])
        self.assertTrue(check(urls=['https://example.com/', *self.urls[1:], ORIGIN])['google_only'])
        for k, v in (('at','2026-12-26T07:15:01+09:00'), ('at','2026-12-26T07:00:00'),
                     ('language','en'), ('device','mobile'), ('location','明石市'), ('country','us'),
                     ('personalized',True), ('query','別の語'), ('complete',False), ('category','ads'),
                     ('urls',self.urls[:2]), ('urls',[None]*3)):
            self.assertIsNone(check(**{k:v}))
        self.screen['web_sources'][1]['page_confirmed'] = False
        self.assertTrue(check()['target_known'])
        self.screen['web_sources'][0]['page_confirmed'] = False
        self.assertFalse(check()['target_known'])
        self.assertFalse(check()['api_only'])

    def test_duplicates_missing_and_profiles_are_not_pooled(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            day = date(2026,12,26)
            def replay():
                return agreement.summarize(root, [self.screen], ORIGIN, day, 7)
            self.assertIsNone(replay())
            file = root / 'aio/search-api/2026-12-26.json'
            file.parent.mkdir(parents=True)
            file.write_text(json.dumps([self.sample, self.sample, dict(self.sample,profile='second'),
                                        dict(self.sample,profile='bad?',id='other')]))
            result = {row['profile']:row for row in replay()}
            self.assertEqual(result['test-1']['unmatched'],1)
            self.assertEqual(result['second']['paired'],1)
            self.assertNotIn('urls', str(result))
            self.assertNotIn('相談', str(result))
            self.assertEqual(len(result),2)
