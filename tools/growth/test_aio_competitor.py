from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from aio_competitor import CATEGORIES, valid_competitor_review, web_quality
from aio_quality import evaluate
from aio_quality_review import apply_recorded_review, save_review


ORIGIN = 'https://senpai-lab.com'
OTHER = 'https://other.example/service'
QUESTION = '中小企業向けAI業務支援の候補を比較してください。'
BASE = {'provider': 'codex', 'kind': 'ai', 'id': 'Q309', 'query': QUESTION, 'date': '2026-12-21', 'slot': 13,
        'path': '/services/workflows/', 'plan_version': 'v1', 'hit': False}
ANSWER = f'支援先の候補です。\n1. 他社A\n{OTHER}\n2. 他社B\nhttps://second.example/\n参照リンク: https://source.example/'
RAW = {'AI': 'codex', '質問ID': 'Q309', '質問': QUESTION, '取得状態': '取得成功', '検索状態': '確認済み', '回答': ANSWER}


def review_for(url=OTHER):
    categories = {category: {'status': 'unknown', 'basis': 'unconfirmed', 'action': 'verify_source',
                             'evidence': '原文の照合記録', 'own_comparison': '自社の非公開の照合内容'} for category in CATEGORIES}
    categories['audience_use'] = {'status': 'confirmed', 'basis': 'published_terms', 'action': 'ask_owner',
                                  'evidence': '確認日時と掲載元', 'own_comparison': '自社の非公開の照合内容',
                                  'public_summary': '中小企業向けの用途が掲載されていた。', 'question': '自社の主な顧客課題は何ですか。'}
    return {'url': url, 'status': 'verified', 'scope': '最新の公開ページ', 'evidence': '根拠照合済み',
            'competitor': {'categories': categories}}


class CompetitorTest(unittest.TestCase):
    def test_web_results_keep_their_order_and_missing_results_are_not_counted(self):
        found = web_quality({'status': 'observed', 'results': [{'url': OTHER}, {'url': f'{ORIGIN}/services/', 'page_confirmed': False}]}, ORIGIN)
        self.assertEqual(found['coverage'], 'complete')
        self.assertEqual([(row['position'], row['official'], row.get('page_confirmed')) for row in found['source_urls']], [(1, False, None), (2, True, False)])
        self.assertEqual(web_quality({'status': 'unconfirmed', 'results': []}, ORIGIN)['coverage'], 'missing')

    def test_saved_review_is_applied_to_the_matching_source(self):
        with TemporaryDirectory() as directory:
            history = Path(directory)
            quality = evaluate(RAW, ORIGIN)
            review = review_for()
            save_review(history, quality, {'sources': [review]})
            applied = apply_recorded_review(history, quality)
            source = next(row for row in applied['source_urls'] if row['url'] == OTHER)
            self.assertEqual((source['verification'], source['competitor']), ('verified', review['competitor']))
            malformed = review_for()['competitor']
            malformed['categories']['audience_use']['question'] = ''
            with self.assertRaises(ValueError):
                save_review(history, quality, {'sources': [{**review, 'competitor': malformed}]})

    def test_review_needs_every_category_with_evidence(self):
        self.assertTrue(valid_competitor_review(review_for()['competitor']))
        for invalid in ({}, {'categories': {}}, {'categories': None}, None):
            self.assertFalse(valid_competitor_review(invalid))
        for field, value in [('status', 'wrong'), ('basis', 'unconfirmed'), ('action', 'wrong'), ('evidence', ''),
                             ('public_summary', ''), ('public_summary', 'x'*241), ('question', '')]:
            review = review_for()['competitor']
            review['categories']['audience_use'][field] = value
            self.assertFalse(valid_competitor_review(review))


if __name__ == '__main__':
    unittest.main()
