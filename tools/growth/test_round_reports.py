from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from search_rounds import observed_rank
import round_reports
from knowledge import save

DAY = date(2026, 12, 25)


def row(day, slot, provider, identifier, hit, position=None):
    return {'date': day, 'slot': slot, 'provider': provider, 'id': identifier, 'hit': hit,
            'kind': 'ai' if provider.endswith('-web') else 'web', 'position': position}


def run(slot, day='2026-12-25', finished='2026-12-25T07:30:00+09:00', **planned):
    return {'date': day, 'slot': slot, 'status': 'ok', 'finished_at': finished,
            'providers': [{'provider': name.replace('_', '-'), 'planned': count} for name, count in planned.items()]}


class RoundReportsTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.history = Path(tmp.name)

    def decide(self, day, slot, **entry):
        save(self.history / f'search-cycle/{day}/rounds/{slot:02d}/status.json', {'slot': slot, 'finished_at': f'{day}T{slot + 1:02d}:00:00+09:00', **entry})

    def build(self, runs=(), rows=()):
        return round_reports.build(self.history, DAY, list(runs), list(rows), rank=observed_rank)

    def test_results_compare_only_the_same_provider_and_query_with_the_previous_round(self):
        yesterday = '2026-12-24'
        rows = [row(yesterday, 13, 'google', 'A', True, 1), row(yesterday, 19, 'google', 'A', True, 5), row(yesterday, 19, 'google', 'B', False),
                row(yesterday, 19, 'google', 'C', True, 2), row(yesterday, 19, 'google-local', 'D', True, 1), row(yesterday, 19, 'google', 'E', True, 3),
                row('2026-12-25', 7, 'google', 'A', True, 2), row('2026-12-25', 7, 'google', 'B', True, 1), row('2026-12-25', 7, 'google', 'C', False),
                row('2026-12-25', 7, 'google', 'D', False), row('2026-12-25', 7, 'google', 'E', True, None), row('2026-12-25', 19, 'google', 'A', True, 9)]
        report = self.build([run(7, google=6, google_local=4, chatgpt_web=0)], rows)[0]
        self.assertEqual(report['results'], [
            {'group': 'google', 'planned': 6, 'observed': 5, 'hits': 3, 'first': 1, 'compared': 4, 'gained': 1, 'lost': 1, 'up': 1, 'down': 0},
            {'group': 'google-local', 'planned': 4, 'observed': 0, 'hits': None, 'first': None, 'compared': 0, 'gained': 0, 'lost': 0, 'up': 0, 'down': 0}])
        self.assertEqual(report['policy'], ['この回の評価が終わると、方針を表示する。', 'この回で取得できなかった分は、掲載なしと数えない。'])
        self.assertIsNone(report['status'])

    def test_answers_seen_while_signed_in_are_counted_but_never_compared(self):
        signed_out = {'search_context': {'account': 'signed-out'}}
        before = {**run(19, day='2026-12-24', chatgpt_web=1), 'finished_at': '2026-12-24T20:00:00+09:00'}
        rows = [row('2026-12-24', 19, 'chatgpt-web', 'A', True), {**row('2026-12-25', 7, 'chatgpt-web', 'A', False), **signed_out},
                {**row('2026-12-25', 13, 'chatgpt-web', 'A', True), **signed_out}]
        noon, morning, evening = self.build([before, run(7, chatgpt_web=1), run(13, chatgpt_web=1)], rows)
        self.assertEqual([(r['date'], r['results'][0]['observed'], r['results'][0]['compared'], r['results'][0]['gained']) for r in (evening, morning, noon)],
                         [('2026-12-24', 1, 0, 0), ('2026-12-25', 1, 0, 0), ('2026-12-25', 1, 1, 1)])

    def test_policy_follows_the_recorded_decision(self):
        self.decide(DAY, 7, status='updated', detail='反映', path='/services/', next_evaluation='2027-01-15', release={'status': 'submitted', 'detail': '送信済み'})
        self.decide(DAY, 13, status='skipped', detail='見送り', path='/', recommendation_id='aio-Q308')
        self.decide(DAY, 19, status='skipped', detail='候補なし')
        save(self.history / 'improvements/2026-12-25-19/candidates.json', {'candidates': [
            {'id': 'a', 'blocked': 'recent', 'until': '2026-12-28'}, {'id': 'b', 'blocked': 'recent', 'until': '2026-12-27'}, {'id': 'c', 'blocked': None}]})
        evening, noon, morning = self.build([run(13, finished='2026-12-25T15:00:00+09:00', bing=1)])
        self.assertIn('2027-01-15 に効果を確かめる', morning['policy'][0])
        self.assertIn('公開が終わったことを確認できていない', morning['policy'][1])
        self.assertIn('トップページ は変更せずに観測を続ける', noon['policy'][0])
        self.assertTrue(noon['results_after_decision'])
        self.assertEqual(len(evening['policy']), 1)
        self.assertRegex(evening['policy'][0], '更新直後の待ち：2件。最も早いもので2026-12-27から')
        # 止める前の回だけに残る理由も、表示名のまま読める。
        save(self.history / 'improvements/2026-12-25-19/candidates.json', {'candidates': [{'id': 'd', 'blocked': 'brand-source-check'}]})
        self.assertRegex(self.build()[0]['policy'][0], '^指名回答と公式情報を照合する：1件。')
        # 公開が終わると、判断時の写しではなく最新の公開記録で方針と表示が変わる。
        save(self.history / 'releases/2026-12-25-07-daily.json', {'status': 'published', 'detail': '本番と照合済み', 'verified_at': '2026-12-25T07:40:00+09:00'})
        morning = self.build()[-1]
        self.assertEqual((morning['release'], len(morning['policy'])), ({'status': 'published', 'detail': '本番と照合済み'}, 1))
        self.assertEqual(morning['publication']['label'], '本番確認済み')
        save(self.history / 'releases/2026-12-25-07-daily.json', {'status': 'pending', 'resolution': {'status': 'no_unpublished_changes'}})
        self.assertEqual(self.build()[-1]['policy'], ['/services/ の変更は公開せずに終えた。次の回で候補を選び直す。'])

    def test_change_without_numbers_ends_when_the_page_is_confirmed(self):
        def policy(scope, **release):
            save(self.history / 'improvements/2026-12-25-07/status.json', {'status': 'updated', 'baseline': {'scope': scope}})
            save(self.history / 'releases/2026-12-25-07-daily.json', release)
            return self.build()[0]['policy']
        self.decide(DAY, 7, status='updated', path='/services/', next_evaluation='2027-01-15')
        verified = {'status': 'published', 'verified_at': '2026-12-25T07:40:00+09:00'}
        for scope in ('top-page', 'editorial', 'rereview'):
            with self.subTest(scope=scope):
                self.assertEqual(policy(scope, **verified), ['/services/ への掲載を確かめた。この変更の確認はここで終え、公開前後28日の表示とクリックは参考として1回だけ比べる。'])
                waiting = policy(scope, status='submitted')
                self.assertEqual(waiting[0], '/services/ への掲載を確かめたら、この変更の確認を終える。公開前後28日の表示とクリックは参考として1回だけ比べる。')
                self.assertIn('公開が終わったことを確認できていない', waiting[1])
                self.assertIn('公開せずに終えた', policy(scope, status='pending', resolution={'status': 'no_unpublished_changes'})[0])
        # 公開確認後の検索は、太平洋時間の12月24日を基準にページ比較と同じ日に測る。
        self.assertIn('2027-01-25 に効果を確かめる', policy('overall', **verified)[0])
        self.assertIn('2027-01-15 に効果を確かめる', policy('ga4', **verified)[0])

    def test_unfinished_decisions_say_what_resumes(self):
        for slot, entry, expected in ((7, {'status': 'pending', 'interview_id': 'x'}, '本人の確認後'), (13, {'status': 'pending'}, '足りない記録'), (19, {'status': 'failed'}, '次の実行でやり直す')):
            self.decide(DAY, slot, **entry)
            self.assertIn(expected, self.build()[0]['policy'][0])

    def test_history_keeps_seven_days_including_single_daily_decisions(self):
        for day in ('2026-12-18', '2026-12-19', '2026-12-23'):
            save(self.history / f'search-cycle/{day}/status.json', {'status': 'skipped', 'detail': day})
        self.decide('2026-12-24', 19, status='skipped', detail='前日')
        reports = self.build([run(13, day='2026-12-23', google=1)])
        self.assertEqual([(r['date'], r['slot'], r['results']) for r in reports], [('2026-12-24', 19, []), ('2026-12-23', None, []), ('2026-12-19', None, [])])

    def test_current_results_use_the_last_round_each_provider_was_read(self):
        def seen(day, slot, provider, query, hit, position=None):
            return {**row(day, slot, provider, query, hit, position), 'query': query}
        runs = [run(13, day='2026-12-24', google_local=2, bing=1, chatgpt_web=2), run(19, day='2026-12-24', google=2, chatgpt_web=1),
                run(7, google=2, google_local=1, chatgpt_web=1), {**run(13, google_local=2), 'status': 'running'}, run(7, day='2026-12-18', copilot_web=1)]
        rows = [seen('2026-12-24', 13, 'google-local', 'A', True, 1), seen('2026-12-24', 13, 'google-local', 'B', False),
                seen('2026-12-24', 19, 'google', 'A', False), seen('2026-12-25', 7, 'google', 'A', True, 3), seen('2026-12-25', 7, 'google', 'B', False),
                seen('2026-12-25', 13, 'google-local', 'A', False), seen('2026-12-25', 7, 'chatgpt-web', 'Q', True), seen('2026-12-18', 7, 'copilot-web', 'Q', True)]
        results = {r['group']: r for r in round_reports.current(DAY, runs, rows, rank=observed_rank)}
        self.assertEqual(set(results), {'google', 'google-local', 'bing', 'chatgpt-web'})
        google, local = results['google'], results['google-local']
        self.assertEqual((google['date'], google['slot'], google['hits'], google['gained'], google['missed_since']), ('2026-12-25', 7, 1, 1, False))
        self.assertEqual((google['found'], google['absent']), ([{'text': 'A', 'rank': 3}], ['B']))
        # 朝は取得できず、昼は実行中。最後に取れた前日の回を示し、その後が欠けていることを残す。
        self.assertEqual((local['date'], local['slot'], local['hits'], local['missed_since']), ('2026-12-24', 13, 1, True))
        self.assertEqual((results['bing']['observed'], results['bing']['hits'], results['bing']['missed_since']), (0, None, False))
        self.assertEqual(results['chatgpt-web']['found'], [{'text': 'Q', 'rank': None}])

    def test_answers_with_unknown_destinations_are_not_counted_as_unlisted(self):
        def seen(day, query, hit, citation):
            return {**row(day, 7, 'google-ai-mode', query, hit), 'query': query, 'kind': 'ai', 'quality': {'citation': citation}}
        rows = [seen('2026-12-24', 'A', True, True), seen('2026-12-24', 'B', False, None), seen('2026-12-24', 'C', True, True),
                seen('2026-12-25', 'A', False, None), seen('2026-12-25', 'B', True, True), seen('2026-12-25', 'C', False, False)]
        result = {r['group']: r for r in round_reports.current(DAY, [run(7, google_ai_mode=3)], rows, rank=observed_rank)}['google-ai-mode']
        self.assertEqual((result['observed'], result['hits'], result['unclear'], result['absent']), (3, 1, 1, ['C']))
        self.assertEqual((result['compared'], result['gained'], result['lost']), (1, 0, 1))


if __name__ == '__main__':
    unittest.main()
