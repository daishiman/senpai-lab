from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import aio_observations as aio
import improve
from knowledge import save
from monitor_common import read_json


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

    def test_broken_question_catalog_is_rejected(self):
        header, first = '質問ID,観点,質問\n', 'Q01,指名,質問1\n'
        with TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / 'tools/aio'
            folder.mkdir(parents=True)
            path = folder / 'senpai-lab-非指名.csv'
            (folder / 'senpai-lab-指名.csv').write_text('\ufeff' + header + first, encoding='utf-8')
            path.write_text(header + 'Q02,非指名,質問2\n', encoding='utf-8')
            self.assertEqual(list(aio.questions(root)), ['Q01', 'Q02'])
            for broken in (first, 'Q1,非指名,質問\n', 'Q02, ,質問\n', 'Q02,非指名, \n', 'Q02,非指名\n'):
                with self.subTest(broken):
                    path.write_text(header + broken, encoding='utf-8')
                    with self.assertRaises(ValueError):
                        aio.questions(root)

    def test_reuse_requires_a_complete_answer_to_the_same_question(self):
        self.write(self.end, 'Q204', '候補が見つかりません')
        path = self.history / 'aio' / self.end.isoformat() / 'codex-Q204.json'
        record, question = read_json(path), self.rows['Q204']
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

    def test_new_unverified_claim_or_price_is_rejected_even_if_aio_suggests_it(self):
        quote = '中小企業の仕事の流れを確認してAIを使った業務の仕組みを設計します。'
        page = improve.Page('<title>AIによる業務の仕組み化｜明石 | senpai-lab</title><main>' + quote + '</main>')
        proposal = {'decision': 'apply', 'title': '明石のAIによる業務の仕組み化',
                    'description': '仕事の流れを確認して中小企業の課題に合わせた設計を行う業務支援です。', 'quote': quote, 'cta': ''}
        for description in ('必ず成果が得られる業務を企業向けに設計して支援する仕組みを提供します。',
                            '相談料100円で中小企業の仕事の流れを確認し設計する支援を提供します。'):
            with self.assertRaises(ValueError):
                improve.validate({**proposal, 'description': description}, page, '/services/workflows/')


if __name__ == '__main__':
    unittest.main()
