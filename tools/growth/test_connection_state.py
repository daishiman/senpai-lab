from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import connection_state as state
from monitor_common import JST

NOW = datetime(2026, 12, 24, 9, tzinfo=JST)


def round_record(provider, observed, planned, reason=None, *, slot=7, date='2026-12-24', key=None):
    return {'date': date, 'slot': slot, 'finished_at': f'{date}T{slot:02d}:20:00+09:00', 'failures': {key or provider: reason} if reason else {},
            'providers': [{'provider': provider, 'observed': observed, 'planned': planned}]}


class ConnectionStateTest(unittest.TestCase):
    def test_reasons_are_split_by_the_action_that_resolves_them(self):
        for reason, provider, code in (
                ('ログイン画面に移動しました。再ログインが必要です', 'google-ai-mode', 'login'),
                ('検索サービスが本人確認またはアクセス制限を要求しています', 'google-local', 'bot-check'),
                ('ログインまたは本人確認が必要です', 'google-local', 'bot-check'),
                ('ログインまたは本人確認が必要です', 'chatgpt-web', 'login'),
                ('Google Cloudプロジェクトの指定が必要です', 'gemini', 'config'),
                ('利用枠の上限に達しました', 'grok', 'quota'),
                ('AIの実行が制限時間内に完了しませんでした', 'grok', 'temporary'),
                ('回答完了を確認できません', 'grok-web', 'answer'),
                ('想定外', 'grok', 'error'), (None, 'grok', 'error')):
            with self.subTest(reason=reason, provider=provider):
                self.assertEqual(state.classify(reason, provider), code)
                self.assertEqual(state.limited(reason, provider), code in ('login', 'bot-check', 'quota', 'config'))

    def test_owner_action_is_requested_only_when_the_owner_can_resolve_it(self):
        self.assertIn('Googleにログイン', state.required_action('google-ai-mode', 'login'))
        self.assertIn('シークレット', state.required_action('google-local', 'bot-check', '本人確認が必要' + state.INCOGNITO_OFF))
        # 許可済みなら、同じ操作を求め続けない。
        self.assertIsNone(state.required_action('google-local', 'bot-check', '本人確認が必要'))
        self.assertEqual(state.classify('本人確認が必要' + state.INCOGNITO_OFF, 'google-local'), 'bot-check')
        self.assertIsNone(state.required_action('google', 'bot-check'))
        for code in ('answer', 'temporary', 'quota', 'error'):
            self.assertIsNone(state.required_action('chatgpt-web', code))

    def test_retired_signed_in_google_is_dropped_and_permission_is_guided(self):
        past = {'google-signed-in': {'state': 'blocked', 'checked_at': '2026-12-24T07:20:00+09:00'}}
        self.assertEqual(state.derive([round_record('google-signed-in', 0, 8, 'ログインが必要です')], past), {})
        for provider in ('google', 'google-local'):
            self.assertEqual(state.required_action(provider, 'config', '検索観測の拡張機能の' + state.INCOGNITO_WAIT), state.ALLOW_INCOGNITO)
        self.assertNotEqual(state.required_action('google', 'config', '観測設定待ち'), state.ALLOW_INCOGNITO)

    def test_state_follows_actual_observations_and_recovers(self):
        blocked = state.derive([round_record('google-ai-mode', 0, 10, 'ログインが必要です')])['google-ai-mode']
        self.assertEqual((blocked['state'], blocked['reason_code'], blocked['last_success_at']), ('blocked', 'login', None))
        self.assertEqual(blocked['next_probe_at'], '2026-12-24T13:00:00+09:00')
        recovered = state.derive([round_record('google-ai-mode', 10, 10, slot=13)], {'google-ai-mode': blocked})['google-ai-mode']
        self.assertEqual((recovered['state'], recovered['required_action']), ('ok', None))
        # 古い回を読み直しても、新しい確認結果を巻き戻さない。
        self.assertEqual(state.derive([round_record('google-ai-mode', 0, 10, 'ログインが必要です')], {'google-ai-mode': recovered})['google-ai-mode'], recovered)
        # 理由の記録がない未取得を、成功やログイン切れに数えない。
        self.assertEqual(state.derive([round_record('grok-web', 1, 10)])['grok-web']['reason_code'], 'answer')
        # 計画していない媒体と、終わっていない回からは状態を作らない。
        self.assertEqual(state.derive([round_record('bing', 0, 0), {**round_record('grok', 0, 5), 'finished_at': None}]), {})

    def test_daily_provider_is_probed_only_at_its_daily_hour(self):
        for at, expected in ((7, '2026-12-24T13:00:00+09:00'), (13, '2026-12-25T13:00:00+09:00'), (16, '2026-12-25T13:00:00+09:00')):
            now = datetime(2026, 12, 24, at, tzinfo=JST)
            self.assertEqual(state.next_probe(now, 'login', 'copilot-web').isoformat(), expected)
        self.assertEqual(state.next_probe(datetime(2026, 12, 24, 13, 30, tzinfo=JST), 'login', 'google').isoformat(), '2026-12-24T19:00:00+09:00')

    def test_google_is_probed_at_the_hours_of_its_own_condition(self):
        def probe(day, hour, provider, code='bot-check'):
            return state.next_probe(datetime(2026, 12, day, hour, 30, tzinfo=JST), code, provider).isoformat()[:13]
        self.assertEqual(probe(24, 19, 'google-local'), '2026-12-25T13')
        self.assertEqual(probe(25, 7, 'google'), '2026-12-25T19')
        self.assertEqual(probe(25, 7, 'google-local'), '2026-12-25T13')
        self.assertEqual(probe(25, 13, 'google-local'), '2026-12-26T13')
        self.assertEqual(probe(25, 19, 'google'), '2026-12-26T07')
        self.assertEqual(probe(25, 7, 'google-local', 'config'), '2026-12-26T13')

    def test_question_keys_do_not_leak_between_similar_providers(self):
        failures = {'gemini-Q305': '指定が必要', 'gemini-web': 'ログインが必要'}
        self.assertEqual(state.provider_reason(failures, 'gemini'), '指定が必要')
        self.assertEqual(state.provider_reason(failures, 'gemini-web'), 'ログインが必要')
        self.assertIsNone(state.provider_reason(failures, 'claude'))

    def test_only_missing_configuration_is_held_until_the_next_day(self):
        with TemporaryDirectory() as temp:
            history = Path(temp)
            state.update(history, [round_record('gemini', 0, 10, 'Cloudプロジェクトの指定が必要', key='gemini-Q101'),
                                   round_record('claude-web', 0, 10, 'ログインが必要')], NOW)
            held = state.hold(history, 'gemini', NOW)
            self.assertIn('2026-12-25 07:00', held)
            self.assertEqual(state.classify(held), 'held')
            self.assertIsNone(state.hold(history, 'gemini', NOW.replace(day=25)))
            self.assertIsNone(state.hold(history, 'claude-web', NOW))
            # 保留した回は確かめていないので、前回の確認時刻と理由を保つ。
            row = state.update(history, [round_record('gemini', 0, 10, held, slot=13)], NOW)['gemini']
            self.assertEqual((row['reason_code'], row['checked_at'][:13]), ('config', '2026-12-24T07'))
            saved = (history / 'search-cycle' / state.FILE)
            self.assertEqual(saved.stat().st_mode & 0o077, 0)


if __name__ == '__main__':
    unittest.main()
