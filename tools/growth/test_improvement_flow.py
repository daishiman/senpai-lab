import json
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import improve
import knowledge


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
        self.proposal = {'decision': 'apply', 'reason': '実績に基づく改善', 'title': '明石の中小企業向けAIによる業務の仕組み化',
                         'description': '仕事の流れを聞き取り、課題に合わせてAIを使った業務の仕組みを整備する支援です。', 'quote': self.quote, 'cta': ''}
        self.review = {'passed': True, 'reason': '根拠あり', 'checks': {key: True for key in improve.CHECKS}}
        self.status_file = self.history / 'improvements' / self.end.isoformat() / 'status.json'
        self.origin = 'https://senpai-lab.com'
        for name, value in {'ROOT': self.root, 'HISTORY': self.history, 'PRIVATE': self.private, 'OVERRIDES': self.overrides}.items():
            patcher = patch.object(improve, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def enabled(self):
        (self.private / 'weekly-readings.json').write_text('{"ai_enabled": true, "auto_reload_off_confirmed": true}')

    def status(self):
        return json.loads(self.status_file.read_text())['status']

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
            self.assertEqual(publish.call_args.args[2][self.path]['title'], self.proposal['title'])
            improve.run(self.origin, self.end + timedelta(days=7))
            self.assertEqual(ai.call_count, 2)
            self.assertEqual(publish.call_count, 1)
            self.analysis['opportunities'] = []
            improve.run(self.origin, self.end + timedelta(days=28))
            effect = self.history / 'effects' / self.end.isoformat() / (self.end + timedelta(days=28)).isoformat()
            self.assertEqual(json.loads(effect.with_suffix('.json').read_text())['observed_rate'], 0.05)

    def test_model_skip_and_publish_failure_are_recorded(self):
        self.enabled()
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', return_value={'decision': 'skip', 'reason': '根拠不足'}), patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end)
            self.assertEqual(self.status(), 'skipped')
            publish.assert_not_called()
        self.status_file.unlink()
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', side_effect=[self.proposal, self.review]), patch('improve.publish_data', side_effect=ValueError('検証失敗')):
            with self.assertRaises(ValueError):
                improve.run(self.origin, self.end)
            self.assertEqual(self.status(), 'failed')
            self.assertEqual(self.overrides.read_text(), '{}')

    def test_ga_cta_only_changes_cta_and_ignores_same_value(self):
        self.enabled()
        self.analysis['opportunities'] = [{**self.candidate, 'scope': 'ga4', 'path': '/'}]
        proposal = {**self.proposal, 'title': '', 'description': '', 'cta': '仕事のことを相談する'}
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', return_value=proposal), patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end)
            self.assertEqual(self.status(), 'skipped')
            publish.assert_not_called()
        self.status_file.unlink()
        proposal['cta'] = '業務改善について相談する'
        with patch('improve.analyze', return_value=self.analysis), patch('improve.ai_json', side_effect=[proposal, self.review]), patch('improve.publish_data') as publish:
            improve.run(self.origin, self.end)
            self.assertEqual(publish.call_args.args[2], {'/': {'cta': proposal['cta']}})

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


if __name__ == '__main__':
    unittest.main()
