import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from aio_competitor import (CATEGORIES, ai_list_positions, candidates_for_observation, competitor_findings_for,
                            summarize_competitors, valid_competitor_review, web_quality, review_queue)
from aio_quality import evaluate, summarize_quality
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
    def test_ai_and_web_candidates_only_from_valid_nonbranded_observations(self):
        ai = {**BASE, 'answer': ANSWER, 'quality': evaluate(RAW, ORIGIN)}
        candidates = candidates_for_observation(ai)
        self.assertEqual([(v['url'], v['position']) for v in candidates], [(OTHER, 1), ('https://second.example/', 2), ('https://source.example/', None)])
        self.assertEqual(candidates_for_observation({**ai, 'hit': True}), [])
        for invalid in ({'coverage': 'partial'}, {'branded': True}, {'confounded': True}, {'mention': True}, {'question_kind': 'topic'}):
            self.assertEqual(candidates_for_observation({**ai, 'quality': {**ai['quality'], **invalid}}), [])
        web_record = {'status': 'observed', 'query_id': 'S041', 'query': '明石 AI 研修', 'results': [{'url': f'https://site{i}.example/'} for i in range(7)]}
        web = {**BASE, 'provider': 'google', 'kind': 'web', 'id': 'S041', 'query': web_record['query'],
               'buyer_query': True, 'web_sources': web_quality(web_record, ORIGIN)['source_urls']}
        self.assertEqual(len(candidates_for_observation(web)), 5)
        self.assertEqual(candidates_for_observation({**web, 'buyer_query': False}), [])
        self.assertEqual(candidates_for_observation({**web, 'query': 'SenpAI Lab AI研修'}), [])
        self.assertEqual(web_quality({'status': 'unconfirmed', 'results': []}, ORIGIN)['coverage'], 'missing')

    def test_ai_rank_does_not_invent_number_from_a_source_list_or_broken_list(self):
        self.assertEqual(ai_list_positions('リンク集\n1. 他社\nhttps://other.example/'), {})
        self.assertEqual(ai_list_positions('候補です。\n3. 他社\nhttps://other.example/'), {})
        self.assertEqual(ai_list_positions('候補です。\n1. 他社\n参照リンク: https://other.example/'), {})
        self.assertEqual(ai_list_positions('候補です。\n他社を紹介します。'), {})

    def test_source_review_is_validated_and_only_public_findings_are_exported(self):
        with TemporaryDirectory() as directory:
            history = Path(directory)
            quality = evaluate(RAW, ORIGIN)
            review = review_for()
            self.assertTrue(valid_competitor_review(review['competitor']))
            save_review(history, quality, {'sources': [review]})
            applied = apply_recorded_review(history, quality)
            ai = {**BASE, 'answer': ANSWER, 'quality': applied}
            web_record = {'status': 'observed', 'query_id': 'S041', 'query': 'AI研修', 'results': [{'url': OTHER}]}
            web_quality_record = web_quality(web_record, ORIGIN)
            save_review(history, web_quality_record, {'sources': [review_for()]})
            web = {**BASE, 'provider': 'google', 'kind': 'web', 'id': 'S041', 'query': 'AI研修', 'buyer_query': True,
                   'web_sources': apply_recorded_review(history, web_quality_record)['source_urls']}
            aggregate = summarize_competitors([ai, {**ai, 'slot': 19}, web])
            item = next(v for v in aggregate if v['url'] == OTHER)
            self.assertEqual((item['observations'], item['ai_observations'], item['web_observations'], item['reviewed_observations']), (3, 2, 1, 3))
            self.assertEqual((item['best_ai_candidate_position'], item['best_web_position']), (1, 1))
            self.assertEqual(item['category_counts']['audience_use']['confirmed'], 3)
            self.assertEqual(item['category_counts']['expertise']['unknown'], 3)
            self.assertEqual(len(item['public_findings']), 6)
            queue = review_queue(aggregate)
            self.assertTrue(queue)
            self.assertNotIn(OTHER, [entry['url'] for entry in queue])
            self.assertEqual(queue[0]['required_categories'], list(CATEGORIES))
            self.assertIn('原文', queue[0]['reason'])
            self.assertNotIn('非公開の照合内容', json.dumps(aggregate, ensure_ascii=False))
            self.assertNotIn('非公開の照合内容', json.dumps(summarize_quality([ai], [BASE]), ensure_ascii=False))
            findings = competitor_findings_for([ai, web], 'Q309', BASE['path'])
            self.assertEqual(len(findings), 1)
            self.assertEqual(findings[0]['category'], 'audience_use')
            self.assertEqual(competitor_findings_for([ai], 'Q309', '/other/'), [])
            self.assertEqual(competitor_findings_for([ai], 'Q101', BASE['path']), [])
            self.assertEqual(findings[0]['question'], '自社の主な顧客課題は何ですか。')
            malformed = review_for()['competitor']
            malformed['categories']['audience_use']['question'] = ''
            self.assertFalse(valid_competitor_review(malformed))
            with self.assertRaises(ValueError):
                save_review(history, quality, {'sources': [{**review, 'competitor': malformed}]})

    def test_review_queue_is_scoped_to_question_and_material_information(self):
        answer = f'候補です。\n1. 株式会社他社A\n料金は月額50,000円。最低3か月。\n{OTHER}'
        def row(text, day, **extra):
            raw = {**RAW, '回答': text, '質問ID': extra.get('id', BASE['id']), '質問': extra.get('query', BASE['query'])}
            return {**BASE, 'date': day, 'answer': text, 'quality': evaluate(raw, ORIGIN), **extra}
        reviewed = row(answer, '2026-12-01')
        reviewed['quality']['source_urls'][0].update(competitor=review_for()['competitor'], competitor_reviewed_at='2026-12-01T12:00:00+09:00', verification='verified')
        same = row(f'支援先の候補を挙げます。\n1. 他社A\n月額5万円、契約は最低3ヶ月です。\n{OTHER}', '2026-12-02')
        omitted = row(f'候補です。\n1. 他社A\n{OTHER}', '2026-12-03')
        self.assertEqual(review_queue(summarize_competitors([reviewed, same, omitted])), [])
        changed = row(answer.replace('50,000円', '60,000円'), '2026-12-04')
        distinct = row(answer, '2026-12-05', id='Q270', query='中小企業の業務自動化支援の候補を比較してください。')
        old = row(answer.replace('50,000円', '70,000円'), '2026-11-30')
        queue, = review_queue(summarize_competitors([old, reviewed, changed, {**changed, 'slot': 19}, distinct]))
        self.assertEqual({value['review_reason'] for value in queue['contexts']}, {'new_information', 'new_question'})
        self.assertEqual(len(queue['contexts']), 2)
        self.assertNotIn('70,000', json.dumps(queue))
        self.assertTrue(all('回答' not in context for context in queue['contexts']))
        renamed = row(answer.replace('他社A', '他社C'), '2026-12-07')
        self.assertEqual(review_queue(summarize_competitors([reviewed, renamed]))[0]['contexts'][0]['review_reason'], 'new_information')
        overdue = row(answer, '2026-12-31')
        self.assertEqual(review_queue(summarize_competitors([reviewed, overdue]))[0]['contexts'][0]['review_reason'], 'review_due')

    def test_unreviewed_or_mismatched_original_source_never_becomes_own_claim(self):
        quality = evaluate(RAW, ORIGIN)
        ai = {**BASE, 'answer': ANSWER, 'quality': quality}
        self.assertEqual(competitor_findings_for([ai], 'Q309', BASE['path']), [])
        with TemporaryDirectory() as directory:
            history = Path(directory)
            review = {**review_for(), 'status': 'mismatch'}
            save_review(history, quality, {'sources': [review]})
            record = {**ai, 'quality': apply_recorded_review(history, quality)}
            self.assertEqual(competitor_findings_for([record], 'Q309', BASE['path']), [])
        for invalid in ({}, {'categories': {}}, {'categories': None}, None):
            self.assertFalse(valid_competitor_review(invalid))
        for field, value in [('status', 'wrong'), ('basis', 'unconfirmed'), ('action', 'wrong'), ('evidence', ''),
                             ('public_summary', ''), ('public_summary', 'x'*241), ('question', '')]:
            review = review_for()['competitor']
            review['categories']['audience_use'][field] = value
            self.assertFalse(valid_competitor_review(review))


if __name__ == '__main__':
    unittest.main()
