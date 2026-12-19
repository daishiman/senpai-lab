import json
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import aio_observations as aio
import improve
from monitor_common import Check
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
        editorial, = aio.editorial_priorities(self.history, self.origin, self.end + timedelta(days=7))
        self.assertEqual(editorial['question_id'], 'Q204')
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

    def test_cost_and_publication_gate_before_any_model(self):
        with patch('aio_observations.public_check') as public, patch('aio_observations.observe') as observe, patch('aio_observations.included_allowance') as allowance:
            self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=True))
            public.assert_not_called()
            public.return_value = (Check('public', '公開', 'pending', '未公開'), False)
            self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
            public.return_value = (Check('public', '公開', 'ok', '確認済み'), True)
            allowance.return_value = (False, 'サブスク上限')
            self.assertTrue(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
            observe.assert_not_called()

    def test_weekly_uses_original_question_set_and_does_not_repeat(self):
        def observe(provider, row, folder, timeout, *, env):
            self.assertEqual(provider, 'codex')
            self.assertEqual(row, self.rows[row['質問ID']])
            self.assertEqual(env, {'PATH': '/fixture'})
            self.write(self.end, row['質問ID'], '参考出典なし')
            return True
        with patch('aio_observations.public_check', return_value=(Check('public', '公開', 'ok', '確認済み'), True)), \
             patch('aio_observations.included_allowance', return_value=(True, '通常利用枠')) as allowed, \
             patch('aio_observations.subscription_env', return_value={'PATH': '/fixture'}), patch('aio_observations.observe', side_effect=observe) as query:
            self.assertTrue(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
            self.assertEqual(query.call_count, 3)
            self.assertEqual(allowed.call_count, 3)
            self.assertTrue(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
            self.assertEqual(query.call_count, 3)
            self.assertEqual(json.loads((self.history / 'aio' / self.end.isoformat() / 'status.json').read_text())['status'], 'ok')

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
