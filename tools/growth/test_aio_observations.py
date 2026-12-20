import json
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import aio_observations as aio
import improve
from monitor_common import Check
from knowledge import save


class AioObservationTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.history = Path(temporary.name) / 'history'
        self.origin = 'https://senpai-lab.com'
        self.end = date(2026, 12, 13)
        self.rows = aio.questions()

    def write(self, day, identifier, answer, *, searched=True, question=None, origin=None):
        folder = self.history / 'aio' / day.isoformat()
        save(folder / 'status.json', {'origin': origin or self.origin, 'status': 'ok'})
        save(folder / f'codex-{identifier}.json', {**self.rows[identifier], 'AI': 'codex', '質問': question or self.rows[identifier]['質問'],
                                                '回答': answer, '取得状態': '取得成功', '検索状態': '確認済み' if searched else '未確認'})

    def test_questions_have_unique_comparison_routes(self):
        self.assertEqual(set(self.rows), set(aio.QUESTION_ROUTES))
        self.assertEqual(aio.QUESTION_ROUTES['Q105'], '/about/profile/')
        self.assertEqual(aio.QUESTION_ROUTES['Q107'], aio.QUESTION_ROUTES['Q215'])
        self.assertEqual(aio.QUESTION_ROUTES['Q108'], aio.QUESTION_ROUTES['Q214'])
        self.assertEqual(aio.QUESTION_ROUTES['Q210'], '/services/ai-adoption/')
        self.assertEqual(aio.QUESTION_ROUTES['Q211'], '/services/training/')

    def test_comparable_observations_are_required_for_improvement(self):
        previous = self.end - timedelta(days=7)
        self.write(self.end, 'Q204', '候補が見つかりません')
        self.assertEqual(aio.candidates(self.history, self.end, self.origin), [])
        self.write(previous, 'Q204', '候補なし', searched=False)
        self.assertEqual(aio.candidates(self.history, self.end, self.origin), [])
        self.write(previous, 'Q204', '候補なし', question='質問設定が異なる')
        self.assertEqual(aio.candidates(self.history, self.end, self.origin), [])
        self.write(previous, 'Q204', '候補なし', origin='https://other.invalid')
        self.assertEqual(aio.candidates(self.history, self.end, self.origin), [])
        self.write(previous, 'Q204', '該当する会社が見つからなかった')
        result, = aio.candidates(self.history, self.end, self.origin)
        self.assertEqual(result['scope'], 'aio')
        self.assertEqual(result['path'], '/services/workflows/')
        self.assertEqual(len(result['observations']), 2)
        self.assertEqual(aio.editorial_priorities(self.history, self.origin, self.end + timedelta(days=7)), [])
        self.write(previous, 'Q265', '候補なし')
        self.write(self.end, 'Q265', '候補なし')
        editorial, = aio.editorial_priorities(self.history, self.origin, self.end + timedelta(days=7))
        self.assertEqual(editorial['question_id'], 'Q265')
        self.assertNotIn('answer', editorial)
        self.assertEqual(aio.editorial_priorities(self.history, self.origin, self.end + timedelta(days=40)), [])

    def test_official_citation_does_not_count_as_absence_and_branded_accuracy_compares(self):
        previous = self.end - timedelta(days=7)
        answer = '確認済みの出典 https://senpai-lab.com/services/workflows/。'
        for day in (previous, self.end):
            self.write(day, 'Q204', answer)
            self.write(day, 'Q104', answer)
        result, = aio.candidates(self.history, self.end, self.origin)
        self.assertEqual(result['question_id'], 'Q104')
        self.assertTrue(aio.current_evidence(self.history, self.end, self.origin, 'Q104')['target_cited'])
        self.assertIsNone(aio.current_evidence(self.history, self.end, self.origin, 'Q209'))

    def test_editorial_priorities_share_daily_comparison_and_deduplicate_questions(self):
        sample = {'kind': 'ai', 'id': 'Q305', 'path': '/services/workflows/', 'query': '業務の相談',
                  'date': self.end.isoformat(), 'hit': False}
        a, b = ({**sample, 'provider': 'claude', 'slot': hour} for hour in (7, 13))
        c, d = ({**sample, 'provider': 'codex', 'slot': hour} for hour in (7, 13))
        with patch('search_rounds.observations', return_value=[a, d]):
            self.assertEqual(aio.editorial_priorities(self.history, self.origin, self.end), [])
        with patch('search_rounds.observations', return_value=[a, b, c, d]):
            result, = aio.editorial_priorities(self.history, self.origin, self.end)
            self.assertEqual(result['question_id'], 'Q305')
        with patch('search_rounds.observations', return_value=[a, b, {**a, 'slot': 19, 'hit': True}]):
            self.assertEqual(aio.editorial_priorities(self.history, self.origin, self.end), [])

    def test_cost_and_publication_gate_before_any_model(self):
        with patch('aio_observations.public_check') as public, patch('aio_observations.observe') as observe, patch('aio_observations.included_allowance') as allowance:
            self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=True))
            public.assert_not_called()
            public.return_value = (Check('public', '公開', 'pending', '未公開'), False)
            self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
            public.return_value = (Check('public', '公開', 'ok', '確認済み'), True)
            allowance.return_value = (False, 'サブスク上限')
            self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
            observe.assert_not_called()
            pending = json.loads((self.history / 'aio' / self.end.isoformat() / 'status.json').read_text())
            self.assertEqual(pending['status'], 'pending')
            self.assertEqual(pending.get('attempts') or {}, {})

    def test_weekly_uses_original_question_set_and_does_not_repeat(self):
        def observe(provider, row, folder, timeout, *, env):
            self.assertEqual(provider, 'codex')
            self.assertEqual(row, self.rows[row['質問ID']])
            self.assertEqual(env, {'PATH': '/fixture'})
            self.write(self.end, row['質問ID'], '参考出典なし')
            return True
        with patch('aio_observations.public_check', return_value=(Check('public', '公開', 'ok', '確認済み'), True)), \
             patch('aio_observations.included_allowance', return_value=(True, '通常利用枠')) as allowed, \
             patch('aio_observations.subscription_env', return_value={'PATH': '/fixture'}), patch('aio_observations.observe', side_effect=observe) as query:
            self.assertTrue(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
            self.assertEqual(query.call_count, 3)
            self.assertEqual(allowed.call_count, 3)
            self.assertTrue(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
            self.assertEqual(query.call_count, 3)
            self.assertEqual(json.loads((self.history / 'aio' / self.end.isoformat() / 'status.json').read_text())['status'], 'ok')

    def test_incomplete_records_retry_within_the_attempt_limit(self):
        rotating = sorted((set(self.rows) & aio.BUYER_QUESTION_IDS) - set(aio.FIXED))
        selected = [*aio.FIXED, rotating[(self.end.toordinal() // 7) % len(rotating)]]
        first = selected[0]
        folder = self.history / 'aio' / self.end.isoformat()
        folder.mkdir(parents=True)
        (folder / f'codex-{first}.json').write_text('{壊れた', encoding='utf-8')
        calls = []

        def observe(provider, row, output, timeout, *, env):
            calls.append(row['質問ID'])
            save(output / f"codex-{row['質問ID']}.json", {'取得状態': '取得成功', '検索状態': '未確認'})
            return False

        with patch('aio_observations.public_check', return_value=(Check('public', '公開', 'ok', '確認済み'), True)), \
             patch('aio_observations.included_allowance', return_value=(True, '通常利用枠')) as allowed, \
             patch('aio_observations.subscription_env', return_value={'PATH': '/fixture'}), \
             patch('aio_observations.observe', side_effect=observe):
            self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
            self.assertEqual(calls, selected)
            # 状態記録の無い観測はどのサイトの回答か確かめられないので、再利用せず消さずに退避する。
            self.assertEqual((folder / 'attempts' / f'superseded-codex-{first}.json').read_text(encoding='utf-8'), '{壊れた')
            self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
            self.assertEqual(calls, selected + selected)
            self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
            self.assertEqual(calls, selected + selected)
            self.assertEqual(allowed.call_count, len(selected) * aio.MAX_ATTEMPTS)
        status = json.loads((folder / 'status.json').read_text())
        self.assertEqual(status['status'], 'incomplete')
        self.assertEqual(status['attempts'][first], aio.MAX_ATTEMPTS)
        self.assertTrue((folder / f'codex-{first}.json').is_file())
        (folder / f'codex-{first}.attempt-9.json').write_text('{壊れた', encoding='utf-8')
        self.assertEqual(aio.candidates(self.history, self.end, self.origin), [])

    def test_observe_exception_is_incomplete_and_keeps_attempts(self):
        with patch('aio_observations.public_check', return_value=(Check('public', '公開', 'ok', '確認済み'), True)), \
             patch('aio_observations.included_allowance', return_value=(True, '通常利用枠')), \
             patch('aio_observations.subscription_env', return_value={'PATH': '/fixture'}), \
             patch('aio_observations.observe', side_effect=RuntimeError('落ちた')):
            self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
        status = json.loads((self.history / 'aio' / self.end.isoformat() / 'status.json').read_text())
        self.assertEqual(status['status'], 'incomplete')
        self.assertEqual(status['attempts']['Q265'], 1)
        self.assertFalse(aio.reusable(self.history / 'aio' / 'missing.json'))
        folder = self.history / 'aio' / self.end.isoformat()
        incomplete = {'取得状態': '取得成功', '検索状態': '確認済み', '質問ID': 'Q265', '質問': self.rows['Q265']['質問'], '回答': '   '}
        save(folder / 'codex-Q265.json', incomplete)
        self.assertFalse(aio.reusable(folder / 'codex-Q265.json', self.rows['Q265']))
        save(folder / 'codex-Q265.json', {**incomplete, '回答': '本文', '質問': '別の質問'})
        self.assertFalse(aio.reusable(folder / 'codex-Q265.json', self.rows['Q265']))

    def test_public_check_keeps_attempts_and_other_origin_is_not_reused(self):
        folder = self.history / 'aio' / self.end.isoformat()
        save(folder / 'status.json', {'origin': self.origin, 'status': 'incomplete', 'attempts': {'Q265': aio.MAX_ATTEMPTS}})
        with patch('aio_observations.public_check', return_value=(Check('public', '公開', 'pending', '未公開'), False)), \
             patch('aio_observations.observe') as observe:
            self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
            observe.assert_not_called()
        kept = json.loads((folder / 'status.json').read_text())
        self.assertEqual(kept['attempts']['Q265'], aio.MAX_ATTEMPTS)
        save(folder / 'codex-Q265.json', {'取得状態': '取得成功', '検索状態': '確認済み', '質問ID': 'Q265',
                                          '質問': self.rows['Q265']['質問'], '回答': '別サイトの回答'})
        save(folder / 'status.json', {'origin': 'https://other.invalid', 'status': 'ok', 'attempts': {'Q265': aio.MAX_ATTEMPTS}})
        calls = []

        def observe(provider, row, output, timeout, *, env):
            calls.append(row['質問ID'])
            self.write(self.end, row['質問ID'], '対象サイトの回答')
            return True

        with patch('aio_observations.public_check', return_value=(Check('public', '公開', 'ok', '確認済み'), True)), \
             patch('aio_observations.included_allowance', return_value=(True, '通常利用枠')), \
             patch('aio_observations.subscription_env', return_value={'PATH': '/fixture'}), \
             patch('aio_observations.observe', side_effect=observe):
            self.assertTrue(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
        self.assertIn('Q265', calls)
        self.assertTrue(any(path.name.startswith('superseded-') for path in (folder / 'attempts').glob('*.json')))

    def test_unreadable_or_siteless_status_keeps_attempt_cap_and_history(self):
        folder = self.history / 'aio' / self.end.isoformat()
        archive = folder / 'attempts'
        answer = {'取得状態': '取得成功', '検索状態': '確認済み', '質問ID': 'Q104', '質問': self.rows['Q104']['質問'], '回答': '出所不明の回答'}
        calls = []

        def observe(provider, row, output, timeout, *, env):
            calls.append(row['質問ID'])
            return False

        gates = (patch('aio_observations.public_check', return_value=(Check('public', '公開', 'ok', '確認済み'), True)),
                 patch('aio_observations.included_allowance', return_value=(True, '通常利用枠')),
                 patch('aio_observations.subscription_env', return_value={'PATH': '/fixture'}),
                 patch('aio_observations.observe', side_effect=observe))
        # 状態記録が壊れても、ディスクに残った2回分の試行から上限に達していると分かる。
        save(folder / 'codex-Q104.json', answer)
        save(archive / 'Q104.attempt-1.json', answer)
        save(archive / 'superseded-codex-Q104.json', {'既存': '退避済み'})
        (folder / 'status.json').write_text('{壊れた', encoding='utf-8')
        with gates[0], gates[1], gates[2], gates[3]:
            self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
        self.assertNotIn('Q104', calls)
        status = json.loads((folder / 'status.json').read_text())
        self.assertEqual(status['attempts']['Q104'], aio.MAX_ATTEMPTS)
        self.assertEqual(status['origin'], self.origin)
        # 出所の分からない回答は候補集計の外へ移すだけで、既存の退避も壊れた状態記録も上書きしない。
        self.assertFalse((folder / 'codex-Q104.json').exists())
        self.assertEqual(json.loads((archive / 'superseded-codex-Q104.json').read_text()), {'既存': '退避済み'})
        self.assertEqual(json.loads((archive / 'superseded-codex-Q104-1.json').read_text())['回答'], '出所不明の回答')
        self.assertEqual((archive / 'superseded-status.json').read_text(encoding='utf-8'), '{壊れた')
        self.assertEqual(aio.candidates(self.history, self.end, self.origin), [])

        # 対象サイトの書かれていない状態記録も同じサイトとみなさず、回答を再利用しない。
        calls.clear()
        save(folder / 'codex-Q104.json', answer)
        save(folder / 'status.json', {'status': 'ok', 'attempts': {'Q104': 1}})
        with gates[0], gates[1], gates[2], gates[3]:
            aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False)
        self.assertNotIn('Q104', calls)
        self.assertTrue((archive / 'superseded-status-1.json').is_file())
        self.assertFalse((folder / 'codex-Q104.json').exists())

    def selected(self):
        rotating = sorted((set(self.rows) & aio.BUYER_QUESTION_IDS) - set(aio.FIXED))
        return [*aio.FIXED, rotating[(self.end.toordinal() // 7) % len(rotating)]]

    def gates(self, observe, allowance=(True, '通常利用枠')):
        allowance = patch('aio_observations.included_allowance', side_effect=allowance) if callable(allowance) \
            else patch('aio_observations.included_allowance', return_value=allowance)
        return (patch('aio_observations.public_check', return_value=(Check('public', '公開', 'ok', '確認済み'), True)), allowance,
                patch('aio_observations.subscription_env', return_value={'PATH': '/fixture'}),
                patch('aio_observations.observe', side_effect=observe))

    def test_only_fetched_and_search_confirmed_records_are_reused_on_the_same_site(self):
        """T14: 同じサイトでも、欠損・破損・未確認・取得失敗の記録は再利用せず、履歴を残して未完了を返す。"""
        fixed, rotating = aio.FIXED, self.selected()[2]
        folder = self.history / 'aio' / self.end.isoformat()
        self.write(self.end, fixed[0], '確認済みの回答')
        (folder / f'codex-{fixed[1]}.json').write_text('{壊れた', encoding='utf-8')
        save(folder / 'status.json', {'origin': self.origin, 'status': 'incomplete', 'attempts': {fixed[0]: 1, fixed[1]: 1}})
        failed = {**self.rows[rotating], 'AI': 'codex', '回答': '途中まで', '取得状態': '取得失敗', '検索状態': '確認済み'}
        calls = []

        def observe(provider, row, output, timeout, *, env):
            calls.append(row['質問ID'])
            # 再観測しても検索の確認が取れない。
            save(output / f"codex-{row['質問ID']}.json", {**self.rows[row['質問ID']], 'AI': 'codex', '回答': '未確認の回答',
                                                       '取得状態': '取得成功', '検索状態': '未確認'})
            return False

        for case, prepare in (('missing', lambda: None), ('fetch-failed', lambda: save(folder / f'codex-{rotating}.json', failed))):
            with self.subTest(case=case):
                calls.clear()
                prepare()
                gates = self.gates(observe)
                with gates[0], gates[1], gates[2], gates[3]:
                    self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
                status = json.loads((folder / 'status.json').read_text())
                self.assertEqual(status['status'], 'incomplete')
                self.assertEqual(status['detail'], f'AIO検索確認 1/{len(self.selected())}件')
                # 取得成功かつ検索確認済みの記録だけは再観測しない。
                self.assertNotIn(fixed[0], calls)
                self.assertEqual(json.loads((folder / f'codex-{fixed[0]}.json').read_text())['回答'], '確認済みの回答')
                if case == 'missing':
                    self.assertEqual(calls, [fixed[1], rotating])
                    self.assertEqual(status['attempts'], {fixed[0]: 1, fixed[1]: 2, rotating: 1})
                    # 壊れた記録は消さずに試行の履歴として残す。
                    self.assertEqual((folder / 'attempts' / f'{fixed[1]}.attempt-2.json').read_text(encoding='utf-8'), '{壊れた')
                else:
                    # 上限に達した質問は再試行せず、未確認のまま未完了とする。
                    self.assertEqual(calls, [rotating])
                    self.assertEqual(status['attempts'], {fixed[0]: 1, fixed[1]: 2, rotating: 2})
                    self.assertEqual(json.loads((folder / 'attempts' / f'{rotating}.attempt-2.json').read_text())['取得状態'], '取得失敗')
        # 未確認の記録は効果測定の観測にも使わない。確認済みの記録だけを使う。
        self.assertIsNone(aio.current_evidence(self.history, self.end, self.origin, rotating))
        self.assertIsNone(aio.current_evidence(self.history, self.end, self.origin, fixed[1]))
        self.assertEqual(aio.current_evidence(self.history, self.end, self.origin, fixed[0])['answer'], '確認済みの回答')

    def test_allowance_shortage_after_an_attempt_keeps_files_and_attempts(self):
        """T14: 前の試行の後で利用枠が足りないときは、観測を始めず、記録と試行回数をそのまま残す。"""
        fixed = aio.FIXED
        folder = self.history / 'aio' / self.end.isoformat()
        unconfirmed = {**self.rows[fixed[0]], 'AI': 'codex', '回答': '前回の回答', '取得状態': '取得成功', '検索状態': '未確認'}
        save(folder / f'codex-{fixed[0]}.json', unconfirmed)
        save(folder / 'status.json', {'origin': self.origin, 'status': 'incomplete', 'attempts': {fixed[0]: 1}})
        before = (folder / f'codex-{fixed[0]}.json').read_text()
        gates = self.gates(lambda *args, **kwargs: self.fail('利用枠の確認前に観測した'), allowance=(False, '通常利用枠の残りが不足'))
        with gates[0], gates[1] as allowed, gates[2], gates[3] as observe:
            self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
        observe.assert_not_called()
        allowed.assert_called_once_with()
        self.assertEqual((folder / f'codex-{fixed[0]}.json').read_text(), before)
        self.assertFalse((folder / 'attempts').exists())
        status = json.loads((folder / 'status.json').read_text())
        self.assertEqual((status['status'], status['detail'], status['attempts']), ('pending', '通常利用枠の残りが不足', {fixed[0]: 1}))

    def test_allowance_is_checked_before_each_retry_and_stops_midway(self):
        """T14: 利用枠は再試行ごとに確かめ、途中で尽きたらそれ以上観測せず未完了を返す。"""
        answers = iter([(True, '通常利用枠'), (False, '通常利用枠の残りが不足')])
        calls = []

        def observe(provider, row, output, timeout, *, env):
            calls.append(row['質問ID'])
            self.write(self.end, row['質問ID'], '確認済みの回答')
            return True

        gates = self.gates(observe, allowance=lambda: next(answers))
        with gates[0], gates[1] as allowed, gates[2], gates[3]:
            self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
        self.assertEqual(calls, [aio.FIXED[0]])
        self.assertEqual(allowed.call_count, 2)
        status = json.loads((self.history / 'aio' / self.end.isoformat() / 'status.json').read_text())
        self.assertEqual((status['status'], status['attempts']), ('pending', {aio.FIXED[0]: 1}))

    def test_retry_after_unconfirmed_attempt_completes_and_keeps_the_first_attempt(self):
        """T14: 未確認の後の再試行で確認できれば完了とし、前の試行は履歴に残す。"""
        attempt = {}

        def observe(provider, row, output, timeout, *, env):
            identifier = row['質問ID']
            attempt[identifier] = attempt.get(identifier, 0) + 1
            save(output / f'codex-{identifier}.json', {**self.rows[identifier], 'AI': 'codex', '回答': f'回答{attempt[identifier]}',
                                                       '取得状態': '取得成功', '検索状態': '確認済み' if attempt[identifier] > 1 else '未確認'})
            return attempt[identifier] > 1

        gates = self.gates(observe)
        with gates[0], gates[1], gates[2], gates[3]:
            self.assertFalse(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
            self.assertTrue(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
            # 完了した週は再観測しない。
            self.assertTrue(aio.observe_week(aio.ROOT, self.history, self.origin, self.end, prepare_only=False))
        folder = self.history / 'aio' / self.end.isoformat()
        status = json.loads((folder / 'status.json').read_text())
        self.assertEqual((status['status'], status['attempts']), ('ok', {identifier: 2 for identifier in self.selected()}))
        for identifier in self.selected():
            self.assertEqual(json.loads((folder / 'attempts' / f'{identifier}.attempt-2.json').read_text())['回答'], '回答1')
            self.assertEqual(json.loads((folder / f'codex-{identifier}.json').read_text())['回答'], '回答2')

    def test_new_unverified_claim_or_price_is_rejected_even_if_aio_suggests_it(self):
        quote = '中小企業の仕事の流れを確認してAIを使った業務の仕組みを設計します。'
        page = improve.Page('<title>AIによる業務の仕組み化｜明石 | senpai-lab</title><main>' + quote + '</main>')
        proposal = {'decision': 'apply', 'title': '明石のAIによる業務の仕組み化',
                    'description': '仕事の流れを確認して中小企業の課題に合わせた設計を行う業務支援です。', 'quote': quote, 'cta': ''}
        for description in ('必ず成果が得られる業務を企業向けに設計して支援する仕組みを提供します。',
                            '相談料100円で中小企業の仕事の流れを確認し設計する支援を提供します。'):
            with self.assertRaises(ValueError):
                improve.validate({**proposal, 'description': description}, page, '/services/workflows/', 'aio')


if __name__ == '__main__':
    unittest.main()
