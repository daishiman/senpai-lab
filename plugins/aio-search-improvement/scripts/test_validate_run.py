"""架空データは検査専用。実際の検索結果・効果には使用しない。"""
import copy
import json
import unittest
from pathlib import Path

from validate_run import CATALOG, validate

ORIGIN = 'https://example.invalid'
NOW = '2026-12-19T15:00:00+09:00'


def fixture():
    condition = dict(service='Google', language='ja', region='JP', device='desktop',
                     session='signed_out', mode='search', model='unknown', depth=None)
    sources = [
        dict(id='capture', kind='search_capture', locator='test-only-capture', checked_at=NOW, summary='検査専用データ'),
        dict(id='capture_absent', kind='search_capture', locator='test-only-capture-absent', checked_at=NOW, summary='検査専用データ'),
        dict(id='report', kind='provider_report', locator='test-only-report', checked_at=NOW, summary='検査専用データ'),
    ]
    sample = dict(id='shown', query_id='query1', surface='google_ai_overview', phase='before', observed_at=NOW,
                  conditions=condition, status='observed', feature_present=True, coverage='complete',
                  target_links=[ORIGIN + '/article/'], target_rank=None, mentioned=True, evidence_id='capture', note='')
    absent = dict(sample, id='absent', feature_present=False, target_links=None, mentioned=None, evidence_id='capture_absent')
    missing = dict(sample, id='missing', status='not_observed', feature_present=None, coverage=None, target_links=None, mentioned=None,
                   evidence_id=None, note='検査専用の未観測')
    metrics = [dict(id='metrics', provider='google_search_console', scope='generativeAi', property='sc-domain:example.invalid',
                    period_start='2026-12-01', period_end='2026-12-15', time_zone='America/Los_Angeles',
                    dimensions=dict(type='web', group={}, filters={}), aggregation='byProperty', data_state='final',
                    status='observed', values=dict(clicks=1, impressions=10, ctr=0.1), evidence_id='report', note='')]
    return dict(version=1, run_state='pending', target_origin=ORIGIN, objective='検査専用データ', sources=sources,
                queries=[dict(id='query1', query='テスト', brand='non_branded', intent='情報収集', target_url=ORIGIN+'/article/')],
                observations=[sample, absent, missing], metrics=metrics,
                findings=[dict(id='finding', kind='research_hypothesis', statement='仮説', evidence_ids=['geo-kdd-2024'])],
                actions=[dict(id='action', target_url=ORIGIN+'/article/', finding_ids=['finding'], change='検査専用変更',
                              verification='検査専用条件', status='planned', result='未実行', evidence_ids=[])],
                knowledge=[], pending=['未観測あり'])


