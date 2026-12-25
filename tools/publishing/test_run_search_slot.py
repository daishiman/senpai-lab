from datetime import datetime
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('run_search_slot', Path(__file__).with_name('run-search-slot.py'))
slot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(slot)
JST, write_json = slot.JST, slot.write_json
DAY = datetime(2026, 12, 24, tzinfo=JST)
DONE = {'status': 'ok'}
ROUND = ['prepare', 'observe', 'evaluate-7', 'recover']


class RunSearchSlotTest(unittest.TestCase):
    """main() を通して確かめる。外部プロセスの代わりに、呼んだ順番と、そのとき検索の排他を持っていたかを残す。"""

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.history = self.root / 'history'
        self.private = self.root / 'private'
        self.calls, self.held, self.codes, self.after = [], {}, {}, {}
        self.version = 'a'
        for name, value in (('HISTORY', self.history), ('PRIVATE', self.private), ('run', self.fake_run),
                            ('notify', lambda text: None), ('revision', lambda root: self.version)):
            patcher = patch.object(slot, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def put(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, value)

    def observed(self, hour, value):
        self.put(slot.folder_for(self.history, DAY.date(), hour) / 'status.json', value)

    def evaluated(self, hour, value, name='status.json'):
        self.put(slot.cycle_folder(self.history, DAY.date(), hour) / name, value)

    def busy(self, folder, name):
        try:
            slot.acquire(folder, 0, name).close()
        except BlockingIOError:
            return True
        return False

    def fake_run(self, command):
        if 'search-round' in command:
            name = 'observe-retry' if '--retry-missing' in command else 'observe'
        elif '--slot' in command:
            name = f'evaluate-{command[-1]}'
        else:
            name = {'--prepare': 'prepare', '--recover-only': 'recover'}.get(command[-1], 'restart')
        self.calls.append(name)
        self.held[name] = self.busy(self.private / 'search-cycle', 'scheduler.lock'), self.busy(self.private, 'run.lock')
        if self.after.get(name):
            self.after[name].pop(0)()
        return self.codes.get(name, 0)

    def main(self, hour, minute=0):
        self.calls.clear()
        with patch.object(slot, 'datetime', wraps=datetime) as clock, patch.object(slot, 'refresh_progress') as self.refresh, \
                patch.object(slot, 'notify_owner'), patch('sys.argv', ['run-search-slot']):
            clock.now.return_value = DAY.replace(hour=hour, minute=minute)
            return slot.main()

    def test_each_round_observes_evaluates_then_resumes_publication(self):
        self.after['observe'] = [lambda: self.observed(7, DONE)]
        self.assertEqual(self.main(7), 0)
        self.assertEqual(self.calls, ROUND)
        # 台帳は、評価の後と公開の確認の後に合わせる。
        self.assertEqual([call.kwargs['extra'] for call in self.refresh.call_args_list], [{}, {}])

    def test_publication_checks_wait_outside_the_search_lock(self):
        self.after['observe'] = [lambda: self.observed(7, DONE)]
        self.main(7)
        self.assertEqual([self.held[name][0] for name in ROUND], [True, True, True, False])
        # 共通ロックは子の処理が取る。親が持ったまま呼ぶと、子がいつまでも始まらない。
        self.assertFalse(any(run_lock for _, run_lock in self.held.values()))

    def test_next_round_starts_while_the_previous_publication_is_still_waiting(self):
        self.observed(7, DONE)
        self.evaluated(7, {'status': 'updated'})
        self.after['recover'] = [lambda: self.after_recover.append((self.main(13), list(self.calls)))]
        self.after['observe'] = [lambda: self.observed(13, DONE)]
        self.after_recover = []
        self.main(12, 0)
        self.assertEqual(self.after_recover, [(0, ['prepare', 'observe', 'evaluate-13', 'recover'])])

    def test_new_version_restarts_before_the_search_begins(self):
        self.after['prepare'] = [lambda: setattr(self, 'version', 'b')]
        self.codes['restart'] = 3
        self.assertEqual(self.main(7), 3)
        self.assertEqual(self.calls, ['prepare', 'restart'])
        self.assertEqual(self.held['restart'], (False, False))

    def test_unprepared_workspace_still_observes_and_reports_the_failure(self):
        self.codes['prepare'] = 1
        self.after['observe'] = [lambda: self.observed(7, DONE)]
        self.assertEqual(self.main(7), 1)
        self.assertEqual(self.calls, ROUND)

    def test_transient_failure_is_retried_once_before_evaluation(self):
        partial = {**DONE, 'status': 'partial', 'failures': {'grok-Q101': '制限時間内に完了しません'}}
        self.after['observe'] = [lambda: self.observed(7, partial)]
        self.main(7)
        self.assertEqual(self.calls, ['prepare', 'observe', 'observe-retry', 'evaluate-7', 'recover'])

    def test_closed_chrome_waits_for_the_next_retry_without_using_attempts(self):
        closed = {'status': 'partial', 'attempt_count': 0, 'failures': {'bing': '接続を確認できません'}}
        self.after['observe'] = [lambda: self.observed(7, closed)]
        self.main(7)
        self.assertEqual(self.calls, ROUND)
        # Chromeが閉じている間は、何度目の実行機会でも1回ずつ試す。開いたら続きから取得する。
        for hour in (7, 8, 9, 10):
            self.main(hour, 30)
            self.assertEqual(self.calls.count('observe-retry'), 1)
        self.after['observe-retry'] = [lambda: self.observed(7, {**DONE, 'attempt_count': 1})]
        self.main(11, 30)
        self.main(12, 0)
        self.assertEqual(self.calls.count('observe-retry'), 0)

    def test_login_failure_is_not_retried_but_the_rest_is_still_evaluated(self):
        self.observed(7, {**DONE, 'status': 'partial', 'failures': {'google-ai-mode': 'ログインが必要です'}})
        self.main(7, 30)
        self.assertEqual(self.calls, ['prepare', 'evaluate-7', 'recover'])

    def interrupted(self, *, attempts, answered):
        """Bingの2語を予定し、answered の語だけ取れたまま止まった回。"""
        import search_rounds
        words = {key: search_rounds.web_catalog()[key]['検索語'] for key in ('S203', 'S135')}
        self.observed(7, {'status': 'running', 'attempt_count': attempts, 'origin': slot.ORIGIN, 'date': str(DAY.date()), 'slot': 7,
                          'started_at': DAY.replace(hour=7).isoformat(), 'providers': [], 'questions': [], 'web_queries': list(words),
                          'web_provider_queries': {'bing': list(words)}})
        context = {'session': 'fresh-browser-context', 'account': 'signed-out', 'query_confirmed': True, 'initial_cookie_count': 0,
                   'cache_disabled': True, 'language_requested': 'ja', 'region_requested': 'jp', 'personalization': 'fresh-session'}
        folder = slot.folder_for(self.history, DAY.date(), 7)
        for key in answered:
            record = search_rounds.web_result(key, words[key], 'bing', [{'url': 'https://example.com/', 'title': '他社'}], slot.ORIGIN,
                                              DAY.replace(hour=7).isoformat())
            write_json(folder / f'bing-{key}.json', {**record, 'search_context': context})
        return folder / 'status.json'

    def test_interrupted_round_is_evaluated_with_what_was_obtained(self):
        status = self.interrupted(attempts=3, answered=['S203'])
        self.assertEqual(self.main(7, 30), 0)
        self.assertEqual(self.calls, ['prepare', 'evaluate-7', 'recover'])
        saved = slot.read(status)
        self.assertEqual((saved['status'], saved['missing']), ('partial', {'bing': ['S135']}))
        self.assertIn('1/2件', saved['detail'])

    def test_older_interrupted_round_is_settled_without_touching_the_one_to_retry(self):
        older = self.interrupted(attempts=1, answered=['S203'])
        self.observed(13, {'status': 'running', 'attempt_count': 1, 'origin': slot.ORIGIN, 'date': str(DAY.date()), 'slot': 13})
        self.main(13, 30)
        self.assertEqual(slot.read(older)['status'], 'partial')
        self.assertEqual(slot.read(slot.folder_for(self.history, DAY.date(), 13) / 'status.json')['status'], 'running')

    def test_interrupted_round_below_the_limit_is_searched_again(self):
        self.interrupted(attempts=2, answered=['S203'])
        self.after['observe-retry'] = [lambda: self.observed(7, DONE)]
        self.main(7, 30)
        self.assertEqual(self.calls, ['prepare', 'observe-retry', 'evaluate-7', 'recover'])
        self.assertFalse(slot.observation_needed(DONE))

    def test_failed_evaluation_is_retried_but_a_conclusion_is_not_repeated(self):
        self.observed(7, DONE)
        self.evaluated(7, {'status': 'failed'})
        self.codes['evaluate-7'] = 1
        attempts = 0
        for _ in range(4):
            self.main(8, 30)
            attempts += self.calls.count('evaluate-7')
        self.assertEqual(attempts, 3)
        for status in slot.DONE:
            self.evaluated(7, {'status': status})
            self.evaluated(7, {'count': 0}, 'scheduler.json')
            self.main(8, 30)
            self.assertEqual(self.calls, ['prepare', 'recover'])

    def test_attempt_count_keeps_the_versions_recorded_during_the_evaluation(self):
        self.observed(7, DONE)
        self.after['evaluate-7'] = [lambda: self.evaluated(7, {'revisions': [{'revision': 'a'}]}, 'scheduler.json')]
        self.main(8, 30)
        saved = slot.read(slot.cycle_folder(self.history, DAY.date(), 7) / 'scheduler.json')
        self.assertEqual((saved['count'], saved['revisions']), (1, [{'revision': 'a'}]))

    def test_busy_lock_is_not_counted_as_an_attempt(self):
        self.observed(7, DONE)
        self.codes['evaluate-7'] = 75
        self.assertEqual(self.main(8, 30), 1)
        self.assertFalse((slot.cycle_folder(self.history, DAY.date(), 7) / 'scheduler.json').exists())

    def test_owner_confirmation_waits_without_using_attempts(self):
        self.observed(7, DONE)
        self.evaluated(7, {'status': 'pending', 'interview_id': 'x'})
        with patch.object(slot, 'list_requests', return_value=[{'id': 'x', 'status': 'pending'}]):
            self.main(8, 30)
        self.assertEqual(self.calls, ['prepare', 'recover'])
        with patch.object(slot, 'list_requests', return_value=[{'id': 'x', 'status': 'approved'}]):
            self.main(9, 30)
        self.assertEqual(self.calls, ['prepare', 'evaluate-7', 'recover'])

    def test_nothing_starts_just_before_the_next_round_or_before_the_first(self):
        for hour, minute in ((12, 30), (12, 45), (6, 30)):
            self.main(hour, minute)
            self.assertEqual(self.calls, ['prepare', 'recover'])
        self.main(12, 29)
        self.assertIn('observe', self.calls)

    def test_only_the_latest_round_is_observed_until_the_last_retry_of_the_day(self):
        self.after['observe'] = [lambda: self.observed(13, DONE), lambda: self.observed(19, DONE)]
        self.main(13, 30)
        self.assertFalse((slot.folder_for(self.history, DAY.date(), 7) / 'status.json').exists())
        self.assertIn('evaluate-13', self.calls)
        # 21時30分も、ほかの時刻の取り直しと同じ処理を行う。
        self.main(21, 30)
        self.assertEqual(self.calls, ['prepare', 'observe', 'evaluate-19', 'recover'])

    def test_unobserved_round_is_never_evaluated(self):
        self.codes['observe'] = 75
        self.assertEqual(self.main(7), 1)
        self.assertEqual(self.calls, ['prepare', 'observe', 'recover'])

    def test_overlapping_scheduler_exits_without_touching_records(self):
        with slot.acquire(self.private / 'search-cycle', 0, 'scheduler.lock'):
            self.assertEqual(self.main(12, 45), 75)
        self.assertEqual(self.calls, [])

    def test_last_ledger_update_yields_to_a_running_search(self):
        lock = []
        self.addCleanup(lambda: [handle.close() for handle in lock])
        self.after['recover'] = [lambda: lock.append(slot.acquire(self.private))]
        self.assertEqual(self.main(12, 45), 0)
        self.assertEqual(self.refresh.call_count, 1)

    def test_children_run_from_the_same_copy(self):
        self.assertEqual(slot.RUNNER[1:], [str(slot.ROOT / 'plugins/senpai-lab-growth/scripts/run.py'), '--repo-root', str(slot.ROOT)])
        self.assertEqual(slot.PUBLISHER[1], str(slot.ROOT / 'tools/publishing/run-weekly-scheduled.py'))


class ChildProcessTest(unittest.TestCase):
    def test_child_runs_in_the_copy_and_returns_its_code(self):
        with patch.object(slot.subprocess, 'run') as run:
            run.return_value.returncode = 75
            self.assertEqual(slot.run(['x']), 75)
        self.assertEqual(run.call_args.kwargs['cwd'], slot.ROOT)


if __name__ == '__main__':
    unittest.main()
