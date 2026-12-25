import copy
import json
import re
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import improve
import insights
import knowledge
import owner_interview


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
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json') as ai, patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end, prepare_only=True)
            self.assertNotIn('pending_reason', json.loads(self.status_file.read_text()))
            improve.run(self.origin, self.end)
            first = json.loads(self.status_file.read_text())
            self.assertEqual(first['pending_reason'], owner_interview.OWNER_CONFIRMATION)
            improve.run(self.origin, self.end)
            second = json.loads(self.status_file.read_text())
            self.assertEqual(first['status'], 'pending')
            self.assertEqual(first['interview_id'], second['interview_id'])
            ai.assert_not_called()
            publish.assert_not_called()
        self.interview_auto_answer = True
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', side_effect=[self.proposal, self.review]), patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end)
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
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', side_effect=generate), patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end)
            self.assertEqual(self.status(), 'pending')
            old = json.loads(self.status_file.read_text())['reapproval_version']
            improve.run(self.origin, self.end)
            self.assertEqual(json.loads(self.status_file.read_text())['reapproval_version'], old)
            publish.assert_not_called()
        self.interview_auto_answer = True
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', side_effect=[self.proposal, self.review]), patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end)
            self.assertEqual(self.status(), 'updated')
            publish.assert_called_once()
        self.assertTrue((self.status_file.parent / 'attempt-history' / old / 'review/result.json').exists())

    def test_owner_scope_fields_and_missing_evidence_gate(self):
        self.interview_auto_answer = False
        self.enabled()
        page = self.root / 'site/dist' / self.path.lstrip('/') / 'index.html'
        original = page.read_text()
        page.unlink()
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json') as ai:
            improve.run(self.origin, self.end)
            self.assertIn('根拠', json.loads(self.status_file.read_text())['detail'])
            ai.assert_not_called()
            page.write_text(original)
            improve.run(self.origin, self.end)
        record = owner_interview.list_requests(self.history)[0]
        with self.assertRaises(ValueError):
            owner_interview.record_answers(self.history, record['id'], {'approved': True, 'confirmation': '明示確認',
                'answers': dict.fromkeys(record['questions'], '確認済み'), 'public_answer_keys': ['intent'],
                'public_scope': {'target': self.path, 'change': 'title-description', 'fields': ['title'], 'description': 'タイトルのみ'}})
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json') as ai, patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end)
            ai.assert_not_called()
            publish.assert_not_called()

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
        (self.private / 'weekly-readings.json').write_text('{"ai_enabled": true, "auto_reload_off_confirmed": true}')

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

    def test_adopted_search_practices_reach_only_the_daily_generation(self):
        self.enabled()
        adopted=[{'id':'20261213-1','topic':'説明文','change':'結論を先に書く','url':'https://example.com/a','field':'copy','reasons':{'codex':'内部の理由'}}]
        for daily,found in ((True,adopted),(True,[]),(False,adopted)):
            generated=unittest.mock.Mock(side_effect=[self.proposal,self.review])
            extra={'analysis':self.analysis,'signals':[],'settings':{'subscription_only':True},'generator':generated}
            with self.subTest(daily=daily,found=bool(found)),patch('improve.publish_data'),patch('improve.analyze',return_value=self.analysis),patch('improve.ai_json',generated), \
                    patch.object(improve.search_practices,'open_points',return_value=found) as points:
                self.status_file.unlink(missing_ok=True)
                self.overrides.write_text('{}')
                improve.run(self.origin,self.end,daily=extra if daily else None)
            prompt=generated.call_args_list[0].args[1]
            self.assertEqual('結論を先に書く' in prompt,daily and bool(found))
            self.assertNotIn('内部の理由',prompt)
            if daily:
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
                        import open_items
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
        self.editorial.write_text(json.dumps({'status': 'ready', 'reviewed_by': ['codex', 'claude'], 'input_version': 'c' * 64, 'proposal': {
            'decision': 'existing_faq', 'path': self.path, 'faq_id': 'scope', 'question': 'どんな仕事を頼めますか？', 'gap': '始め方の説明が足りない',
            'proposal': '完成の条件を先に決めてから始めることを補足する。', **fields},
            'evidence': [{'key': 'note:1', 'title': '記事', 'url': 'https://note.com/x', 'quote': '完成の条件を先に決めてから始めます。', 'textHash': 'h'}]}))
        facts = {'published_facts_only': {'passed': True, 'unsupported': [], 'evidence': '公開済みの発信と照合'}}
        return {**self.proposal, 'description': '概要', 'intro': '', 'body': '完成の条件を先に決めてから始めます。', 'top_page_points': []}, {**self.review, **facts}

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
        page = '<title>x</title><main>今の補足文<p>{}</p></main>'
        for shown, expected in (('', False), (proposal['body'], True)):
            with patch('improve.fetch', return_value=(page.format(shown).encode(), 'text/html', [])):
                self.assertEqual(improve.published_change(record, self.origin), expected)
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
            # 新しいFAQと、両AIの検収がそろっていない候補は、自動の候補にしない。
            for other in ({'proposal': {**saved['proposal'], 'decision': 'new_faq'}}, {'reviewed_by': ['codex']}, {'status': 'published'}):
                self.editorial.write_text(json.dumps({**saved, **other}))
                self.assertEqual(improve.faq_targets(self.history, set()), [])
            publish.assert_not_called()
        self.editorial.write_text(json.dumps(saved))
        self.assertEqual([row['blocked'] for row in improve.faq_targets(self.history, {self.path})], ['unpublished'])

    def test_structure_point_and_unpublished_page_are_not_rewritten(self):
        self.analysis['opportunities'] = []
        self.decide_point(field='site')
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

    def test_more_observations_reopen_a_skip_but_never_a_published_change(self):
        skip = {'decision': 'skip', 'reason': '根拠不足'}
        generated, daily = self.daily(skip, self.agreed, {**self.proposal, 'intro': ''}, self.review, observed=30)
        with patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end, daily=daily)
            improve.run(self.origin, self.end, daily=daily)
            self.assertEqual((self.status(), generated.call_count), ('skipped', 2))
            improve.run(self.origin, self.end, daily={**daily, 'observed': 34})
            self.assertEqual((self.status(), generated.call_count), ('updated', 4))
            improve.run(self.origin, self.end, daily={**daily, 'observed': 40})
        self.assertEqual(generated.call_count, 4)
        publish.assert_called_once()
        self.assertEqual(json.loads((self.status_file.parent / 'previous-status.json').read_text())['status'], 'skipped')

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
        self.assertTrue((effect.parent/f'{next_day.isoformat()}.json').is_file())

    def test_no_credits_and_insufficient_data_prevent_model_and_publish(self):
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json') as ai, patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end)
            self.assertEqual(self.status(), 'pending')
            self.enabled()
            improve.run(self.origin, self.end, prepare_only=True)
            self.assertEqual(self.status(), 'pending')
            self.analysis['opportunities'] = []
            self.analysis['scopes']['overall']['missing'] = ['2026-12-01']
            improve.run(self.origin, self.end)
            self.assertEqual(self.status(), 'pending')
            self.analysis['scopes']['overall']['missing'] = []
            improve.run(self.origin, self.end)
            self.assertEqual(self.status(), 'skipped')
            ai.assert_not_called()
            publish.assert_not_called()

    def test_independent_rejection_never_publishes(self):
        self.enabled()
        review = {**self.review, 'checks': {**self.review['checks'], 'business_alignment': False}}
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', side_effect=[self.proposal, review]) as ai, patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end)
            self.assertEqual(self.status(), 'rejected')
            improve.run(self.origin, self.end)
            self.assertEqual(ai.call_count, 2)
            publish.assert_not_called()

    def test_verified_change_records_baseline_and_suppresses_repetition(self):
        self.enabled()
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', side_effect=[self.proposal, self.review]) as ai, patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end)
            result = json.loads(self.status_file.read_text())
            self.assertEqual(result['status'], 'updated')
            self.assertEqual(result['baseline'], self.candidate)
            self.assertNotIn('title', publish.call_args.args[2][self.path])
            # 更新の翌日までは、変更後の観測を待つ。
            improve.run(self.origin, self.end + timedelta(days=1))
            self.assertEqual(ai.call_count, 2)
            self.assertEqual(publish.call_count, 1)
            self.analysis['opportunities'] = []
            improve.run(self.origin, self.end + timedelta(days=28))
            effect = self.history / 'effects' / self.end.isoformat() / (self.end + timedelta(days=28)).isoformat()
            self.assertEqual(json.loads(effect.with_suffix('.json').read_text())['observed_rate'], 0.05)

    def test_analysis_period_matches_dashboard_while_record_stays_weekly(self):
        """管理画面と同じ確定期間で比べ、記録の置き場所と1週1件の判定は週の終わりのまま残す。"""
        self.enabled()
        confirmed, ga_end = self.end + timedelta(days=2), self.end + timedelta(days=5)
        with patch('improve.analyze', return_value=dict(self.analysis, end=confirmed.isoformat())) as analyze, \
                patch('improve.ai_json', side_effect=[self.proposal, self.review]), patch('improve.publish_data'):
            improve.run(self.origin, self.end, analysis_end=confirmed, ga_end=ga_end)
            self.assertEqual(analyze.call_args.args, (self.origin, confirmed, ga_end))
            result = json.loads(self.status_file.read_text())
            self.assertEqual((result['status'], result['period_end']), ('updated', self.end.isoformat()))
            later = self.end + timedelta(days=28)
            self.analysis['opportunities'] = []
            analyze.return_value = dict(self.analysis, end=(later + timedelta(days=2)).isoformat())
            improve.run(self.origin, later, analysis_end=later + timedelta(days=2))
        effect = json.loads((self.history / 'effects' / self.end.isoformat() / f'{later}.json').read_text())
        self.assertEqual(effect['observation_end'], (later + timedelta(days=2)).isoformat())

    def test_without_analysis_end_the_week_end_is_analyzed(self):
        with patch('improve.analyze', return_value=self.analysis) as analyze:
            improve.run(self.origin, self.end, prepare_only=True)
        self.assertEqual(analyze.call_args.args, (self.origin, self.end, None))

    def test_model_skip_and_publish_failure_are_recorded(self):
        self.enabled()
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', side_effect=[{'decision': 'skip', 'reason': '根拠不足'}, self.agreed]), patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end)
            self.assertEqual(self.status(), 'skipped')
            publish.assert_not_called()
        self.status_file.unlink()
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', side_effect=[self.proposal, self.review]), patch('improve.publish_data', side_effect=ValueError('検証失敗')):
            with self.assertRaises(ValueError):
                improve.run(self.origin, self.end)
            self.assertEqual(self.status(), 'failed')
            self.assertEqual(self.overrides.read_text(), '{}')

    def test_aio_feedback_is_actionable_without_ga4_or_search_counts(self):
        self.enabled()
        self.analysis['opportunities'] = []
        self.analysis['scopes']['overall']['missing'] = ['未取得']
        signal = {'scope': 'aio', 'path': self.path, 'question_id': 'Q204', 'reason': '同一質問の２回の直接出典未確認',
                  'observations': [{'answer': '候補が見つからず'}, {'answer': '該当なし'}]}
        with patch('improve.analyze', return_value=self.analysis), patch('improve.aio_candidates', return_value=[signal]), \
             patch('improve.ai_json', side_effect=[self.proposal, self.review]) as model, patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end)
            self.assertEqual(self.status(), 'updated')
            self.assertEqual(json.loads(self.status_file.read_text())['baseline'], signal)
            self.assertIn('Q204', model.call_args_list[0].args[1])
            publish.assert_called_once()

    def test_weekly_run_skips_aio_candidates_for_pages_not_yet_registered(self):
        """週次の自動改善は、管理画面と同じく検索登録の前のページの AIO 候補を選ばない。"""
        self.analysis['opportunities'] = []
        observations = [{'answer': '候補が見つからず'}, {'answer': '該当なし'}]
        unregistered = {'scope': 'aio', 'path': '/services/training/', 'question_id': 'Q271',
                        'reason': '同じ依頼先探索で公式URLが2回連続未掲載', 'observations': observations}
        registered = {'scope': 'aio', 'path': self.path, 'question_id': 'Q267',
                      'reason': '同じ依頼先探索で公式URLが2回連続未掲載', 'observations': observations}
        registered['observations'] = [{'answer': '候補なし', 'observed_on': (self.end - timedelta(days=7)).isoformat()}, {'answer': '該当なし', 'observed_on': self.end.isoformat()}]
        visibility = {'index': {'ready_since': {self.origin + self.path: f'{self.end - timedelta(days=14)}T09:00:00+09:00'}}}
        with patch('improve.analyze', return_value=self.analysis), \
             patch('improve.aio_candidates', return_value=[unregistered, registered]), \
             patch('improve.search_visibility_summary', return_value=visibility) as visible, patch('improve.ai_json') as model:
            improve.run(self.origin, self.end, prepare_only=True)
        record = json.loads(self.status_file.read_text())
        self.assertEqual((record['status'], [row['recommendation_id'] for row in record['candidates']]), ('pending', ['aio-Q267']))
        self.assertEqual(visible.call_args.args[:2], (self.history, self.origin))
        model.assert_not_called()

    def test_no_executable_improvement_explains_observed_wait(self):
        self.analysis['opportunities'] = []
        self.analysis['scopes']['overall']['missing'] = ['2026-12-19']
        with patch('improve.analyze', return_value=self.analysis):
            improve.run(self.origin, self.end)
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

    def test_registration_wait_is_an_intentional_skip(self):
        self.analysis['opportunities'] = []
        signal = {'scope': 'aio', 'path': self.path, 'question_id': 'Q267', 'reason': '同一質問の未掲載',
                  'registered_since': (self.end - timedelta(days=1)).isoformat(), 'observations': [{'answer': '候補なし'}]}
        generator = unittest.mock.Mock()
        daily = {'analysis': self.analysis, 'signals': [signal], 'settings': {'subscription_only': True}, 'generator': generator}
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
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', side_effect=model), patch('improve.publish_data') as publish:
            with self.assertRaisesRegex(ValueError, '事業方針'):
                improve.run(self.origin, self.end)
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
        with patch('improve.analyze', return_value=self.analysis), \
             patch('improve.ai_json', side_effect=capture_prompt), \
             patch('improve.publish_data'):
            improve.run(self.origin, self.end)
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
        with patch('improve.analyze', return_value=self.analysis), \
             patch('improve.ai_json', side_effect=[leaked_proposal, self.review]), \
             patch('improve.publish_data') as publish:
            with self.assertRaises(ValueError):
                improve.run(self.origin, self.end)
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
        with patch('improve.analyze', return_value=self.analysis), \
             patch('improve.ai_json', side_effect=[proposal, self.review]), \
             patch('improve.publish_data'):
            improve.run(self.origin, self.end)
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
        with patch('improve.analyze', return_value=self.analysis), \
             patch('improve.ai_json', side_effect=[leaked_proposal, self.review]), \
             patch('improve.publish_data') as publish:
            with self.assertRaises(ValueError):
                improve.run(self.origin, self.end)
            publish.assert_not_called()

    def test_consultation_content_string_blocked_in_output(self):
        """T7: 相談内容を模した固有文字列が公開テキストに混入した場合に拒否する。"""
        self.enabled()
        consultation_term = 'consulting_case_xyz'
        self.analysis['traffic'] = [{'path': self.path, 'queries': [
            {'query': consultation_term, 'clicks': 3, 'impressions': 50}], 'sources': []}]
        leaked_proposal = {**self.proposal, 'description': f'{consultation_term}の事例をもとに支援します。'}
        with patch('improve.analyze', return_value=self.analysis), \
             patch('improve.ai_json', side_effect=[leaked_proposal, self.review]), \
             patch('improve.publish_data') as publish:
            with self.assertRaises(ValueError):
                improve.run(self.origin, self.end)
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
        with patch('improve.analyze', return_value=self.analysis), \
             patch('improve.ai_json', side_effect=[self.proposal, self.review]), \
             patch('improve.publish_data', side_effect=capture_publish):
            improve.run(self.origin, self.end)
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
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', side_effect=capture), \
             patch('improve.publish_data'):
            improve.run(self.origin, self.end)
        self.assertEqual(self.status(), 'updated')
        self.assertEqual([name for name, _ in prompts], ['draft', 'review'])
        for name, prompt in prompts:
            for fake in self.fake_strings():
                with self.subTest(prompt=name, fake=fake):
                    self.assertNotIn(fake, prompt)
        context = json.loads(prompts[0][1].split('\n', 1)[1])
        self.assertEqual(set(context), {'scope', 'page_path', 'change', 'instruction', 'page_title', 'page_description',
                                        'page_content', 'business', 'previous_changes', 'feedback_rules', 'elegant_review', 'owner_interview', 'search_practices', 'site_pages'})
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
        with patch('improve.analyze', return_value=self.analysis), patch('improve.aio_candidates', return_value=[signal]), \
             patch('improve.ai_json', side_effect=[self.proposal, self.review]) as model, patch('improve.publish_data'):
            improve.run(self.origin, self.end)
        context = json.loads(model.call_args_list[0].args[1].split('\n', 1)[1])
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
                with patch('improve.analyze', return_value=self.analysis), \
                     patch('improve.ai_json', side_effect=[{**self.proposal, **change}, self.review]) as model, \
                     patch('improve.publish_data') as publish:
                    with self.assertRaisesRegex(ValueError, message):
                        improve.run(self.origin, self.end)
                publish.assert_not_called()
                self.assertEqual(model.call_count, 1)
                self.assertEqual(self.status(), 'failed')
                self.assertEqual(self.overrides.read_text(), '{}')
        # 全角で書いた計測値も数値として見つけ、本人の確認なしには公開しない。
        self.status_file.unlink()
        with patch('improve.analyze', return_value=self.analysis), patch('improve.publish_data') as publish, \
             patch('improve.ai_json', side_effect=[{**self.proposal, 'description': description + '４２７１件の相談を受けました。'}]):
            improve.run(self.origin, self.end)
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
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', side_effect=[proposal, self.review]), \
             patch('improve.publish_data', side_effect=lambda path, old, new, run_dir: published.update(new)):
            improve.run(self.origin, self.end)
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
            return self.review if folder.name == 'review' else self.proposal

        def publish(path, old, new, run_dir):
            published.update(new)
            self.overrides.write_text(json.dumps(published, ensure_ascii=False))
        # 1回目に1件、翌日に直近更新を除いた次の1件を公開し、両方の公開文を集める。
        for end in (self.end, self.end + timedelta(days=1)):
            with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', side_effect=answer), \
                 patch('improve.publish_data', side_effect=publish):
                improve.run(self.origin, end)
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

    # T15: 管理画面の推奨（insights.build）と週次の自動改善（improve.run）を同じ候補・同じ施策IDでつなぐ。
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
        """管理画面の推奨を作る。AIOの観測は週次の改善と同じ候補を返す。"""
        with patch('aio_observations.buyer_candidates', return_value=self.signals) as observed:
            result = insights.build(self.origin, end or self.end, self.analysis, configured=['GA4', 'Search Console'],
                                    private=self.private, history=self.history, root=self.root)
        observed.assert_called_once_with(self.history, insights.week_end(end or self.end), self.origin)
        return result['recommendations']

    def improve_week(self, end=None):
        with patch('improve.analyze', return_value=self.analysis), patch('improve.aio_candidates', return_value=self.signals), \
             patch('improve.ai_json', side_effect=[self.proposal, self.review]) as model, patch('improve.publish_data'):
            improve.run(self.origin, end or self.end)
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
        self.improve_week()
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
        self.improve_week(following)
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
            self.improve_week()
        points = {row['id']: row['priority'] for row in rows}
        self.assertEqual((points['aio-Q204'], points[ctr]), (95, 5))
        self.assertEqual(first['id'], ctr)
        record = json.loads(self.status_file.read_text())
        self.assertEqual((record['status'], record['recommendation_id'], record['path']), ('updated', ctr, first['path']))

    def test_pending_candidates_are_light_executable_rows_in_dashboard_order(self):
        """T15: 設定確認待ちの記録は、更新可能な候補だけを管理画面と同じ順・同じIDで軽く残す。"""
        self.shared_fixture()
        executable = [row for row in self.dashboard() if row.get('executable')]
        with patch('improve.analyze', return_value=self.analysis), patch('improve.aio_candidates', return_value=self.signals), \
             patch('improve.ai_json') as model:
            improve.run(self.origin, self.end)
        model.assert_not_called()
        record = json.loads(self.status_file.read_text())
        self.assertEqual(record['status'], 'pending')
        self.assertEqual(record['candidates'], [
            {'recommendation_id': row['id'], 'scope': row['scope'], 'path': row['path'],
             'question_id': 'Q204' if row['scope'] == 'aio' else None, 'change': row['change']} for row in executable])
        self.assertNotIn('views', json.dumps(record['candidates']))

    def test_effect_measurement_keeps_the_same_recommendation_id(self):
        """T15: 提案・判断・変更・効果測定を同じ施策IDで追える。"""
        self.enabled()
        self.shared_fixture()
        self.analysis['opportunities'] = [self.candidate]
        self.signals = []
        self.improve_week()
        record = json.loads(self.status_file.read_text())
        later = self.end + timedelta(days=28)
        later_analysis = {'opportunities': [], 'scopes': {
            'ga4': {'missing': ['未取得'], 'previous_missing': [], 'current': {'link_rates': {}}},
            'overall': {'missing': [], 'previous_missing': [], 'current': {self.path: (200, 1)}, 'previous': {self.path: (180, 10)}}}}
        with patch('improve.analyze', return_value=later_analysis), patch('improve.aio_candidates', return_value=[]):
            improve.run(self.origin, later)
        effect = json.loads((self.history / 'effects' / self.end.isoformat() / f'{later}.json').read_text())
        self.assertEqual(effect['recommendation_id'], record['recommendation_id'])
        self.analysis = later_analysis
        rows = self.dashboard(later)
        self.assertFalse(any(row['id'] == f'revisit-{self.end}' for row in rows))
        publication = self.history / 'search-cycle' / 'publication' / f'{self.end}.json'
        publication.parent.mkdir(parents=True, exist_ok=True)
        publication.write_text(json.dumps({'origin': self.origin, 'path': record['path'], 'verified_at': f'{self.end}T10:00:00+09:00'}))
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
        self.improve_week()
        status = json.loads(self.status_file.read_text())
        later = self.end + timedelta(days=21)
        observation = {'provider': 'codex', 'question': '業務にAIを入れる相談先', 'question_id': 'Q204', 'target_cited': True,
                       'official_urls': [f'{self.origin}{self.AIO_PATH}'], 'answer': '偽の回答本文'}
        later_analysis = {'opportunities': [], 'scopes': {'ga4': {'missing': ['未取得'], 'previous_missing': [], 'current': {}}}}
        with patch('improve.analyze', return_value=later_analysis), patch('improve.aio_candidates', return_value=[]), \
             patch('improve.current_evidence', return_value=observation):
            improve.run(self.origin, later)
        self.analysis = later_analysis
        self.signals = []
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
        self.assertEqual(record['effect']['observation'], {'target_cited': True, 'provider': 'codex'})
        for answer in ('偽の回答本文', '回答0', '回答1'):
            self.assertNotIn(answer, json.dumps(saved['improvements'], ensure_ascii=False))

    def test_recommendation_id_recorded_in_status(self):
        """T15: 改善の状態に施策IDが記録されることを確認する。"""
        self.enabled()
        with patch('improve.analyze', return_value=self.analysis), \
             patch('improve.ai_json', side_effect=[self.proposal, self.review]), \
             patch('improve.publish_data'):
            improve.run(self.origin, self.end)
        result = json.loads(self.status_file.read_text())
        self.assertEqual(result['status'], 'updated')
        self.assertIn('recommendation_id', result)
        self.assertTrue(result['recommendation_id'].startswith('ctr-'))

    def test_recommendation_id_in_skip_and_effect(self):
        """T15: 見送りと効果測定にも施策IDが記録されることを確認する。"""
        self.enabled()
        # 今の説明文と同じ提案は、更新せずに見送る。
        self.overrides.write_text(json.dumps({self.path: {'description': self.proposal['description']}}))
        with patch('improve.analyze', return_value=self.analysis), \
             patch('improve.ai_json', side_effect=[self.proposal, self.agreed]), \
             patch('improve.publish_data'):
            improve.run(self.origin, self.end)
        result = json.loads(self.status_file.read_text())
        self.assertEqual(result['status'], 'skipped')
        self.assertIn('recommendation_id', result)
        self.assertEqual(result['recommendation_id'], insights.recommendation_id(self.candidate))
        # 効果測定にも recommendation_id を含む
        self.status_file.unlink()
        self.overrides.write_text('{}')
        with patch('improve.analyze', return_value=self.analysis), \
             patch('improve.ai_json', side_effect=[self.proposal, self.review]), \
             patch('improve.publish_data'):
            improve.run(self.origin, self.end)
        self.assertEqual(json.loads(self.status_file.read_text())['status'], 'updated')
        # 28日後に効果測定を実行する
        later = self.end + timedelta(days=28)
        later_analysis = copy.deepcopy(self.analysis)
        later_analysis['opportunities'] = []
        later_analysis['scopes'] = {'overall': {'missing': [], 'previous_missing': [],
            'current': {self.path: (200, 15)}, 'previous': {self.path: (180, 10)}}}
        with patch('improve.analyze', return_value=later_analysis):
            improve.run(self.origin, later)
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

    def test_weekly_copy_is_reviewed_by_the_other_ai(self):
        with TemporaryDirectory() as tmp, patch('search_cycle.settings', return_value={}), patch('search_cycle.daily_ai_json', return_value={}) as ai:
            folder = Path(tmp)
            with self.assertRaises(ValueError):
                improve.ai_json(folder / 'review', '評価', {})
            ai.assert_not_called()
            (folder / 'draft').mkdir()
            (folder / 'draft/provider.json').write_text('{"provider":"codex"}')
            improve.ai_json(folder / 'review', '評価', {})
            self.assertEqual(ai.call_args.kwargs['provider'], 'claude')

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
