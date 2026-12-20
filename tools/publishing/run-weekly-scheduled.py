#!/usr/bin/env python3
"""専用のクリーンな公開用コピーで週次更新を実行し、検査済みの記事PRを反映する。"""

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/monitoring'))
from monitor_common import write_json
from reconcile import JST

REPO = 'daishiman/senpai-lab'
PUBLIC_UPDATE = re.compile(r'^site/src/(?:data/(?:weekly-readings|seo-overrides)\.json|assets/youtube/[A-Za-z0-9_-]{11}\.jpg)$')


def command(*args, timeout=120):
    return subprocess.check_output(args, cwd=ROOT, text=True, timeout=timeout).strip()


def synchronize():
    if command('git', 'branch', '--show-current') != 'main' or command('git', 'status', '--porcelain'):
        raise ValueError('週次公開用のmainに未処理の変更があります')
    if command('git', 'remote', 'get-url', 'origin').rstrip('/') not in (
            f'https://github.com/{REPO}', f'https://github.com/{REPO}.git', f'git@github.com:{REPO}.git'):
        raise ValueError('週次公開用のリポジトリが一致しません')
    lock_file = ROOT / 'site/package-lock.json'
    original_lock = lock_file.read_bytes()
    command('git', 'fetch', 'origin', 'main')
    command('git', 'merge', '--ff-only', 'origin/main')
    if not (ROOT / 'site/node_modules').is_dir() or lock_file.read_bytes() != original_lock:
        pins = json.loads((ROOT / 'site/package.json').read_text())['volta']
        npm = ['volta', 'run', '--node', pins['node'], '--npm', pins['npm'], 'npm'] if shutil.which('volta') else ['npm']
        command(*npm, '--prefix', 'site', 'ci', '--no-audit', '--no-fund', timeout=300)


def merge_article_pr(record_path):
    record = json.loads(record_path.read_text(encoding='utf-8'))
    if (record.get('status') != 'submitted' or record.get('mergedAt')
            or not all(record.get(name) for name in ('pr', 'branch', 'commit'))):
        return
    pr = record['pr']
    branch = record['branch']
    commit = record['commit']
    if not re.fullmatch(r'feat/weekly-\d{4}-\d{2}-\d{2}', branch):
        return  # 週次記事用ではない過去の配信記録
    fields = 'state,headRefOid,headRefName,baseRefName,files,mergedAt'
    info = json.loads(command('gh', 'pr', 'view', pr, '--repo', REPO, '--json', fields))
    paths = [item['path'] for item in info['files']]
    if (info['headRefOid'] != commit or info['headRefName'] != branch or info['baseRefName'] != 'main'
            or not paths or not all(PUBLIC_UPDATE.fullmatch(path) for path in paths)):
        raise ValueError('検査対象の週次更新PRと一致しません')
    if 'site/src/data/weekly-readings.json' not in paths:
        return  # 記事を含まない改善PRは、既存の運用と同じ扱い。
    if info['state'] == 'OPEN':
        command('gh', 'pr', 'checks', pr, '--repo', REPO, '--required', '--watch', '--interval', '15', timeout=1200)
        command('gh', 'pr', 'merge', pr, '--repo', REPO, '--squash', '--match-head-commit', commit)
        info = json.loads(command('gh', 'pr', 'view', pr, '--repo', REPO, '--json', fields))
    if info['state'] != 'MERGED' or not info.get('mergedAt'):
        raise ValueError('CI合格後の統合を確認できません')
    record.update(mergedAt=info['mergedAt'], detail='検査に合格した週次記事PRをmainへ統合しました。公開CIで本番配信を検査します。')
    write_json(record_path, record)
    synchronize()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--vault', type=Path, required=True)
    args = cli.parse_args()
    try:
        synchronize()
        history = ROOT / 'knowledge/local/releases'
        # 前回CIの待機中にMacが中断された場合も、記事PRを一度だけ扱う。
        for path in sorted(history.glob('*.json'))[-3:]:
            merge_article_pr(path)
        subprocess.run([sys.executable, str(ROOT / 'plugins/senpai-lab-growth/scripts/run.py'),
                        '--repo-root', str(ROOT), 'weekly', '--vault', str(args.vault)], cwd=ROOT, check=True)
        today = history / f'{datetime.now(JST).date().isoformat()}.json'
        if today.is_file():
            merge_article_pr(today)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f'週次公開処理を保留しました（{type(error).__name__}）: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
