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

    def test_a_waiting_judgment_is_finished_before_the_current_period_up_to_the_limit(self):
        waiting = {'status': 'pending', 'pending_reason': 'ai-unavailable', 'recorded_at': '2026-12-24T08:30:00+09:00'}
        self.save('2026-12-24', 'status.json', waiting)
        self.save('2026-12-24', 'attempt.json', {'result': article_queue.JUDGMENT_WAIT, 'attempts': article_queue.ATTEMPTS - 1})
        self.save('2026-12-27', 'status.json', {'status': 'skipped'})
        day = date(2026, 12, 28)
        self.assertEqual(self.next_end(day), '2026-12-24')
        self.assertTrue(article_queue.work_due(day, self.history, [], self.private))
        self.assertEqual(self.next_end(day, [{'weekEnd': '2026-12-24'}]), '2026-12-27')
        # 本人が許可した原稿は、判断待ちの期間より先に公開まで進める。
        self.approve('2026-12-27', version='w')
        self.save('2026-12-27', 'status.json', {'status': 'pending'})
        self.assertEqual(self.next_end(day), '2026-12-27')
        self.save('2026-12-27', 'status.json', {'status': 'skipped'})
        # 上限に達した期間は本人の確認へ回し、後の期間を止めない。
        self.save('2026-12-24', 'attempt.json', {'result': article_queue.JUDGMENT_WAIT, 'attempts': article_queue.ATTEMPTS})
        self.assertEqual(self.next_end(day), '2026-12-27')
        self.assertFalse(article_queue.work_due(day, self.history, [], self.private))

    def test_a_judgment_waits_for_the_owner_only_until_the_answer(self):
        self.save('2026-12-24', 'attempt.json', {'result': article_queue.JUDGMENT_WAIT, 'attempts': 1})
        record = self.approve('2026-12-24', draft=False)
        status = {'status': 'pending', 'pending_reason': owner_interview.OWNER_CONFIRMATION, 'interview_id': record['id']}
        self.save('2026-12-24', 'status.json', status)
        self.assertEqual(self.next_end(date(2026, 12, 28)), '2026-12-24')
        self.save('2026-12-24', 'status.json', {**status, 'interview_id': 'f' * 64})
        self.assertEqual(self.next_end(date(2026, 12, 28)), '2026-12-27')

    def test_an_attempt_without_a_later_record_was_interrupted(self):
        self.save('2026-12-24', 'attempt.json', {'at': '2026-12-24T08:00:00+09:00', 'attempts': 1})
        for recorded, expected in (('2026-12-23T08:00:00+09:00', '2026-12-24'), ('2026-12-24T08:10:00+09:00', '2026-12-27')):
            self.save('2026-12-24', 'status.json', {'status': 'pending', 'recorded_at': recorded})
            self.assertEqual(self.next_end(date(2026, 12, 28)), expected)
        # 最後の試行が止まったときも、結果を残すまで続ける。残せば本人の確認へ回す。
        self.save('2026-12-24', 'attempt.json', {'at': '2026-12-24T08:00:00+09:00', 'attempts': article_queue.ATTEMPTS})
        for recorded, expected in (('2026-12-23T08:00:00+09:00', '2026-12-24'), ('2026-12-24T08:10:00+09:00', '2026-12-27')):
            self.save('2026-12-24', 'status.json', {'status': 'pending', 'pending_reason': 'ai-unavailable', 'recorded_at': recorded})
            self.assertEqual(self.next_end(date(2026, 12, 28)), expected)

    def test_the_newer_of_the_two_records_is_used_and_a_new_approval_reopens_a_closed_reading(self):
        version = article_queue.version_of(self.history, self.approve('2026-12-24'))
        self.save('2026-12-24', 'status.json', {'status': 'pending', 'recorded_at': '2026-12-27T08:00:00+09:00'})
        self.assertEqual(self.next_end(date(2026, 12, 28)), '2026-12-24')
        shared = self.history / 'readings/2026-12-24/status.json'
        shared.parent.mkdir(parents=True)
        write_json(shared, {'status': 'updated', 'interview_version': version, 'recorded_at': '2026-12-27T08:10:00+09:00'})
        self.assertEqual(article_queue.last_status(self.history, self.private, '2026-12-24')['status'], 'updated')
        self.assertEqual(self.next_end(date(2026, 12, 28)), '2026-12-27')
        self.approve('2026-12-24', version='v', title='本人が改めて許可した原稿')
        self.assertEqual(self.next_end(date(2026, 12, 28)), '2026-12-24')

    def test_a_period_never_started_behind_a_long_wait_is_started_in_order(self):
        # 利用枠を待つ期間が次の予定日を2回またいだ。間の期間も飛ばさず、古い順に始める。
        self.save('2026-12-24', 'status.json', {'status': 'pending', 'pending_reason': 'ai-unavailable'})
        day, readings = date(2026, 12, 31), [{'weekEnd': '2026-12-21'}]
        self.assertEqual([str(end) for end in article_queue.unfinished(day, self.history, readings, self.private)], ['2026-12-24', '2026-12-27', '2026-12-30'])
        self.assertEqual(self.next_end(day, readings), '2026-12-24')
        self.save('2026-12-24', 'status.json', {'status': 'skipped'})
        self.save('2026-12-30', 'status.json', {'status': 'skipped'})
        self.assertEqual(self.next_end(day, readings), '2026-12-27')
        self.assertTrue(article_queue.work_due(day, self.history, readings, self.private))
        self.save('2026-12-27', 'status.json', {'status': 'skipped'})
        self.assertFalse(article_queue.work_due(day, self.history, readings, self.private))
        # 記録を始める前の期間は、さかのぼって始めない。
        self.assertEqual([str(end) for end in article_queue.periods(day, self.history, self.private)], ['2026-12-24', '2026-12-27', '2026-12-30'])

    def test_a_changed_approval_does_not_inherit_the_previous_conclusion(self):
        status = {'status': 'pending', 'pending_reason': owner_interview.OWNER_CONFIRMATION}
        record = self.approve('2026-12-24', draft=False)
        version = article_queue.version_of(self.history, record)
        for name, before, after in (('不合格', {'status': 'rejected'}, None), ('公開用に反映', {'status': 'updated'}, None), ('内容の検査の失敗', {'status': 'failed'}, article_queue.RETURNED),
                                    ('途中で許可が変わった', status, article_queue.CONTINUE)):
            with self.subTest(name=name):
                self.save('2026-12-24', 'attempt.json', {'interview_version': version, 'attempts': 1, 'at': '2026-12-24T08:00:00+09:00'})
                self.save('2026-12-24', 'status.json', {**before, 'interview_id': record['id'], 'interview_version': version, 'recorded_at': '2026-12-24T08:10:00+09:00'})
                self.assertEqual(article_queue.standing(self.history, '2026-12-24', self.private), after)
                self.approve('2026-12-24', draft=False)
                self.assertEqual(article_queue.standing(self.history, '2026-12-24', self.private), article_queue.CONTINUE)
                version = article_queue.version_of(self.history, owner_interview.read(self.history / f'owner-interviews/{record["id"]}.json'))
        owner_interview.dismiss_request(self.history, record['id'], '本人の取り下げ')
        self.assertIsNone(article_queue.standing(self.history, '2026-12-24', self.private))

    def test_a_skipped_period_continues_only_for_a_newer_approved_draft(self):
        target = '2026-12-24'
        for name in ('版の記録がある', '版の記録がない過去の見送り'):
            with self.subTest(name=name):
                version = article_queue.version_of(self.history, self.approve(target, draft=False, version=name))
                skipped = {'status': 'skipped', 'recorded_at': owner_interview.now()}
                self.save(target, 'status.json', {**skipped, 'interview_version': version} if name == '版の記録がある' else skipped)
                self.assertIsNone(article_queue.standing(self.history, target, self.private))
                self.approve(target, version=name)
                self.assertEqual(article_queue.standing(self.history, target, self.private), article_queue.CONTINUE)
                # 許可が見送りより前なら、版の記録がなくても見送りのまま終える。
                self.save(target, 'status.json', {**skipped, 'recorded_at': owner_interview.now()})
                self.assertIsNone(article_queue.standing(self.history, target, self.private))

    def test_a_broken_later_record_takes_nothing_over_and_stops_nothing_else(self):
        unread = {'status': 'failed', 'pending_reason': article_queue.SOURCE_WAIT, 'attempts': article_queue.ATTEMPTS, 'recorded_at': '2026-12-24T08:10:00+09:00'}
        shared, day = self.history / 'readings', date(2026, 12, 31)
        for target, status in (('2026-12-24', unread), ('2026-12-27', {'status': 'skipped'}), ('2026-12-30', {'status': 'skipped'})):
            (shared / target).mkdir(parents=True)
            write_json(shared / target / 'status.json', {'recorded_at': f'{target}T08:10:00+09:00', **status})
        (shared / '2027-01-02').mkdir()
        complete = {'missing': [], 'sources': [{'medium': medium, 'publishedAt': '2026-12-20T09:00:00+09:00'} for medium in ('youtube', 'note')]}
        broken = shared / '2026-12-27/sources.json'
        for content in (b'{', b'\xff', b'[]', b'{"missing": [], "sources": 1}', b'{"missing": [], "sources": ["youtube"]}', b'{"missing": [], "sources": [{"medium": ["note"], "publishedAt": "2026-12-20T09:00:00+09:00"}]}'):
            with self.subTest(content=content):
                broken.write_bytes(content)
                (shared / '2026-12-30/sources.json').unlink(missing_ok=True)
                self.assertEqual(article_queue.standing(self.history, '2026-12-24'), article_queue.RETURNED)
                # ほかの期間の判定は続き、読み切った別の期間があれば引き継ぐ。
                self.assertEqual([str(end) for end in article_queue.unfinished(date(2027, 1, 2), self.history, [], self.private)], ['2027-01-02'])
                write_json(shared / '2026-12-30/sources.json', complete)
                self.assertIsNone(article_queue.standing(self.history, '2026-12-24'))
        self.assertEqual(article_queue.unfinished(day, self.history, [], self.private), [])

    def test_a_broken_status_falls_back_to_the_readable_copy_and_proves_nothing(self):
        target, later, day = '2026-12-24', '2026-12-27', date(2026, 12, 28)
        shared, private = (folder / target / 'status.json' for folder in (self.history / 'readings', self.private / 'weekly-readings'))
        done = {'status': 'skipped', 'recorded_at': '2026-12-24T08:10:00+09:00'}
        unread = {**done, 'status': 'failed', 'pending_reason': article_queue.SOURCE_WAIT, 'attempts': article_queue.ATTEMPTS}
        complete = {'missing': [], 'sources': [{'medium': medium, 'publishedAt': '2026-12-20T09:00:00+09:00'} for medium in ('youtube', 'note')]}
        for path in (shared, private, shared.parents[1] / later / 'status.json'):
            path.parent.mkdir(parents=True)
        write_json(shared.parents[1] / later / 'sources.json', complete)
        for content in (b'{', b'\xff', b'[]'):
            with self.subTest(content=content):
                for broken, readable in ((shared, private), (private, shared)):
                    write_json(readable, done)
                    broken.write_bytes(content)
                    self.assertIsNone(article_queue.standing(self.history, target, self.private))
                    self.assertEqual(self.next_end(day), later)
                # どちらも読めない期間は、終えたことにせず続ける。
                shared.write_bytes(content)
                self.assertEqual(self.next_end(day), target)
                # 状態を読めない後の期間が、取得できなかった期間を引き継いだとはみなさない。
                write_json(shared, unread)
                (shared.parents[1] / later / 'status.json').write_bytes(content)
                self.assertEqual(article_queue.standing(self.history, target), article_queue.RETURNED)

    def test_only_a_period_stopped_before_the_question_can_be_read_again(self):
        target, unread = '2026-12-24', {'status': 'failed', 'pending_reason': article_queue.SOURCE_WAIT, 'recorded_at': '2026-12-24T08:10:00+09:00'}
        record, limit = self.approve(target, draft=False), article_queue.ATTEMPTS
        cases = ({**unread, 'attempts': 1}, {**unread, 'attempts': limit, 'interview_id': record['id'], 'interview_version': article_queue.version_of(self.history, record)},
                 {**unread, 'attempts': limit, 'pending_reason': 'ai-unavailable'}, {'status': 'rejected'})
        path = self.history / 'readings' / target / 'status.json'
        path.parent.mkdir(parents=True)
        for status in cases:
            with self.subTest(status=status), self.assertRaises(ValueError):
                write_json(path, status)
                article_queue.read_again(self.history, target)

    def test_only_a_disagreement_for_the_same_authorization_can_defer_publication(self):
        from open_items import AI_WAIT
        target = '2026-12-24'
        approved = self.approve(target)
        row = {'status': 'pending', 'pending_reason': AI_WAIT, 'review_disagreement': True, 'attempts': 2,
               'interview_id': approved['id'], 'interview_version': article_queue.version_of(self.history, approved)}
        self.assertTrue(article_queue.confirmed_split(self.history, target, row))
        rejected = {'interview_id': approved['id'], 'interview_version': row['interview_version'], 'status': 'rejected',
                    'both_rejected': True, 'reviewers': {'codex': '原典', 'claude': '条件'}}
        self.assertTrue(article_queue.confirmed_return(self.history, target, rejected))
        for invalid in ({'status': 'failed'}, {'both_rejected': 1}, {'interview_version': 'other'},
                        {'reviewers': None}, {'reviewers': {'codex': '未達', 'claude': ' '}}):
            self.assertFalse(article_queue.confirmed_return(self.history, target, {**rejected, **invalid}))
        for fields in ({'attempts': True}, {'attempts': 4}, {'pending_reason': 'cost'}, {'status': 'failed'},
                       {'interview_version': 'other'}, {'review_disagreement': 1}, {'interview_id': 'other'}):
            self.assertFalse(article_queue.confirmed_split(self.history, target, {**row, **fields}))
        legacy = {**row, 'detail': '独立評価でCodexとClaude Codeの判断が分かれました（詳しい理由）'}
        del legacy['review_disagreement']
        self.assertTrue(article_queue.review_split(legacy, include_legacy=True))
        self.assertFalse(article_queue.confirmed_split(self.history, target, legacy))
        scope_only = self.approve('2026-12-27', draft=False)
        self.assertFalse(article_queue.confirmed_split(self.history, '2026-12-27', {
            **row, 'interview_id': scope_only['id'], 'interview_version': article_queue.version_of(self.history, scope_only)}))

    def test_draft_must_match_the_approved_scope(self):
        for changes in ({'decision': 'skip'}, {'service': 'training'}, {'target': 'other'}):
            with self.assertRaises(ValueError):
                self.approve('2026-12-24', **changes)


if __name__ == '__main__':
    unittest.main()
