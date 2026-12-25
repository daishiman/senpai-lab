import contextlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import owner_interview as interview
import release


class OwnerInterviewTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.history = Path(temp.name) / 'history'
        self.folder = self.history / 'owner-interviews'
        self.root = Path(temp.name)
        self.answers = dict.fromkeys(interview.QUESTIONS, '本人の回答')
        self.copy = {'change': 'title-description', 'fields': ['title', 'description', 'intro'], 'evidence_version': 'a'}
        self.scope = {'target': '/', 'change': 'title-description', 'description': '公開済み本文の範囲で変更', 'fields': ['title']}

    def request(self, context=None, **kwargs):
        return interview.request(self.history, 'daily-copy', '/', '表示の改善', context or self.copy, **kwargs)

    def approve(self, record, **changes):
        return interview.record_answers(self.history, record['id'], {'approved': True, 'answers': self.answers,
            'public_answer_keys': ['audience', 'intent'], 'public_scope': self.scope,
            'confirmation': '実際の本人確認', **changes})

    def test_pending_stable_id_and_scope_change_reuses_answers(self):
        original = self.request()
        self.assertEqual(self.request(), original)
        self.assertIsNone(interview.approved_context(self.history, original))
        partial = interview.record_answers(self.history, original['id'], {'approved': False, 'answers': {'intent': '内心の思い'}})
        self.assertEqual(partial['status'], 'pending')
        changed = self.request({**self.copy, 'evidence_version': 'b'})
        self.assertNotEqual(changed['id'], original['id'])
        self.assertEqual(changed['answers'], partial['answers'])
        self.assertEqual(changed['related_interview_id'], original['id'])
        new_questions = self.request({**self.copy, 'evidence_version': 'b'}, questions={'intent': '別の質問'})
        self.assertEqual(new_questions['answers'], {})
        listing = interview.list_requests(self.history)
        self.assertIn('intent', next(row for row in listing if row['id'] == changed['id'])['answered'])
        self.assertNotIn('内心の思い', json.dumps(listing, ensure_ascii=False))
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.folder / f'{original["id"]}.json').stat().st_mode & 0o777, 0o600)

    def test_dismiss_is_preserved_and_excludes_pending_interview(self):
        record = interview.request(self.history, 'site', 'https://example.com', 'プロフィール投稿', {}, {'publication':'公開範囲'})
        interview.record_answers(self.history, record['id'], {'approved':False,'answers':{'publication':'一旦保留'}})
        with self.assertRaises(ValueError):
            interview.dismiss_request(self.history, record['id'], '')
        with self.assertRaises(ValueError):
            interview.dismiss_request(self.history, 'a'*64, '本人の取り下げ')
        dismissed = interview.dismiss_request(self.history, record['id'], '本人の取り下げ')
        self.assertEqual(dismissed['answers']['publication'], '一旦保留')
        self.assertEqual(dismissed['status'], 'dismissed')
        self.assertIsNone(interview.approved_context(self.history, dismissed))
        self.assertEqual(interview.list_requests(self.history)[0]['status'], 'dismissed')
        self.assertEqual(interview.request(self.history, 'site', 'https://example.com', 'プロフィール投稿', {}, {'publication':'公開範囲'}), dismissed)

    def test_newer_basis_replaces_an_unanswered_request_without_losing_records(self):
        def ask(version, target='2026-12-24'):
            return interview.request(self.history, 'weekly-article', target, '読みもの', {'business_version': version})
        def states():
            return {row['id']: row['status'] for row in interview.list_requests(self.history)}
        with patch.object(interview, 'now', side_effect=[f'2026-12-24T0{hour}:00:00+09:00' for hour in range(8)]):
            first, other, second = ask('a'), ask('a', '2026-12-31'), ask('b')
            self.assertEqual(states(), {first['id']: 'superseded', second['id']: 'pending', other['id']: 'pending'})
            self.assertEqual(json.loads((self.folder / f'{first["id"]}.json').read_text()), first)
            # 根拠が元の版へ戻ったら、今の依頼だけを出す。
            self.assertEqual(ask('a')['id'], first['id'])
            self.assertEqual(states(), {first['id']: 'pending', second['id']: 'superseded', other['id']: 'pending'})
            self.assertEqual(ask('a'), ask('a'))

    def test_approval_validates_scope_and_public_answers(self):
        record = self.request()
        for invalid in (None, {}, {'approved': 'true'}, {'approved': True, 'answers': {'wrong': 'a'}},
                        {'approved': True, 'answers': {'intent': ''}}, {'approved': True, 'answers': []}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                interview.record_answers(self.history, record['id'], invalid)
        for changes in ({'answers': {}}, {'public_scope': None}, {'public_scope': {**self.scope, 'target': '/wrong/'}},
                        {'public_scope': {**self.scope, 'fields': ['cta']}}, {'public_scope': {**self.scope, 'fields': []}},
                        {'public_answer_keys': 'intent'}, {'public_answer_keys': ['wrong']}, {'public_answer_keys': ['intent', 'intent']},
                        {'confirmation': ''}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.approve(record, **changes)
        with self.assertRaises(ValueError):
            interview.record_answers(self.history, 'x', {'approved': False})
        with self.assertRaises(ValueError):
            interview.record_answers(self.history, 'a' * 64, {'approved': False})
        approved = self.approve(record)
        context = interview.approved_context(self.history, approved)
        self.assertEqual(set(context['answers']), {'audience', 'intent'})
        self.assertEqual(interview.allowed_copy_fields(context['public_scope']), {'title'})
        self.assertEqual(interview.allowed_copy_fields({'change': 'cta'}), {'cta'})
        self.assertEqual(interview.allowed_copy_fields({'change': 'title-description'}), {'title', 'description'})
        self.assertIsNone(interview.approved_context(self.history, {**approved, 'approval': None}))
        self.assertIsNone(interview.approved_context(self.history, {**approved, 'answers': {}}))
        self.assertIsNone(interview.approved_context(self.history, {**approved, 'public_scope': {}}))

    def test_publication_holds_share_only_held_text(self):
        self.assertEqual(interview.publication_holds(self.history), [])
        private = {'text': '非公開の事実', 'evidence': '本人確認の経緯', 'public': False}
        held = {'text': '未確定の催しは掲載しない', 'evidence': '本人確認の経緯', 'public': False, 'hold': True}
        for value in ({**held, 'hold': 'yes'}, {**held, 'public': True}):
            with self.assertRaisesRegex(ValueError, '保留'):
                interview.record_facts(self.history, {'held': value})
        interview.record_facts(self.history, {'held': held, 'private': private})
        self.assertEqual(interview.publication_holds(self.history), ['未確定の催しは掲載しない'])
        self.assertEqual(interview.public_facts(self.history), {})
        interview.record_facts(self.history, {'held': {**held, 'hold': False}})
        self.assertEqual(interview.publication_holds(self.history), [])

    def test_facts_reused_without_exposing_private_and_changed_facts_revoke(self):
        facts = {'public-1': {'text': '公開の事実', 'evidence': '非公開の確認経緯', 'public': True},
                 'private-1': {'text': '非公開の事実', 'evidence': '本人確認', 'public': False}}
        for value in (None, {}, {'a': 'text'}, {'a': {'text': '', 'evidence': '本人', 'public': True}}, {'a': {'text': '公開', 'evidence': '本人', 'public': 'yes'}}):
            with self.assertRaises(ValueError):
                interview.record_facts(self.history, value)
        interview.record_facts(self.history, facts)
        record = self.approve(self.request())
        context = interview.approved_context(self.history, record)
        self.assertEqual(context['confirmed_facts'], {'public-1': {'text': '公開の事実'}})
        version = {'interview_id': record['id'], 'interview_version': interview.publication_version(record, context)}
        self.assertTrue(interview.publication_allowed(self.history, version))
        self.assertFalse(interview.publication_allowed(self.history, None))
        self.assertFalse(interview.publication_allowed(self.history, {'interview_id': 'a' * 64}))
        interview.record_facts(self.history, {'new-fact': {'text': '追加の公開情報', 'evidence': '確認', 'public': True}})
        self.assertTrue(interview.publication_allowed(self.history, version))
        interview.record_facts(self.history, {'public-1': {**facts['public-1'], 'public': False}})
        self.assertFalse(interview.publication_allowed(self.history, version))
        with self.assertRaisesRegex(ValueError, '再確認'):
            interview.require_unchanged(self.history, record, context)
        record = self.approve(record)
        context = interview.approved_context(self.history, record)
        interview.require_unchanged(self.history, record, context)
        interview.record_answers(self.history, record['id'], {'approved': False})
        self.assertFalse(interview.publication_allowed(self.history, {'interview_id': record['id'], 'interview_version': interview.publication_version(record, context)}))

    def test_site_policy_reuse_and_withdrawal(self):
        site = interview.request(self.history, 'site', 'https://example.com', 'サイト全体の方針', {})
        scope = {'target': site['target'], 'description': '公開サイトの方針', 'reuse': True}
        self.assertFalse(interview.valid_scope(site, {**scope, 'reuse': 'yes'}))
        self.approve(site, public_scope=scope, public_answer_keys=['intent'])
        self.assertEqual(interview.public_facts(self.history), {f"{site['id']}:intent": {'text': '本人の回答', 'scope': '公開サイトの方針'}})
        interview.record_answers(self.history, site['id'], {'approved': False})
        self.assertEqual(interview.public_facts(self.history), {})
        self.approve(site, public_scope={**scope, 'reuse': False})
        self.assertEqual(interview.public_facts(self.history), {})

    def test_weekly_scope_must_select_actual_article_and_evidence(self):
        record = interview.request(self.history, 'weekly-article', '2026-12-21', '記事の作成', {
            'services': {'workflows': '業務自動化'}, 'article_targets': {'a': 'workflows'}, 'sources': {'source-a': {}}})
        scope = {'service': 'workflows', 'article_target': 'a', 'description': '公開原典の範囲', 'sources': ['source-a']}
        for changes in ({'service': 'other'}, {'article_target': 'wrong'}, {'sources': []}, {'sources': ['unknown']},
                        {'sources': ['source-a', 'source-a']}, {'sources': 1}, {'sources': [[]]}, {'description': ''}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.approve(record, public_scope={**scope, **changes})
        self.assertEqual(self.approve(record, public_scope=scope)['status'], 'approved')
        self.assertEqual(self.approve(record, public_scope={**scope, 'article_target': None})['status'], 'approved')
        self.assertFalse(interview.valid_scope({'kind': 'unknown'}, scope))

    def test_request_validates_and_cli_reads_writes_private_records(self):
        for args in (('invalid', '/', '目的', {}), ('site', '', '目的', {}), ('site', '/', '', {}), ('site', '/', '目的', [])):
            with self.assertRaises(ValueError):
                interview.request(self.history, *args)
        with self.assertRaises(ValueError):
            self.request(questions={'a': ''})
        record = self.request()
        path = self.root / 'input.json'
        def cli(*args):
            with patch('sys.argv', ['owner_interview.py', '--history', str(self.history), *args]), contextlib.redirect_stdout(io.StringIO()) as output:
                interview.main()
                return output.getvalue()
        self.assertEqual(json.loads(cli('list'))[0]['id'], record['id'])
        self.assertEqual(json.loads(cli('show', record['id']))['status'], 'pending')
        path.write_text(json.dumps({'approved': False, 'answers': {'intent': '回答'}}))
        self.assertIn('pending', cli('record', record['id'], '--file', str(path)))
        self.assertIn('dismissed', cli('dismiss', record['id'], '--reason', '本人の取り下げ'))
        path.write_text(json.dumps({'a': {'text': '確認した事実', 'evidence': '本人', 'public': True}}))
        self.assertIn('保存しました', cli('record-facts', '--file', str(path)))
        path.write_text(json.dumps({'target': 'https://example.com', 'purpose': '方針の確認'}))
        self.assertIn('pending', cli('request-site', '--file', str(path)))
        (self.folder / f'{record["id"]}.json').write_text(json.dumps({**record, 'id': 'wrong'}))
        with self.assertRaises(ValueError):
            self.approve(record)

    def test_release_requires_matching_digest_and_valid_interview(self):
        path = 'site/src/data/seo-overrides.json'
        output = {'/': {'title': '確認済み'}}
        file = self.root / path
        file.parent.mkdir(parents=True)
        file.write_text(json.dumps(output))
        record = self.approve(self.request())
        context = interview.approved_context(self.history, record)
        checked = {'status': 'updated', 'interview_id': record['id'], 'interview_version': interview.publication_version(record, context),
                   'output_version': interview.fingerprint(output)}
        status = self.history / 'improvements' / '2026-12-21' / 'status.json'
        status.parent.mkdir(parents=True)
        with patch.object(release, 'ROOT', self.root), patch.object(release, 'HISTORY', self.history):
            self.assertEqual(release.release_authorizations([path], '2026-12-20'), {})
            with self.assertRaises(ValueError):
                release.release_authorizations([path], '2026-12-21')
            status.write_text(json.dumps(checked))
            metadata = {'interview_authorizations': release.release_authorizations([path, 'image.jpg'], '2026-12-21')}
            with release.release_authorization_guard(self.history, metadata, '2026-12-21', [path]):
                pass
            with self.assertRaises(ValueError):
                release.require_release_authorizations(self.history, metadata, '2026-12-21', ['wrong.json'])
            with self.assertRaises(ValueError):
                release.require_release_authorizations(self.history, {}, '2026-12-21')
            with self.assertRaises(ValueError):
                release.require_release_authorizations(self.history, {'interview_authorizations': []}, '2026-12-21')
            file.write_text('{}')
            with self.assertRaises(ValueError):
                release.release_authorizations([path], '2026-12-21')
            interview.record_answers(self.history, record['id'], {'approved': False})
            with self.assertRaises(ValueError):
                release.require_release_authorizations(self.history, metadata, '2026-12-21')

    def test_archive_is_idempotent_for_partial_recovery_and_protects_original(self):
        run = self.root / 'run'
        run.mkdir()
        with self.assertRaises(ValueError):
            interview.archive_attempt(run, '../wrong')
        (run / 'draft').mkdir()
        (run / 'draft/result.json').write_text('旧版')
        version = 'a' * 64
        interview.archive_attempt(run, version)
        interview.archive_attempt(run, version)
        expected = run / 'attempt-history' / version / 'draft/result.json'
        self.assertEqual(expected.read_text(), '旧版')
        (run / 'draft').mkdir()
        (run / 'draft/result.json').write_text('新しい値')
        with self.assertRaises(ValueError):
            interview.archive_attempt(run, version)
        self.assertEqual(expected.read_text(), '旧版')

    def test_standing_approval_is_off_by_default_and_revocable(self):
        record = self.request()
        self.assertIsNone(interview.approved_context(self.history, record))
        for empty in ('', '  '):
            with self.assertRaises(ValueError):
                interview.set_standing(self.history, empty)
        self.assertFalse((self.folder / interview.STANDING).exists())
        interview.set_standing(self.history, '本人の許可の言葉')
        context = interview.approved_context(self.history, record)
        self.assertEqual(context['public_scope']['fields'], self.copy['fields'])
        self.assertEqual((context['answers'], context['confirmed_facts']), ({}, {}))
        interview.require_unchanged(self.history, record, context)
        interview.set_standing(self.history, None)
        self.assertIsNone(interview.approved_context(self.history, record))
        with self.assertRaises(interview.ApprovalChanged):
            interview.require_unchanged(self.history, record, context)

    def test_standing_approval_never_overrides_individual_decisions(self):
        interview.set_standing(self.history, '本人の許可の言葉')
        extra = self.request({**self.copy, 'evidence_version': 'q'}, questions={**interview.QUESTIONS, 'price': '料金を変えてよいですか'})
        self.assertIsNone(interview.approved_context(self.history, extra))
        article = interview.request(self.history, 'weekly-article', '2026-12-24', '記事', {})
        self.assertIsNone(interview.approved_context(self.history, article))
        site = interview.request(self.history, 'site', 'https://example.com', 'プロフィール', {})
        self.assertIsNone(interview.approved_context(self.history, site))
        reviewed = interview.record_answers(self.history, self.request()['id'], {'approved': False, 'answers': {'intent': '保留したい'}})
        self.assertIsNone(interview.approved_context(self.history, reviewed))
        dismissed = interview.dismiss_request(self.history, self.request({**self.copy, 'evidence_version': 'd'})['id'], '取り下げ')
        self.assertIsNone(interview.approved_context(self.history, dismissed))


    def test_standing_approval_excludes_the_consultation_button_but_keeps_past_decisions(self):
        copy = {'change': 'cta', 'fields': ['cta'], 'evidence_version': 'a'}
        record = self.request(copy)
        interview.set_standing(self.history, '本人の許可の言葉')
        self.assertIsNone(interview.approved_context(self.history, record))
        # 本人が個別に答えた過去の記録は、そのまま読める。
        approved = self.approve(record, public_scope={**self.scope, 'change': 'cta', 'fields': ['cta']})
        self.assertEqual(interview.approved_context(self.history, approved)['public_scope']['fields'], ['cta'])


if __name__ == '__main__':
    unittest.main()
