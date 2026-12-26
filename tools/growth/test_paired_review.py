from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import paired_review
from monitor_common import store_json


TEXT = '中小企業向けの業務支援を提供しています。月額5万円から利用できます。'


class PairedReviewTest(unittest.TestCase):
    def test_answers_must_fill_every_defined_field(self):
        schema = paired_review.object_schema({'n': {'type': 'integer'}, 'reason': paired_review.STRING})
        self.assertEqual((schema['required'], schema['additionalProperties']), (['n', 'reason'], False))

    def test_contradicting_duplicates_are_not_used(self):
        rows = [{'n': 0, 'x': 1}, {'n': 0, 'x': 1}, {'n': 1, 'x': 1}, {'n': 1, 'x': 2}]
        self.assertEqual(paired_review.answers_by(rows, 'n'), {0: {'n': 0, 'x': 1}})

    def test_a_quote_must_exist_in_the_text_and_be_long_enough(self):
        self.assertTrue(paired_review.quoted('月額５万円 から利用', TEXT))
        self.assertFalse(paired_review.quoted('月額6万円から利用', TEXT))
        self.assertFalse(paired_review.quoted('月額5万円', TEXT))

    def test_own_text_reads_both_saved_forms(self):
        self.assertEqual(paired_review.own_text({'content': '本文'}), '本文')
        self.assertEqual(paired_review.own_text({'content': ['見出し', '本文']}), '見出し\n本文')

    def test_recent_agreed_gaps_are_returned_only_for_the_same_page(self):
        with TemporaryDirectory() as directory:
            history = Path(directory)
            folder = history / 'competitor-reviews'
            rows = [{'path': '/services/', 'missing': str(number)} for number in range(8)]
            store_json(folder / '2026-12-24/13/result.json', {'adoptions': [*rows, {'path': '/', 'missing': '別のページ'}]})
            (folder / '2026-12-25/07').mkdir(parents=True)
            (folder / '2026-12-25/07/result.json').write_text('途中で切れた{')
            found = paired_review.adoptions_for(history, '/services/', date(2026, 12, 25))
            self.assertEqual((len(found), found[0]), (6, {**rows[0], 'observed_on': '2026-12-24'}))
            self.assertEqual(paired_review.adoptions_for(history, '/faq/', date(2026, 12, 25)), [])
            # 古い指摘は、公開ページが変わっている可能性があるため使わない。
            self.assertEqual(paired_review.adoptions_for(history, '/services/', date(2027, 1, 20)), [])


if __name__ == '__main__':
    unittest.main()
