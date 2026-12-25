import json
from pathlib import Path
import unittest

import site_text

RAW = (Path(__file__).resolve().parents[2] / site_text.FILE).read_text(encoding='utf-8')
SAME = '仕事の流れを聞き取ります。'
SITE = {'brand': SAME, 'services': [
    {'slug': 'workflows', 'title': '業務の仕組み化', 'heading': '大見出し', 'price': '月額5万円', 'description': SAME, 'concern': '同じ作業を繰り返している',
     'scenarios': [SAME, '料金は月額5万円です。'], 'supportItems': [{'title': '聞き取り', 'description': SAME}],
     'examples': [{'title': '日報', 'description': '集計を自動にする', 'steps': [{'kind': 'ai', 'text': '要点を書き出す'}]}]},
    {'slug': 'other', 'description': '対象外のサービス'}]}


class SiteTextTest(unittest.TestCase):
    def test_only_listed_texts_without_prices_or_results_are_editable(self):
        self.assertEqual(site_text.texts(SITE), {
            'services.workflows.description': SAME, 'services.workflows.concern': '同じ作業を繰り返している', 'services.workflows.scenarios.0': SAME,
            'services.workflows.supportItems.0.title': '聞き取り', 'services.workflows.supportItems.0.description': SAME,
            'services.workflows.examples.0.title': '日報', 'services.workflows.examples.0.description': '集計を自動にする',
            'services.workflows.examples.0.steps.0.text': '要点を書き出す'})
        self.assertEqual(site_text.texts({}), {})

    def test_page_and_heading_follow_the_place(self):
        self.assertEqual(site_text.page_of('services.workflows.concern'), '/services/')
        self.assertEqual(site_text.page_of('services.training.scenarios.1'), '/services/training/')
        for place in ('services.workflows.title', 'services.workflows.price', 'services.other.description', 'contact.email', 'services.workflows.scenarios'):
            with self.subTest(place=place):
                self.assertIsNone(site_text.page_of(place))
        self.assertTrue(site_text.heading('services.workflows.supportItems.0.title'))
        self.assertFalse(site_text.heading('services.workflows.concern'))

    def test_every_real_place_can_be_replaced_alone_with_the_format_kept(self):
        places = site_text.texts(json.loads(RAW))
        self.assertGreater(len(places), 50)
        for place, before in places.items():
            with self.subTest(place=place):
                text = site_text.replaced(RAW, place, before, '差し替えた"文"')
                self.assertEqual(site_text.texts(json.loads(text)), {**places, place: '差し替えた"文"'})
                self.assertEqual(text.count('\n'), RAW.count('\n'))
                self.assertEqual(len([1 for old, new in zip(RAW.splitlines(), text.splitlines()) if old != new]), 1)

    def test_the_same_sentence_elsewhere_is_left_alone(self):
        raw = json.dumps(SITE, ensure_ascii=False)
        changed = json.loads(site_text.replaced(raw, 'services.workflows.supportItems.0.description', SAME, '新しい文'))
        self.assertEqual((changed['brand'], changed['services'][0]['description'], changed['services'][0]['scenarios'][0]), (SAME, SAME, SAME))
        self.assertEqual(changed['services'][0]['supportItems'][0]['description'], '新しい文')
        for place, before in (('services.workflows.description', '別の文'), ('services.workflows.title', '業務の仕組み化'), ('services.workflows.scenarios.1', '料金は月額5万円です。')):
            with self.subTest(place=place), self.assertRaises(ValueError):
                site_text.replaced(raw, place, before, '新しい文')
        # 文字を別の書き方で保存したファイルは、書き換える箇所を決められないため変えない。
        with self.assertRaisesRegex(ValueError, '特定できません'):
            site_text.replaced(json.dumps(SITE), 'services.workflows.description', SAME, '新しい文')

    def test_only_the_reviewed_sentence_passes(self):
        raw = json.dumps(SITE, ensure_ascii=False, indent=2)
        item = {'place': 'services.workflows.concern', 'before': {'body': '同じ作業を繰り返している'}, 'after': {'body': '同じ作業を何度も繰り返している'}}
        text = site_text.replaced(raw, item['place'], item['before']['body'], item['after']['body'])
        self.assertTrue(site_text.reviewed(raw, text, item))
        self.assertFalse(site_text.reviewed(raw, text.replace('月額5万円', '月額3万円'), item))
        self.assertFalse(site_text.reviewed(raw, raw, item))
        self.assertFalse(site_text.reviewed(raw, text + '\n', item))
        self.assertFalse(site_text.reviewed(raw, text, {}))


if __name__ == '__main__':
    unittest.main()
