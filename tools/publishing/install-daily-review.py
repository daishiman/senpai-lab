#!/usr/bin/env python3
"""毎日1回の確認の定期ジョブをMacに登録し、止めた自動検索のジョブを外す。"""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/growth'))
from operating_schedule import RETRY_TIMES, REVIEW_HOUR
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
    script = ['/usr/bin/caffeinate', '-i', sys.executable, str(daily_root / 'tools/publishing/run-daily-review.py')]
    folder = PRIVATE / 'search-cycle'
    folder.mkdir(mode=0o700, exist_ok=True)
    # 11時に終わらなかった日は、予備の時刻に同じ処理が続きから進める。
    times = ((REVIEW_HOUR, 0), *RETRY_TIMES)
    install.register('jp.senpai-lab.daily-review', script, [install.at(time) for time in times], folder / 'review.log', workdir=daily_root)
    for retired in ('search-round', 'search-retry', 'search-improve'):
        install.unregister(f'jp.senpai-lab.{retired}')
    print(f'毎日{install.clock(times[0])}の確認（予備 {"・".join(map(install.clock, RETRY_TIMES))}）を登録しました。画面の自動検索のジョブは外しました。')


if __name__ == '__main__':
    main()
