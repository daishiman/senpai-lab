#!/usr/bin/env python3
# /// script
# name: test_validate_run
# purpose: validate_run.py の検査・集計・再観測の照合・一次情報の URL・証跡の写し・終了コードと記録のハッシュと、run.schema.json との判定の一致を架空データで確かめる
# inputs:
#   - file: references/evidence.json、templates/run.json、skills/run-improve-aio/schemas/run.schema.json（このファイルの位置から解決する）
# outputs:
#   - stdout: unittest の結果
#   - exit: 0 は全件合格、1 は失敗あり
# requires-python: ">=3.10"
# dependencies: [jsonschema（任意。無ければスキーマとの一致のテストだけ飛ばす）]
# contexts: [C, E]
# network: false
# write-scope: 一時ディレクトリだけ（テストの終わりに消える）
# ///
"""架空データは検査専用。実際の検索結果・効果には使用しない。"""
import contextlib
import copy
import hashlib
import io
import os
import json
import tempfile
import unittest
from pathlib import Path

from validate_run import CATALOG, check, completion_gaps, main, validate

try:
    import jsonschema
except ImportError:  # 任意の依存。無ければスキーマとの一致のテストだけ飛ばす
    jsonschema = None

PLUGIN = Path(__file__).resolve().parents[1]
TEMPLATE = PLUGIN / 'templates/run.json'
SCHEMA = PLUGIN / 'skills/run-improve-aio/schemas/run.schema.json'
ORIGIN = 'https://example.invalid'
OWNER_URL = 'https://owner.example.invalid/profile'
NOW = '2026-12-19T15:00:00+09:00'
LATER = '2027-01-09T15:00:00+09:00'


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


def save_snapshots(run):
    """すべての資料に証跡の写しのパス（evidence/<ID>.html）を書く。ファイルは作らない。"""
    for row in run['sources']:
        row['snapshot'] = f"evidence/{row['id']}.html"
    return run


def complete_fixture():
    run = fixture()
    run['observations'] = run['observations'][:2]
    run['actions'][0].update(status='verified', evidence_ids=['shown'])
    # 観測は before の1回だけなので、確度は hypothesis（observed には独立した複数回の観測が要る。AIO-012）
    run['knowledge'] = [dict(id='lesson', action_id='action', lesson='検査用知見', conditions='検査条件',
                             confidence='hypothesis', evidence_ids=['shown'])]
    run.update(run_state='complete', pending=[])
    return save_snapshots(run)


def add_followup(run, key='followup', **conditions):
    """基準の観測 shown を写した再観測を足す。証跡は別の取得として登録する。"""
    run['sources'].append(dict(id=key + '-capture', kind='search_capture', locator=key + '-locator', checked_at=LATER,
                               summary='検査専用の再観測'))
    row = copy.deepcopy(run['observations'][0])
    row.update(id=key, phase='followup', observed_at=LATER, evidence_id=key + '-capture')
    row['conditions'].update(conditions)
    run['observations'].append(row)
    return row


