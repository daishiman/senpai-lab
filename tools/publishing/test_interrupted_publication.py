"""公開の途中で止まった場合の再開を、実際のGitの作業場所と、本当に止めたプロセスで確かめる。"""
from contextlib import nullcontext
import fcntl
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import publish_data as publishing

spec = importlib.util.spec_from_file_location('scheduled_publication', Path(__file__).with_name('run-weekly-scheduled.py'))
weekly = importlib.util.module_from_spec(spec)
spec.loader.exec_module(weekly)
import open_items
import release
import search_cycle

# 指定した段階で、後片付けも例外処理も行わずにプロセスを終える。
CHILD = '''
import json, os, subprocess, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import publish_data as publishing
root, private, stage, file, updated = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], sys.argv[5], json.loads(sys.argv[6])
publishing.ROOT, publishing.PRIVATE = root, private
publishing.shutil.which = lambda name: None
def stop(*args, **kwargs):
    os._exit(9)
def build(command, **kwargs):
    if '--outDir' in command:
        staging = Path(command[command.index('--outDir') + 1])
        staging.mkdir()
        (staging / 'build-info.json').write_text(json.dumps(dict(sourceFingerprint='f')))
write = publishing.atomic_write
def write_and_stop(path, text):
    write(path, text)
    stop()
if stage == 'written':
    publishing.atomic_write = write_and_stop
publishing.subprocess.run = stop if stage == 'checking' else build
publishing.subprocess.check_output = lambda *args, **kwargs: 'f'
path = root / file
publishing.publish_data(path, json.loads(path.read_text()), updated, private / 'run')
stop()
'''


