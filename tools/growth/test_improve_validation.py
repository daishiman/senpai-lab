import unittest

import improve

PATH = '/services/workflows/'
QUOTE = 'AIによる業務の仕組み化では仕事の流れを聞いて進めます。'
TITLE = 'AIによる業務の仕組み化｜明石'
DESCRIPTION = '仕事の流れを聞き取り、課題に合わせてAIを使った業務の仕組みを整備する支援です。'


def page(description='概要', body=QUOTE):
    return improve.Page(f'<title>{TITLE} | senpai-lab</title><meta name="description" content="{description}"><main>{body}</main>')


class ImproveValidationTests(unittest.TestCase):
    def setUp(self):
        self.proposal = {'decision': 'apply', 'title': TITLE, 'description': DESCRIPTION, 'quote': QUOTE, 'cta': ''}

    def test_only_the_description_changes_and_the_published_title_is_kept(self):
        self.assertEqual(improve.validate(self.proposal, page(), PATH), {'description': DESCRIPTION})
        with self.assertRaisesRegex(ValueError, '公開済みタイトル'):
            improve.validate(dict(self.proposal, title='調査して変更したAIのタイトル'), page(), PATH)

    def test_intro_only_preserves_title_and_description(self):
        proposal = dict(self.proposal, intro='既存の仕事の流れに合う追加説明')
        self.assertEqual(improve.validate(proposal, page(DESCRIPTION), PATH), {})

    def test_quote_must_exist_on_the_page(self):
        with self.assertRaisesRegex(ValueError, 'ページの根拠'):
            improve.validate(self.proposal, page(body='異なる本文を紹介するページです。'), PATH)

    def test_page_matches_override_detects_a_stale_public_page(self):
        self.assertTrue(improve.page_matches_override(page(), {}))
        self.assertTrue(improve.page_matches_override(page(DESCRIPTION), {'title': TITLE, 'description': DESCRIPTION}))
        for override in ({'title': '現在の承認済みタイトル'}, {'description': DESCRIPTION},
                         {'intro': '公開されていない冒頭の説明'}, {'cta': '無料相談を申し込む'}):
            with self.subTest(override=override):
                self.assertFalse(improve.page_matches_override(page(), override))

    def test_home_search_allows_meta_only_with_primary_terms(self):
        home = improve.Page('<title>明石・兵庫のAI業務効率化支援 | SenpAI Lab</title><meta name="description" content="企業の日々の仕事を改善する支援を行います。"><main>明石・兵庫の企業のAI業務効率化を支援し、日々の仕事の手順を整理します。</main>')
        proposal = dict(self.proposal, title='明石・兵庫のAI業務効率化支援',
                        description='明石と兵庫の企業の業務効率化を支援し、日々の仕事の手順を整理して改善を進めます。',
                        quote='明石・兵庫の企業のAI業務効率化を支援')
        self.assertEqual(set(improve.validate(proposal, home, '/', 'overall')), {'description'})
        with self.assertRaises(ValueError):
            improve.validate(dict(proposal, intro='冒頭の説明'), home, '/', 'overall')
        with self.assertRaises(ValueError):
            improve.validate(dict(proposal, title='明石・兵庫の企業に向けたAI研修'), home, '/', 'overall')


if __name__ == '__main__':
    unittest.main()