class ValidateRunTest(unittest.TestCase):
    def setUp(self):
        self.catalog = json.loads(CATALOG.read_text(encoding='utf-8'))
        self.run = fixture()

    def assert_rejected(self, run=None):
        with self.assertRaises(ValueError):
            validate(self.run if run is None else run, self.catalog)

    def test_bing_search_performance_is_separate_from_ai_citations(self):
        row = self.run['metrics'][0]
        row.update(provider='bing_webmaster_tools', scope='search_performance', dimensions={'source':'all_verticals'}, values={'clicks':2,'impressions':20,'ctr':0.1})
        validate(self.run, self.catalog)
        row['values']['total_citations'] = 20
        self.assert_rejected()
        row['values'] = {'clicks':2,'impressions':20,'ctr':0.2}
        self.assert_rejected()
        row['values']['ctr'] = 0.1
        row['dimensions'] = {}
        self.assert_rejected()

    def test_business_hub_accepts_observed_counts_only(self):
        row = self.run['metrics'][0]
        row.update(provider='openai_business_hub', scope='business_insights', values={'mentions': 12, 'website_clicks': 3})
        validate(self.run, self.catalog)
        row['values']['recommendations'] = 7
        self.assert_rejected()
        row['values'] = {'mentions': -1}
        self.assert_rejected()
        row['status'] = 'unavailable'
        row['values'] = None
        row['note'] = '本人確認・接続待ち'
        validate(self.run, self.catalog)

    def test_version_two_requires_quality_and_change_classification(self):
        self.run['version'] = 2
        self.assert_rejected()
        self.run['queries'][0]['question_kind'] = 'comparison'
        for row in self.run['observations']:
            row.update(cited=None, candidate=None, recommended=None, accuracy=None, comparison_review=None, sentiment=None)
        self.assert_rejected()
        self.run['actions'][0]['change_kind'] = 'technical'
        validate(self.run, self.catalog)
        self.assertTrue(any('回答の質' in gap for gap in completion_gaps(self.run)))

    def test_new_first_party_copy_requires_owner_confirmation(self):
        action = self.run['actions'][0]
        action.update(change_kind='new_first_party_copy', status='implemented')
        self.assert_rejected()
        self.run['sources'].append(dict(id='confirmation', kind='owner_confirmation', locator='本人回答の非公開記録', checked_at=NOW, summary='本人の公開許可', snapshot='evidence/confirmation.json'))
        action.update(owner_confirmation_id='confirmation', evidence_ids=['confirmation'], public_scope='対象のサービスページでの説明')
        validate(self.run, self.catalog)
        action['public_scope'] = ''
        self.assert_rejected()
        action['status'] = 'blocked'
        validate(self.run, self.catalog)

    def test_quality_flags_are_separate_and_unknown_is_not_false(self):
        row = self.run['observations'][0]
        row.update(cited=True, candidate=True, recommended=None, accuracy='unreviewed', comparison_review='unreviewed', sentiment='neutral')
        result = validate(self.run, self.catalog)[0]['quality']
        self.assertEqual(result['candidate']['positive'], 1)
        self.assertEqual(result['recommended']['unknown'], 1)
        self.assertIsNone(result['recommended']['rate'])
        row['mentioned'] = False
        self.assert_rejected()
        row.update(mentioned=True, candidate=False, recommended=True)
        self.assert_rejected()
        row.update(candidate=True, recommended=True, accuracy='correct')
        self.assert_rejected()
        row['note'] = '本人公開情報と説明を照合した検査用記録'
        validate(self.run, self.catalog)
        row.update(mentioned=True, coverage='partial', recommended=False, note='部分観測')
        self.assert_rejected()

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
        self.assert_rejected()

    def test_missing_value_cannot_be_zero(self):
        self.run['observations'][2]['target_links'] = []
        self.assert_rejected()

    def test_target_url_must_match_origin(self):
        self.run['observations'][0]['target_links'] = ['https://elsewhere.invalid/']
        self.assert_rejected()

    def test_target_origin_without_path(self):
        self.run['target_origin'] = ORIGIN + '/'
        self.assert_rejected()
        self.run['target_origin'] = 'http://example.invalid'
        self.assert_rejected()

    def test_generative_ai_query_or_position_rejected(self):
        self.run['metrics'][0]['dimensions']['group']['query'] = 'テスト'
        self.assert_rejected()
        self.run['metrics'][0]['dimensions']['group'].clear()
        self.run['metrics'][0]['values']['position'] = 1
        self.assert_rejected()

    def test_generative_ai_before_launch_rejected(self):
        self.run['metrics'][0]['period_start'] = '2026-05-17'
        self.assert_rejected()

    def test_empty_response_cannot_be_zero(self):
        self.run['metrics'][0]['status'] = 'empty_response'
        self.assert_rejected()

    def test_unavailable_metric_keeps_null(self):
        self.run['metrics'][0].update(status='unavailable', values=None, evidence_id=None, note='権限がなく取得できない')
        validate(self.run, self.catalog)
        self.assertIn('公式集計の未取得あり', completion_gaps(self.run))

    def test_ctr_uses_impressions(self):
        self.run['metrics'][0]['values']['ctr'] = 0.5
        self.assert_rejected()

    def test_zero_impressions_has_no_ctr(self):
        self.run['metrics'][0]['values'] = dict(clicks=0, impressions=0, ctr=None)
        validate(self.run, self.catalog)
        self.run['metrics'][0]['values']['ctr'] = 0
        self.assert_rejected()

    def test_overall_web_position_allowed(self):
        metric = self.run['metrics'][0]
        metric.update(scope='overall')
        metric['dimensions']['group']['query'] = {}
        metric['values']['position'] = 3.5
        validate(self.run, self.catalog)
        metric['values']['position'] = 0
        self.assert_rejected()

    def test_research_not_official_requirement(self):
        self.run['findings'][0]['kind'] = 'official_requirement'
        self.assert_rejected()

    def test_first_party_fact_needs_first_party_source(self):
        self.run['findings'][0].update(kind='first_party_fact', evidence_ids=['capture'])
        self.assert_rejected()
        self.run['sources'].append(dict(id='owner', kind='first_party', locator=OWNER_URL, checked_at=NOW, summary='検査用'))
        self.run['findings'][0]['evidence_ids'] = ['owner']
        validate(self.run, self.catalog)

    def test_first_party_locator_must_be_public_https_url(self):
        owner = dict(id='owner', kind='first_party', locator=OWNER_URL, checked_at=NOW, summary='検査用')
        self.run['sources'].append(owner)
        validate(self.run, self.catalog)
        for locator in ('承認済みの社内資料', 'http://owner.example.invalid/', 'https://user:secret@owner.example.invalid/', 'file:///private/owner.pdf'):
            with self.subTest(locator=locator):
                owner['locator'] = locator
                with self.assertRaises(ValueError) as caught:
                    validate(self.run, self.catalog)
                self.assertIn('一次情報は本人の公開発信', str(caught.exception))

    def test_answer_page_must_be_search_capture(self):
        """URL で AI の回答か検索結果と分かる資料は、findings が空でも search_capture 以外を拒む。"""
        self.run.update(findings=[], actions=[], knowledge=[])
        for locator in ('https://chatgpt.com/share/abc', 'https://www.perplexity.ai/search/x', 'https://gemini.google.com/share/x',
                        'https://claude.ai/share/x', 'https://x.com/i/grok/share/x', 'https://www.google.co.jp/search?q=x',
                        'https://www.bing.com/search?q=x', 'https://www.bing.com/chat', 'https://www.bing.com/copilotsearch?q=x',
                        'https://www.meta.ai/prompt/x', 'https://chatgpt.com./c/x', 'https://search.yahoo.co.jp/search?p=x',
                        'https://g.co/gemini/share/x', 'https://www.google.com/search/',
                        'https://perplexity.ai/search/x', 'https://www.perplexity.ai/page/x',
                        'https://www.perplexity.ai/discover/top/x', 'https://www.perplexity.ai/spaces/x'):
            for kind in ('first_party', 'other', 'technical_check'):
                with self.subTest(locator=locator, kind=kind):
                    run = copy.deepcopy(self.run)
                    run['sources'].append(dict(id='answer', kind=kind, locator=locator, checked_at=NOW, summary='検査用'))
                    with self.assertRaises(ValueError) as caught:
                        validate(run, self.catalog)
                    self.assertIn('search_capture にする', str(caught.exception))
            with self.subTest(locator=locator, kind='search_capture'):
                run = copy.deepcopy(self.run)
                run['sources'].append(dict(id='answer', kind='search_capture', locator=locator, checked_at=NOW, summary='検査用'))
                validate(run, self.catalog)

    def test_owner_pages_are_not_answer_pages(self):
        """本人の投稿や地図の掲載は、同じ会社のホストでも AI の回答として拒まない。"""
        for locator in (OWNER_URL, 'https://x.com/owner/status/1', 'https://www.google.com/maps/place/x',
                        'https://www.youtube.com/@owner', 'https://www.bing.com/maps?q=x', 'https://x.com/i/grokking'):
            with self.subTest(locator=locator):
                run = copy.deepcopy(self.run)
                run['sources'].append(dict(id='owner', kind='first_party', locator=locator, checked_at=NOW, summary='検査用'))
                validate(run, self.catalog)

    def test_official_docs_are_not_answer_pages(self):
        """外部根拠カタログの全 URL と検索サービスの公式資料は、other として記録できる（サブドメインやパスの頭で誤って拒まない）。"""
        catalog_urls = [row['url'] for row in json.loads(CATALOG.read_text(encoding='utf-8'))['sources']]
        self.assertGreater(len(catalog_urls), 10)
        for locator in catalog_urls + ['https://search.google.com/search-console', 'https://www.bing.com/webmasters/about',
                                       'https://developers.google.com/search/docs', 'https://www.google.com/search/howsearchworks/',
                                       'https://blogs.bing.com/search/2026/6/x', 'https://docs.perplexity.ai/guides/bots',
                                       'https://support.google.com/websearch/answer/1',
                                       # Perplexity は回答と同じホストに公式のブログとヘルプがある
                                       'https://www.perplexity.ai/hub/blog/x', 'https://www.perplexity.ai/hub/helpcenter',
                                       'https://www.perplexity.ai/help-center/en/articles/1-x', 'https://perplexity.ai/hub/x',
                                       'https://www.perplexity.ai/searching-is-not-search']:
            with self.subTest(locator=locator):
                run = copy.deepcopy(self.run)
                run['sources'].append(dict(id='official', kind='other', locator=locator, checked_at=NOW, summary='検査用'))
                validate(run, self.catalog)

    def test_snapshot_path_stays_in_evidence_folder(self):
        source = self.run['sources'][0]
        for good in (None, 'evidence/capture.html', 'evidence/2026-12-19/capture.png'):
            with self.subTest(snapshot=good):
                source['snapshot'] = good
                validate(self.run, self.catalog)
        for bad in ('/private/capture.html', 'capture.html', 'other/capture.html', 'evidence/', 'evidence',
                    'evidence/../run.json', 'evidence/./capture.html', 'evidence//capture.html', 'evidence\\capture.html', 1):
            with self.subTest(snapshot=bad):
                source['snapshot'] = bad
                self.assert_rejected()

    def test_unsaved_snapshot_blocks_completion(self):
        self.assertIn('証跡の写しが無い資料あり（capture・capture_absent・report）', completion_gaps(self.run))
        save_snapshots(self.run)
        self.assertFalse([gap for gap in completion_gaps(self.run) if gap.startswith('証跡の写し')])
        run = complete_fixture()
        run['sources'][2]['snapshot'] = None
        with self.assertRaises(ValueError) as caught:
            validate(run, self.catalog)
        self.assertIn('証跡の写しが無い資料あり（report）', str(caught.exception))

    def test_hypothesis_and_unknown_finding_kind(self):
        self.run['findings'][0].update(kind='hypothesis', evidence_ids=['shown'])
        validate(self.run, self.catalog)
        self.run['findings'][0]['kind'] = 'success'
        self.assert_rejected()

    def test_unobserved_cannot_verify_action(self):
        self.run['actions'][0].update(status='verified', evidence_ids=['missing'])
        self.assert_rejected()

    def test_unobserved_cannot_support_observation_finding(self):
        self.run['findings'][0].update(kind='observation', evidence_ids=['missing'])
        self.assert_rejected()
        self.run['findings'][0]['evidence_ids'] = ['shown']
        validate(self.run, self.catalog)

    def test_first_party_source_alone_cannot_verify_action(self):
        self.run['sources'].append(dict(id='owner', kind='first_party', locator=OWNER_URL, checked_at=NOW, summary='検査用'))
        self.run['actions'][0].update(status='verified', evidence_ids=['owner'])
        self.assert_rejected()

    def test_observed_knowledge_needs_measurement(self):
        self.run['knowledge'] = [dict(id='lesson', action_id='action', lesson='検査用知見', conditions='検査条件',
                                      confidence='observed', evidence_ids=['geo-kdd-2024'])]
        self.assert_rejected()
        self.run['knowledge'][0]['confidence'] = 'hypothesis'
        validate(self.run, self.catalog)

    def test_capture_duplicate_even_when_id_changes(self):
        duplicate = dict(self.run['observations'][0], id='duplicate')
        self.run['observations'].append(duplicate)
        self.assert_rejected()
        self.run['sources'].append(dict(self.run['sources'][0], id='alias_capture'))
        duplicate.update(evidence_id='alias_capture', phase='after')
        self.assert_rejected()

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

    def test_partial_needs_note(self):
        self.run['observations'][0].update(coverage='partial', mentioned=None, note='')
        self.assert_rejected()

    def test_web_rank_within_depth(self):
        row = self.run['observations'][0]
        row.update(surface='google_web', mentioned=None, target_rank=3)
        row['conditions']['depth'] = 10
        self.run['observations'] = [row]
        result = validate(self.run, self.catalog)[0]
        self.assertNotIn('answer_count', result)
        row['target_rank'] = 11
        self.assert_rejected()
        row.update(target_rank=1, target_links=[])
        self.assert_rejected()

    def test_incomplete_cannot_claim_completion(self):
        self.run.update(findings=[], actions=[], knowledge=[], pending=[], run_state='complete')
        self.assert_rejected()
        self.run['run_state'] = 'pending'
        self.assert_rejected()

    def test_complete_with_full_records(self):
        validate(complete_fixture(), self.catalog)

    def test_discover_position_rejected(self):
        self.run['metrics'][0].update(scope='overall')
        self.run['metrics'][0]['dimensions']['type'] = 'discover'
        self.run['metrics'][0]['values']['position'] = 1
        self.assert_rejected()

    def test_bing_share_has_grounding_query(self):
        self.run['metrics'][0].update(provider='bing_webmaster_tools', scope='ai_performance', dimensions={},
                                      values={'citation_share': 0.1})
        self.assert_rejected()
        self.run['metrics'][0]['dimensions']['grounding_query'] = 'テスト'
        validate(self.run, self.catalog)

    def test_bing_citation_count(self):
        self.run['metrics'][0].update(provider='bing_webmaster_tools', scope='ai_performance', dimensions={},
                                      values={'total_citations': 4})
        validate(self.run, self.catalog)
        self.run['metrics'][0]['values']['total_citations'] = -1
        self.assert_rejected()
        self.run['metrics'][0]['values'] = {}
        self.assert_rejected()

    def test_catalog_must_be_well_formed(self):
        catalog = copy.deepcopy(self.catalog)
        catalog['sources'][0]['kind'] = 'blog'
        with self.assertRaises(ValueError):
            validate(self.run, catalog)


