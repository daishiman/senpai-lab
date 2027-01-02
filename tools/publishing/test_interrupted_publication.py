"""公開の途中で止まった場合の再開を、実際のGitの作業場所と、本当に止めたプロセスで確かめる。"""
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from datetime import date, timedelta
import fcntl
import importlib.util
import io
import itertools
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
import owner_interview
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
images = [root / name for name in sys.argv[7:]]
def fetch_images():
    for image in images:
        image.write_bytes(b'jpeg')
    if stage == 'fetched':
        stop()
publishing.publish_data(path, json.loads(path.read_text()), updated, private / 'run', images=images, fetch_images=fetch_images)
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
        self.readings, self.thumbnails = self.seo.with_name('weekly-readings.json'), self.seo.parent.parent / 'assets/youtube'
        self.readings.write_text('[]\n')
        self.thumbnails.mkdir(parents=True)
        (self.thumbnails / 'old.jpg').write_bytes(b'old')
        (self.base / 'site/package.json').write_text('{"volta": {"node": "24", "npm": "11"}}')
        (self.base / '.gitignore').write_bytes((Path(__file__).resolve().parents[2] / '.gitignore').read_bytes())
        self.releases = self.base / 'knowledge/local/releases'
        self.releases.mkdir(parents=True)
        self.history = self.releases.parent
        for name, value in (('ROOT', self.base), ('PRIVATE', self.private), ('synchronize', lambda: None), ('prepare_pages', lambda: None),
                            # 公開設定の確認は GitHub へ問い合わせるため、すべてのテストで差し替える。
                            ('deployment_ready', lambda origin: True)):
            self.enterContext(patch.object(weekly, name, value))
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.com')
        self.git('add', '.')
        self.git('commit', '-qm', 'Base')
        self.updated = {'/': {'title': '題名'}, '/services/': {'description': '仕事の流れを聞いて進めます。'}}

    def git(self, *args):
        return subprocess.check_output(['git', *args], cwd=self.base, text=True).strip()

    def interrupt(self, stage, *images, path=None, updated=None):
        path, updated = path or self.seo, updated or self.updated
        before = path.read_text()
        child = subprocess.run([sys.executable, '-B', '-c', CHILD, str(Path(publishing.__file__).parent), str(self.base), str(self.private), stage,
                                str(path.relative_to(self.base)), json.dumps(updated), *images], capture_output=True, text=True, timeout=30)
        self.assertEqual(child.returncode, 9, child.stderr)
        self.assertEqual(path.read_text() == before, stage == 'fetched')
        self.assertTrue(self.git('status', '--porcelain'))

    def improvement(self, **fields):
        path = self.history / 'improvements' / self.NAME / 'status.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'status': 'updated', 'origin': weekly.ORIGIN, 'path': '/services/', 'slot': 13, 'before': None, 'after': self.updated['/services/'],
                                    'interview_id': 'a' * 64, 'interview_version': 'b', 'output_version': weekly.fingerprint(self.updated), **fields}))

    def blocked(self):
        now = weekly.datetime.now(weekly.JST)
        rows = [row for row in open_items.update(self.history, now)['open'] if row['key'].startswith('workspace:')]
        self.assertLessEqual(len(rows), 1)
        return rows[0] if rows else None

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
        record = publishing.preparing_file(self.private, self.base)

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
                self.assertEqual((item['title'], item['owner']), ('作業場所（repo）に出どころ不明の変更があり反映が止まっている', 'manual'))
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
        self.assertIsNone(self.blocked())

    def test_resuming_needs_the_reviewed_version_file_and_approval(self):
        """同じ内容のファイルでも、検収した版・対象・承認のどれかが違えば再開しない。"""
        blob = {'status': 'pending', 'date': '2026-12-24', 'slot': 13, 'cycle_id': self.NAME, 'origin': weekly.ORIGIN}
        approval = {weekly.SEO_FILE: {'interview_id': 'a' * 64, 'interview_version': 'other', 'output_version': weekly.fingerprint(self.updated)}}
        cases = {'版': (dict(output_version='x'), {}), '検収前': (dict(status='pending'), {}), 'ページ': (dict(path='/'), {}), '承認': ({}, dict(interview_authorizations=approval)),
                 '対象': (dict(place='services.workflows.description'), {})}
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

    def sync_into(self, synced):
        """管理画面への同期の差し替え。送る前に残っていた状態を synced に加え、成功を記録する。"""
        def sync(root, history, private, origin, now):
            synced.append(open_items.latest_sync(history).get('status'))
            open_items.record_sync(history, now, True)
            return {}, True
        return sync

    def page(self, text):
        """本番のページの差し替え。None のときは読めない。"""
        import improve
        return patch.object(improve, 'fetch', side_effect=OSError('読めない') if text is None else None, return_value=(f'<title>x</title><main>{text}</main>'.encode(), 'text/html', []))

    def test_a_change_merged_by_hand_ends_by_what_is_live(self):
        path, info = self.submitted()
        saved = path.read_text()

        def by_hand(hours, live=False, text='人が直した文', state='MERGED'):
            path.write_text(saved)
            merged = {'mergedAt': (weekly.datetime.now(weekly.JST) - timedelta(hours=hours)).isoformat()} if state == 'MERGED' else {}
            with self.page(text):
                record, item = self.resume({**info, 'state': state, 'headRefOid': 'f' * 40, 'files': [{'path': weekly.SEO_FILE}, {'path': 'site/other.json'}], **merged}, live=live)
            self.assertFalse(any('merge' in args for args in self.sent))
            return record, item
        record, item = by_hand(1)
        self.assertEqual((record.get('resolution'), record.get('check_failures'), item['owner']), (None, None, 'auto'))
        # ページを読めない間は、載っていないと決めない。
        record, item = by_hand(5, text=None)
        self.assertEqual((record.get('resolution'), record['check_failures']['count']), (None, 1))
        # 統合していない別の版は、こちらから統合しない。
        record, item = by_hand(0, state='OPEN')
        self.assertIn('一致しません', record['check_failures']['reason'])
        record, item = by_hand(5)
        self.assertEqual((record['resolution']['status'], item), (release.MANUAL_MERGE, None))
        improvement = json.loads((self.history / 'improvements' / self.NAME / 'status.json').read_text())
        self.assertEqual(release.publication(self.history, self.NAME, improvement)['label'], '手動で統合')
        record, item = by_hand(1, live=True)
        self.assertEqual((record['status'], item), ('published', None))
        self.assertIn('手動で統合', record['detail'])

    def supplement(self, text_hash='a'):
        """改善のもとになった、よくある質問の補足の編集候補と、発信の一覧。text_hash は一覧の本文の版。"""
        folder = self.history / 'search-cycle/2026-12-24/editorial'
        folder.mkdir(parents=True, exist_ok=True)
        proof = {'key': 'note:a', 'title': '題名', 'url': 'https://note.com/a/n/b', 'quote': '引用', 'textHash': 'a'}
        (folder / 'status.json').write_text(json.dumps({
            'status': 'ready', 'reviewed_by': ['codex', 'claude'], 'input_version': 'v', 'observed_at': '2026-12-24T07:10:00+09:00', 'evidence': [proof],
            'proposal': {'decision': 'existing_faq', 'path': '/faq/', 'faq_id': 'q', 'question': '質問', 'gap': '不足', 'proposal': '案'}}))
        (folder / 'snapshot.json').write_text(json.dumps({'status': 'complete', 'sources': [{**proof, 'textHash': text_hash}]}))
        self.improvement(baseline={'editorial_observed_on': '2026-12-24', 'input_version': 'v', 'faq_id': 'q', 'question': '質問'})

    def test_a_supplement_whose_source_changed_is_never_sent_or_merged(self):
        path, info = self.submitted()
        record = json.loads(path.read_text())
        self.supplement(text_hash='changed')
        path.write_text(json.dumps({**record, 'status': 'awaiting_push', 'pr': None}))
        saved, item = self.resume(dict(info))
        self.assertEqual((saved['resolution']['status'], item, self.sent), ('supplement_closed', None, []))
        # CIを待つ間に原典が変わったときは、送ったPRを閉じて終える。
        self.supplement()
        path.write_text(json.dumps(record))
        actual = weekly.require_checks

        def changed(*args):
            actual(*args)
            self.supplement(text_hash='changed')
        with patch.object(weekly, 'require_checks', side_effect=changed):
            saved, item = self.resume(dict(info))
        self.assertEqual((saved['resolution']['status'], item, [args[2] for args in self.sent]), ('supplement_closed', None, ['view', 'checks', 'close']))
        self.assertIn('公開せずに終了', saved['detail'])

    def test_a_supplement_that_ended_before_the_first_push_is_not_sent(self):
        self.seo.write_text(json.dumps(self.updated))
        self.supplement(text_hash='changed')
        (self.base / 'site/dist').mkdir()
        (self.base / 'site/dist/build-info.json').write_text('{"sourceFingerprint": "f"}')
        actual, ran = release.command, []

        def command(*args):
            answers = {'remote': f'git@github.com:{release.REPO}.git', 'ls-remote': f'{self.git("rev-parse", "main")}\trefs/heads/main'}
            return 'f' if args[0] == 'node' else answers.get(args[1]) or actual(*args)

        def run(args, _run=subprocess.run, **kwargs):
            ran.append(args[1])
            return _run(args, **{'stdout': subprocess.PIPE, 'stderr': subprocess.PIPE, **kwargs})
        with patch.object(release, 'ROOT', self.base), patch.object(release, 'HISTORY', self.history), patch.object(release, 'deployment_ready', return_value=True), \
                patch.object(release, 'command', side_effect=command), patch.object(release.subprocess, 'run', side_effect=run), \
                patch.object(release, 'release_authorizations', return_value={}), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            release.release(True, weekly.ORIGIN, date(2026, 12, 24), daily=True, slot=13)
        self.assertIn('commit', ran)
        self.assertNotIn('push', ran)
        self.assertEqual(json.loads((self.releases / f'{self.NAME}-daily.json').read_text())['status'], 'awaiting_push')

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
                synced = []
                with patch.object(weekly, 'release_authorization_guard', return_value=nullcontext()), patch.object(search_cycle, 'sync_dashboard', side_effect=self.sync_into(synced)), \
                        self.github(lambda args: json.dumps(listed if args[2] == 'list' else {**info, 'state': 'CLOSED'}) if args[0] == 'gh' else ''):
                    self.assertEqual(weekly.resume_publications(self.releases), [])
                    record = json.loads(path.read_text())
                    self.assertEqual(record['resolution']['status'], 'pull_request_closed')
                    count = len(self.sent)
                    self.assertEqual(weekly.resume_publications(self.releases), [])
                    self.assertEqual(len(self.sent), count)
                    self.assertFalse(any('merge' in args for args in self.sent))
                # 終えたことも、未同期と残してから管理画面へ1回だけ送る。
                self.assertEqual(synced, ['失敗'])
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
        synced = []
        open_items.record_sync(self.history, weekly.datetime.now(weekly.JST), True)
        with patch.object(weekly, 'require_release_authorizations'), self.github(answer), patch.object(search_cycle, 'sync_dashboard', side_effect=self.sync_into(synced)):
            for expected, names in ((1, ['test']), (2, ['test']), (1, ['build']), (2, ['build']), (3, ['build']), (4, ['build'])):
                failed[:] = names
                self.assertEqual(weekly.resume_publications(self.releases), [f'{self.NAME}-daily'])
                record = json.loads(path.read_text())
                self.assertEqual(record['check_failures'], {'reason': f'必須CIが不合格（{names[0]}）', 'count': expected})
                self.assertEqual('手動の対応が必要です' in record['detail'], expected >= 3)
                # 手動の対応へ切り替わったときだけ、先に未同期と残して1回送り直す。
                self.assertEqual(synced, ['失敗'] if expected >= 3 else [])
        self.assertIn('pull/99', record['detail'])
        self.assertIn('PRを閉じて', record['detail'])
        self.assertIn('手動の対応が必要です', open_items.collect(self.history, weekly.datetime.now(weekly.JST), {})[0][f'release:{self.NAME}']['detail'])

    def test_a_manual_fix_is_recorded_only_after_the_unsynced_mark(self):
        path, _ = self.submitted()
        path.write_text(json.dumps({**json.loads(path.read_text()), 'check_failures': {'reason': '止まる理由', 'count': release.CHECK_LIMIT - 1}}))

        def fail():
            raise ValueError('止まる理由')
        # ほかの処理が同期している間は切り替えを記録せず、次の失敗で切り替える。
        with patch.object(weekly, 'acquire', side_effect=BlockingIOError), redirect_stderr(io.StringIO()):
            self.assertIs(weekly.attempt('公開', fail, path), False)
        self.assertEqual(json.loads(path.read_text())['check_failures']['count'], release.CHECK_LIMIT - 1)
        # 未同期の印と手動の対応は、同じ鍵の中で記録する。間にほかの処理の同期が入ると、送り直す印だけが消える。
        write, before, during = weekly.write_json, path.read_text(), []

        def written(target, value):
            with self.assertRaises(BlockingIOError):
                weekly.acquire(self.private)
            during.append(open_items.latest_sync(self.history)['status'])
            write(target, value)
        with patch.object(weekly, 'write_json', side_effect=written), redirect_stderr(io.StringIO()):
            self.assertIs(weekly.attempt('公開', fail, path), False)
        self.assertEqual((during, json.loads(path.read_text())['check_failures']['count']), (['失敗'], release.CHECK_LIMIT))
        # 記録の後は鍵を残さない。
        weekly.acquire(self.private).close()
        path.write_text(before)
        open_items.record_sync(self.history, weekly.datetime.now(weekly.JST), True)
        # 未同期と残した直後に止まっても、画面へ送り直す印は残る。
        with patch.object(weekly, 'write_json', side_effect=KeyboardInterrupt), redirect_stderr(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            weekly.attempt('公開', fail, path)
        self.assertEqual(open_items.latest_sync(self.history)['status'], '失敗')

    def resume(self, info, live=False, **answers):
        """GitHubの応答を決めて、公開の続きを1回動かす。answers は操作ごとの失敗（fail）か時間切れ（slow）。"""
        import improve

        def answer(args):
            kind = 'push' if 'push' in args else 'api' if args[1] == 'api' else 'watch' if '--watch' in args else args[2]
            if answers.get(kind) == 'fail':
                raise subprocess.CalledProcessError(1, args)
            if answers.get(kind) == 'slow':
                raise subprocess.TimeoutExpired(args, 1)
            if kind == 'merge':
                info.update(state='MERGED', mergedAt=weekly.datetime.now(weekly.JST).isoformat(), mergeCommit={'oid': 'x'})
            return {'view': json.dumps(info), 'list': '[]', 'create': 'https://github.com/daishiman/senpai-lab/pull/99'}.get(kind, '')
        with patch.object(weekly, 'require_release_authorizations'), patch.object(weekly, 'release_authorization_guard', side_effect=lambda *_: nullcontext()), \
                patch.object(weekly, 'monotonic', side_effect=itertools.count(0, 10000)), patch.object(improve, 'published_change', return_value=live), \
                patch.object(search_cycle, 'sync_dashboard', return_value=({}, True)), self.github(answer):
            weekly.resume_publications(self.releases)
        record = json.loads((self.releases / f'{self.NAME}-daily.json').read_text())
        return record, open_items.collect(self.history, weekly.datetime.now(weekly.JST), {})[0].get(f'release:{self.NAME}')

    def stops_and_recovers(self, reason, info, status='submitted', **answers):
        """同じ理由で続けて止まれば手動へ切り替わり、状況が解ければ、記録を直さなくても最後まで進む。"""
        path = self.releases / f'{self.NAME}-daily.json'
        path.write_text(json.dumps({**json.loads(path.read_text()), 'status': status}))
        for count in range(1, release.CHECK_LIMIT + 1):
            record, item = self.resume(dict(info), **answers)
            self.assertEqual(record['check_failures'], {'reason': reason, 'count': count})
            self.assertEqual(item['owner'], 'manual' if count == release.CHECK_LIMIT else 'auto')
        self.assertIn(reason, item['detail'])
        # 通信できない回は失敗に数えず、手動の対応の案内も消さない。
        lost, same = self.resume(dict(info), view='fail', push='fail', api='fail')
        self.assertEqual((lost['check_failures'], same['owner'], same['detail']), (record['check_failures'], 'manual', item['detail']))
        info.pop('mergeable', None)
        record, item = self.resume(info, live=True)
        self.assertEqual((record['status'], record['admin_synced'], item), ('published', True, None))
        self.assertNotIn('check_failures', record)

    def test_a_conflict_with_main_becomes_manual_and_recovers(self):
        self.stops_and_recovers('mainの別の変更と競合しているため、統合できません', {**self.submitted()[1], 'mergeable': 'CONFLICTING'})

    def test_a_refused_push_becomes_manual_and_recovers(self):
        self.stops_and_recovers('GitHubが変更の送信を受け付けません', self.submitted()[1], status='awaiting_push', push='fail')

    def test_a_refused_request_becomes_manual_and_recovers(self):
        self.stops_and_recovers('GitHubがPRの作成を受け付けません', self.submitted()[1], status='awaiting_push', create='fail')

    def test_a_refused_merge_becomes_manual_and_recovers(self):
        self.stops_and_recovers('GitHubが統合を受け付けません', self.submitted()[1], merge='fail')

    def test_waiting_and_lost_connections_never_become_manual(self):
        _, info = self.submitted()
        for answers in (dict(watch='slow'), dict(view='fail'), dict(view='slow'), dict(watch='fail', checks='fail', api='fail'), dict(merge='fail', api='fail')):
            with self.subTest(answers=answers):
                for _ in range(release.CHECK_LIMIT + 1):
                    record, item = self.resume(dict(info), **answers)
                self.assertNotIn('check_failures', record)
                self.assertEqual(item['owner'], 'auto')
        # 検査を待つ状態に戻れば、それまでの失敗は数え終える。
        for _ in range(release.CHECK_LIMIT):
            record, item = self.resume({**info, 'mergeable': 'CONFLICTING'})
        self.assertEqual(item['owner'], 'manual')
        record, item = self.resume(dict(info), watch='slow')
        self.assertEqual((record.get('check_failures'), item['owner']), (None, 'auto'))

    def test_a_merged_change_is_waited_for_and_then_becomes_manual(self):
        _, info = self.submitted()
        def merged(**ago):
            return {**info, 'state': 'MERGED', 'mergedAt': (weekly.datetime.now(weekly.JST) - timedelta(**ago)).isoformat()}
        for _ in range(release.CHECK_LIMIT + 1):
            record, item = self.resume(merged(hours=3))
        self.assertEqual((record.get('check_failures'), item['owner']), (None, 'auto'))
        for count in range(1, release.CHECK_LIMIT + 1):
            record, item = self.resume(merged(hours=5))
            self.assertEqual(record['check_failures']['count'], count)
        self.assertEqual(item['owner'], 'manual')
        self.assertIn('統合済み', item['next_action'])
        self.assertNotIn('PRを閉じて', item['detail'])
        record, item = self.resume(merged(hours=6), live=True)
        self.assertEqual((record['status'], record.get('check_failures'), item), ('published', None, None))

    def test_a_merged_change_ends_only_when_a_later_edit_is_live(self):
        import improve
        path, info = self.submitted()
        branch, remote = info['headRefName'], self.base.with_name('origin.git')
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(remote)], check=True)
        self.git('remote', 'add', 'origin', str(remote))
        self.git('merge', '-q', '--no-ff', '-m', 'Merge', branch)
        own = self.git('rev-parse', 'HEAD')
        self.git('push', '-q', 'origin', 'main')
        merged = {**info, 'state': 'MERGED', 'mergedAt': weekly.datetime.now(weekly.JST).isoformat(), 'mergeCommit': {'oid': own}}
        def ends(shown, commit=own):
            page = f'<title>x</title><meta name="description" content="{shown}"><main></main>'
            with patch.object(improve, 'fetch', return_value=(page.encode(), 'text/html', [])):
                record, item = self.resume({**merged, 'mergeCommit': {'oid': commit}})
            self.assertEqual('resolution' in record, item is None)
            return 'resolution' in record
        later = '後の編集で書き換えた文です。'
        # 後の編集がないうちは、本番の文が違っていても終えない。
        self.assertFalse(ends(later))
        self.seo.write_text(json.dumps({**self.updated, '/services/': {'description': later}}))
        self.git('commit', '-qam', 'Later')
        self.git('push', '-q', 'origin', 'main')
        for shown, commit in (('まだ古い文', own), (self.updated['/services/']['description'], own), (later, None), (later, 'f' * 40)):
            with self.subTest(shown=shown, commit=commit):
                self.assertFalse(ends(shown, commit))
        self.assertTrue(ends(later))
        record = json.loads(path.read_text())
        self.assertEqual(record['resolution'], {'status': release.SUPERSEDED, 'checked_at': record['resolution']['checked_at'], 'commit': self.git('rev-parse', 'HEAD')})
        item = json.loads((self.history / 'improvements' / self.NAME / 'status.json').read_text())
        self.assertEqual(release.publication(self.history, self.NAME, item)['label'], '後の編集で置き換え')
        self.assertNotIn('/services/', release.unpublished_paths(self.history))
        self.resume(merged)
        self.assertEqual(self.sent, [])

    def run_readings(self):
        """読みものの定期実行を、作業場所の片づけまで動かす。"""
        with patch.object(sys, 'argv', ['scheduled', '--vault', str(self.base)]), patch.object(weekly.article_queue, 'work_due', return_value=False):
            return weekly.main()

    def test_an_interrupted_reading_is_undone_with_its_new_images(self):
        image = 'site/src/assets/youtube/12345678901.jpg'
        for stage in ('fetched', 'written', 'checking', 'unrecorded'):
            with self.subTest(stage=stage):
                self.interrupt(stage, image, path=self.readings, updated=[{'weekEnd': '2026-12-20'}])
                self.assertTrue((self.base / image).is_file())
                self.assertEqual(self.run_readings(), 0)
                self.assertEqual((self.readings.read_text(), self.git('status', '--porcelain')), ('[]\n', ''))
                self.assertIsNone(self.blocked())
        # 記録にない画像が残っていれば、人の作業かもしれないため、どれも戻さず台帳に残す。
        self.interrupt('checking', image, path=self.readings, updated=[{'weekEnd': '2026-12-20'}])
        other = self.thumbnails / 'mine.jpg'
        other.write_bytes(b'mine')
        self.assertEqual(self.run_readings(), 1)
        self.assertTrue(other.is_file() and (self.base / image).is_file())
        self.assertEqual(self.blocked()['owner'], 'manual')
        other.unlink()
        self.assertEqual(self.run_readings(), 0)
        self.assertIsNone(self.blocked())

    IMAGE = 'site/src/assets/youtube/12345678901.jpg'
    ARTICLES = [{'weekEnd': '2026-12-20', 'slug': 'weekly-workflows-2026-12-20', 'target': None, 'title': '記事の題名', 'description': '検収した概要です。', 'coreMessage': '検収した本質メッセージ。',
                 'sections': [{'title': '節の見出し', 'paragraphs': ['検収した本文です。[[source:weekly-a]]続きの文です。']}]}]
    # site/src/pages/articles/[slug].astro が書き出す形。
    ARTICLE_PAGE = ('<header class="intro"><h1><span class="phrase-text"><span class="sentence">記事の<wbr>題名</span></span></h1>'
                    '<p class="reading-lede"><span class="phrase-text"><span class="sentence">検収した<wbr>概要です。</span></span></p>'
                    '<p class="reading-core"><span>この記事で伝えたいこと</span><span class="phrase-text"><span class="sentence">検収した本質メッセージ。</span></span></p></header>'
                    '<section data-interest-section="article_part_1"><h2><span class="phrase-text"><span class="sentence">節の見出し</span></span></h2>'
                    '<p><span class="phrase-text cited-text"><span class="sentence">検収した<wbr>本文です。</span><span class="sentence"><a class="inline-source" href="https://note.com/a">資料</a>続きの文です。</span></span></p></section>')

    def approve(self):
        """読みものの原稿を本人が許可した記録。"""
        interview = owner_interview.request(self.history, 'weekly-article', '2026-12-20', '記事', {
            'services': {'workflows': '支援'}, 'article_targets': {}, 'sources': {'source-a': {}}})
        confirmed = owner_interview.record_answers(self.history, interview['id'], {
            'approved': True, 'confirmation': 'テスト本人確認', 'answers': dict.fromkeys(interview['questions'], '確認済み'), 'public_answer_keys': ['intent'],
            'public_scope': {'description': '記事公開', 'service': 'workflows', 'article_target': None, 'sources': ['source-a']}})
        return interview['id'], owner_interview.publication_version(confirmed, owner_interview.approved_context(self.history, confirmed))

    def reviewed_article(self, stop=None):
        """検収して公開用に書き換えた読みもの。stop は、配信の処理を強制停止するGitの操作。"""
        self.interrupt('unrecorded', self.IMAGE, path=self.readings, updated=self.ARTICLES)
        self.interview, version = self.approve()
        status = self.history / 'readings/2026-12-20/status.json'
        status.parent.mkdir(parents=True, exist_ok=True)
        status.write_text(json.dumps({'status': 'updated', 'recorded_at': '2026-12-24T08:10:00+09:00', 'interview_id': self.interview, 'interview_version': version,
                                      'output_version': weekly.fingerprint(self.ARTICLES)}))
        if stop is None:
            return
        actual, run = release.command, subprocess.run

        def command(*args):
            answers = {'remote': f'git@github.com:{release.REPO}.git', 'ls-remote': f'{self.git("rev-parse", "main")}\trefs/heads/main'}
            return 'f' if args[0] == 'node' else answers.get(args[1]) or actual(*args)

        def killed(args, **kwargs):
            if args[1] == stop:
                raise KeyboardInterrupt
            return run(args, **{'stdout': subprocess.PIPE, 'stderr': subprocess.PIPE, **kwargs})
        with patch.object(release, 'ROOT', self.base), patch.object(release, 'HISTORY', self.history), patch.object(release, 'deployment_ready', return_value=True), \
                patch.object(release, 'command', side_effect=command), patch.object(release.subprocess, 'run', side_effect=killed), \
                redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            release.release(True, weekly.ORIGIN, date(2026, 12, 24))

    def resume_article(self, text=ARTICLE_PAGE, **changes):
        """GitHubと本番のページだけを差し替えて、読みものの定期実行を1回動かす。changes はPRの状態の違い。"""
        branch, merged = 'feat/weekly-2026-12-24', []

        def answer(args):
            kind = 'push' if 'push' in args else args[2]
            if kind == 'merge':
                merged.append(True)
            info = {'headRefOid': self.git('rev-parse', branch), 'headRefName': branch, 'baseRefName': 'main', 'files': [{'path': self.IMAGE}, {'path': weekly.READINGS_FILE}],
                    'state': 'MERGED' if merged else 'OPEN', 'mergedAt': '2026-12-25T08:05:00+09:00' if merged else None, **changes}
            return {'view': json.dumps(info), 'list': '[]', 'create': 'https://github.com/daishiman/senpai-lab/pull/99'}.get(kind, '')
        self.synced = []
        with self.github(answer), self.page(text), patch.object(search_cycle, 'sync_dashboard', side_effect=self.sync_into(self.synced)), \
                patch.object(weekly, 'monotonic', side_effect=itertools.count(0, 10000)), redirect_stderr(io.StringIO()):
            code = self.run_readings()
        return code, [('push' if 'push' in args else args[2]) for args in self.sent]

    def test_a_reviewed_reading_continues_from_wherever_it_stopped(self):
        path = self.releases / '2026-12-24.json'
        for stop, saved in ((None, None), ('switch', 'preparing'), ('add', 'preparing'), ('commit', 'preparing'), ('push', 'awaiting_push')):
            with self.subTest(stop=stop):
                self.reviewed_article(stop)
                self.assertEqual(json.loads(path.read_text())['status'] if path.is_file() else None, saved)
                self.assertEqual(self.resume_article(), (0, ['push', 'list', 'create', 'view', 'checks', 'merge', 'view']))
                record = json.loads(path.read_text())
                self.assertEqual((record['status'], record['mergedAt']), ('published', '2026-12-25T08:05:00+09:00'))
                self.assertTrue(record['verified_at'])
                self.assertEqual(json.loads(self.git('show', f'{record["commit"]}:{weekly.READINGS_FILE}')), self.ARTICLES)
                self.assertEqual(set(self.git('diff', '--name-only', 'main', record['commit']).splitlines()), {self.IMAGE, weekly.READINGS_FILE})
                self.assertEqual((self.git('branch', '--show-current'), self.git('status', '--porcelain'), self.blocked()), ('main', '', None))
                self.git('branch', '-D', record['branch'])
                path.unlink()

    def test_a_reading_changed_after_the_review_or_withdrawn_is_never_sent(self):
        path = self.releases / '2026-12-24.json'
        for stop in (None, 'commit'):
            for name, change in (('本文', lambda: self.readings.write_text('[{"weekEnd": "2026-12-20"}]\n')), ('画像', lambda: (self.base / self.IMAGE).write_bytes(b'other')),
                                 ('別のファイル', lambda: self.seo.write_text('{}'))):
                if (stop, name) == (None, '画像'):
                    continue  # 書きかけの記録は、画像の名前だけを持つ。
                with self.subTest(stop=stop, name=name):
                    self.reviewed_article(stop)
                    change()
                    self.assertEqual(self.resume_article(), (1, []))
                    self.assertEqual((self.git('log', '--format=%s', '--all'), self.blocked()['owner']), ('Base', 'manual'))
                    self.git('reset', '-q', '--hard')
                    self.git('clean', '-fdq', 'site/src')
                    if stop:
                        self.git('switch', '-q', 'main')
                        self.git('branch', '-D', 'feat/weekly-2026-12-24')
                        path.unlink()
        self.reviewed_article('push')
        owner_interview.record_answers(self.history, self.interview, {'approved': False})
        for count in range(1, release.CHECK_LIMIT + 1):
            self.assertEqual(self.resume_article(), (1, []))
            record = json.loads(path.read_text())
            self.assertEqual((record['status'], record['check_failures']['count']), ('awaiting_push', count))
            self.assertEqual(self.reading_item()['owner'], 'manual' if count == release.CHECK_LIMIT else 'auto')

    def reading_item(self):
        """台帳に残る、読みものの公開の1件。"""
        rows = {row['key']: row for row in open_items.update(self.history, weekly.datetime.now(weekly.JST))['open']}
        return rows.get('release:reading-2026-12-24')

    def sent_article(self):
        """PRを送った読みものの記録。"""
        self.reviewed_article('push')
        self.assertEqual(self.resume_article(mergeable='CONFLICTING')[0], 1)
        path = self.releases / '2026-12-24.json'
        self.assertIn('競合', json.loads(path.read_text())['check_failures']['reason'])
        return path

    def ago(self, hours):
        return {'state': 'MERGED', 'mergedAt': (weekly.datetime.now(weekly.JST) - timedelta(hours=hours)).isoformat()}

    def test_a_merged_reading_is_finished_only_when_its_page_shows_it(self):
        path = self.sent_article()
        self.assertEqual(self.resume_article(text='前の本文', mergedAt=self.ago(1)['mergedAt']), (0, ['view', 'checks', 'merge', 'view']))
        record = json.loads(path.read_text())
        self.assertEqual((record['status'], record['verified_at'], self.reading_item()['owner']), ('submitted', None, 'auto'))
        # 題名・概要・本質メッセージ・本文のどれかが違えば終えない。続きは照合から行う。
        for text in ('<h1>記事の題名</h1>', self.ARTICLE_PAGE.replace('題名', '別名'), self.ARTICLE_PAGE.replace('概要です', '別の概要です'), self.ARTICLE_PAGE.replace('本質メッセージ', '別の一文'), None):
            self.assertEqual(self.resume_article(text=text, **self.ago(1)), (0, ['view', 'checks']))
            self.assertIsNotNone(self.reading_item())
        self.assertEqual(self.resume_article(**self.ago(1)), (0, ['view', 'checks']))
        self.assertEqual((json.loads(path.read_text())['status'], self.synced, self.reading_item()), ('published', ['失敗'], None))
        self.assertEqual(open_items.load(self.history)['resolved'][0]['resolution'], 'done')
        self.assertEqual(self.resume_article(), (0, []))

    def test_a_merged_reading_that_never_appears_becomes_manual(self):
        self.sent_article()
        for count in range(1, release.CHECK_LIMIT + 1):
            self.assertEqual(self.resume_article(text='前の本文', **self.ago(5))[0], 1)
            self.assertEqual(self.reading_item()['owner'], 'manual' if count == release.CHECK_LIMIT else 'auto')
            # 手動の対応へ切り替わったことは、評価や検索のない朝でも管理画面へ送る。
            self.assertEqual(self.synced, ['失敗'] if count == release.CHECK_LIMIT else [])
        self.assertIn('統合済み', self.reading_item()['next_action'])

    def test_a_reading_added_to_an_article_is_checked_by_what_that_page_shows(self):
        import improve
        row = {**self.ARTICLES[0], 'target': 'other'}
        before = '<section data-interest-section="article_part_1"><h2>前からある節</h2><p>前からある本文です。</p></section>'
        added = '<section data-interest-section="article_part_2"><h2>節の見出し</h2><p>検収した本文です。<a class="inline-source">資料</a>続きの文です。</p></section>'
        with self.page(before + added):
            self.assertTrue(improve.published_reading(row, weekly.ORIGIN))
            self.assertFalse(improve.published_reading({**row, 'target': None}, weekly.ORIGIN))
        # 追記した本文が、前からある節の見出しの下に載っているときは、検収した組ではない。
        with self.page((before + added).replace('節の見出し', '仮').replace('前からある節', '節の見出し').replace('仮', '前からある節')):
            self.assertFalse(improve.published_reading(row, weekly.ORIGIN))

    def test_reading_requires_the_reviewed_table_or_steps_in_the_same_section(self):
        import improve
        table = {'caption': '仕事の確認', 'headers': ['種類', '観点'], 'rows': [['日報', '期限'], ['予定', '担当']]}
        flow = [{'title': '試す', 'description': '少量で試す'}, {'title': '戻る', 'description': '以前の例も確認'}]
        grid = ('<table><caption>仕事の確認</caption><thead><tr><th>種類</th><th>観点</th></tr></thead>'
                '<tbody><tr><th>日報</th><td>期限</td></tr><tr><th>予定</th><td>担当</td></tr></tbody></table>')
        steps = ('<figure class="service-flow"><ol><li><span>1</span><h3>試す</h3><p>少量で試す</p></li>'
                 '<li><span>2</span><h3>戻る</h3><p>以前の例も確認</p></li></ol></figure>')
        for data, html, wrong in [({'table': table}, grid, grid.replace('期限', '金額')),
                                  ({'flow': flow}, steps, steps.replace('以前の例も確認', '次へ進む'))]:
            part = {'title': '仕事の見直し', 'paragraphs': ['自分の仕事を確かめます。'], **data}
            record = {**self.ARTICLES[0], 'target': 'existing', 'sections': [part]}
            merged = grid.replace('</tr><tr>', '') if 'table' in data else steps.replace('</li><li>', '')
            for shown in (html, wrong, merged, ''):
                with self.subTest(shown=shown), self.page(
                        '<section data-interest-section="article_part_1"><h2>仕事の見直し</h2>'
                        f'<p>自分の仕事を確かめます。</p>{shown}</section>{html}'):
                    self.assertEqual(improve.published_reading(record, weekly.ORIGIN), shown == html)

    def test_a_new_reading_with_swapped_sections_is_not_finished(self):
        first, = self.ARTICLES[0]['sections']
        second = {'title': '次の見出し', 'paragraphs': ['検収した次の本文です。']}
        self.ARTICLES = [{**self.ARTICLES[0], 'sections': [first, second]}]
        path, head = self.sent_article(), self.ARTICLE_PAGE.split('<section')[0]
        texts = ['検収した本文です。<a class="inline-source">資料</a>続きの文です。', '検収した次の本文です。']

        def article(titles, bodies):
            return head + ''.join(f'<section data-interest-section="article_part_{index}"><h2>{title}</h2><p>{text}</p></section>'
                                  for index, (title, text) in enumerate(zip(titles, bodies), 1))
        titles = [first['title'], second['title']]
        for name, page in (('本文の入れ替え', article(titles, texts[::-1])), ('節の順番', article(titles[::-1], texts[::-1])), ('節が1つない', article(titles[:1], texts))):
            with self.subTest(name=name):
                self.resume_article(text=page, **self.ago(1))
                self.assertIsNone(json.loads(path.read_text())['verified_at'])
                self.assertIsNotNone(self.reading_item())
        self.resume_article(text=article(titles, texts), **self.ago(1))
        self.assertTrue(json.loads(path.read_text())['verified_at'])

    def test_the_body_is_matched_paragraph_by_paragraph_in_full(self):
        import improve
        site = Path(__file__).resolve().parents[2] / 'site/src'
        for file, mark in (('components/ArticleParagraph.astro', '<span class="phrase-text cited-text">'), ('components/ArticleParagraph.astro', '<SiteLink class="inline-source" href={part.source.url}'),
                           ('components/SiteLink.astro', '<a {...attributes}'), ('data/articles.ts', r'inlineSourcePattern = /\[\[source:([a-zA-Z0-9_-]+)\]\]/g')):
            self.assertIn(mark, (site / file).read_text(encoding='utf-8'))
        row = {**self.ARTICLES[0], 'sections': [{'title': '節の見出し', 'paragraphs': [
            '1日で下書きを作りました。note「[[source:weekly-a]]」で紹介し、人が2回確かめます。', '次の段落です。  続きの\n文です。']}]}

        def phrases(*sentences):
            return f'<span class="phrase-text">{"<wbr>".join(f"""<span class="sentence">{text}</span>""" for text in sentences)}</span>'
        opening, closing = '1日で<wbr>下書きを作りました。', '」で紹介し、<wbr>人が2回確かめます。'
        link = f'<a class="inline-source" href="https://note.com/a" data-source-id="weekly-a">{phrases("資料の<wbr>題名。", "2026年版")}</a>'
        first = (f'<p><span class="phrase-text cited-text"><span class="sentence">{phrases(opening)}</span>'
                 f'<span class="sentence">{phrases("note「")}{link}{phrases(closing)}</span></span></p>')
        second = f'<p>\n  {phrases("次の段落です。", "続きの<wbr>文です。")}\n</p>'
        # 節の中には、本文の段落のほかに、写真・表・箇条書き・図・出典・案内のリンクも並ぶ。
        others = ('<figure class="activity-photo"><img src="/a.jpg" alt="写真"><figcaption>写真の説明</figcaption></figure><table><tbody><tr><th>項目</th><td>表の文</td></tr></tbody></table>'
                  '<ul class="reading-points"><li>要点</li></ul><figure class="service-flow"><ol><li><h3>手順</h3><p>手順の説明</p></li></ol></figure>'
                  '<ul class="compact-evidence"><li><a href="https://note.com/a">資料の題名</a></li></ul><ul class="reading-related"><li><a href="/services/">支援の内容</a></li></ul>')
        head, added = self.ARTICLE_PAGE.split('<section')[0], '<p>足した段落です。</p>'

        def shown(body):
            with self.page(f'{head}<section data-interest-section="article_part_1"><h2>節の見出し</h2>{body}</section>'):
                return improve.published_reading(row, weekly.ORIGIN)
        self.assertTrue(shown(first + second))
        self.assertTrue(shown(first + second + others))
        for name, body in (('冒頭の数値', first.replace('1日で', '11日で') + second), ('末尾の数値', first.replace('2回', '12回') + second), ('末尾への書き足し', first + second.replace('文です。', '文です。3回目です。')),
                           ('出典を挟んだ文の順序', f'<p><span class="phrase-text cited-text">{phrases(closing)}{link}{phrases(opening, "note「")}</span></p>' + second),
                           ('段落の追加', first + second + added), ('段落の間への追加', first + added + second), ('図の後への段落の追加', first + second + others + added),
                           ('段落の欠落', first), ('段落の順序', second + first), ('段落の結合', first.removesuffix('</p>') + second.removeprefix('<p>')),
                           ('段落の分割', first + f'<p>{phrases("次の段落です。")}</p><p>{phrases("続きの文です。")}</p>')):
            with self.subTest(name=name):
                self.assertFalse(shown(body + others))

    def test_a_new_reading_is_matched_place_by_place(self):
        import improve
        title, description, core = (self.ARTICLES[0][key] for key in ('title', 'description', 'coreMessage'))
        # 照合に使う場所の目印は、公開する記事のテンプレートにもある。
        site = Path(__file__).resolve().parents[2] / 'site/src'
        template = (site / 'pages/articles/[slug].astro').read_text(encoding='utf-8')
        for mark in ('<h1><PhraseText text={mainTitle} />', '<p class="reading-lede"><PhraseText text={article.description} /></p>', '</span><PhraseText text={article.coreMessage} emphasis="core" /></p>',
                     '<p class="reading-core"><span>', 'data-interest-section={`article_part_${index + 1}`}>\n          <h2 id={`article-section-${index + 1}`}><PhraseText text={section.title} /></h2>\n          {section.paragraphs.map(paragraph => <p><ArticleParagraph text={paragraph}'):
            self.assertIn(mark, template)
        self.assertIn("<span class:list={['phrase-text'", (site / 'components/PhraseText.astro').read_text(encoding='utf-8'))
        # 題名・概要・本質メッセージ・節の見出しと同じ文を、本文でも使う記事。
        text = f'{title}。{description}{core}節の見出しです。'
        row = {**self.ARTICLES[0], 'sections': [{'title': '節の見出し', 'paragraphs': [text]}]}
        head, body = self.ARTICLE_PAGE.split('<section')[0], f'<h2>節の見出し</h2><p>{text}</p>'

        def shown(head=head, body=body, part='data-interest-section="article_part_1"'):
            with self.page(f'{head}<section {part}>{body}</section>'):
                return improve.published_reading(row, weekly.ORIGIN)
        self.assertTrue(shown())
        for name, changes in (('題名', {'head': head.replace('題名', '別名')}), ('題名への書き足し', {'head': head.replace('題名', '題名と続き')}),
                              ('概要', {'head': head.replace('概要です', '別の概要です')}), ('本質メッセージ', {'head': head.replace('本質メッセージ', '別の一文')}),
                              ('本質メッセージがない', {'head': head.replace('reading-core', 'other')}), ('節の見出し', {'body': body.replace('<h2>節の', '<h2>別の')}),
                              ('本文', {'body': '<h2>節の見出し</h2><p>別の本文</p>'}), ('本文の場所', {'part': 'class="article-originals"'})):
            with self.subTest(name=name):
                self.assertFalse(shown(**changes))
        # 本質メッセージのない過去の読みものは、ある項目だけを比べる。
        del row['coreMessage']
        self.assertTrue(shown(head=head.replace('reading-core', 'other')))

    def test_a_closed_reading_ends_and_a_reading_merged_by_hand_ends_by_what_is_live(self):
        path = self.sent_article()
        saved = path.read_text()
        self.assertIn('自分で統合すると', release.HAND_MERGE)
        cases = ((dict(state='CLOSED'), self.ARTICLE_PAGE, 'pull_request_closed'),
                 ({**self.ago(5), 'headRefOid': 'f' * 40, 'files': [{'path': self.IMAGE}]}, '記事を外した', release.MANUAL_MERGE), ({**self.ago(5), 'headRefOid': 'f' * 40}, '人が直した本文', release.MANUAL_MERGE),
                 ({**self.ago(1), 'headRefOid': 'f' * 40}, '人が直した本文', None), ({**self.ago(5), 'headRefOid': 'f' * 40}, None, None))
        for changes, text, ended in cases:
            with self.subTest(changes=changes, text=text):
                path.write_text(saved)
                _, sent = self.resume_article(text=text, **changes)
                record = json.loads(path.read_text())
                self.assertEqual((record.get('resolution') or {}).get('status'), ended)
                self.assertEqual((self.synced, self.reading_item() is None), (['失敗'] if ended else [], bool(ended)))
                self.assertNotIn('merge', sent)
        path.write_text(saved)
        self.resume_article(**{**self.ago(1), 'headRefOid': 'f' * 40})
        record = json.loads(path.read_text())
        self.assertEqual((record['status'], record['manual_merge']), ('published', True))
        # 統合していない別の版は、こちらから統合しない。
        path.write_text(saved)
        self.assertEqual(self.resume_article(headRefOid='f' * 40), (1, ['view']))

    def test_a_reading_removed_from_main_after_its_merge_is_ended(self):
        path = self.sent_article()
        remote = self.base.with_name('origin.git')
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(remote)], check=True)
        self.git('remote', 'add', 'origin', str(remote))
        self.git('merge', '-q', '--no-ff', '-m', 'Merge', json.loads(path.read_text())['branch'])
        merged = {**self.ago(1), 'mergeCommit': {'oid': self.git('rev-parse', 'HEAD')}}
        self.git('push', '-q', 'origin', 'main')
        self.resume_article(text='前の本文', **merged)
        self.assertNotIn('resolution', json.loads(path.read_text()))
        self.readings.write_text('[]\n')
        self.git('commit', '-qam', 'Remove')
        self.git('push', '-q', 'origin', 'main')
        self.resume_article(text='前の本文', **merged)
        self.assertEqual(json.loads(path.read_text())['resolution']['status'], release.SUPERSEDED)

    def test_a_reading_merged_before_the_page_check_stays_finished(self):
        path = self.releases / '2026-12-24.json'
        path.write_text(json.dumps({'status': 'submitted', 'branch': 'feat/weekly-2026-12-24', 'commit': 'c', 'pr': 'p', 'files': {weekly.READINGS_FILE: 'b'},
                                    'mergedAt': '2026-12-24T00:00:00Z'}))
        with self.github(lambda args: self.fail('GitHubへ問い合わせない')):
            self.assertEqual(self.run_readings(), 0)
        self.assertEqual((self.sent, self.reading_item()), ([], None))

    def test_the_single_record_before_the_split_is_still_read(self):
        old, new = self.private / 'site-update.json', publishing.preparing_file(self.private, self.base)
        for checkout in (str(self.base), '/other'):
            with self.subTest(checkout=checkout):
                self.interrupt('checking')
                saved = json.loads(new.read_text())
                new.unlink()
                old.write_text(json.dumps({**{key: saved[key] for key in ('file', 'base', 'candidate')}, 'checkout': checkout}))
                if checkout == '/other':
                    with self.assertRaises(ValueError):
                        weekly.resume_workspace(self.releases)
                    self.assertEqual(json.loads(self.seo.read_text()), self.updated)
                else:
                    weekly.resume_workspace(self.releases)
                    self.assertEqual(self.seo.read_text(), self.original)

    def test_one_workspace_never_clears_or_uses_the_record_of_the_other(self):
        readings = self.base.with_name('readings')
        subprocess.run(['git', 'clone', '-q', str(self.base), str(readings)], check=True)
        self.interrupt('checking')
        changed = readings / weekly.SEO_FILE
        changed.write_text(json.dumps(self.updated, ensure_ascii=False, indent=2) + '\n')
        # 同じ内容の変更でも、別の作業場所の書きかけの記録では戻さない。
        with patch.object(weekly, 'ROOT', readings), self.assertRaises(ValueError):
            weekly.resume_workspace(self.releases)
        self.assertEqual(json.loads(changed.read_text()), self.updated)
        weekly.resume_workspace(self.releases)
        self.assertEqual(self.seo.read_text(), self.original)
        self.assertIn('（readings）', self.blocked()['title'])
        changed.write_text(self.original)
        with patch.object(weekly, 'ROOT', readings):
            weekly.resume_workspace(self.releases)
        self.assertIsNone(self.blocked())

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

    def test_stopping_before_the_last_send_leaves_only_the_sync_to_retry(self):
        path, _ = self.submitted()
        calls = []

        def sync(root, history, private, origin, now):
            calls.append(now)
            if len(calls) == 2:
                raise KeyboardInterrupt
            open_items.record_sync(history, now, True)
            return {}, True
        import improve
        with patch.object(improve, 'published_change', return_value=True), patch.object(search_cycle, 'sync_dashboard', side_effect=sync):
            with self.assertRaises(KeyboardInterrupt):
                weekly.verify_daily_publication(path, json.loads(path.read_text()))
            self.assertTrue(json.loads(path.read_text())['admin_synced'])
            self.assertEqual(open_items.latest_sync(self.history)['status'], '失敗')
            self.assertEqual(weekly.resume_publications(self.releases), [])
        self.assertEqual((len(calls), open_items.latest_sync(self.history)['status']), (3, '成功'))


if __name__ == '__main__':
    unittest.main()
