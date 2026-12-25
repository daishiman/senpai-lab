from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import article_queue
import owner_interview
from monitor_common import write_json

SOURCES = {'note:/a/n/b': {'title': '題名', 'url': 'https://note.com/a/n/b', 'evidence_version': 'v'}}


class ArticleQueueTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.history, self.private = Path(temp.name) / 'history', Path(temp.name) / 'private'

    def approve(self, end, *, draft=True, version='v', **changes):
        record = owner_interview.request(self.history, 'weekly-article', end, '読みもの', {
            'services': ['ai-adoption'], 'article_targets': {}, 'sources': SOURCES, 'business_version': version})
        content = {'decision': 'publish', 'service': 'ai-adoption', 'target': None, 'title': version, **changes}
        return owner_interview.record_answers(self.history, record['id'], {
            'approved': True, 'confirmation': '本人が確認', 'answers': dict.fromkeys(record['questions'], '回答'), 'public_answer_keys': ['intent'],
            'public_scope': {'service': 'ai-adoption', 'article_target': None, 'sources': list(SOURCES), 'description': '原稿',
                             **({'draft': content} if draft else {})}})

    def save(self, target, name, value):
        path = self.private / 'weekly-readings' / target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, value)

    def next_end(self, day, readings=()):
        return article_queue.next_end(day, self.history, list(readings), self.private).isoformat()

    def test_waiting_draft_is_handled_before_the_current_period_until_published(self):
        self.approve('2026-12-24', draft=False)
        self.assertEqual(self.next_end(date(2026, 12, 28)), '2026-12-27')
        self.approve('2026-12-24', version='w')
        self.assertEqual(self.next_end(date(2026, 12, 28)), '2026-12-24')
        self.assertEqual(self.next_end(date(2026, 12, 28), [{'weekEnd': '2026-12-24'}]), '2026-12-27')

    def test_only_a_conclusion_for_the_approved_version_ends_the_wait(self):
        version = article_queue.version_of(self.history, self.approve('2026-12-24'))
        for attempt, expected in (({'interview_version': version, 'attempts': 1}, '2026-12-24'),
                                  ({'interview_version': version, 'attempts': article_queue.ATTEMPTS}, '2026-12-27'),
                                  ({'interview_version': version, 'result': 'rejected'}, '2026-12-27'),
                                  ({'interview_version': 'old', 'result': 'rejected'}, '2026-12-24')):
            self.save('2026-12-24', 'attempt.json', attempt)
            self.assertEqual(self.next_end(date(2026, 12, 28)), expected, attempt)
        self.save('2026-12-24', 'status.json', {'status': 'updated'})
        self.assertEqual(self.next_end(date(2026, 12, 28)), '2026-12-27')

    def test_work_is_due_for_a_schedule_a_draft_or_a_missed_period(self):
        def due(day):
            return article_queue.work_due(day, self.history, [], self.private)
        self.assertTrue(due(date(2026, 12, 25)))
        self.save('2026-12-24', 'status.json', {'status': 'pending'})
        self.assertFalse(due(date(2026, 12, 25)))
        self.assertTrue(due(date(2026, 12, 27)))
        # 両AIの判断を待つ期間は、予定日でなくても続ける。状態の記録が上書きされても、試行の記録から続ける。
        self.save('2026-12-24', 'status.json', {'status': 'pending', 'pending_reason': 'ai-unavailable'})
        self.assertTrue(due(date(2026, 12, 25)))
        self.save('2026-12-24', 'status.json', {'status': 'pending'})
        self.save('2026-12-24', 'attempt.json', {'result': article_queue.JUDGMENT_WAIT})
        self.assertTrue(due(date(2026, 12, 25)))
        self.save('2026-12-24', 'attempt.json', {'result': 'rejected'})
        self.assertFalse(due(date(2026, 12, 25)))
        self.approve('2026-12-24')
        self.assertTrue(due(date(2026, 12, 25)))

    def test_draft_must_match_the_approved_scope(self):
        for changes in ({'decision': 'skip'}, {'service': 'training'}, {'target': 'other'}):
            with self.assertRaises(ValueError):
                self.approve('2026-12-24', **changes)


if __name__ == '__main__':
    unittest.main()