class ReobservationTest(unittest.TestCase):
    """再観測（phase が followup）は、基準の観測と検索語・検索サービス・場所・言語・デバイス・モードをそろえる。"""

    def setUp(self):
        self.catalog = json.loads(CATALOG.read_text(encoding='utf-8'))
        self.run = fixture()

    def gaps(self):
        validate(self.run, self.catalog)
        return [gap for gap in completion_gaps(self.run) if gap.startswith('followup')]

    def test_same_conditions_have_no_gap(self):
        add_followup(self.run)
        self.assertEqual(self.gaps(), [])

    def test_model_is_not_compared(self):
        add_followup(self.run, model='gemini-test')
        self.assertEqual(self.gaps(), [])

    def test_signed_in_baseline_is_not_compared_with_signed_out_followup(self):
        self.run['observations'][0]['conditions']['session'] = 'signed_in'
        self.run['observations'].pop(1)
        add_followup(self.run, session='signed_out')
        self.assertEqual(self.gaps(), ['followup: 再観測の条件が基準と違う（session）'])

    def test_new_search_engine_observation_must_be_signed_out(self):
        for session in ('signed_in', 'unknown', 'Signed out'):
            for observed_at in ('2026-12-25T00:00:00+09:00', LATER):
                with self.subTest(session=session, observed_at=observed_at):
                    self.run = fixture()
                    add_followup(self.run, session=session)['observed_at'] = observed_at
                    with self.assertRaisesRegex(ValueError, 'ログインしていない画面'):
                        validate(self.run, self.catalog)

    def test_chat_service_accepts_either_confirmed_session(self):
        for surface in ('chatgpt_search', 'other_ai'):
            for session, accepted in (('signed_in', True), ('signed_out', True), ('unknown', False)):
                with self.subTest(surface=surface, session=session):
                    self.run = fixture()
                    add_followup(self.run, session=session)['surface'] = surface
                    if accepted:
                        validate(self.run, self.catalog)
                    else:
                        with self.assertRaisesRegex(ValueError, '対話型AIの実測'):
                            validate(self.run, self.catalog)

    def test_past_signed_in_record_stays_readable(self):
        add_followup(self.run, session='signed_in')['observed_at'] = '2026-12-24T23:59:59+09:00'
        validate(self.run, self.catalog)

    def test_login_request_can_be_recorded_as_unavailable(self):
        row = add_followup(self.run, session='unknown')
        row.update(status='unavailable', feature_present=None, coverage=None, target_links=None, mentioned=None,
                   evidence_id=None, note='ログインを求められたため、検索しなかった')
        validate(self.run, self.catalog)

    def test_different_conditions_are_named(self):
        add_followup(self.run, language='en', device='mobile')
        self.assertEqual(self.gaps(), ['followup: 再観測の条件が基準と違う（language・device）'])

    def test_each_key_is_compared(self):
        for key in ('service', 'region', 'language', 'device', 'mode'):
            with self.subTest(key=key):
                self.run = fixture()
                add_followup(self.run, **{key: 'changed'})
                self.assertEqual(self.gaps(), [f'followup: 再観測の条件が基準と違う（{key}）'])

    def test_closest_baseline_is_used(self):
        other = copy.deepcopy(self.run['observations'][0])
        other.update(id='after-mobile', phase='after', evidence_id='capture-mobile')
        other['conditions']['device'] = 'mobile'
        self.run['sources'].append(dict(id='capture-mobile', kind='search_capture', locator='mobile', checked_at=NOW, summary='検査用'))
        self.run['observations'].append(other)
        add_followup(self.run, device='mobile')
        self.assertEqual(self.gaps(), [])

    def test_query_text_not_id_is_matched(self):
        self.run['queries'].append(dict(self.run['queries'][0], id='query2'))
        row = add_followup(self.run)
        row['query_id'] = 'query2'
        self.assertEqual(self.gaps(), [])
        self.run['queries'][1]['query'] = '別の検索語'
        self.assertEqual(self.gaps(), ['followup: 再観測の基準となる同じ検索語・検索機能の実測がない'])

    def test_other_surface_has_no_baseline(self):
        row = add_followup(self.run)
        row['surface'] = 'perplexity'
        self.assertEqual(self.gaps(), ['followup: 再観測の基準となる同じ検索語・検索機能の実測がない'])

    def test_unobserved_baseline_does_not_count(self):
        self.run['observations'] = [self.run['observations'][2]]
        followup = copy.deepcopy(fixture()['observations'][0])
        followup.update(id='followup', phase='followup')
        self.run['observations'].append(followup)
        self.assertEqual(self.gaps(), ['followup: 再観測の基準となる同じ検索語・検索機能の実測がない'])

    def test_complete_rejects_mismatch(self):
        self.run = complete_fixture()
        add_followup(self.run, region='US')
        with self.assertRaises(ValueError) as caught:
            validate(self.run, self.catalog)
        self.assertIn('再観測の条件が基準と違う（region）', str(caught.exception))

    def test_complete_accepts_match(self):
        self.run = complete_fixture()
        add_followup(self.run)
        validate(save_snapshots(self.run), self.catalog)


