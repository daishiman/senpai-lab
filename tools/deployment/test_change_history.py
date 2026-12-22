"""変更履歴の抽出と保存を、一時的なGitリポジトリとメモリ上のSQLiteで検査する。外部には接続しない。"""

from io import StringIO
import json
import os
from pathlib import Path
import re
import runpy
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import change_history as history
from migrations import ROOT, apply_migrations

DATABASE_ID = '00000000-0000-4000-8000-000000000002'
STRUCTURED = '''料金の説明を整理 (#12)

* 料金の説明を整理

## 本人からの要望

費用の反復をなくす。

## 変更前
二重に記載。
## 変更後
一か所に記載。
## 対応内容 ##

- 本文を統一。

## 補足
既存の条件は変えない。

## 確認

テスト合格。連絡先 person@example.com と 090-1234-5678 は載せない。

Co-Authored-By: Example <noreply@example.com>
'''


class D1Client:
    """Cloudflare D1のHTTP応答を、実際のマイグレーションを適用したSQLiteで再現する。"""

    def __init__(self):
        self.db = sqlite3.connect(':memory:')
        apply_migrations(self.db, sorted((ROOT / 'migrations/analytics').glob('*.sql')))

    def request(self, method, path, payload):
        assert (method, path) == ('POST', f'd1/database/{DATABASE_ID}/query')
        assert all(isinstance(value, str) for value in payload['params'])
        rows = self.db.execute(payload['sql'], payload['params']).fetchall()
        return [{'success': True, 'results': [{'record_key': row[0]} for row in rows]}]

    def deployment(self, sha, status='success', stage='complete', run_id='123', attempt=1):
        self.db.execute('INSERT OR REPLACE INTO operation_runs VALUES(?,?,?,?,?,?,?,?)',
                        (run_id, attempt, 'deployment', sha, status, stage, '', '2026-12-22T00:00:00Z'))

    def saved(self):
        return self.db.execute("SELECT record_key,payload_json FROM monitor_snapshots WHERE kind='change_history'").fetchall()


class ParseTest(unittest.TestCase):
    def test_only_explicit_headings_are_classified(self):
        value = history.parse_message(STRUCTURED)
        self.assertEqual((value['title'], value['pr']), ('料金の説明を整理', 12))
        self.assertEqual(value['sections'], {
            'purpose': '費用の反復をなくす。', 'before': '二重に記載。', 'after': '一か所に記載。',
            'changes': '- 本文を統一。', 'note': '補足\n既存の条件は変えない。',
            'verification': 'テスト合格。連絡先 [メールアドレス] と [電話番号] は載せない。'})

    def test_unstructured_body_is_not_guessed_as_purpose_or_verification(self):
        value = history.parse_message('fix: 計測を改善\n\nテストのためではなく、確認しやすくする。\n')
        self.assertIsNone(value['pr'])
        self.assertEqual(value['sections'], {'note': 'テストのためではなく、確認しやすくする。'})
        self.assertEqual(history.parse_message('Merge pull request #45 from example/topic')['pr'], 45)
        self.assertIsNone(history.parse_message('#45 を参考に修正')['pr'])
        self.assertEqual(history.parse_message('')['title'], '件名なし')

    def test_private_values_are_masked_and_long_text_is_marked(self):
        token = 'ghp_' + 'A1' * 12
        masked = history.redact(f'/Users/someone/work Bearer abc.def {token} {DATABASE_ID} {"a" * 32} +81 90-1234-5678')
        for private in ('someone', 'abc.def', token, DATABASE_ID, 'a' * 32, '1234'):
            self.assertNotIn(private, masked)
        # 日付・件数・短いコミット番号は変更内容の根拠として残す。
        kept = '2026-12-22 に3212cecで34ページ、375px・1280pxを確認'
        self.assertEqual(history.redact(kept), kept)
        note = history.parse_message('件名\n\n' + 'あ' * 2000)['sections']['note']
        self.assertTrue(note.endswith('…（以下省略）'))
        self.assertLess(len(note), 1520)

    def test_public_path_only_maps_static_routes(self):
        for name, expected in (
            ('index.astro', '/'), ('contact.astro', '/contact/'), ('services/index.astro', '/services/'),
            ('works/practice.astro', '/works/practice/'), ('llms.txt.ts', '/llms.txt'),
            ('articles/[slug].astro', None), ('note.md', None)):
            self.assertEqual(history.public_path('site/src/pages/' + name), expected, name)
        self.assertIsNone(history.public_path('site/src/components/Header.astro'))

    def test_areas_cover_known_folders(self):
        for name, expected in (('site/src/a.ts', '公開サイト'), ('functions/admin/a.js', '管理画面'), ('functions/api/a.js', '受信API'),
                               ('.github/workflows/a.yml', '配信・稼働監視'), ('tools/growth/a.py', '検索・計測・改善の処理'), ('README.md', 'その他')):
            self.assertEqual(history.area(name), expected)


class RepositoryTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix='senpai-test-history-')
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.repo = self.folder / 'repo'
        self.repo.mkdir()
        self.git('init', '-q', '-b', 'main')
        self.write('site/src/pages/index.astro', '1\n2\n')
        self.write('site/src/pages/old.astro', '1\n')
        self.root_sha = self.commit('初期の公開 (#1)')

    def git(self, *args, cwd=None):
        # 利用者のGit設定・署名・フックに依存させない。
        env = {**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_SYSTEM': os.devnull,
               **{f'GIT_{role}_{key}': value for role in ('AUTHOR', 'COMMITTER')
                  for key, value in (('NAME', 'Private Name'), ('EMAIL', 'private@example.com'), ('DATE', '2026-12-20T10:00:00+09:00'))}}
        return subprocess.run(['git', *args], cwd=cwd or self.repo, env=env, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, name, content):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())

    def commit(self, message):
        self.git('add', '-A')
        self.git('commit', '-q', '--allow-empty', '-m', message)
        return self.git('rev-parse', 'HEAD')

    def env(self, **changes):
        return {'GITHUB_SHA': self.git('rev-parse', 'HEAD'), 'GITHUB_RUN_ID': '123', 'GITHUB_RUN_ATTEMPT': '1',
                'GITHUB_REPOSITORY': 'daishiman/senpai-lab', 'GITHUB_REF': 'refs/heads/main',
                'HISTORY_DATABASE_ID': DATABASE_ID, **changes}

    def test_files_pages_binary_and_deletions_come_from_git(self):
        self.write('site/src/pages/index.astro', '1\n3\n4\n')
        self.write('site/src/pages/日本語 名.astro', '1\n')
        self.write('site/public/image.png', b'\0\1\2')
        (self.repo / 'site/src/pages/old.astro').unlink()
        self.commit(STRUCTURED)
        payload = history.build_payload(self.env(), root=self.repo)
        latest, first = payload['changes']
        self.assertEqual(latest['stats'], {'files': 4, 'additions': 3, 'deletions': 2, 'binary': 1})
        files = {row['path']: row for row in latest['files']}
        self.assertEqual(files['site/src/pages/old.astro']['status'], 'D')
        self.assertEqual(files['site/src/pages/日本語 名.astro']['status'], 'A')
        self.assertIsNone(files['site/public/image.png']['additions'])
        self.assertIn({'path': '/', 'current': True}, latest['pages'])
        self.assertIn({'path': '/old/', 'current': False}, latest['pages'])
        self.assertEqual(latest['areas'], [{'name': '公開サイト', 'files': 4}])
        self.assertEqual((first['sha'], first['pr'], first['stats']['files']), (self.root_sha, 1, 2))
        self.assertFalse(payload['truncated'])
        # 作成者の氏名・連絡先は記録しない。
        self.assertNotIn('Private Name', history.encode(payload))
        self.assertNotIn('example.com', history.encode(payload))

    def test_merge_is_one_change_and_side_commits_are_not_separate(self):
        self.git('switch', '-q', '-c', 'topic')
        self.write('tools/growth/a.py', 'a\n')
        self.commit('途中の作業')
        self.git('switch', '-q', 'main')
        self.write('README.md', 'main\n')
        self.commit('別の変更')
        self.git('merge', '-q', '--no-ff', '-m', 'Merge pull request #7 from example/topic', 'topic')
        changes, _ = history.collect('HEAD', self.repo)
        self.assertEqual([row['title'] for row in changes], ['Merge pull request #7 from example/topic', '別の変更', '初期の公開'])
        self.assertEqual([row['path'] for row in changes[0]['files']], ['tools/growth/a.py'])
        self.assertEqual(changes[0]['pr'], 7)

    def test_limit_file_cap_and_size_cap_are_reported(self):
        for index in range(history.MAX_FILES + 5):
            self.write(f'docs/{index:02}.md', 'x\n' * (index + 1))
        self.commit('多数のファイル')
        self.commit('空の変更')
        payload = history.build_payload(self.env(), root=self.repo, limit=2)
        self.assertTrue(payload['truncated'])
        self.assertEqual([row['title'] for row in payload['changes']], ['空の変更', '多数のファイル'])
        many = payload['changes'][1]
        self.assertEqual((len(many['files']), many['stats']['files']), (history.MAX_FILES, history.MAX_FILES + 5))
        self.assertEqual(many['files'][0]['path'], 'docs/34.md')
        self.assertEqual(payload['changes'][0]['stats']['files'], 0)
        with patch.object(history, 'MAX_BYTES', 700):
            payload = history.build_payload(self.env(), root=self.repo)
        self.assertEqual(len(payload['changes']), 1)
        self.assertTrue(payload['truncated'])

    def test_shallow_boundary_is_unknown_instead_of_all_files_added(self):
        self.write('README.md', '1\n')
        self.commit('二つ目')
        self.write('README.md', '2\n')
        self.commit('三つ目')
        shallow = self.folder / 'shallow'
        self.git('clone', '-q', '--depth', '2', self.repo.as_uri(), str(shallow), cwd=self.folder)
        changes, truncated = history.collect('HEAD', shallow)
        self.assertEqual([row['title'] for row in changes], ['三つ目', '二つ目'])
        self.assertEqual(changes[0]['stats']['files'], 1)
        self.assertIsNone(changes[1]['stats'])
        self.assertEqual(changes[1]['files'], [])
        self.assertTrue(truncated)
        # fetch-depth が件数+1なら、対象の全件で差分を取得できる。
        changes, truncated = history.collect('HEAD', shallow, limit=1)
        self.assertEqual(changes[0]['stats']['files'], 1)
        self.assertTrue(truncated)

    def test_only_checked_out_main_of_production_repository_is_accepted(self):
        for changes in ({'GITHUB_REF': 'refs/pull/1/merge'}, {'GITHUB_REPOSITORY': 'other/senpai-lab'}, {'GITHUB_SHA': 'c' * 40},
                        {'GITHUB_SHA': '--all'}, {'GITHUB_RUN_ID': ''}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                history.build_payload(self.env(**changes), root=self.repo)

    def test_save_requires_success_of_same_run_and_replaces_one_row(self):
        client = D1Client()
        self.addCleanup(client.db.close)
        env = self.env()
        payload = history.build_payload(env, root=self.repo)
        sha = env['GITHUB_SHA']
        for values in ({'status': 'failure', 'stage': 'smoke'}, {'status': 'skipped', 'stage': 'verification'},
                       {'run_id': '999'}, {'attempt': 2}):
            with self.subTest(values=values):
                client.db.execute('DELETE FROM operation_runs')
                client.deployment(sha, **values)
                with self.assertRaises(ValueError):
                    history.save(env, client, payload)
                self.assertEqual(client.saved(), [])
        client.deployment(sha)
        history.save(env, client, payload)
        history.save(env, client, {**payload, 'changes': []})
        rows = client.saved()
        self.assertEqual([row[0] for row in rows], ['main'])
        self.assertEqual(json.loads(rows[0][1])['changes'], [])

    def test_cli_writes_preview_without_connection_and_hides_failure_details(self):
        output = self.folder / 'history.json'
        payload = history.build_payload(self.env(), root=self.repo)
        with patch.dict(os.environ, self.env()), patch.object(history, 'build_payload', return_value=payload), \
                patch.object(history, 'Cloudflare') as factory, patch('sys.stdout', new_callable=StringIO) as stdout:
            with patch.object(sys, 'argv', ['change_history.py', '--output', str(output)]):
                self.assertEqual(history.main(), 0)
            factory.assert_not_called()
            self.assertEqual(json.loads(output.read_text())['release']['sha'], self.root_sha)
            with patch.object(sys, 'argv', ['change_history.py']):
                factory.return_value.request.return_value = [{'success': True, 'results': [{'record_key': 'main'}]}]
                self.assertEqual(history.main(), 0)
                self.assertNotIn('初期の公開', stdout.getvalue())
                factory.return_value.request.side_effect = ValueError('private detail')
                with patch('sys.stderr', new_callable=StringIO) as stderr:
                    self.assertEqual(history.main(), 1)
                self.assertNotIn('private detail', stderr.getvalue())
        with patch.dict(os.environ, {'GITHUB_REF': 'refs/heads/other'}), patch.object(sys, 'argv', ['change_history.py']), \
                patch('sys.stderr', new_callable=StringIO), self.assertRaises(SystemExit) as result:
            runpy.run_path(history.__file__, run_name='__main__')
        self.assertEqual(result.exception.code, 1)


class WorkflowTest(unittest.TestCase):
    def test_history_runs_after_recorded_success_with_enough_git_depth(self):
        deploy = (ROOT / '.github/workflows/publishing-refresh.yml').read_text().split('\n  deploy:\n', 1)[1]
        self.assertEqual(re.findall(r'fetch-depth: (\d+)', deploy), [str(history.LIMIT + 1)])
        self.assertLess(deploy.index('cloudflare.py record --kind deployment'), deploy.index('change_history.py'))
        step = next(part for part in deploy.split('      - name: ') if 'change_history.py' in part)
        self.assertIn("if: success() && steps.monitor.outcome == 'success'", step)
        self.assertIn('continue-on-error: true', step)


if __name__ == '__main__':
    unittest.main()
