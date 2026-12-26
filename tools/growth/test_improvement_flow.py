import copy
import json
import re
import shutil
from datetime import date, datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import brand_service_review as review
import improve
import insights
import knowledge
import open_items
import operating_schedule
import owner_interview
import round_reports
from monitor_common import JST
from search_rounds import CONFIG, web_catalog


class ImprovementFlowTest(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.history = self.root / 'history'
        self.private = self.root / 'private'
        self.private.mkdir()
        data = self.root / 'site/src/data'
        data.mkdir(parents=True)
        self.overrides = data / 'seo-overrides.json'
        self.overrides.write_text('{}')
        (data / 'site.json').write_text('{"services": []}')
        self.path = '/services/workflows/'
        self.quote = 'AIによる業務の仕組み化では仕事の流れを聞いて進めます。'
        html = '<title>AIによる業務の仕組み化｜明石 | senpai-lab</title><meta name="description" content="概要"><main>' + self.quote + '<script>無関係な内容</script></main>'
        for route in ('/', self.path):
            page = self.root / 'site/dist' / route.lstrip('/') / 'index.html'
            page.parent.mkdir(parents=True, exist_ok=True)
            page.write_text(html)
        self.end = date(2026, 12, 13)
        self.candidate = {'scope': 'overall', 'path': self.path, 'views': 180, 'clicks': 2, 'previous_views': 180, 'previous_clicks': 9}
        self.analysis = {'opportunities': [self.candidate], 'scopes': {
            'ga4': {'missing': [], 'previous_missing': [], 'current': {'link_rates': {}}},
            'overall': {'missing': [], 'previous_missing': [], 'current': {self.path: [200, 10]}},
            'generativeAi': {'missing': [], 'previous_missing': [], 'current': {}},
        }}
        self.proposal = {'decision': 'apply', 'reason': '実績に基づく改善', 'title': 'AIによる業務の仕組み化｜明石',
                         'description': '仕事の流れを聞き取り、課題に合わせてAIを使った業務の仕組みを整備する支援です。', 'quote': self.quote, 'cta': '', 'elegant_plan': '公開本文との照合と公開前検査',
                         'thinking': {key: {'finding': f'{key}の発見', 'evidence': '公開本文を照合'} for key in improve.THINKING_IDS}}
        feedback = self.root / improve.editorial_feedback.RULES_PATH
        feedback.parent.mkdir(parents=True)
        feedback.write_bytes((improve.ROOT / improve.editorial_feedback.RULES_PATH).read_bytes())
        self.rules = improve.editorial_feedback.load_rules(self.root, 'copy')
        self.review = {'passed': True, 'reason': '根拠あり', 'checks': {key: True for key in improve.CHECKS},
                       'thinking_review': {'passed': True, 'evidence': '30件の個別記録を評価'},
                       'elegant_checks': {key: {'status': 'PASS', 'evidence': '元ページと候補を確認', 'scope': f'{key}の候補評価'} for key in improve.QUALITY_IDS},
                       'feedback_checks': {rule['id']: {'passed': True, 'evidence': '公開本文と事業情報を確認した'} for rule in self.rules}}
        # 説明文と冒頭の補足文の両方を変える案。どちらも、更新直後は次の変更を待つ。
        self.whole = {**self.proposal, 'intro': '仕事の流れと、仕組みに必要な確認項目を整理し、実際に業務を進める際の仕上がりを確かめながら改善方法を考えます。'}
        self.agreed = {'passed': True, 'reason': '見送りに同意'}
        pages = {'/': {'text': ['公開済みの事業方針を紹介します。']}, self.path: {'text': [self.quote]}}
        self.review['site_consistency'] = {path: {'status': 'PASS', 'evidence': '元ページの条件と候補を照合', 'quote': pages[path]['text'][0]} for path in pages}
        patcher = patch.object(improve.site_consistency, 'capture', return_value=pages)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.status_file = self.history / 'improvements' / self.end.isoformat() / 'status.json'
        self.origin = 'https://senpai-lab.com'
        self.site = data / 'site.json'
        for module, name, value in ((improve, 'ROOT', self.root), (improve, 'HISTORY', self.history), (improve, 'PRIVATE', self.private),
                                    (improve, 'OVERRIDES', self.overrides), (improve, 'SITE_DATA', self.site), (improve.daily_top_pages, 'SITE_DATA', self.site)):
            patcher = patch.object(module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        # 承認された文の照合は本番のページを読むため、すべてのテストで差し替える。
        self.live = self.enterContext(patch.object(improve, 'fetch', side_effect=OSError('外部接続なし')))
        # 週に1件までの上限は test_weekly_limit で確かめる。ほかのテストは上限を外し、それぞれの規則だけを確かめる。
        self.week = self.enterContext(patch.object(improve, 'publication_week', return_value=(date.max, date.max)))
        # 1回分の改善に渡す観測・利用条件・AI。
        self.signals, self.permitted, self.ai = [], False, unittest.mock.Mock()
        # 既存の生成・検証・公開フローは本人確認を得た状態でテストする。
        self.interview_auto_answer = True
        owner_request = owner_interview.request

        def confirmed(*args, **kwargs):
            record = owner_request(*args, **kwargs)
            if self.interview_auto_answer and record['status'] == 'pending':
                return owner_interview.record_answers(self.history, record['id'], {
                    'answers': {key: 'テストの本人確認済み回答' for key in record['questions']},
                    'approved': True, 'public_answer_keys': list(record['questions']),
                    'confirmation': 'テストの明示同意',
                    'public_scope': {'target': record['target'], 'change': record['context']['change'],
                                     'fields': record['context']['fields'], 'description': '公開本文に基づく変更'},
                })
            return record

        patcher = patch.object(owner_interview, 'request', side_effect=confirmed)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_owner_interview_blocks_generation_and_reuses_request(self):
        self.interview_auto_answer = False
        self.enabled()
        with patch.object(self, 'ai') as ai, patch('improve.publish_data') as publish:
            self.improve(prepare_only=True)
            self.assertNotIn('pending_reason', json.loads(self.status_file.read_text()))
            self.improve()
            first = json.loads(self.status_file.read_text())
            self.assertEqual(first['pending_reason'], owner_interview.OWNER_CONFIRMATION)
            self.improve()
            second = json.loads(self.status_file.read_text())
            self.assertEqual(first['status'], 'pending')
            self.assertEqual(first['interview_id'], second['interview_id'])
            ai.assert_not_called()
            publish.assert_not_called()
        self.interview_auto_answer = True
        with patch.object(self, 'ai', side_effect=[self.proposal, self.review]), patch('improve.publish_data') as publish:
            self.improve()
            self.assertEqual(self.status(), 'updated')
            publish.assert_called_once()

    def test_owner_revocation_during_review_preserves_attempt_and_waits_for_new_answer(self):
        self.enabled()
        def generate(folder, prompt, schema):
            folder.mkdir(parents=True)
            (folder / 'result.json').write_text('{}')
            if folder.name == 'review':
                record = owner_interview.list_requests(self.history)[0]
                owner_interview.record_answers(self.history, record['id'], {'approved': False})
                self.interview_auto_answer = False
                return self.review
            return self.proposal
        with patch.object(self, 'ai', side_effect=generate), patch('improve.publish_data') as publish:
            self.improve()
            self.assertEqual(self.status(), 'pending')
            old = json.loads(self.status_file.read_text())['reapproval_version']
            self.improve()
            self.assertEqual(json.loads(self.status_file.read_text())['reapproval_version'], old)
            publish.assert_not_called()
        self.interview_auto_answer = True
        with patch.object(self, 'ai', side_effect=[self.proposal, self.review]), patch('improve.publish_data') as publish:
            self.improve()
            self.assertEqual(self.status(), 'updated')
            publish.assert_called_once()
        self.assertTrue((self.status_file.parent / 'attempt-history' / old / 'review/result.json').exists())

    def test_owner_scope_fields_and_missing_evidence_gate(self):
        self.interview_auto_answer = False
        self.enabled()
        page = self.root / 'site/dist' / self.path.lstrip('/') / 'index.html'
        original = page.read_text()
        page.unlink()
        with patch.object(self, 'ai') as ai:
            self.improve()
            self.assertIn('根拠', json.loads(self.status_file.read_text())['detail'])
            ai.assert_not_called()
            page.write_text(original)
            self.improve()
        record = owner_interview.list_requests(self.history)[0]
        with self.assertRaises(ValueError):
            owner_interview.record_answers(self.history, record['id'], {'approved': True, 'confirmation': '明示確認',
                'answers': dict.fromkeys(record['questions'], '確認済み'), 'public_answer_keys': ['intent'],
                'public_scope': {'target': self.path, 'change': 'title-description', 'fields': ['title'], 'description': 'タイトルのみ'}})
        with patch.object(self, 'ai') as ai, patch('improve.publish_data') as publish:
            self.improve()
            ai.assert_not_called()
            publish.assert_not_called()

    def test_weekly_limit_keeps_candidates_and_still_corrects_a_published_change(self):
        self.enabled()
        self.week.side_effect = operating_schedule.publication_week
        prior = self.history / 'improvements/2026-12-07/status.json'
        prior.parent.mkdir(parents=True)
        prior.write_text(json.dumps({'status': 'updated', 'origin': self.origin, 'path': '/', 'period_end': '2026-12-07', 'before': None, 'after': {'description': '前の説明'}}))
        with patch.object(self, 'ai') as ai, patch('improve.publish_data') as publish:
            self.improve()
            record = json.loads(self.status_file.read_text())
            self.assertEqual(record['status'], 'skipped')
            self.assertIn('今週（2026-12-07〜2026-12-13）の公開は / で済んでいます', record['detail'])
            ai.assert_not_called()
            publish.assert_not_called()
        # 公開した変更の見直しは、同じ週でも進める。
        candidate = {'id': 'rereview', 'path': self.path, 'scope': 'rereview', 'executable': True, 'blocked': None, 'recommendation': {}}
        self.status_file.unlink()
        with patch.object(improve, 'improvement_targets', return_value=[candidate]), patch.object(improve, 'rank', side_effect=lambda rows: rows), patch('search_rounds.select_improvement', side_effect=RuntimeError('選択へ進んだ')) as select:
            with self.assertRaisesRegex(RuntimeError, '選択へ進んだ'):
                self.improve()
        self.assertEqual([row['id'] for row in select.call_args.args[0]], ['rereview'])
        # 週が替われば、残した候補から選び直す。
        with patch.object(self, 'ai', side_effect=[self.whole, self.review]), patch('improve.publish_data') as publish:
            self.improve(self.end + timedelta(days=1))
            publish.assert_called_once()

    def test_weekly_limit_also_counts_the_day_production_was_verified(self):
        row = {'period_end': '2026-12-20'}
        days = lambda at: improve.publication_days(row, at and {'state': 'verified', 'verified_at': at}, {}, date(2026, 12, 28))
        self.assertEqual(days(None), ['2026-12-20'])
        # 日曜に判断し、月曜に載った変更は、どちらの週の1件にも数える。日付は日本時間で見る。
        self.assertEqual(days('2026-12-20T16:00:00+00:00'), ['2026-12-20', '2026-12-21'])
        # 判断から何日たっても、本番に載った日を数える。
        self.assertEqual(days('2026-12-27T10:00:00+09:00'), ['2026-12-20', '2026-12-27'])
        # 公開待ちの変更は今日にも載りうるため、今週の1件に数える。手動の対応へ切り替わったら、ほかの改善を止めない。
        for release, expected in (({'status': 'submitted'}, ['2026-12-20', '2026-12-28']), ({}, ['2026-12-20']),
                                  ({'status': 'submitted', 'check_failures': {'count': improve.open_items.CHECK_LIMIT}}, ['2026-12-20'])):
            self.assertEqual(improve.publication_days(row, {'state': 'waiting'}, release, date(2026, 12, 28)), expected)

    def test_a_change_still_waiting_for_production_uses_this_week(self):
        self.enabled()
        self.week.side_effect = operating_schedule.publication_week
        prior = self.history / 'improvements/2026-11-29/status.json'
        prior.parent.mkdir(parents=True)
        prior.write_text(json.dumps({'status': 'updated', 'origin': self.origin, 'path': '/', 'period_end': '2026-11-29', 'before': None, 'after': {'description': '前の説明'}}))
        release = self.history / 'releases/2026-11-29-daily.json'
        release.parent.mkdir(parents=True)
        release.write_text(json.dumps({'status': 'submitted'}))
        with patch.object(self, 'ai') as ai:
            self.improve()
            ai.assert_not_called()
        self.assertEqual(self.status(), 'skipped')

    def test_unsettled_candidates_go_behind_others(self):
        """検証の失敗や対象ページの実物待ちが続いても、同じ候補だけを毎日選ばない。"""
        self.enabled()
        (self.root / 'site/dist' / self.path.lstrip('/') / 'index.html').unlink()
        self.improve()
        record = json.loads(self.status_file.read_text())
        self.assertTrue(record['page_missing'])
        for row in (record, {**record, 'status': 'failed', 'page_missing': None}):
            self.status_file.write_text(json.dumps(row))
            with patch('search_rounds.select_improvement', side_effect=RuntimeError('選択へ進んだ')) as select, self.assertRaisesRegex(RuntimeError, '選択へ進んだ'):
                self.improve(self.end + timedelta(days=1))
            self.assertEqual([(row['recommendation_id'], row['status']) for row in select.call_args.args[3]], [(record['recommendation_id'], 'skipped')])

    def test_elegant_review_requires_each_thinking_method_and_quality_condition(self):
        self.assertTrue(improve.thinking_complete(self.proposal))
        self.assertFalse(improve.thinking_complete({**self.proposal, 'thinking': {}}))
        self.assertFalse(improve.thinking_complete({**self.proposal, 'elegant_plan': ''}))
        self.assertFalse(improve.thinking_complete({**self.proposal, 'thinking': {**self.proposal['thinking'], 'TH01': ' '}}))
        self.assertTrue(improve.elegant_passed(self.review))
        self.assertFalse(improve.elegant_passed({**self.review, 'elegant_checks': {}}))
        self.assertFalse(improve.elegant_passed({**self.review, 'elegant_checks': {**self.review['elegant_checks'], 'G1': {'status': '未確認', 'evidence': '比較待ち'}}}))
        self.assertFalse(improve.elegant_passed({**self.review, 'elegant_checks': {**self.review['elegant_checks'], 'G1': {'status': 'PASS', 'evidence': ''}}}))

    def enabled(self):
        self.permitted = True

    def improve(self, end=None, **options):
        """定点検索の回が渡すものをそろえて、1回分の改善を動かす。"""
        improve.run(self.origin, end or self.end, **options, daily={
            'analysis': self.analysis, 'signals': self.signals, 'settings': {'subscription_only': self.permitted}, 'generator': self.ai})

    def analysed(self, day=None, by=('Codex', 'Claude Code')):
        """その日の上位ページの分析。1件しか読めず10件に届かないが、読めた分には by のAIの判断が残っている。"""
        path = self.history / 'top-pages' / f'{day or self.end}.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'date': str(day or self.end), 'analyzed_at': f'{day or self.end}T07:40:00+09:00', 'unread': [], 'points': [], 'complete': False,
                                    'sites': [{'id': 'P1', 'url': 'https://example.com/', 'strengths': dict.fromkeys(by, '進め方が分かる')}]}))

    def observe(self, at):
        """対象のページに関わる検索語を、at に観測した定点検索の1回分。"""
        day, hour = at[:10], int(at[11:13])
        folder = self.history / 'aio/intraday' / day / f'{hour:02d}'
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'status.json').write_text(json.dumps({'origin': self.origin, 'date': day, 'slot': hour, 'status': 'partial', 'started_at': at, 'providers': [],
                                                        'web_provider_queries': {'bing': ['S103']}}))
        term = web_catalog()['S103']
        self.assertEqual(term['照合先'], self.path)
        (folder / 'bing-S103.json').write_text(json.dumps({
            'query_id': 'S103', 'query': term['検索語'], 'provider': 'bing', 'observed_at': at, 'status': 'observed', 'results': [{'url': 'https://example.com/', 'title': '他社'}],
            'search_context': {'session': 'work-chrome-incognito', 'session_isolated': True, 'account': 'signed-out', 'query_confirmed': True,
                               'language_requested': 'ja', 'region_requested': 'jp', 'personalization': 'fresh-session'}}))

    def published(self):
        """最初の変更が本番に載ったことを確かめた記録を置く。効果は、確かめた後の観測だけで測る。"""
        publication = self.history / 'search-cycle/publication' / f'{self.end}.json'
        publication.parent.mkdir(parents=True, exist_ok=True)
        publication.write_text(json.dumps({'origin': self.origin, 'path': self.path, 'verified_at': f'{self.end}T10:00:00+09:00'}))
        patcher = patch('improve.published_change', return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def compared(self, day, **result):
        """公開した日の前後28日を比べた結果を置く。"""
        patcher = patch.object(improve.official_signals, 'compare', return_value={'observation_end': day.isoformat(), 'views': 200, **result})
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def context(prompt):
        """AIへ渡した資料。前半の指示文の後ろに、JSONで1つ付く。"""
        return json.loads(prompt[prompt.index('{'):])

    def status(self):
        return json.loads(self.status_file.read_text())['status']

    def test_publication_needs_the_actual_changed_html(self):
        item={'path':self.path,'after':{'title':'仕事の仕組み','description':'確認された説明','intro':'具体的な手順','cta':'相談'}}
        html=b'<title>old</title><main>old</main>'
        with patch('improve.fetch',return_value=(html,'text/html',[])):
            self.assertFalse(improve.published_change(item,self.origin))
        html='<title>仕事の仕組み | senpai-lab</title><meta name="description" content="確認された説明"><main>具体的な手順、相談</main>'.encode()
        with patch('improve.fetch',return_value=(html,'text/html',[])):
            self.assertTrue(improve.published_change(item,self.origin))
        with patch('improve.fetch',return_value=(html.replace(b'senpai-lab', b'SenpAI Lab'),'text/html',[])):
            self.assertTrue(improve.published_change(item,self.origin))
        with patch('improve.fetch',side_effect=OSError()):
            self.assertFalse(improve.published_change(item,self.origin))

    def test_daily_selection_and_visible_intro_applied_once(self):
        intro='仕事の流れと、仕組みに必要な確認項目を整理し、実際に業務を進める際の仕上がりを確かめながら改善方法を考えます。'
        proposal={**self.proposal,'intro':intro}
        generated=unittest.mock.Mock(side_effect=[proposal,self.review])
        daily={'analysis':self.analysis,'signals':[],'settings':{'subscription_only':True},'generator':generated}
        with patch('improve.publish_data') as publish:
            improve.run(self.origin,self.end,daily=daily)
            improve.run(self.origin,self.end,daily=daily)
        self.assertEqual(generated.call_count,2)
        self.assertEqual(publish.call_count,1)
        self.assertEqual(publish.call_args.args[2][self.path]['intro'],intro)
        self.assertTrue((self.status_file.parent/'selection.json').is_file())

    def judge_brand(self, day, *fields):
        """12月 day 日の指名回答を評価する。fields の項目だけに、同じページの説明不足がある。"""
        record = {'AI': 'codex', '質問ID': 'Q101', '質問': 'SenpAI Labの支援内容は？', '回答': self.quote, '取得状態': '取得成功', '検索状態': '確認済み', '取得終了': f'2026-12-{day}T07:05:00+09:00'}
        reference = {'pages': {path: {'text': self.quote, 'url': self.origin + path} for path in review.PATHS}, 'facts': {}}
        checks = [{'field': field, 'status': 'correct', 'answer_quote': self.quote, 'path': self.path, 'public_status': 'clear', 'public_quote': self.quote, 'reason': '一致', 'improvement': ''}
                  | ({'status': 'missing', 'answer_quote': '', 'public_status': 'gap', 'public_quote': '', 'improvement': '提供範囲を明記'} if field in fields else {})
                  for field in review.FIELDS]
        answer = {'results': [{'observation_id': review.record_for_review(record, self.origin)['observation_id'], 'checks': checks}]}
        result = review.review_day(self.root, self.history, self.origin, date(2026, 12, day), [record], lambda *_: {'codex': answer, 'claude': answer}, load_reference=lambda *_: reference)
        self.assertEqual(result['status'], 'reviewed')

    def brand_gaps(self, days=0):
        """改善候補に出る指名回答の説明不足を、回答の日と項目で返す。"""
        self.signals = review.candidates(self.history, self.end + timedelta(days=days), [], self.root)
        return [(seen['observed_on'], [check['field'] for check in row['brand_description_findings']]) for row in self.signals for seen in row['observations']]

    def test_publishing_another_change_of_the_page_keeps_the_brand_gap_until_it_is_judged(self):
        gap, item = [('2026-12-10', ['workflows'])], lambda slot, days=0: json.loads(self.of_round(slot, days).read_text())
        def run(slot, *answers, days=0):
            generated, daily = self.daily(*answers, slot=slot, signals=self.signals)
            decided.now.return_value = datetime.combine(self.end + timedelta(days=days), time(slot, 20), tzinfo=JST)
            improve.run(self.origin, self.end + timedelta(days=days), daily=daily)
            return generated
        with patch.object(review, 'datetime', wraps=datetime) as reviewed, patch.object(improve, 'datetime', wraps=datetime) as decided, patch('improve.publish_data'):
            reviewed.now.return_value = datetime(2026, 12, 13, 7, 10, tzinfo=JST)
            self.judge_brand(10, 'workflows')
            run(7, self.whole, self.review)
            self.assertEqual((item(7)['status'], item(7)['recommendation_id']), ('updated', insights.recommendation_id(self.candidate)))
            self.analysis['opportunities'] = []
            release = self.history / 'releases/2026-12-13-07-daily.json'
            release.parent.mkdir()
            release.write_text(json.dumps({'status': 'submitted'}))
            # 公開待ちと、公開した直後の観測待ちの間は、同じページを重ねて変えない。説明不足は候補に残る。
            self.assertEqual(self.brand_gaps(), gap)
            run(13).assert_not_called()
            self.assertIn('前の変更の公開待ち 1ページ', item(13)['detail'])
            release.write_text(json.dumps({'status': 'published', 'verified_at': '2026-12-13T14:00:00+09:00'}))
            self.assertEqual(self.brand_gaps(1), gap)
            run(7, days=1).assert_not_called()
            self.assertIn('更新直後の待ち 1件', item(7, 1)['detail'])
            # 観測がそろえば説明不足を判断し、それを渡した変更の公開を始めたら出し直さない。
            self.observe('2026-12-14T07:20:00+09:00')
            self.assertEqual(self.brand_gaps(2), gap)
            run(7, self.whole, self.review, days=2)
            self.assertEqual((item(7, 2)['status'], [row['field'] for row in item(7, 2)['finding_ids']]), ('updated', ['workflows']))
            (release.parent / '2026-12-15-07-daily.json').write_text(json.dumps({'status': 'submitted'}))
            self.assertEqual(self.brand_gaps(2), [])

    def test_a_skip_closes_only_the_brand_gaps_it_was_given(self):
        self.enabled()
        self.analysis['opportunities'] = []
        with patch.object(review, 'datetime', wraps=datetime) as reviewed, patch.object(improve, 'datetime', wraps=datetime) as decided, patch('improve.publish_data') as publish:
            for hour, day, fields in ((7, 10, ['workflows', 'training']), (13, 11, ['identity'])):
                reviewed.now.return_value = datetime(2026, 12, 13, hour, 10, tzinfo=JST)
                decided.now.return_value = datetime(2026, 12, 13, hour, 20, tzinfo=JST)
                self.judge_brand(day, *fields)
                # 先の見送りより前の回答でも、その判断が見ていない説明不足は次の判断へ渡す。
                self.assertEqual(self.brand_gaps(), [(f'2026-12-{day}', fields)])
                self.ai = unittest.mock.Mock(side_effect=[{**self.proposal, 'decision': 'skip', 'reason': '本文に説明がある'}, self.agreed])
                self.status_file = self.history / f'improvements/2026-12-13-{hour:02d}/status.json'
                improve.run(self.origin, self.end, daily={'analysis': self.analysis, 'signals': self.signals, 'settings': {'subscription_only': True}, 'generator': self.ai, 'slot': hour})
                self.assertEqual(self.status(), 'skipped')
                self.assertEqual(len(self.context(self.ai.call_args_list[0].args[1])['brand_description_findings']), len(fields))
                # 見送った説明不足は、次の回の候補に出さない。
                self.assertEqual(self.brand_gaps(), [])
        publish.assert_not_called()

    def test_daily_generation_receives_only_fitting_differences_of_the_page(self):
        gaps=[{'feature':'検索用の説明文に対象者がある','support':self.quote,'changes':['対象者を示す']}]
        for found in (gaps,[]):
            generated=unittest.mock.Mock(side_effect=[self.proposal,self.review])
            daily={'analysis':self.analysis,'signals':[],'settings':{'subscription_only':True},'generator':generated}
            with self.subTest(found=bool(found)),patch('improve.publish_data'),patch.object(improve.ranking_pages,'gaps_for',return_value=found) as gaps_for:
                self.status_file.unlink(missing_ok=True)
                self.overrides.write_text('{}')
                improve.run(self.origin,self.end,daily=daily)
            self.assertEqual(gaps_for.call_args.args[:2],(self.history,self.path))
            prompt=generated.call_args_list[0].args[1]
            self.assertEqual('"ranking_page_gaps_rule"' in prompt,bool(found))
            self.assertEqual('対象者を示す' in prompt,bool(found))

    def test_adopted_search_practices_reach_the_generation(self):
        adopted=[{'id':'20261213-1','topic':'説明文','change':'結論を先に書く','url':'https://example.com/a','field':'copy','reasons':{'codex':'内部の理由'}}]
        for found in (adopted,[]):
            generated=unittest.mock.Mock(side_effect=[self.proposal,self.review])
            daily={'analysis':self.analysis,'signals':[],'settings':{'subscription_only':True},'generator':generated}
            with self.subTest(found=bool(found)),patch('improve.publish_data'),patch.object(improve.search_practices,'open_points',return_value=found) as points:
                self.status_file.unlink(missing_ok=True)
                self.overrides.write_text('{}')
                improve.run(self.origin,self.end,daily=daily)
            prompt=generated.call_args_list[0].args[1]
            self.assertEqual('結論を先に書く' in prompt,bool(found))
            self.assertNotIn('内部の理由',prompt)
            points.assert_called_once_with(self.history,'copy')

    def test_points_from_top_pages_reach_generation_and_the_decision_is_recorded(self):
        points=[{'id':'20261213-1','field':'description','change':'進め方を先に伝える','evidence':self.quote}]
        skip={'decision':'skip','reason':'すでに伝わっている','top_page_points':[]}
        for proposal,used,state in (({**self.proposal,'top_page_points':['20261213-1','知らない点']},['20261213-1'],'updated'),(skip,[],'skipped')):
            generated=unittest.mock.Mock(side_effect=[proposal,self.review])
            daily={'analysis':self.analysis,'signals':[],'settings':{'subscription_only':True},'generator':generated}
            with self.subTest(state=state),patch('improve.publish_data'),patch.object(improve.daily_top_pages,'points_for',return_value=points) as points_for:
                self.status_file.unlink(missing_ok=True)
                self.overrides.write_text('{}')
                improve.run(self.origin,self.end,daily=daily)
                self.assertEqual(points_for.call_args.args,(self.history,self.path,self.end))
                self.assertIn('進め方を先に伝える',generated.call_args_list[0].args[1])
                self.assertEqual(self.status(),state)
                self.assertEqual(json.loads(self.status_file.read_text())['top_page_points'],{'given':['20261213-1'],'used':used})

    def daily(self, *answers, **extra):
        generated = unittest.mock.Mock(side_effect=answers)
        return generated, {'analysis': self.analysis, 'signals': [], 'settings': {'subscription_only': True}, 'generator': generated, **extra}

    def decide_point(self, **fields):
        """上位10ページの分析が残す形で、両AIが合うと判断した反映点を1件置く。"""
        folder = self.history / 'top-pages'
        folder.mkdir(parents=True, exist_ok=True)
        (folder / '2026-12-12.json').write_text(json.dumps({'date': '2026-12-12', 'sites': [], 'unread': [], 'points': [
            {'id': '20261212-1', 'path': self.path, 'field': 'description', 'change': '進め方を先に伝える', 'quote': self.quote, 'state': 'fit', **fields}]}))

    def test_point_is_applied_without_any_search_candidate_and_keeps_its_id(self):
        self.analysis['opportunities'] = []
        self.decide_point()
        generated, daily = self.daily({**self.proposal, 'top_page_points': ['20261212-1']}, self.review)
        with patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end, daily=daily)
        record = json.loads(self.status_file.read_text())
        self.assertEqual((record['status'], record['recommendation_id'], record['top_page_points']['used']), ('updated', 'top-point-20261212-1', ['20261212-1']))
        publish.assert_called_once()
        self.assertEqual([row['state'] for row in improve.daily_top_pages.points(self.history, self.end)], ['publishing'])
        # 数値の比較対象がない反映点でも、後の回の効果測定を止めない。
        later = self.end + timedelta(days=22)
        self.analysed(later)
        with patch('improve.published_change', return_value=True):
            improve.run(self.origin, later, daily=daily)
        self.assertEqual(json.loads((self.history / 'improvements' / later.isoformat() / 'status.json').read_text())['status'], 'skipped')

    def body_point(self):
        """本文の1つの文を書き換える反映点と、包括承認。対象の文は公開ページに載っている。"""
        self.analysis['opportunities'] = []
        self.interview_auto_answer = False
        owner_interview.set_standing(self.history, '本人の許可の記録')
        site = {'brand': 'SenpAI Lab', 'services': [{'slug': 'workflows', 'price': '月額5万円', 'scenarios': ['AIの使い方が分からない', self.quote]}]}
        self.site.write_text(json.dumps(site, ensure_ascii=False, indent=4))
        self.decide_point(field='body', place='services.workflows.scenarios.1', current=self.quote)
        text = self.quote + 'いまの手順で困っている点も一緒に確かめます。'
        return {**self.proposal, 'title': 'AIによる業務の仕組み化｜明石', 'description': '概要', 'intro': '', 'body': text, 'top_page_points': []}

    def test_body_point_changes_exactly_one_sentence_of_the_site_data(self):
        proposal, before = self.body_point(), self.site.read_text()
        facts = {'published_facts_only': {'passed': True, 'unsupported': [], 'evidence': '公開本文と照合'}}
        generated, daily = self.daily(proposal, {**self.review, **facts})
        with patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end, daily=daily)
        record = json.loads(self.status_file.read_text())
        self.assertEqual((record['status'], record['recommendation_id'], record['path'], record['place']),
                         ('updated', 'top-point-20261212-1', self.path, 'services.workflows.scenarios.1'))
        self.assertEqual((record['before'], record['after'], record['top_page_points']['used']),
                         ({'body': self.quote}, {'body': proposal['body']}, ['20261212-1']))
        path, previous, updated, _ = publish.call_args.args
        text = publish.call_args.kwargs['text']
        self.assertEqual((path, previous, json.loads(text)), (self.site, json.loads(before), updated))
        self.assertEqual(text, before.replace(self.quote, proposal['body']))
        self.assertTrue(improve.site_text.reviewed(before, text, record))
        self.assertEqual(record['output_version'], owner_interview.fingerprint(updated))
        prompt = generated.call_args_list[0].args[1]
        self.assertIn('"body_text": {"place": "services.workflows.scenarios.1"', prompt)
        self.assertNotIn('current_intro', prompt)
        self.assertIn('body', generated.call_args_list[0].args[2]['required'])
        # 本番の照合は、変えた文が本文に載ったことで確かめる。
        page = '<title>x</title><main>{}</main>'
        for shown, expected in ((self.quote, False), (proposal['body'], True)):
            with patch('improve.fetch', return_value=(page.format(shown).encode(), 'text/html', [])):
                self.assertEqual(improve.published_change(record, self.origin), expected)

    def test_body_is_not_published_without_both_judgments_or_beyond_the_range(self):
        proposal = self.body_point()
        rejected = {**self.review, 'published_facts_only': {'passed': False, 'unsupported': ['新しい事実'], 'evidence': '公開本文にない'}}
        for answer in (rejected, {**self.review, 'passed': False}, self.review):
            generated, daily = self.daily(proposal, answer)
            with self.subTest(review=answer.get('published_facts_only')), patch('improve.publish_data') as publish:
                improve.run(self.origin, self.end, daily=daily)
                self.assertEqual(self.status(), 'rejected')
                publish.assert_not_called()
                self.status_file.unlink()
        for name, body in {'料金': self.quote + '料金は後から決めます。', '数値': self.quote + '3回で終わります。', '地域': self.quote + '明石で支援します。',
                           '連絡先': self.quote + '電話でも伺います。', 'URL': self.quote + 'https://example.com/をご覧ください。', '長さ': self.quote + 'あ' * 121,
                           '3つの文': self.quote + '聞きます。試します。直します。', '書き換え': 'AIによる業務の仕組み化では、いまの仕事の流れを聞いてから進めます。'}.items():
            generated, daily = self.daily({**proposal, 'body': body}, self.review)
            with self.subTest(owner=name), patch('improve.publish_data') as publish:
                improve.run(self.origin, self.end, daily=daily)
                record = json.loads(self.status_file.read_text())
                self.assertEqual((record['status'], record['pending_reason'], record['owner_change']),
                                 ('pending', owner_interview.OWNER_CONFIRMATION, [{'field': 'body', 'before': self.quote, 'after': body}]))
                publish.assert_not_called()
                self.status_file.unlink()
        for name, change in {'題名': {'title': '新しい題名'}, '説明文': {'description': '別の説明文'}, '冒頭文': {'intro': '加えた補足文'},
                             '強い主張': {'body': proposal['body'] + '必ず'}, '改行': {'body': proposal['body'] + '\n次の文'},
                             '同じ文': {'body': self.quote}, '根拠': {'quote': '公開本文にない根拠の文章です。'}}.items():
            generated, daily = self.daily({**proposal, **change}, self.review)
            with self.subTest(change=name), patch('improve.publish_data') as publish, self.assertRaises(ValueError):
                improve.run(self.origin, self.end, daily=daily)
            self.assertEqual(self.status(), 'failed')
            self.assertEqual(generated.call_count, 1)
            publish.assert_not_called()
        # 対象の文が公開ページに載っていなければ、書き換えても本番で照合できない。
        page = self.root / 'site/dist' / self.path.lstrip('/') / 'index.html'
        page.write_text(page.read_text().replace('<main>' + self.quote, '<main>根拠にできる別の文章が載っています。'))
        generated, daily = self.daily({**proposal, 'quote': '根拠にできる別の文章が載っています。'}, self.review)
        with patch('improve.publish_data') as publish, self.assertRaises(ValueError):
            improve.run(self.origin, self.end, daily=daily)
        publish.assert_not_called()

    def test_protected_words_in_description_and_intro_wait_for_the_owner_even_with_an_approval(self):
        intro = '仕事の流れと、仕組みに必要な確認項目を整理し、実際に業務を進める際の仕上がりを確かめながら改善方法を考えます。'
        for approved in (False, True):
            for change in ({'description': self.proposal['description'] + '料金も相談できます。'}, {'description': self.proposal['description'] + '神戸の企業にも伺います。'},
                           {'intro': intro + '実績もあります。'}, {'intro': intro + '費用は２万円です。'}):
                self.interview_auto_answer = approved
                owner_interview.set_standing(self.history, None if approved else '本人の許可の記録')
                generated, daily = self.daily({**self.proposal, **change}, self.review)
                with self.subTest(approved=approved, change=change), patch('improve.publish_data') as publish:
                    improve.run(self.origin, self.end, daily=daily)
                    improve.run(self.origin, self.end, daily=daily)
                    publish.assert_not_called()
                    # 評価へ進めず、同じ版を同じ回で作り直さない。
                    self.assertEqual(generated.call_count, 1)
                    record = json.loads(self.status_file.read_text())
                    self.assertIn('本人の確認が必要です', record['detail'])
                    asked = next(row for row in owner_interview.list_requests(self.history) if row['id'] == record['interview_id'])
                    self.assertIn(next(iter(change.values())), asked['questions']['decision'])
                    if not approved:
                        self.assertEqual(asked['status'], 'pending')
                        self.assertEqual(open_items._improvements(self.history, {})[f'improvement:{record["recommendation_id"]}']['owner'], 'owner')
                    self.status_file.unlink()

    def test_consultation_button_waits_for_the_owner_without_stopping_other_candidates(self):
        cta = {**self.candidate, 'scope': 'ga4', 'path': '/'}
        for standing in ('本人の許可の記録', None):
            owner_interview.set_standing(self.history, standing)
            self.analysis['opportunities'] = [cta]
            generated, daily = self.daily()
            improve.run(self.origin, self.end, daily=daily)
            self.assertIn('本人の確認が必要', json.loads(self.status_file.read_text())['detail'])
            candidates = json.loads((self.status_file.parent / 'candidates.json').read_text())['candidates']
            self.assertEqual([(row['id'], row['blocked']) for row in candidates], [('cta-home', 'owner')])
            generated.assert_not_called()
            self.status_file.unlink()
        self.analysis['opportunities'] = [cta, self.candidate]
        generated, daily = self.daily(self.proposal, self.review)
        with patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end, daily=daily)
        self.assertEqual(json.loads(self.status_file.read_text())['path'], self.path)
        self.assertEqual(set(publish.call_args.args[2]), {self.path})

    def test_closed_publication_returns_the_page_to_the_candidates(self):
        prior = self.history / 'improvements/2026-12-13-07/status.json'
        prior.parent.mkdir(parents=True)
        prior.write_text(json.dumps({'status': 'updated', 'path': self.path, 'period_end': self.end.isoformat(), 'cycle_id': '2026-12-13-07',
                                     'recorded_at': '2026-12-13T07:30:00+09:00', 'recommendation_id': insights.recommendation_id(self.candidate)}))
        release = self.history / 'releases/2026-12-13-07-daily.json'
        release.parent.mkdir()
        release.write_text(json.dumps({'status': 'submitted'}))
        generated, daily = self.daily(self.proposal, self.review, slot=13)
        status = self.history / 'improvements/2026-12-13-13/status.json'
        improve.run(self.origin, self.end, daily=daily)
        self.assertIn('公開待ち', json.loads(status.read_text())['detail'])
        status.unlink()
        release.write_text(json.dumps({'status': 'submitted', 'resolution': {'status': 'pull_request_closed'}}))
        with patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end, daily=daily)
        self.assertEqual(json.loads(status.read_text())['status'], 'updated')
        publish.assert_called_once()

    def supplement(self, **fields):
        """両AIが検収した、既存FAQへの補足の候補。"""
        self.analysis['opportunities'] = []
        self.interview_auto_answer = False
        owner_interview.set_standing(self.history, '本人の許可の記録')
        answer = '繰り返している仕事を伺って相談します。'
        pages = {'/': {'title': ['事業'], 'text': ['公開済みの事業方針を紹介します。'], 'structured_data': []}, self.path: {'title': ['業務'], 'text': [self.quote], 'structured_data': [
            {'@type': 'FAQPage', 'mainEntity': [{'@id': f'{self.origin}{self.path}#faq-scope', 'name': 'どんな仕事を頼めますか？', 'acceptedAnswer': {'text': answer + '\n箇条書きの項目'}}]}]}}
        patcher = patch.object(improve.site_consistency, 'capture', return_value=pages)
        patcher.start()
        self.addCleanup(patcher.stop)
        page = self.root / 'site/dist' / self.path.lstrip('/') / 'index.html'
        page.write_text(page.read_text().replace('<script>', f'<details>{answer}</details><script>'))
        self.editorial = self.history / 'search-cycle/2026-12-12/editorial/status.json'
        self.editorial.parent.mkdir(parents=True)
        self.editorial.write_text(json.dumps({'status': 'ready', 'reviewed_by': ['codex', 'claude'], 'input_version': 'c' * 64, 'observed_at': '2026-12-12T08:00:00+09:00', 'proposal': {
            'decision': 'existing_faq', 'path': self.path, 'faq_id': 'scope', 'question': 'どんな仕事を頼めますか？', 'gap': '始め方の説明が足りない',
            'proposal': '完成の条件を先に決めてから始めることを補足する。', **fields},
            'evidence': [{'key': 'note:1', 'title': '記事', 'url': 'https://note.com/x', 'quote': '完成の条件を先に決めてから始めます。', 'textHash': 'h'}]}))
        facts = {'published_facts_only': {'passed': True, 'unsupported': [], 'evidence': '公開済みの発信と照合'}}
        return {**self.proposal, 'description': '概要', 'intro': '', 'body': '完成の条件を先に決めてから始めます。', 'top_page_points': []}, {**self.review, **facts}

    def faq_page(self, answer, structured, other='', *, identifier='scope', question='どんな仕事を頼めますか？'):
        """よくある質問の回答1件と、同じ質問の構造化データがある公開ページ。other は回答の外の本文。"""
        entity = {'@type': 'FAQPage', 'mainEntity': [{'@type': 'Question', '@id': f'{self.origin}{self.path}#faq-{identifier}', 'name': question,
                                                      'acceptedAnswer': {'@type': 'Answer', 'text': structured}}]}
        return (f'<title>x</title><script type="application/ld+json">{json.dumps(entity)}</script><main>{other}'
                f'<section><details id="faq-{identifier}"><summary>{question}</summary><p>{answer}</p></details></section></main>')

    def test_reviewed_faq_supplement_is_published_through_the_same_path(self):
        self.overrides.write_text(json.dumps({self.path: {'intro': '今の補足文'}, '/': {'title': '題名'}}))
        proposal, review = self.supplement()
        generated, daily = self.daily(proposal, review)
        with patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end, daily=daily)
        record = json.loads(self.status_file.read_text())
        self.assertEqual((record['status'], record['recommendation_id'], record['path']), ('updated', 'editorial-2026-12-12', self.path))
        path, previous, updated, _ = publish.call_args.args
        self.assertEqual(updated, {**previous, self.path: {'intro': '今の補足文', 'faq': {'scope': proposal['body']}}})
        self.assertEqual(path, self.overrides)
        prompt = generated.call_args_list[0].args[1]
        self.assertTrue(improve.site_text.reviewed(json.dumps(previous), json.dumps(updated), record))
        context = json.loads(prompt[prompt.index('{"'):])
        self.assertEqual(context['faq_supplement']['current'], '繰り返している仕事を伺って相談します。')
        self.assertEqual(context['faq_supplement']['evidence'], [{'title': '記事', 'url': 'https://note.com/x', 'quote': '完成の条件を先に決めてから始めます。'}])
        text, before = proposal['body'], '繰り返している仕事を伺って相談します。'
        shown, plain = f'{before}{text}', f'今の補足文<p>{text}</p>'
        for name, html, expected in (('回答と構造化データの両方', self.faq_page(shown, shown), True), ('公開前', self.faq_page(before, before), False),
                                     # 対象の質問の回答に入っていなければ、ページのどこにあっても公開済みとしない。
                                     ('別の段落だけ', self.faq_page(before, before, plain), False), ('別の段落と構造化データ', self.faq_page(before, shown, plain), False),
                                     ('回答だけ', self.faq_page(shown, before), False), ('別の質問', self.faq_page(shown, shown, identifier='fee'), False),
                                     ('質問が変わった', self.faq_page(shown, shown, question='費用はいくらですか？'), False)):
            with self.subTest(shown=name), patch('improve.fetch', return_value=(html.encode(), 'text/html', [])):
                self.assertEqual(improve.published_change(record, self.origin), expected)
        # 後の編集で置き換わったかも、同じ質問の回答で確かめる。
        later = {'faq': {'scope': '後の編集の補足。'}}
        for name, answer, expected in (('自分の補足のまま', shown, False), ('後の補足', before + '後の編集の補足。', True)):
            with self.subTest(replaced=name), patch('improve.fetch', return_value=(self.faq_page(answer, answer, '<p>後の編集の補足。</p>').encode(), 'text/html', [])):
                self.assertEqual(improve.replaced_by(record, self.origin, later), expected)
        # 比べる数値がなくても、後の回の効果測定を止めない。
        with patch('improve.published_change', return_value=True):
            improve.run(self.origin, self.end + timedelta(days=22), daily=self.daily({'decision': 'skip', 'reason': '十分'}, self.agreed)[1])

    def test_faq_supplement_keeps_the_same_checks_and_only_existing_questions(self):
        proposal, review = self.supplement()
        for change, expected in (({'body': proposal['body'] + '費用もご案内します。'}, 'pending'), ({'body': '聞きます。試します。直します。'}, 'pending')):
            generated, daily = self.daily({**proposal, **change}, review)
            with self.subTest(change=change), patch('improve.publish_data') as publish:
                improve.run(self.origin, self.end, daily=daily)
                self.assertEqual(self.status(), expected)
                publish.assert_not_called()
                self.status_file.unlink()
        generated, daily = self.daily(proposal, {**review, 'passed': False})
        with patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end, daily=daily)
            self.assertEqual(self.status(), 'rejected')
            self.status_file.unlink()
            saved = json.loads(self.editorial.read_text())
            # 検収した後に質問が変わった候補は、別の回答へ足さない。
            self.editorial.write_text(json.dumps({**saved, 'proposal': {**saved['proposal'], 'question': '前の質問'}}))
            generated, daily = self.daily()
            improve.run(self.origin, self.end, daily=daily)
            self.assertIn('質問が変わった', json.loads(self.status_file.read_text())['detail'])
            self.status_file.unlink()
            # 変わった質問への検討は1回で終え、同じ版をもう一度候補にしない。
            self.assertEqual(open_items.faq_supplements(self.history), [])
            saved = {**saved, 'input_version': 'd' * 64}
            # 新しいFAQと、両AIの検収がそろっていない候補は、自動の候補にしない。
            for other in ({'proposal': {**saved['proposal'], 'decision': 'new_faq'}}, {'reviewed_by': ['codex']}, {'status': 'published'}):
                self.editorial.write_text(json.dumps({**saved, **other}))
                self.assertEqual(open_items.faq_supplements(self.history), [])
            publish.assert_not_called()
        self.editorial.write_text(json.dumps(saved))
        targets = insights.improvement_targets([], insights.decided_signals(self.history, self.end), [], self.end, intro=True, unpublished={self.path})
        self.assertEqual([(row['id'], row['change'], row['blocked']) for row in targets], [('editorial-2026-12-12', 'faq', 'unpublished')])

    def round(self, slot, *answers, days=0):
        """指定した時刻の回を動かし、改善の記録とAIの呼び出しを返す。"""
        generated, daily = self.daily(*answers, slot=slot)
        with patch('improve.publish_data') as self.publishing:
            improve.run(self.origin, self.end + timedelta(days=days), daily=daily)
        return json.loads(self.of_round(slot, days).read_text()), generated

    def of_round(self, slot, days=0):
        return self.history / 'improvements' / f'{self.end + timedelta(days=days)}-{slot:02d}' / 'status.json'

    def ledger(self):
        now = datetime.combine(self.end, time(20), tzinfo=JST)
        return {row['key']: row for row in open_items.update(self.history, now)['open']}

    def resolution(self, key):
        return next(row['resolution'] for row in open_items.load(self.history)['resolved'] if row['key'] == key)

    def shown_round(self, slot, record):
        """その回の評価の記録を、改善の記録と同じ内容で残したときの、管理画面の表示。"""
        path = self.history / f'search-cycle/{self.end}/rounds/{slot:02d}/status.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        saved = {key: record.get(key) for key in ('status', 'detail', 'path', 'origin', 'recommendation_id', 'interview_id')}
        if not path.is_file():
            path.write_text(json.dumps(saved))
        shown = round_reports.build(self.history, self.end, [], [], read=improve.owner_interview.read, rank=None)[0]
        self.assertEqual(json.loads(path.read_text())['status'], 'pending')
        return shown

    def answer(self, identifier):
        """本人が、提案した文に変えてよいと答えた。"""
        record = next(row for row in owner_interview.list_requests(self.history) if row['id'] == identifier)
        owner_interview.record_answers(self.history, identifier, {
            'answers': dict.fromkeys(record['questions'], '変えてよい'), 'approved': True, 'public_answer_keys': list(record['questions']), 'confirmation': '明示の同意',
            'public_scope': {**{key: record['context'][key] for key in ('change', 'fields')}, 'target': record['target'], 'description': '確認した文'}})

    def show(self, html):
        """本番のページの内容を決める。"""
        self.live.side_effect = None
        self.live.return_value = (html.encode(), 'text/html', [])

    def test_approved_sentence_stays_manual_until_production_shows_it(self):
        self.interview_auto_answer = False
        owner_interview.set_standing(self.history, '本人の許可の記録')
        text = self.proposal['description'] + '料金も相談できます。'
        record, _ = self.round(7, {**self.proposal, 'description': text})
        key = f'improvement:{record["recommendation_id"]}'
        self.assertEqual(self.ledger()[key]['owner'], 'owner')
        self.enterContext(patch.object(round_reports, 'ROUND_IMPROVEMENT_START', self.end))
        self.assertEqual(self.shown_round(7, record)['policy'], ['本人の確認後に再開する。'])
        self.answer(record['interview_id'])
        row = self.ledger()[key]
        self.assertEqual(row['owner'], 'manual')
        self.assertIn('承認済み。編集で反映する', row['next_action'])
        self.assertIn(self.path, row['detail'])
        self.assertIn(text, row['detail'])
        # 承認だけでは公開せず、同じ施策の文も作り直さない。本番に別の文が載っている間も、終えたことにしない。
        page = '<title>x</title><meta name="description" content="{}"><main></main>'
        self.show(page.format('概要'))
        for slot in (7, 13):
            _, generated = self.round(slot)
            generated.assert_not_called()
            self.publishing.assert_not_called()
        candidates = self.of_round(13).with_name('candidates.json')
        self.assertEqual([row['blocked'] for row in json.loads(candidates.read_text())['candidates']], ['asked'])
        # 候補の一覧に出なくなっても、承認した文の反映は残る。
        candidates.write_text(json.dumps(dict(recorded_at='2030-01-01T00:00:00+09:00', candidates=[])))
        self.assertEqual(self.ledger()[key]['owner'], 'manual')
        self.show(page.format(text))
        # 結論が出た後は、同じページのほかの項目をまた検討できる。
        self.round(19, dict(decision='skip', reason='今の文を残す', top_page_points=[]), self.agreed)
        saved = json.loads(self.of_round(7).read_text())
        self.assertEqual((saved['status'], saved['after']), ('updated', {'description': text}))
        self.assertNotIn('pending_reason', saved)
        # 元の回の表示も、本人確認待ちのままにせず、公開を確かめた結論で示す。
        shown = self.shown_round(7, record)
        self.assertEqual((shown['status'], shown['publication']['state'], shown['detail']), ('updated', 'verified', saved['detail']))
        self.assertNotIn('本人の確認後', ''.join(shown['policy']))
        self.assertEqual(improve.publication_state(self.history, f'{self.end}-07', saved)['state'], 'verified')
        self.assertNotIn(key, self.ledger())
        self.assertEqual(self.resolution(key), 'done')

    def test_dismissed_sentence_is_a_conclusion_and_frees_the_candidate(self):
        self.interview_auto_answer = False
        owner_interview.set_standing(self.history, '本人の許可の記録')
        record, _ = self.round(7, {**self.proposal, 'description': self.proposal['description'] + '料金も相談できます。'})
        owner_interview.dismiss_request(self.history, record['interview_id'], '載せない')
        facts = {'published_facts_only': {'passed': True, 'unsupported': [], 'evidence': '公開本文と照合'}}
        again, generated = self.round(13, self.proposal, {**self.review, **facts})
        self.assertEqual((json.loads(self.of_round(7).read_text())['status'], again['status'], generated.call_count), ('skipped', 'updated', 2))
        with patch.object(round_reports, 'ROUND_IMPROVEMENT_START', self.end):
            shown = self.shown_round(7, record)
        self.assertEqual((shown['status'], shown['detail']), ('skipped', '本人が取り下げたため、この文は反映しません。'))
        self.assertIn('変更せずに観測を続ける', shown['policy'][0])

    def test_point_used_in_an_approved_sentence_is_one_item_until_it_is_shown(self):
        proposal, body = self.body_point(), self.quote + '料金は後から決めます。'
        record, _ = self.round(7, {**proposal, 'body': body})
        state = lambda: [row['state'] for row in improve.daily_top_pages.points(self.history, self.end)]
        items = lambda: {key: row['owner'] for key, row in self.ledger().items() if 'top-point' in key}
        self.assertEqual((record['status'], state(), items()), ('pending', ['asking'], {'top-point:20261212-1': 'owner'}))
        self.answer(record['interview_id'])
        self.assertEqual(items(), {'top-point:20261212-1': 'manual'})
        self.show(f'<title>x</title><main>{body}</main>')
        self.round(13)
        self.assertEqual((state(), items()), (['applied'], {}))
        self.assertEqual(self.resolution('top-point:20261212-1'), 'done')

    def test_approved_faq_supplement_closes_the_editorial_candidate(self):
        proposal, _ = self.supplement()
        body = proposal['body'] + '費用もご案内します。'
        record, _ = self.round(7, {**proposal, 'body': body})
        self.answer(record['interview_id'])
        self.assertEqual({key: row['owner'] for key, row in self.ledger().items() if 'editorial' in key}, {'editorial:2026-12-12': 'manual'})
        self.show(self.faq_page('', '', body))
        self.round(13)
        self.assertEqual(json.loads(self.editorial.read_text())['status'], 'ready')
        self.show(self.faq_page(body, body))
        self.round(19)
        self.assertEqual(json.loads(self.editorial.read_text())['status'], 'published')
        self.assertNotIn('editorial:2026-12-12', self.ledger())

    def test_faq_supplement_ends_after_the_same_reviews_as_points_and_a_new_version_starts_again(self):
        proposal, review = self.supplement()
        key, rejected = 'editorial:2026-12-12', {**review, 'passed': False}
        self.assertEqual(improve.daily_top_pages.DECLINE_AFTER, 2)
        for slot in (7, 13):
            self.assertIn(key, self.ledger())
            record, _ = self.round(slot, proposal, rejected)
            self.assertEqual((record['status'], record['input_version']), ('rejected', 'c' * 64))
        self.assertNotIn(key, self.ledger())
        self.assertEqual(self.resolution(key), 'done')
        self.analysed()
        record, generated = self.round(19)
        generated.assert_not_called()
        self.assertEqual((record['status'], record.get('recommendation_id')), ('skipped', None))
        action, = (json.loads(path.read_text()) for path in (self.history / 'operations').glob('*.json'))
        self.assertEqual((action['status'], action['input_version'], action['editorial_observed_on']), ('withdrawn', 'c' * 64, '2026-12-12'))
        # 編集候補が新しい版になれば、前の回数を持ち越さず、もう一度検討する。
        self.editorial.write_text(json.dumps({**json.loads(self.editorial.read_text()), 'input_version': 'd' * 64}))
        self.assertIn(key, self.ledger())
        record, _ = self.round(7, proposal, rejected, days=1)
        self.assertEqual(record['input_version'], 'd' * 64)
        self.assertIn(key, self.ledger())

    def revisit(self, **fields):
        """公開した変更を、公開した後の再検討で見直すと決めた記録。台帳の鍵を返す。"""
        self.analysis['opportunities'] = []
        self.revisited = self.history / 'improvements/2026-12-09-07'
        self.revisited.mkdir(parents=True, exist_ok=True)
        (self.revisited / 'status.json').write_text(json.dumps({
            'status': 'updated', 'origin': self.origin, 'path': self.path, 'cycle_id': '2026-12-09-07', 'period_end': '2026-12-09', 'recorded_at': '2026-12-09T08:00:00+09:00',
            'recommendation_id': 'aio-Q1', 'before': {'description': '前の説明'}, 'after': {'description': '概要'}, 'detail': '改善', **fields}))
        self.decide('v2')
        proof = self.history / 'search-cycle/publication/2026-12-09-07.json'
        proof.parent.mkdir(parents=True, exist_ok=True)
        proof.write_text(json.dumps({'origin': self.origin, 'path': self.path, 'verified_at': '2026-12-09T09:00:00+09:00'}))
        self.observe('2026-12-09T13:20:00+09:00')
        return 'rereview:2026-12-09-07'

    def decide(self, version, decision='revisit'):
        (self.revisited / 'rereview.json').write_text(json.dumps({
            'status': 'done', 'decision': decision, 'observation_version': version, 'recorded_at': '2026-12-09T14:00:00+09:00',
            'reasons': {'codex': '相談先として示されなくなった', 'claude': '説明が質問に答えていない'}}))

    def test_revisit_reaches_the_next_round_with_its_reasons_and_ends_with_a_change(self):
        key = self.revisit()
        row = self.ledger()[key]
        self.assertEqual((row['owner'], row['path']), ('auto', self.path))
        self.assertIn('相談先として示されなくなった', row['detail'])
        record, generated = self.round(7, self.proposal, self.review)
        self.assertEqual((record['status'], record['recommendation_id'], record['input_version']), ('updated', 'rereview-2026-12-09-07', 'v2'))
        given = self.context(generated.call_args_list[0].args[1])['rereview']
        self.assertEqual(given['reasons'], ['相談先として示されなくなった', '説明が質問に答えていない'])
        self.assertEqual([row['after'] for row in given['changed']], ['概要'])
        # 結論が出たら台帳から外し、同じ見直しを重ねて公開しない。
        self.assertNotIn(key, self.ledger())
        self.assertEqual(self.resolution(key), 'carried')
        _, generated = self.round(13)
        generated.assert_not_called()
        # 公開せずに終わった変更は、見直しの結論に数えない。
        release = self.history / f'releases/{self.end}-07-daily.json'
        release.parent.mkdir()
        release.write_text(json.dumps(dict(status='submitted', resolution=dict(status='pull_request_closed'))))
        self.assertIn(key, self.ledger())

    def test_revisit_ends_with_one_agreed_skip_or_the_same_reviews_as_points(self):
        key, skip = self.revisit(), {'decision': 'skip', 'reason': '今の文を残す', 'top_page_points': []}
        self.round(7, skip, {'passed': False, 'reason': '補える'})
        self.assertIn(key, self.ledger())
        self.round(13, skip, self.agreed)
        self.assertNotIn(key, self.ledger())
        self.assertEqual(self.resolution(key), 'done')
        # 新しい観測でもう一度見直すと決まれば、前の結論とは別に検討する。
        self.decide('v3')
        for slot in (7, 13):
            self.assertIn(key, self.ledger())
            self.assertEqual(self.round(slot, self.proposal, {**self.review, 'passed': False}, days=1)[0]['status'], 'rejected')
        self.assertNotIn(key, self.ledger())
        self.decide('v4', 'keep')
        self.assertNotIn(key, self.ledger())

    def test_revisit_of_a_body_sentence_changes_only_the_same_place(self):
        proposal = self.body_point()
        (self.history / 'top-pages/2026-12-12.json').unlink()
        place = 'services.workflows.scenarios.1'
        copy_ = {'before': {'body': '前の文'}, 'after': {'body': self.quote}}
        facts = {'published_facts_only': {'passed': True, 'unsupported': [], 'evidence': '公開本文と照合'}}
        key = self.revisit(place=place, **copy_)
        record, _ = self.round(7, proposal, {**self.review, **facts})
        self.assertEqual((record['status'], record['place'], record['after']), ('updated', place, {'body': proposal['body']}))
        self.assertNotIn(key, self.ledger())
        # 対象の文がもう本文にないときは、別の場所を書き換えずに1回で終える。
        self.of_round(7).unlink()
        self.revisit(place='services.workflows.scenarios.9', **copy_)
        self.assertIn(key, self.ledger())
        record, generated = self.round(13)
        self.assertEqual((record['status'], record['target_changed']), ('rejected', True))
        generated.assert_not_called()
        self.assertNotIn(key, self.ledger())

    def test_revisit_of_a_faq_supplement_uses_the_same_question(self):
        proposal, review = self.supplement()
        self.editorial.unlink()
        faq = {'faq': {'scope': '前に載せた補足。'}}
        self.overrides.write_text(json.dumps({self.path: faq}))
        self.revisit(before={}, after=faq, baseline={'scope': 'editorial', 'faq_id': 'scope', 'question': 'どんな仕事を頼めますか？', 'gap': '始め方', 'proposal': '補足する', 'evidence': []})
        record, _ = self.round(7, proposal, review)
        self.assertEqual((record['status'], record['recommendation_id'], list(record['after']['faq'])), ('updated', 'rereview-2026-12-09-07', ['scope']))

    def test_waiting_candidate_leaves_the_ledger_only_when_the_reason_is_recorded(self):
        skip, key = {'decision': 'skip', 'reason': '根拠不足'}, f'improvement:{insights.recommendation_id(self.candidate)}'
        self.round(7, skip, {'passed': False, 'reason': '補える'})
        self.assertIn(key, self.ledger())
        self.analysis['opportunities'] = []
        # 比べる集計が欠けた回に候補がなくても、解消したとは分からない。
        self.analysis['scopes']['overall']['missing'] = ['2026-12-13']
        self.round(13)
        self.assertIn(key, self.ledger())
        self.analysis['scopes']['overall']['missing'] = []
        self.round(13)
        self.assertNotIn(key, self.ledger())
        gone = lambda slot: json.loads(self.of_round(slot).with_name('candidates.json').read_text())['gone']
        self.assertEqual(gone(13), [{'id': key.removeprefix('improvement:'), 'reason': '集計がそろい、改善の条件の対象外になった'}])
        # 同じページの同じ項目を扱う別の候補が残るときは、そちらへ引き継ぐ。
        self.analysis['scopes']['overall']['missing'] = ['2026-12-13']
        self.analysis['opportunities'] = [{**self.candidate, 'scope': 'generativeAi'}]
        self.round(19, skip, {'passed': False, 'reason': '補える'})
        merged = insights.recommendation_id(self.analysis['opportunities'][0])
        self.assertEqual([(row['reason'], row['merged']) for row in gone(19)], [(f'同じページの候補 {merged} へ統合', merged)])

    def test_question_candidate_stays_until_a_later_search_shows_the_site(self):
        path = self.history / 'improvements/2026-12-12-07/status.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'status': 'failed', 'path': self.path, 'recommendation_id': 'aio-Q267', 'recorded_at': '2026-12-12T08:00:00+09:00'}))
        def gone(targets=(), **row):
            found = [{'id': 'Q267', 'at': '2026-12-13T07:10:00+09:00', 'hit': True, **row}] if row is not None else []
            with patch('search_rounds.observations', return_value=found):
                return [item['reason'] for item in open_items.gone_candidates(self.history, self.origin, self.end, self.analysis, targets)]
        for row in ({'hit': False}, {'at': '2026-12-12T07:10:00+09:00'}, {'id': 'Q268'}):
            self.assertEqual(gone(**row), [])
        self.assertEqual(gone(), ['後の検索で掲載を確かめ、改善の条件の対象外になった'])
        record = json.loads(path.read_text())
        path.write_text(json.dumps({**record, 'path': '/contact/'}))
        self.assertEqual(gone(hit=False), ['自動改善の対象外のページ'])
        # 同じページの後の変更は、本番で確かめたときだけ理由にする。
        path.write_text(json.dumps(record))
        later = self.history / 'improvements/2026-12-12-13/status.json'
        later.parent.mkdir()
        later.write_text(json.dumps({'status': 'updated', 'origin': self.origin, 'path': self.path, 'recommendation_id': 'ctr-2', 'recorded_at': '2026-12-12T14:00:00+09:00'}))
        self.assertEqual(gone(hit=False), [])
        proof = self.history / 'search-cycle/publication/2026-12-12-13.json'
        proof.parent.mkdir(parents=True)
        proof.write_text(json.dumps({'origin': self.origin, 'path': self.path, 'verified_at': '2026-12-12T15:00:00+09:00'}))
        self.assertEqual(gone(hit=False), ['同じページの後の変更を公開済み'])

    def test_replacement_is_confirmed_only_from_the_live_page(self):
        item = {'path': self.path, 'before': {'description': '前', 'intro': '同じ補足'}, 'after': {'description': '自分の文', 'intro': '同じ補足'}}
        page, later = '<title>x</title><meta name="description" content="{}"><main></main>', {'description': '後の編集の文'}
        self.assertFalse(improve.replaced_by(item, self.origin, later))
        # 変えていない項目が本番で違っていても、変えた項目だけで照合する。
        self.show(page.format('自分の文'))
        self.assertTrue(improve.published_change(item, self.origin))
        for shown, current, expected in (('自分の文', later, False), ('まだ古い文', later, False), ('後の編集の文', later, True),
                                         # 自分の文のままなら、配信が遅れているだけで置き換えではない。
                                         ('まだ古い文', {'description': '自分の文'}, False)):
            with self.subTest(shown=shown, current=current):
                self.show(page.format(shown))
                self.assertEqual(improve.replaced_by(item, self.origin, current), expected)

    def test_structure_point_and_unpublished_page_are_not_rewritten(self):
        self.analysis['opportunities'] = []
        self.decide_point(field='site')
        self.analysed()
        generated, daily = self.daily()
        improve.run(self.origin, self.end, daily=daily)
        self.assertEqual(self.status(), 'skipped')
        self.decide_point()
        self.status_file.unlink()
        earlier = self.history / 'improvements/2026-12-10-07/status.json'
        earlier.parent.mkdir(parents=True)
        earlier.write_text(json.dumps({'status': 'updated', 'path': self.path, 'period_end': '2026-12-10', 'cycle_id': '2026-12-10-07'}))
        release = self.history / 'releases/2026-12-10-07-daily.json'
        release.parent.mkdir()
        release.write_text(json.dumps({'status': 'pending'}))
        improve.run(self.origin, self.end, daily=daily)
        self.assertIn('公開待ち 1ページ', json.loads(self.status_file.read_text())['detail'])
        candidates = json.loads((self.status_file.parent / 'candidates.json').read_text())['candidates']
        self.assertEqual([(row['id'], row['blocked']) for row in candidates], [('top-point-20261212-1', 'unpublished')])
        generated.assert_not_called()

    def test_skip_is_settled_only_when_the_other_ai_agrees(self):
        skip = {'decision': 'skip', 'reason': '根拠不足', 'top_page_points': []}
        objection = {'passed': False, 'reason': '進め方は公開本文から補える'}
        self.decide_point()
        generated, daily = self.daily(skip, objection)
        improve.run(self.origin, self.end, daily=daily)
        record = json.loads(self.status_file.read_text())
        self.assertEqual((record['status'], record['skip_objection']), ('pending', '進め方は公開本文から補える'))
        # 結論が出ていない判断を、反映点の見送りに数えない。
        self.assertEqual(improve.daily_top_pages.outcomes(self.history), ({}, {}))
        generated, daily = self.daily(skip, self.agreed)
        improve.run(self.origin, self.end, daily=daily)
        self.assertIn('進め方は公開本文から補える', generated.call_args_list[0].args[1])
        self.assertEqual([call.args[0].name for call in generated.call_args_list], ['draft', 'review'])
        record = json.loads(self.status_file.read_text())
        self.assertEqual((record['status'], record['skip_review']), ('skipped', '見送りに同意'))
        # 片方のAIを使えない回は、見送りにも失敗にもせず、判断待ちとして引き継ぐ。
        self.status_file.unlink()
        generated, daily = self.daily(skip, improve.AIReviewUnavailable('利用枠80%'))
        improve.run(self.origin, self.end, daily=daily)
        self.assertEqual(self.status(), 'pending')
        self.assertIn('利用枠80%', json.loads(self.status_file.read_text())['detail'])

    def test_disputed_skip_does_not_keep_other_candidates_waiting(self):
        other = {**self.candidate, 'path': '/'}
        self.analysis['opportunities'] = [self.candidate, other]
        prior = self.history / 'improvements/2026-12-13-07/status.json'
        prior.parent.mkdir(parents=True)
        prior.write_text(json.dumps({'status': 'pending', 'path': self.path, 'period_end': self.end.isoformat(), 'cycle_id': '2026-12-13-07', 'skip_objection': '反対',
                                     'recorded_at': '2026-12-13T07:30:00+09:00', 'recommendation_id': insights.recommendation_id(self.candidate)}))
        generated, daily = self.daily({'decision': 'skip', 'reason': '根拠不足'}, self.agreed, slot=13)
        improve.run(self.origin, self.end, daily=daily)
        self.assertEqual(json.loads((self.history / 'improvements/2026-12-13-13/status.json').read_text())['path'], '/')

    def test_item_under_observation_is_left_as_it_is(self):
        self.decide_point()
        intro = '仕事の流れと、仕組みに必要な確認項目を整理し、実際に業務を進める際の仕上がりを確かめながら改善方法を考えます。'
        prior = self.history / 'improvements/2026-12-12/status.json'
        prior.parent.mkdir(parents=True)
        prior.write_text(json.dumps({'status': 'updated', 'path': self.path, 'period_end': '2026-12-12', 'before': None, 'after': {'description': '前日の説明'}}))
        self.overrides.write_text(json.dumps({self.path: {'description': '前日の説明'}}))
        generated, daily = self.daily({**self.proposal, 'intro': intro, 'top_page_points': []}, self.review)
        with patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end, daily=daily)
        self.assertEqual(publish.call_args.args[2][self.path], {'description': '前日の説明', 'intro': intro})
        prompt = generated.call_args_list[0].args[1]
        self.assertIn('"waiting_fields": ["description"]', prompt)
        self.assertNotIn('20261212-1', prompt)

    def test_changed_observations_reopen_a_skip_but_never_a_published_change(self):
        skip = {'decision': 'skip', 'reason': '根拠不足'}
        generated, daily = self.daily(skip, self.agreed, {**self.proposal, 'intro': ''}, self.review, observation_version='v1')
        with patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end, daily=daily)
            improve.run(self.origin, self.end, daily=daily)
            self.assertEqual((self.status(), generated.call_count), ('skipped', 2))
            # 版を残していない過去の見送りは、やり直さない。
            skipped = json.loads(self.status_file.read_text())
            self.status_file.write_text(json.dumps({key: value for key, value in skipped.items() if key != 'observation_version'}))
            improve.run(self.origin, self.end, daily={**daily, 'observation_version': 'v2'})
            self.assertEqual((self.status(), generated.call_count), ('skipped', 2))
            self.status_file.write_text(json.dumps(skipped))
            improve.run(self.origin, self.end, daily={**daily, 'observation_version': 'v2'})
            self.assertEqual((self.status(), generated.call_count), ('updated', 4))
            improve.run(self.origin, self.end, daily={**daily, 'observation_version': 'v3'})
        self.assertEqual(generated.call_count, 4)
        publish.assert_called_once()
        self.assertEqual(json.loads((self.status_file.parent / 'previous-status.json').read_text())['status'], 'skipped')

    def test_no_candidate_is_settled_only_when_both_ai_and_the_comparison_are_ready(self):
        self.analysis['opportunities'] = []
        waiting = {'scope': 'aio', 'path': self.path, 'question_id': 'Q267', 'reason': '同一質問の未掲載',
                   'registered_since': (self.end - timedelta(days=1)).isoformat(), 'observations': [{'answer': '候補なし'}]}
        for signals in ([], [waiting]):
            generated, daily = self.daily({**self.proposal, 'top_page_points': ['20261212-1']}, self.review, signals=signals)
            with self.subTest(signals=len(signals)), patch('improve.publish_data') as publish:
                improve.run(self.origin, self.end, prepare_only=True, daily={**daily, 'hold': '両方のAIを待ちます。', 'hold_reason': improve.open_items.AI_WAIT})
                record = json.loads(self.status_file.read_text())
                self.assertEqual((record['status'], record['pending_reason']), ('pending', 'ai-unavailable'))
                self.assertIn('両方のAIを待ちます', record['detail'])
                # 比較集計の不足は、登録後の観測待ちの見送りより先に確かめる。
                self.analysis['scopes']['overall']['missing'] = ['2026-12-13']
                improve.run(self.origin, self.end, daily=daily)
                record = json.loads(self.status_file.read_text())
                self.assertEqual(record['status'], 'pending')
                self.assertIn('検索全体 1日', record['detail'])
                self.assertNotIn('pending_reason', record)
                self.analysis['scopes']['overall']['missing'] = []
                # 同じ回にAIが戻り、上位ページの反映点が決まれば、その回の続きとして進む。
                self.decide_point()
                improve.run(self.origin, self.end, daily=daily)
                self.assertEqual(self.status(), 'updated')
                publish.assert_called_once()
            self.status_file.unlink()
            (self.history / 'top-pages/2026-12-12.json').unlink()

    def test_no_candidate_waits_until_todays_analysis_holds_both_judgments(self):
        self.analysis['opportunities'] = []
        waiting = {'scope': 'aio', 'path': self.path, 'question_id': 'Q267', 'reason': '同一質問の未掲載',
                   'registered_since': (self.end - timedelta(days=1)).isoformat(), 'observations': [{'answer': '候補なし'}]}
        today = self.history / 'top-pages' / f'{self.end}.json'
        def outcome(signals):
            self.status_file.unlink(missing_ok=True)
            improve.run(self.origin, self.end, daily=self.daily(signals=signals)[1])
            return json.loads(self.status_file.read_text())
        for signals in ([], [waiting]):
            with self.subTest(signals=len(signals)):
                today.unlink(missing_ok=True)
                # 両方のAIを使える回でも、今日の判断の記録がなければ確定しない。前の日の判断や片方だけの判断も使わない。
                self.analysed(self.end - timedelta(days=1))
                for by in (None, ('Codex',), ('Claude Code',)):
                    if by:
                        self.analysed(by=by)
                    record = outcome(signals)
                    self.assertEqual(record['status'], 'pending')
                    self.assertIn('今日の他社ページの分析が終わるまで', record['detail'])
                    self.assertNotIn('pending_reason', record)
                # 10件に届いていなくても、読めた分に両方の判断があれば確定する。
                self.analysed()
                record = outcome(signals)
                self.assertEqual(record['status'], 'skipped')
                # 使った分析の日付と時刻を残し、この回のAIの判断と取り違えないように示す。
                analysis = json.loads(today.read_text())
                self.assertEqual(record['top_pages'], {'date': str(self.end), 'analyzed_at': analysis['analyzed_at']})
                self.assertIn(f'{self.end} {analysis["analyzed_at"][11:16]}の両AIの分析', record['detail'])
                self.assertIn('この回のAIの判断ではありません', record['detail'])

    def test_unchanged_intro_is_kept_instead_of_failing_the_round(self):
        intro='仕事の流れと、仕組みに必要な確認項目を整理し、実際に業務を進める際の仕上がりを確かめながら改善方法を考えます。'
        self.overrides.write_text(json.dumps({self.path:{'intro':intro}}))
        generated=unittest.mock.Mock(side_effect=[{**self.proposal,'intro':intro},self.review])
        daily={'analysis':self.analysis,'signals':[],'settings':{'subscription_only':True},'generator':generated}
        with patch('improve.publish_data') as publish:
            improve.run(self.origin,self.end,daily=daily)
        self.assertEqual(self.status(),'updated')
        self.assertIn('current_intro',generated.call_args_list[0].args[1])
        self.assertEqual(publish.call_args.args[2][self.path]['intro'],intro)

    def test_daily_effect_waits_for_real_publication_and_full_period(self):
        old=self.history/'improvements'/self.end.isoformat()/'status.json'
        old.parent.mkdir(parents=True)
        baseline={**self.candidate}
        old.write_text(json.dumps({'scope':'overall','period_end':self.end.isoformat(),'status':'updated','path':self.path,
                                   'baseline':baseline,'after':{'title':'実際の公開タイトル'},'next_evaluation':(self.end+timedelta(days=21)).isoformat()}))
        later=self.end+timedelta(days=35)
        self.analysis['opportunities']=[]
        daily={'analysis':self.analysis,'signals':[],'settings':{'subscription_only':True}}
        with patch('improve.published_change',return_value=False):
            improve.run(self.origin,later,daily=daily)
        effect=self.history/'effects'/self.end.isoformat()/f'{later.isoformat()}.json'
        self.assertFalse(effect.is_file())
        next_day=later+timedelta(days=1)
        publish=self.history/'search-cycle'/'publication'/f'{self.end.isoformat()}.json'
        publish.parent.mkdir(parents=True)
        publish.write_text(json.dumps({'verified_at':'2026-12-21T08:00:00+09:00'}))
        with patch('improve.published_change',return_value=True):
            improve.run(self.origin,next_day,daily=daily)
        # 検索の数字から選んだ以前の変更も、公式データの前後28日で比べる。記録がなければ「測定不能」と残す。
        self.assertEqual([json.loads(file.read_text())['status'] for file in effect.parent.glob('*.json')], ['unmeasurable'])

    def test_official_effect_is_saved_once_and_shortage_is_not_success(self):
        """公式データで選んだ変更は、前後28日を1回だけ比べる。足りない記録は「測定不能」のまま残す。"""
        self.status_file.parent.mkdir(parents=True)
        self.status_file.write_text(json.dumps({'scope': 'official', 'period_end': self.end.isoformat(), 'status': 'updated', 'path': self.path,
                                                'baseline': {'scope': 'official', 'path': self.path}, 'after': {'description': '公開した説明'},
                                                'recommendation_id': 'R1', 'next_evaluation': (self.end + timedelta(days=21)).isoformat()}))
        self.published()
        self.analysis['opportunities'] = []
        later = self.end + timedelta(days=32)
        folder = self.history / 'effects' / self.end.isoformat()
        with patch.object(improve.official_signals, 'compare', return_value=None):
            self.improve(later)
        self.assertFalse(folder.exists())
        shortage = {'observation_end': later.isoformat(), 'status': 'unmeasurable', 'reason': '比べられる記録が足りません'}
        for offset, views in ((0, 1), (1, 2)):
            with patch.object(improve.official_signals, 'compare', return_value={**shortage, 'views': views}):
                self.improve(later + timedelta(days=offset))
        saved = json.loads((folder / f'{later}.json').read_text())
        self.assertEqual((len(list(folder.glob('*.json'))), saved['status'], saved['views'], saved['recommendation_id']), (1, 'unmeasurable', 1, 'R1'))

    def test_official_candidate_gives_the_ai_a_purpose_not_the_search_terms(self):
        self.enabled()
        self.analysis['opportunities'] = []
        self.signals = [improve.official_signals.signal('query', self.path, '検索で表示された語の一部がありません。', ['「秘密の検索語」表示 5回'], 5)]
        with patch.object(self, 'ai', side_effect=[{**self.proposal, 'decision': 'skip', 'reason': '本文に説明がある'}, self.agreed]) as ai:
            self.improve()
        prompt = str(ai.call_args_list[0])
        self.assertIn(improve.official_signals.FOCUS['query'], prompt)
        self.assertNotIn('秘密の検索語', prompt)

    def test_no_credits_and_insufficient_data_prevent_model_and_publish(self):
        with patch.object(self, 'ai') as ai, patch('improve.publish_data') as publish:
            self.improve()
            self.assertEqual(self.status(), 'pending')
            self.enabled()
            self.improve(prepare_only=True)
            self.assertEqual(self.status(), 'pending')
            self.analysis['opportunities'] = []
            self.analysis['scopes']['overall']['missing'] = ['2026-12-01']
            self.improve()
            self.assertEqual(self.status(), 'pending')
            self.analysis['scopes']['overall']['missing'] = []
            self.analysed()
            self.improve()
            self.assertEqual(self.status(), 'skipped')
            ai.assert_not_called()
            publish.assert_not_called()

    def test_independent_rejection_never_publishes(self):
        self.enabled()
        review = {**self.review, 'checks': {**self.review['checks'], 'business_alignment': False}}
        with patch.object(self, 'ai', side_effect=[self.proposal, review]) as ai, patch('improve.publish_data') as publish:
            self.improve()
            self.assertEqual(self.status(), 'rejected')
            self.improve()
            self.assertEqual(ai.call_count, 2)
            publish.assert_not_called()

    def test_verified_change_records_baseline_and_suppresses_repetition(self):
        self.enabled()
        with patch.object(self, 'ai', side_effect=[self.whole, self.review]) as ai, patch('improve.publish_data') as publish:
            self.improve()
            result = json.loads(self.status_file.read_text())
            self.assertEqual(result['status'], 'updated')
            self.assertEqual(result['baseline'], self.candidate)
            self.assertNotIn('title', publish.call_args.args[2][self.path])
            # 更新の翌日までは、変更後の観測を待つ。
            self.improve(self.end + timedelta(days=1))
            self.assertEqual(ai.call_count, 2)
            self.assertEqual(publish.call_count, 1)
            self.analysis['opportunities'] = []
            self.published()
            self.compared(self.end + timedelta(days=31), observed_rate=0.05)
            self.improve(self.end + timedelta(days=31))
            effect = self.history / 'effects' / self.end.isoformat() / (self.end + timedelta(days=31)).isoformat()
            self.assertEqual(json.loads(effect.with_suffix('.json').read_text())['observed_rate'], 0.05)

    def test_model_skip_and_publish_failure_are_recorded(self):
        self.enabled()
        with patch.object(self, 'ai', side_effect=[{'decision': 'skip', 'reason': '根拠不足'}, self.agreed]), patch('improve.publish_data') as publish:
            self.improve()
            self.assertEqual(self.status(), 'skipped')
            publish.assert_not_called()
        self.status_file.unlink()
        with patch.object(self, 'ai', side_effect=[self.proposal, self.review]), patch('improve.publish_data', side_effect=ValueError('検証失敗')):
            with self.assertRaises(ValueError):
                self.improve()
            self.assertEqual(self.status(), 'failed')
            self.assertEqual(self.overrides.read_text(), '{}')

    def test_aio_feedback_is_actionable_without_ga4_or_search_counts(self):
        self.enabled()
        self.analysis['opportunities'] = []
        self.analysis['scopes']['overall']['missing'] = ['未取得']
        signal = {'scope': 'aio', 'path': self.path, 'question_id': 'Q204', 'reason': '同一質問の２回の直接出典未確認',
                  'observations': [{'answer': '候補が見つからず'}, {'answer': '該当なし'}]}
        with patch.object(self, 'signals', [signal]), \
             patch.object(self, 'ai', side_effect=[self.proposal, self.review]) as model, patch('improve.publish_data') as publish:
            self.improve()
            self.assertEqual(self.status(), 'updated')
            self.assertEqual(json.loads(self.status_file.read_text())['baseline'], signal)
            self.assertIn('Q204', model.call_args_list[0].args[1])
            publish.assert_called_once()

    def test_no_executable_improvement_explains_observed_wait(self):
        self.analysis['opportunities'] = []
        self.analysis['scopes']['overall']['missing'] = ['2026-12-19']
        self.improve()
        detail = json.loads(self.status_file.read_text())['detail']
        self.assertIn('検索全体', detail)
        self.assertIn('1日', detail)

    def test_ga4_warmup_and_recent_page_report_earliest_dates_once(self):
        from contextlib import redirect_stdout
        import io
        self.analysis['opportunities'] = [self.candidate]
        self.analysis['scopes']['ga4'].update(comparison_start='2026-12-23', end='2026-12-22')
        prior = self.history / 'improvements' / '2026-12-12' / 'status.json'
        prior.parent.mkdir(parents=True)
        prior.write_text(json.dumps({'status': 'updated', 'path': self.path, 'period_end': '2026-12-12'}))
        daily = {'analysis': self.analysis, 'signals': [], 'settings': {'subscription_only': True}}
        output = io.StringIO()
        self.analysed()
        with redirect_stdout(output):
            improve.run(self.origin, self.end, daily=daily)
        result = json.loads(self.status_file.read_text())
        self.assertEqual(result['status'], 'skipped')
        self.assertIn('2026-12-14', result['detail'])
        self.assertIn('2027-01-05', result['detail'])
        self.assertEqual(output.getvalue(), '')
        self.analysis['scopes']['ga4']['end'] = '2027-01-05'
        self.status_file.unlink()
        improve.run(self.origin, self.end, daily=daily)
        self.assertNotIn('GA4の14日比較', json.loads(self.status_file.read_text())['detail'])

    def test_updated_page_waits_until_an_observation_after_the_verification(self):
        self.enabled()
        earlier = self.history / 'improvements/2026-12-09-07/status.json'
        earlier.parent.mkdir(parents=True)
        earlier.write_text(json.dumps({'status': 'updated', 'origin': self.origin, 'path': self.path, 'period_end': '2026-12-09', 'cycle_id': '2026-12-09-07',
                                       'before': {'description': '前'}, 'after': {'description': '概要', 'intro': '補足'}}))
        proof = self.history / 'search-cycle/publication/2026-12-09-07.json'
        proof.parent.mkdir(parents=True)
        proof.write_text(json.dumps({'origin': self.origin, 'path': self.path, 'verified_at': '2026-12-09T09:00:00+09:00'}))
        self.analysed()
        # 日数は過ぎたが、確かめる前の観測しかない。
        self.observe('2026-12-09T07:20:00+09:00')
        with patch.object(self, 'ai', side_effect=[self.proposal, self.review]) as ai, patch('improve.publish_data'):
            self.improve()
            record = json.loads(self.status_file.read_text())
            self.assertEqual(record['status'], 'skipped')
            self.assertIn('更新直後の待ち 1件。うち1件は、日数は過ぎましたが、本番で確かめた後の検索の観測がまだ取れていない', record['detail'])
            ledger = self.ledger()['waiting:recent']
            self.assertEqual((ledger['resume_when'], '観測がまだ取れていない' in ledger['detail']), (None, True))
            # 管理画面も同じ条件で待ちを示す。
            row = next(row for row in self.dashboard() if row['id'] == insights.recommendation_id(self.candidate))
            self.assertEqual((row['blocked'], row['waiting']['until']), ('recent', None))
            self.assertIn(insights.UNOBSERVED, row['waiting']['reason'])
            # 確かめた後の観測が1回取れたら、次の改善へ進む。
            self.status_file.unlink()
            self.observe('2026-12-09T13:20:00+09:00')
            self.improve()
            self.assertEqual((self.status(), ai.call_count), ('updated', 2))

    def test_observation_after_an_update_is_found_beyond_the_last_week(self):
        self.observe('2026-12-02T13:20:00+09:00')
        observed = insights.observed_after(self.history, self.origin, self.end)
        self.assertTrue(observed(self.path, '2026-12-02T00:00:00+00:00'))
        self.assertFalse(observed(self.path, '2026-12-02T05:00:00+00:00'))
        # 定点検索の対象でないページは、観測で確かめられないため日数だけで待つ。
        self.assertTrue(observed('/articles/', '2026-12-12T09:00:00+09:00'))

    def test_registration_wait_is_an_intentional_skip(self):
        self.analysis['opportunities'] = []
        signal = {'scope': 'aio', 'path': self.path, 'question_id': 'Q267', 'reason': '同一質問の未掲載',
                  'registered_since': (self.end - timedelta(days=1)).isoformat(), 'observations': [{'answer': '候補なし'}]}
        generator = unittest.mock.Mock()
        daily = {'analysis': self.analysis, 'signals': [signal], 'settings': {'subscription_only': True}, 'generator': generator}
        self.analysed()
        with patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end, daily=daily)
        self.assertEqual(self.status(), 'skipped')
        self.assertIn('観測期間中', json.loads(self.status_file.read_text())['detail'])
        generator.assert_not_called()
        publish.assert_not_called()

    def test_business_source_changed_during_review_requires_new_evaluation(self):
        self.enabled()
        site = self.root / 'site/src/data/site.json'
        def model(folder, *args):
            if folder.name == 'draft':
                return self.proposal
            site.write_text('{"services": [{"title": "変更された提供内容"}]}')
            return self.review
        with patch.object(self, 'ai', side_effect=model), patch('improve.publish_data') as publish:
            with self.assertRaisesRegex(ValueError, '事業方針'):
                self.improve()
            self.assertEqual(self.status(), 'failed')
            publish.assert_not_called()


    def test_generation_input_excludes_search_queries_and_analytics(self):
        """T7: 生成AIの入力に検索語・GA4集計値・流入元が含まれないことを確認する。"""
        self.enabled()
        self.analysis['scopes']['queries'] = {'missing': [], 'previous_missing': [], 'current': {
            self.path: {'secret_query_term': [100, 10], 'もう一つの秘密': [50, 5]}}}
        self.analysis['scopes']['ga4']['current'] = {
            'sessions': 999, 'sources': {'private_referrer / organic': 42},
            'link_rates': {}, 'pages': {}, 'events': {}, 'entries': {}}
        self.analysis['traffic'] = [{'path': self.path, 'queries': [
            {'query': 'admin_search_term', 'clicks': 5, 'impressions': 100}],
            'sources': [{'source': 'secret_source', 'views': 20}]}]
        prompts = []
        def capture_prompt(folder, prompt, schema):
            prompts.append(prompt)
            if folder.name == 'draft':
                return self.proposal
            return self.review
        with patch.object(self, 'ai', side_effect=capture_prompt), \
             patch('improve.publish_data'):
            self.improve()
        for prompt in prompts:
            self.assertNotIn('secret_query_term', prompt)
            self.assertNotIn('もう一つの秘密', prompt)
            self.assertNotIn('private_referrer', prompt)
            self.assertNotIn('admin_search_term', prompt)
            self.assertNotIn('secret_source', prompt)
            self.assertNotIn('999', prompt.split('"page_content"')[0] if '"page_content"' in prompt else prompt)

    def test_admin_data_in_generated_output_is_rejected(self):
        """T7: 生成後の公開テキストに管理者固有の文字列が混入した場合に拒否する。"""
        self.enabled()
        self.analysis['scopes']['queries'] = {'missing': [], 'previous_missing': [], 'current': {
            self.path: {'leaked_admin_query_xyz': [100, 10]}}}
        leaked_proposal = {**self.proposal, 'title': 'leaked_admin_query_xyzを含む見出し',
                           'description': '仕事の流れを聞き取り、課題に合わせてAIを使った業務の仕組みを整備する支援です。'}
        with patch.object(self, 'ai', side_effect=[leaked_proposal, self.review]), \
             patch('improve.publish_data') as publish:
            with self.assertRaises(ValueError):
                self.improve()
            publish.assert_not_called()

    def test_public_service_name_in_search_query_is_not_rejected(self):
        """T7: 公開済みサービス名が検索語にも出現する場合、誤って拒否しない。"""
        self.enabled()
        service_name = 'AI導入・業務改善支援'
        page_html = f'<title>AIによる業務の仕組み化｜明石 | senpai-lab</title><meta name="description" content="概要"><main>{self.quote}{service_name}を提供しています。</main>'
        for route in ('/', self.path):
            page_path = self.root / 'site/dist' / route.lstrip('/') / 'index.html'
            page_path.write_text(page_html)
        self.analysis['scopes']['queries'] = {'missing': [], 'previous_missing': [], 'current': {
            self.path: {service_name: [100, 10]}}}
        proposal = {**self.proposal, 'description': f'仕事の流れを聞き取り、{service_name}として進めます。'}
        with patch.object(self, 'ai', side_effect=[proposal, self.review]), \
             patch('improve.publish_data'):
            self.improve()
        result = json.loads(self.status_file.read_text())
        self.assertEqual(result['status'], 'updated')

    def test_short_admin_query_is_caught(self):
        """T7: 4〜5文字の検索語が公開テキストに混入した場合も拒否する。"""
        self.enabled()
        short_query = 'AI秘密'  # 4文字
        self.analysis['scopes']['queries'] = {'missing': [], 'previous_missing': [], 'current': {
            self.path: {short_query: [100, 10]}}}
        leaked_proposal = {**self.proposal, 'title': f'{short_query}の活用支援',
                           'description': '仕事の流れを聞き取り、課題に合わせてAIを使った業務の仕組みを整備する支援です。'}
        with patch.object(self, 'ai', side_effect=[leaked_proposal, self.review]), \
             patch('improve.publish_data') as publish:
            with self.assertRaises(ValueError):
                self.improve()
            publish.assert_not_called()

    def test_consultation_content_string_blocked_in_output(self):
        """T7: 相談内容を模した固有文字列が公開テキストに混入した場合に拒否する。"""
        self.enabled()
        consultation_term = 'consulting_case_xyz'
        self.analysis['traffic'] = [{'path': self.path, 'queries': [
            {'query': consultation_term, 'clicks': 3, 'impressions': 50}], 'sources': []}]
        leaked_proposal = {**self.proposal, 'description': f'{consultation_term}の事例をもとに支援します。'}
        with patch.object(self, 'ai', side_effect=[leaked_proposal, self.review]), \
             patch('improve.publish_data') as publish:
            with self.assertRaises(ValueError):
                self.improve()
            publish.assert_not_called()

    def test_published_json_does_not_contain_admin_data(self):
        """T7: publish_data に渡される公開JSONに管理者データが含まれないことを確認する。"""
        self.enabled()
        self.analysis['scopes']['queries'] = {'missing': [], 'previous_missing': [], 'current': {
            self.path: {'secret_query_term': [100, 10]}}}
        self.analysis['traffic'] = [{'path': self.path, 'queries': [
            {'query': 'admin_search_term', 'clicks': 5, 'impressions': 100}], 'sources': []}]
        published = {}
        def capture_publish(path, old, new, run_dir):
            published.update(new)
        with patch.object(self, 'ai', side_effect=[self.proposal, self.review]), \
             patch('improve.publish_data', side_effect=capture_publish):
            self.improve()
        for value in published.values():
            text = json.dumps(value, ensure_ascii=False)
            self.assertNotIn('secret_query_term', text)
            self.assertNotIn('admin_search_term', text)

    # 管理者データを模した偽の固有文字列。短い検索語・計測値・流入元・キャンペーン名・相談内容を含む。
    FAKE_QUERY = '鴨税'
    FAKE_CONSULTATION = '山田商店の在庫見積もり相談'
    FAKE_SOURCE = 'qvzref'
    FAKE_CAMPAIGN = '冬の秘匿施策'
    FAKE_METRICS = ('4271', '9173', '3901')

    def admin_fixture(self):
        """検索語・計測値・流入元・相談内容を、候補選択の根拠（分析と改善記録）にだけ置く。"""
        self.candidate.update({'views': 4271, 'clicks': 17, 'previous_views': 3901, 'previous_clicks': 88})
        self.analysis['scopes']['queries'] = {'missing': [], 'previous_missing': [], 'current': {
            self.path: {self.FAKE_QUERY: [4271, 17], self.FAKE_CONSULTATION: [9173, 3]}}, 'previous': {}}
        self.analysis['scopes']['ga4']['current'] = {
            'link_rates': {}, 'pages': {self.path: {'views': 4271}}, 'sessions': 9173,
            'sources': {f'{self.FAKE_SOURCE} / referral': 4271, 'google / organic': 3901},
            'campaigns': {f'{self.FAKE_SOURCE} / cpc / {self.FAKE_CAMPAIGN}': 9173},
            'page_sources': {self.path: {f'{self.FAKE_SOURCE} / referral': 4271}},
            'click_destinations': [{'source': self.path, 'event': 'interest_click_contact',
                                    'destination': f'https://example.invalid/{self.FAKE_CONSULTATION}', 'clicks': 9173}]}
        self.analysis['traffic'] = [{'path': self.path, 'views': 4271,
                                     'queries': [{'query': self.FAKE_CONSULTATION, 'clicks': 3, 'impressions': 9173}],
                                     'sources': [{'source': f'{self.FAKE_SOURCE} / referral', 'views': 4271}]}]
        # 前回の改善記録にも、相談内容と計測値を模した文字列を置く（生成には渡さない）。
        record = self.history / 'improvements' / '2026-10-04' / 'status.json'
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps({'status': 'updated', 'path': self.path, 'period_end': '2026-10-04',
                                      'detail': f'{self.FAKE_CONSULTATION}を受けて{self.FAKE_QUERY}を反映',
                                      'next_evaluation': '2099-01-01', 'recommendation_id': 'ctr-00000000',
                                      'baseline': {'scope': 'overall', 'path': self.path, 'views': 9173, 'clicks': 3}},
                                     ensure_ascii=False))

    def fake_strings(self):
        return (self.FAKE_QUERY, self.FAKE_CONSULTATION, self.FAKE_SOURCE, self.FAKE_CAMPAIGN, *self.FAKE_METRICS)

    def test_generation_input_is_limited_to_public_text_and_fixed_instruction(self):
        """T7: 生成と評価の入力は公開本文・事業情報・固定の変更指示だけで、管理者データの偽文字列を含まない。"""
        self.enabled()
        self.admin_fixture()
        prompts = []

        def capture(folder, prompt, schema):
            prompts.append((folder.name, prompt))
            return self.proposal if folder.name == 'draft' else self.review
        with patch.object(self, 'ai', side_effect=capture), \
             patch('improve.publish_data'):
            self.improve()
        self.assertEqual(self.status(), 'updated')
        self.assertEqual([name for name, _ in prompts], ['draft', 'review'])
        for name, prompt in prompts:
            for fake in self.fake_strings():
                with self.subTest(prompt=name, fake=fake):
                    self.assertNotIn(fake, prompt)
        context = self.context(prompts[0][1])
        self.assertEqual(set(context), {'scope', 'page_path', 'change', 'instruction', 'page_title', 'page_description',
                                        'page_content', 'business', 'previous_changes', 'feedback_rules', 'elegant_review', 'owner_interview', 'search_practices', 'site_pages',
                                        'editorial_goal', 'official_practices', 'location_comparison', 'location_comparison_note'})
        self.assertIn('TH30 KJ法', context['elegant_review'])
        self.assertIn('https://developers.google.com/search/updates', context['search_practices'])
        self.assertEqual(context['instruction'], improve.INSTRUCTIONS['title-description'])
        self.assertEqual(context['previous_changes'], [{'path': self.path, 'status': 'updated', 'period_end': '2026-10-04'}])
        # 効果測定の基準（非公開の記録）には、選択の根拠の計測値を残す。
        self.assertEqual(json.loads(self.status_file.read_text())['baseline']['views'], 4271)

    def test_aio_generation_input_keeps_only_observation_fields(self):
        """T7: AIOの生成入力は同じ質問の観測の必要な項目だけにする。"""
        self.enabled()
        signal = {'scope': 'aio', 'path': self.path, 'question_id': 'Q204', 'reason': '同一質問の２回の直接出典未確認',
                  'observations': [{'provider': 'Codex', 'question': '業務の仕組み化を相談できる先', 'question_id': 'Q204',
                                    'target_cited': False, 'official_urls': ['https://senpai-lab.com/x'], 'answer': '回答A',
                                    'private_note': self.FAKE_CONSULTATION}],
                  'competitor_findings': [{'category': 'conditions_price', 'status': 'confirmed', 'public_summary':'公開条件を記載', 'question':'契約前の検証の流れはどうなっていますか？', 'action':'ask_owner', 'private_note':self.FAKE_CONSULTATION}]}
        self.analysis['opportunities'] = []
        with patch.object(self, 'signals', [signal]), \
             patch.object(self, 'ai', side_effect=[self.proposal, self.review]) as model, patch('improve.publish_data'):
            self.improve()
        context = self.context(model.call_args_list[0].args[1])
        self.assertEqual(context['observations'], [{'provider': 'Codex', 'question': '業務の仕組み化を相談できる先',
                                                    'question_id': 'Q204', 'target_cited': False, 'answer': '回答A'}])
        self.assertEqual((context['question_id'], context['reason']), ('Q204', signal['reason']))
        self.assertEqual(context['competitor_findings'][0]['question'], '契約前の検証の流れはどうなっていますか？')
        self.assertNotIn('private_note', context['competitor_findings'][0])
        self.assertIn('契約前の検証の流れ', owner_interview.list_requests(self.history)[0]['questions']['evidence'])
        self.assertNotIn(self.FAKE_CONSULTATION, model.call_args_list[1].args[1])

    def test_admin_strings_in_generated_text_are_rejected_before_publish(self):
        """T7: 生成文に短い検索語・全角の計測値・流入元・キャンペーン名・相談内容が混ざると公開しない。"""
        self.enabled()
        self.admin_fixture()
        description = '仕事の流れを聞き取り、課題に合わせてAIを使った業務の仕組みを整備する支援です。'
        admin = '管理者データが公開テキストに混入しています'
        leaks = {
            'short-query': ({'description': description + f'{self.FAKE_QUERY}の相談も承ります。'}, admin),
            'source-case': ({'description': description + 'QVZREFの読者に向けて説明します。'}, admin),
            'campaign': ({'description': description + f'{self.FAKE_CAMPAIGN}の案内です。'}, admin),
            'consultation': ({'description': description + f'{self.FAKE_CONSULTATION}にも対応します。'}, admin),
        }
        for name, (change, message) in leaks.items():
            with self.subTest(leak=name):
                if self.status_file.exists():
                    self.status_file.unlink()
                with patch.object(self, 'ai', side_effect=[{**self.proposal, **change}, self.review]) as model, \
                     patch('improve.publish_data') as publish:
                    with self.assertRaisesRegex(ValueError, message):
                        self.improve()
                publish.assert_not_called()
                self.assertEqual(model.call_count, 1)
                self.assertEqual(self.status(), 'failed')
                self.assertEqual(self.overrides.read_text(), '{}')
        # 全角で書いた計測値も数値として見つけ、本人の確認なしには公開しない。
        self.status_file.unlink()
        with patch('improve.publish_data') as publish, \
             patch.object(self, 'ai', side_effect=[{**self.proposal, 'description': description + '４２７１件の相談を受けました。'}]):
            self.improve()
        publish.assert_not_called()
        self.assertEqual(json.loads(self.status_file.read_text())['pending_reason'], owner_interview.OWNER_CONFIRMATION)

    def test_public_general_words_matching_admin_terms_are_not_rejected(self):
        """T7: 公開済みの一般語・数値が検索語や流入元と同じでも、単純な一致だけでは拒否しない。"""
        self.enabled()
        self.admin_fixture()
        # 2文字の検索語「業務」と流入元「google」は、公開本文と事業情報にある一般語。
        self.analysis['scopes']['queries']['current'][self.path]['業務'] = [500, 5]
        (self.root / 'site/src/data/site.json').write_text(json.dumps(
            {'services': [{'slug': 'workflows', 'title': 'Google Workspaceを使う業務の仕組み化'}]}, ensure_ascii=False))
        html = ('<title>AIによる業務の仕組み化｜明石 | senpai-lab</title><meta name="description" content="3つの段階で進める支援"><main>'
                + self.quote + '進め方は3つの段階です。</main>')
        (self.root / 'site/dist' / self.path.lstrip('/') / 'index.html').write_text(html)
        proposal = {**self.proposal, 'description': '仕事の流れを聞き取り、3つの段階でGoogleなどのAIを使った業務の仕組みを整備します。'}
        published = {}
        with patch.object(self, 'ai', side_effect=[proposal, self.review]), \
             patch('improve.publish_data', side_effect=lambda path, old, new, run_dir: published.update(new)):
            self.improve()
        self.assertEqual(self.status(), 'updated')
        self.assertEqual(published[self.path]['description'], proposal['description'])

    def test_published_json_and_rendered_html_exclude_admin_strings(self):
        """T7: 公開JSONと、それを使うHTMLの箇所に管理者データの偽文字列が残らない。

        Astro の build は重いので、テンプレートが公開JSONから読む項目を検査し、同じ対応でHTMLを組み立てて確かめる。
        """
        from html import escape
        source = Path(__file__).resolve().parents[2] / 'site/src'
        schema = (source / 'lib/site-data.ts').read_text(encoding='utf-8')
        layout = (source / 'layouts/Base.astro').read_text(encoding='utf-8')
        home = (source / 'pages/index.astro').read_text(encoding='utf-8')
        # 公開JSONに許すのは検証済みの公開文言5項目だけ。
        block = re.search(r'pageOverrides = z\.record\(z\.string\(\), z\.strictObject\(\{(.*?)\}\)\)', schema, re.S).group(1)
        self.assertEqual(re.findall(r'^\s*(\w+):', block, re.M), ['title', 'description', 'cta', 'intro', 'faq'])
        # テンプレートが使う公開JSONの項目は、ページの title・description とトップの cta だけ。
        self.assertEqual(sorted(set(re.findall(r'seo\?\.(\w+)', layout))), ['description', 'title'])
        self.assertEqual(re.findall(r"pageOverrides\['/'\]\?\.(\w+)", home), ['cta'])
        self.assertEqual(len(re.findall(r'pageOverrides', layout + home)), 4)
        self.enabled()
        self.admin_fixture()
        second = self.root / 'site/dist/services/training/index.html'
        second.parent.mkdir(parents=True)
        second.write_text((self.root / 'site/dist' / self.path.lstrip('/') / 'index.html').read_text())
        self.analysis['opportunities'] = [{**self.candidate, 'path': '/services/training/'}, self.candidate]
        published = {}

        def answer(folder, prompt, schema):
            return self.review if folder.name == 'review' else self.whole

        def publish(path, old, new, run_dir):
            published.update(new)
            self.overrides.write_text(json.dumps(published, ensure_ascii=False))
        # 1回目に1件、翌日に直近更新を除いた次の1件を公開し、両方の公開文を集める。
        for end in (self.end, self.end + timedelta(days=1)):
            with patch.object(self, 'ai', side_effect=answer), \
                 patch('improve.publish_data', side_effect=publish):
                self.improve(end)
            record = json.loads((self.history / 'improvements' / end.isoformat() / 'status.json').read_text())
            self.assertEqual(record['status'], 'updated')
        self.assertEqual(set(published), {'/services/training/', self.path})
        pages = []
        for path, seo in published.items():
            title = escape(f'{seo.get("title", "元の見出し")} | senpai-lab')
            description = escape(seo.get('description', '元の説明'))
            pages.append(f'<title>{title}</title><meta name="description" content="{description}">'
                         f'<meta property="og:title" content="{title}"><meta property="og:description" content="{description}">')
        text = json.dumps(published, ensure_ascii=False) + '\n'.join(pages)
        for fake in self.fake_strings():
            with self.subTest(fake=fake):
                self.assertNotIn(fake, text)

    # T15: 管理画面の推奨（insights.build）と自動改善（improve.run）を同じ候補・同じ施策IDでつなぐ。
    AIO_PATH = '/services/ai-adoption/'

    def shared_fixture(self):
        """相談導線・検索・対象外ページ・AIOの候補と、トップを直近に更新した記録を置く。"""
        self.analysis['opportunities'] = [
            {'scope': 'ga4', 'path': '/', 'views': 300, 'clicks': 3, 'previous_views': 300, 'previous_clicks': 12},
            self.candidate,
            {'scope': 'overall', 'path': '/works/', 'views': 400, 'clicks': 2, 'previous_views': 400, 'previous_clicks': 20}]
        self.signals = [{'scope': 'aio', 'path': self.AIO_PATH, 'question_id': 'Q204', 'reason': '同一質問の２回の直接出典未確認',
                         'observations': [{'provider': 'Codex', 'question': '業務にAIを入れる相談先', 'question_id': 'Q204',
                                           'target_cited': False, 'official_urls': [], 'answer': f'回答{index}'}
                                          for index in range(2)]}]
        page = self.root / 'site/dist' / self.AIO_PATH.lstrip('/') / 'index.html'
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text((self.root / 'site/dist' / self.path.lstrip('/') / 'index.html').read_text())
        recent = self.history / 'improvements' / '2026-12-12' / 'status.json'
        recent.parent.mkdir(parents=True, exist_ok=True)
        recent.write_text(json.dumps({'status': 'updated', 'path': '/', 'period_end': '2026-12-12', 'recommendation_id': 'cta-home',
                                      'next_evaluation': '2027-01-02', 'baseline': {'scope': 'ga4', 'path': '/', 'views': 300, 'clicks': 12}}))

    def dashboard(self, end=None):
        """管理画面の推奨を作る。AIOの観測は自動改善と同じ候補を返す。"""
        (self.private / CONFIG).write_text('{"enabled": true}')
        shutil.copytree(Path(__file__).resolve().parents[1] / 'aio', self.root / 'tools/aio', dirs_exist_ok=True, ignore=shutil.ignore_patterns('*.py', '*.md'))
        shutil.copy(insights.ROOT / 'site/src/data/search-intents.json', self.root / 'site/src/data')
        with patch.object(insights, 'search_cycle_candidates', return_value=self.signals):
            result = insights.build(self.origin, end or self.end, self.analysis, configured=['GA4', 'Search Console'],
                                    private=self.private, history=self.history, root=self.root, observation_day=end or self.end)
        return result['recommendations']

    def improve_round(self, end=None):
        with patch.object(self, 'ai', side_effect=[self.whole, self.review]) as model, patch('improve.publish_data'):
            self.improve(end)
        return model

    def test_dashboard_top_executable_recommendation_is_the_one_improved(self):
        """T15: 管理画面で更新可能な最優先の推奨が、そのまま自動改善の対象になり、同じIDで記録される。"""
        self.enabled()
        self.shared_fixture()
        rows = {row['id']: row for row in self.dashboard()}
        ctr = insights.recommendation_id(self.candidate)
        works = insights.recommendation_id({'scope': 'overall', 'path': '/works/'})
        # 対象・実行種別・実行可能性を推奨に持つ。直近に更新したトップと対象外のページは自動にしない。
        self.assertEqual({key: rows['cta-home'][key] for key in ('scope', 'path', 'change', 'executable', 'blocked', 'automation')},
                         {'scope': 'ga4', 'path': '/', 'change': 'cta', 'executable': False, 'blocked': 'recent', 'automation': 'semi'})
        self.assertEqual((rows[works]['executable'], rows[works]['blocked'], rows[works]['automation']), (False, 'not-allowed', 'manual'))
        self.assertEqual((rows[ctr]['change'], rows[ctr]['executable'], rows[ctr]['automation']), ('title-description', True, 'auto'))
        self.assertEqual((rows['aio-Q204']['path'], rows['aio-Q204']['executable']), (self.AIO_PATH, True))
        first = next(row for row in self.dashboard() if row.get('executable'))
        self.improve_round()
        record = json.loads(self.status_file.read_text())
        self.assertEqual((record['status'], record['recommendation_id'], record['path']), ('updated', first['id'], first['path']))
        self.assertEqual(first['id'], ctr)
        # 変更後の管理画面では、同じIDの推奨が効果測定待ちに変わり、改善記録からたどれる。
        after = self.dashboard()
        changed = next(row for row in after if row['id'] == record['recommendation_id'])
        self.assertEqual((changed['blocked'], changed['automation'], changed['executable']), ('recent', 'semi', False))
        saved = json.loads((self.history / 'insights' / f'{self.end}.json').read_text())
        self.assertIn(record['recommendation_id'], [item['recommendation_id'] for item in saved['improvements']])
        # 翌日は、更新した直後の2ページを除き、残った最優先の推奨（AIO）を選ぶ。トップは当日の別の回でも更新している。
        evening = self.history / 'improvements' / f'{self.end}-19' / 'status.json'
        evening.parent.mkdir(parents=True)
        evening.write_text(json.dumps({'status': 'updated', 'path': '/', 'period_end': self.end.isoformat(), 'recommendation_id': 'cta-home'}))
        following = self.end + timedelta(days=1)
        expected = next(row for row in self.dashboard(following) if row.get('executable'))
        self.assertEqual(expected['id'], 'aio-Q204')
        self.improve_round(following)
        record = json.loads((self.history / 'improvements' / following.isoformat() / 'status.json').read_text())
        self.assertEqual((record['recommendation_id'], record['baseline']), ('aio-Q204', self.signals[0]))

    def test_improvement_follows_rank_when_score_is_implemented(self):
        """T15: score() の点が変わっても、自動改善は管理画面と同じ rank() の順位に従う。

        rank() は evidence_order の段を先に守るので、点の高い AIO（段4）が検索クリック率（段3）を追い越さない。
        score() 自体は変えず、点の付け方だけをこのテストの中で差し替える。
        """
        self.enabled()
        self.shared_fixture()
        ctr = insights.recommendation_id(self.candidate)
        priority = lambda row: 95 if row['area'] == 'aio' else 5
        with patch.object(insights, 'score', side_effect=priority):
            rows = self.dashboard()
            first = next(row for row in rows if row.get('executable'))
            self.improve_round()
        points = {row['id']: row['priority'] for row in rows}
        self.assertEqual((points['aio-Q204'], points[ctr]), (95, 5))
        self.assertEqual(first['id'], ctr)
        record = json.loads(self.status_file.read_text())
        self.assertEqual((record['status'], record['recommendation_id'], record['path']), ('updated', ctr, first['path']))

    def test_pending_candidates_are_light_executable_rows_in_dashboard_order(self):
        """T15: 設定確認待ちの記録は、更新可能な候補だけを管理画面と同じ順・同じIDで軽く残す。"""
        self.shared_fixture()
        executable = [row for row in self.dashboard() if row.get('executable')]
        with patch.object(self, 'ai') as model:
            self.improve()
        model.assert_not_called()
        record = json.loads(self.status_file.read_text())
        self.assertEqual(record['status'], 'pending')
        self.assertEqual(record['candidates'], [
            {'recommendation_id': row['id'], 'scope': row['scope'], 'path': row['path'],
             'question_id': 'Q204' if row['scope'] == 'aio' else None, 'change': row['change']} for row in executable])
        self.assertNotIn('views', json.dumps(record['candidates']))

    def test_a_change_replaced_by_a_later_one_still_leaves_its_effect(self):
        self.enabled()
        with patch.object(self, 'ai', side_effect=[self.whole, self.review]), patch('improve.publish_data'):
            self.improve()
        self.published()
        later = self.end + timedelta(days=31)
        self.compared(later)
        first = json.loads(self.status_file.read_text())
        after = (self.end + timedelta(days=8)).isoformat()
        second = self.history / 'improvements' / after / 'status.json'
        second.parent.mkdir(parents=True)
        second.write_text(json.dumps({**first, 'period_end': after, 'cycle_id': after, 'next_evaluation': '2099-01-01'}))
        # 後の変更で文が置き換わり、本番の文とは一致しなくなっている。
        with patch('improve.published_change', return_value=False):
            self.improve(later, prepare_only=True)
        effect = json.loads((self.history / 'effects' / self.end.isoformat() / f'{later}.json').read_text())
        self.assertEqual(effect['overlapping_updates'], [after])

    def test_effect_measurement_keeps_the_same_recommendation_id(self):
        """T15: 提案・判断・変更・効果測定を同じ施策IDで追える。"""
        self.enabled()
        self.shared_fixture()
        self.analysis['opportunities'] = [self.candidate]
        self.signals = []
        self.improve_round()
        record = json.loads(self.status_file.read_text())
        later = self.end + timedelta(days=31)
        later_analysis = {'opportunities': [], 'scopes': {
            'ga4': {'missing': ['未取得'], 'previous_missing': [], 'current': {'link_rates': {}}},
            'overall': {'missing': [], 'previous_missing': [], 'current': {self.path: (200, 1)}, 'previous': {self.path: (180, 10)}}}}
        self.analysis = later_analysis
        self.assertFalse(any(row['id'] == f'revisit-{self.end}' for row in self.dashboard(later)))
        self.published()
        self.compared(later, baseline_rate=0.06, observed_rate=0.005, difference=-0.055)
        self.improve(later)
        effect = json.loads((self.history / 'effects' / self.end.isoformat() / f'{later}.json').read_text())
        self.assertEqual(effect['recommendation_id'], record['recommendation_id'])
        rows = self.dashboard(later)
        revisit = next(row for row in rows if row['id'] == f'revisit-{self.end}')
        self.assertEqual(revisit['recommendation_id'], record['recommendation_id'])
        saved = json.loads((self.history / 'insights' / f'{later}.json').read_text())
        tracked = next(item for item in saved['improvements'] if item['period_end'] == self.end.isoformat())
        self.assertEqual((tracked['recommendation_id'], tracked['effect']['recommendation_id']),
                         (record['recommendation_id'], record['recommendation_id']))

    def test_recorded_change_fields_reach_the_dashboard_records(self):
        """T15: improve.run が保存した変更前・記録日時・基準・変更日・AI引用の観測を、管理画面の改善記録へ渡す。"""
        self.enabled()
        self.shared_fixture()
        self.analysis['opportunities'] = []
        self.improve_round()
        status = json.loads(self.status_file.read_text())
        later = self.end + timedelta(days=31)
        observation = {'provider': 'Codex', 'id': 'Q204', 'at': f'{later}T07:00:00+09:00', 'target_hit': True, 'hit': True, 'answer': '偽の回答本文'}
        later_analysis = {'opportunities': [], 'scopes': {'ga4': {'missing': ['未取得'], 'previous_missing': [], 'current': {}}}}
        self.analysis = later_analysis
        self.signals = []
        self.published()
        with patch('search_rounds.observations', return_value=[observation]), patch.object(improve, 'search_hours', return_value=(7,)):
            self.improve(later)
        self.dashboard(later)
        saved = json.loads((self.history / 'insights' / f'{later}.json').read_text())
        record = next(item for item in saved['improvements'] if item['period_end'] == self.end.isoformat())
        self.assertEqual(record['recommendation_id'], 'aio-Q204')
        self.assertEqual((record['before_display'], record['recorded_at']), (status['before_display'], status['recorded_at']))
        # AIOの基準は、観測ごとの質問IDと引用の判定と回答元だけを渡し、第三者の回答本文は渡さない。
        self.assertEqual(status['baseline']['observations'][0]['answer'], '回答0')
        self.assertEqual(record['baseline'], {**status['baseline'], 'observations': [
            {'question_id': 'Q204', 'target_cited': False, 'provider': 'Codex'}] * 2})
        # トップ以外の初めての変更なので、変更前の公開設定は無く、項目を作らない。
        self.assertIsNone(status['before'])
        self.assertNotIn('before', record)
        self.assertEqual(record['effect']['change_date'], self.end.isoformat())
        self.assertEqual(record['effect']['observation'], {'target_cited': True, 'provider': 'Codex'})
        for answer in ('偽の回答本文', '回答0', '回答1'):
            self.assertNotIn(answer, json.dumps(saved['improvements'], ensure_ascii=False))

    def test_recommendation_id_recorded_in_status(self):
        """T15: 改善の状態に施策IDが記録されることを確認する。"""
        self.enabled()
        with patch.object(self, 'ai', side_effect=[self.proposal, self.review]), \
             patch('improve.publish_data'):
            self.improve()
        result = json.loads(self.status_file.read_text())
        self.assertEqual(result['status'], 'updated')
        self.assertIn('recommendation_id', result)
        self.assertTrue(result['recommendation_id'].startswith('ctr-'))

    def test_recommendation_id_in_skip_and_effect(self):
        """T15: 見送りと効果測定にも施策IDが記録されることを確認する。"""
        self.enabled()
        # 今の説明文と同じ提案は、更新せずに見送る。
        self.overrides.write_text(json.dumps({self.path: {'description': self.proposal['description']}}))
        with patch.object(self, 'ai', side_effect=[self.proposal, self.agreed]), \
             patch('improve.publish_data'):
            self.improve()
        result = json.loads(self.status_file.read_text())
        self.assertEqual(result['status'], 'skipped')
        self.assertIn('recommendation_id', result)
        self.assertEqual(result['recommendation_id'], insights.recommendation_id(self.candidate))
        # 効果測定にも recommendation_id を含む
        self.status_file.unlink()
        self.overrides.write_text('{}')
        with patch.object(self, 'ai', side_effect=[self.proposal, self.review]), \
             patch('improve.publish_data'):
            self.improve()
        self.assertEqual(json.loads(self.status_file.read_text())['status'], 'updated')
        # 公開後28日分の集計が確定する31日後に、効果測定を実行する
        later = self.end + timedelta(days=31)
        later_analysis = copy.deepcopy(self.analysis)
        later_analysis['opportunities'] = []
        later_analysis['scopes'] = {'overall': {'missing': [], 'previous_missing': [],
            'current': {self.path: (200, 15)}, 'previous': {self.path: (180, 10)}}}
        self.analysis = later_analysis
        self.published()
        self.compared(later)
        self.improve(later)
        effect_file = self.history / 'effects' / self.end.isoformat() / f'{later.isoformat()}.json'
        self.assertTrue(effect_file.exists())
        effect = json.loads(effect_file.read_text())
        self.assertIn('recommendation_id', effect)


