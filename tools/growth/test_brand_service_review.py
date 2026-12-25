import copy
from datetime import date, datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import brand_service_review as review
from monitor_common import JST
from public_source import SourceRetry, SourceUnavailable


DAY = date(2026, 12, 21)
ORIGIN = 'https://senpai-lab.com'
ANSWER = 'SenpAI LabはAI業務改善、業務自動化、AI研修を提供します。'


class BrandReviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # 評価・照合の時刻。実行した日によって、観測・公開との前後が変わらないようにする。
        self.clock = self.enterContext(patch.object(review, 'datetime', wraps=datetime)).now
        self.clock.return_value = datetime(2026, 12, 21, 20, tzinfo=JST)
        self.root = Path(self.tmp.name)
        self.history = self.root / 'history'
        config = self.root / 'site/src/data/site.json'
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({'brand':'SenpAI Lab','services':[]}))
        self.record = {'AI':'codex','質問ID':'Q101','質問':'SenpAI Labの支援内容は？',
                       '回答':ANSWER,'取得状態':'取得成功','検索状態':'確認済み','取得終了':'2026-12-21T13:00:00+09:00'}
        self.observation = review.record_for_review(self.record, ORIGIN)
        self.reference = {'pages':{path:{'text':ANSWER,'url':ORIGIN+path} for path in review.PATHS}, 'facts':{}}
        self.checks = [{'field':field,'status':'correct','answer_quote':ANSWER,'path':'/services/',
                        'public_status':'clear','public_quote':ANSWER,'reason':'根拠と一致','improvement':''}
                       for field in review.FIELDS]
        self.payload = {'results':[{'observation_id':self.observation['observation_id'],'checks':self.checks}]}

    def both(self, claude=None):
        return {'codex': self.payload, 'claude': claude or self.payload}

    def test_answer_is_settled_only_where_both_ai_agree(self):
        self.checks[1].update(status='missing', answer_quote='', path='/services/ai-adoption/')
        self.checks[2].update(status='missing', answer_quote='', public_status='gap', public_quote='', improvement='提供範囲を明記', path='/services/workflows/')
        other = copy.deepcopy(self.payload)
        other['results'][0]['checks'][0]['reason'] = '別の言い方でも同じ結論'
        other['results'][0]['checks'][1].update(status='correct', answer_quote=ANSWER)
        other['results'][0]['checks'][2]['path'] = '/services/'
        load = lambda *_: self.reference
        run = lambda answers: review.review_day(self.root, self.history, ORIGIN, DAY, [self.record], lambda *_: answers, load_reference=load)
        # 片方の結果しかない回と、片方の引用が検査に通らない回は、確定しない。
        broken = copy.deepcopy(other)
        broken['results'][0]['checks'][0]['answer_quote'] = '回答にない引用'
        for answers in (self.payload, {'codex': self.payload}, self.both(broken)):
            self.assertEqual(run(answers)['status'], 'pending')
        result = run(self.both(other))
        self.assertEqual((result['status'], result['reviewers']), ('reviewed', ['codex', 'claude']))
        self.assertEqual([check['status'] for check in result['rows'][0]['checks']], ['correct', 'unconfirmed', 'unconfirmed', 'correct', 'correct'])
        self.assertIn('Claude Code：', result['rows'][0]['checks'][1]['reason'])
        # 判断が分かれた不足は、公開ページの改善候補にしない。
        self.assertEqual({row['purpose'] for row in review.candidates(self.history, DAY, [], self.root)}, {'brand-source-check'})
        # 片方だけで確定した過去の記録は読めるまま残し、同じ日の評価は両者でやり直す。
        single = {key: value for key, value in result.items() if key != 'reviewers'}
        review.write_json(review.report_path(self.history, DAY), single)
        self.assertEqual(review.summary(self.history, DAY, self.root)['status'], 'reviewed')
        self.assertEqual(run(self.both())['rows'][0]['checks'][1]['status'], 'missing')

    def test_cited_sources_wait_when_the_two_ai_disagree(self):
        report = self.cited()
        page = lambda url: {'url': url, 'text': '1ヶ月に100人くらいの方と面談しています。'}
        supported = self.claims(('月100件の面談', 'supported', '1ヶ月に100人くらいの方と面談'))['codex']
        absent = self.claims(('月100件の面談', 'not_found', ''))['codex']
        review.confirm_cited_sources(self.history, DAY, lambda *_: {'codex': supported}, fetch=page)
        path = review.cited_check_path(self.history, DAY, report['input_version'])
        self.assertFalse(path.exists())
        review.confirm_cited_sources(self.history, DAY, lambda *_: {'codex': supported, 'claude': absent}, fetch=page)
        self.assertTrue(json.loads(path.read_text())['results'][0]['disputed'])
        self.assertEqual(review.cited_source_checks(self.history, DAY, report), {})
        self.assertEqual(review.summary(self.history, DAY, self.root)['rows'][0]['checks'][4]['action'], 'source_check')

    def test_diagnosis_and_cache(self):
        self.checks[2].update(status='missing',answer_quote='',public_status='gap',public_quote='',improvement='提供範囲を明記')
        self.checks[3].update(status='incorrect',public_status='clear',improvement='出典を確認')
        calls = []
        def generator(*args):
            calls.append(args)
            return self.both()
        load = lambda *_: self.reference
        result = review.review_day(self.root,self.history,ORIGIN,DAY,[self.record,self.record],generator,load_reference=load)
        self.assertEqual(result['status'],'reviewed')
        self.assertEqual(result['observed'],1)
        self.assertEqual(review.review_day(self.root,self.history,ORIGIN,DAY,[self.record],generator,load_reference=load),result)
        self.assertEqual(len(calls),1)
        row = review.summary(self.history,DAY,self.root)['rows'][0]
        self.assertEqual(row['status'],'incorrect')
        self.assertEqual(row['checks'][2]['action'],'information')
        self.assertEqual(row['checks'][3]['action'],'source_check')
        raw = {'id':'Q101','query':'SenpAI Labの支援内容は？','quality':self.observation['quality'],'provider':'codex',
               'date':DAY.isoformat(),'answer':ANSWER,'official_urls':[],'target_hit':False}
        candidates = review.candidates(self.history,DAY,[raw],self.root)
        self.assertEqual({item['purpose'] for item in candidates},{'brand-description','brand-source-check'})
        self.assertEqual(len(review.candidates(self.history,DAY,[],self.root)), len(candidates))
        later = {**self.record,'取得終了':'2026-12-21T14:00:00+09:00'}
        self.assertEqual(review.review_day(self.root,self.history,ORIGIN,DAY,[later],lambda *a:None,load_reference=load)['status'],'pending')
        self.assertEqual(review.candidates(self.history,DAY,[],self.root),[])
        self.assertTrue(list(review.report_path(self.history,DAY).parent.glob('reviewed-*.json')))
        self.assertTrue(list(review.report_path(self.history,DAY).parent.glob('pending-*.json')))

    def test_gaps_found_by_a_later_evaluation_of_a_past_day_become_candidates_once(self):
        past, load = date(2026, 12, 20), lambda *_: self.reference
        self.checks[2].update(status='missing', answer_quote='', public_status='gap', public_quote='', improvement='提供範囲を明記', path='/services/workflows/')
        self.checks[3].update(status='missing', answer_quote='', path='/services/training/')
        def judge(day, *records):
            rows = [{'observation_id': review.record_for_review(record, ORIGIN)['observation_id'], 'checks': self.checks} for record in records]
            answer = {'results': rows}
            return review.review_day(self.root, self.history, ORIGIN, day, records, lambda *_: {'codex': answer, 'claude': answer}, load_reference=load)
        def found():
            return [(row['purpose'], row['path'], [seen['observed_on'] for seen in row['observations']], len(row['brand_description_findings']))
                    for row in review.candidates(self.history, DAY, [], self.root)]
        old = {**self.record, '取得終了': '2026-12-20T13:00:00+09:00'}
        report = judge(past, old)
        gap = ('brand-description', '/services/workflows/', ['2026-12-20'], 1)
        # 今日の評価がなくても渡す。公式ページに説明がある項目は、過ぎた日の分からは候補にしない。
        self.assertEqual(found(), [gap])
        late, = review.summary(self.history, DAY, self.root)['late_reviews']
        self.assertEqual((late['date'], [check['status'] for check in late['rows'][0]['checks']].count('missing')), ('2026-12-20', 2))
        self.assertEqual(review.summary(self.history, DAY, self.root)['rows'], [])
        # その日のうちに確定した評価は、その日の候補として扱い終えている。
        review.write_json(review.report_path(self.history, past), {**report, 'reviewed_at': '2026-12-20T14:00:00+09:00'})
        self.assertEqual((found(), review.summary(self.history, DAY, self.root)['late_reviews']), ([], []))
        review.write_json(review.report_path(self.history, past), report)
        # 今日の回答にも同じ不足があれば1つの候補にまとめ、新しい観測を後に並べる。
        judge(DAY, self.record)
        self.assertEqual(found()[0], ('brand-description', '/services/workflows/', ['2026-12-20', '2026-12-21'], 2))
        # 今日の評価に入っている同じ回答は、重ねて数えない。
        judge(DAY, self.record, old)
        self.assertEqual(found()[0][2:], (['2026-12-21'], 2))
        self.assertEqual(review.summary(self.history, DAY, self.root)['late_reviews'], [])

    def test_a_past_gap_is_not_offered_again_after_a_conclusion(self):
        from insights import recommendation_id
        past, path = date(2026, 12, 20), '/services/workflows/'
        self.checks[2].update(status='missing', answer_quote='', public_status='gap', public_quote='', improvement='提供範囲を明記', path=path)
        review.review_day(self.root, self.history, ORIGIN, past, [self.record], lambda *_: self.both(), load_reference=lambda *_: self.reference)
        own = recommendation_id({'scope': 'aio', 'path': path, 'purpose': 'brand-description'})
        # 回答は13時、評価は20時。
        answered, judged, after = (f'2026-12-21T{hour}:00:00+09:00' for hour in (13, 20, 21))
        report = review.read_report(self.history, past)
        self.assertEqual((report['rows'][0]['observed_at'], report['reviewed_at']), (answered, judged))
        seen = {'observation_id': self.observation['observation_id'], 'basis_version': report['basis_version'], 'field': 'workflows'}
        item, release = self.history / 'improvements/2026-12-21-19/status.json', self.history / 'releases/2026-12-21-19-daily.json'
        for place in (item, release):
            place.parent.mkdir(parents=True)
        # (改善の記録, 公開の終わり方, 候補に残るか)
        cases = {'見送り': (dict(status='skipped'), None, False), '不合格': (dict(status='rejected'), None, False), '公開を始めた': (dict(status='updated'), None, False),
                 '公開せずに終了': (dict(status='updated'), 'pull_request_closed', True), '処理の失敗': (dict(status='failed'), None, True),
                 '回答より前の見送り': (dict(status='skipped', recorded_at='2026-12-21T12:59:59+09:00'), None, True),
                 '回答と同時刻の見送り': (dict(status='skipped', recorded_at=answered), None, True),
                 '回答の直後の見送り': (dict(status='skipped', recorded_at='2026-12-21T13:00:01+09:00'), None, False),
                 'この説明不足を見た見送り': (dict(status='skipped', finding_ids=[seen]), None, False),
                 'この説明不足を見た公開': (dict(status='updated', finding_ids=[seen], recorded_at=judged), None, False),
                 '別の回答だけを見た見送り': (dict(status='skipped', finding_ids=[{**seen, 'observation_id': 'x'}]), None, True),
                 '別の項目だけを見た不合格': (dict(status='rejected', finding_ids=[{**seen, 'field': 'training'}]), None, True),
                 '別の基準の評価を見た見送り': (dict(status='skipped', finding_ids=[{**seen, 'basis_version': 'x'}]), None, True),
                 '別の回答だけを見て、評価より前に公開': (dict(status='updated', finding_ids=[{**seen, 'observation_id': 'x'}], recorded_at='2026-12-21T19:59:59+09:00'), None, True),
                 '別の施策で同じページを公開': (dict(status='updated', recommendation_id='ctr-1'), None, False),
                 '評価より前に、別の施策で同じページを公開': (dict(status='updated', recommendation_id='ctr-1', recorded_at='2026-12-21T19:59:59+09:00'), None, True),
                 '評価と同時刻に、別の施策で同じページを公開': (dict(status='updated', recommendation_id='ctr-1', recorded_at=judged), None, True),
                 '別の施策の見送り': (dict(status='skipped', recommendation_id='ctr-1'), None, True)}
        for name, (fields, ended, stays) in cases.items():
            with self.subTest(name):
                review.write_json(item, {'recommendation_id': own, 'path': path, 'recorded_at': after, **fields})
                review.write_json(release, {'status': 'submitted', **({'resolution': {'status': ended}} if ended else {})})
                self.assertEqual(bool(review.candidates(self.history, DAY, [], self.root)), stays)

    def test_pending_evaluation_displays_only_previous_review_of_same_basis(self):
        load = lambda *_: self.reference
        result = review.review_day(self.root,self.history,ORIGIN,DAY,[self.record],lambda *_:self.both(),load_reference=load)
        old = review.summary(self.history,DAY,self.root)
        later = {**self.record,'取得終了':'2026-12-21T14:00:00+09:00'}
        review.review_day(self.root,self.history,ORIGIN,DAY,[later],lambda *_:None,load_reference=load)
        current = review.summary(self.history,DAY,self.root)
        self.assertEqual(current['status'],'pending')
        self.assertEqual(current['rows'], [])
        self.assertEqual(current['previous_review'], {key: old[key] for key in ('reviewed_at','date','observed','rows')})
        self.assertIn('検証', current['detail'])
        (self.root / 'site/src/data/site.json').write_text('{"services":[{"slug":"changed"}]}')
        self.assertNotIn('previous_review', review.summary(self.history,DAY,self.root))

    def test_price_change_invalidates_prior_review_without_deleting_evidence(self):
        result = review.review_day(self.root,self.history,ORIGIN,DAY,[self.record],lambda *_:self.both(),
                                   load_reference=lambda *_:self.reference)
        self.assertEqual(result['status'], 'reviewed')
        config = self.root / 'site/src/data/site.json'
        config.write_text(json.dumps({'brand':'SenpAI Lab','services':[{'slug':'workflows','prices':[{'amount':598000}]}]}))
        self.assertEqual(review.summary(self.history,DAY,self.root)['status'], 'pending')
        self.assertEqual(review.summary(self.history,DAY,self.root)['rows'], [])
        self.assertEqual(review.candidates(self.history,DAY,[],self.root), [])
        self.assertEqual(review.read_report(self.history,DAY), result)
        failed = review.review_day(self.root,self.history,ORIGIN,DAY,[self.record],lambda *_:None,
                                   load_reference=lambda *_:self.reference)
        self.assertEqual(failed['status'], 'pending')
        archived = review.report_path(self.history,DAY).parent / f"reviewed-{result['input_version']}.json"
        self.assertEqual(json.loads(archived.read_text()), result)
        updated = review.review_day(self.root,self.history,ORIGIN,DAY,[self.record],lambda *_:self.both(),
                                    load_reference=lambda *_:self.reference)
        self.assertEqual(updated['status'], 'reviewed')
        self.assertNotEqual(updated['basis_version'], result['basis_version'])

    def test_source_check_completes_only_clear_current_version_and_preserves_answer_status(self):
        self.checks[1].update(status='missing', answer_quote='', path='/services/ai-adoption/')
        self.checks[2].update(status='incorrect', public_status='unconfirmed', public_quote='', path='/services/workflows/')
        self.checks[3].update(status='missing', answer_quote='', public_status='gap', public_quote='',
                              improvement='説明を補う', path='/services/training/')
        load = lambda *_: self.reference
        result = review.review_day(self.root, self.history, ORIGIN, DAY, [self.record], lambda *_: self.both(), load_reference=load)
        self.assertEqual(len(review.candidates(self.history, DAY, [], self.root)), 3)
        proof = review.verify_source_checks(self.root, self.history, ORIGIN, DAY, load_reference=load)
        self.assertEqual(len(proof['checks']), 1)
        self.assertEqual(proof['checks'][0]['official_url'], ORIGIN+'/services/ai-adoption/')
        self.assertEqual(review.read_report(self.history, DAY), result)
        remaining = review.candidates(self.history, DAY, [], self.root)
        self.assertEqual({row['path'] for row in remaining}, {'/services/workflows/','/services/training/'})
        row = review.summary(self.history, DAY, self.root)['rows'][0]
        self.assertEqual(row['checks'][1]['status'], 'missing')
        self.assertEqual(row['checks'][1]['action'], 'reobserve')
        self.assertEqual(row['checks'][2]['action'], 'source_check')
        self.assertEqual(row['checks'][3]['action'], 'information')
        proof_path = review.source_check_path(self.history, DAY, result['input_version'])
        tampered = copy.deepcopy(proof)
        tampered['checks'][0]['page_sha256'] = 'incorrect'
        review.write_json(proof_path, tampered)
        self.assertEqual(len(review.candidates(self.history, DAY, [], self.root)), 3)
        review.write_json(proof_path, proof)
        changed = copy.deepcopy(self.reference)
        changed['pages']['/services/ai-adoption/']['text'] += '異なる説明'
        with self.assertRaises(ValueError):
            review.verify_source_checks(self.root, self.history, ORIGIN, DAY, load_reference=lambda *_: changed)
        updated = review.review_day(self.root, self.history, ORIGIN, DAY, [self.record], lambda *_:self.both(), load_reference=lambda *_:changed)
        self.assertNotEqual(updated['input_version'], result['input_version'])
        self.assertEqual(len(review.candidates(self.history, DAY, [], self.root)), 3)
        self.assertEqual(json.loads(proof_path.read_text()), proof)

    def test_confirm_sources_closes_only_clear_items_and_leaves_changed_pages_waiting(self):
        self.checks[1].update(status='missing', answer_quote='', path='/services/ai-adoption/')
        self.checks[3].update(status='missing', answer_quote='', public_status='gap', public_quote='',
                              improvement='説明を補う', path='/services/training/')
        load = lambda *_: self.reference
        result = review.review_day(self.root, self.history, ORIGIN, DAY, [self.record], lambda *_: self.both(), load_reference=load)
        proof_path = review.source_check_path(self.history, DAY, result['input_version'])
        changed = copy.deepcopy(self.reference)
        changed['pages']['/services/ai-adoption/']['text'] += '異なる説明'
        review.confirm_sources(self.root, self.history, ORIGIN, DAY, result, load_reference=lambda *_: changed)
        self.assertFalse(proof_path.exists())
        self.assertEqual(len(review.candidates(self.history, DAY, [], self.root)), 2)
        review.confirm_sources(self.root, self.history, ORIGIN, DAY, result, load_reference=load)
        self.assertEqual([row['path'] for row in review.candidates(self.history, DAY, [], self.root)], ['/services/training/'])
        self.assertEqual(review.read_report(self.history, DAY), result)
        def unused(*_):
            raise AssertionError('照合済みの評価は公開ページを再取得しない')
        review.confirm_sources(self.root, self.history, ORIGIN, DAY, result, load_reference=unused)
        review.confirm_sources(self.root, self.history, ORIGIN, DAY, {**result, 'status':'pending'}, load_reference=unused)

    def cited(self, urls=('https://note.example/a',)):
        """公式ページにない説明を含む評価を保存し、その版の結果を返す。"""
        self.record['回答'] = ANSWER + '月100件の面談を支援し、未経験でも使えます。'
        self.record['参照リンク'] = list(urls)
        self.observation = review.record_for_review(self.record, ORIGIN)
        self.observation['quality']['source_urls'] = [{'url':url, 'official':False} for url in urls]
        self.payload['results'][0]['observation_id'] = self.observation['observation_id']
        self.checks[4].update(status='unconfirmed', answer_quote='', path='/works/practice/', public_status='unconfirmed',
                              public_quote='', reason='面談の件数と、未経験でも使えるという説明を公式本文で確認できない')
        with patch.object(review, 'record_for_review', return_value=self.observation):
            return review.review_day(self.root, self.history, ORIGIN, DAY, [self.record], lambda *_: self.both(),
                                     load_reference=lambda *_: self.reference)

    def claims(self, *rows):
        found = {'results':[{'observation_id':self.observation['observation_id'], 'field':'other', 'claims':[
            {'answer_quote':answer, 'result':result, 'source_url':'https://note.example/a' if quote else '', 'source_quote':quote, 'reason':'照合'}
            for answer, result, quote in rows]}]}
        return {'codex': found, 'claude': found}

    def test_cited_sources_close_only_claims_backed_by_the_original_text(self):
        report = self.cited()
        page = lambda url: {'url':url, 'text':'1ヶ月に１００人くらいの方と面談しています。'}
        met = ('月100件の面談', 'supported', '1ヶ月に１００人くらいの方と面談')
        action = lambda: review.summary(self.history, DAY, self.root)['rows'][0]['checks'][4]
        path = review.cited_check_path(self.history, DAY, report['input_version'])
        for rows in ((('回答にない説明', 'supported', met[2]),), ((met[0], 'supported', '月100件の面談を毎月しています'),),
                     (('月100件の面談', 'supported', 'くらいの方と面談しています'),), ((met[0], 'supported', '面談'),), ()):
            with self.subTest(rows):
                review.confirm_cited_sources(self.history, DAY, lambda *_: self.claims(*rows), fetch=page)
                self.assertFalse(path.exists())
                self.assertEqual(action()['action'], 'source_check')
        self.assertEqual(len(review.candidates(self.history, DAY, [], self.root)), 1)
        review.confirm_cited_sources(self.history, DAY, lambda *_: self.claims(met, ('未経験でも使えます', 'not_found', '')), fetch=page)
        self.assertEqual((action()['action'], action()['status']), ('cited_source', 'unconfirmed'))
        self.assertEqual(review.candidates(self.history, DAY, [], self.root), [])
        self.assertEqual(review.read_report(self.history, DAY), report)
        def unused(*_):
            raise AssertionError('照合済みの回答を再び照合しない')
        review.confirm_cited_sources(self.history, DAY, unused, fetch=unused)
        proof = json.loads(path.read_text())
        proof['sources'][self.observation['observation_id']][0]['text'] += '後から足した文'
        review.write_json(path, proof)
        self.assertEqual(review.cited_source_checks(self.history, DAY, report), {})

    def test_cited_sources_are_read_once_per_page_without_official_pages(self):
        official = next(iter(self.reference['pages'].values()))['url']
        report = self.cited((official + '?utm_source=chatgpt.com', 'https://note.example/a?utm_source=chatgpt.com', 'https://note.example/a#top', 'https://note.example/a?id=2&utm_medium=x'))
        fetched = []
        def page(url):
            fetched.append(url)
            return {'url':url, 'text':'1ヶ月に100人くらいの方と面談しています。'}
        review.confirm_cited_sources(self.history, DAY, lambda *_: self.claims(('月100件の面談', 'supported', '1ヶ月に100人くらいの方と面談')), fetch=page)
        self.assertEqual(fetched, ['https://note.example/a', 'https://note.example/a?id=2'])
        self.assertEqual(set(review.cited_source_checks(self.history, DAY, report)), {(self.observation['observation_id'], 'other')})

    def test_missing_claim_waits_only_while_a_cited_source_can_still_be_read(self):
        report = self.cited(('https://note.example/a', 'https://x.example/b'))
        failure = SourceRetry('HTTP 503', reached=True)
        def page(url):
            if 'x.example' in url:
                raise failure
            return {'url':url, 'text':'1ヶ月に100人くらいの方と面談しています。'}
        calls = []
        met, absent = ('月100件の面談', 'supported', '1ヶ月に100人くらいの方と面談'), ('未経験でも使えます', 'not_found', '')
        def run(*rows):
            review.confirm_cited_sources(self.history, DAY, lambda *_: calls.append(1) or self.claims(*rows), fetch=page)
            return set(review.cited_source_checks(self.history, DAY, report))
        self.assertEqual(run(met, absent), set())
        # 一時的な失敗は次の回で読み直す。取得が認められない出典は待っても読めないため、裏付けなしと数を残して照合を終える。
        failure = SourceUnavailable('robots.txtで取得が認められていません')
        finished = {(self.observation['observation_id'], 'other')}
        self.assertEqual(run(met, absent), finished)
        self.assertEqual(run(met, absent), finished)
        self.assertEqual(len(calls), 2)
        claims = review.cited_source_checks(self.history, DAY, report)[(self.observation['observation_id'], 'other')]
        self.assertEqual([(claim['result'], claim['unread_sources']) for claim in claims], [('supported', 1), ('not_found', 1)])
        # 長いページや件数の上限で読み切れない出典は、読めない出典と同じに扱わない。
        target = review.cited_check_path(self.history, DAY, report['input_version'])
        proof = json.loads(target.read_text())
        for state in ('partial', 'skipped', 'retry'):
            with self.subTest(state):
                next(row for row in proof['sources'][self.observation['observation_id']] if 'x.example' in row['url'])['state'] = state
                target.write_text(json.dumps(proof, ensure_ascii=False))
                self.assertEqual(review.cited_source_checks(self.history, DAY, report), {})
        review.cited_check_path(self.history, DAY, report['input_version']).unlink()
        self.assertEqual(run(met), {(self.observation['observation_id'], 'other')})

    def test_failed_evaluation_is_retried_with_same_input_and_prior_attempt_is_kept(self):
        load = lambda *_: self.reference
        def failing(folder, *_):
            folder.mkdir()
            (folder / 'codex.log').write_text('起動失敗')
            raise ValueError('起動失敗')
        def succeeding(folder, *_):
            folder.mkdir()
            return self.both()
        self.assertEqual(review.review_day(self.root,self.history,ORIGIN,DAY,[self.record],failing,load_reference=load)['status'],'pending')
        result = review.review_day(self.root,self.history,ORIGIN,DAY,[self.record],succeeding,load_reference=load)
        self.assertEqual(result['status'],'reviewed')
        logs = list(review.report_path(self.history, DAY).parent.glob('evaluation-*/codex.log'))
        self.assertEqual([path.read_text() for path in logs],['起動失敗'])

    def test_unapproved_amount_cannot_pass_as_correct_additional_explanation(self):
        ref = {**self.reference, 'facts':{'services':[{'prices':[{'amount':598000}]}]}}
        old_answer = {**self.observation, 'answer':ANSWER + ' 月額29.8万円です。'}
        payload = copy.deepcopy(self.payload)
        payload['results'][0]['checks'][-1]['answer_quote'] = ''
        self.assertFalse(review.valid_results(payload,[old_answer],ref))
        payload['results'][0]['checks'][-1]['answer_quote'] = '月額29.8万円です。'
        self.assertFalse(review.valid_results(payload,[old_answer],ref))
        payload['results'][0]['checks'][-1]['status'] = 'incorrect'
        self.assertTrue(review.valid_results(payload,[old_answer],ref))
        new_answer = {**self.observation, 'answer':ANSWER + ' 月額598,000円です。'}
        payload['results'][0]['checks'][-1].update(status='correct',answer_quote='月額598,000円です。')
        self.assertTrue(review.valid_results(payload,[new_answer],ref))

    def test_invalid_results(self):
        self.assertTrue(review.valid_results(self.payload,[self.observation],self.reference))
        for result in (None,{},{'results':[]},{'results':[None]}, {'results':[{'observation_id':self.observation['observation_id'],'checks':[]}]}):
            self.assertFalse(review.valid_results(result,[self.observation],self.reference))
        for change in ({'field':'unknown'},{'field':'training'},{'status':'unknown'},{'answer_quote':'捏造'},
                       {'status':'correct','answer_quote':''},{'status':'missing'},{'status':'incorrect','answer_quote':''},
                       {'path':'/unknown/'},{'public_quote':'書かれていない'},{'public_status':'clear','public_quote':''},
                       {'public_status':'gap','improvement':''},{'reason':''},{'reason':False}):
            with self.subTest(change=change):
                payload=copy.deepcopy(self.payload); payload['results'][0]['checks'][0].update(change)
                self.assertFalse(review.valid_results(payload,[self.observation],self.reference))
        for check in (None,{}):
            payload=copy.deepcopy(self.payload); payload['results'][0]['checks'][0]=check
            self.assertFalse(review.valid_results(payload,[self.observation],self.reference))
        ref={'pages':{},'facts':{}}
        self.assertFalse(review.valid_results(self.payload,[self.observation],ref))
        payload=copy.deepcopy(self.payload)
        payload['results'][0]['checks'][4].update(answer_quote='')
        self.assertTrue(review.valid_results(payload,[self.observation],self.reference))

    def test_unobserved_pending_and_corrupt(self):
        for invalid in (None,{'質問ID':'Q106'},{**self.record,'検索状態':'未確認'}):
            self.assertIsNone(review.record_for_review(invalid,ORIGIN))
        private = {**self.record,'回答':ANSWER + ' https://a.example/x?token=abc'}
        self.assertEqual(review.record_for_review(private,ORIGIN)['answer'], ANSWER + ' https://a.example/x')
        self.assertEqual(review.review_day(self.root,self.history,ORIGIN,DAY,[],lambda *a:None)['status'],'unobserved')
        report=review.review_day(self.root,self.history,ORIGIN,DAY,[self.record],lambda *a:None,load_reference=lambda *_:{'pages':{}})
        self.assertEqual(report['status'],'pending')
        self.assertEqual(review.summary(self.history,DAY,self.root)['rows'],[])
        path=review.report_path(self.history,DAY)
        for content in ('{','[]'):
            path.write_text(content)
            self.assertEqual(review.read_report(self.history,DAY),{})

    def test_fetch_published_pages(self):
        def fetch(url):
            if url.endswith('/contact/'):
                raise OSError('network')
            if url.endswith('/about/approach/'):
                return b'bad','text/plain',[]
            return ANSWER.encode(),'text/html',[]
        with patch('public_checks.fetch',side_effect=fetch),patch('public_checks.Page',return_value=SimpleNamespace(main_text=[ANSWER])):
            ref = review.reference_data(self.root,ORIGIN)
        self.assertEqual(len(ref['pages']),len(review.PATHS)-2)
        self.assertEqual(ref['facts']['brand'],'SenpAI Lab')

    def test_status_missing_and_unconfirmed(self):
        self.checks[1].update(status='missing',answer_quote='')
        result=review.review_day(self.root,self.history,ORIGIN,DAY,[self.record],lambda *_:self.both(),load_reference=lambda *_:self.reference)
        self.assertEqual(review.summary(self.history,DAY,self.root)['rows'][0]['status'],'missing')
        result['rows'][0]['checks'][1]['status']='unconfirmed'
        review.write_json(review.report_path(self.history,DAY),result)
        self.assertEqual(review.summary(self.history,DAY,self.root)['rows'][0]['status'],'unconfirmed')
        result['rows'][0]['checks'][1]['status']='correct'
        review.write_json(review.report_path(self.history,DAY),result)
        self.assertEqual(review.summary(self.history,DAY,self.root)['rows'][0]['status'],'correct')


if __name__ == '__main__':
    unittest.main()
