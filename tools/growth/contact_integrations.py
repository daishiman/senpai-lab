"""Macから問い合わせ用CodexとGmailの連携を定期実行する。"""

import argparse
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import plistlib
import secrets
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/monitoring'))
from monitor_common import PRIVATE, JST, CONTACT_CONFIG_NAME, CONTACT_JOBS, write_json

MODES = {mode: interval for mode, (interval, _) in CONTACT_JOBS.items()}
CONFIG_NAME = CONTACT_CONFIG_NAME


def configure(private, activation=None, confirmed=False):
    private.mkdir(mode=0o700, parents=True, exist_ok=True)
    config = private / CONFIG_NAME
    settings = json.loads(config.read_text()) if config.is_file() else {}
    if not isinstance(settings, dict):
        raise ValueError('問い合わせ連携の設定形式を確認してください')
    for name, filename in (('codex_worker_secret_file', 'contact-ai-worker-secret'),
                           ('gmail_inbound_secret_file', 'contact-gmail-inbound-secret')):
        secret = private / filename
        if not secret.exists():
            fd = os.open(secret, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, 'w') as file:
                file.write(secrets.token_urlsafe(48) + '\n')
        settings.setdefault(name, str(secret))
    settings.setdefault('gmail_label_id', 'Label_45')
    settings.setdefault('codex_auto_reload_off_confirmed', False)
    if confirmed:
        settings['codex_auto_reload_off_confirmed'] = True
    for mode in MODES:
        flag = mode + '_enabled'
        settings.setdefault(flag, False)
        if activation is not None:
            settings[flag] = activation
    if settings['codex_enabled'] and not settings['codex_auto_reload_off_confirmed']:
        raise ValueError('Codexの追加クレジット自動購入がオフか確認してください')
    write_json(config, settings)
    return settings


def run_job(mode, private=PRIVATE):
    try:
        config = private / CONFIG_NAME
        if not config.is_file():
            return 0
        with config.open() as handle:
            settings = json.load(handle)
            config_version = os.fstat(handle.fileno()).st_mtime_ns
        if not isinstance(settings, dict):
            raise ValueError('問い合わせ連携の設定形式を確認してください')
        if settings.get(mode + '_enabled') is not True:
            return 0
        lock = private / f'contact-{mode}.lock'
        with lock.open('a') as handle:
            lock.chmod(0o600)
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 0
            if mode == 'codex':
                from contact_codex import run
            else:
                from gmail_inbound import run
            if mode == 'codex' and settings.get('codex_auto_reload_off_confirmed') is not True:
                return 1
            code = run(private, settings)
            write_json(private / f'contact-{mode}-heartbeat.json', {
                'checked_at': datetime.now(JST).isoformat(timespec='seconds'), 'exit_code': code,
                'config_version': config_version,
            })
            return code
    except (OSError, ValueError, TypeError):
        print('問い合わせ連携の設定を確認してください。', flush=True)
        return 1


def register(private, agent_dir):
    agent_dir.mkdir(parents=True, exist_ok=True)
    for mode, interval in MODES.items():
        label = f'jp.senpai-lab.contact-{mode}'
        path = agent_dir / (label + '.plist')
        job = f'gui/{os.getuid()}/{label}'
        if subprocess.run(['/bin/launchctl', 'print', job], capture_output=True).returncode == 0:
            subprocess.run(['/bin/launchctl', 'bootout', job], check=True)
        log = private / f'contact-{mode}.log'
        log.touch(mode=0o600, exist_ok=True)
        log.chmod(0o600)
        plist = {'Label': label, 'ProgramArguments': [sys.executable, str(Path(__file__).resolve()), 'run', mode],
                 'WorkingDirectory': str(ROOT), 'StartInterval': interval, 'RunAtLoad': True,
                 'EnvironmentVariables': {'PATH': '/usr/local/bin:/opt/homebrew/bin:' + str(Path.home() / '.volta/bin') + ':/usr/bin:/bin:/usr/sbin:/sbin'},
                 'StandardOutPath': str(log), 'StandardErrorPath': str(log)}
        path.write_bytes(plistlib.dumps(plist))
        path.chmod(0o600)
        subprocess.run(['/usr/bin/plutil', '-lint', str(path)], check=True)
        subprocess.run(['/bin/launchctl', 'bootstrap', f'gui/{os.getuid()}', str(path)], check=True)


def main(argv=None, private=PRIVATE):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    execute = actions.add_parser('run')
    execute.add_argument('mode', choices=MODES)
    install = actions.add_parser('install')
    mode = install.add_mutually_exclusive_group()
    mode.add_argument('--activate', action='store_true')
    mode.add_argument('--deactivate', action='store_true')
    install.add_argument('--auto-reload-off-confirmed', action='store_true')
    args = parser.parse_args(argv)
    if args.action == 'run':
        return run_job(args.mode, private)
    try:
        activation = True if args.activate else False if args.deactivate else None
        configure(private, activation, args.auto_reload_off_confirmed)
        register(private, Path.home() / 'Library/LaunchAgents')
    except (OSError, ValueError, subprocess.SubprocessError):
        print('問い合わせ連携の登録に失敗しました。設定を確認してください。', file=sys.stderr)
        return 1
    print('問い合わせ連携のMac定期処理を登録しました。', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
