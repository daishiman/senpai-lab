"""信頼済みのデータ更新を、検査済みのプレビューに反映する共通処理。"""

import fcntl
from importlib.util import find_spec
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/monitoring'))
from monitor_common import PRIVATE, atomic_write


def browser_python():
    """画面検査に使うPython。定期実行用の環境にPlaywrightがなければ、検索観測と同じくPATHのpython3を使う。"""
    return sys.executable if find_spec('playwright') else shutil.which('python3') or sys.executable


def publish_data(data_path, previous, updated, report_dir, *, text=None):
    """text は、書式を保って一部だけを書き換えるときの全文。updated と同じ内容に限る。"""
    if text is not None and json.loads(text) != updated:
        raise ValueError('反映する全文とデータが一致しません')
    PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (PRIVATE / 'site-update.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _publish_data(data_path, previous, text or json.dumps(updated, ensure_ascii=False, indent=2) + '\n', report_dir)


def _publish_data(data_path, previous, candidate, report_dir):
    if json.loads(data_path.read_text()) != previous:
        raise ValueError('反映対象のデータが変更されました')
    original = data_path.read_text()
    atomic_write(data_path, candidate)
    try:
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
        raise
