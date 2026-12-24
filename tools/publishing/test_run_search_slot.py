from datetime import datetime, timedelta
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
DONE = {'status': 'ok', 'login_comparison_queries': []}


class RunSearchSlotTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.history = self.root / 'history'
        self.site = self.root / 'daily-site'
        self.script = self.site / 'tools/publishing/run-weekly-scheduled.py'
        self.script.parent.mkdir(parents=True)
        self.script.write_text("add_argument('--slot')")
        self.calls, self.codes, self.after = [], {}, {}
        for name, value in (('HISTORY', self.history), ('run', self.fake_run), ('notify', lambda text: None)):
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

    def fake_run(self, command, cwd):
        name = ('observe-retry' if '--retry-missing' in command else 'observe') if 'search-round' in command else \
            'recover' if '--recover-only' in command else f'evaluate-{command[-1]}' if '--slot' in command else 'legacy'
        self.calls.append(name)
        if self.after.get(name):
            self.after[name].pop(0)()
        return self.codes.get(name, 0)

    def process(self, hour, minute=0, **kwargs):
        now = DAY.replace(hour=hour, minute=minute)
        with patch.object(slot, 'datetime', wraps=datetime) as clock, patch.object(slot, 'refresh_progress') as refresh, \
                patch.object(slot, 'notify_owner'):
            clock.now.return_value = now
            code = slot.process(now, self.site, **kwargs)
        self.extra = refresh.call_args.kwargs['extra']
        return code

    def test_each_round_observes_evaluates_then_resumes_publication(self):
        self.after['observe'] = [lambda: self.observed(7, DONE)]
        self.assertEqual(self.process(7), 0)
        self.assertEqual(self.calls, ['observe', 'evaluate-7', 'recover'])
        self.assertEqual(self.extra, {})

    def test_transient_failure_is_retried_once_before_evaluation(self):
        partial = {**DONE, 'status': 'partial', 'failures': {'grok-Q101': '制限時間内に完了しません'}}
        self.after['observe'] = [lambda: self.observed(7, partial)]
        self.process(7)
        self.assertEqual(self.calls, ['observe', 'observe-retry', 'evaluate-7', 'recover'])

    def test_login_failure_is_not_retried_but_the_rest_is_still_evaluated(self):
        self.observed(7, {**DONE, 'status': 'partial', 'failures': {'google-ai-mode': 'ログインが必要です'}})
        self.process(7, 30)
        self.assertEqual(self.calls, ['evaluate-7', 'recover'])

    def test_interrupted_round_resumes_and_attempts_are_capped(self):
        self.assertTrue(slot.observation_needed({'status': 'running', 'attempt_count': 2, **{'login_comparison_queries': []}}, DAY.date()))
        self.assertFalse(slot.observation_needed({'status': 'running', 'attempt_count': 3}, DAY.date()))
        self.assertFalse(slot.observation_needed(DONE, DAY.date()))

    def test_failed_evaluation_is_retried_but_a_conclusion_is_not_repeated(self):
        self.observed(7, DONE)
        self.evaluated(7, {'status': 'failed'})
        self.codes['evaluate-7'] = 1
        for _ in range(4):
            self.process(8, 30)
        self.assertEqual(self.calls.count('evaluate-7'), 3)
        for status in slot.CONCLUDED:
            self.calls.clear()
            self.evaluated(7, {'status': status})
            self.evaluated(7, {'count': 0}, 'scheduler.json')
            self.process(8, 30)
            self.assertEqual(self.calls, ['recover'])

    def test_busy_lock_is_not_counted_as_an_attempt(self):
        self.observed(7, DONE)
        self.codes['evaluate-7'] = 75
        self.assertEqual(self.process(8, 30), 1)
        self.assertFalse((slot.cycle_folder(self.history, DAY.date(), 7) / 'scheduler.json').exists())

    def test_owner_confirmation_waits_without_using_attempts(self):
        self.observed(7, DONE)
        self.evaluated(7, {'status': 'pending', 'interview_id': 'x'})
        with patch.object(slot, 'list_requests', return_value=[{'id': 'x', 'status': 'pending'}]):
            self.process(8, 30)
        self.assertEqual(self.calls, ['recover'])
        with patch.object(slot, 'list_requests', return_value=[{'id': 'x', 'status': 'approved'}]):
            self.process(9, 30)
        self.assertEqual(self.calls, ['recover', 'evaluate-7', 'recover'])

    def test_nothing_starts_just_before_the_next_round_or_before_the_first(self):
        for hour, minute in ((12, 30), (12, 45), (6, 30)):
            self.calls.clear()
            self.process(hour, minute)
            self.assertEqual(self.calls, ['recover'])
        self.process(12, 29)
        self.assertIn('observe', self.calls)

    def test_only_the_latest_round_is_observed(self):
        self.after['observe'] = [lambda: self.observed(13, DONE)]
        self.process(13, 30)
        self.assertFalse((slot.folder_for(self.history, DAY.date(), 7) / 'status.json').exists())
        self.assertIn('evaluate-13', self.calls)

    def test_unobserved_round_is_never_evaluated(self):
        self.codes['observe'] = 75
        self.assertEqual(self.process(7), 1)
        self.assertEqual(self.calls, ['observe', 'recover'])

    def test_old_publication_copy_keeps_the_evening_improvement_and_reports_the_gap(self):
        self.script.write_text('')
        self.observed(19, DONE)
        self.process(19, 30)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.extra['deploy']['owner'], 'owner')
        self.process(21, 30, evening=True)
        self.assertEqual(self.calls, ['legacy'])
        # 夜の実行で公開用コピーが新版に追いついたら、未反映の項目を消す。
        self.calls.clear()
        self.after['legacy'] = [lambda: self.script.write_text("'--slot'")]
        self.process(21, 30, evening=True)
        self.assertEqual(self.extra, {})

    def test_overlapping_scheduler_exits_without_touching_records(self):
        with patch.object(slot, 'PRIVATE', self.root / 'private'), patch.object(slot, 'process') as process, \
                patch('sys.argv', ['run-search-slot', '--publication-repo', str(self.site)]), \
                patch.object(slot.fcntl, 'flock', side_effect=BlockingIOError):
            self.assertEqual(slot.main(), 75)
            process.assert_not_called()


if __name__ == '__main__':
    unittest.main()
