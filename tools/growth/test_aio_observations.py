import csv
import json
from shutil import copyfile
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
        for day in (self.end - timedelta(days=7), self.end):
            save(self.history / 'search-visibility' / f'{day.isoformat()}.json', {'origin': self.origin, 'checks': [{'url': f'{self.origin}/services/workflows/', 'verdict': 'PASS', 'google_canonical': f'{self.origin}/services/workflows/'}]})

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


    def test_fixed_search_catalog_has_unique_ids_and_existing_pages(self):
        catalog = aio.search_catalog()
        self.assertEqual(catalog['S008']['照合先'], '/services/ai-adoption/')
        self.assertEqual(catalog['S027']['検索語'], '兵庫 ai')
        self.assertEqual(len(catalog), 38)
        self.assertEqual(catalog['S029']['照合先'], '/services/workflows/')
        self.assertEqual(catalog['S032']['対応AI質問ID'], 'Q217')
        self.assertEqual(catalog['S009']['対応AI質問ID'], 'Q204')
        self.assertEqual(aio.QUESTION_ROUTES['Q218'], '/services/workflows/')
        self.assertEqual(catalog['S034']['照合先'], aio.QUESTION_ROUTES['Q219'])
        self.assertEqual(catalog['S036']['対応AI質問ID'], 'Q220')
        self.assertEqual(catalog['S036']['照合先'], aio.QUESTION_ROUTES['Q220'])
        self.assertEqual(set(aio.questions()), set(aio.QUESTION_ROUTES))

    def test_search_catalog_rejects_duplicate_or_unmapped_entries(self):
        root = self.history.parent / 'fixture'
        folder = root / 'tools/aio'
        folder.mkdir(parents=True)
        for filename in ('senpai-lab-指名.csv', 'senpai-lab-非指名.csv', 'senpai-lab-検索語.csv'):
            copyfile(aio.ROOT / 'tools/aio' / filename, folder / filename)
        path = folder / 'senpai-lab-検索語.csv'
        with path.open(newline='') as source:
            rows = list(csv.DictReader(source))
        for update in ({'検索ID': 'S008'}, {'検索ID': 'invalid'}, {'検索語': ''}, {'対応AI質問ID': 'Q999'}, {'照合先': '/unknown/'}):
            with self.subTest(update=update):
                records = [{**rows[0], **update}, *rows[1:]]
                with path.open('w', newline='') as output:
                    writer = csv.DictWriter(output, fieldnames=list(rows[0]))
                    writer.writeheader()
                    writer.writerows(records)
                with self.assertRaises(ValueError):
                    aio.search_catalog(root)
        identified = folder / 'senpai-lab-指名.csv'
        identified.write_text('質問ID,観点,質問\nQ999,試験,未対応の質問\n', encoding='utf-8')
        with self.assertRaises(ValueError):
            aio.questions(root)

    def test_unindexed_page_has_no_automatic_improvement_candidate(self):
        previous = self.end - timedelta(days=7)
        self.write(previous, 'Q204', '引用なし')
        self.write(self.end, 'Q204', '引用なし')
        save(self.history / 'search-visibility' / f'{self.end.isoformat()}.json', {'origin': self.origin, 'checks': [{'url': f'{self.origin}/services/workflows/', 'verdict': 'NEUTRAL'}]})
        self.assertEqual(aio.candidates(self.history,self.end,self.origin), [])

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
            self.assertEqual([call.args[1]['質問ID'] for call in query.call_args_list], ['Q217', 'Q210', 'Q211'])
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
