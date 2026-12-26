#!/usr/bin/env python3
"""プラグインの日次集計と読みものの更新をMacに登録する。"""

import argparse
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/monitoring'))
sys.path.insert(0, str(ROOT / 'tools/growth'))
sys.path.insert(0, str(ROOT / 'plugins/senpai-lab-growth/scripts'))
from monitor_common import PRIVATE, atomic_write
from operating_schedule import COLLECT_TIME, READINGS_TIME
from run import acquire

# 定期ジョブが専用コピーから起動するプログラム。
ENTRIES = ('tools/publishing/run-daily-review.py', 'tools/publishing/run-weekly-scheduled.py', 'plugins/senpai-lab-growth/scripts/run.py')


def at(time):
    return {'Hour': time[0], 'Minute': time[1]}


def clock(time):
    return f'{time[0]}時{time[1]:02d}分' if time[1] else f'{time[0]}時'


def publication_root(destination):
    """定期ジョブを動かす、mainに追従する専用コピーを用意する。記録はこのフォルダと共有する。"""
    target = destination.expanduser().resolve()
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(['git', 'clone', '--branch', 'main', 'https://github.com/daishiman/senpai-lab.git', str(target)], check=True)
    if target == ROOT.resolve() or not (target / '.git').is_dir() or not any((target / name).is_file() for name in ENTRIES):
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
    try:
        with acquire(PRIVATE):
            follow_main(target)
    except BlockingIOError:
        raise ValueError('検索・集計の実行中です。終わってから登録してください') from None
    return target


def follow_main(target):
    """専用コピーを最新のmainへ進める。登録する起動方法がmainにまだ無ければ、登録しない。"""
    def git(*args):
        return subprocess.run(['git', *args], cwd=target, check=True, capture_output=True, text=True).stdout.strip()
    if git('branch', '--show-current') != 'main' or git('status', '--porcelain'):
        raise ValueError('専用コピーに公開途中の変更があります。公開が終わってから登録してください')
    git('fetch', 'origin', 'main')
    git('merge', '--ff-only', 'origin/main')
    if any(not (target / name).is_file() or (target / name).read_bytes() != (ROOT / name).read_bytes() for name in ENTRIES):
        raise ValueError('このフォルダとmainで定期ジョブの起動方法が違います。mainへ統合し、このフォルダも最新のmainにしてから登録してください')


def unregister(label):
    """登録を外し、その設定ファイルの場所を返す。登録が無ければ何もしない。"""
    agent = Path.home() / 'Library/LaunchAgents' / (label + '.plist')
    job = f'gui/{os.getuid()}/{label}'
    if subprocess.run(['/bin/launchctl', 'print', job], capture_output=True).returncode == 0:
        subprocess.run(['/bin/launchctl', 'bootout', job], check=True)
    agent.unlink(missing_ok=True)
    return agent


def register(label, program, calendar, log, *, at_load=False, workdir=ROOT):
    agent = unregister(label)
    agent.parent.mkdir(parents=True, exist_ok=True)
    plist = {
        'Label': label, 'ProgramArguments': program, 'WorkingDirectory': str(workdir),
        'EnvironmentVariables': {'PATH': os.pathsep.join([str(Path.home() / directory) for directory in ('.grok/bin', '.local/bin')] + ['/usr/local/bin', str(Path.home() / '.volta/bin'), '/opt/homebrew/bin', '/Library/Frameworks/Python.framework/Versions/3.11/bin', '/usr/bin', '/bin', '/usr/sbin', '/sbin'])},
        'StartCalendarInterval': calendar, 'RunAtLoad': at_load,
        'StandardOutPath': str(log), 'StandardErrorPath': str(log),
    }
    agent.write_bytes(plistlib.dumps(plist))
    agent.chmod(0o600)
    subprocess.run(['/usr/bin/plutil', '-lint', str(agent)], check=True)
    subprocess.run(['/bin/launchctl', 'bootstrap', f'gui/{os.getuid()}', str(agent)], check=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--vault', type=Path, required=True)
    cli.add_argument('--weekly-repo', type=Path, help='公開用mainの専用クリーンなコピー')
    cli.add_argument('--publication-repo', type=Path, default=PRIVATE / 'daily-site', help='検索・評価・集計を動かす、mainに追従する専用コピー')
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument('--enable-ai', action='store_true', help='追加クレジット自動購入がオフと確認済みの場合に指定')
    mode.add_argument('--disable-ai', action='store_true')
    args = cli.parse_args()
    vault = args.vault.expanduser().resolve(strict=True)
    if not vault.is_dir() or vault.is_relative_to(ROOT):
        cli.error('公開ワークツリー外のObsidian Vaultを指定してください')
    folder = PRIVATE / 'weekly-readings'
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    config = PRIVATE / 'weekly-readings.json'
    settings = json.loads(config.read_text()) if config.exists() else {}
    settings.setdefault('ai_enabled', False)
    settings.setdefault('auto_reload_off_confirmed', False)
    if args.enable_ai:
        settings.update(ai_enabled=True, auto_reload_off_confirmed=True)
    elif args.disable_ai:
        settings.update(ai_enabled=False, auto_reload_off_confirmed=False)
    atomic_write(config, json.dumps(settings, ensure_ascii=False, indent=2) + '\n')

    if args.weekly_repo:
        weekly_root = args.weekly_repo.expanduser().resolve(strict=True)
        entry = weekly_root / 'tools/publishing/run-weekly-scheduled.py'
        if not (weekly_root / '.git').is_dir() or not entry.is_file():
            cli.error('週次公開用のmainのコピーを確認してください')
        weekly_command = [sys.executable, str(entry), '--vault', str(vault)]
    else:
        weekly_root = ROOT
        weekly_command = [sys.executable, str(ROOT / 'plugins/senpai-lab-growth/scripts/run.py'), '--repo-root', str(ROOT), 'weekly', '--vault', str(vault), '--scheduled']
    register('jp.senpai-lab.weekly-readings', weekly_command, at(READINGS_TIME),
             folder / 'scheduler.log', at_load=not bool(args.weekly_repo), workdir=weekly_root)
    python = PRIVATE / 'analytics-venv/bin/python3'
    if not python.is_file():
        cli.error('日次集計のPython環境を準備してください')
    daily_root = publication_root(args.publication_repo)
    register('jp.senpai-lab.analytics', [str(python), str(daily_root / 'plugins/senpai-lab-growth/scripts/run.py'), '--repo-root', str(daily_root), 'collect'],
             at(COLLECT_TIME), PRIVATE / 'アクセス日次集計.log', at_load=True, workdir=daily_root)
    print(f'毎日{clock(COLLECT_TIME)}の集計と、編集予定日の{clock(READINGS_TIME)}の読みものを登録しました。')


if __name__ == '__main__':
    main()
