#!/usr/bin/env python3
"""既存のMac運用に1日3回の検索・1日1回の統合改善を登録する。"""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/growth'))
from search_rounds import HOURS, CONFIG
from monitor_common import PRIVATE, write_json

spec = importlib.util.spec_from_file_location('install_weekly', Path(__file__).with_name('install-weekly.py'))
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--subscription-only', action='store_true', required=True,
                        help='通常のサブスク利用のみ。APIキー・追加有料サービスは使用しない')
    args = parser.parse_args()
    PRIVATE.mkdir(parents=True, mode=0o700, exist_ok=True)
    config = PRIVATE / CONFIG
    previous = json.loads(config.read_text()) if config.is_file() else {}
    write_json(config, {**previous, 'enabled': True, 'subscription_only': args.subscription_only})
    script = ['/usr/bin/caffeinate', '-i', sys.executable, str(ROOT / 'plugins/senpai-lab-growth/scripts/run.py'), '--repo-root', str(ROOT)]
    folder = PRIVATE / 'search-cycle'
    folder.mkdir(mode=0o700, exist_ok=True)
    install.register('jp.senpai-lab.search-round', [*script, 'search-round'],
                     [{'Hour': h, 'Minute': 0} for h in HOURS], folder / 'search.log')
    install.register('jp.senpai-lab.search-improve', [*script, 'search-improve'],
                     {'Hour': 21, 'Minute': 30}, folder / 'improve.log')
    print('検索 7時・13時・19時、統合改善 21時30分を登録しました。')


if __name__ == '__main__':
    main()
