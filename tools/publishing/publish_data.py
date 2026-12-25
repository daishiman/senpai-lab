"""信頼済みのデータ更新を、検査済みのプレビューに反映する共通処理。"""

import fcntl
from hashlib import sha256
from importlib.util import find_spec
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/monitoring'))
from monitor_common import PRIVATE, atomic_write, write_json


def workspace_name(root):
    """作業場所の名前。日次と読みものは別のコピーで動くため、書きかけと停止の記録も分ける。"""
    return f'{Path(root).name}-{text_version(str(root))[:8]}'


def preparing_file(private, root):
    """書き換える前に残す記録。強制停止で残った変更を、次の実行が自分の書きかけだと確かめるために使う。"""
    return private / f'site-update-{workspace_name(root)}.json'


def text_version(text):
    return sha256(text.encode('utf-8')).hexdigest()


def browser_python():
    """画面検査に使うPython。定期実行用の環境にPlaywrightがなければ、検索観測と同じくPATHのpython3を使う。"""
    return sys.executable if find_spec('playwright') else shutil.which('python3') or sys.executable


def publish_data(data_path, previous, updated, report_dir, *, text=None, images=(), fetch_images=None):
    """text は、書式を保って一部だけを書き換えるときの全文。updated と同じ内容に限る。

    images は、fetch_images が新しく保存する画像の場所。反映しなかったときと途中で止まったときは、一緒に片づける。
    """
    if text is not None and json.loads(text) != updated:
        raise ValueError('反映する全文とデータが一致しません')
    PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (PRIVATE / 'site-update.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _publish_data(data_path, previous, text or json.dumps(updated, ensure_ascii=False, indent=2) + '\n', report_dir, images, fetch_images)


def _publish_data(data_path, previous, candidate, report_dir, images=(), fetch_images=None):
    if json.loads(data_path.read_text()) != previous:
        raise ValueError('反映対象のデータが変更されました')
    original = data_path.read_text()
    created = [path for path in images if not path.exists()]
    write_json(preparing_file(PRIVATE, ROOT), {'checkout': str(ROOT), 'file': str(data_path.relative_to(ROOT)), 'images': [str(path.relative_to(ROOT)) for path in created],
                                               'base': text_version(original), 'candidate': text_version(candidate)})
    try:
        if fetch_images:
            fetch_images()
        atomic_write(data_path, candidate)
        with TemporaryDirectory(prefix='.site-build-', dir=ROOT / 'site') as directory:
            staging = Path(directory) / 'dist'
            pins = json.loads((ROOT / 'site/package.json').read_text())['volta']
            npm = ['volta', 'run', '--node', pins['node'], '--npm', pins['npm'], 'npm'] if shutil.which('volta') else ['npm']
            commands = [[*npm, '--prefix', 'site', 'run', 'check'],
                        [*npm, '--prefix', 'site', 'run', 'build', '--', '--outDir', str(staging)],
                        [sys.executable, 'tools/aio/公開前チェック.py', '--dist', str(staging)]]
            for command in commands:
                subprocess.run(command, cwd=ROOT, check=True, timeout=180)
            browser = [browser_python(), 'tools/site-quality/quality.py', '--dist', str(staging), '--output', str(report_dir / 'quality')]
            chrome = Path('/Applications/Brave Browser.app/Contents/MacOS/Brave Browser')
            if chrome.is_file():
                browser.extend(['--chrome', str(chrome)])
            subprocess.run(browser, cwd=ROOT, check=True, timeout=300)
            node = [*npm[:-1], 'node'] if npm[0] == 'volta' else ['node']
            fingerprint = subprocess.check_output([*node, 'scripts/build-fingerprint.mjs'], cwd=ROOT / 'site', text=True, timeout=20).strip()
            if data_path.read_text() != candidate or json.loads((staging / 'build-info.json').read_text())['sourceFingerprint'] != fingerprint:
                raise ValueError('検査中にソースが変更されました。再確認が必要です')
            live = ROOT / 'site/dist'
            # 復元自体が失敗しても一時ビルドの後片付けで旧プレビューを失わない。
            backup = ROOT / 'site' / ('.site-rollback-' + Path(directory).name.removeprefix('.site-build-'))
            if live.exists():
                live.rename(backup)
            try:
                staging.rename(live)
            except OSError:
                if backup.exists():
                    try:
                        backup.rename(live)
                    except OSError as error:
                        raise ValueError(f'旧プレビューを保存しました。復元先を確認してください: {backup}') from error
                raise
            if backup.exists():
                shutil.rmtree(backup, ignore_errors=True)
    except BaseException:
        if data_path.read_text() == candidate:
            atomic_write(data_path, original)
        for path in created:
            path.unlink(missing_ok=True)
        raise


def written_record(private, root):
    """この作業場所の書きかけの記録。作業場所ごとに分ける前の1件も読む。どちらもなければ None。"""
    return next((path for path in (preparing_file(private, root), private / 'site-update.json') if path.is_file()), None)


def own_write(root, private, changed, untracked, committed):
    """残っている変更が、書きかけの記録と完全に一致するか。引数は restore_interrupted と同じ。"""
    try:
        record = json.loads(written_record(private, root).read_text(encoding='utf-8'))
        file = record['file']
        return (record['checkout'] == str(root) and record['base'] == text_version(committed(file)) and set(untracked) <= set(record.get('images', []))
                and changed in ([], [file])
                and (not changed or record['candidate'] == text_version((root / file).read_text(encoding='utf-8'))))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        return False


def restore_interrupted(root, private, changed, untracked, committed):
    """書きかけの記録と完全に一致する変更だけを、元の内容へ戻す。戻したときだけ True。

    changed は内容が変わったファイル、untracked は新しくできたファイル。committed は、コミット済みの内容を返す関数。
    どれか1つでも一致しなければ、人の作業かもしれないため触らない。別の処理が書き換えている途中なら、戻さずに BlockingIOError とする。
    """
    if not written_record(private, root):
        return False
    with (private / 'site-update.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        same = own_write(root, private, changed, untracked, committed)
        if same:
            for name in untracked:
                (root / name).unlink()
            for name in changed:
                atomic_write(root / name, committed(name))
        return same