class CommandTest(unittest.TestCase):
    """check() と main() の終了コードと出力。"""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'run.json'

    def write(self, run):
        self.path.write_text(json.dumps(run, ensure_ascii=False), encoding='utf-8')
        return self.path

    def save_files(self, run):
        for row in run['sources']:
            path = self.path.parent / row['snapshot']
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('検査専用の写し', encoding='utf-8')

    def test_snapshot_file_must_exist_in_evidence_folder(self):
        run = complete_fixture()
        code, report = check(self.write(run))
        self.assertEqual(code, 1)
        self.assertIn('証跡の写しが作業場所の evidence/ にない: evidence/capture.html', report['error'])
        self.save_files(run)
        self.assertEqual(check(self.path)[0], 0)
        (self.path.parent / 'evidence/capture.html').unlink()
        (self.path.parent / 'evidence/capture.html').mkdir()
        self.assertEqual(check(self.path)[0], 1)

    def test_snapshot_symlink_outside_evidence_rejected(self):
        run = complete_fixture()
        self.save_files(run)
        outside = self.path.parent / 'outside.html'
        outside.write_text('作業場所の外', encoding='utf-8')
        link = self.path.parent / 'evidence/capture.html'
        link.unlink()
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            self.skipTest('シンボリックリンクを作れない')
        code, report = check(self.write(run))
        self.assertEqual(code, 1)
        self.assertIn('証跡の写しが作業場所の evidence/ にない', report['error'])

    def test_report_has_sha256_of_record(self):
        path = self.write(fixture())
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(check(path)[1]['run_json_sha256'], digest)
        code, report = check(TEMPLATE)
        self.assertEqual((code, report['run_json_sha256']), (1, hashlib.sha256(TEMPLATE.read_bytes()).hexdigest()))
        self.assertIsNone(check(Path(self.directory.name) / 'absent.json')[1]['run_json_sha256'])

    def test_valid_record_exits_zero_with_unmet_checks(self):
        code, report = check(self.write(fixture()))
        self.assertEqual(code, 0)
        self.assertTrue(report['valid'])
        self.assertEqual(report['run_state'], 'pending')
        self.assertIn('未観測または部分観測あり', report['unmet_checks'])
        self.assertEqual(report['pending'], ['未観測あり'])
        self.assertEqual(len(report['sample_groups']), 1)

    def test_template_exits_one(self):
        code, report = check(TEMPLATE)
        self.assertEqual(code, 1)
        self.assertFalse(report['valid'])
        self.assertIn('目的', report['error'])

    def test_unreadable_record_exits_one(self):
        code, report = check(Path(self.directory.name) / 'absent.json')
        self.assertEqual((code, report['valid']), (1, False))
        self.path.write_text('{', encoding='utf-8')
        self.assertEqual(check(self.path)[0], 1)
        self.write({'version': 1})
        self.assertEqual(check(self.path)[0], 1)

    def test_main_prints_json(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main([str(self.write(fixture()))])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out.getvalue())['valid'])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main([str(TEMPLATE)])
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out.getvalue())['valid'])


