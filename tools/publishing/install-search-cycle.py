#!/usr/bin/env python3
"""既存のMac運用に定点検索・統合改善・欠測補完を登録する。"""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
import subprocess

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/growth'))
from search_rounds import HOURS, CONFIG
from monitor_common import PRIVATE, write_json

spec = importlib.util.spec_from_file_location('install_weekly', Path(__file__).with_name('install-weekly.py'))
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)


def publication_root(destination):
    """検索観測の記録を共有する、日次公開専用のクリーンなコピーを用意する。"""
    target = destination.expanduser().resolve()
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(['git', 'clone', '--branch', 'main', 'https://github.com/daishiman/senpai-lab.git', str(target)], check=True)
    if target == ROOT.resolve() or not (target / '.git').is_dir() or not (target / 'tools/publishing/run-weekly-scheduled.py').is_file():
        raise ValueError('日次公開専用のリポジトリを確認してください')
    shared = ROOT / 'knowledge/local'
    shared.mkdir(parents=True, exist_ok=True, mode=0o700)
    link = target / 'knowledge/local'
    if not link.exists() and not link.is_symlink():
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(shared, target_is_directory=True)
    if link.resolve() != shared.resolve():
        raise ValueError('公開用コピーの観測記録の共有先が一致しません')
    # .gitignoreのディレクトリ指定はシンボリックリンクには適用されない。
    # 専用コピーだけで共有リンクを未追跡扱いから外す。
    exclude = target / '.git/info/exclude'
    exclude.parent.mkdir(parents=True, exist_ok=True)
    rules = exclude.read_text() if exclude.is_file() else ''
    if '/knowledge/local' not in rules.splitlines():
        exclude.write_text(rules.rstrip('\n') + '\n/knowledge/local\n')
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--subscription-only', action='store_true', required=True,
                        help='通常のサブスク利用のみ。APIキー・追加有料サービスは使用しない')
    parser.add_argument('--publication-repo', type=Path, default=PRIVATE / 'daily-site')
    args = parser.parse_args()
    daily_root = publication_root(args.publication_repo)
    PRIVATE.mkdir(parents=True, mode=0o700, exist_ok=True)
    config = PRIVATE / CONFIG
    previous = json.loads(config.read_text()) if config.is_file() else {}
    write_json(config, {**previous, 'enabled': True, 'subscription_only': args.subscription_only})
    script = ['/usr/bin/caffeinate', '-i', sys.executable, str(ROOT / 'tools/publishing/run-search-slot.py'), '--publication-repo', str(daily_root)]
    folder = PRIVATE / 'search-cycle'
    folder.mkdir(mode=0o700, exist_ok=True)
    install.register('jp.senpai-lab.search-round', script,
                     [{'Hour': h, 'Minute': 0} for h in HOURS], folder / 'search.log')
    install.register('jp.senpai-lab.search-improve', [*script, '--evening'],
                     {'Hour': 21, 'Minute': 30}, folder / 'improve.log', workdir=daily_root)
    install.register('jp.senpai-lab.search-retry', script,
                     [{'Hour': h, 'Minute': 30} for h in range(7, 21)], folder / 'retry.log')
    print('毎日7時・13時・19時の定点検索、各回の評価・統合改善、未取得分の再試行と21時30分の再開を登録しました。')


if __name__ == '__main__':
    main()
