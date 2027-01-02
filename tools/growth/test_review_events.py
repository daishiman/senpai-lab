from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
from unittest import TestCase
from review_events import record_events, candidates, resolve_review, revision_of
from datetime import date, timedelta
from unittest.mock import patch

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
    def test_landing_check_waits_for_new_data_only_for_the_verified_target(self):
        from review_events import pending_recommendations
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            day = '2026-12-31'
            row = {'id':'audience-channel_landings', 'automation':'manual', 'review_basis':['organic','/'],
                   'why':'訪問', 'title':'入口の確認'}
            snapshot = {'recommendations':[row]}
            current = record_events(history, snapshot, day)[0]
            action = {'recommendation_id':row['id'], 'review_revision':current['review_revision'],
                      'status':'completed', 'detail':'相談への導線', 'verification':'本番のリンクを確認',
                      'recorded_at':day+'T10:00:00+09:00'}
            for change in ({'status':'partial'}, {'verification':''}, {'review_revision':'old'}):
                self.assertEqual(pending_recommendations(history, {**snapshot, 'operator_actions':[{**action, **change}]}, day), [row])
            snapshot['operator_actions'] = [action]
            others = [{'id':'other', 'automation':'auto'}]
            self.assertEqual(pending_recommendations(history, {**snapshot, 'recommendations':others}, day), others)
            self.assertEqual(pending_recommendations(history, snapshot, day), [])
            record_events(history, {**snapshot, 'recommendations':[]}, day)
            self.assertTrue(stored_events(history)['audience:'+row['id']]['detail']['resolution'])
            self.assertEqual(pending_recommendations(history, snapshot, '2027-01-06'), [])
            other = {**row, 'review_basis':['organic','/contact/']}
            self.assertEqual(pending_recommendations(history, {**snapshot, 'recommendations':[other]}, day), [other])
            self.assertEqual(pending_recommendations(history, snapshot, '2027-01-07'), [row])
            renewed = record_events(history, snapshot, '2027-01-07')[0]
            self.assertNotEqual(renewed['review_revision'], current['review_revision'])

    def test_snapshot_uses_saved_revision_for_current_occurrence_only(self):
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            row = {'id': 'search', 'automation': 'semi', 'title': '検索', 'why': '照合', 'review_basis': ['A']}

            def update(*rows):
                return record_events(history, {'recommendations': list(rows)}, '2026-12-22')

            first = update(row)[0]['review_revision']
            self.assertNotIn('review_revision', row)
            self.assertEqual(update(row)[0]['review_revision'], first)
            for change in ({'automation': 'auto'}, {'waiting': {'until': '2027-01-01'}}):
                self.assertNotIn('review_revision', update({**row, **change, 'review_revision': first})[0])
                old = stored_events(history)['actions:search']['detail']
                self.assertFalse(old['active'])
                self.assertNotIn('resolution', old)
                self.assertTrue(all('review_revision' not in item for item in update(row, row)))
                current = update(row)[0]['review_revision']
                self.assertEqual(current, stored_events(history)['actions:search']['detail']['revision'])
                self.assertNotEqual(current, first)
            other = {**row, 'review_basis': ['B']}
            with patch('review_events.upsert_review_events'):
                self.assertNotIn('review_revision', update(other)[0])
            changed = update(other)[0]['review_revision']
            self.assertNotEqual(changed, current)
            self.assertEqual(changed, stored_events(history)['actions:search']['detail']['revision'])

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
            completed['recorded_at'] = '2026-12-22T22:00:00+09:00'
            # 別の版を明記した記録は、同じ日でも完了にしない。
            record_events(history, {'operator_actions':[{**completed,'review_revision':'other'}]}, '2026-12-23')
            self.assertNotIn('resolution', stored_events(history)[f'actions:{key}']['detail'])
            # 同日中の実行記録を確認できた場合に完了する。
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
            # 同じ候補の明示的な取り下げは公開待ちを閉じ、ほかの候補には影響しない。
            withdrawn = {**proof,'status':'withdrawn','editorial_status':'ready'}
            self.assertEqual(daily_publication_candidate([ready, other, withdrawn])['review_basis'][0]['input_version'], 'v2')
            self.assertIsNone(daily_publication_candidate([ready, withdrawn]))
            self.assertEqual(resolve_review(history, {'operator_actions':[withdrawn]}, current)['evidence'], withdrawn['verification'])
            self.assertIsNone(resolve_review(history, {'operator_actions':[withdrawn]}, next_item))
            done = update([ready, other, skipped, proof, {**proof,'input_version':'v2'}])
            self.assertEqual(done['resolution']['evidence'], '公開URLを確認')

    def test_automatic_item_closes_only_the_recorded_version(self):
        event = {'kind':'actions','key':'competitor-source-review','revision':'r1','observed_on':'2026-12-24'}
        proof = {'recommendation_id':event['key'],'status':'completed','detail':'照合','verification':'記録','recorded_at':'2026-12-24T12:00:00+09:00','review_revision':'r1'}
        data = lambda automation, **changes: {'recommendations':[{'id':event['key'],'automation':automation}],'operator_actions':[{**proof,**changes}]}
        self.assertEqual(resolve_review(None, data('auto'), event)['evidence'], '記録')
        self.assertIsNone(resolve_review(None, data('auto', review_revision='r0'), event))
        self.assertIsNone(resolve_review(None, data('auto', recorded_at='2026-12-23T12:00:00+09:00'), event))
        self.assertIsNone(resolve_review(None, data('semi'), event))

    def test_diagnosis_closes_only_when_the_reported_items_recover_under_the_same_settings(self):
        ok = {'ga_stream_match':True,'public_measurement_match':True,'click_dimension_registered':True,'recent_visits':[],'property_realtime_events':[]}
        checks = lambda **changes: {name:{'status':'ok','value':value} for name, value in {**ok,**changes}.items()}
        event = {'kind':'actions','key':'measurement-diagnosis','revision':'r1','observed_on':'2026-12-24','title':'計測',
                 'completion_condition':{'issues':['GA4ストリーム照合'],'configuration':'c1'}}
        def resolve(state='current', configured=('GA4',), target=event, history=None, **changes):
            diagnosis = {'checked_at':'2026-12-24T10:30:05+09:00','configuration':'c1','checks':checks(),**changes}
            return resolve_review(history, {'system':{'configured':list(configured),'measurement_diagnosis_state':state,'measurement_diagnosis':diagnosis}}, target)
        self.assertIn('GA4ストリーム照合', resolve()['evidence'])
        for value in (resolve('stale'), resolve(configured=()), resolve(error='失敗'), resolve(checks={}), resolve(checks=checks(ga_stream_match=False)),
                      resolve(checks={**checks(),'recent_visits':'壊れた値'}), resolve(checked_at='2026-12-23T23:00:00+09:00'), resolve(checked_at=None),
                      resolve(configuration='c2'), resolve(target={**event,'completion_condition':{'issues':['Search Consoleのプロパティ照合'],'configuration':'c1'}})):
            self.assertIsNone(value)
        unverified = {**event,'completion_condition':{'issues':['診断の鮮度または対象・設定が未確認'],'configuration':None}}
        self.assertIsNotNone(resolve(target=unverified))
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            folder = history / 'measurement-checks'
            folder.mkdir()
            old = {**event,'revision':revision_of(['計測',['GA4ストリーム照合']])}
            old.pop('completion_condition')
            self.assertIsNone(resolve(target=old, history=history))
            failed = {'checked_at':'2026-12-24T10:09:22+09:00','configuration':'c1','checks':checks(ga_stream_match=False)}
            (folder / '2026-12-24T100922.json').write_text(json.dumps(failed))
            self.assertIsNotNone(resolve(target=old, history=history))
            self.assertIsNone(resolve(target=old, history=history, configuration='c2'))
            self.assertIsNone(resolve(target={**old,'revision':'other'}, history=history))
            # 同じ失敗が別の設定でも記録されていれば、どちらの設定の通知かを決められない。
            (folder / '2026-12-24T100500.json').write_text(json.dumps({**failed,'checked_at':'2026-12-24T10:05:00+09:00','configuration':'c2'}))
            for configuration in ('c1','c2'):
                self.assertIsNone(resolve(target=old, history=history, configuration=configuration))
        mixed = ['GA4ストリーム照合','診断の鮮度または対象・設定が未確認']
        for condition, configuration, closes in (({'issues':mixed},'c1',False), ({'issues':mixed,'configuration':'c1'},'c1',True), ({'issues':mixed,'configuration':'c1'},'c2',False),
                                                 ({'issues':mixed[1:]},'c2',True), ({'issues':mixed[1:],'configuration':'c1'},'c2',True)):
            with self.subTest(condition, configuration=configuration):
                self.assertEqual(resolve(target={**event,'completion_condition':condition}, configuration=configuration) is not None, closes)

    def test_diagnosis_event_keeps_its_items_and_settings(self):
        row = {'id':'measurement-diagnosis','title':'計測','why':'1件','automation':'semi','review_basis':['GA4ストリーム照合']}
        # 診断がまだない場合も、設定を変えた直後も、通知した時点の設定を回復の対象にする。
        for diagnosis in ({}, {'configuration':'c0'}, {'configuration':'c1'}):
            system = {'measurement_diagnosis':diagnosis,'measurement_configuration':'c1'}
            event = next(candidates({'recommendations':[row],'system':system}, '2026-12-24'))
            self.assertEqual(event['completion_condition']['configuration'], 'c1')
            self.assertEqual(event['completion_condition']['issues'], ['GA4ストリーム照合'])

    def test_diagnosis_with_other_settings_is_a_new_version(self):
        row = {'id':'measurement-diagnosis','title':'計測','why':'1件','automation':'semi','review_basis':['GA4ストリーム照合']}
        def revision(configuration):
            system = {'measurement_diagnosis_state':'current','measurement_configuration':configuration}
            return next(candidates({'recommendations':[row],'system':system}, '2026-12-24'))['revision']
        self.assertEqual(revision('c1'), revision('c1'))
        self.assertNotEqual(revision('c1'), revision('c2'))

    def test_brand_source_keeps_findings_of_an_earlier_review_of_the_same_day(self):
        from insights import recommendation_id
        path = '/services/training/'
        event = {'kind':'actions','revision':'r1','observed_on':'2026-12-23',
                 'key':recommendation_id({'scope':'aio','path':path,'purpose':'brand-source-check'})}
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            folder = history / 'aio/brand-service-review/2026-12-23'
            folder.mkdir(parents=True)
            def report(name, version, *rows, path=path, public='clear'):
                (folder / name).write_text(json.dumps({'status':'reviewed','input_version':version,'rows':[{'observation_id':identifier,'checks':[
                    {'field':'training','status':status,'public_status':public,'path':path}]} for identifier, status in rows]}))
            def resolve(**verified):
                with patch('brand_service_review.verified_source_checks',
                           side_effect=lambda _, __, entry: {(name,'training') for name in verified.get(entry['input_version'], ())}):
                    return resolve_review(history, {}, event)
            report('reviewed-old.json', 'old', ('one','missing'))
            report('status.json', 'new', ('two','missing'))
            self.assertIsNone(resolve(new=['two']))
            self.assertIn('2件は公式原文', resolve(new=['two'], old=['one'])['evidence'])
            # 作り直した評価で正しいと判定された指摘は残らない。別の回答の判定では閉じない。
            report('status.json', 'new', ('one','correct'), ('two','missing'))
            self.assertIn('1件は同じページの公式原文を引用した', resolve(new=['two'])['evidence'])
            # 別のページの判定・照合や、公式原文を確認していない「正しい」では閉じない。
            for changes in ({'path':'/services/'},{'public':'unconfirmed'},{'public':'gap'}):
                with self.subTest(changes):
                    report('status.json', 'new', ('one','correct'), **changes)
                    self.assertIsNone(resolve())
            report('status.json', 'new', ('one','missing'), path='/services/')
            self.assertIsNone(resolve(new=['one']))
            self.assertIsNotNone(resolve(old=['one']))
            report('status.json', 'new', ('three','correct'), ('two','missing'))
            self.assertIsNone(resolve(new=['two']))

    def test_blank_evidence_does_not_complete_an_event(self):
        event = {'kind':'actions','key':'search-evidence-review','revision':'r1','observed_on':'2026-12-24'}
        proof = {'recommendation_id':event['key'],'status':'completed','detail':'照合','verification':'記録','recorded_at':'2026-12-24T12:00:00+09:00','review_revision':'r1'}
        self.assertIsNotNone(resolve_review(None, {'operator_actions':[proof]}, event))
        for changes in ({'verification':' \n'},{'detail':'　'},{'verification':['記録']},{'detail':None}):
            with self.subTest(changes):
                self.assertIsNone(resolve_review(None, {'operator_actions':[{**proof,**changes}]}, event))

    def test_public_evidence_closes_only_after_a_clean_listing_check(self):
        today = date.today().isoformat()
        event = {'kind':'actions','key':'search-evidence-review','revision':'r1','observed_on':today}
        known = {'origin':'https://senpai-lab.com','aio':{'visibility':{'findings':{'items':[{'status':'確認済み'}]}}}}
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            (history / 'external-profiles').mkdir()
            def resolve(*states, insights=known, changes=None):
                (history / 'external-profiles' / f'{today}.json').write_text(json.dumps({
                    'date':today,'checked_at':today + 'T13:00:00+09:00','origin':known['origin'],
                    'items':[{'label':'媒体','url':'https://media.example/','status':state,'detail':'照合'} for state in states]}))
                return resolve_review(history, insights, {**event, **(changes or {})})
            self.assertIn('1件', resolve('matched','not_permitted')['evidence'])
            for states in ((),('unconfirmed',),('matched','missing'),('matched','gone'),('matched','不明'),('matched',None),('matched','unconfirmed')):
                with self.subTest(states):
                    self.assertIsNone(resolve(*states))
            self.assertIsNone(resolve('matched', insights={**known,'aio':{}}))
            self.assertIsNone(resolve('matched', insights={**known,'recommendations':[{'id':event['key']}]}))
            self.assertIsNone(resolve('matched', changes={'observed_on':'9999-01-01'}))

    def test_brand_source_closes_only_when_every_finding_since_the_notice_is_verified(self):
        from insights import recommendation_id
        path = '/services/training/'
        event = {'kind':'actions','revision':'r1','observed_on':'2026-12-23',
                 'key':recommendation_id({'scope':'aio','path':path,'purpose':'brand-source-check'})}
        with TemporaryDirectory() as tmp:
            history = Path(tmp)
            def report(day, *rows):
                folder = history / 'aio/brand-service-review' / day
                folder.mkdir(parents=True, exist_ok=True)
                (folder / 'status.json').write_text(json.dumps({'status':'reviewed','rows':[{'observation_id':name,'checks':[
                    {'field':'training','status':status,'public_status':public,'path':path}]} for name, status, public in rows]}))
            def resolve(verified):
                with patch('brand_service_review.verified_source_checks', side_effect=lambda _, day, __: verified.get(day.isoformat(), set())):
                    return resolve_review(history, {}, event)
            first, second = ('one','training'), ('two','training')
            report('2026-12-22', ('one','missing','clear'))
            self.assertIsNone(resolve({'2026-12-22':{first}}))
            report('2026-12-23', ('one','missing','clear'), ('two','incorrect','clear'), ('three','correct','clear'))
            self.assertIsNone(resolve({'2026-12-23':{first}}))
            self.assertIn('2件', resolve({'2026-12-23':{first, second}})['evidence'])
            with patch('brand_service_review.cited_source_checks', side_effect=lambda _, day, __: {first:[{'result':'supported'},{'result':'not_found'}]}):
                evidence = resolve({'2026-12-23':{first, second}})['evidence']
                self.assertIn('裏付けられなかった説明1件は、未確認のまま', evidence)
                self.assertNotIn('読めない出典', evidence)
            with patch('brand_service_review.cited_source_checks', side_effect=lambda _, day, __: {first:[
                    {'result':'supported','unread_sources':1},{'result':'not_found','unread_sources':1}]}):
                self.assertIn('うち1件には、取得が認められず読めない出典', resolve({'2026-12-23':{first, second}})['evidence'])
            # 後の評価に指摘がなければ、通知した日の照合で判断する。
            report('2026-12-24', ('one','correct','clear'))
            self.assertIsNotNone(resolve({'2026-12-23':{first, second}}))
            report('2026-12-24', ('one','missing','unconfirmed'))
            self.assertIsNone(resolve({'2026-12-23':{first, second}}))
            self.assertIsNotNone(resolve({'2026-12-23':{first, second},'2026-12-24':{first}}))
            # 後の日の照合だけでは、通知した日の未照合の指摘を閉じない。
            self.assertIsNone(resolve({'2026-12-24':{first}}))
            self.assertIsNone(resolve({'2026-12-23':{first},'2026-12-24':{first}}))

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
        # 本番で確かめる前の変更を、反映済みと知らせない。
        self.assertEqual(rows[0]['title'],'改善の変更・公開待ち（/）')
        verified = {'period_end':'2026-12-22','status':'updated','path':'/','after':{'description':'修正'},'publication':{'state':'verified','label':'本番確認済み'}}
        self.assertEqual([(row['title'],row['revision']) for row in candidates({'improvements':[verified]},'2026-12-22')],
                         [('改善の変更・本番確認済み（/）',rows[0]['revision'])])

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
