from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import connection_state
import open_items
import owner_interview
from monitor_common import JST, write_json

MORNING = datetime(2026, 12, 24, 9, tzinfo=JST)


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, value)


class OpenItemsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.history = Path(temp.name)
        # 上位10ページの分析は test_daily_top_pages.py で確かめる。
        put(self.history / 'top-pages/2026-12-24.json', {'date': '2026-12-24', 'points': []})

    def round(self, hour, **status):
        put(self.history / f'aio/intraday/2026-12-24/{hour:02d}/status.json', status)

    def evaluation(self, hour, **status):
        put(self.history / f'search-cycle/2026-12-24/rounds/{hour:02d}/status.json', status)

    def connection(self, **row):
        put(self.history / 'search-cycle' / connection_state.FILE, {'providers': {'google-ai-mode': {
            'state': 'blocked', 'reason_code': 'login', 'reason': 'ログイン切れ', 'checked_at': '2026-12-24T07:20:00+09:00', 'observed': 0,
            'planned': 10, 'required_action': 'Googleにログインする', 'next_probe_at': '2026-12-24T13:00:00+09:00', **row}}})

    def open(self, now=MORNING, **kwargs):
        return {row['key']: row for row in open_items.update(self.history, now, **kwargs)['open']}

    def resolution(self, key):
        return next(row['resolution'] for row in open_items.load(self.history)['resolved'] if row['key'] == key)

    def test_unfinished_round_and_evaluation_stay_open_until_a_record_proves_completion(self):
        self.assertIn('round:2026-12-24-07', self.open())
        self.round(7, status='running', started_at='2026-12-24T07:00:00+09:00')
        self.assertIn('round:2026-12-24-07', self.open())
        self.round(7, status='partial', finished_at='2026-12-24T07:30:00+09:00', missing={'chatgpt-web': ['Q1', 'Q2'], 'bing': ['S1']})
        rows = self.open()
        self.assertEqual(set(rows), {'round:2026-12-24-07', 'evaluation:2026-12-24-07'})
        partial = rows['round:2026-12-24-07']
        self.assertEqual((partial['owner'], partial['reason_code']), ('wait', 'partial'))
        self.assertIn('一部取得・欠測あり', partial['title'])
        self.assertEqual(partial['detail'], '欠測 3件（ChatGPT 2件、Bing通常検索 1件）')
        self.round(7, status='ok', finished_at='2026-12-24T07:35:00+09:00')
        self.assertEqual(set(self.open()), {'evaluation:2026-12-24-07'})
        self.assertEqual(self.resolution('round:2026-12-24-07'), 'done')
        # 処理の失敗は結論ではないので、完了にしない。
        self.evaluation(7, status='failed', detail='取得できない', finished_at='2026-12-24T07:40:00+09:00')
        self.assertEqual(self.open()['evaluation:2026-12-24-07']['reason_code'], 'failed')
        self.evaluation(7, status='skipped', finished_at='2026-12-24T08:00:00+09:00')
        self.assertEqual(self.open(), {})
        self.assertEqual(self.resolution('evaluation:2026-12-24-07'), 'done')

    def test_past_probe_time_is_replaced_with_the_next_slot(self):
        self.connection()
        key = 'connection:google-ai-mode'
        self.assertEqual(self.open()[key]['resume_when'], '2026-12-24T13:00:00+09:00')
        self.assertEqual(self.open(MORNING.replace(hour=14))[key]['resume_when'], '2026-12-24T19:00:00+09:00')

    def test_passed_rounds_become_missing_and_never_count_as_done(self):
        self.open()
        later = MORNING.replace(hour=14)
        self.round(13, status='ok', finished_at='2026-12-24T13:20:00+09:00')
        rows = self.open(later)
        self.assertEqual(set(rows), {'evaluation:2026-12-24-13'})
        self.assertEqual(self.resolution('round:2026-12-24-07'), 'missed')
        self.assertEqual([(row['date'], row['slot']) for row in open_items.load(self.history)['missed']], [('2026-12-24', 7)])
        # 評価は次の回へ引き継ぎ、済んだことにはしない。
        self.round(19, status='ok', finished_at='2026-12-24T19:20:00+09:00')
        self.assertEqual(set(self.open(MORNING.replace(hour=20))), {'evaluation:2026-12-24-19'})
        self.assertEqual(self.resolution('evaluation:2026-12-24-13'), 'carried')

    def test_partial_round_is_closed_as_missing_and_never_as_done(self):
        self.round(7, status='partial', finished_at='x', missing={'grok-web': ['Q1']})
        self.open()
        self.round(13, status='partial', finished_at='x')
        rows = self.open(MORNING.replace(hour=14))
        # 内訳を残していない過去の記録も読める。
        self.assertEqual(rows['round:2026-12-24-13']['detail'], '欠測あり（内訳の記録なし）')
        self.assertNotIn('round:2026-12-24-07', rows)
        self.assertEqual(self.resolution('round:2026-12-24-07'), 'partial')
        ledger = open_items.load(self.history)
        self.assertEqual([(row['slot'], row['missing']) for row in ledger['missed']], [(7, {'grok-web': 1})])
        self.assertIn('取得できなかった（終了）', ledger['missed'][0]['detail'])

    def test_waiting_for_one_ai_is_distinguished_and_a_rejection_is_a_conclusion(self):
        self.round(7, status='ok', finished_at='x')
        self.evaluation(7, status='pending', pending_reason=open_items.AI_WAIT, detail='判断待ち')
        self.assertEqual(self.open()['evaluation:2026-12-24-07']['reason_code'], open_items.AI_WAIT)
        self.evaluation(7, status='pending', detail='公開の作業場所を確認')
        self.assertEqual(self.open()['evaluation:2026-12-24-07']['reason_code'], 'pending')
        status = self.history / 'improvements/2026-12-24-07/status.json'
        item = {'recommendation_id': 'ctr-1', 'path': '/', 'recorded_at': MORNING.isoformat()}
        self.evaluation(7, status='failed', recommendation_id='ctr-1')
        put(status, {**item, 'status': 'failed'})
        self.assertEqual(set(self.open()), {'improvement:ctr-1'})
        self.evaluation(7, status='rejected', recommendation_id='ctr-1')
        put(status, {**item, 'status': 'rejected'})
        self.assertEqual(self.open(), {})
        self.assertEqual(self.resolution('improvement:ctr-1'), 'done')

    def test_connection_owner_attempts_and_recovery(self):
        self.round(7, status='ok', finished_at='x')
        self.evaluation(7, status='skipped')
        self.connection()
        row = self.open()['connection:google-ai-mode']
        self.assertEqual((row['owner'], row['attempts'], row['next_action']), ('owner', 1, 'Googleにログインする'))
        # 確認結果が増えていない更新は、試した回数に入れない。
        self.assertEqual(self.open(MORNING + timedelta(hours=1))['connection:google-ai-mode']['attempts'], 1)
        self.connection(checked_at='2026-12-24T10:20:00+09:00', required_action=None, reason_code='answer')
        row = self.open(MORNING + timedelta(hours=2))['connection:google-ai-mode']
        self.assertEqual((row['owner'], row['attempts'], row['first_seen']), ('auto', 2, MORNING.isoformat()))
        self.connection(state='ok')
        self.assertEqual(self.open(), {})
        self.assertEqual(self.resolution('connection:google-ai-mode'), 'done')
        # 長く確かめていない状態は現在の障害として出さず、復旧したとも記録しない。
        self.connection()
        self.open()
        self.assertNotIn('connection:google-ai-mode', self.open(MORNING + timedelta(days=8)))
        self.assertEqual(self.resolution('connection:google-ai-mode'), 'withdrawn')

    def test_waiting_candidates_show_when_they_resume(self):
        put(self.history / 'improvements/2026-12-24-07/candidates.json', {'recorded_at': MORNING.isoformat(), 'candidates': [
            {'id': 'a', 'path': '/', 'blocked': 'recent', 'until': '2026-12-26'}, {'id': 'b', 'path': '/faq/', 'blocked': 'recent', 'until': '2026-12-25'},
            {'id': 'c', 'path': '/works/', 'blocked': 'not-allowed'}, {'id': 'e', 'path': '/', 'blocked': 'owner'}, {'id': 'd', 'path': '/about/', 'blocked': None}]})
        rows = self.open()
        waiting = rows['waiting:recent']
        self.assertEqual((waiting['owner'], waiting['resume_when'], waiting['count']), ('wait', '2026-12-25', 2))
        self.assertEqual([rows[f'waiting:{key}']['owner'] for key in ('not-allowed', 'owner')], ['manual', 'owner'])

    def test_owner_confirmation_is_one_item_and_dismissal_closes_it(self):
        copy = {'change': 'title-description', 'fields': ['title'], 'evidence_version': 'a'}
        record = owner_interview.request(self.history, 'daily-copy', '/', '表示の改善', copy)
        put(self.history / 'improvements/2026-12-24-07/status.json', {'status': 'pending', 'recommendation_id': 'ctr-1', 'path': '/',
            'interview_id': record['id'], 'detail': '確認待ち', 'recorded_at': MORNING.isoformat()})
        rows = self.open()
        self.assertEqual(rows['improvement:ctr-1']['owner'], 'owner')
        self.assertFalse(any(key.startswith('interview:') for key in rows))
        owner_interview.dismiss_request(self.history, record['id'], '本人の取り下げ')
        self.assertNotIn('improvement:ctr-1', self.open())
        self.assertEqual(self.resolution('improvement:ctr-1'), 'withdrawn')

    def test_approved_article_draft_stays_open_until_its_release_is_merged(self):
        sources = {'note:/a/n/b': {'title': '題名', 'url': 'https://note.com/a/n/b', 'evidence_version': 'v'}}
        record = owner_interview.request(self.history, 'weekly-article', '2026-12-24', '読みもの', {
            'services': ['ai-adoption'], 'article_targets': {}, 'sources': sources, 'business_version': 'v'})
        draft = {'decision': 'publish', 'service': 'ai-adoption', 'target': None, 'title': '題名'}
        def approve():
            return owner_interview.record_answers(self.history, record['id'], {
                'approved': True, 'confirmation': '本人が原稿を確認', 'answers': dict.fromkeys(record['questions'], '回答'),
                'public_answer_keys': ['intent'], 'public_scope': {'service': 'ai-adoption', 'article_target': None,
                                                                  'sources': list(sources), 'description': '原稿', 'draft': draft}})
        approve()
        key = f'draft:{record["id"][:12]}'
        self.assertEqual(self.open()[key]['owner'], 'wait')
        status = self.history / 'readings/2026-12-24/status.json'
        later = (datetime.now(JST) + timedelta(minutes=1)).isoformat()
        for row, owner in (({'status': 'failed', 'attempts': 1}, 'auto'), ({'status': 'failed', 'attempts': 3}, 'owner'),
                           ({'status': 'rejected'}, 'owner'), ({'status': 'updated'}, 'auto')):
            put(status, {**row, 'detail': '結果', 'interview_id': record['id'], 'recorded_at': later})
            self.assertEqual(self.open()[key]['owner'], owner, row)
        release = {'status': 'submitted', 'interview_authorizations': {'a': {'interview_id': record['id']}}}
        put(self.history / 'releases/2026-12-27.json', release)
        self.assertIn(key, self.open())
        put(self.history / 'releases/2026-12-27.json', {**release, 'mergedAt': '2026-12-27T00:00:00Z'})
        self.assertNotIn(key, self.open())
        self.assertEqual(self.resolution(key), 'done')

    def test_extra_item_is_kept_until_explicitly_cleared(self):
        extra = {'deploy': open_items.entry('owner', '反映', '旧版', '統合する')}
        self.assertIn('deploy', self.open(extra=extra))
        self.assertIn('deploy', self.open())
        self.assertNotIn('deploy', self.open(extra={}))

    def test_notifies_new_owner_items_once_a_day_and_hides_it_from_the_admin_view(self):
        self.connection()
        self.open()
        sent = []
        self.assertEqual(open_items.notify_owner(self.history, MORNING, sent.append), ['connection:google-ai-mode'])
        self.open()
        self.assertEqual(open_items.notify_owner(self.history, MORNING, sent.append), [])
        self.assertEqual(open_items.notify_owner(self.history, MORNING + timedelta(days=1), sent.append), [])
        self.assertEqual(len(sent), 1)
        view = open_items.public_view(open_items.load(self.history))
        self.assertEqual(set(view), {'updated_at', 'open', 'resolved', 'missed'})
        self.assertNotIn('interview_id', str(view))

    def test_failed_sync_survives_midnight_until_a_success_is_recorded(self):
        self.round(7, status='ok', finished_at='x')
        self.evaluation(7, status='skipped')
        sync = self.history / 'aio/intraday/2026-12-24/07/sync.json'
        put(sync, {'date': '2026-12-24T07:40:00+09:00', 'status': '失敗'})
        self.assertIn('sync', self.open())
        tomorrow = MORNING + timedelta(hours=16)
        self.assertIn('sync', self.open(tomorrow))
        # 設定がなく実施しなかった記録は、成功の証拠にならない。
        put(self.history / 'search-cycle/2026-12-25/sync.json', {'date': '2026-12-25T00:30:00+09:00', 'status': '未実施・未設定'})
        self.assertIn('sync', self.open(tomorrow))
        put(self.history / 'search-cycle/2026-12-25/sync.json', {'date': '2026-12-25T00:40:00+09:00', 'status': '成功'})
        self.assertNotIn('sync', self.open(tomorrow))
        self.assertEqual(self.resolution('sync'), 'done')
        # どの処理から同期しても、最後に試した1件だけで判定する。
        open_items.record_sync(self.history, tomorrow, False)
        self.assertIn('sync', self.open(tomorrow))
        self.assertNotIn("'key': 'sync'", str(open_items.public_view(open_items.load(self.history))['open']))
        open_items.record_sync(self.history, tomorrow, True)
        self.assertNotIn('sync', self.open(tomorrow))

    def test_editorial_candidate_is_closed_only_by_its_own_publication_or_withdrawal(self):
        def editorial(day, status, version):
            put(self.history / f'search-cycle/{day}/editorial/status.json',
                {'status': status, 'detail': f'{day}の判断', 'observed_at': f'{day}T08:00:00+09:00', 'input_version': version})

        def action(name, **row):
            put(self.history / f'operations/action-{name}.json', {
                'recommendation_id': 'daily-publication-review', 'title': '発信の照合', 'detail': '確認', 'verification': '確認',
                'recorded_at': '2026-12-24T08:30:00+09:00', 'status': 'completed', 'editorial_status': 'published', **row})

        def keys():
            return {key for key in self.open() if key.startswith('editorial')}
        editorial('2026-12-21', 'ready', 'v1')
        editorial('2026-12-22', 'ready', 'v2')
        editorial('2026-12-23', 'pending', 'v3')
        self.assertEqual(keys(), {'editorial:2026-12-21', 'editorial:2026-12-22', 'editorial:2026-12-23'})
        # 別の日の不合格・別の候補の公開では、前の公開待ちを閉じない。終わらなかった照合は新しい日が引き継ぐ。
        editorial('2026-12-24', 'rejected', 'v4')
        action('other-day', editorial_observed_on='2026-12-24', input_version='v4')
        action('other-version', editorial_observed_on='2026-12-21', input_version='v9')
        self.assertEqual(keys(), {'editorial:2026-12-21', 'editorial:2026-12-22'})
        self.assertEqual(self.resolution('editorial:2026-12-23'), 'carried')
        action('withdrawn', editorial_observed_on='2026-12-21', input_version='v1', status='withdrawn', editorial_status='ready')
        editorial('2026-12-22', 'published', 'v2')
        self.assertEqual(keys(), set())
        self.assertEqual([self.resolution(f'editorial:2026-12-{day}') for day in (21, 22)], ['done', 'done'])
        # 日付のない古い項目は、完了ではなく日付ごとの項目への引き継ぎとして閉じる。
        ledger = open_items.load(self.history)
        put(self.history / 'search-cycle' / open_items.FILE, {**ledger, 'open': [{'key': 'editorial', 'title': '旧項目', 'owner': 'manual', 'first_seen': 'x'}]})
        self.open()
        self.assertEqual(self.resolution('editorial'), 'carried')

    def test_editorial_candidate_shows_who_moves_it_and_is_listed_once(self):
        saved = {'status': 'ready', 'detail': '検収済み', 'observed_at': '2026-12-24T08:00:00+09:00', 'input_version': 'v1'}
        path = self.history / 'search-cycle/2026-12-24/editorial/status.json'
        both = ['codex', 'claude']
        for decision, reviewed, owner in (('existing_faq', both, 'auto'), ('existing_faq', ['codex'], 'manual'), ('new_faq', both, 'owner'), ('article', both, 'manual')):
            with self.subTest(decision=decision, reviewed=reviewed):
                put(path, {**saved, 'reviewed_by': reviewed, 'proposal': {'decision': decision}})
                self.assertEqual(self.open()['editorial:2026-12-24']['owner'], owner)
        # 補足文の改善が始まったら、同じ候補を2件に分けず、今の状態を1件で示す。
        put(path, {**saved, 'reviewed_by': both, 'proposal': {'decision': 'existing_faq'}})
        interview = owner_interview.request(self.history, 'daily-copy', '/faq/', '確認', {'change': 'faq'}, questions={'decision': '変えてよいですか。'})
        put(self.history / 'improvements/2026-12-24-07/status.json', {
            'status': 'pending', 'detail': '本人の確認が必要です。', 'path': '/faq/', 'recommendation_id': 'editorial-2026-12-24',
            'recorded_at': '2026-12-24T08:10:00+09:00', 'interview_id': interview['id']})
        rows = {key: row for key, row in self.open().items() if 'editorial' in key}
        self.assertEqual({key: (row['owner'], row['detail']) for key, row in rows.items()}, {'editorial:2026-12-24': ('owner', '本人の確認が必要です。')})

    def test_improvement_is_done_only_after_production_verification(self):
        self.round(7, status='ok', finished_at='x')
        self.evaluation(7, status='updated')
        status = self.history / 'improvements/2026-12-24-07/status.json'
        item = {'cycle_id': '2026-12-24-07', 'recommendation_id': 'ctr-1', 'path': '/services/', 'recorded_at': '2026-12-24T08:00:00+09:00'}
        release = self.history / 'releases/2026-12-24-07-daily.json'
        for state, resolution in (({'status': 'submitted'}, 'carried'),
                                  ({'status': 'published', 'admin_synced': True, 'verified_at': '2026-12-24T08:30:00+09:00'}, 'done')):
            with self.subTest(resolution=resolution):
                put(status, {**item, 'status': 'pending', 'detail': '判断待ち'})
                self.assertIn('improvement:ctr-1', self.open())
                put(status, {**item, 'status': 'updated'})
                put(release, state)
                self.assertNotIn('improvement:ctr-1', self.open())
                self.assertEqual(self.resolution('improvement:ctr-1'), resolution)

    def test_lost_records_are_not_reported_as_done(self):
        self.round(7, status='ok', finished_at='x')
        self.evaluation(7, status='skipped')
        editorial = self.history / 'search-cycle/2026-12-24/editorial/status.json'
        put(editorial, {'status': 'failed', 'detail': '取得できない'})
        put(self.history / 'improvements/2026-12-24-07/candidates.json', {'recorded_at': '2026-12-24T08:00:00+09:00', 'candidates': [
            {'id': 'a', 'path': '/', 'blocked': 'recent', 'until': '2026-12-25'}]})
        self.assertLessEqual({'editorial:2026-12-24', 'waiting:recent'}, set(self.open()))
        editorial.unlink()
        put(self.history / 'improvements/2026-12-24-13/candidates.json', {'recorded_at': '2026-12-24T14:00:00+09:00', 'candidates': []})
        self.assertEqual(self.open(), {})
        self.assertEqual(self.resolution('editorial:2026-12-24'), 'withdrawn')
        self.assertEqual(self.resolution('waiting:recent'), 'withdrawn')

    def test_reopened_evaluation_is_visible_and_unpublished_page_shows_why_it_waits(self):
        self.round(7, status='ok', finished_at='x')
        self.evaluation(7, status='pending', recommendation_id=None, detail='取り直した観測が増えたため、もう一度評価します。')
        put(self.history / 'improvements/2026-12-24-07/status.json', {'status': 'skipped', 'recommendation_id': 'ctr-1', 'path': '/', 'recorded_at': MORNING.isoformat()})
        put(self.history / 'improvements/2026-12-24-07/candidates.json', {'recorded_at': MORNING.isoformat(), 'candidates': [{'id': 'a', 'path': '/', 'blocked': 'unpublished'}]})
        rows = self.open()
        self.assertIn('取り直した観測', rows['evaluation:2026-12-24-07']['detail'])
        self.assertEqual((rows['waiting:unpublished']['owner'], rows['waiting:unpublished']['title']), ('auto', '前の変更の公開待ち'))

    def test_failed_resume_counts_as_a_check_and_settled_release_is_not_reported_as_done(self):
        self.round(7, status='ok', finished_at='x')
        self.evaluation(7, status='skipped')
        path = self.history / 'releases/2026-12-24-07-daily.json'
        put(path, {'status': 'pending', 'detail': '接続待ち'})
        self.assertEqual(self.open()['release:2026-12-24-07']['attempts'], 1)
        put(path, {'status': 'pending', 'detail': '公開を再開できませんでした', 'failed_at': MORNING.isoformat()})
        row = self.open()['release:2026-12-24-07']
        self.assertEqual((row['attempts'], row['detail'], row['owner']), (2, '公開を再開できませんでした', 'auto'))
        # 同じ検査に続けて落ちた公開は、待っても進まないため手動に切り替える。
        for count, owner in ((open_items.CHECK_LIMIT - 1, 'auto'), (open_items.CHECK_LIMIT, 'manual')):
            put(path, {'status': 'pending', 'detail': 'x', 'check_failures': {'reason': 'x', 'count': count}})
            self.assertEqual(self.open()['release:2026-12-24-07']['owner'], owner)
        put(path, {'status': 'pending', 'resolution': {'status': 'no_unpublished_changes'}})
        self.assertNotIn('release:2026-12-24-07', self.open())
        self.assertEqual(self.resolution('release:2026-12-24-07'), 'withdrawn')

    def test_unreadable_release_is_reported_instead_of_hidden(self):
        path = self.history / 'releases/2026-12-24-07-daily.json'
        path.parent.mkdir(parents=True)
        path.write_text('{')
        item = self.open()['release:2026-12-24-07']
        # 読めない記録は、待っても進まない。
        self.assertEqual((item['owner'], item['reason_code']), ('manual', 'unreadable'))
        put(path, {'status': 'published', 'admin_synced': True})
        self.assertNotIn('release:2026-12-24-07', self.open())
        self.assertEqual(self.resolution('release:2026-12-24-07'), 'done')

    def test_stopped_release_names_the_action_for_its_stage_and_a_replaced_one_ends(self):
        path, key = self.history / 'releases/2026-12-24-07-daily.json', 'release:2026-12-24-07'
        stopped = {'detail': '手動の対応が必要です。', 'check_failures': {'reason': 'x', 'count': open_items.CHECK_LIMIT}}
        for stage, action in (({'status': 'awaiting_push'}, '送信できない理由'), ({'status': 'submitted', 'pr': 'p'}, 'PRを閉じる'),
                              ({'status': 'submitted', 'pr': 'p', 'mergedAt': MORNING.isoformat()}, '統合済み')):
            with self.subTest(action=action):
                put(path, {**stopped, **stage})
                item = self.open()[key]
                self.assertEqual(item['owner'], 'manual')
                self.assertIn(action, item['next_action'])
        put(path, {'status': 'submitted', 'resolution': {'status': open_items.SUPERSEDED}})
        self.assertNotIn(key, self.open())
        self.assertEqual(open_items.RESOLUTIONS[self.resolution(key)], '後の編集で置き換え')

    def test_each_workspace_is_its_own_item_until_that_one_is_cleared(self):
        def workspace(name, status, **fields):
            put(self.history / f'search-cycle/workspace-{name}.json', {'status': status, 'checkout': name, 'recorded_at': '2026-12-24T07:10:00+09:00', **fields})
        for name in ('daily-site', 'readings'):
            workspace(name, 'blocked', detail='一致しない変更があります', changes=['M a.json'])
        rows = self.open()
        item = rows['workspace:daily-site']
        self.assertEqual((item['owner'], item['title'], item['detail']), ('manual', '作業場所（daily-site）に出どころ不明の変更があり反映が止まっている', '一致しない変更があります（M a.json）'))
        # 片方が直っても、もう片方の停止は残す。
        workspace('daily-site', 'clear')
        self.assertEqual({key for key in self.open() if key.startswith('workspace')}, {'workspace:readings'})
        self.assertEqual(self.resolution('workspace:daily-site'), 'done')

    def test_rounds_missed_while_the_mac_was_stopped_are_counted_from_the_last_ledger(self):
        now = datetime(2027, 1, 20, 9, tzinfo=JST)
        def missed(stopped):
            saved = {} if stopped is None else {'updated_at': (now - timedelta(days=stopped)).isoformat()}
            put(self.history / 'search-cycle' / open_items.FILE, saved)
            self.open(now)
            return {(row['date'], row['slot']) for row in open_items.load(self.history)['missed']}
        def rounds(days):
            """days 日前から、最新の回（20日の7時）の前まで。"""
            return {(str((now - timedelta(days=day)).date()), hour) for day in range(1, days + 1) for hour in (7, 13, 19)}
        for stopped, days in ((None, 2), (0, 2), (5, 5), (30, open_items.MISSED_DAYS)):
            with self.subTest(stopped=stopped):
                self.assertEqual(missed(stopped), rounds(days))
        # 再試行の対象は最新の回だけ。止まる前の観測は、古くなった結果として評価へ引き継がない。
        put(self.history / 'aio/intraday/2027-01-15/07/status.json', {'status': 'ok', 'finished_at': 'x'})
        put(self.history / 'search-cycle' / open_items.FILE, {'updated_at': (now - timedelta(days=5)).isoformat()})
        self.assertEqual({key for key in self.open(now) if key.split(':')[0] in ('round', 'evaluation')}, {'round:2027-01-20-07'})
        self.assertNotIn(('2027-01-15', 7), {(row['date'], row['slot']) for row in open_items.load(self.history)['missed']})


if __name__ == '__main__':
    unittest.main()
