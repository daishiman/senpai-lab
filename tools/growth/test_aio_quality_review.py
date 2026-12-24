import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from aio_quality import evaluate, summarize_quality
from aio_quality_review import apply_recorded_review, main, save_review, validate_review, review_directory


ORIGIN = 'https://senpai-lab.com'
URL = ORIGIN + '/services/'
RAW = {'AI': 'chatgpt-web', '質問ID': 'Q309', '質問': '中小企業がAI支援先を比較したいです。',
       '取得開始': '2026-12-21T13:00:00+09:00', '取得終了': '2026-12-21T13:01:00+09:00',
       '取得状態': '取得成功', '検索状態': '確認済み',
       '回答': f'SenpAI Labが候補です。\n出典: {URL}'}


def finding(status):
    return {'status': status, 'scope': '対象サービスの公開情報と比較の条件を点検', 'evidence': '非公開の照合メモ'}


class QualityReviewTest(unittest.TestCase):
    def test_unconfirmed_source_is_neither_match_nor_mismatch(self):
        save_review(self.history, self.quality, {'sources': [{'url': URL, **finding('unconfirmed')}]})
        source = next(row for row in apply_recorded_review(self.history, self.quality)['source_urls'] if row['url'] == URL)
        self.assertEqual(source['verification'], 'unconfirmed')

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.history = Path(tmp.name)
        self.quality = evaluate(RAW, ORIGIN)

    def test_reviews_are_append_only_and_apply_to_unchanged_observation(self):
        source = {**finding('verified'), 'url': URL}
        first = save_review(self.history, self.quality, {'accuracy': finding('correct'), 'sources': [source]})
        second = save_review(self.history, self.quality, {'accuracy': finding('incorrect'), 'comparison_review': finding('misaligned')})
        self.assertNotEqual(first, second)
        self.assertTrue(first.is_file() and second.is_file())
        reviewed = apply_recorded_review(self.history, self.quality)
        self.assertEqual((reviewed['accuracy'], reviewed['comparison_review']), ('incorrect', 'misaligned'))
        self.assertEqual(reviewed['source_urls'][0]['verification'], 'verified')
        self.assertNotIn('非公開の照合メモ', json.dumps(reviewed, ensure_ascii=False))
        changed = evaluate({**RAW, '回答': RAW['回答'] + ' 変更された事実。'}, ORIGIN)
        self.assertEqual(apply_recorded_review(self.history, changed)['accuracy'], 'unreviewed')
        base = {'provider': RAW['AI'], 'id': RAW['質問ID'], 'query': RAW['質問'], 'date': '2026-12-21', 'slot': 13}
        aggregate = summarize_quality([{**base, 'quality': reviewed}], [base])
        self.assertEqual(aggregate['groups'][0]['accuracy_incorrect'], 1)
        self.assertEqual(aggregate['groups'][0]['comparison_misaligned'], 1)
        self.assertEqual(aggregate['source_urls'][0]['verified_observations'], 1)

    def test_rejects_unsupported_findings(self):
        for payload in (None, {}, {'extra': True}, {'accuracy': {'status': 'correct'}},
                        {'accuracy': finding('unknown')}, {'sources': {}}, {'sources': [{'url': URL}]},
                        {'sources': [{**finding('verified'), 'url': 'https://other.org'}]},
                        {'sources': [{**finding('verified'), 'url': URL}] * 2}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                validate_review(self.quality, payload)
        partial = evaluate({**RAW, '検索状態': '未確認'}, ORIGIN)
        with self.assertRaises(ValueError):
            validate_review(partial, {'accuracy': finding('incorrect')})
        absent = evaluate({**RAW, '回答': '別会社です。'}, ORIGIN)
        with self.assertRaises(ValueError):
            validate_review(absent, {'accuracy': finding('correct')})

    def test_corrupt_unrelated_and_unsupported_review_records_are_ignored(self):
        folder = review_directory(self.history, self.quality)
        folder.mkdir(parents=True)
        (folder / 'broken.json').write_text('{broken')
        (folder / 'wrong.json').write_text(json.dumps({'schema_version': 1, 'observation_id': 'wrong', 'reviewed_at': '2026-12-21'}))
        (folder / 'missing.json').write_text(json.dumps({'schema_version': 1, 'observation_id': self.quality['observation_id']}))
        (folder / 'bad.json').write_text(json.dumps({'schema_version': 1, 'observation_id': self.quality['observation_id'], 'reviewed_at': '2026-12-21', 'review': {}}))
        self.assertEqual(apply_recorded_review(self.history, self.quality)['accuracy'], 'unreviewed')

    def test_cli_resolves_same_site_record_and_preserves_it(self):
        folder = self.history / 'aio/intraday/2026-12-21/13'
        folder.mkdir(parents=True)
        raw = folder / 'chatgpt-web-Q309.json'
        raw.write_text(json.dumps(RAW, ensure_ascii=False))
        payload = self.history / 'review.json'
        payload.write_text(json.dumps({'accuracy': finding('incorrect')}))
        status = folder / 'status.json'
        status.write_text(json.dumps({'origin': ORIGIN}))
        before = raw.read_bytes()
        args = ['--history', str(self.history), '--observation', str(raw), '--review', str(payload)]
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(args), 0)
        self.assertTrue(Path(output.getvalue().strip()).is_file())
        self.assertEqual(raw.read_bytes(), before)
        status.write_text(json.dumps({'origin': 'not-an-origin'}))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(args)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(['--history', str(self.history), '--observation', str(payload), '--review', str(payload)])


if __name__ == '__main__':
    unittest.main()
