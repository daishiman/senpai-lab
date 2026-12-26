from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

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
        # 次の回の観測が終わっただけでは、過ぎた回の評価を引き継いだことにしない。
        self.round(19, status='ok', finished_at='2026-12-24T19:20:00+09:00')
        self.assertEqual(set(self.open(MORNING.replace(hour=20))), {'evaluation:2026-12-24-13', 'evaluation:2026-12-24-19'})

    def test_passed_evaluation_is_carried_only_by_a_conclusion_that_used_its_results(self):
        evening, key = MORNING.replace(hour=20), 'evaluation:2026-12-24-13'
        self.round(7, status='ok', finished_at='x')
        self.evaluation(7, status='skipped')
        own, other = ({'date': '2026-12-24', 'slot': hour, 'status': 'ok'} for hour in (13, 19))
        old = [{'slot': 19, 'status': 'ok'}]
        # (19時の評価, 13時が残るか, 13時を外した理由)
        for name, later, stays in (('入力に含めて結論', dict(status='skipped', rounds=[own, other]), False), ('入力に含めない', dict(status='skipped', rounds=[other]), True),
                                   ('読めない状態で含めた', dict(status='skipped', rounds=[{**own, 'status': 'running'}, other]), True),
                                   ('含めたが判断待ち', dict(status='pending', rounds=[own, other]), True), ('改善候補を選んだだけ', dict(status='pending', recommendation_id='ctr-1', rounds=[own, other]), True),
                                   ('候補の処理に失敗', dict(status='failed', recommendation_id='ctr-1', rounds=[own, other]), True),
                                   ('入力の回が分からない過去の記録', dict(status='skipped', rounds=old), False), ('過去の判断待ち', dict(status='pending', rounds=old), True)):
            with self.subTest(name=name):
                (self.history / 'search-cycle/2026-12-24/rounds/19/status.json').unlink(missing_ok=True)
                self.round(13, status='ok', finished_at='x')
                self.round(19, status='ok', finished_at='x')
                self.assertIn(key, self.open(evening))
                self.evaluation(19, **later)
                self.assertEqual(key in self.open(evening), stays)
                self.assertEqual(('2026-12-24', 13) in {(str(day), hour) for day, hour in open_items.unjudged_rounds(self.history, evening)}, stays)
                if not stays:
                    self.assertEqual(self.resolution(key), 'carried')
        # 日をまたいでも残し、翌日の評価の入力に入ったら閉じる。日付のない過去の記録は、翌日の回が引き継いだとはみなさない。
        self.evaluation(19, status='skipped', rounds=[other])
        tomorrow, following = evening + timedelta(days=1), self.history / 'search-cycle/2026-12-25/rounds/07/status.json'
        for rounds, stays in ((old, True), ([own], False)):
            put(following, {'status': 'skipped', 'rounds': rounds})
            self.assertEqual(key in self.open(tomorrow), stays)
        # どの評価にも入らないまま引き継ぐ日数を過ぎた回は、引き継いだとも完了したとも記録しない。
        put(following, {'status': 'skipped', 'rounds': old})
        self.assertIn(key, self.open(evening + timedelta(days=open_items.RECENT_DAYS)))
        self.assertNotIn(key, self.open(evening + timedelta(days=open_items.RECENT_DAYS + 1)))
        self.assertEqual(self.resolution(key), 'expired')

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
        self.assertEqual(set(self.open()), {'evaluation:2026-12-24-07', 'improvement:ctr-1'})
        self.evaluation(7, status='rejected', recommendation_id='ctr-1')
        put(status, {**item, 'status': 'rejected'})
        self.assertEqual(self.open(), {})
        self.assertEqual(self.resolution('improvement:ctr-1'), 'done')

    def test_candidate_that_left_the_list_is_closed_only_with_a_recorded_reason(self):
        self.round(7, status='ok', finished_at='x')
        self.evaluation(7, status='skipped')
        put(self.history / 'improvements/2026-12-24-07/status.json',
            {'recommendation_id': 'ctr-1', 'path': '/services/', 'status': 'pending', 'detail': '判断待ち', 'recorded_at': '2026-12-24T08:00:00+09:00'})
        def listed(at, **fields):
            put(self.history / 'improvements/2026-12-24-13/candidates.json', {'recorded_at': f'2026-12-24T{at}:00:00+09:00', 'candidates': [], **fields})
            return 'improvement:ctr-1' in self.open()
        self.assertTrue(listed('14'))
        # 判断待ちになる前の理由は使わない。
        self.assertTrue(listed('07', gone=[{'id': 'ctr-1', 'reason': '対象外'}]))
        self.assertTrue(listed('14', gone=[{'id': 'ctr-2', 'reason': '対象外'}]))
        self.assertFalse(listed('14', gone=[{'id': 'ctr-1', 'reason': '同じページの候補 aio-Q1 へ統合', 'merged': 'aio-Q1'}]))
        self.assertEqual(self.resolution('improvement:ctr-1'), 'carried')
        # 候補に戻れば、また残りに載る。
        self.assertTrue(listed('15', candidates=[{'id': 'ctr-1', 'path': '/services/', 'blocked': None}], gone=[]))
        self.assertFalse(listed('15', gone=[{'id': 'ctr-1', 'reason': '対象外'}]))
        self.assertEqual(self.resolution('improvement:ctr-1'), 'withdrawn')

    def test_unfinished_brand_answers_stay_open_by_day_until_they_are_judged(self):
        def report(day, **fields):
            put(self.history / f'aio/brand-service-review/2026-12-{day}/status.json', {'basis_version': 'b', **fields})
        def days(now=MORNING):
            return {key for key in self.open(now) if key.startswith('brand-review')}
        rows = lambda *names: [{'observation_id': name, 'checks': []} for name in names]
        for day, name in ((20, 'a'), (21, 'b'), (22, 'c')):
            report(day, status='pending', detail='回答評価：失敗', observation_ids=[name])
        report(23, status='reviewed', rows=rows('z'))
        self.assertEqual(days(), {'brand-review:2026-12-20', 'brand-review:2026-12-21', 'brand-review:2026-12-22'})
        report(21, status='reviewed', rows=rows('b'))
        # 別の日の評価が同じ回答を判断していれば、その日へ引き継いだことにする。基準が違う評価は使わない。
        report(23, status='reviewed', rows=rows('c'), basis_version='old')
        self.assertEqual(days(), {'brand-review:2026-12-20', 'brand-review:2026-12-22'})
        report(23, status='reviewed', rows=rows('c'))
        self.assertEqual(days(), {'brand-review:2026-12-20'})
        self.assertEqual([self.resolution(f'brand-review:2026-12-{day}') for day in (21, 22)], ['done', 'carried'])
        self.assertEqual(days(MORNING + timedelta(days=open_items.MISSED_DAYS - 4)), {'brand-review:2026-12-20'})
        self.assertEqual(days(MORNING + timedelta(days=open_items.MISSED_DAYS - 3)), set())
        self.assertEqual(self.resolution('brand-review:2026-12-20'), 'expired')

    def test_all_missing_and_quota_do_not_indicate_no_listings_or_immediate_retry(self):
        self.round(7, status='partial', provider_questions={'grok-web': ['Q1']}, missing={'grok-web': ['Q1']},
                   failures={'grok-web-Q1': '利用枠の上限に達しました'})
        result = self.open()['round:2026-12-24-07']
        self.assertIn('全件未取得', result['title'])
        self.assertIn('再試行は終了', result['next_action'])
        self.round(7, status='partial', attempt_count=3, failures={'google': '一時的な失敗'})
        self.assertIn('再試行は終了', self.open()['round:2026-12-24-07']['next_action'])

    def test_shared_chrome_issue_keeps_quota_and_other_actions_separate(self):
        from chrome_observation import UNREACHABLE
        rows = [{'provider': name, 'observed': 0, 'planned': 1} for name in ('google', 'bing', 'grok-web')]
        run = dict(date='2026-12-24', slot=7, finished_at=MORNING.isoformat(), providers=rows,
                   failures={'google': UNREACHABLE, 'bing': UNREACHABLE, 'grok-web': '利用枠の上限に達しました'})
        connection_state.update(self.history, [run], MORNING)
        tasks = open_items._connections(self.history, MORNING)
        self.assertEqual(set(tasks), {'connection:work-chrome', 'connection:grok-web'})
        self.assertEqual(tasks['connection:work-chrome']['owner'], 'owner')
        self.assertEqual(tasks['connection:grok-web']['owner'], 'wait')
        self.assertIn('他の媒体', tasks['connection:grok-web']['next_action'])

    def test_chrome_reconnection_requires_recent_response_matching_the_installed_version(self):
        from unittest.mock import patch
        import monitor_common
        base = self.history / 'local'
        history = base / 'daily-site/knowledge/local'
        folder = base / 'chrome-observation'
        with patch.object(monitor_common, 'PRIVATE', base):
            for seconds, version, expected in ((15, 'v2', True), (20, 'v1', False), (100, 'v2', False), (-1, 'v2', False)):
                put(folder / 'heartbeat.json', {'at': MORNING.timestamp() - seconds, 'build': version})
                with patch('chrome_observation.required_build', return_value='v2'):
                    self.assertEqual(open_items._chrome_reconnected(history, (MORNING-timedelta(minutes=5)).isoformat(), MORNING), expected)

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
                           ({'status': 'pending', 'pending_reason': open_items.AI_WAIT, 'attempts': 2}, 'auto'), ({'status': 'pending', 'pending_reason': open_items.AI_WAIT, 'attempts': 3}, 'owner'),
                           ({'status': 'rejected'}, 'owner'), ({'status': 'updated'}, 'auto')):
            put(status, {**row, 'detail': '結果', 'interview_id': record['id'], 'recorded_at': later})
            self.assertEqual(self.open()[key]['owner'], owner, row)
        release = {'status': 'submitted', 'interview_authorizations': {'a': {'interview_id': record['id']}}}
        put(self.history / 'releases/2026-12-27.json', release)
        self.assertIn(key, self.open())
        path = self.history / 'releases/2026-12-27.json'
        # 統合しただけでは終えず、公開の状態を原稿の1件に示す。
        release.update(files={'a': 'b'}, detail='本番反映の確認待ち', mergedAt='2026-12-27T00:00:00Z', verified_at=None)
        put(path, release)
        rows = self.open()
        self.assertEqual((rows[key]['title'], rows[key]['detail'], rows[key]['owner']), ('読みもの（2026-12-24）の公開', '本番反映の確認待ち', 'auto'))
        self.assertNotIn('release:reading-2026-12-27', rows)
        put(path, {**release, 'check_failures': {'reason': 'x', 'count': open_items.CHECK_LIMIT}})
        self.assertEqual(self.open()[key]['owner'], 'manual')
        # PRを閉じて終えた原稿は、公開済みにせず本人へ戻す。
        put(path, {**release, 'mergedAt': None, 'detail': 'PRが閉じられました', 'resolution': {'status': 'pull_request_closed', 'checked_at': later}})
        row = self.open()[key]
        self.assertEqual((row['owner'], row['detail']), ('owner', 'PRが閉じられました'))
        for ended, expected in (({'verified_at': '2026-12-27T00:10:00Z'}, 'done'), ({'resolution': {'status': 'merged_manually', 'checked_at': later}}, 'merged_manually')):
            put(path, release)
            self.assertIn(key, self.open())
            put(path, {**release, **ended})
            self.assertNotIn(key, self.open())
            self.assertEqual(self.resolution(key), expected)
        # 本番との照合を始める前の統合済みの記録は、完了として読む。
        put(path, release)
        self.assertIn(key, self.open())
        put(path, {name: value for name, value in release.items() if name != 'verified_at'})
        self.assertNotIn(key, self.open())
        self.assertEqual(self.resolution(key), 'done')

    def test_a_reading_waiting_for_both_ai_stays_until_it_is_judged(self):
        path, key = self.history / 'readings/2026-12-24/status.json', 'reading:2026-12-24'
        waiting = {'status': 'pending', 'pending_reason': open_items.AI_WAIT, 'detail': '判断が分かれました', 'interview_id': 'a' * 64, 'recorded_at': '2026-12-24T08:30:00+09:00'}
        for attempts, owner in ((1, 'auto'), (open_items.article_queue.ATTEMPTS, 'owner')):
            put(path, {**waiting, 'attempts': attempts})
            row = self.open()[key]
            self.assertEqual((row['owner'], row['detail']), (owner, '判断が分かれました'))
        put(path, {**waiting, 'status': 'rejected', 'pending_reason': None})
        self.assertNotIn(key, self.open())
        self.assertEqual(self.resolution(key), 'done')
        put(path, waiting)
        self.assertIn(key, self.open())
        put(path, {**waiting, 'pending_reason': None})
        self.assertNotIn(key, self.open())
        self.assertEqual(self.resolution(key), 'withdrawn')

    def test_unread_and_unstarted_readings_stay_until_a_later_period_takes_them_over(self):
        def status(day, **fields):
            put(self.history / f'readings/2026-12-{day}/status.json', {'recorded_at': f'2026-12-{day}T08:10:00+09:00', **fields})
        unread = {'status': 'failed', 'pending_reason': open_items.article_queue.SOURCE_WAIT, 'detail': '取得できない'}
        key, now = 'reading:2026-12-24', MORNING.replace(day=31)
        status(24, **unread, attempts=1)
        self.assertEqual(self.open()[key]['owner'], 'auto')
        # 始めないまま次の期間に入った期間も示す。まだ予定日の続きにある今の期間は、待ちに数えない。
        rows = self.open(now)
        self.assertEqual((rows['reading:2026-12-27']['reason_code'], 'reading:2026-12-30' in rows), ('not-started', False))
        status(24, **unread, attempts=open_items.article_queue.ATTEMPTS)
        self.assertEqual(self.open(now)[key]['owner'], 'manual')
        status(27, status='skipped')

        def read(medium, day):
            return {'medium': medium, 'publishedAt': f'2026-12-{day}T09:00:00+09:00'}
        sources, reached = self.history / 'readings/2026-12-27/sources.json', [read('youtube', 25), read('youtube', 20), read('note', 20)]
        # 後の期間の記録があるだけでは閉じない。対象の期間（21〜23日）より前の投稿まで、どの媒体も漏れなく読めたときだけ引き継ぐ。
        for name, record in (('取得前の見送り', None), ('取得漏れの記録がない', {'sources': reached}), ('未取得の媒体がある', {'sources': reached, 'missing': [{'medium': 'note', 'reason': '公開フィード未取得'}]}),
                             ('件数の上限で対象の期間の途中まで', {'sources': [*reached[:2], read('note', 21)], 'missing': []}), ('対象の期間まで届かない媒体がある', {'sources': reached[:2], 'missing': []}),
                             ('日付がない', {'sources': [{'medium': 'youtube'}, {'medium': 'note'}], 'missing': []})):
            with self.subTest(name=name):
                if record:
                    put(sources, record)
                self.assertEqual({name: row['owner'] for name, row in self.open(now).items() if name.startswith('reading:')}, {key: 'manual'})
        put(sources, {'sources': reached, 'missing': []})
        rows = self.open(now)
        self.assertFalse([name for name in rows if name.startswith('reading:')])
        self.assertEqual((self.resolution(key), self.resolution('reading:2026-12-27')), ('carried', 'done'))

    def test_a_reading_release_is_tracked_like_a_daily_one(self):
        path, key = self.history / 'releases/2026-12-24.json', 'release:reading-2026-12-24'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{')
        self.assertEqual(self.open()[key]['owner'], 'manual')
        record = {'status': 'submitted', 'date': '2026-12-24', 'pr': 'p', 'files': {'a': 'b'}}
        put(path, record)
        row = self.open()[key]
        self.assertEqual((row['title'], row['owner']), ('2026-12-24 の読みものの公開', 'auto'))
        put(path, {**record, 'check_failures': {'reason': 'x', 'count': open_items.CHECK_LIMIT}})
        self.assertEqual(self.open()[key]['owner'], 'manual')
        put(path, {**record, 'resolution': {'status': 'pull_request_closed'}})
        self.assertNotIn(key, self.open())
        self.assertEqual(self.resolution(key), 'withdrawn')
        # 変更ファイルの一覧がない過去の記録は、止まっていなければ出さない。
        put(path, {'status': 'submitted', 'branch': 'feat/weekly-2026-12-24'})
        self.assertNotIn(key, self.open())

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

    def editorial(self, day, status, sources=None, **row):
        listed = {} if sources is None else {'sources': [{'key': key, 'textHash': text} for key, text in sources.items()]}
        reviewed = [{'key': key, 'textHash': text} for key, text in row.pop('reviewed', {}).items()]
        # 独立した検収の不合格は、その判断を記録に残す。機械検査の不合格には判断がない。
        row = {**({'review': {'passed': False, 'reason': '言い過ぎ'}} if status == 'rejected' else {}), **row}
        put(self.history / f'search-cycle/2026-12-{day}/editorial/status.json',
            {'status': status, 'observed_at': f'2026-12-{day}T08:00:00+09:00', 'source_status': 'complete', 'reviewed_sources': reviewed, **listed, **row})

    def editorial_keys(self):
        return {key for key in self.open() if key.startswith('editorial')}

    def test_new_feed_snapshot_does_not_mark_an_earlier_proposal_as_published(self):
        self.editorial(24, 'ready', {'note:a': 'v1'}, source_status='partial')
        file = self.history / 'search-cycle/2026-12-24/editorial/snapshot.json'
        for at, expected in (('07:00', 'partial'), ('08:30', 'recovered'), ('10:00', 'partial')):
            put(file, {'status': 'complete', 'observed_at': f'2026-12-24T{at}:00+09:00', 'sources': [{'key': 'youtube:b'}]})
            items = self.open()
            self.assertEqual(items['editorial-sources:unread']['reason_code'], expected)
            self.assertIn('editorial:2026-12-24', items)

    def test_unfinished_sources_are_closed_only_by_their_own_judgment_or_removal(self):
        first, both = {'a': 'v1'}, {'a': 'v1', 'b': 'v1'}
        # (後の日の記録, 残るか, 外した理由)。どの日も、取得は完全に終わっている。
        cases = {'別の原典だけを採用': (dict(status='ready', sources=both, reviewed={'b': 'v1'}), True, None),
                 '同じ原典を採用': (dict(status='published', sources=both, reviewed={'a': 'v1'}), False, 'carried'),
                 '見送り': (dict(status='skipped', sources=both), False, 'carried'),
                 '新しい版を判断': (dict(status='rejected', sources={'a': 'v2'}), False, 'carried'),
                 '前の版の確認だけが残る': (dict(status='published', sources={'a': 'v2', 'b': 'v1'}, reviewed={'a': 'v0', 'b': 'v1'}), True, None),
                 '一覧から消えた': (dict(status='rejected', sources={'b': 'v1'}), False, 'withdrawn'),
                 '形式を確認できない': (dict(status='rejected', sources={'b': 'v1'}, invalid_sources=[{'key': 'a'}]), True, None),
                 '一部だけ取得した日にない': (dict(status='rejected', sources={'b': 'v1'}, source_status='partial'), True, None)}
        for name, (later, stays, resolution) in cases.items():
            with self.subTest(name=name):
                (self.history / 'search-cycle/2026-12-23/editorial/status.json').unlink(missing_ok=True)
                self.editorial(22, 'failed', first)
                self.assertEqual(self.editorial_keys(), {'editorial:2026-12-22'})
                self.editorial(23, **later)
                self.assertEqual('editorial:2026-12-22' in self.editorial_keys(), stays)
                if not stays:
                    self.assertEqual(self.resolution('editorial:2026-12-22'), resolution)

    def test_machine_rejection_keeps_every_unjudged_source_until_a_later_day_judges_it(self):
        self.editorial(21, 'failed', {'a': 'v1'})
        self.editorial(22, 'rejected', {'a': 'v1', 'b': 'v1'}, review=None, detail='編集候補の機械検査不合格')
        self.assertEqual(self.editorial_keys(), {'editorial:2026-12-22'})
        self.assertIn('翌日の照合', self.open()['editorial:2026-12-22']['next_action'])
        # 前の日の原典だけを判断した日が続いても、その日に初めて届いた原典を残す。
        self.editorial(23, 'published', {'a': 'v1', 'b': 'v1'}, reviewed={'a': 'v1'})
        self.assertEqual(self.editorial_keys(), {'editorial:2026-12-22'})
        self.editorial(24, 'skipped', {'a': 'v1', 'b': 'v1'})
        self.assertEqual(self.editorial_keys(), set())
        self.assertEqual(self.resolution('editorial:2026-12-22'), 'carried')

    def test_the_same_unfinished_source_is_one_item_and_reopens_if_the_later_day_chose_another(self):
        self.editorial(21, 'failed', {'a': 'v1'})
        self.editorial(22, 'pending', {'a': 'v1', 'b': 'v1'})
        self.assertEqual(self.editorial_keys(), {'editorial:2026-12-22'})
        # 引き継いだ日がほかの原典だけを採用したら、前の日の1件に戻す。
        self.editorial(22, 'published', {'a': 'v1', 'b': 'v1'}, reviewed={'b': 'v1'})
        self.assertEqual(self.editorial_keys(), {'editorial:2026-12-21'})

    def test_partly_collected_day_stays_open_until_a_complete_one(self):
        self.editorial(23, 'skipped', {'a': 'v1'}, source_status='partial')
        self.assertEqual(self.editorial_keys(), {'editorial-sources:unread'})
        # 照合が終わっていない日は、その日の1件だけで示す。
        self.editorial(24, 'pending', {'a': 'v1'}, source_status='partial', reviewed={'a': 'v1'})
        self.assertEqual(self.editorial_keys(), {'editorial:2026-12-24'})
        self.assertEqual(self.resolution('editorial-sources:unread'), 'carried')
        self.editorial(24, 'skipped', {'a': 'v1'}, source_status='partial')
        self.assertEqual(self.editorial_keys(), {'editorial-sources:unread'})
        self.editorial(24, 'skipped', {'a': 'v1'})
        self.assertEqual(self.editorial_keys(), set())
        self.assertEqual(self.resolution('editorial-sources:unread'), 'done')

    def test_supplement_whose_source_was_changed_or_removed_is_neither_a_candidate_nor_open(self):
        proposal = {'decision': 'existing_faq', 'path': '/faq/', 'faq_id': 'scope', 'question': '何を頼めますか？', 'gap': '不足', 'proposal': '補足'}
        def source(key, day, text='v1', medium='note'):
            return {'key': key, 'medium': medium, 'publishedAt': f'2026-12-{day}T07:00:00+09:00', 'textHash': text, 'title': '題名', 'url': f'https://note.com/{key}', 'quote': '抜粋'}
        own = source('a', 20)
        self.editorial(22, 'ready', {'a': 'v1'}, input_version='v', reviewed={'a': 'v1'}, reviewed_by=['codex', 'claude'], proposal=proposal, evidence=[own])
        def found(sources, status='complete'):
            put(self.history / 'search-cycle/2026-12-23/editorial/snapshot.json', {'status': status, 'sources': sources})
            keys, candidates = self.editorial_keys(), open_items.faq_supplements(self.history)
            # 候補の選び方と台帳は、いつも同じ判定になる。
            self.assertEqual('editorial:2026-12-22' in keys, bool(candidates))
            return bool(candidates)
        older, newer = source('b', 18), source('c', 22)
        for name, sources, status, stays in (('そのまま', [own, older], 'complete', True), ('本文が変わった', [source('a', 20, 'v2'), older], 'complete', False),
                                             ('もっと古い発信はあるのに消えた', [newer, older], 'complete', False), ('新しい発信に押し出された', [newer], 'complete', True),
                                             ('ほかの媒体だけが古い', [newer, source('d', 18, medium='youtube')], 'complete', True), ('一部だけ取得', [newer, older], 'partial', True)):
            with self.subTest(name=name):
                self.assertEqual(found(sources, status), stays)
                if not stays:
                    self.assertEqual(self.resolution('editorial:2026-12-22'), 'withdrawn')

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

    def test_a_new_rereview_wait_is_not_hidden_by_the_improvement_of_the_former_decision(self):
        name = '2026-12-24-07'
        put(self.history / f'improvements/{name}/status.json', {'cycle_id': name, 'recommendation_id': 'ctr-1', 'path': '/services/', 'status': 'updated', 'after': {'description': '後'}})
        put(self.history / 'improvements/2026-12-24-13/candidates.json', {'recorded_at': '2026-12-24T13:20:00+09:00', 'candidates': [{'id': f'rereview-{name}', 'path': '/services/', 'blocked': None}]})
        review = {'status': 'done', 'decision': 'revisit', 'observation_version': 'v2', 'reasons': {'codex': '合わない'}, 'recorded_at': '2026-12-24T13:00:00+09:00'}
        waiting = {**review, 'status': 'pending', 'waiting': {'version': 'v3', 'detail': '再検討を待ちます。', 'recorded_at': '2026-12-24T14:00:00+09:00', 'reason': 'pending'}}
        def shown(review, **fields):
            put(self.history / f'improvements/{name}/rereview.json', review)
            put(self.history / 'improvements/2026-12-24-13/status.json', {'recommendation_id': f'rereview-{name}', 'path': '/services/', 'status': 'pending', 'detail': '見直し案の判断待ち', 'recorded_at': '2026-12-24T13:10:00+09:00', **fields})
            rows = {key: row for key, row in self.open().items() if name in key and 'rereview' in key}
            self.assertEqual(set(rows), {f'rereview:{name}'})
            return tuple(rows[f'rereview:{name}'][key] for key in ('owner', 'detail', 'reason_code'))
        self.assertEqual(shown(review), ('auto', '見直し案の判断待ち', 'pending'))
        self.assertEqual(len(open_items.rereviews(self.history)), 1)
        self.assertEqual(shown(waiting), ('auto', '再検討を待ちます。', 'pending'))
        self.assertEqual(open_items.rereviews(self.history), [])
        # 本人の答えを待つ文は、判断待ちと同じ1件に残す。
        asked = owner_interview.request(self.history, 'daily-copy', '/services/', '確認', {'change': 'title-description'}, questions={'decision': '変えてよいですか。'})
        self.assertEqual(shown(waiting, interview_id=asked['id']), ('owner', '再検討を待ちます。見直し案の判断待ち', 'pending'))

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
        for ended, label in (('superseded', '後の編集で置き換え'), ('merged_manually', '手動で統合')):
            with self.subTest(ended=ended):
                put(path, {**stopped, 'status': 'submitted'})
                self.assertIn(key, self.open())
                put(path, {'status': 'submitted', 'resolution': {'status': ended}})
                self.assertNotIn(key, self.open())
                self.assertEqual(open_items.RESOLUTIONS[self.resolution(key)], label)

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
        # 画面の自動検索を続けていた場合の数え方を、止める前の日程に戻して確かめる。
        for name in ('search_hours', 'review_hours'):
            self.enterContext(patch.object(open_items, name, return_value=(7, 13, 19)))
        self.enterContext(patch.object(open_items, 'SCREEN_SEARCH_STOP', datetime.max))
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

    def test_after_the_search_stopped_only_the_latest_daily_review_stays_open(self):
        self.connection()
        put(self.history / 'aio/intraday/2026-12-26/13/status.json', {'status': 'partial', 'finished_at': 'x', 'missing': {'bing': ['S1']}})
        put(self.history / 'search-cycle/2026-12-26/rounds/13/status.json', {'status': 'skipped'})
        def rows(now):
            return {key for key in self.open(now) if key.split(':')[0] in ('round', 'evaluation', 'connection')}
        # 最後の検索の欠測は記録に残すが、取り直しや媒体の接続の復旧は待たない。
        self.assertEqual(rows(datetime(2026, 12, 27, 10, tzinfo=JST)), set())
        self.assertIn(('2026-12-26', 13), {(row['date'], row['slot']) for row in open_items.load(self.history)['missed']})
        self.assertEqual(rows(datetime(2026, 12, 27, 11, 5, tzinfo=JST)), {'evaluation:2026-12-27-11'})
        # 前の日に結論が出なくても、次の日の確認が最新の集計で引き継ぐ。
        self.assertEqual(rows(datetime(2026, 12, 28, 11, 5, tzinfo=JST)), {'evaluation:2026-12-28-11'})
        self.assertEqual(self.resolution('evaluation:2026-12-27-11'), 'carried')
        put(self.history / 'search-cycle/2026-12-28/rounds/11/status.json', {'status': 'skipped'})
        self.assertEqual(rows(datetime(2026, 12, 28, 12, 30, tzinfo=JST)), set())
        self.assertFalse([row for row in open_items.load(self.history)['missed'] if row['date'] > '2026-12-26'])

    def test_a_review_waiting_for_the_owner_is_not_an_unfinished_automatic_job(self):
        asked = owner_interview.request(self.history, 'daily-copy', '/services/', '確認', {'change': 'title-description'}, questions={'decision': '変えてよいですか。'})
        now, status = datetime(2026, 12, 28, 12, 30, tzinfo=JST), self.history / 'search-cycle/2026-12-28/rounds/11/status.json'
        for fields, owner in (({'interview_id': asked['id']}, 'wait'), ({'interview_id': 'a' * 64}, 'auto'), ({}, 'auto')):
            with self.subTest(fields=fields):
                put(status, {'status': 'pending', 'detail': '判断待ち', **fields})
                self.assertEqual(self.open(now)['evaluation:2026-12-28-11']['owner'], owner)
        put(status, {'status': 'pending', 'detail': '判断待ち', 'interview_id': asked['id']})
        owner_interview.dismiss_request(self.history, asked['id'], '本人の取り下げ')
        self.assertEqual(self.open(now)['evaluation:2026-12-28-11']['owner'], 'auto')

    def test_a_reread_that_lost_its_turn_says_so(self):
        import official_signals
        from insights import recommendation_id
        for number, (kind, reason) in enumerate((('rotation', '読み直しの順番が、ほかのページより後になった'), ('unclicked', '検索の実績が、改善の条件の対象外になった'))):
            identifier = recommendation_id({'scope': official_signals.SCOPE, 'kind': kind, 'path': '/services/'})
            self.assertTrue(identifier.startswith(f'{official_signals.SCOPE}-'))
            with self.subTest(kind=kind), patch.object(official_signals, 'latest', return_value={'date': '2026-12-29'}):
                put(self.history / f'improvements/2026-12-{27 + number}-11/status.json', {'status': 'pending', 'path': '/services/',
                    'recommendation_id': identifier, 'recorded_at': f'2026-12-{27 + number}T11:10:00+09:00'})
                gone = open_items.gone_candidates(self.history, 'https://example.com', date(2026, 12, 29), {}, [])
                self.assertEqual({row['id']: row['reason'] for row in gone}[identifier], reason)


if __name__ == '__main__':
    unittest.main()
