from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
from unittest import TestCase
from review_events import record_events, candidates, resolve_review
from datetime import date, timedelta

ORIGIN = 'https://senpai-lab.com'


def stored_events(history):
    with sqlite3.connect(history / 'analytics-history.sqlite3') as db:
        return {key: json.loads(payload) for key, payload in db.execute(
            "SELECT record_key,payload_json FROM monitor_snapshots WHERE kind='admin_review_event'")}


def search_record(history, day, scope='overall'):
    folder = history / 'daily' / day
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f'{scope}.json').write_text(json.dumps({'origin': ORIGIN, 'date': day, 'limited': False, 'rows': {}}))

class ReviewEventTests(TestCase):
    def test_effect_wait_resolves_only_same_recommendation_evidence(self):
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            row = {'id': 'aio-Q305', 'automation': 'semi', 'title': '引用', 'why': '未掲載', 'evidence': []}
            record_events(history, {'recommendations': [row]}, '2026-12-22')
            waiting = {**row, 'blocked': 'recent', 'waiting': {'until': '2027-01-10', 'reason': '更新後の効果観測中'}}
            self.assertEqual(list(candidates({'recommendations': [waiting]}, '2026-12-23')), [])
            record_events(history, {'recommendations': [waiting]}, '2026-12-23')
            result = stored_events(history)['actions:aio-Q305']
            self.assertEqual(result['status'], 'resolved_review')
            self.assertIn('効果', result['detail']['resolution']['evidence'])
            record_events(history, {'recommendations': [row]}, '2027-01-10')
            self.assertEqual(stored_events(history)['actions:aio-Q305']['status'], 'pending_review')

    def test_proven_recovery_completes_only_the_observed_revision(self):
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            origin = {'origin': ORIGIN, 'end': '2026-12-19', 'system': {'configured': ['Search Console']}}
            monitor = {'id': 'monitor-failure', 'automation': 'manual', 'title': '監視', 'why': '失敗',
                       'evidence': ['独自ドメイン: HTTP 503']}
            gap = {'id': 'gap-overall', 'automation': 'semi', 'title': '欠損', 'why': '不足',
                   'review_basis': ['overall', ['2026-12-19']]}
            aio = {'id': 'aio-Q305', 'automation': 'semi', 'title': '引用', 'why': '未掲載'}
            def observed(at, status):
                return {'monitoring': {'latest': {'checked_at': at, 'checks': [
                    {'label': '独自ドメイン', 'status': status, 'detail': 'HTTP 503' if status == 'fail' else '確認'}]}}}
            data = {**origin, 'recommendations': [monitor, gap, aio], 'history': observed('2026-12-22T19:00:00+09:00', 'fail')}
            record_events(history, data, '2026-12-22')
            initial = stored_events(history)
            keys = ('system:monitor-failure', 'actions:gap-overall', 'actions:aio-Q305')
            # 候補がなくなっただけ、または点検が保留なら完了にしない。
            record_events(history, {**origin, 'recommendations': [], 'history': observed('2026-12-22T20:00:00+09:00', 'pending')}, '2026-12-22')
            self.assertTrue(all('resolution' not in stored_events(history)[key]['detail'] for key in keys))
            search_record(history, '2026-12-19')
            recovered = {**origin, 'recommendations': [], 'history': observed('2026-12-22T21:00:00+09:00', 'ok')}
            record_events(history, recovered, '2026-12-22')
            result = stored_events(history)
            for key in keys[:2]:
                self.assertEqual(result[key]['status'], 'resolved_review')
                self.assertEqual(result[key]['detail']['revision'], initial[key]['detail']['revision'])
                self.assertFalse(result[key]['detail']['active'])
                self.assertIn('確認', result[key]['detail']['resolution']['evidence'])
            self.assertNotIn('resolution', result[keys[2]]['detail'])
            record_events(history, recovered, '2026-12-22')
            self.assertEqual(stored_events(history), result)
            # 同じ監視失敗が再発しても、新しい版は未確認。完了の根拠は履歴に残る。
            record_events(history, {**origin, 'recommendations': [monitor], 'history': observed('2026-12-23T07:00:00+09:00', 'fail')}, '2026-12-23')
            reopened = stored_events(history)[keys[0]]['detail']
            self.assertTrue(reopened['active'])
            self.assertNotIn('resolution', reopened)
            self.assertNotEqual(reopened['revision'], initial[keys[0]]['detail']['revision'])
            self.assertEqual(reopened['completed_revisions'][0]['revision'], initial[keys[0]]['detail']['revision'])

    def test_owner_wait_resolves_the_failure_only_after_a_newer_run(self):
        failure = {'id': 'monitor-failure', 'automation': 'manual', 'title': '監視', 'why': '失敗',
                   'evidence': ['週次読みもの: 終了コード 1']}
        def observed(at, **check):
            return {'monitoring': {'latest': {'checked_at': at, 'checks': [{'label': '週次読みもの', 'detail': '本人の確認待ち', **check}]}}}
        owner = {'status': 'pending', 'reason': 'owner_confirmation'}
        for check, resolved in (({'status': 'pending'}, False), (owner, False),
                                ({**owner, 'evidence_at': '2026-12-24T08:00:00+09:00'}, False),
                                ({**owner, 'reason': 'cost', 'evidence_at': '2026-12-24T09:30:00+09:00'}, False),
                                ({**owner, 'evidence_at': '2026-12-24T11:00:00+09:00'}, False),
                                ({**owner, 'evidence_at': '2026-12-24T09:30:00+09:00'}, True)):
            with self.subTest(check=check), TemporaryDirectory() as tmp:
                history = Path(tmp)
                base = {'origin': ORIGIN, 'end': '2026-12-24', 'system': {}}
                record_events(history, {**base, 'recommendations': [failure], 'history': observed('2026-12-24T09:00:00+09:00', status='fail')}, '2026-12-24')
                record_events(history, {**base, 'recommendations': [], 'history': observed('2026-12-24T10:00:00+09:00', **check)}, '2026-12-24')
                event = stored_events(history)['system:monitor-failure']['detail']
                self.assertEqual('resolution' in event, resolved)
                if resolved:
                    self.assertIn('本人の確認待ち', event['resolution']['evidence'])

    def test_legacy_search_gap_requires_both_standard_periods(self):
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            original = {'origin': ORIGIN, 'end': '2026-12-19', 'system': {'configured': ['Search Console']},
                        'recommendations': [{'id': 'gap-queries', 'automation': 'semi', 'title': '検索語', 'why': '欠損', 'review_basis': ['queries']}]}
            record_events(history, original, '2026-12-22')
            for offset in range(14):
                day = (date(2026,12,19) - timedelta(days=offset)).isoformat()
                search_record(history, day, 'queries')
            record_events(history, {**original, 'recommendations': []}, '2026-12-23')
            self.assertNotIn('resolution', stored_events(history)['actions:gap-queries']['detail'])
            search_record(history, '2026-12-05', 'queries')
            record_events(history, {**original, 'recommendations': []}, '2026-12-23')
            self.assertIn('15日', stored_events(history)['actions:gap-queries']['detail']['resolution']['evidence'])

    def test_legacy_monitor_recovery_matches_the_original_failure(self):
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            record_events(history, {'recommendations': [{'id': 'monitor-failure', 'automation': 'manual',
                'title': '点検', 'why': '失敗', 'evidence': ['独自ドメイン: HTTP 503']}]}, '2026-12-22')
            (history / 'monitor').mkdir()
            report = {'date': '2026-12-22T19:00:00+09:00', 'checks': [
                {'label': '独自ドメイン', 'status': 'fail', 'detail': 'HTTP 503'}]}
            (history / 'monitor' / '2026-12-22T19-00-00.json').write_text(json.dumps(report))
            (history / 'monitor' / '2026-12-22T19-30-00.json').write_text('{broken')
            (history / 'monitor' / '2026-12-22T19-40-00.json').write_text(json.dumps({**report, 'date':'2026-12-22T19:40:00'}))
            latest = {'history': {'monitoring': {'latest': {'checked_at': '2026-12-22T20:00:00+09:00', 'checks': [
                {'label': 'GitHub Actions', 'status': 'ok', 'detail': '正常'}]}}}}
            record_events(history, latest, '2026-12-22')
            self.assertNotIn('resolution', stored_events(history)['system:monitor-failure']['detail'])
            latest['history']['monitoring']['latest']['checks'].append({'label':'独自ドメイン', 'status':'ok','detail':'正常'})
            record_events(history, latest, '2026-12-22')
            self.assertIn('独自ドメイン', stored_events(history)['system:monitor-failure']['detail']['resolution']['evidence'])

    def test_publication_review_resolution_matches_the_same_day_or_explicit_revision(self):
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            key = 'daily-publication-review'
            record_events(history, {'recommendations': [{'id': key,'automation':'semi','title':'発信確認','why':'検証待ち',
                'review_basis':['2026-12-22T20:00:00+09:00', 'partial']}]}, '2026-12-22')
            original = stored_events(history)[f'actions:{key}']['detail']
            completed = {'recommendation_id':key, 'status':'completed','detail':'見送りを確認','verification':'原典と既存本文を照合',
                         'recorded_at':'2026-12-23T20:00:00+09:00'}
            record_events(history, {'operator_actions':[completed]}, '2026-12-23')
            self.assertNotIn('resolution', stored_events(history)[f'actions:{key}']['detail'])
            # 同日中の実行記録を確認できた場合に完了する。
            completed['recorded_at'] = '2026-12-22T22:00:00+09:00'
            record_events(history, {'operator_actions':[completed]}, '2026-12-23')
            resolved = stored_events(history)[f'actions:{key}']['detail']
            self.assertEqual(resolved['revision'], original['revision'])
            self.assertEqual(resolved['resolution']['evidence'], '原典と既存本文を照合')

    def test_reobservation_does_not_move_the_same_revision_start_date(self):
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            row = {'id': 'action', 'automation': 'manual', 'title': '確認', 'why': '未確認'}
            record_events(history, {'recommendations': [row]}, '2026-12-22')
            prior = stored_events(history)['actions:action']['detail']
            record_events(history, {'recommendations': [row]}, '2026-12-23')
            current = stored_events(history)['actions:action']['detail']
            self.assertEqual(current['observed_on'], prior['observed_on'])
            action = {'recommendation_id': 'action', 'status': 'completed', 'detail': '確認済み',
                      'verification': '該当版を確認', 'review_revision': prior['revision'],
                      'recorded_at': '2026-12-22T21:00:00+09:00'}
            record_events(history, {'operator_actions': [action]}, '2026-12-23')
            self.assertEqual(stored_events(history)['actions:action']['status'], 'resolved_review')

    def test_completion_proof_outside_displayed_actions_is_still_used(self):
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            row = {'id': 'action', 'automation': 'manual', 'title': '確認', 'why': '未確認'}
            record_events(history, {'recommendations': [row]}, '2026-12-22')
            event = stored_events(history)['actions:action']['detail']
            folder = history / 'operations'
            folder.mkdir()
            proof = {'recommendation_id': 'action', 'title': '原文照合', 'status': 'completed',
                     'detail': '確認済み', 'verification': '該当版を確認', 'review_revision': event['revision'],
                     'recorded_at': '2026-12-22T21:00:00+09:00'}
            (folder / 'action-proof.json').write_text(json.dumps(proof))
            record_events(history, {'operator_actions': []}, '2026-12-23')
            self.assertEqual(stored_events(history)['actions:action']['status'], 'resolved_review')

    def test_only_current_revision_can_be_completed_by_an_explicit_action(self):
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            key = 'regional-search-reach'
            recommendation = {'id':key,'automation':'semi','title':'地域外の確認','why':'未確認'}
            record_events(history, {'recommendations':[recommendation]}, '2026-12-22')
            event = stored_events(history)[f'actions:{key}']['detail']
            completed = {'recommendation_id':key,'status':'completed','detail':'実測を照合','verification':'対象地域の検索結果を確認',
                         'recorded_at':'2026-12-23T08:00:00+09:00','review_revision':'別の版'}
            self.assertIsNone(resolve_review(history, {'operator_actions':[completed]}, event))
            completed['review_revision'] = event['revision']
            self.assertIsNone(resolve_review(history, {'recommendations':[recommendation],'operator_actions':[completed]}, event))
            self.assertEqual(resolve_review(history, {'operator_actions':[completed]}, event)['evidence'], completed['verification'])
            completed['recorded_at'] = '2026-12-23T08:00:00'
            self.assertIsNone(resolve_review(history, {'operator_actions':[completed]}, event))

    def test_publication_queue_keeps_exact_version_and_archives_completion(self):
        from insights import daily_publication_candidate
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            key = 'daily-publication-review'
            ready = {'recommendation_id':key, 'title':'編集候補', 'status':'partial', 'detail':'公開待ち','verification':'独立検収',
                     'recorded_at':'2026-12-22T09:00:00+09:00','editorial_observed_on':'2026-12-22','input_version':'v1','editorial_status':'ready'}
            other = {**ready,'recorded_at':'2026-12-22T12:00:00+09:00','input_version':'v2'}
            skipped = {**ready,'recorded_at':'2026-12-23T09:00:00+09:00','editorial_observed_on':'2026-12-23',
                       'input_version':'v3','status':'completed','editorial_status':'skipped'}
            def update(actions):
                candidate = daily_publication_candidate(actions)
                record_events(history, {'recommendations':[candidate] if candidate else [],'operator_actions':actions}, '2026-12-23')
                return stored_events(history)[f'actions:{key}']['detail']
            original = update([ready])
            current = update([ready, other, skipped])
            self.assertEqual(current['revision'], original['revision'])
            self.assertEqual(current['completion_condition']['input_version'], 'v1')
            self.assertNotIn('resolution', current)
            wrong_version = {**ready,'recorded_at':'2026-12-23T10:00:00+09:00','input_version':'v4','status':'completed',
                             'editorial_status':'published','review_revision':original['revision']}
            self.assertIsNone(resolve_review(history, {'operator_actions':[wrong_version]}, current))
            proof = {**ready,'recorded_at':'2026-12-23T11:00:00+09:00','status':'completed','editorial_status':'published','verification':'公開URLを確認'}
            next_item = update([ready, other, skipped, proof])
            self.assertEqual(next_item['completion_condition']['input_version'], 'v2')
            self.assertNotEqual(next_item['revision'], original['revision'])
            self.assertEqual(next_item['completed_revisions'][0]['revision'], original['revision'])
            self.assertEqual(next_item['completed_revisions'][0]['resolution']['evidence'], '公開URLを確認')
            self.assertNotIn('resolution', next_item)
            self.assertIsNone(resolve_review(history, {'operator_actions':[proof]}, next_item))
            done = update([ready, other, skipped, proof, {**proof,'input_version':'v2'}])
            self.assertEqual(done['resolution']['evidence'], '公開URLを確認')

    def test_gap_resolution_requires_configured_scope_and_matching_origin(self):
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            base = {'kind':'actions','observed_on':'2026-12-22','revision':'revision'}
            data = {'origin':ORIGIN,'end':'2026-12-19','system':{'configured':['Search Console','GA4']}}
            self.assertIsNone(resolve_review(history, data, {**base,'key':'gap-unknown'}))
            self.assertIsNone(resolve_review(history, {}, {**base,'key':'gap-overall'}))
            self.assertIsNone(resolve_review(history, data, {**base,'key':'gap-ga4'}))
            self.assertIsNone(resolve_review(history, {**data,'end':'2026-12-17'}, {**base,'key':'gap-overall'}))
            day = '2026-12-19'
            search_record(history, day)
            event = {**base,'key':'gap-overall','completion_condition':{'scope':'overall','missing_days':[day]}}
            self.assertIsNone(resolve_review(history, {**data,'origin':None}, event))
            self.assertIsNone(resolve_review(history, {**data,'origin':'https://example.com'}, event))
            self.assertIn('1日', resolve_review(history, data, event)['evidence'])
            self.assertIsNone(resolve_review(history, {}, {**base,'key':'monitor-failure','kind':'system'}))

    def test_published_and_failed_improvement_results(self):
        rows = list(candidates({'improvements':[
            {'period_end':'2026-12-22','status':'updated','path':'/','after':{'description':'修正'}},
            {'period_end':'2026-12-21','status':'failed'}, {'period_end':'2026-12-20','status':'skipped'},
            {'period_end':'2026-12-19','status':'rejected'}]},'2026-12-22'))
        self.assertEqual([row['kind'] for row in rows], ['improvements']*3)
        self.assertEqual([row['key'] for row in rows],['2026-12-22','2026-12-21','2026-12-19'])

    def test_new_counts_and_times_are_not_new_confirmation_targets(self):
        item = {'id':'search-observation-recovery','automation':'semi','title':'検索観測の再確認',
                'why':'定点観測 2026-12-22 7時で4件未確認。','review_basis':['Google','Claude']}
        profile = {'recommendations':[item]}
        first = list(candidates(profile,'2026-12-22'))[0]
        item['why'] = '定点観測 2026-12-23 19時で3件未確認。'
        later = list(candidates(profile,'2026-12-23'))[0]
        self.assertEqual(first['revision'],later['revision'])
        item['review_basis'] = ['Google','Gemini']
        self.assertNotEqual(first['revision'],list(candidates(profile,'2026-12-23'))[0]['revision'])
        del item['review_basis']
        first = list(candidates(profile,'2026-12-23'))[0]
        item['why'] = '定点観測 2026-12-24 13時で1件未確認。'
        self.assertEqual(first['revision'],list(candidates(profile,'2026-12-24'))[0]['revision'])

    def test_different_problems_with_same_counts_are_new_confirmation_targets(self):
        item = {'id':'measurement-diagnosis','automation':'manual','title':'計測の確認','why':'1件の不備があります。',
                'evidence':['クリック先の定義']}
        data = {'recommendations':[item]}
        first = list(candidates(data,'2026-12-22'))[0]
        item['evidence'] = ['GA4の測定ID']
        self.assertNotEqual(first['revision'],list(candidates(data,'2026-12-22'))[0]['revision'])
        item.update(id='monitor-failure',evidence=['公開監視: HTTP 403（120ms）'])
        first = list(candidates(data,'2026-12-22'))[0]
        item['evidence'] = ['公開監視: HTTP 403（200ms）']
        self.assertEqual(first['revision'],list(candidates(data,'2026-12-22'))[0]['revision'])
        item['evidence'] = ['公開監視: HTTP 503（200ms）']
        self.assertNotEqual(first['revision'],list(candidates(data,'2026-12-22'))[0]['revision'])

    def test_only_measured_and_actionable_items(self):
        data = {'trend': {'days': ['2026-12-19','2026-12-20','2026-12-21','2026-12-22'],
                          'sessions': [None,0,3,False]},
                'recommendations': [
                    {'id':'auto','automation':'auto','title':'自動','why':'自動'},
                    {'id':'audience-region','automation':'manual','title':'地域','why':'確認'},
                    {'id':'monitor-failure','automation':'manual','title':'監視','why':'時刻','evidence':['失敗','ローカル監視記録 1']},
                    {'id':'search','automation':'semi','title':'検索','why':'根拠'}],
                'owner_interviews':[{'id':'owner-1','status':'pending','purpose':'本人確認'},{'id':'done','status':'done'}]}
        rows = list(candidates(data,'2026-12-22'))
        self.assertEqual([(row['kind'],row['key']) for row in rows],
                         [('audience','2026-12-21'),('audience','audience-region'),('system','monitor-failure'),('actions','search'),('actions','interview-owner-1')])
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            record_events(history,data,'2026-12-22')
            first_version = rows[2]['revision']
            data['recommendations'][2]['evidence'][-1] = 'ローカル監視記録 2'
            self.assertEqual(list(candidates(data,'2026-12-22'))[2]['revision'],first_version)
            data['recommendations'][3]['why'] = '新しい根拠'
            data['recommendations'].pop(1)
            record_events(history,data,'2026-12-23')
            with sqlite3.connect(history/'analytics-history.sqlite3') as db:
                stored = dict(db.execute("SELECT record_key,payload_json FROM monitor_snapshots WHERE kind='admin_review_event'"))
            self.assertEqual(len(stored),5)
            self.assertEqual(json.loads(stored['system:monitor-failure'])['detail']['revision'],first_version)
            self.assertNotEqual(json.loads(stored['actions:search'])['detail']['revision'],rows[3]['revision'])
            self.assertIn('audience:audience-region',stored)
            gone = json.loads(stored['audience:audience-region'])['detail']
            self.assertFalse(gone['active'])
            data['recommendations'].append({'id':'audience-region','automation':'manual','title':'地域','why':'確認'})
            record_events(history,data,'2026-12-24')
            with sqlite3.connect(history/'analytics-history.sqlite3') as db:
                again = json.loads(db.execute("SELECT payload_json FROM monitor_snapshots WHERE kind='admin_review_event' AND record_key='audience:audience-region'").fetchone()[0])['detail']
            self.assertTrue(again['active'])
            self.assertNotEqual(again['revision'],gone['revision'])