@unittest.skipUnless(jsonschema, 'jsonschema が無いのでスキーマとの一致は確かめない')
class SchemaAgreementTest(unittest.TestCase):
    """テンプレートとテスト用の記録が、run.schema.json と validate_run.py で同じ判定になる。"""

    @classmethod
    def setUpClass(cls):
        schema = json.loads(SCHEMA.read_text(encoding='utf-8'))
        jsonschema.Draft202012Validator.check_schema(schema)
        cls.schema = jsonschema.Draft202012Validator(schema)
        cls.catalog = json.loads(CATALOG.read_text(encoding='utf-8'))

    def judge(self, run):
        try:
            validate(copy.deepcopy(run), self.catalog)
            by_script = True
        except (ValueError, TypeError, KeyError, AttributeError):
            by_script = False
        return by_script, self.schema.is_valid(run)

    def test_template_rejected_by_both(self):
        self.assertEqual(self.judge(json.loads(TEMPLATE.read_text(encoding='utf-8'))), (False, False))

    def test_accepted_records_agree(self):
        complete_with_followup = complete_fixture()
        add_followup(complete_with_followup)
        save_snapshots(complete_with_followup)
        owner = fixture()
        owner['sources'].append(dict(id='owner', kind='first_party', locator=OWNER_URL, checked_at=NOW, summary='検査用',
                                     snapshot='evidence/owner.html'))
        followup_mismatch = fixture()
        add_followup(followup_mismatch, device='mobile')
        unavailable = fixture()
        unavailable['metrics'][0].update(status='unavailable', values=None, evidence_id=None, note='取得できない')
        bing = fixture()
        bing['metrics'][0].update(provider='bing_webmaster_tools', scope='ai_performance',
                                  dimensions={'grounding_query': 'テスト'}, values={'citation_share': 0.1, 'total_citations': 2})
        web = fixture()
        web['observations'] = [dict(web['observations'][0], surface='google_web', mentioned=None, target_rank=2,
                                    conditions=dict(web['observations'][0]['conditions'], depth=10))]
        records = {'fixture': fixture(), 'complete': complete_fixture(), 'complete_with_followup': complete_with_followup,
                   'followup_mismatch_pending': followup_mismatch, 'unavailable_metric': unavailable, 'bing': bing, 'web': web,
                   'first_party_with_snapshot': owner}
        for name, run in records.items():
            with self.subTest(name=name):
                self.assertEqual(self.judge(run), (True, True))

    def test_structural_errors_rejected_by_both(self):
        def mutate(change):
            run = fixture()
            change(run)
            return run

        cases = {
            'version': lambda run: run.update(version=2),
            'empty_objective': lambda run: run.update(objective='  '),
            'run_state': lambda run: run.update(run_state='done'),
            'pending_without_reason': lambda run: run.update(pending=[]),
            'complete_with_pending': lambda run: run.update(run_state='complete'),
            'missing_key': lambda run: run.pop('knowledge'),
            'extra_condition': lambda run: run['observations'][0]['conditions'].update(extra='x'),
            'missing_condition': lambda run: run['observations'][0]['conditions'].pop('mode'),
            'ai_depth': lambda run: run['observations'][0]['conditions'].update(depth=10),
            'surface': lambda run: run['observations'][0].update(surface='yahoo'),
            'phase': lambda run: run['observations'][0].update(phase='later'),
            'unobserved_zero': lambda run: run['observations'][2].update(target_links=[]),
            'unobserved_without_note': lambda run: run['observations'][2].update(note=''),
            'observed_without_evidence': lambda run: run['observations'][0].update(evidence_id=None),
            'ai_rank': lambda run: run['observations'][0].update(target_rank=1),
            'absent_outside_overview': lambda run: run['observations'][1].update(surface='perplexity'),
            'complete_ai_without_mention': lambda run: run['observations'][0].update(mentioned=None),
            'duplicate_links': lambda run: run['observations'][0].update(target_links=[ORIGIN + '/a/', ORIGIN + '/a/']),
            'gsc_time_zone': lambda run: run['metrics'][0].update(time_zone='Asia/Tokyo'),
            'generative_query': lambda run: run['metrics'][0]['dimensions']['group'].update(query='テスト'),
            'generative_position': lambda run: run['metrics'][0]['values'].update(position=1),
            'metric_status': lambda run: run['metrics'][0].update(status='zero'),
            'empty_response_value': lambda run: run['metrics'][0].update(status='empty_response'),
            'negative_clicks': lambda run: run['metrics'][0]['values'].update(clicks=-1),
            'bing_scope': lambda run: run['metrics'][0].update(provider='bing_webmaster_tools'),
            'finding_kind': lambda run: run['findings'][0].update(kind='success'),
            'finding_without_evidence': lambda run: run['findings'][0].update(evidence_ids=[]),
            'action_without_finding': lambda run: run['actions'][0].update(finding_ids=[]),
            'action_status': lambda run: run['actions'][0].update(status='done'),
            'action_empty_result': lambda run: run['actions'][0].update(result=''),
            'query_brand': lambda run: run['queries'][0].update(brand='maybe'),
            'source_kind': lambda run: run['sources'][0].update(kind='blog'),
            'first_party_not_url': lambda run: run['sources'].append(dict(
                id='owner', kind='first_party', locator='承認済みの社内資料', checked_at=NOW, summary='検査用')),
            'snapshot_outside_evidence': lambda run: run['sources'][0].update(snapshot='../run.json'),
            'snapshot_parent_part': lambda run: run['sources'][0].update(snapshot='evidence/../run.json'),
            'snapshot_absolute': lambda run: run['sources'][0].update(snapshot='/private/capture.html'),
            'snapshot_not_text': lambda run: run['sources'][0].update(snapshot=1),
            'knowledge_confidence': lambda run: run.update(knowledge=[dict(
                id='lesson', action_id='action', lesson='知見', conditions='条件', confidence='proven', evidence_ids=['shown'])]),
        }
        for name, change in cases.items():
            with self.subTest(name=name):
                self.assertEqual(self.judge(mutate(change)), (False, False))

    def test_complete_requirements_rejected_by_both(self):
        cases = {
            'unverified_action': lambda run: run['actions'][0].update(status='implemented'),
            'no_knowledge': lambda run: run.update(knowledge=[]),
            'partial_observation': lambda run: run['observations'][0].update(coverage='partial', mentioned=None, note='一部'),
            'unavailable_metric': lambda run: run['metrics'][0].update(status='unavailable', values=None, evidence_id=None, note='取得できない'),
            'unsaved_snapshot': lambda run: run['sources'][0].update(snapshot=None),
            'missing_snapshot': lambda run: run['sources'][0].pop('snapshot'),
        }
        for name, change in cases.items():
            with self.subTest(name=name):
                run = complete_fixture()
                change(run)
                self.assertEqual(self.judge(run), (False, False))


if __name__ == '__main__':
    unittest.main()
