"""WranglerのD1ローカル実装でも本番と同じマイグレーションを検査する。"""
import argparse
import json
from pathlib import Path
import subprocess

from migrations import ROOT
from cloudflare import COMPATIBILITY_DATE, monitor_config


def check(output):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    config = output / 'wrangler.json'
    config.write_text(json.dumps({'name': 'senpai-migration-check', 'compatibility_date': COMPATIBILITY_DATE,
        'd1_databases': [
            {'binding': 'ADMIN_CONTACTS', 'database_name': 'local-contacts',
             'database_id': '00000000-0000-4000-8000-000000000001', 'migrations_dir': str(ROOT / 'migrations/contacts')},
            {'binding': 'ANALYTICS_HISTORY_DB', 'database_name': 'local-analytics',
             'database_id': '00000000-0000-4000-8000-000000000002', 'migrations_dir': str(ROOT / 'migrations/analytics')},
        ]}), encoding='utf-8')
    for binding in ('ADMIN_CONTACTS', 'ANALYTICS_HISTORY_DB'):
        command = ['npm', 'exec', '--yes', '--package=wrangler@4.84.1', '--', 'wrangler', 'd1', 'migrations',
                   'apply', binding, '--config', str(config), '--local', '--persist-to', str(output / 'data')]
        subprocess.run(command, cwd=ROOT, check=True)
        subprocess.run(command, cwd=ROOT, check=True)
    worker = output / 'monitor.json'
    monitor_config({'PAGES_PROJECT':'senpai-lab','HISTORY_DATABASE_ID':'00000000-0000-4000-8000-000000000002',
                    'CLOUDFLARE_ACCOUNT_ID':'0'*32,'GITHUB_SHA':'0'*40},worker)
    subprocess.run(['npm','exec','--yes','--package=wrangler@4.84.1','--','wrangler','deploy','--dry-run','--config',str(worker),'--outdir',str(output/'worker')],cwd=ROOT,check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    check(parser.parse_args().output)
