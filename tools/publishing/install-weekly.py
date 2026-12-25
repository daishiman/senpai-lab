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
from monitor_common import PRIVATE, atomic_write
from operating_schedule import COLLECT_TIME, READINGS_TIME


def at(time):
    return {'Hour': time[0], 'Minute': time[1]}


def clock(time):
    return f'{time[0]}時{time[1]:02d}分' if time[1] else f'{time[0]}時'


def register(label, program, calendar, log, *, at_load=False, workdir=ROOT):
    agent = Path.home() / 'Library/LaunchAgents' / (label + '.plist')
    agent.parent.mkdir(parents=True, exist_ok=True)
    domain = f'gui/{os.getuid()}'
    if subprocess.run(['/bin/launchctl', 'print', f'{domain}/{label}'], capture_output=True).returncode == 0:
        subprocess.run(['/bin/launchctl', 'bootout', f'{domain}/{label}'], check=True)
    plist = {
        'Label': label, 'ProgramArguments': program, 'WorkingDirectory': str(workdir),
        'EnvironmentVariables': {'PATH': os.pathsep.join([str(Path.home() / directory) for directory in ('.grok/bin', '.local/bin')] + ['/usr/local/bin', str(Path.home() / '.volta/bin'), '/opt/homebrew/bin', '/Library/Frameworks/Python.framework/Versions/3.11/bin', '/usr/bin', '/bin', '/usr/sbin', '/sbin'])},
        'StartCalendarInterval': calendar, 'RunAtLoad': at_load,
        'StandardOutPath': str(log), 'StandardErrorPath': str(log),
    }
    agent.write_bytes(plistlib.dumps(plist))
    agent.chmod(0o600)
    subprocess.run(['/usr/bin/plutil', '-lint', str(agent)], check=True)
    subprocess.run(['/bin/launchctl', 'bootstrap', domain, str(agent)], check=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--vault', type=Path, required=True)
    cli.add_argument('--weekly-repo', type=Path, help='公開用mainの専用クリーンなコピー')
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

    script = [str(ROOT / 'plugins/senpai-lab-growth/scripts/run.py'), '--repo-root', str(ROOT)]
    if args.weekly_repo:
        weekly_root = args.weekly_repo.expanduser().resolve(strict=True)
        entry = weekly_root / 'tools/publishing/run-weekly-scheduled.py'
        if not (weekly_root / '.git').is_dir() or not entry.is_file():
            cli.error('週次公開用のmainのコピーを確認してください')
        weekly_command = [sys.executable, str(entry), '--vault', str(vault)]
    else:
        weekly_root = ROOT
        weekly_command = [sys.executable, *script, 'weekly', '--vault', str(vault), '--scheduled']
    register('jp.senpai-lab.weekly-readings', weekly_command, at(READINGS_TIME),
             folder / 'scheduler.log', at_load=not bool(args.weekly_repo), workdir=weekly_root)
    python = PRIVATE / 'analytics-venv/bin/python3'
    if not python.is_file():
        cli.error('日次集計のPython環境を準備してください')
    register('jp.senpai-lab.analytics', [str(python), *script, 'collect'],
             at(COLLECT_TIME), PRIVATE / 'アクセス日次集計.log', at_load=True)
    print(f'毎日{clock(COLLECT_TIME)}の集計と、編集予定日の{clock(READINGS_TIME)}の読みものを登録しました。')


if __name__ == '__main__':
    main()
