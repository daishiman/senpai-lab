import unittest

from aio_quality import evaluate, summarize_quality


ORIGIN = 'https://senpai-lab.com'


def observation(answer, *, identifier='Q309', question='明石の中小企業向けAI支援サービスを比較したいです。', **extra):
    return {'質問ID': identifier, '質問': question, '取得状態': '取得成功', '検索状態': '確認済み', '回答': answer, **extra}


class AioQualityTest(unittest.TestCase):
    def quality(self, answer, **extra):
        return evaluate(observation(answer, **extra), ORIGIN)

    def test_citation_body_mention_and_candidates_are_independent(self):
        cited = self.quality('他社について説明します。\n出典: [SenpAI Labの資料](https://senpai-lab.com/article)')
        self.assertIs(cited['citation'], True)
        self.assertIs(cited['mention'], False)
        self.assertIs(cited['candidate'], False)
        named = self.quality('SenpAI Labは明石で事業をしています。')
        self.assertIs(named['citation'], False)
        self.assertIs(named['mention'], True)
        self.assertIsNone(named['candidate'])
        self.assertEqual(named['accuracy'], 'unreviewed')
        link = self.quality('https://senpai-lab.com/ を参照できます。')
        self.assertIsNone(link['citation'])
        self.assertIs(link['mention'], False)
        self.assertEqual(link['source_urls'][0]['role'], 'link')

    def test_candidate_and_condition_specific_recommendation(self):
        candidate = self.quality('依頼先の候補です。\n1. SenpAI Lab（明石）\n公式URL: https://senpai-lab.com/')
        self.assertIs(candidate['candidate'], True)
        self.assertIsNone(candidate['recommendation'])
        recommended = self.quality('中小企業で業務改善を重視するなら、SenpAI Labがおすすめです。')
        self.assertIs(recommended['recommendation'], True)
        self.assertIs(recommended['candidate'], True)
        self.assertEqual(recommended['accuracy'], 'unreviewed')
        self.assertEqual(recommended['comparison_review'], 'unreviewed')

    def test_negative_and_unrelated_recommendation_are_not_positive(self):
        for answer in ('SenpAI Labはおすすめしません。中小企業向けにはA社がおすすめです。',
                       'SenpAI Labは比較対象ですが、業務効率化ならA社がおすすめです。',
                       'SenpAI Labは、中小企業向けにA社をおすすめしています。',
                       'SenpAI LabはA社が中小企業向けにおすすめですと紹介しています。',
                       '候補を説明します。\n1. SenpAI Lab（参考資料）\nhttps://senpai-lab.com/',
                       '比較条件です。\n- SenpAI Labの会社概要に料金を記載。',
                       'SenpAI Labがおすすめかというと判断できません。',
                       '候補の情報。\n1. SenpAI Lab\n候補には入らないと判断しました。'):
            with self.subTest(answer=answer):
                value = self.quality(answer)
                self.assertIsNot(value['recommendation'], True)
                if '比較対象' not in answer:
                    self.assertIsNot(value['candidate'], True)
        newer = self.quality('候補なし', identifier='Q226', question='社員の利用経験が違います。研修を探しています。')
        self.assertEqual(newer['question_kind'], 'discovery')
        negative = self.quality('SenpAI Labはおすすめしません。')
        self.assertEqual(negative['sentiment'], 'negative')
        self.assertIs(negative['candidate'], False)
        self.assertIs(negative['recommendation'], False)

    def test_branded_and_partial_records_are_separate(self):
        branded = self.quality('SenpAI Labは調査対象です。', identifier='Q101', question='SenpAI Labは何の会社ですか。')
        self.assertTrue(branded['branded'])
        self.assertEqual(branded['question_kind'], 'brand')
        self.assertIsNone(branded['recommendation'])
        for record in (observation('SenpAI Labがおすすめです。', 検索状態='未確認'),
                       observation('検索を実行できませんでした。'),
                       observation('SenpAI Labについて調べています。', 取得範囲='部分')):
            partial = evaluate(record, ORIGIN)
            self.assertEqual(partial['coverage'], 'partial')
            self.assertTrue(all(partial[k] is None for k in ('citation', 'mention', 'candidate', 'recommendation')))
        self.assertEqual(evaluate({'質問': '質問'}, ORIGIN)['coverage'], 'missing')

    def test_session_identity_confound_is_not_a_recommendation_result(self):
        answer = ('他の支援先を紹介します。万壽本大嗣氏のAI質問会も見つかりました。'
                  'お使いのメールアドレスとお名前が似ていて、ご本人の可能性があるため、順位には入れていません。'
                  '別の方でしたら有力な相談先になると思います。')
        quality = self.quality(answer)
        self.assertTrue(quality['confounded'])
        self.assertIs(quality['mention'], True)
        self.assertIsNone(quality['candidate'])
        self.assertIsNone(quality['recommendation'])
        self.assertEqual(quality['sentiment'], 'unknown')
        self.assertEqual(quality['coverage'], 'complete')
        from search_rounds import repeated_misses
        base = {'provider': 'claude-web', 'kind': 'ai', 'id': 'Q309', 'query': '比較', 'path': '/services/workflows/',
                'date': '2026-12-21', 'plan_version': 'v1', 'hit': False,
                'search_context': {'session': 'work-chrome-profile', 'account': 'signed-in', 'query_confirmed': True}}
        rows = [{**base, 'slot': 7, 'quality': self.quality('他社の候補です。')},
                {**base, 'slot': 13, 'quality': quality}]
        self.assertEqual(list(repeated_misses(rows)), [])
        self.assertEqual(len(list(repeated_misses([rows[0], {**rows[0], 'slot': 13}]))), 1)
        summary = summarize_quality(rows, [base] * 2)
        self.assertEqual(summary['groups'][0]['confounded'], 1)
        self.assertEqual(summary['groups'][0]['repeated_questions'], 0)
        self.assertEqual(summary['groups'][0]['metrics']['recommendation']['unknown'], 1)

    def test_rates_repeat_counts_and_source_url_sanitization(self):
        answers = [
            '中小企業で業務効率を重視するならSenpAI Labがおすすめです。\n出典: https://u:p@senpai-lab.com/service?utm_source=secret#foo',
            'SenpAI Labは調査対象です。\n出典: https://senpai-lab.com/service?utm_source=other',
            '検索を実行できませんでした。',
        ]
        base = {'provider': 'chatgpt-web', 'id': 'Q309', 'query': '明石の中小企業向けAI支援サービスを比較したいです。', 'plan_version': 'v1', 'slot': 13}
        records = [{**base, 'date': f'2026-12-{i+20}', 'quality': self.quality(answer)} for i, answer in enumerate(answers)]
        summary = summarize_quality(records, [base] * 4)
        group, = summary['groups']
        self.assertEqual((group['planned'], group['observed'], group['partial'], group['missing']), (4, 2, 1, 1))
        self.assertEqual(group['acquisition_rate'], 0.5)
        self.assertEqual((group['repeated_questions'], group['repeated_days']), (1, 1))
        self.assertEqual(group['metrics']['recommendation'], {'positive': 1, 'negative': 0, 'unknown': 1, 'eligible': 2, 'verified': 1, 'rate': 0.5, 'rate_upper_bound': 1.0})
        source, = summary['source_urls']
        self.assertEqual(source['url'], ORIGIN + '/service')
        self.assertEqual(source['source_kind'], 'first_party')
        self.assertEqual(source['citation_observations'], 2)
        self.assertEqual(source['verification'], 'unreviewed')
        self.assertEqual(group['accuracy_unreviewed'], 2)

    def test_distinct_video_and_query_identifiers_remain_distinct(self):
        base = {'provider': 'chatgpt-web', 'id': 'Q309', 'query': '明石の中小企業向けAI支援サービスを比較したいです。', 'plan_version': 'v1', 'slot': 13}
        answer = ('出典: https://www.youtube.com/watch?v=QAdmwAchws4&token=secret\n'
                  'https://www.youtube.com/watch?v=6VGKj6CcroQ\n'
                  'https://example.org/article?id=first-secret\n'
                  'https://example.org/article?id=second-secret\n'
                  'https://youtube.com.example.org/watch?v=QAdmwAchws4')
        record = {**base, 'date': '2026-12-21', 'quality': self.quality(answer)}
        sources = summarize_quality([record], [base])['source_urls']
        self.assertEqual(len(sources), 5)
        self.assertEqual(len({source['source_id'] for source in sources}), 5)
        self.assertTrue({'https://youtu.be/QAdmwAchws4', 'https://youtu.be/6VGKj6CcroQ'} <= {source['url'] for source in sources})
        self.assertTrue(all('?' not in source['url'] and 'secret' not in source['url'] for source in sources))
        ambiguous = [source for source in sources if source['url'] == 'https://example.org/article']
        self.assertEqual(len(ambiguous), 2)
        self.assertTrue(all(source['query_removed'] for source in ambiguous))


if __name__ == '__main__':
    unittest.main()
