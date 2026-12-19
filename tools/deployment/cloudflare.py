"""GitHub Actionsから本番Pages・D1の接続を照合し、配信記録を残す。"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from urllib.request import Request, urlopen
from urllib.error import URLError

ROOT = Path(__file__).resolve().parents[2]
API = 'https://api.cloudflare.com/client/v4'
IDENTIFIER = re.compile(r'^[0-9a-f]{32}$')
DATABASE = re.compile(r'^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$')
PROJECT = re.compile(r'^[a-z0-9-]{1,58}$')
DATABASES = {'ADMIN_CONTACTS': ('CONTACTS_DATABASE_ID', 'contacts'), 'ANALYTICS_HISTORY_DB': ('HISTORY_DATABASE_ID', 'analytics')}


def required(env, key, pattern):
    value = env.get(key, '')
    if not pattern.fullmatch(value):
        raise ValueError(f'{key} の設定を確認してください')
    return value


class Cloudflare:
    def __init__(self, env=os.environ, opener=urlopen):
        self.account = required(env, 'CLOUDFLARE_ACCOUNT_ID', IDENTIFIER)
        self.token = env.get('CLOUDFLARE_API_TOKEN', '')
        if not self.token or '\n' in self.token or '\r' in self.token:
            raise ValueError('Cloudflare APIトークンの設定を確認してください')
        self.opener = opener

    def request(self, method, path, payload=None):
        request = Request(f'{API}/accounts/{self.account}/{path}', method=method,
                          headers={'Authorization': 'Bearer ' + self.token, 'Content-Type': 'application/json'},
                          data=None if payload is None else json.dumps(payload, ensure_ascii=False).encode())
        with self.opener(request, timeout=30) as response:
            value = json.load(response)
        if not value.get('success'):
            raise ValueError('Cloudflare APIの処理が失敗しました')
        return value['result']

    def query(self, database, sql, params):
        result = self.request('POST', f'd1/database/{database}/query', {'sql': sql, 'params': [str(value) for value in params]})
        if not isinstance(result, list) or not result or not all(item.get('success') is True for item in result):
            raise ValueError('D1の書き込みを確認できません')


def deployment_config(env, client, output):
    project = required(env, 'PAGES_PROJECT', PROJECT)
    namespace = required(env, 'ANALYTICS_KV_ID', IDENTIFIER)
    ids = {binding: required(env, key, DATABASE) for binding, (key, _) in DATABASES.items()}
    if len(set(ids.values())) != len(ids):
        raise ValueError('問い合わせDBと分析DBのIDが重複しています')
    # IDが設定したAccount内に存在することを、配信やDB変更に先立って照合する。
    existing = {binding: client.request('GET', f'd1/database/{database}') for binding, database in ids.items()}
    client.request('GET', f'storage/kv/namespaces/{namespace}')
    path = f'pages/projects/{project}'
    info = client.request('GET', path)
    if info.get('production_branch') != 'main' or info.get('source'):
        raise ValueError('PagesをDirect Upload・本番ブランチmainに設定してください')
    production = info.get('deployment_configs', {}).get('production') or {}
    wanted = {'d1_databases': {binding: {'id': database} for binding, database in ids.items()},
              'kv_namespaces': {'ADMIN_ANALYTICS': {'namespace_id': namespace}}}
    # 既存の接続を勝手に別DBへ切り替えない。未設定の接続だけを追加する。
    changed = {}
    for kind, bindings in wanted.items():
        merged = dict(production.get(kind) or {})
        for binding, value in bindings.items():
            if binding in merged and merged[binding] != value:
                raise ValueError(f'{binding} の既存バインディングと一致しません')
            merged[binding] = value
        if merged != (production.get(kind) or {}):
            changed[kind] = merged
    if changed:
        client.request('PATCH', path, {'deployment_configs': {'production': changed}})
    config = {'name': project, 'account_id': client.account, 'compatibility_date': '2026-04-28',
              'd1_databases': [{'binding': binding, 'database_id': database,
                                'database_name': existing[binding]['name'],
                                'migrations_dir': str(ROOT / 'migrations' / DATABASES[binding][1])}
                               for binding, database in ids.items()]}
    output.write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')
    print('本番Pagesと2つのD1、分析KVの設定を照合しました。')


def monitor_config(env, output):
    project = required(env, 'PAGES_PROJECT', PROJECT)
    database = required(env, 'HISTORY_DATABASE_ID', DATABASE)
    domain_ready = env.get('DOMAIN_CONNECTED') == 'true'
    origin = env.get('SITE_ORIGIN') if domain_ready else f'https://{project}.pages.dev'
    if domain_ready and origin != 'https://senpai-lab.com':
        raise ValueError('監視する独自ドメインを確認してください')
    config = {'name': f'{project}-monitor', 'main': str(ROOT / 'tools/deployment/health-worker.mjs'),
              'compatibility_date': '2026-04-28', 'account_id': required(env,'CLOUDFLARE_ACCOUNT_ID',IDENTIFIER),
              'workers_dev': False, 'preview_urls': False, 'triggers': {'crons': ['*/30 * * * *']},
              'observability': {'enabled': True},
              'vars': {'PUBLIC_ORIGIN': origin, 'RELEASE_SHA': required(env,'GITHUB_SHA',re.compile(r'[0-9a-f]{40}'))},
              'd1_databases': [{'binding': 'ANALYTICS_HISTORY_DB', 'database_id': database, 'database_name': 'senpai-lab-analytics-history'}]}
    output.write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')


def record(env, client, output, *, kind, status, stage, restore_folder=None):
    run_id = required(env, 'GITHUB_RUN_ID', re.compile(r'\d+'))
    attempt = int(required(env, 'GITHUB_RUN_ATTEMPT', re.compile(r'\d+')))
    commit = required(env, 'GITHUB_SHA', re.compile(r'[0-9a-f]{40}'))
    repo = required(env, 'GITHUB_REPOSITORY', re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+'))
    entry = {'run_id': run_id, 'attempt': attempt, 'kind': kind, 'commit_sha': commit,
             'status': status, 'stage': stage, 'run_url': f'https://github.com/{repo}/actions/runs/{run_id}',
             'checked_at': datetime.now(timezone.utc).isoformat()}
    output.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if client is not None:
        database = required(env, 'HISTORY_DATABASE_ID', DATABASE)
        client.query(database, '''INSERT INTO operation_runs(run_id,attempt,kind,commit_sha,status,stage,run_url,checked_at)
          VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(run_id,attempt,kind) DO UPDATE SET
          status=excluded.status,stage=excluded.stage,checked_at=excluded.checked_at''', list(entry.values()))
        restore = {}
        if restore_folder:
            for binding in DATABASES:
                path = restore_folder / f'{binding}.json'
                if path.is_file():
                    # 復元地点だけを抽出する。CLIの詳細ログや資格情報は公開成果物に含めない。
                    found = re.search(r'\b(?:[0-9a-f]{8}-){2,3}[0-9a-f]{24,64}\b',path.read_text(),re.I)
                    if found:
                        restore[binding] = found.group(0)
        if restore:
            client.query(database, "INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at) VALUES('deployment_restore',?,?,?) ON CONFLICT(kind,record_key) DO UPDATE SET payload_json=excluded.payload_json,updated_at=excluded.updated_at",
                         [f'{run_id}-{attempt}',json.dumps(restore),entry['checked_at']])
    print(f'{kind} {status} の記録を保存しました。')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    prepare = sub.add_parser('prepare')
    prepare.add_argument('--output', type=Path, required=True)
    prepare.add_argument('--monitor-output', type=Path)
    log = sub.add_parser('record')
    log.add_argument('--output', type=Path, required=True)
    log.add_argument('--kind', choices=['deployment', 'health'], required=True)
    log.add_argument('--status', choices=['success', 'failure', 'cancelled', 'skipped'], required=True)
    log.add_argument('--stage', choices=['verification', 'migration', 'upload', 'smoke', 'monitor', 'complete', 'public-check'], required=True)
    log.add_argument('--artifact-only', action='store_true')
    log.add_argument('--restore-folder', type=Path)
    args = parser.parse_args()
    try:
        if args.action == 'prepare':
            deployment_config(os.environ, Cloudflare(), args.output)
            if args.monitor_output:
                monitor_config(os.environ,args.monitor_output)
        else:
            # D1が未準備の初回失敗でも、GitHub側のログは保持する。
            record(os.environ, None, args.output, kind=args.kind, status=args.status, stage=args.stage)
            if not args.artifact_only:
                record(os.environ, Cloudflare(), args.output, kind=args.kind, status=args.status, stage=args.stage, restore_folder=args.restore_folder)
    except (OSError, URLError, ValueError, KeyError, TypeError) as error:
        print(f'Cloudflare連携の処理に失敗しました（{type(error).__name__}）。設定とGitHub実行記録を確認してください。', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
