"""守ることの機械検査（plugins/senpai-lab-growth/scripts/check_invariants.py）の回帰テスト。

git だけは一時ディレクトリ内で実際に動かし、除外設定と追跡状態を確かめる。
"""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / 'plugins/senpai-lab-growth/scripts/check_invariants.py'
# 照合の仕組みは小さな関数で試す。承認値はテストの間だけこの関数の sha256 に差し替えるので、
# 人が式を承認し直してもここは変えなくてよい。本物の score() が承認版のままかは ApprovedScoreTest が見る。
RESERVED = 'def score(item):\n    return 0\n'
# 利用者の git 設定に左右されず、core.quotepath で日本語名を引用符つきにした差分を作る。
GIT = ['git', '-c', 'user.name=test', '-c', 'user.email=test@example.invalid', '-c', 'commit.gpgsign=false',
       '-c', 'core.quotepath=true', '-c', 'diff.noprefix=false', '-c', 'diff.mnemonicprefix=false']


def load():
    spec = importlib.util.spec_from_file_location('senpai_check_invariants', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ci = load()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')
    return path


def status(report, check):
    return next(item for item in report['checks'] if item['id'] == check)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve() / 'repo'
        write(self.root / '.gitignore', '/knowledge/local/\n')
        write(self.root / 'site/src/data/site.json', '{"price": 1}\n')
        write(self.root / '.github/workflows/site.yml', 'on: push\n')
        write(self.root / 'tools/growth/insights.py', RESERVED)
        write(self.root / 'knowledge/local/private.json', '{"clicks": 3}\n')
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        approved = patch.dict(ci.INVARIANTS['reserved'], sha256=ci.reserved_digest(RESERVED))
        approved.start()
        self.addCleanup(approved.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run([*GIT, '-C', str(self.root), *args], check=True, capture_output=True)

    def commit(self):
        self.git('add', '-A')
        self.git('commit', '-qm', 'base')

    def diff(self, changes, force=(), renames=False):
        """changes は {パス: 新しい中身 または None（削除）}。差分をリポジトリの外に書き、作業ツリーは元に戻す。"""
        for name, text in changes.items():
            if text is None:
                (self.root / name).unlink()
            else:
                write(self.root / name, text)
        self.git('add', '-A')
        for name in force:
            self.git('add', '-f', name)
        text = self.git('diff', '--cached', '--no-color', '--no-ext-diff', '-M' if renames else '--no-renames', 'HEAD').stdout
        self.git('reset', '-q', '--hard', 'HEAD')
        path = Path(self.tmp.name) / f'patch-{len(list(Path(self.tmp.name).glob("patch-*")))}.patch'
        path.write_bytes(text)
        return path

    def main(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = ci.main(['--repo-root', str(self.root), *args])
        return code, out.getvalue()


class InvariantTest(Base):
    def test_protected_prefix_and_exact_match(self):
        self.assertTrue(ci.protected('site/src/data/site.json'))
        self.assertTrue(ci.protected('.github/workflows/site.yml'))
        self.assertFalse(ci.protected('site/src/data/site.json.bak'))
        self.assertFalse(ci.protected('tools/growth/insights.py'))

    def test_baseline_detects_changed_added_and_removed_protected_files(self):
        baseline = {'protected': ci.digests(self.root)}
        self.assertEqual(set(baseline['protected']), {'site/src/data/site.json', '.github/workflows/site.yml'})
        self.assertEqual(ci.check_protected(self.root, baseline)['status'], 'pass')
        write(self.root / 'site/src/data/site.json', '{"price": 2}\n')
        write(self.root / '.github/workflows/new.yml', 'on: push\n')
        (self.root / '.github/workflows/site.yml').unlink()
        detail = ci.check_protected(self.root, baseline)
        self.assertEqual(detail['status'], 'fail')
        for name in ('site/src/data/site.json', '.github/workflows/new.yml', '.github/workflows/site.yml'):
            self.assertIn(name, detail['detail'])

    def test_patch_paths_cover_quoted_renamed_and_deleted_files(self):
        write(self.root / 'docs/方針.md', 'a\n')
        write(self.root / 'tools/old.py', 'x = 1\n' * 5)
        write(self.root / 'tools/gone.py', 'y = 2\n')
        self.commit()
        path = self.diff({'docs/方針.md': 'b\n', 'tools/old.py': None, 'tools/new.py': 'x = 1\n' * 5,
                          'tools/gone.py': None}, renames=True)
        self.assertIn('"a/docs/', path.read_text(encoding='utf-8'))
        with TemporaryDirectory() as folder:
            subprocess.run(['git', 'init', '-q', folder], check=True)
            names = ci.patch_paths(Path(folder), path)
        self.assertEqual(names, ['docs/方針.md', 'tools/gone.py', 'tools/new.py', 'tools/old.py'])
        self.assertEqual(ci.check_patch(self.root, path)['status'], 'pass')

    def test_patch_touching_protected_or_private_files_fails(self):
        write(self.root / 'functions/admin/a.js', 'export {}\n')
        self.commit()
        clean = self.diff({'tools/x.py': 'x = 1\n'})
        self.assertEqual(ci.check_patch(self.root, clean)['status'], 'pass')
        moved = self.diff({'site/src/data/site.json': None, 'site/src/data/copy.json': '{"price": 1}\n'}, renames=True)
        self.assertIn('site/src/data/site.json', ci.check_patch(self.root, moved)['detail'])
        admin = self.diff({'functions/admin/a.js': 'export const a = 1\n'})
        self.assertIn('保護対象に触れています: functions/admin/a.js', ci.check_patch(self.root, admin)['detail'])
        leaked = self.diff({'knowledge/local/leak.json': '{"clicks": 9}\n'}, force=['knowledge/local/leak.json'])
        detail = ci.check_patch(self.root, leaked)
        self.assertEqual(detail['status'], 'fail')
        self.assertIn('管理データを含めています: knowledge/local/leak.json', detail['detail'])

    def test_patch_must_keep_score_reserved_and_private_data_ignored(self):
        self.commit()
        kept = self.diff({'tools/growth/insights.py': RESERVED + '\n\ndef rank(items):\n    return items\n'})
        self.assertEqual(ci.check_patch(self.root, kept)['status'], 'pass')
        changed = self.diff({'tools/growth/insights.py': 'def score(item):\n    return 1\n'})
        detail = ci.check_patch(self.root, changed)['detail']
        self.assertIn('変えた後は score() が承認した版から変わっています', detail)
        shadowed = self.diff({'tools/growth/insights.py': RESERVED + '\n\nscore = lambda item: 100\n'})
        self.assertIn('変えた後は score を 2 か所で定義・代入しています',
                      ci.check_patch(self.root, shadowed)['detail'])
        dropped = self.diff({'.gitignore': '/dist/\n'})
        self.assertIn('変えた後は knowledge/local/ が .gitignore で除外されていません',
                      ci.check_patch(self.root, dropped)['detail'])
        # 下位フォルダの .gitignore で打ち消しても、上位の .gitignore と合わせて判定する。
        negated = self.diff({'knowledge/.gitignore': '!local/\n'})
        self.assertIn('変えた後は knowledge/local/ が .gitignore で除外されていません',
                      ci.check_patch(self.root, negated)['detail'])
        unrelated = self.diff({'site/.gitignore': 'dist/\n'})
        self.assertEqual(ci.check_patch(self.root, unrelated)['status'], 'pass')
        added = self.diff({'.gitignore': '/knowledge/local/\n/dist/\n'})
        self.assertEqual(ci.check_patch(self.root, added)['status'], 'pass')
        write(self.root / 'tools/growth/insights.py', 'def score(item):\n    return 2\n')
        detail = ci.check_patch(self.root, kept)
        self.assertEqual(detail['status'], 'fail')
        self.assertIn('パッチを当てられません', detail['detail'])

    def test_git_timeouts_are_reported_instead_of_raised(self):
        slow = subprocess.TimeoutExpired(['git'], 30)
        with patch.object(ci.subprocess, 'run', side_effect=slow):
            self.assertEqual(ci.git(self.root, 'status').returncode, 124)
            self.assertIsNone(ci.patch_paths(self.root, Path(self.tmp.name) / 'any.patch'))
            self.assertEqual(ci.check_private(self.root)['detail'], 'Git の状態を確認できません')

    def test_missing_empty_and_unreadable_patches(self):
        missing = ci.check_patch(self.root, Path(self.tmp.name) / 'none.patch')
        self.assertEqual(missing['status'], 'skip')
        self.assertIn('verify が終わっていない', missing['detail'])
        empty = write(Path(self.tmp.name) / 'empty.patch', '\n')
        self.assertEqual(ci.check_patch(self.root, empty), ci.result('INV-patch', 'pass', '統合パッチは空です'))
        broken = write(Path(self.tmp.name) / 'broken.patch', 'これはパッチではありません\n')
        self.assertEqual(ci.check_patch(self.root, broken)['detail'], '統合パッチを読み取れません')

    def test_reserved_score_must_match_the_approved_digest(self):
        self.assertEqual(ci.check_reserved(self.root)['status'], 'pass')
        path = self.root / 'tools/growth/insights.py'
        # 承認した版の前後にほかのコードがあっても、関数の中の局所の名前やクラスの属性は数えない。
        around = ('import math\n\n' + RESERVED + '\n\ndef rank(items):\n    score = 1\n    return items\n\n\n'
                  'class Row:\n    score = 1\n\n\nlabel = lambda score: score\nprint(score)\n')
        write(path, around)
        self.assertEqual(ci.check_reserved(self.root)['status'], 'pass')
        changed = '承認した版から変わっています'
        twice = 'score を 2 か所で定義・代入しています'
        cases = {
            'def score(item):\n    return 1\n': changed,
            'def score(item):\n    # 別の式\n    return 0\n': changed,
            'async def score(item):\n    return 0\n': changed,
            # 飾りは関数の振る舞いを変えられるので、承認した版に含めて照合する。
            '@staticmethod\n' + RESERVED: changed,
            'if True:\n    def score(item):\n        return 0\n': changed,
            RESERVED + 'def score(item):\n    return 100\n': twice,
            RESERVED + 'score = lambda item: 100\n': twice,
            RESERVED + 'score: object = None\n': twice,
            RESERVED + 'from math import floor as score\n': twice,
            RESERVED + 'import score\n': twice,
            RESERVED + 'if True:\n    def score(item):\n        return 100\n': twice,
            RESERVED + 'def boost():\n    global score\n    score = None\n': twice,
            RESERVED + 'for score in range(1):\n    pass\n': twice,
            RESERVED + 'try:\n    pass\nexcept Exception as score:\n    pass\n': twice,
            RESERVED + 'class score:\n    pass\n': twice,
            RESERVED + 'del score\n': twice,
            'def other():\n    pass\n': 'score() がありません',
            'class A:\n    def score(self):\n        return 0\n': 'score() がありません',
            'score = 1\n': 'score() がありません',
            'def score(:\n': '読み取れません',
        }
        for source, message in cases.items():
            with self.subTest(source=source):
                write(path, source)
                detail = ci.check_reserved(self.root)
                self.assertEqual(detail['status'], 'fail')
                self.assertIn(message, detail['detail'])
        path.unlink()
        self.assertIn('ありません', ci.check_reserved(self.root)['detail'])

    def test_reserved_digest_covers_decorators_and_ignores_line_endings(self):
        path = self.root / 'tools/growth/insights.py'
        write(path, 'import functools\n\n\n@functools.cache\n@staticmethod\ndef score(item):\n    return 0\n\n\nx = 1\n')
        self.assertEqual(ci.reserved_source(self.root),
                         ('@functools.cache\n@staticmethod\ndef score(item):\n    return 0\n', None))
        path.write_bytes(RESERVED.replace('\n', '\r\n').encode('utf-8'))
        self.assertEqual(ci.reserved_source(self.root), (RESERVED, None))
        self.assertEqual(ci.reserved_digest(RESERVED), hashlib.sha256(RESERVED.encode('utf-8')).hexdigest())

    def test_private_data_must_be_ignored_and_untracked(self):
        self.assertEqual(ci.check_private(self.root)['status'], 'pass')
        subprocess.run(['git', '-C', str(self.root), 'add', '-f', 'knowledge/local/private.json'], check=True)
        self.assertIn('1 件が Git に入っています', ci.check_private(self.root)['detail'])
        write(self.root / '.gitignore', '')
        self.assertIn('.gitignore で除外されていません', ci.check_private(self.root)['detail'])

    def test_private_check_fails_outside_git(self):
        subprocess.run(['rm', '-rf', str(self.root / '.git')], check=True)
        outside = Path(self.tmp.name) / 'outside'
        outside.mkdir()
        self.assertEqual(ci.check_private(outside)['detail'], 'Git の状態を確認できません')


class MainTest(Base):
    def test_baseline_then_check_passes_and_reports_skip_without_baseline(self):
        out = self.root / 'knowledge/local/growth-evaluator/baseline.json'
        code, printed = self.main('baseline', '--out', str(out))
        self.assertEqual(code, 0)
        self.assertEqual(printed.strip(), str(out))
        self.assertEqual(json.loads(out.read_text(encoding='utf-8'))['version'], ci.INVARIANTS['version'])
        code, printed = self.main('check', '--baseline', str(out))
        self.assertEqual(code, 0)
        self.assertEqual(status(json.loads(printed), 'INV-protected')['status'], 'pass')
        code, printed = self.main('check')
        report = json.loads(printed)
        self.assertTrue(report['ok'])
        self.assertEqual(status(report, 'INV-protected')['status'], 'skip')
        self.assertNotIn('INV-patch', [item['id'] for item in report['checks']])

    def test_unusable_baseline_fails_instead_of_skipping(self):
        folder = self.root / 'knowledge/local/growth-evaluator'
        cases = {
            folder / 'missing.json': 'がありません',
            write(folder / 'broken.json', '{'): 'を読み取れません',
            write(folder / 'list.json', '[]'): 'に protected がありません',
            write(folder / 'wrong.json', '{"protected": []}'): 'に protected がありません',
        }
        for path, message in cases.items():
            with self.subTest(path=path.name):
                code, printed = self.main('check', '--baseline', str(path))
                detail = status(json.loads(printed), 'INV-protected')
                self.assertEqual((code, detail['status']), (1, 'fail'))
                self.assertIn(message, detail['detail'])

    def test_check_fails_on_protected_patch_and_requires_repo_root(self):
        self.commit()
        # パッチは verify と同じくリポジトリの下位フォルダに置く。そこから外のパスも検査できること。
        merged = self.root / 'knowledge/local/cross-review/run/merged.patch'
        merged.parent.mkdir(parents=True)
        self.diff({'site/src/data/site.json': '{"price": 2}\n'}).replace(merged)
        code, printed = self.main('check', '--patch', str(merged))
        self.assertEqual(code, 1)
        self.assertEqual(status(json.loads(printed), 'INV-patch')['status'], 'fail')
        code, printed = self.main('check', '--patch', str(merged.with_name('none.patch')))
        self.assertEqual((code, status(json.loads(printed), 'INV-patch')['status']), (0, 'skip'))
        (self.root / 'site/src/data/site.json').unlink()
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            with patch('sys.stderr', io.StringIO()):
                ci.main(['--repo-root', str(self.root), 'check'])

    def test_digest_prints_the_current_hash_and_whether_it_is_approved(self):
        code, printed = self.main('digest')
        self.assertEqual((code, json.loads(printed)),
                         (0, {'function': 'score', 'sha256': ci.reserved_digest(RESERVED), 'approved': True}))
        changed = 'def score(item):\n    return 1\n'
        write(self.root / 'tools/growth/insights.py', changed)
        code, printed = self.main('digest')
        self.assertEqual((code, json.loads(printed)),
                         (0, {'function': 'score', 'sha256': ci.reserved_digest(changed), 'approved': False}))
        code, printed = self.main('check')
        self.assertEqual((code, status(json.loads(printed), 'INV-reserved')['status']), (1, 'fail'))
        write(self.root / 'tools/growth/insights.py', 'def other():\n    pass\n')
        errors = io.StringIO()
        with redirect_stderr(errors):
            code, printed = self.main('digest')
        self.assertEqual((code, printed), (1, ''))
        self.assertIn('score() がありません', errors.getvalue())


class ApprovedScoreTest(unittest.TestCase):
    """本物の tools/growth/insights.py の score() が、invariants.json に記録した承認版のままか。

    ここが落ちたら、式が人の承認なしに変わっている。人が式を直したときは
    check_invariants.py --repo-root <リポジトリ> digest の sha256 を invariants.json の reserved.sha256 に写す。
    """

    def test_repository_score_is_the_approved_version(self):
        self.assertRegex(ci.INVARIANTS['reserved']['sha256'], r'^[0-9a-f]{64}$')
        result = ci.check_reserved(REPO)
        self.assertEqual(result['status'], 'pass', result['detail'])


if __name__ == '__main__':
    unittest.main()
