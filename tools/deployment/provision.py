"""初回だけ実行する本番Cloudflare資源とGitHub Actionsの接続設定。"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.error import URLError

from cloudflare import Cloudflare, ROOT, deployment_config

PROJECT = 'senpai-lab'


def read_token(path):
    path = path.expanduser().resolve(strict=True)
    if path.is_relative_to(ROOT) or path.stat().st_mode & 0o077:
        raise ValueError('トークンファイルは作業ツリー外に保存し、権限を600にしてください')
    token = path.read_text().strip()
    if not token or '\n' in token or '\r' in token:
        raise ValueError('トークンファイルには1行のAPIトークンを保存してください')
    return token


def find_or_create(client, route, field, name, payload):
    # ページング対象のアカウントでも同名の既存リソースがあれば再利用する。
    page = 1
    matches = []
    while True:
        rows = client.request('GET', f'{route}?page={page}&per_page=100')
        matches.extend(row for row in rows if row.get(field) == name)
        if len(rows) < 100:
            break
        page += 1
    if len(matches) > 1:
        raise ValueError(f'{name} が複数あるため接続先を確認してください')
    return matches[0] if matches else client.request('POST', route, payload)


def resources(client):
    project = find_or_create(client, 'pages/projects', 'name', PROJECT, {'name': PROJECT, 'production_branch': 'main'})
    if project.get('production_branch') != 'main' or project.get('source'):
        raise ValueError('既存Pagesの配信経路を確認してください')
    contact = find_or_create(client, 'd1/database', 'name', 'senpai-lab-contacts', {'name': 'senpai-lab-contacts'})
    history = find_or_create(client, 'd1/database', 'name', 'senpai-lab-analytics-history', {'name': 'senpai-lab-analytics-history'})
    kv = find_or_create(client, 'storage/kv/namespaces', 'title', 'senpai-lab-admin-analytics', {'title': 'senpai-lab-admin-analytics'})
    return {'CLOUDFLARE_ACCOUNT_ID': client.account, 'SENPAI_PAGES_PROJECT': PROJECT,
            'SENPAI_CONTACTS_DATABASE_ID': contact['uuid'], 'SENPAI_HISTORY_DATABASE_ID': history['uuid'],
            'SENPAI_ANALYTICS_KV_ID': kv['id']}


def api(repo, route, method='GET', body=None):
    command = ['gh', 'api', '--method', method, f'repos/{repo}' + (f'/{route}' if route else '')]
    if body is not None:
        command += ['--input', '-']
    result = subprocess.run(command, input=None if body is None else json.dumps(body), text=True,
                            capture_output=True, check=True, timeout=30)
    return json.loads(result.stdout) if result.stdout.strip() else None


def variables(repo, route, values, *, replace=False):
    current = {item['name']: item['value'] for item in api(repo, route)['variables']}
    for name, value in values.items():
        if name in current and current[name] != value:
            if not replace:
                raise ValueError(f'GitHubの既存変数 {name} と一致しません')
            api(repo, f'{route}/{name}', 'PATCH', {'name': name, 'value': value})
        elif name not in current:
            api(repo, route, 'POST', {'name': name, 'value': value})


def configure_github(repo, values, token, *, enable):
    repository = api(repo, '')
    if repository['full_name'] != repo or repository['default_branch'] != 'main':
        raise ValueError('公開リポジトリを確認してください')
    environment = 'environments/production'
    api(repo, environment, 'PUT', {'deployment_branch_policy': {'protected_branches': False, 'custom_branch_policies': True}})
    policies = api(repo, f'{environment}/deployment-branch-policies')['branch_policies']
    if any(policy['name'] != 'main' for policy in policies):
        raise ValueError('本番環境の既存ブランチポリシーを確認してください')
    if not policies:
        api(repo, f'{environment}/deployment-branch-policies', 'POST', {'name': 'main', 'type': 'branch'})
    variables(repo, f'{environment}/variables', {'SENPAI_PAGES_PROJECT': values['SENPAI_PAGES_PROJECT']})
    # ghは標準入力から値を読み、Secretの暗号化・登録を行う。コマンド引数へは載せない。
    secrets = {'CLOUDFLARE_API_TOKEN': token, **{name:value for name,value in values.items() if name!='SENPAI_PAGES_PROJECT'}}
    for name,value in secrets.items():
        subprocess.run(['gh', 'secret', 'set', name, '--repo', repo, '--env', 'production'],
                       input=value, text=True, check=True, timeout=30)
    variables(repo, 'actions/variables', {'SENPAI_SITE_ORIGIN': 'https://senpai-lab.com'})
    existing = {item['name']: item['value'] for item in api(repo, 'actions/variables')['variables']}
    if 'SENPAI_CUSTOM_DOMAIN_CONNECTED' not in existing:
        variables(repo, 'actions/variables', {'SENPAI_CUSTOM_DOMAIN_CONNECTED': 'false'})
    if enable:
        variables(repo, 'actions/variables', {'SENPAI_DEPLOY_ENABLED': 'true'}, replace=True)
    elif 'SENPAI_DEPLOY_ENABLED' not in existing:
        variables(repo, 'actions/variables', {'SENPAI_DEPLOY_ENABLED': 'false'})


def local_config(values, token_path):
    folder = Path.home() / '.senpai-lab'
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / 'admin-analytics.json'
    data = {'origin': 'https://senpai-lab.com', 'account_id': values['CLOUDFLARE_ACCOUNT_ID'],
            'namespace_id': values['SENPAI_ANALYTICS_KV_ID'], 'history_database_id': values['SENPAI_HISTORY_DATABASE_ID'],
            'token_file': str(token_path.expanduser().resolve())}
    if path.exists():
        existing = json.loads(path.read_text())
        for key in ('account_id', 'namespace_id', 'history_database_id'):
            if existing.get(key) and existing[key] != data[key]:
                raise ValueError(f'既存のMac同期設定 {key} と一致しません')
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.chmod(0o600)
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--account-id', required=True)
    parser.add_argument('--token-file', required=True, type=Path)
    parser.add_argument('--sync-token-file', type=Path, help='Macの日次同期用の別のKV・D1編集トークン')
    parser.add_argument('--repo', required=True)
    parser.add_argument('--enable', action='store_true', help='接続設定の完了後、本番mainの自動配信を有効化する')
    args = parser.parse_args()
    try:
        if args.repo != 'daishiman/senpai-lab':
            raise ValueError('senpai-labの公開リポジトリを指定してください')
        sync_path = args.sync_token_file or args.token_file
        read_token(sync_path)
        token = read_token(args.token_file)
        env = {**os.environ, 'CLOUDFLARE_ACCOUNT_ID': args.account_id, 'CLOUDFLARE_API_TOKEN': token}
        client = Cloudflare(env)
        values = resources(client)
        with TemporaryDirectory() as directory:
            deployment_config({**env, 'PAGES_PROJECT':values['SENPAI_PAGES_PROJECT'],
                               'CONTACTS_DATABASE_ID':values['SENPAI_CONTACTS_DATABASE_ID'],
                               'HISTORY_DATABASE_ID':values['SENPAI_HISTORY_DATABASE_ID'],
                               'ANALYTICS_KV_ID':values['SENPAI_ANALYTICS_KV_ID']}, client, Path(directory) / 'd1.json')
        local_config(values, sync_path)
        configure_github(args.repo, values, token, enable=args.enable)
    except (OSError, URLError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
        print(f'本番接続の設定が完了しませんでした（{type(error).__name__}）。既存の資源とトークンの権限を確認してください。', file=sys.stderr)
        return 1
    print('本番Pages・D1・KVとGitHub Actions、Macの集計同期を設定しました。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
