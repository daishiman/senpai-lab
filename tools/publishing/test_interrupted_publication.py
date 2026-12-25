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
    ARTICLES = [{'weekEnd': '2026-12-20', 'title': '記事'}]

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

    def resume_article(self):
        """GitHubだけを差し替えて、読みものの定期実行を1回動かす。"""
        branch, merged = 'feat/weekly-2026-12-24', []

        def answer(args):
            kind = 'push' if 'push' in args else args[2]
            if kind == 'merge':
                merged.append(True)
            info = {'headRefOid': self.git('rev-parse', branch), 'headRefName': branch, 'baseRefName': 'main', 'files': [{'path': self.IMAGE}, {'path': weekly.READINGS_FILE}],
                    'state': 'MERGED' if merged else 'OPEN', 'mergedAt': '2026-12-25T08:05:00+09:00' if merged else None}
            return {'view': json.dumps(info), 'list': '[]', 'create': 'https://github.com/daishiman/senpai-lab/pull/99'}.get(kind, '')
        with self.github(answer), redirect_stderr(io.StringIO()):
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
                self.assertEqual((record['status'], record['mergedAt']), ('submitted', '2026-12-25T08:05:00+09:00'))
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
        self.assertEqual(self.resume_article(), (1, []))
        self.assertEqual(json.loads(path.read_text())['status'], 'awaiting_push')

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
