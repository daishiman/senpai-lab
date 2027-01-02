from datetime import datetime
import importlib.util
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('run_daily_review', Path(__file__).with_name('run-daily-review.py'))
daily = importlib.util.module_from_spec(spec)
spec.loader.exec_module(daily)
JST, write_json = daily.JST, daily.write_json
DAY = datetime(2026, 12, 28, tzinfo=JST)
REVIEW = ['prepare', 'evaluate-7', 'recover']


class RunDailyReviewTest(unittest.TestCase):
    """main() を通して確かめる。外部プロセスの代わりに、呼んだ順番と、そのとき排他を持っていたかを残す。"""

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.history = self.root / 'history'
        self.private = self.root / 'private'
        self.calls, self.held, self.codes, self.after = [], {}, {}, {}
        self.version = 'a'
        self.citations = self.enterContext(patch('ai_citation.collect', return_value=False))
        for name, value in (('HISTORY', self.history), ('PRIVATE', self.private), ('run', self.fake_run),
                            ('notify', lambda text: None), ('revision', lambda root: self.version)):
            self.enterContext(patch.object(daily, name, value))

    def evaluated(self, value, name='status.json', day=DAY):
        path = daily.cycle_folder(self.history, day.date(), 7) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, value)

    def busy(self, folder, name):
        try:
            daily.acquire(folder, 0, name).close()
        except BlockingIOError:
            return True
        return False

    def fake_run(self, command):
        name = f'evaluate-{command[-1]}' if '--slot' in command else {'--prepare': 'prepare', '--recover-only': 'recover'}.get(command[-1], 'restart')
        self.calls.append(name)
        self.held[name] = self.busy(self.private / 'search-cycle', 'scheduler.lock'), self.busy(self.private, 'run.lock')
        if self.after.get(name):
            self.after[name].pop(0)()
        return self.codes.get(name, 0)

    def main(self, hour, minute=0, day=DAY):
        self.calls.clear()
        with patch.object(daily, 'datetime', wraps=datetime) as clock, patch.object(daily, 'refresh_progress') as self.refresh, \
                patch.object(daily, 'notify_owner'), patch('sys.argv', ['run-daily-review']):
            clock.now.return_value = day.replace(hour=hour, minute=minute)
            return daily.main()

    def test_review_evaluates_then_resumes_publication_without_searching(self):
        self.assertEqual(self.main(7, 30), 0)
        self.assertEqual(self.calls, REVIEW)
        # 台帳は、評価の後と公開の確認の後に合わせる。
        self.assertEqual([call.kwargs['extra'] for call in self.refresh.call_args_list], [{}, {}])

    def test_nothing_is_evaluated_before_the_review_time(self):
        self.assertEqual(self.main(7, 29), 0)
        self.assertEqual(self.calls, ['prepare', 'recover'])
        self.citations.assert_not_called()

    def test_citations_run_after_review_without_the_collection_lock(self):
        def collect(history):
            self.assertEqual(history, self.history)
            self.calls.append('citations')
            self.assertTrue(self.busy(self.private / 'search-cycle', 'scheduler.lock'))
            self.assertFalse(self.busy(self.private, 'run.lock'))
            return True

        def sync(*args):
            self.assertTrue(self.busy(self.private, 'run.lock'))
            self.calls.append('sync')
            return {}, True

        self.citations.side_effect = collect
        with patch.object(daily, 'sync_dashboard', side_effect=sync) as dashboard:
            self.assertEqual(self.main(7, 30), 0)
            self.assertEqual(self.calls, ['prepare', 'evaluate-7', 'citations', 'sync', 'recover'])
            self.evaluated({'status': 'updated'})
            self.citations.side_effect = None
            for hour, minute in daily.RETRY_TIMES:
                self.assertEqual(self.main(hour, minute), 0)
                self.assertEqual(self.calls, ['prepare', 'recover'])
            self.assertEqual(self.citations.call_count, 1 + len(daily.RETRY_TIMES))
            dashboard.assert_called_once()

    def test_retry_syncs_saved_citations_once_after_interruption(self):
        path = self.history / 'ai-citation/latest.json'
        path.parent.mkdir(parents=True)
        write_json(path, {'updated_at': DAY.replace(hour=8).isoformat()})
        previous = {'status': '成功', 'date': DAY.isoformat()}
        with patch.object(daily, 'latest_sync', return_value=previous), patch.object(daily, 'resume_if_due', return_value=False), \
                patch.object(daily, 'sync_dashboard', return_value=({}, True)) as dashboard:
            self.assertEqual(self.main(*daily.RETRY_TIMES[0]), 0)
            previous['date'] = DAY.replace(hour=13).isoformat()
            self.assertEqual(self.main(*daily.RETRY_TIMES[1]), 0)
            dashboard.assert_called_once()

    def test_retry_syncs_completed_ranks_once_after_interruption(self):
        self.evaluated({'status':'updated'})
        path = self.history / 'organic-ranks/latest.json'
        path.parent.mkdir(parents=True)
        write_json(path, {'current': {'day':DAY.date().isoformat(), 'provider':'brightdata', 'status':'ok',
                                      'used':4, 'quota':4, 'checked':4}})
        saved = DAY.replace(hour=8).timestamp()
        os.utime(path, (saved, saved))
        previous = {'status':'成功', 'date':DAY.isoformat()}
        with patch.object(daily, 'latest_sync', return_value=previous), patch('free_rank.collect') as collect, \
                patch.object(daily, 'sync_dashboard', return_value=({}, True)) as dashboard:
            self.assertEqual(self.main(*daily.RETRY_TIMES[0]), 0)
            self.assertEqual(self.calls, ['prepare', 'recover'])
            dashboard.assert_called_once()
            previous['date'] = DAY.replace(hour=13).isoformat()
            self.assertEqual(self.main(*daily.RETRY_TIMES[1]), 0)
            dashboard.assert_called_once()
            collect.assert_not_called()

    def test_failed_citations_or_sync_do_not_stop_publication(self):
        self.citations.side_effect = [ValueError('非公開'), True, True]
        with patch.object(daily, 'resume_if_due', return_value=False) as ranks, \
                patch.object(daily, 'sync_dashboard', side_effect=[BlockingIOError(), ({}, False)]):
            for hour, minute in daily.RETRY_TIMES[:3]:
                self.assertEqual(self.main(hour, minute), 1)
                self.assertEqual(self.calls, REVIEW)
                self.assertEqual(self.refresh.call_count, 2)
        self.assertEqual(ranks.call_count, 3)

    def test_the_day_the_search_stopped_continues_its_last_round(self):
        self.main(15, 30, DAY.replace(day=26))
        self.assertEqual(self.calls, ['prepare', 'evaluate-13', 'recover'])

    def test_resumes_pending_api_batch_after_completed_review_and_syncs_only_on_progress(self):
        self.evaluated({'status':'done'})
        with patch.object(daily, 'resume_if_due', side_effect=[True, False]) as retry, patch.object(daily,'sync_dashboard',return_value=({},True)) as sync:
            self.assertEqual(self.main(12,30),0)
            self.assertEqual(self.main(15,30),0)
            self.assertEqual(retry.call_count,2)
            sync.assert_called_once()
            self.assertEqual(sync.call_args.args[1], self.history)

    def test_syncs_a_recorded_stop_even_if_the_api_did_not_run(self):
        def stop(*args):
            (self.history / 'organic-ranks').mkdir(parents=True)
            write_json(self.history / 'organic-ranks/latest.json', {'status':'blocked'})
            return False
        with patch.object(daily, 'resume_if_due',side_effect=stop), patch.object(daily,'sync_dashboard',return_value=({},True)) as sync:
            self.assertEqual(self.main(12,30),0)
            sync.assert_called_once()

    def test_failed_upload_can_recover_without_resending_after_review(self):
        self.evaluated({'status':'done'})
        order = []
        def observe(*args):
            order.append(list(self.calls))
            return len(order)==1
        with patch.object(daily,'resume_if_due',side_effect=observe), \
                patch.object(daily,'latest_sync',side_effect=[{}, {'status':'失敗'}, {'status':'成功'}]), \
                patch.object(daily,'sync_dashboard',side_effect=[({},False),({},True)]) as sync:
            self.assertEqual(self.main(12,30),1)
            self.assertEqual(self.main(15,30),0)
            self.assertEqual(self.main(18,30),0)
        self.assertEqual(order,[['prepare']]*3)
        self.assertEqual(sync.call_count,2)

    def test_publication_checks_wait_outside_the_lock(self):
        self.main(7, 30)
        self.assertEqual([self.held[name][0] for name in REVIEW], [True, True, False])
        # 共通ロックは子の処理が取る。親が持ったまま呼ぶと、子がいつまでも始まらない。
        self.assertFalse(any(run_lock for _, run_lock in self.held.values()))

    def test_new_version_restarts_before_the_review_begins(self):
        self.after['prepare'] = [lambda: setattr(self, 'version', 'b')]
        self.codes['restart'] = 3
        self.assertEqual(self.main(7, 30), 3)
        self.assertEqual(self.calls, ['prepare', 'restart'])
        self.assertEqual(self.held['restart'], (False, False))

    def test_unprepared_workspace_still_evaluates_and_reports_the_failure(self):
        self.codes['prepare'] = 1
        self.assertEqual(self.main(7, 30), 1)
        self.assertEqual(self.calls, REVIEW)

    def test_failed_evaluation_is_retried_but_a_conclusion_is_not_repeated(self):
        self.evaluated({'status': 'failed'})
        self.codes['evaluate-7'] = 1
        attempts = 0
        for hour, minute in ((7, 30), *daily.RETRY_TIMES, (22, 0)):
            self.main(hour, minute)
            attempts += self.calls.count('evaluate-7')
        self.assertEqual(attempts, daily.MAX_ATTEMPTS)
        for status in daily.DONE:
            with self.subTest(status=status):
                self.evaluated({'status': status})
                self.evaluated({'count': 0}, 'scheduler.json')
                self.main(12, 30)
                self.assertEqual(self.calls, ['prepare', 'recover'])

    def test_attempt_count_keeps_the_versions_recorded_during_the_evaluation(self):
        self.after['evaluate-7'] = [lambda: self.evaluated({'revisions': [{'revision': 'a'}]}, 'scheduler.json')]
        self.main(7, 30)
        saved = daily.read_json(daily.cycle_folder(self.history, DAY.date(), 7) / 'scheduler.json')
        self.assertEqual((saved['count'], saved['revisions']), (1, [{'revision': 'a'}]))

    def test_busy_lock_is_not_counted_as_an_attempt(self):
        self.codes['evaluate-7'] = 75
        self.assertEqual(self.main(7, 30), 1)
        self.assertFalse((daily.cycle_folder(self.history, DAY.date(), 7) / 'scheduler.json').exists())

    def test_owner_confirmation_waits_without_using_attempts(self):
        self.evaluated({'status': 'pending', 'interview_id': 'x'})
        for status, calls in (('pending', ['prepare', 'recover']), ('approved', REVIEW)):
            with self.subTest(status=status), patch.object(daily, 'list_requests', return_value=[{'id': 'x', 'status': status}]):
                self.main(12, 30)
                self.assertEqual(self.calls, calls)

    def test_overlapping_scheduler_exits_without_touching_records(self):
        with daily.acquire(self.private / 'search-cycle', 0, 'scheduler.lock'), patch.object(daily, 'patience', return_value=0):
            self.assertEqual(self.main(12, 30), 75)
        self.assertEqual(self.calls, [])

    def test_last_ledger_update_yields_to_a_running_collection(self):
        lock = []
        self.addCleanup(lambda: [handle.close() for handle in lock])
        self.after['recover'] = [lambda: lock.append(daily.acquire(self.private))]
        self.assertEqual(self.main(7, 30), 0)
        self.assertEqual(self.refresh.call_count, 1)

    def test_children_run_from_the_same_copy(self):
        self.assertEqual(daily.PUBLISHER[1], str(daily.ROOT / 'tools/publishing/run-weekly-scheduled.py'))


class ChildProcessTest(unittest.TestCase):
    def test_child_runs_in_the_copy_and_returns_its_code(self):
        with patch.object(daily.subprocess, 'run') as run:
            run.return_value.returncode = 75
            self.assertEqual(daily.run(['x']), 75)
        self.assertEqual(run.call_args.kwargs['cwd'], daily.ROOT)


if __name__ == '__main__':
    unittest.main()
