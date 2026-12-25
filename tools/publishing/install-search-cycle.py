#!/usr/bin/env python3
"""定点検索と毎時の取り直しの2つの定期ジョブをMacに登録する。"""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/growth'))
from operating_schedule import RETRY_TIMES, SEARCH_HOURS
from search_rounds import CONFIG
from monitor_common import PRIVATE, write_json

spec = importlib.util.spec_from_file_location('install_weekly', Path(__file__).with_name('install-weekly.py'))
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--subscription-only', action='store_true', required=True,
                        help='通常のサブスク利用のみ。APIキー・追加有料サービスは使用しない')
    parser.add_argument('--publication-repo', type=Path, default=PRIVATE / 'daily-site')
    args = parser.parse_args()
    daily_root = install.publication_root(args.publication_repo)
    PRIVATE.mkdir(parents=True, mode=0o700, exist_ok=True)
    config = PRIVATE / CONFIG
    previous = json.loads(config.read_text()) if config.is_file() else {}
    write_json(config, {**previous, 'enabled': True, 'subscription_only': args.subscription_only})
    script = ['/usr/bin/caffeinate', '-i', sys.executable, str(daily_root / 'tools/publishing/run-search-slot.py')]
    folder = PRIVATE / 'search-cycle'
    folder.mkdir(mode=0o700, exist_ok=True)
    # どちらも同じ処理を呼ぶ。違うのは開始時刻とログだけ。
    install.register('jp.senpai-lab.search-round', script, [install.at((h, 0)) for h in SEARCH_HOURS], folder / 'search.log', workdir=daily_root)
    install.register('jp.senpai-lab.search-retry', script, [install.at(time) for time in RETRY_TIMES], folder / 'retry.log', workdir=daily_root)
    install.unregister('jp.senpai-lab.search-improve')
    print(f'毎日{"・".join(map(str, SEARCH_HOURS))}時の定点検索と各回の評価・改善、{install.clock(RETRY_TIMES[0])}から{install.clock(RETRY_TIMES[-1])}までの毎時の取り直しを登録しました。')


if __name__ == '__main__':
    main()