class KnowledgeFlowTest(unittest.TestCase):
    def test_archived_ga_paths_omit_query_and_cta_decline_is_identified(self):
        with TemporaryDirectory() as tmp, patch.object(knowledge, 'HISTORY', Path(tmp)):
            end = date(2026, 12, 13)
            origin = 'https://senpai-lab.com'
            for offset in range(14):
                day = end - timedelta(days=offset)
                metric = 3 if offset < 7 else 10
                knowledge.archive_ga(day, origin, {'totals': [((day.strftime('%Y%m%d'),), (2, 1))], 'sources': [], 'entry': [(('/?private=example',), (1,))],
                    'pages': [(('/?private=example',), (30, 50))], 'events': [(('/?private=example', 'interest_view_home_contact'), (30,)),
                    (('/?private=example', 'interest_click_home_contact'), (metric,))], 'limited': [], 'timezones': {'Asia/Tokyo'}})
            report = (Path(tmp) / 'daily' / end.isoformat() / 'ga4.json').read_text()
            self.assertNotIn('private=example', report)
            analysis = knowledge.analyze(origin, end)
            self.assertEqual(analysis['opportunities'][0]['scope'], 'ga4')
            self.assertEqual(analysis['opportunities'][0]['clicks'], 21)

    def test_published_facts_review_fails_closed(self):
        good = {'published_facts_only': {'passed': True, 'unsupported': [], 'evidence': '公開本文と照合'}}
        self.assertTrue(improve.published_facts_passed(good))
        for bad in ({}, {'published_facts_only': None}, {'published_facts_only': {**good['published_facts_only'], 'unsupported': ['未公開の実績']}},
                    {'published_facts_only': {**good['published_facts_only'], 'evidence': ' '}},
                    {'published_facts_only': {**good['published_facts_only'], 'passed': 'true'}},
                    {'published_facts_only': {'passed': True, 'evidence': '一覧がない'}}):
            self.assertFalse(improve.published_facts_passed(bad), bad)


if __name__ == '__main__':
    unittest.main()
