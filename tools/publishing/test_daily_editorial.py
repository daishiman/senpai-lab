import copy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

import daily_editorial as editorial


class DailyEditorialTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.source = self.make_source(
            'youtube:12345678901', 'https://www.youtube.com/watch?v=12345678901', 'youtube',
            '自動化する業務を決める方法', '必要な成果物と完成条件を確認してから、業務の自動化を始めます。')
        self.note = self.make_source(
            'note:/ishida_man/n/n123', 'https://note.com/ishida_man/n/n123', 'note',
            '確認する仕事を決める', '資料の内容を他の担当者も確認できるように、役割を最初に明確にしておきます。')
        self.snapshot = {'observed_at': '2026-12-23T19:00:00+09:00', 'status': 'complete',
                         'media': {'youtube': {'status': 'complete'}, 'note': {'status': 'complete'}},
                         'sources': [self.source, self.note], 'missing': []}
        self.candidates = [{'id': 'automation', 'path': '/services/workflows/', 'paths': ['/articles/workflows/'],
                            'title': '自動化の説明を確認', 'reason': '成果物の説明が不足', 'how': '本文を照合する'}]
        self.pages = {
            '/services/workflows/': {'title': 'AI業務自動化', 'content': '仕事の流れから必要な仕組みを開発します。',
                                    'faq': [{'id': 'scope', 'question': 'どのような仕事を依頼できますか？',
                                             'answer': '繰り返し業務を伺って相談します。'}]},
            '/articles/workflows/': {'title': '業務の仕組みを考える', 'content': ['自動化を考えるときの業務例です。'], 'faq': []},
            '/services/training/': {'title': '法人研修', 'content': '社員の仕事に合う研修です。', 'faq': []},
        }
        self.proposal = {'decision': 'existing_article', 'recommendation_id': 'automation',
                         'path': '/articles/workflows/', 'gap': '自動化を始める前の成果物の確認が不足しています。',
                         'proposal': '業務を自動化する前に、作成する成果物と完成とみなす条件を確認する手順を説明します。',
                         'heading': '完成条件を最初に確認する', 'question': '', 'faq_id': '',
                         'faq_reason': '記事内の具体的な手順に追記する方が読み手の理解を助けるため。',
                         'reason': '公開動画で説明された具体的な進め方を補足できるため。',
                         'evidence': [{'key': self.source['key'], 'quote': '必要な成果物と完成条件を確認してから、業務の自動化を始めます。'}]}
        self.review = {'passed': True, 'reason': '記事と本人の原典を照合した。',
                       'checks': dict.fromkeys(editorial.CHECKS, True)}

    @staticmethod
    def make_source(key, url, medium, title, text):
        return {'key': key, 'url': url, 'medium': medium, 'title': title, 'text': text,
                'textHash': sha256(text.encode()).hexdigest(), 'status': 'confirmed',
                'publishedAt': '2026-12-23T08:00:00+09:00'}

    @staticmethod
    def skip():
        return {'decision': 'skip', 'reason': '公開済みの記事に回答が揃っているため見送る。',
                **dict.fromkeys(('recommendation_id', 'path', 'gap', 'proposal', 'heading',
                                 'question', 'faq_id', 'faq_reason'), ''), 'evidence': []}

    def run_review(self, folder=None, snapshot=None, **kwargs):
        return editorial.review_day(folder or self.folder, self.snapshot if snapshot is None else snapshot,
                                    kwargs.pop('candidates', self.candidates), kwargs.pop('pages', self.pages),
                                    **kwargs)

    def generator(self, proposal=None, review=None):
        return Mock(side_effect=[self.proposal if proposal is None else proposal,
                                 self.review if review is None else review])

    def test_generator_failure_reason_is_actionable_and_sanitized(self):
        for index, (exception, expected) in enumerate(((TimeoutError('private'), '時間'),
                (OSError('private'), '実行'), (ValueError('private'), '検証'))):
            result = self.run_review(self.folder / str(index), generator=Mock(side_effect=exception))
            self.assertEqual(result['status'], 'failed')
            self.assertIn(expected, result['detail'])
            self.assertNotIn('private', result['detail'])

    def test_ready_is_reviewed_and_bound_to_same_day(self):
        model = self.generator()
        result = self.run_review(generator=model, business={'地域': '明石・兵庫'})
        self.assertEqual(result['status'], 'ready')
        self.assertEqual(result['candidate_path'], '/services/workflows/')
        self.assertEqual(result['evidence'][0]['textHash'], self.source['textHash'])
        self.assertEqual(result['reviewed_sources'], [{'key': self.source['key'], 'textHash': self.source['textHash']}])
        self.assertEqual(model.call_count, 2)
        draft, review = model.call_args_list
        self.assertEqual((draft.args[0].name, review.args[0].name), ('proposal', 'review'))
        self.assertNotEqual(draft.args[0], review.args[0])
        context = json.loads(draft.args[1].splitlines()[-1])
        self.assertEqual(context['business'], {'地域': '明石・兵庫'})
        self.assertEqual(context['pages']['/services/workflows/']['faq'][0]['id'], 'scope')
        self.assertEqual(json.loads((self.folder / 'status.json').read_text()), result)
        self.assertEqual(self.run_review(generator=model), result)
        self.assertEqual(model.call_count, 2)

    def test_distinct_quotes_from_same_source_are_reviewed_and_version_consumed_once(self):
        quotes = [
            '必要な成果物と完成条件を確認してから、業務の自動化を始めます。',
            '仕事の手順と担当者の役割は、仕組みを作る前に揃えておきます。',
            '仕上がった成果物を担当者が確認し、必要な修正を行います。',
        ]
        text = '\n'.join(quotes)
        source = {**self.source, 'text': text, 'textHash': sha256(text.encode()).hexdigest()}
        proposal = {**self.proposal, 'evidence': [{'key': source['key'], 'quote': quote} for quote in quotes]}
        model = self.generator(proposal)
        result = self.run_review(snapshot={**self.snapshot, 'sources': [source, self.note]}, generator=model)
        self.assertEqual(result['status'], 'ready')
        self.assertEqual([row['quote'] for row in result['evidence']], quotes)
        self.assertEqual(result['reviewed_sources'], [{'key': source['key'], 'textHash': source['textHash']}])
        self.assertEqual(model.call_count, 2)
        review_context = json.loads(model.call_args_list[1].args[1].splitlines()[-1])
        self.assertEqual(review_context['evidence'], result['evidence'])

    def test_repeated_quote_or_inexact_second_quote_still_rejected(self):
        proof = self.proposal['evidence'][0]
        for idx, quote in enumerate((
                proof['quote'], proof['quote'][:12] + '\n' + proof['quote'][12:],
                '原典に存在しない説明から結果を断定する内容です。')):
            proposal = {**self.proposal, 'evidence': [proof, {**proof, 'quote': quote}]}
            model = self.generator(proposal)
            result = self.run_review(self.folder / str(idx), generator=model)
            self.assertEqual(result['status'], 'rejected')
            self.assertEqual(model.call_count, 1)
            self.assertEqual(result['reviewed_sources'], [])
            self.assertIn('重複' if idx < 2 else '正確な抜粋', result['detail'])

    def test_next_day_unselected_source_and_new_version_are_available(self):
        first = self.run_review(generator=self.generator())
        model = self.generator(self.skip())
        second = self.run_review(self.folder / 'next', generator=model, previous=[first])
        self.assertEqual(second['status'], 'skipped')
        context = json.loads(model.call_args_list[0].args[1].splitlines()[-1])
        self.assertEqual([row['key'] for row in context['sources']], [self.note['key']])
        self.assertEqual(len(second['reviewed_sources']), 2)
        never = Mock()
        third = self.run_review(self.folder / 'third', generator=never, previous=[second])
        self.assertEqual(third['status'], 'skipped')
        self.assertEqual(third['eligible_count'], 0)
        never.assert_not_called()
        # 同じ公開URLでも本文が実質更新されれば、新しい版を原典として照合できる。
        changed = {**self.source, 'text': self.source['text'] + '改めて担当者と手順を確認します。'}
        changed['textHash'] = sha256(changed['text'].encode()).hexdigest()
        model = self.generator(self.skip())
        fourth = self.run_review(self.folder / 'fourth', {**self.snapshot, 'sources': [changed, self.note]},
                                 generator=model, previous=[second])
        self.assertEqual(fourth['status'], 'skipped')
        self.assertEqual(fourth['eligible_count'], 1)
        self.assertEqual(model.call_count, 2)

    def test_new_day_changed_page_allows_rechecking_previously_skipped_sources(self):
        first = self.run_review(generator=self.generator(self.skip()))
        pages = copy.deepcopy(self.pages)
        pages['/articles/workflows/']['content'].append('用語の説明を変更しました。')
        model = self.generator()
        later = self.run_review(self.folder / 'next', pages=pages, generator=model, previous=[first])
        self.assertEqual(later['status'], 'ready')
        self.assertEqual(later['eligible_count'], 2)

    def test_confirmed_history_is_preserved_through_an_unavailable_model(self):
        first = self.run_review(generator=self.generator(self.skip()))
        changed = {**self.source, 'text': self.source['text'] + '次の仕事を確認します。'}
        changed['textHash'] = sha256(changed['text'].encode()).hexdigest()
        snapshot = {**self.snapshot, 'sources': [changed, self.note]}
        pending = self.run_review(snapshot=snapshot)
        self.assertEqual(pending['status'], 'pending')
        self.assertEqual(pending['eligible_count'], 1)
        model = self.generator(self.skip())
        result = self.run_review(snapshot=snapshot, generator=model)
        self.assertEqual(result['status'], 'skipped')
        self.assertEqual(result['eligible_count'], 1)
        self.assertEqual(len(result['reviewed_sources']), len(first['reviewed_sources']) + 1)

    def test_partial_acquisition_and_absent_generator_are_visible(self):
        partial = {**self.snapshot, 'status': 'partial', 'sources': [self.source],
                   'missing': [{'medium': 'note', 'reason': '本文未取得'}]}
        pending = self.run_review(snapshot=partial)
        self.assertEqual(pending['status'], 'pending')
        self.assertEqual(pending['missing'], partial['missing'])
        self.assertEqual(pending['eligible_count'], 1)
        ready = self.run_review(snapshot=partial, generator=self.generator())
        self.assertEqual(ready['status'], 'ready')
        self.assertEqual(ready['source_status'], 'partial')
        self.assertEqual(ready['missing'], partial['missing'])
        model = Mock()
        later = self.run_review(self.folder / 'next', snapshot=partial, generator=model, previous=[ready])
        self.assertEqual(later['status'], 'pending')
        self.assertEqual(later['eligible_count'], 0)
        model.assert_not_called()
        blocked = self.run_review(self.folder / 'no-model', snapshot=partial, pages={})
        self.assertEqual(blocked['status'], 'pending')
        self.assertIn('通常利用枠', blocked['detail'])

    def test_unavailable_or_invalid_sources_and_no_daily_candidate_do_not_generate(self):
        model = Mock()
        unavailable = self.run_review(self.folder / 'unavailable', {
            **self.snapshot, 'status': 'unavailable', 'sources': []}, generator=model)
        self.assertEqual(unavailable['status'], 'pending')
        for idx, invalid in enumerate((
            {**self.source, 'textHash': 'wrong'},
            {**self.source, 'publishedAt': '2026-12-24T08:00:00+09:00'},
            {**self.source, 'publishedAt': '2026-12-23T08:00:00'},
            {**self.source, 'title': '年商1億円を目指す'},
            {**self.source, 'url': 'https://unknown.example/watch?v=12345678901'},
            {**self.source, 'status': 'unconfirmed'},
        )):
            with self.subTest(index=idx):
                result = self.run_review(self.folder / f'invalid{idx}', {
                    **self.snapshot, 'sources': [invalid]}, generator=model)
                self.assertEqual(result['status'], 'pending')
                self.assertEqual(len(result['invalid_sources']), 1)
        self.assertEqual(self.run_review(self.folder / 'empty', {**self.snapshot, 'sources': []},
                                         generator=model)['status'], 'skipped')
        self.assertEqual(self.run_review(self.folder / 'none', candidates=[], generator=model)['status'], 'pending')
        model.assert_not_called()

    def test_conflicting_versions_and_missing_page_are_not_used(self):
        other = {**self.source, 'title': '同じURLの異なる取得題名'}
        model = Mock()
        result = self.run_review(snapshot={**self.snapshot, 'sources': [self.source, other]}, generator=model)
        self.assertEqual(result['status'], 'pending')
        self.assertEqual(result['source_count'], 0)
        result = self.run_review(candidates=[{'id': 'automation', 'paths': ['/missing/']}], generator=model)
        self.assertEqual(result['status'], 'pending')
        model.assert_not_called()

    def test_rejects_unknown_id_wrong_page_and_unverified_quote(self):
        cases = (
            {'recommendation_id': 'unknown'},
            {'path': '/missing/'},
            {'path': '/services/training/'},
            {'path': '/services/workflows/'},
            {'evidence': [{'key': 'youtube:00000000000', 'quote': self.proposal['evidence'][0]['quote']}]},
            {'evidence': [{'key': self.source['key'], 'quote': '原文には存在しない架空の成果です。'}]},
            {'evidence': [{'key': self.source['key'], 'quote': '必要な'}]},
            {'proposal': '年商1億円を目指し、実際に事業を成長させる具体的な方法を紹介します。'},
        )
        for idx, amendment in enumerate(cases):
            model = self.generator({**self.proposal, **amendment})
            with self.subTest(amendment=amendment):
                result = self.run_review(self.folder / str(idx), generator=model)
                self.assertEqual(result['status'], 'rejected')
                self.assertEqual(model.call_count, 1)

    def test_pathless_recommendation_uses_only_eligible_related_pages(self):
        candidates = [{**self.candidates[0], 'path': None, 'paths': ['/articles/workflows/']}]
        result = self.run_review(candidates=candidates, generator=self.generator())
        self.assertEqual(result['candidate_path'], '/articles/workflows/')
        self.assertEqual(result['status'], 'ready')

    def test_faq_duplicate_or_existing_faq_id_mismatch_is_rejected(self):
        question = self.pages['/services/workflows/']['faq'][0]['question']
        faq = {**self.proposal, 'path': '/services/workflows/', 'heading': '',
               'decision': 'new_faq', 'question': question.replace('？', '?')}
        for idx, proposal in enumerate((faq, {**faq, 'decision': 'existing_faq', 'faq_id': 'wrong', 'question': question})):
            model = self.generator(proposal)
            result = self.run_review(self.folder / str(idx), generator=model)
            self.assertEqual(result['status'], 'rejected')
            self.assertEqual(model.call_count, 1)
        existing = {**faq, 'decision': 'existing_faq', 'faq_id': 'scope', 'question': question}
        self.assertEqual(self.run_review(self.folder / 'existing', generator=self.generator(existing))['status'], 'ready')

    def test_new_faq_requires_reason_and_different_question(self):
        faq = {**self.proposal, 'path': '/services/workflows/', 'heading': '', 'decision': 'new_faq',
               'question': '自動化の前にどのような条件を揃えますか？', 'faq_reason': '相談前に短く確認したい具体的な疑問。'}
        result = self.run_review(generator=self.generator(faq))
        self.assertEqual(result['status'], 'ready')
        self.assertEqual(self.run_review(self.folder / 'no_reason',
                                        generator=self.generator({**faq, 'faq_reason': ''}))['status'], 'rejected')

    def test_duplicate_explanation_and_new_article_title_are_rejected(self):
        pages = copy.deepcopy(self.pages)
        pages['/articles/workflows/']['content'].append(self.proposal['proposal'])
        self.assertEqual(self.run_review(pages=pages, generator=self.generator())['status'], 'rejected')
        duplicate = {**self.proposal, 'decision': 'new_article', 'heading': self.pages['/articles/workflows/']['title']}
        self.assertEqual(self.run_review(self.folder / 'article', generator=self.generator(duplicate))['status'], 'rejected')

    def test_independent_review_is_required_even_for_skip(self):
        failed = {**self.review, 'checks': {**self.review['checks'], 'novelty': False}}
        for idx, proposal in enumerate((self.proposal, self.skip())):
            model = self.generator(proposal, failed)
            result = self.run_review(self.folder / str(idx), generator=model)
            self.assertEqual(result['status'], 'rejected')
            self.assertEqual(result['reviewed_sources'], [])
            self.assertEqual(model.call_count, 2)

    def test_failed_generation_preserves_attempt_and_can_explicitly_retry(self):
        failed = self.run_review(generator=Mock(side_effect=ValueError('利用枠未確認')))
        self.assertEqual(failed['status'], 'failed')
        model = self.generator()
        self.assertEqual(self.run_review(generator=model), failed)
        model.assert_not_called()
        ready = self.run_review(generator=model, retry=True)
        self.assertEqual(ready['status'], 'ready')
        self.assertEqual(ready['attempt'], 2)
        self.assertEqual(json.loads((self.folder / 'attempts/1/status.json').read_text())['status'], 'failed')

    def test_prior_ready_duplicate_faq_is_rejected_with_new_source(self):
        first = self.run_review(generator=self.generator())
        duplicate = {**self.proposal, 'evidence': [{'key': self.note['key'], 'quote': self.note['text']}]}
        result = self.run_review(self.folder / 'next', previous=[first], generator=self.generator(duplicate))
        self.assertEqual(result['status'], 'rejected')
        self.assertIn('過去の検収済み編集候補', result['detail'])

    def test_description_candidate_only_uses_service_page(self):
        proposal = {**self.proposal, 'decision': 'service_explanation', 'heading': ''}
        rejected = self.run_review(generator=self.generator(proposal))
        self.assertEqual(rejected['status'], 'rejected')
        result = self.run_review(self.folder / 'correct', generator=self.generator({
            **proposal, 'path': '/services/workflows/'}))
        self.assertEqual(result['status'], 'ready')
        extra_faq = self.run_review(self.folder / 'extra_faq', generator=self.generator({
            **proposal, 'path': '/services/workflows/', 'question': 'この説明はFAQに追加しますか？'}))
        self.assertEqual(extra_faq['status'], 'rejected')

    def test_invalid_inputs_and_skip_payload_never_generate_a_candidate(self):
        model = Mock()
        bad_candidates = ([{**self.candidates[0], 'paths': 'not a list'}],
                          [self.candidates[0], {**self.candidates[0], 'title': '異なる施策名'}],
                          [{**self.candidates[0], 'reason': []}],
                          None)
        for idx, candidates in enumerate(bad_candidates):
            result = self.run_review(self.folder / str(idx), candidates=candidates, generator=model)
            self.assertEqual(result['status'], 'pending')
        pages = copy.deepcopy(self.pages)
        pages['/services/workflows/']['faq'] = [{'question': '回答がない'}]
        self.assertEqual(self.run_review(self.folder / 'invalid_faq', pages=pages, generator=model)['status'], 'pending')
        model.assert_not_called()
        malformed = self.run_review(self.folder / 'bad_skip', generator=self.generator({
            **self.skip(), 'path': '/services/workflows/'}))
        self.assertEqual(malformed['status'], 'rejected')

    def test_independent_review_failure_records_no_consumption(self):
        generator = Mock(side_effect=[self.proposal, ValueError('独立検収の利用枠が未確認')])
        result = self.run_review(generator=generator)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['reviewed_sources'], [])
        self.assertEqual(generator.call_count, 2)


    def test_existing_faq_is_published_automatically_and_new_faq_waits_for_the_owner(self):
        existing = {**self.proposal, 'path': '/services/workflows/', 'heading': '', 'decision': 'existing_faq', 'faq_id': 'scope',
                    'question': self.pages['/services/workflows/']['faq'][0]['question']}
        new = {**existing, 'decision': 'new_faq', 'faq_id': '', 'question': '自動化の前にどのような条件を揃えますか？', 'faq_reason': '相談前に短く確認したい具体的な疑問。'}
        details = [self.run_review(self.folder / name, generator=self.generator(proposal))['detail'] for name, proposal in (('existing', existing), ('new', new))]
        self.assertIn('自動で公開', details[0])
        self.assertIn('本人の確認が必要です', details[1])

    def test_published_supplement_closes_only_the_reviewed_candidate(self):
        import open_items
        history, verified = self.folder / 'history', '2026-12-24T07:40:00+09:00'
        path = history / 'search-cycle/2026-12-23/editorial/status.json'
        path.parent.mkdir(parents=True)
        ready = {'status': 'ready', 'input_version': 'v', 'observed_at': '2026-12-23T19:00:00+09:00', 'detail': '検収済み'}
        path.write_text(json.dumps(ready))
        baseline = {'editorial_observed_on': '2026-12-23', 'input_version': 'v', 'question': 'どんな仕事？', 'faq_id': 'scope'}
        item = {'path': '/services/workflows/', 'after': {'faq': {'scope': '補足します。'}}, 'baseline': baseline}
        now = editorial.datetime.fromisoformat(verified)
        self.assertIn('editorial:2026-12-23', open_items._editorials(history, now))
        for other in ({**item, 'baseline': None}, {**item, 'baseline': {**baseline, 'input_version': 'old'}}, {**item, 'baseline': {**baseline, 'editorial_observed_on': '2026-12-22'}}):
            editorial.complete_supplement(history, other, 'https://senpai-lab.com', verified)
            self.assertEqual(json.loads(path.read_text()), ready)
        # 根拠にした原典が記録になければ、本番に載っていても閉じない。
        for evidence in ([], [{'title': '題名'}]):
            path.write_text(json.dumps({**ready, 'evidence': evidence}))
            self.assertFalse(editorial.complete_supplement(history, item, 'https://senpai-lab.com', verified))
            self.assertIn('editorial:2026-12-23', open_items._editorials(history, now))
        path.write_text(json.dumps({**ready, 'evidence': [{'title': '題名', 'url': 'https://note.com/a/n/b'}]}))
        for _ in range(2):
            self.assertTrue(editorial.complete_supplement(history, item, 'https://senpai-lab.com', verified))
            saved = json.loads(path.read_text())
            self.assertEqual((saved['status'], saved['published_text'], saved['verified_at']), ('published', '補足します。', verified))
        self.assertEqual(open_items._editorials(history, now), {})
        action, = (history / 'operations').glob('*.json')
        self.assertEqual(json.loads(action.read_text())['editorial_status'], 'published')
        self.assertIn('回答と構造化データに、検収した補足が載ったことを照合（根拠の原典: https://note.com/a/n/b）', saved['detail'])


if __name__ == '__main__':
    unittest.main()