class InterruptedPublicationTest(unittest.TestCase):
    NAME = '2026-12-24-13'

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base, self.private = (Path(temp.name).resolve() / name for name in ('repo', 'private'))
        self.private.mkdir()
        self.seo = self.base / weekly.SEO_FILE
        self.seo.parent.mkdir(parents=True)
        self.original = '{\n  "/": {"title": "題名"}\n}\n'
        self.seo.write_text(self.original)
        (self.base / 'site/package.json').write_text('{"volta": {"node": "24", "npm": "11"}}')
        (self.base / '.gitignore').write_bytes((Path(__file__).resolve().parents[2] / '.gitignore').read_bytes())
        self.releases = self.base / 'knowledge/local/releases'
        self.releases.mkdir(parents=True)
        self.history = self.releases.parent
        for name, value in (('ROOT', self.base), ('PRIVATE', self.private), ('synchronize', lambda: None), ('prepare_pages', lambda: None)):
            self.enterContext(patch.object(weekly, name, value))
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.com')
        self.git('add', '.')
        self.git('commit', '-qm', 'Base')
        self.updated = {'/': {'title': '題名'}, '/services/': {'description': '仕事の流れを聞いて進めます。'}}

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.base, text=True).strip()

    def interrupt(self, stage):
        child = subprocess.run([sys.executable, '-B', '-c', CHILD, str(Path(publishing.__file__).parent), str(self.base), str(self.private), stage,
                                weekly.SEO_FILE, json.dumps(self.updated)], capture_output=True, text=True, timeout=30)
        self.assertEqual(child.returncode, 9, child.stderr)
        self.assertEqual(json.loads(self.seo.read_text()), self.updated)
        self.assertEqual(self.git('status', '--porcelain'), f'M {weekly.SEO_FILE}')

    def improvement(self, **fields):
        path = self.history / 'improvements' / self.NAME / 'status.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'status': 'updated', 'origin': weekly.ORIGIN, 'path': '/services/', 'slot': 13, 'before': None, 'after': self.updated['/services/'],
                                    'interview_id': 'a' * 64, 'interview_version': 'b', 'output_version': weekly.fingerprint(self.updated), **fields}))

    def blocked(self):
        now = weekly.datetime.now(weekly.JST)
        return next((row for row in open_items.update(self.history, now)['open'] if row['key'] == 'workspace'), None)

    def test_an_unreviewed_write_is_undone_and_evaluated_again_wherever_it_stopped(self):
        actual = subprocess.run
        for stage in ('written', 'checking', 'unrecorded'):
            with self.subTest(stage=stage):
                self.interrupt(stage)
                started = []

                def run(args, **kwargs):
                    if args[0] == 'git':
                        return actual(args, **kwargs)
                    # 評価を始める時点で、作業場所は元の版に戻っている。
                    started.append((args[-3:], self.seo.read_text(), self.git('status', '--porcelain')))
                with patch.object(weekly.subprocess, 'run', side_effect=run):
                    weekly.daily_publication(19)
                self.assertEqual(started, [(['search-improve', '--slot', '19'], self.original, '')])
                self.assertIsNone(self.blocked())
                self.assertEqual(self.git('log', '--format=%s'), 'Base')

    def test_a_reviewed_write_is_kept_and_committed(self):
        self.interrupt('unrecorded')
        self.improvement()
        weekly.resume_workspace(self.releases)
        record = json.loads((self.releases / f'{self.NAME}-daily.json').read_text())
        self.assertEqual(record['status'], 'awaiting_push')
        self.assertEqual(json.loads(self.git('show', f'{record["branch"]}:{weekly.SEO_FILE}')), self.updated)

    def test_other_changes_are_never_undone_and_stay_in_the_ledger_until_resolved(self):
        other = self.base / 'site/note.txt'
        record = self.private / publishing.PREPARING

        def edited():
            self.seo.write_text(self.seo.read_text() + ' ')

        def journal(**fields):
            record.write_text(json.dumps({**json.loads(record.read_text()), **fields}))
        cases = {'書きかけの後に人が編集': edited, '別のファイルも変更': lambda: other.write_text('人の作業'), '記録がない': record.unlink, '壊れた記録': lambda: record.write_text('{'),
                 '別の作業場所の記録': lambda: journal(checkout='/other'), '元の版が違う': lambda: journal(base='x'), '別のファイルの記録': lambda: journal(file='x.json')}
        self.interrupt('checking')
        stopped = record.read_text()
        for name, change in cases.items():
            with self.subTest(name=name):
                self.seo.write_text(json.dumps(self.updated, ensure_ascii=False, indent=2) + '\n')
                record.write_text(stopped)
                change()
                before = self.seo.read_text()
                for _ in range(2):
                    with self.assertRaises(ValueError):
                        weekly.resume_workspace(self.releases)
                self.assertEqual(self.seo.read_text(), before)
                item = self.blocked()
                self.assertEqual((item['title'], item['owner']), ('作業場所に出どころ不明の変更があり反映が止まっている', 'manual'))
                self.assertIn(weekly.SEO_FILE, item['detail'])
                self.assertEqual(other.is_file(), name == '別のファイルも変更')
                # 人が片づけた後の実行で、台帳から消える。
                self.seo.write_text(self.original)
                other.unlink(missing_ok=True)
                weekly.resume_workspace(self.releases)
                self.assertIsNone(self.blocked())
                self.assertEqual(open_items.load(self.history)['resolved'][0]['resolution'], 'done')

    def test_a_change_to_another_file_alone_is_not_undone(self):
        self.interrupt('checking')
        self.seo.write_text(self.original)
        package = self.base / 'site/package.json'
        package.write_text('{}')
        with self.assertRaises(ValueError):
            weekly.resume_workspace(self.releases)
        self.assertEqual(package.read_text(), '{}')

    def test_a_write_in_progress_is_left_to_its_own_process(self):
        self.interrupt('checking')
        with (self.private / 'site-update.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                weekly.resume_workspace(self.releases)
        self.assertEqual(json.loads(self.seo.read_text()), self.updated)
        self.assertFalse((self.history / open_items.WORKSPACE_FILE).exists())

    def test_resuming_needs_the_reviewed_version_file_and_approval(self):
        """同じ内容のファイルでも、検収した版・対象・承認のどれかが違えば再開しない。"""
        blob = {'status': 'pending', 'date': '2026-12-24', 'slot': 13, 'cycle_id': self.NAME, 'origin': weekly.ORIGIN}
        approval = {weekly.SEO_FILE: {'interview_id': 'a' * 64, 'interview_version': 'other', 'output_version': weekly.fingerprint(self.updated)}}
        cases = {'版': (dict(output_version='x'), {}), '検収前': (dict(status='pending'), {}), 'ページ': (dict(path='/'), {}), '承認': ({}, dict(interview_authorizations=approval)),
                 '対象': (dict(place='services.workflows.concern'), {})}
        for name, (item, record) in cases.items():
            with self.subTest(name=name):
                self.seo.write_text(json.dumps(self.updated))
                self.improvement(**item)
                path = self.releases / f'{self.NAME}-daily.json'
                path.write_text(json.dumps({**blob, 'blob': self.git('hash-object', weekly.SEO_FILE), **record}))
                with self.assertRaises(ValueError):
                    weekly.resume_workspace(self.releases)
                self.assertEqual((self.git('log', '--format=%s', '--all'), self.git('branch', '--show-current')), ('Base', 'main'))
                self.assertEqual(json.loads(self.seo.read_text()), self.updated)

    def submitted(self):
        """検収した変更をコミットし、PRとして送った状態。"""
        self.seo.write_text(json.dumps(self.updated))
        self.improvement()
        weekly.resume_workspace(self.releases)
        path = self.releases / f'{self.NAME}-daily.json'
        record = {**json.loads(path.read_text()), 'status': 'submitted', 'pr': 'https://github.com/daishiman/senpai-lab/pull/99'}
        path.write_text(json.dumps(record))
        return path, {'headRefOid': record['commit'], 'headRefName': record['branch'], 'baseRefName': 'main', 'files': [{'path': weekly.SEO_FILE}], 'state': 'OPEN'}

    def github(self, answer):
        """gh だけを差し替え、Gitは実際に動かす。"""
        actual, self.sent = weekly.command, []

        def command(*args, **kwargs):
            if args[0] != 'gh' and 'push' not in args:
                return actual(*args, **kwargs)
            self.sent.append(args)
            return answer(args)
        return patch.object(weekly, 'command', side_effect=command)

    def test_a_closed_request_ends_without_publication(self):
        for status in ('submitted', 'awaiting_push'):
            with self.subTest(status=status):
                self.git('switch', '-q', 'main')
                if self.git('branch', '--list', f'feat/daily-{self.NAME}'):
                    self.git('branch', '-D', f'feat/daily-{self.NAME}')
                    (self.releases / f'{self.NAME}-daily.json').unlink()
                path, info = self.submitted()
                path.write_text(json.dumps({**json.loads(path.read_text()), 'status': status}))
                listed = [{'url': 'https://github.com/daishiman/senpai-lab/pull/99', 'headRefOid': info['headRefOid'], 'state': 'CLOSED'}]
                with patch.object(weekly, 'release_authorization_guard', return_value=nullcontext()), \
                        self.github(lambda args: json.dumps(listed if args[2] == 'list' else {**info, 'state': 'CLOSED'}) if args[0] == 'gh' else ''):
                    self.assertEqual(weekly.resume_publications(self.releases), [])
                    record = json.loads(path.read_text())
                    self.assertEqual(record['resolution']['status'], 'pull_request_closed')
                    count = len(self.sent)
                    self.assertEqual(weekly.resume_publications(self.releases), [])
                    self.assertEqual(len(self.sent), count)
                    self.assertFalse(any('merge' in args for args in self.sent))
                item = json.loads((self.history / 'improvements' / self.NAME / 'status.json').read_text())
                self.assertEqual(release.publication(self.history, self.NAME, item)['label'], '公開せずに終了')
                self.assertNotIn('/services/', release.unpublished_paths(self.history))
                self.assertNotIn(f'release:{self.NAME}', open_items.collect(self.history, weekly.datetime.now(weekly.JST), {})[0])

    def test_repeated_failed_checks_ask_for_a_manual_fix(self):
        path, info = self.submitted()
        failed = ['test']

        def answer(args):
            if args[2] == 'view':
                return json.dumps(info)
            if '--watch' in args:
                raise subprocess.CalledProcessError(1, args)
            rows = [(name, 'fail') for name in failed] + [('lint', 'pass')]
            raise subprocess.CalledProcessError(1, args, output='\n'.join(f'{name}\t{state}\t1m\thttps://example.com' for name, state in rows))
        with patch.object(weekly, 'require_release_authorizations'), self.github(answer):
            for expected, names in ((1, ['test']), (2, ['test']), (1, ['build']), (2, ['build']), (3, ['build'])):
                failed[:] = names
                self.assertEqual(weekly.resume_publications(self.releases), [f'{self.NAME}-daily'])
                record = json.loads(path.read_text())
                self.assertEqual(record['check_failures'], {'reason': f'必須CIが不合格（{names[0]}）', 'count': expected})
                self.assertEqual('手動の対応が必要です' in record['detail'], expected == 3)
        self.assertIn('pull/99', record['detail'])
        self.assertIn('PRを閉じて', record['detail'])
        self.assertIn('手動の対応が必要です', open_items.collect(self.history, weekly.datetime.now(weekly.JST), {})[0][f'release:{self.NAME}']['detail'])

    def test_the_last_list_sent_no_longer_has_the_finished_publication(self):
        path, info = self.submitted()
        sent = []

        def sync(root, history, private, origin, now):
            sent.append({row['key'] for row in open_items.update(history, now)['open']})
            return {}, True
        import improve
        with patch.object(improve, 'published_change', return_value=True), patch.object(search_cycle, 'sync_dashboard', side_effect=sync):
            weekly.verify_daily_publication(path, json.loads(path.read_text()))
        self.assertIn(f'release:{self.NAME}', sent[0])
        self.assertNotIn(f'release:{self.NAME}', sent[-1])


if __name__ == '__main__':
    unittest.main()
