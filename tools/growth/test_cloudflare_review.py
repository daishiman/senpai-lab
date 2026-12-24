from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import cloudflare_review as r
import cloudflare_updates as updates
from monitor_common import JST


NOW = datetime(2026, 12, 24, 13, 30, tzinfo=JST)
CHANGE = {'id': 'a1', 'source_id': 's', 'source_url': 'https://developers.cloudflare.com/x/', 'type': 'rss-new',
          'detected_at': '2026-12-24T07:00:00+09:00', 'title': '更新', 'decision': 'pending', 'official_excerpt': '新機能'}


def entry(verdict='not-applicable', cost='free', reason='使っていない機能'):
    return {'id': 'a1', 'verdict': verdict, 'reason': reason, 'cost': cost, 'cost_evidence': '公式の料金表', 'access_evidence': '変更なし'}


class CloudflareReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.history = Path(tmp.name)
        self.folder = self.history / 'cloudflare-updates/reviews/2026-12-24/13'
        self.target = self.history / 'cloudflare-updates/decisions/a1.json'

    def review(self, codex, claude, changes=(CHANGE,)):
        judge = lambda *args: {'codex': {'changes': codex}, 'claude': {'changes': claude}}
        with patch.object(updates, 'review_context', return_value={'changes': list(changes)}):
            return r.review_changes(self.history, NOW, judge, self.folder)

    def test_both_not_applicable_completes_the_decision(self):
        self.assertEqual(self.review([entry()], [entry()]), {'a1': 'not-applicable'})
        self.assertTrue(updates.decision_complete(json.loads(self.target.read_text())))

    def test_adoption_and_disagreement_remain_incomplete(self):
        for codex, claude, state in ((entry('adopt'), entry('adopt'), 'planned'), (entry('adopt'), entry(), 'disputed'),
                                     (entry('adopt'), entry('adopt', 'paid'), 'disputed'), (entry('unclear'), entry('unclear'), 'disputed'),
                                     (entry(), entry(reason=' '), 'disputed')):
            with self.subTest(state):
                self.target.unlink(missing_ok=True)
                self.assertEqual(self.review([codex], [claude]), {'a1': state})
                self.assertFalse(updates.decision_complete(json.loads(self.target.read_text())))

    def test_missing_judgment_and_existing_decision_are_preserved(self):
        self.assertEqual(self.review([entry()], []), {})
        self.assertFalse(self.target.exists())
        self.assertEqual(self.review([entry()], [entry()], [{**CHANGE, 'decision': 'defer'}]), {})
        self.target.write_text('{"state":"defer"}')
        self.assertEqual(self.review([entry()], [entry()]), {})
        self.assertEqual(self.target.read_text(), '{"state":"defer"}')
        self.target.unlink()
        self.assertEqual(self.review([entry(), entry('adopt')], [entry()]), {})
        self.assertFalse(self.target.exists())
        for unfinished in ('{}', '{"state":"pending"}'):
            self.target.write_text(unfinished)
            self.assertEqual(self.review([entry()], [entry()]), {'a1': 'not-applicable'})

    def test_attempt_is_recorded_before_the_judgment_is_requested(self):
        def failed(*args):
            self.assertEqual(json.loads(updates.attempts_path(self.history).read_text()), {'a1': NOW.isoformat()})
            raise ValueError('片方のAIを利用できません')
        with patch.object(updates, 'review_context', return_value={'changes': [CHANGE]}), self.assertRaisesRegex(ValueError, '片方'):
            r.review_changes(self.history, NOW, failed, self.folder)


if __name__ == '__main__':
    unittest.main()
