"""非公開の同期構成、同期対象と失敗時の動作を固定する。"""
from datetime import datetime, timezone
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import URLError

import open_items
from admin_analytics import sync


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / 'repo'
        self.root.mkdir()
        self.config = self.base / 'config.json'
        self.token = self.base / 'token'
        self.token.write_text('test-value')
        self.token.chmod(0o600)
        self.settings = {'origin': 'https://senpai-lab.com', 'account_id': 'a' * 32,
                         'namespace_id': 'b' * 32, 'token_file': str(self.token)}
        self.analysis = {'origin': self.settings['origin'], 'scopes': {name: {
            'end': '2026-12-01', 'missing': [], 'previous_missing': [], 'current': {'views': 1}, 'previous': {'views': 2},
            'private_extra': 'never upload',
        } for name in ('ga4', 'overall', 'generativeAi')}, 'internal_notes': 'never upload'}

    def save_config(self):
        self.config.write_text(json.dumps(self.settings))
        self.config.chmod(0o600)

    def run_sync(self, **kwargs):
        return sync(self.config, self.root, kwargs.get('origin', self.settings['origin']),
                    datetime(2026, 12, 19, tzinfo=timezone.utc), self.analysis, ['GA4'], False,
                    kwargs.get('insights', {'origin': self.settings['origin'], 'trend': {}}))

    def recorded(self):
        return open_items.latest_sync(self.root / 'knowledge/local').get('status')

    @patch('admin_analytics.urlopen')
    def test_failed_analysis_keeps_the_last_screen_and_is_recorded_for_retry(self, opened):
        self.save_config()
        self.assertFalse(self.run_sync(insights=None))
        opened.assert_not_called()
        self.assertEqual(self.recorded(), '失敗')
        opened.side_effect = URLError('offline')
        self.assertFalse(self.run_sync())
        self.assertEqual(self.recorded(), '失敗')
        opened.side_effect = None
        opened.return_value.__enter__.return_value = io.BytesIO(b'{"success":true}')
        self.assertTrue(self.run_sync())
        self.assertEqual(self.recorded(), '成功')

    @patch('admin_analytics.urlopen')
    def test_page_changes_keep_recent_comparisons_in_the_snapshot(self, opened):
        self.save_config()
        opened.return_value.__enter__.return_value = io.StringIO('{"success":true}')
        rows = [{'date': f'2027-01-{day:02}', 'path': '/', 'fields': ['body'], 'status': 'waiting'} for day in range(12, 1, -1)]
        rows.append({'date': '2026-12-01', 'path': '/', 'fields': ['title'], 'status': 'unmeasurable'})
        report = {'rows': rows, 'next': '2027-02-03', 'unconfirmed': ['/faq/']}
        self.assertTrue(self.run_sync(insights={'origin': self.settings['origin'], 'trend': {}, 'page_changes': report}))
        saved = json.loads(opened.call_args.args[0].data)['insights']['page_changes']
        self.assertEqual(saved, {**report, 'count': 12, 'rows': rows[:10] + rows[-1:]})

    @patch('admin_analytics.urlopen')
    def test_ga4_comparison_exclusions_are_synced(self, opened):
        self.save_config()
        self.analysis['scopes']['ga4'].update(comparison_start='2026-12-23', collection={'empty_days': [], 'destination_api_days': 0, 'excluded_days': ['2026-12-22']})
        opened.return_value.__enter__.return_value = io.StringIO('{"success":true}')
        self.assertTrue(self.run_sync())
        result = json.loads(opened.call_args.args[0].data)['scopes']['ga4']
        self.assertEqual(result['comparison_start'], '2026-12-23')
        self.assertEqual(result['collection']['excluded_days'], ['2026-12-22'])

    @patch('admin_analytics.urlopen')
    def test_syncs_terms_and_observation_decisions_without_raw_answers(self, opened):
        self.save_config()
        self.analysis['scopes']['queries'] = dict(self.analysis['scopes']['overall'], current={
            '/': {'相談': [55, 1], '問い合わせ 返信 自動化 承認': [10, 0]}})
        row = {'scope': 'web', 'provider': 'bing', 'path': '/', 'id': 'W1', 'state': 'listed',
               'dates': ['2026-12-21', '2026-12-20'], 'answer': '非公開回答', 'condition': '内部の指紋'}
        insights = {'origin': self.settings['origin'], 'trend': {}, 'search_memory': {
            'as_of': '2026-12-21', 'active': [dict(row, placement='target', shared_hosts=2)], 'review': [dict(row, state='unknown')],
            'api_comparison': [{'profile': 'test', 'provider':'google', 'paired': 3, 'urls':['非公開回答']}],
            'missing_by_scope': {'web': 4}, 'internal': '非公開回答'}}
        opened.return_value.__enter__.return_value = io.StringIO('{"success":true}')
        self.assertTrue(self.run_sync(insights=insights))
        snapshot = json.loads(opened.call_args.args[0].data)
        self.assertEqual(snapshot['scopes']['queries']['current']['/']['相談'], [55, 1])
        self.assertEqual(snapshot['scopes']['queries']['targets'], {'問い合わせ 返信 自動化 承認': ['/services/workflows/']})
        watch = snapshot['scopes']['queries']['watch']
        import free_rank
        self.assertEqual([row['term'] for row in watch if row['priority']][:100], free_rank.schedule())
        self.assertNotIn('相談', [row['term'] for row in watch])
        self.assertEqual(snapshot['scopes']['queries']['organic_check']['status'], 'unset')
        self.assertNotIn('auto', snapshot['regional_ai'])
        memory = snapshot['insights']['search_memory']
        self.assertEqual(memory['active'][0]['state'], 'listed')
        self.assertEqual(memory['review'][0]['state'], 'unknown')
        self.assertEqual(memory['active'][0]['shared_hosts'], 2)
        self.assertEqual(memory['active'][0]['placement'], 'target')
        self.assertEqual(memory['api_comparison'][0], {'profile':'test','provider':'google','paired':3})
        self.assertEqual(memory['missing_by_scope'], {'web': 4})
        self.assertNotIn('非公開回答', str(snapshot))
        self.assertNotIn('内部の指紋', str(snapshot))

    @patch('admin_analytics.urlopen')
    def test_unreadable_rank_changes_do_not_stop_the_sync(self, opened):
        self.save_config()
        self.analysis['scopes']['queries'] = dict(self.analysis['scopes']['overall'], current={})
        opened.return_value.__enter__.return_value = io.StringIO('{"success":true}')
        with patch('rank_drops.summary', side_effect=TypeError('非公開の値')):
            self.assertTrue(self.run_sync())
        sent = json.loads(opened.call_args.args[0].data)['scopes']['queries']
        self.assertNotIn('drops', sent['organic_check'])
        self.assertIn('reviews', sent['organic_check'])
        self.assertTrue(sent['watch'])

    @patch('admin_analytics.urlopen')
    def test_cli_reference_only_sends_known_results_and_reasons(self, opened):
        from regional_discovery import comparison_catalog
        self.save_config()
        self.analysis['scopes']['queries'] = dict(self.analysis['scopes']['overall'], current={})
        identifier = comparison_catalog()[1][0]['id']
        key = identifier + ':codex-cli'
        other = identifier + ':claude-cli'
        row = {'prompt_id': identifier, 'provider': 'codex-cli', 'checked_on': '2027-01-02',
               'outcome': 'cited', 'cited_path': '/services/workflows/', 'found': True}
        old = {'prompt_id': identifier, 'provider': 'claude-cli', 'checked_on': '2027-01-01',
               'outcome': 'named', 'found': None}
        state = {'day': '2027-01-02', 'updated_at': '2027-01-02T18:41:00+09:00',
                 'attempts': {key: {'count': 1}, other: {'count': 2, 'reason': 'timeout', 'log': '非公開'}},
                 'results': {key: dict(row, answer='非公開'), other: dict(old, cited_path='/private/'),
                             '非公開:codex-cli': row, identifier + ':非公開': row}, 'internal': '非公開'}
        file = self.root / 'knowledge/local/ai-citation/latest.json'
        file.parent.mkdir(parents=True)

        def upload(content):
            file.write_text(content)
            opened.return_value.__enter__.return_value = io.StringIO('{"success":true}')
            self.assertTrue(self.run_sync())
            return json.loads(opened.call_args.args[0].data)['regional_ai']

        regional = upload(json.dumps(state))
        self.assertIn(identifier, {prompt['id'] for prompt in regional['prompts']})
        self.assertEqual(regional['auto'], {
            'day': state['day'], 'updated_at': state['updated_at'],
            'providers': [{'key': 'codex-cli', 'name': 'Codex（ウェブ検索）'},
                          {'key': 'claude-cli', 'name': 'Claude Code（ウェブ検索）'}],
            'target': 2, 'done': 1, 'results': [row, old],
            'issues': [{'provider': 'claude-cli', 'reason': '時間内に回答が届かなかった', 'count': 1}]})
        for broken in ('{', '{"results":[]}', json.dumps(dict(state, attempts=[]))):
            result = upload(broken)
            self.assertNotIn('auto', result)
            self.assertEqual(result['prompts'], regional['prompts'])

    @patch('admin_analytics.urlopen')
    def test_excluded_reference_is_synced_with_only_contract_fields(self, opened):
        self.save_config()
        reference = {'start': '2026-12-09', 'end': '2026-12-22', 'days': ['2026-12-22'],
                     'click_destination_days': 1, 'click_destinations': [], 'contact_guide_clicks': 0,
                     'form_referral_days': 0, 'form_clicks': None}
        self.analysis['scopes']['ga4']['excluded_reference'] = {**reference, 'internal_notes': 'private'}
        opened.return_value.__enter__.return_value = io.StringIO('{"success":true}')
        self.assertTrue(self.run_sync())
        self.assertEqual(json.loads(opened.call_args.args[0].data)['scopes']['ga4']['excluded_reference'], reference)

    @patch('admin_analytics.urlopen')
    def test_version_three_adds_full_trend_database_status_and_actions_only(self, opened):
        self.save_config()
        opened.return_value.__enter__.return_value = io.BytesIO(b'{"success":true}')
        insights = {'origin': self.settings['origin'], 'trend': {'days': ['2026-12-01'], 'sessions': [None]},
                    'notes': 'never upload', **{key: {'key': key} for key in ('end', 'recommendations', 'acquisition', 'aio',
                                                                         'readings', 'improvements', 'essence', 'system', 'ai', 'history')}}
        self.assertTrue(self.run_sync(insights=insights))
        snapshot = json.loads(opened.call_args.args[0].data)
        self.assertEqual(snapshot['version'], 3)
        self.assertEqual(snapshot['trend']['sessions'], [None])
        self.assertEqual(snapshot['insights']['ai'], {'key': 'ai'})
        self.assertEqual(snapshot['insights']['history'], {'key': 'history'})
        self.assertNotIn('notes', snapshot['insights'])
        self.assertNotIn('origin', snapshot['insights'])
        opened.reset_mock()
        self.assertFalse(self.run_sync(insights={**insights, 'origin': 'https://other.invalid'}))
        opened.assert_not_called()

    @patch('admin_analytics.urlopen')
    def test_unset_destination_is_left_open_for_the_owner(self, opened):
        self.assertIsNone(self.run_sync())
        opened.assert_not_called()
        saved = open_items.latest_sync(self.root / 'knowledge/local')
        self.assertEqual((saved['status'], saved['reason']), ('失敗', 'unset'))

    @patch('admin_analytics.urlopen')
    def test_a_round_whose_ledger_was_not_updated_is_sent_but_not_a_success(self, opened):
        self.save_config()
        opened.return_value.__enter__.return_value = io.BytesIO(b'{"success":true}')
        self.assertFalse(sync(self.config, self.root, self.settings['origin'], datetime(2026, 12, 19, tzinfo=timezone.utc), self.analysis, ['GA4'], False,
                              {'origin': self.settings['origin'], 'trend': {}}, progressed=False))
        opened.assert_called_once()
        self.assertEqual(self.recorded(), '失敗')

    @patch('d1_history_sync.sync_history')
    @patch('admin_analytics.urlopen')
    def test_optional_history_sync_is_required_before_latest_kv(self, opened, history_sync):
        self.settings['history_database_id'] = '12345678-1234-1234-1234-123456789012'
        self.save_config()
        opened.return_value.__enter__.return_value = io.BytesIO(b'{"success":true}')
        insight = {'origin': self.settings['origin'], 'trend': {}, 'history': {'database': {'status': 'ready'}}}
        self.assertTrue(self.run_sync(insights=insight))
        history_sync.assert_called_once()
        snapshot = json.loads(opened.call_args.args[0].data)
        self.assertEqual(snapshot['insights']['history']['database']['d1_status'], '同期済み')
        opened.reset_mock()
        history_sync.side_effect = ValueError('failed')
        self.assertFalse(self.run_sync(insights=insight))
        opened.assert_not_called()

    @patch('review_events.record_events', side_effect=ValueError('fixture'))
    @patch('d1_history_sync.sync_history')
    @patch('admin_analytics.urlopen')
    def test_review_failure_does_not_prevent_snapshot(self, opened, history_sync, record):
        self.settings['history_database_id'] = '12345678-1234-1234-1234-123456789012'
        self.save_config()
        opened.return_value.__enter__.return_value = io.BytesIO(b'{"success":true}')
        self.assertTrue(self.run_sync(insights={'origin': self.settings['origin'], 'trend': {}}))
        history_sync.assert_called_once()
        self.assertEqual(json.loads(opened.call_args.args[0].data)['review_state'],'unavailable')

    @patch('admin_analytics.urlopen')
    def test_only_aggregates_sent(self, opened):
        self.save_config()
        opened.return_value.__enter__.return_value = io.BytesIO(b'{"success":true}')
        before = json.loads(json.dumps(self.analysis))
        self.assertTrue(self.run_sync())
        self.assertEqual(self.analysis, before)
        request = opened.call_args.args[0]
        self.assertEqual(request.get_method(), 'PUT')
        self.assertTrue(request.full_url.endswith('/values/latest'))
        self.assertEqual(request.get_header('Authorization'), 'Bearer test-value')
        snapshot = json.loads(request.data)
        self.assertEqual(snapshot['version'], 3)
        self.assertEqual(snapshot['configured'], ['GA4'])
        self.assertEqual(snapshot['scopes']['ga4']['current'], {
            'views': 1, 'destination_status': 'unregistered_or_unavailable',
            'click_destinations': None, 'click_destination_days': 0,
        })
        self.assertEqual(snapshot['scopes']['ga4']['previous']['destination_status'], 'unregistered_or_unavailable')
        self.assertNotIn('internal_notes', snapshot)
        self.assertNotIn('private_extra', snapshot['scopes']['ga4'])
        self.assertNotIn('test-value', request.data.decode())

    @patch('admin_analytics.urlopen')
    def test_reject_invalid_or_public_configuration(self, opened):
        for key, value in [('origin', 'https://other.invalid'), ('account_id', 'wrong'), ('namespace_id', None)]:
            with self.subTest(key=key):
                old = self.settings[key]
                self.settings[key] = value
                self.save_config()
                self.assertFalse(self.run_sync(origin='https://senpai-lab.com'))
                self.settings[key] = old
        self.save_config()
        self.assertFalse(self.run_sync(origin='https://other.invalid'))
        self.config.chmod(0o644)
        self.assertFalse(self.run_sync())
        self.save_config()
        self.token.chmod(0o644)
        self.assertFalse(self.run_sync())
        self.token.chmod(0o600)
        public = self.root / 'secret'
        public.write_text('test-value')
        public.chmod(0o600)
        self.settings['token_file'] = str(public)
        self.save_config()
        self.assertFalse(self.run_sync())
        opened.assert_not_called()

    @patch('admin_analytics.urlopen')
    def test_failures_do_not_raise_or_log_secrets(self, opened):
        self.save_config()
        opened.side_effect = URLError('private secret')
        self.assertFalse(self.run_sync())
        opened.side_effect = None
        opened.return_value.__enter__.return_value = io.BytesIO(b'{"success":false}')
        self.assertFalse(self.run_sync())
        self.assertEqual(opened.call_count, 2)
        self.token.write_text('')
        self.assertFalse(self.run_sync())
        self.token.write_text('one\ntwo')
        self.assertFalse(self.run_sync())
        self.config.write_text('not json')
        self.assertFalse(self.run_sync())