class ValidateRunTest(unittest.TestCase):
    def setUp(self):
        self.catalog = json.loads(CATALOG.read_text(encoding='utf-8'))
        self.run = fixture()

    def test_distinct_denominators_and_missing(self):
        result = validate(self.run, self.catalog)[0]
        self.assertEqual(result['observed'], 2)
        self.assertEqual(result['not_observed'], 1)
        self.assertEqual(result['answer_count'], 1)
        self.assertEqual(result['feature_presence_rate'], 0.5)
        self.assertEqual(result['linked_answer_rate'], 1.0)

    def test_conditions_and_surface_not_merged(self):
        row = copy.deepcopy(self.run['observations'][0])
        row.update(id='other', surface='chatgpt_search', phase='after')
        row['conditions']['service'] = 'ChatGPT'
        self.run['observations'].append(row)
        self.assertEqual(len(validate(self.run, self.catalog)), 2)

    def test_rank_in_ai_result_rejected(self):
        self.run['observations'][0]['target_rank'] = 1
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)

    def test_missing_value_cannot_be_zero(self):
        self.run['observations'][2]['target_links'] = []
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)

    def test_target_url_must_match_origin(self):
        self.run['observations'][0]['target_links'] = ['https://elsewhere.invalid/']
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)

    def test_generative_ai_query_or_position_rejected(self):
        self.run['metrics'][0]['dimensions']['group']['query'] = 'テスト'
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)
        self.run['metrics'][0]['dimensions']['group'].clear()
        self.run['metrics'][0]['values']['position'] = 1
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)

    def test_empty_response_cannot_be_zero(self):
        self.run['metrics'][0]['status'] = 'empty_response'
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)

    def test_ctr_uses_impressions(self):
        self.run['metrics'][0]['values']['ctr'] = 0.5
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)

    def test_research_not_official_requirement(self):
        self.run['findings'][0]['kind'] = 'official_requirement'
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)

    def test_unobserved_cannot_verify_action(self):
        self.run['actions'][0].update(status='verified', evidence_ids=['missing'])
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)

    def test_unobserved_cannot_support_observation_finding(self):
        self.run['findings'][0].update(kind='observation', evidence_ids=['missing'])
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)

    def test_first_party_source_alone_cannot_verify_action(self):
        self.run['sources'].append(dict(id='owner', kind='first_party', locator='test-only', checked_at=NOW, summary='検査用'))
        self.run['actions'][0].update(status='verified', evidence_ids=['owner'])
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)

    def test_capture_duplicate_even_when_id_changes(self):
        duplicate = dict(self.run['observations'][0], id='duplicate')
        self.run['observations'].append(duplicate)
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)
        self.run['sources'].append(dict(self.run['sources'][0], id='alias_capture'))
        duplicate.update(evidence_id='alias_capture', phase='after')
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)

    def test_partial_answers_do_not_affect_complete_answer_rate(self):
        for key, links in [('partial_empty', []), ('partial_linked', [ORIGIN + '/article/'])]:
            self.run['sources'].append(dict(id=key+'-source', kind='search_capture', locator=key, checked_at=NOW, summary='検査用'))
            self.run['observations'].append(dict(self.run['observations'][0], id=key, coverage='partial',
                                                target_links=links, mentioned=None, evidence_id=key+'-source', note='一部のみ確認'))
        result = validate(self.run, self.catalog)[0]
        self.assertEqual(result['answer_count'], 3)
        self.assertEqual(result['complete_answer_count'], 1)
        self.assertEqual(result['partial_answer_count'], 2)
        self.assertEqual(result['linked_answer_rate'], 1.0)
        self.assertEqual(result['partial_linked_answers'], 1)

    def test_partial_only_has_no_answer_rate(self):
        self.run['observations'] = [dict(self.run['observations'][0], coverage='partial', target_links=[], mentioned=None, note='一部のみ確認')]
        self.assertIsNone(validate(self.run, self.catalog)[0]['linked_answer_rate'])

    def test_incomplete_cannot_claim_completion(self):
        self.run.update(findings=[], actions=[], knowledge=[], pending=[], run_state='complete')
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)
        self.run['run_state'] = 'pending'
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)

    def test_complete_with_full_records(self):
        self.run['observations'] = self.run['observations'][:2]
        self.run['actions'][0].update(status='verified', evidence_ids=['shown'])
        self.run['knowledge'] = [dict(id='lesson', action_id='action', lesson='検査用知見', conditions='検査条件', confidence='observed', evidence_ids=['shown'])]
        self.run.update(run_state='complete', pending=[])
        validate(self.run, self.catalog)

    def test_discover_position_rejected(self):
        self.run['metrics'][0].update(scope='overall')
        self.run['metrics'][0]['dimensions']['type'] = 'discover'
        self.run['metrics'][0]['values']['position'] = 1
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)

    def test_bing_share_has_grounding_query(self):
        self.run['metrics'][0].update(provider='bing_webmaster_tools', scope='ai_performance', dimensions={},
                                      values={'citation_share': 0.1})
        with self.assertRaises(ValueError):
            validate(self.run, self.catalog)
        self.run['metrics'][0]['dimensions']['grounding_query'] = 'テスト'
        validate(self.run, self.catalog)


if __name__ == '__main__':
    unittest.main()
