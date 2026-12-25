import json
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import aio_observations as aio
import improve
from knowledge import save


class AioObservationTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.history = Path(temporary.name) / 'history'
        self.origin = 'https://senpai-lab.com'
        self.end = date(2026, 12, 13)
        self.rows = aio.questions()

    def write(self, day, identifier, answer, *, searched=True, question=None, origin=None):
        folder = self.history / 'aio' / day.isoformat()
        save(folder / 'status.json', {'origin': origin or self.origin, 'status': 'ok'})
        save(folder / f'codex-{identifier}.json', {**self.rows[identifier], 'AI': 'codex', '質問': question or self.rows[identifier]['質問'],
                                                '回答': answer, '取得状態': '取得成功', '検索状態': '確認済み' if searched else '未確認'})

    def test_questions_have_unique_comparison_routes(self):
        self.assertEqual(set(self.rows), set(aio.QUESTION_ROUTES))
        self.assertEqual(aio.QUESTION_ROUTES['Q105'], '/about/profile/')
        self.assertEqual(aio.QUESTION_ROUTES['Q107'], aio.QUESTION_ROUTES['Q215'])
        self.assertEqual(aio.QUESTION_ROUTES['Q108'], aio.QUESTION_ROUTES['Q214'])
        self.assertEqual(aio.QUESTION_ROUTES['Q210'], '/services/ai-adoption/')
        self.assertEqual(aio.QUESTION_ROUTES['Q211'], '/services/training/')

    def test_comparable_observations_are_required_for_improvement(self):
        previous = self.end - timedelta(days=7)
        self.write(self.end, 'Q204', '候補が見つかりません')
        self.assertEqual(aio.candidates(self.history, self.end, self.origin), [])
        self.write(previous, 'Q204', '候補なし', searched=False)
        self.assertEqual(aio.candidates(self.history, self.end, self.origin), [])
        self.write(previous, 'Q204', '候補なし', question='質問設定が異なる')
        self.assertEqual(aio.candidates(self.history, self.end, self.origin), [])
        self.write(previous, 'Q204', '候補なし', origin='https://other.invalid')
        self.assertEqual(aio.candidates(self.history, self.end, self.origin), [])
        self.write(previous, 'Q204', '該当する会社が見つからなかった')
        result, = aio.candidates(self.history, self.end, self.origin)
        self.assertEqual(result['scope'], 'aio')
        self.assertEqual(result['path'], '/services/workflows/')
        self.assertEqual(len(result['observations']), 2)
        self.assertEqual(aio.editorial_priorities(self.history, self.origin, self.end + timedelta(days=7)), [])
        self.write(previous, 'Q265', '候補なし')
        self.write(self.end, 'Q265', '候補なし')
        editorial, = aio.editorial_priorities(self.history, self.origin, self.end + timedelta(days=7))
        self.assertEqual(editorial['question_id'], 'Q265')
        self.assertNotIn('answer', editorial)
        self.assertEqual(aio.editorial_priorities(self.history, self.origin, self.end + timedelta(days=40)), [])

    def test_official_citation_does_not_count_as_absence_and_branded_accuracy_compares(self):
        previous = self.end - timedelta(days=7)
        answer = '確認済みの出典 https://senpai-lab.com/services/workflows/。'
        for day in (previous, self.end):
            self.write(day, 'Q204', answer)
            self.write(day, 'Q104', answer)
        result, = aio.candidates(self.history, self.end, self.origin)
        self.assertEqual(result['question_id'], 'Q104')
        self.assertTrue(aio.current_evidence(self.history, self.end, self.origin, 'Q104')['target_cited'])
        self.assertIsNone(aio.current_evidence(self.history, self.end, self.origin, 'Q209'))

    def test_editorial_priorities_share_daily_comparison_and_deduplicate_questions(self):
        sample = {'kind': 'ai', 'id': 'Q305', 'path': '/services/workflows/', 'query': '業務の相談',
                  'date': self.end.isoformat(), 'hit': False,
                  'search_context': {'session': 'work-chrome-profile', 'account': 'signed-in', 'query_confirmed': True}}
        a, b = ({**sample, 'provider': 'claude-web', 'slot': hour} for hour in (7, 13))
        c, d = ({**sample, 'provider': 'chatgpt-web', 'slot': hour} for hour in (7, 13))
        with patch('search_rounds.observations', return_value=[a, d]):
            self.assertEqual(aio.editorial_priorities(self.history, self.origin, self.end), [])
        with patch('search_rounds.observations', return_value=[a, b, c, d]):
            result, = aio.editorial_priorities(self.history, self.origin, self.end)
            self.assertEqual(result['question_id'], 'Q305')
        with patch('search_rounds.observations', return_value=[a, b, {**a, 'slot': 19, 'hit': True}]):
            self.assertEqual(aio.editorial_priorities(self.history, self.origin, self.end), [])

    def test_reuse_requires_a_complete_answer_to_the_same_question(self):
        self.write(self.end, 'Q204', '候補が見つかりません')
        path = self.history / 'aio' / self.end.isoformat() / 'codex-Q204.json'
        record, question = aio.load_json(path), self.rows['Q204']
        self.assertTrue(aio.reusable(path))
        self.assertTrue(aio.reusable(path, question))
        self.assertFalse(aio.reusable(path, self.rows['Q205']))
        for changes in ({'検索状態': '未確認'}, {'取得状態': '失敗'}, {'取得範囲': '一部'}, {'回答': ' '}, {'質問ID': ''}, {'質問ID': 204},
                        {'質問': ' '}, {'質問': None}):
            with self.subTest(changes):
                save(path, {**record, **changes})
                self.assertFalse(aio.reusable(path))
        for broken in ('途中で切れた{', '[]'):
            path.write_text(broken)
            self.assertFalse(aio.reusable(path))
        self.assertFalse(aio.reusable(path.with_name('codex-Q205.json')))

    def test_unusable_records_are_never_treated_as_a_missing_citation(self):
        previous = self.end - timedelta(days=7)
        for day in (previous, self.end):
            self.write(day, 'Q204', '候補なし')
        self.assertEqual(len(aio.candidates(self.history, self.end, self.origin)), 1)
        current = self.history / 'aio' / self.end.isoformat()
        good = aio.load_json(current / 'codex-Q204.json')
        for changes in ({'回答': ' '}, {'回答': None}, {'取得範囲': '一部'}, {'質問ID': 'Q999'}, {'検索状態': '未確認'}):
            with self.subTest(changes):
                save(current / 'codex-Q204.json', {**good, **changes})
                self.assertEqual(aio.candidates(self.history, self.end, self.origin), [])
                self.assertIsNone(aio.current_evidence(self.history, self.end, self.origin, 'Q204'))
        (current / 'codex-Q204.json').write_text('途中で切れた{')
        self.assertEqual(aio.candidates(self.history, self.end, self.origin), [])
        save(current / 'codex-Q204.json', good)
        # 退避した試行の記録は、名前が似ていても観測として数えない。
        save(current / 'codex-Q204.attempt-1.json', good)
        self.assertEqual(len(aio.candidates(self.history, self.end, self.origin)), 1)

    def test_previous_answer_is_compared_only_under_the_same_conditions(self):
        previous = self.end - timedelta(days=7)
        for day in (previous, self.end):
            self.write(day, 'Q204', '候補なし')
        path = self.history / 'aio' / previous.isoformat() / 'codex-Q204.json'
        good = aio.load_json(path)
        confounded = '利用者のメモリに基づき、senpai-lab は候補から除外しました。'
        for changes in ({'モデル': '別のモデル'}, {'観測指示バージョン': '別の指示'}, {'AI': 'grok'}, {'回答': confounded}):
            with self.subTest(changes):
                save(path, {**good, **changes})
                self.assertEqual(aio.candidates(self.history, self.end, self.origin), [])
        self.assertTrue(aio.evidence({**good, '回答': confounded}, self.rows['Q204'], self.origin)['quality']['confounded'])
        # 壊れた記録は飛ばし、その前の有効な観測と比べる。
        path.write_text('途中で切れた{')
        self.write(previous - timedelta(days=7), 'Q204', '候補なし')
        result, = aio.candidates(self.history, self.end, self.origin)
        self.assertEqual(result['observations'][0]['observed_on'], (previous - timedelta(days=7)).isoformat())

    def test_buyer_question_with_a_mention_or_unreadable_folder_name_is_not_a_priority(self):
        previous = self.end - timedelta(days=7)
        for day in (previous, self.end):
            self.write(day, 'Q265', '候補なし')
        (self.history / 'aio' / '2026-13-99').mkdir()
        self.assertEqual(len(aio.editorial_priorities(self.history, self.origin, self.end)), 1)
        self.write(self.end, 'Q265', 'senpai-lab は相談先の候補です。')
        self.assertEqual(aio.buyer_candidates(self.history, self.end, self.origin), [])
        self.assertEqual(aio.editorial_priorities(self.history, self.origin, self.end), [])

    def test_new_unverified_claim_or_price_is_rejected_even_if_aio_suggests_it(self):
        quote = '中小企業の仕事の流れを確認してAIを使った業務の仕組みを設計します。'
        page = improve.Page('<title>AIによる業務の仕組み化｜明石 | senpai-lab</title><main>' + quote + '</main>')
        proposal = {'decision': 'apply', 'title': '明石のAIによる業務の仕組み化',
                    'description': '仕事の流れを確認して中小企業の課題に合わせた設計を行う業務支援です。', 'quote': quote, 'cta': ''}
        for description in ('必ず成果が得られる業務を企業向けに設計して支援する仕組みを提供します。',
                            '相談料100円で中小企業の仕事の流れを確認し設計する支援を提供します。'):
            with self.assertRaises(ValueError):
                improve.validate({**proposal, 'description': description}, page, '/services/workflows/', 'aio')


if __name__ == '__main__':
    unittest.main()
