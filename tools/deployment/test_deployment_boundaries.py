"""配信と初期接続の境界を合成値だけで検査する。外部APIやCLIはモックする。"""

from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError

import check_local_migrations as local_check
import cloudflare as cf
import provision


ENV = {
    'CLOUDFLARE_ACCOUNT_ID': 'a' * 32,
    'CLOUDFLARE_API_TOKEN': 'synthetic-only-token',
    'PAGES_PROJECT': 'senpai-lab',
    'ANALYTICS_KV_ID': 'b' * 32,
    'CONTACTS_DATABASE_ID': '00000000-0000-4000-8000-000000000001',
    'HISTORY_DATABASE_ID': '00000000-0000-4000-8000-000000000002',
    'GITHUB_RUN_ID': '123',
    'GITHUB_RUN_ATTEMPT': '2',
    'GITHUB_SHA': 'c' * 40,
    'GITHUB_REPOSITORY': 'daishiman/senpai-lab',
}
REPO = ENV['GITHUB_REPOSITORY']
VALUES = {
    'CLOUDFLARE_ACCOUNT_ID': ENV['CLOUDFLARE_ACCOUNT_ID'],
    'SENPAI_PAGES_PROJECT': ENV['PAGES_PROJECT'],
    'SENPAI_CONTACTS_DATABASE_ID': ENV['CONTACTS_DATABASE_ID'],
    'SENPAI_HISTORY_DATABASE_ID': ENV['HISTORY_DATABASE_ID'],
    'SENPAI_ANALYTICS_KV_ID': ENV['ANALYTICS_KV_ID'],
}


class LocalFixtureTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(prefix='senpai-test-deployment-')
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.output = self.folder / 'output.json'


class CloudflareBoundaryTest(LocalFixtureTest):
    def test_request_only_sends_expected_payload_and_checks_service_success(self):
        opener = Mock(side_effect=[
            BytesIO(b'{"success":true,"result":{"name":"fixture"}}'),
            BytesIO(b'{"success":true,"result":[]}'),
            BytesIO(b'{"success":false,"errors":[{"message":"fixture"}]}'),
        ])
        client = cf.Cloudflare(ENV, opener=opener)
        self.assertEqual(client.request('GET', 'pages/projects'), {'name': 'fixture'})
        request = opener.call_args.args[0]
        self.assertEqual(request.full_url, f'{cf.API}/accounts/{client.account}/pages/projects')
        self.assertEqual(request.get_method(), 'GET')
        self.assertIsNone(request.data)
        self.assertEqual(request.get_header('Authorization'), 'Bearer ' + ENV['CLOUDFLARE_API_TOKEN'])
        self.assertEqual(opener.call_args.kwargs['timeout'], 30)
        self.assertEqual(client.request('PATCH', 'pages/projects/fixture', {'name': '合成'}), [])
        request = opener.call_args.args[0]
        self.assertEqual(request.get_method(), 'PATCH')
        self.assertEqual(json.loads(request.data), {'name': '合成'})
        with self.assertRaises(ValueError):
            client.request('GET', 'pages/projects/missing')

    def test_reject_invalid_configuration_before_service_call(self):
        opener = Mock()
        for token in ('', 'one\ntwo', 'one\rtwo'):
            with self.subTest(token=repr(token)), self.assertRaises(ValueError):
                cf.Cloudflare({**ENV, 'CLOUDFLARE_API_TOKEN': token}, opener=opener)
        with self.assertRaises(ValueError):
            cf.Cloudflare({**ENV, 'CLOUDFLARE_ACCOUNT_ID': 'invalid'}, opener=opener)
        opener.assert_not_called()

    def test_query_checks_all_statement_receipts(self):
        client = cf.Cloudflare(ENV, opener=Mock())
        database = ENV['CONTACTS_DATABASE_ID']
        with patch.object(client, 'request', return_value=[{'success': True}, {'success': True}]) as send:
            client.query(database, 'SELECT ?, ?', [1, 'fixture'])
            send.assert_called_once_with('POST', f'd1/database/{database}/query',
                                         {'sql': 'SELECT ?, ?', 'params': ['1', 'fixture']})
            for invalid in ({'success': True}, [], [{'success': True}, {'success': False}], [{'success': 1}]):
                send.return_value = invalid
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    client.query(database, 'SELECT 1', [])

    def test_matching_bindings_are_not_patched_and_duplicate_ids_are_rejected(self):
        client = Mock(account=ENV['CLOUDFLARE_ACCOUNT_ID'])
        client.request.side_effect = [
            {'name': 'senpai-lab-contacts', 'uuid': ENV['CONTACTS_DATABASE_ID']},
            {'name': 'senpai-lab-analytics-history', 'uuid': ENV['HISTORY_DATABASE_ID']},
            {'title': 'senpai-lab-admin-analytics', 'id': ENV['ANALYTICS_KV_ID']},
            {'name':'senpai-lab','production_branch': 'main', 'deployment_configs': {'production': {
                'compatibility_date': cf.COMPATIBILITY_DATE, 'compatibility_flags': ['nodejs_compat'],
                'd1_databases': {
                    'ADMIN_CONTACTS': {'id': ENV['CONTACTS_DATABASE_ID']},
                    'ANALYTICS_HISTORY_DB': {'id': ENV['HISTORY_DATABASE_ID']},
                },
                'kv_namespaces': {'ADMIN_ANALYTICS': {'namespace_id': ENV['ANALYTICS_KV_ID']}},
            }}},
        ]
        with patch('builtins.print') as shown:
            cf.deployment_config(ENV, client, self.output)
        self.assertIn('サイト内検索のAI：接続なし', shown.call_args.args[0])
        self.assertTrue(self.output.is_file())
        self.assertEqual([entry.args[0] for entry in client.request.call_args_list], ['GET'] * 4)
        client.reset_mock()
        with self.assertRaises(ValueError):
            cf.deployment_config({**ENV, 'CONTACTS_DATABASE_ID': ENV['HISTORY_DATABASE_ID']}, client, self.output)
        client.request.assert_not_called()

    def test_monitor_rejects_unexpected_production_domain(self):
        with self.assertRaises(ValueError):
            cf.monitor_config({**ENV, 'DOMAIN_CONNECTED': 'true', 'SITE_ORIGIN': 'https://other.invalid'}, self.output)
        self.assertFalse(self.output.exists())

    def test_restore_record_keeps_only_recognized_restore_points(self):
        client = Mock()
        restore = self.folder / 'restore-fixture'
        restore.mkdir()
        stamp = '12345678-12345678-abcdef1234567890abcdef12'
        (restore / 'ADMIN_CONTACTS.json').write_text(f'fixture diagnostic, restore point {stamp}')
        cf.record(ENV, client, self.output, kind='deployment', status='success', stage='complete', restore_folder=restore)
        self.assertEqual(client.query.call_count, 2)
        database, sql, params = client.query.call_args.args
        self.assertEqual(database, ENV['HISTORY_DATABASE_ID'])
        self.assertIn('deployment_restore', sql)
        self.assertEqual(json.loads(params[1]), {'ADMIN_CONTACTS': stamp})
        self.assertNotIn('fixture diagnostic', self.output.read_text())
        client.reset_mock()
        (restore / 'ADMIN_CONTACTS.json').write_text('invalid restore fixture')
        cf.record(ENV, client, self.output, kind='deployment', status='failure', stage='migration', restore_folder=restore)
        client.query.assert_called_once()

    def test_cli_prepares_optional_monitor_and_keeps_artifact_on_record_failure(self):
        with patch.dict(os.environ, ENV, clear=True), patch.object(cf, 'Cloudflare') as factory:
            client = factory.return_value
            monitor = self.folder / 'monitor.json'
            with patch.object(cf, 'deployment_config') as prepare, patch.object(cf, 'monitor_config') as prepare_monitor:
                for extra in ([], ['--monitor-output', str(monitor)]):
                    with patch.object(sys, 'argv', ['cloudflare.py', 'prepare', '--output', str(self.output), *extra]):
                        self.assertEqual(cf.main(), 0)
                prepare.assert_called_with(os.environ, client, self.output)
                prepare_monitor.assert_called_once_with(os.environ, monitor, access_issuer=prepare.return_value)
            args = ['cloudflare.py', 'record', '--output', str(self.output), '--kind', 'deployment',
                    '--status', 'failure', '--stage', 'upload']
            factory.reset_mock()
            with patch.object(sys, 'argv', [*args, '--artifact-only']):
                self.assertEqual(cf.main(), 0)
            factory.assert_not_called()
            self.assertEqual(json.loads(self.output.read_text())['stage'], 'upload')
            with patch.object(sys, 'argv', args):
                self.assertEqual(cf.main(), 0)
                client.query.assert_called_once()
                client.query.side_effect = ValueError('synthetic remote write failure')
                with patch('sys.stderr', new_callable=StringIO) as stderr:
                    self.assertEqual(cf.main(), 1)
                    self.assertNotIn(ENV['CLOUDFLARE_API_TOKEN'], stderr.getvalue())
            self.assertEqual(json.loads(self.output.read_text())['status'], 'failure')
            with patch.object(sys, 'argv', [*args, '--artifact-only']), self.assertRaises(SystemExit) as result:
                runpy.run_path(cf.__file__, run_name='__main__')
            self.assertEqual(result.exception.code, 0)


class LocalMigrationRunnerTest(LocalFixtureTest):
    def test_commands_only_apply_local_databases_and_dry_run_worker(self):
        output = self.folder / 'nested'
        with patch.object(local_check.subprocess, 'run') as run:
            local_check.check(output)
        config = json.loads((output / 'wrangler.json').read_text())
        self.assertEqual([item['binding'] for item in config['d1_databases']], ['ADMIN_CONTACTS', 'ANALYTICS_HISTORY_DB'])
        self.assertEqual(len(run.call_args_list), 5)
        for index, binding in enumerate(('ADMIN_CONTACTS', 'ANALYTICS_HISTORY_DB')):
            first, second = run.call_args_list[index * 2:index * 2 + 2]
            self.assertEqual(first, second)
            command = first.args[0]
            self.assertIn(binding, command)
            self.assertIn('--local', command)
            self.assertNotIn('--remote', command)
            self.assertEqual(first.kwargs, {'cwd': local_check.ROOT, 'check': True})
        command = run.call_args.args[0]
        self.assertIn('--dry-run', command)
        monitor = json.loads((output / 'monitor.json').read_text())
        self.assertEqual(monitor['d1_databases'][0]['database_id'], ENV['HISTORY_DATABASE_ID'])
        self.assertEqual(monitor['vars']['RELEASE_SHA'], '0' * 40)
        with patch.object(local_check.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'fixture')) as failure:
            with self.assertRaises(subprocess.CalledProcessError):
                local_check.check(output)
            failure.assert_called_once()
        with patch.object(local_check.subprocess, 'run') as run, \
            patch.object(sys, 'argv', ['check_local_migrations.py', '--output', str(output)]):
            runpy.run_path(local_check.__file__, run_name='__main__')
            self.assertEqual(run.call_count, 5)


class ProvisionBoundaryTest(LocalFixtureTest):
    def test_token_validation_uses_only_temporary_files(self):
        workspace = self.folder / 'workspace'
        workspace.mkdir()
        private = self.folder / 'synthetic-token'
        private.write_text('fixture\n')
        private.chmod(0o600)
        with patch.object(provision, 'ROOT', workspace.resolve()):
            self.assertEqual(provision.read_token(private), 'fixture')
            private.chmod(0o644)
            with self.assertRaises(ValueError):
                provision.read_token(private)
            private.chmod(0o600)
            for invalid in ('', 'one\ntwo', 'one\rtwo'):
                private.write_text(invalid)
                with self.subTest(invalid=repr(invalid)), self.assertRaises(ValueError):
                    provision.read_token(private)
            inner = workspace / 'fixture-token'
            inner.write_text('fixture')
            inner.chmod(0o600)
            with self.assertRaises(ValueError):
                provision.read_token(inner)

    def test_paginated_resources_are_reused_and_conflicts_stop_creation(self):
        client = Mock()
        filler = [{'name': f'fixture-{n}'} for n in range(100)]
        target = {'name': 'wanted', 'uuid': 'fixture-id'}
        client.request.side_effect = [filler, [target]]
        self.assertEqual(provision.find_or_create(client, 'd1/database', 'name', 'wanted', target), target)
        self.assertEqual(client.request.call_args_list, [call('GET','d1/database?page=1&per_page=100'),
                                                        call('GET','d1/database?page=2&per_page=100')])
        client.reset_mock()
        client.request.side_effect = [filler[:10], [target]]
        self.assertEqual(provision.find_or_create(client, 'pages/projects', 'name', 'wanted', target), target)
        self.assertEqual(client.request.call_args_list, [call('GET','pages/projects?page=1&per_page=10'),
                                                        call('GET','pages/projects?page=2&per_page=10')])
        client.reset_mock()
        client.request.side_effect = [[target, target]]
        with self.assertRaises(ValueError):
            provision.find_or_create(client, 'd1/database', 'name', 'wanted', target)
        self.assertEqual(client.request.call_count, 1)
        client.request.side_effect = [[{'name': 'senpai-lab', 'production_branch': 'main', 'source': {'type': 'github'}}]]
        with self.assertRaises(ValueError):
            provision.resources(client)

    def test_github_api_serializes_request_without_shell_or_external_process(self):
        with patch.object(provision.subprocess, 'run') as run:
            run.return_value = subprocess.CompletedProcess([], 0, stdout='{"ok":true}')
            self.assertEqual(provision.api(REPO, ''), {'ok': True})
            command = run.call_args.args[0]
            self.assertEqual(command, ['gh', 'api', '--method', 'GET', f'repos/{REPO}'])
            self.assertIsNone(run.call_args.kwargs['input'])
            run.return_value.stdout = ''
            self.assertIsNone(provision.api(REPO, 'actions/variables', 'POST', {'name': 'FIXTURE', 'value': 'synthetic'}))
            self.assertEqual(run.call_args.args[0][-2:], ['--input', '-'])
            self.assertEqual(json.loads(run.call_args.kwargs['input']), {'name': 'FIXTURE', 'value': 'synthetic'})

    def test_variables_preserve_equal_values_and_require_explicit_replacement(self):
        existing = {'variables': [{'name': 'EQUAL', 'value': 'same'}, {'name': 'OLD', 'value': 'old'}]}
        with patch.object(provision, 'api', return_value=existing) as api:
            with self.assertRaises(ValueError):
                provision.variables(REPO, 'actions/variables', {'OLD':'new'})
            api.assert_called_once_with(REPO, 'actions/variables')
            api.reset_mock()
            provision.variables(REPO, 'actions/variables', {'EQUAL': 'same', 'OLD':'new', 'NEW':'new'}, replace=True)
            self.assertEqual(api.call_args_list, [
                call(REPO, 'actions/variables'),
                call(REPO, 'actions/variables/OLD', 'PATCH', {'name':'OLD','value':'new'}),
                call(REPO, 'actions/variables', 'POST', {'name':'NEW','value':'new'}),
            ])

    def test_configure_github_uses_main_policy_and_never_overwrites_domain_state(self):
        for enable, policies, existing in (
            (False, [], []),
            (True, [{'name':'main'}], [{'name':'SENPAI_CUSTOM_DOMAIN_CONNECTED','value':'true'}]),
            (False, [{'name':'main'}], [{'name':'SENPAI_CUSTOM_DOMAIN_CONNECTED','value':'true'},
                                       {'name':'SENPAI_DEPLOY_ENABLED','value':'false'}]),
        ):
            with self.subTest(enable=enable, existing=existing):
                def response(repo, route, method='GET', body=None):
                    self.assertEqual(repo, REPO)
                    if route == '':
                        return {'full_name': REPO, 'default_branch':'main'}
                    if route.endswith('deployment-branch-policies') and method == 'GET':
                        return {'branch_policies': policies}
                    if route == 'actions/variables':
                        return {'variables': existing}
                    if route.startswith('actions/workflows/publishing-refresh.yml/runs?'):
                        return {'total_count': 0}
                    return None
                with patch.object(provision, 'api', side_effect=response) as api, \
                    patch.object(provision, 'variables') as variables, patch.object(provision.subprocess, 'run') as run:
                    provision.configure_github(REPO, VALUES, 'synthetic-gh-token', enable=enable)
                    self.assertIn(call(REPO, 'environments/production/variables', {'SENPAI_PAGES_PROJECT': VALUES['SENPAI_PAGES_PROJECT']}), variables.call_args_list)
                    secrets = {'CLOUDFLARE_API_TOKEN': 'synthetic-gh-token', **{name:value for name,value in VALUES.items() if name!='SENPAI_PAGES_PROJECT'}}
                    self.assertEqual(len(run.call_args_list),len(secrets))
                    for invocation in run.call_args_list:
                        command = invocation.args[0]
                        self.assertEqual(command[:3], ['gh', 'secret', 'set'])
                        value = secrets[command[3]]
                        self.assertNotIn(value, command)
                        self.assertEqual(invocation.kwargs['input'], value)
                    if enable:
                        self.assertIn(call(REPO, 'actions/variables', {'SENPAI_DEPLOY_ENABLED':'true'}, replace=True), variables.call_args_list)
                    if not existing:
                        self.assertIn(call(REPO, 'actions/variables', {'SENPAI_DEPLOY_ENABLED':'false'}), variables.call_args_list)
                        self.assertIn(call(REPO, 'actions/variables', {'SENPAI_CUSTOM_DOMAIN_CONNECTED':'false'}), variables.call_args_list)
                    else:
                        self.assertNotIn(call(REPO, 'actions/variables', {'SENPAI_CUSTOM_DOMAIN_CONNECTED':'false'}), variables.call_args_list)
                    self.assertEqual(call(REPO,'environments/production/deployment-branch-policies','POST',{'name':'main','type':'branch'}) in api.call_args_list, not policies)

    def test_other_repository_or_branch_policy_stops_before_secret_registration(self):
        with patch.object(provision.subprocess, 'run') as run:
            for replies in (
                [{'full_name':'other/fixture','default_branch':'main'}],
                [{'full_name':REPO,'default_branch':'main'}, {'variables':[{'name':'SENPAI_SITE_ORIGIN','value':'https://other.invalid'}]}],
                [{'full_name':REPO,'default_branch':'main'}, {'variables':[]}, *([{'total_count':0}] * 5), {}, {'branch_policies':[{'name':'develop'}]}],
            ):
                with patch.object(provision, 'api', side_effect=replies), self.assertRaises(ValueError):
                    provision.configure_github(REPO, VALUES, 'synthetic', enable=True)
            run.assert_not_called()

    def test_provision_rejects_enabled_or_active_main_runs_before_mutation(self):
        # 設定をfalseに変更する前に開始した配信も完了を待つ。
        for flag, active in [('true', None), *[('false', value) for value in ('queued','in_progress','waiting','requested','pending')]]:
            with self.subTest(flag=flag, active=active):
                def reply(repo, route, method='GET', body=None):
                    self.assertEqual(method, 'GET')
                    if route == '':
                        return {'full_name':REPO, 'default_branch':'main'}
                    if route == 'actions/variables':
                        return {'variables':[{'name':'SENPAI_DEPLOY_ENABLED','value':flag}]}
                    if route.startswith('actions/workflows/publishing-refresh.yml/runs?'):
                        self.assertIn('branch=main', route)
                        return {'total_count': int(active is not None and f'status={active}&' in route)}
                    self.fail(f'予期しないAPI: {route}')
                with patch.object(provision, 'api', side_effect=reply), patch.object(provision.subprocess,'run') as run:
                    with self.assertRaises(ValueError):
                        provision.configure_github(REPO, VALUES, 'synthetic-gh-token', enable=True)
                    run.assert_not_called()
                args = ['provision.py','--account-id',ENV['CLOUDFLARE_ACCOUNT_ID'],'--token-file','fixture','--repo',REPO]
                with patch.object(provision,'api',side_effect=reply), patch.object(provision,'Cloudflare') as factory, \
                    patch.object(sys,'argv',args), patch('sys.stderr',new_callable=StringIO):
                    self.assertEqual(provision.main(),1)
                    factory.assert_not_called()

    def test_local_sync_configuration_is_private_and_rejects_conflicts(self):
        fake_home = self.folder / 'home-fixture'
        fake_home.mkdir()
        fixture_token = self.folder / 'fixture-token'
        with patch.object(provision.Path, 'home', return_value=fake_home):
            provision.local_config(VALUES, fixture_token)
            config = fake_home / '.senpai-lab' / 'admin-analytics.json'
            original = config.read_text()
            self.assertEqual(config.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(original)['token_file'], str(fixture_token.resolve()))
            provision.local_config(VALUES, fixture_token)
            self.assertEqual(config.read_text(), original)
            with self.assertRaises(ValueError):
                provision.local_config({**VALUES, 'SENPAI_ANALYTICS_KV_ID': 'f' * 32}, fixture_token)
            self.assertEqual(config.read_text(), original)

    def test_cli_uses_separate_sync_token_when_configured_and_stops_on_wrong_repo(self):
        deploy_token = self.folder / 'deploy-token-fixture'
        sync_token = self.folder / 'sync-token-fixture'
        args = ['provision.py', '--account-id', ENV['CLOUDFLARE_ACCOUNT_ID'], '--token-file', str(deploy_token)]
        deploy_value, sync_value = 'synthetic-deployment', 'synthetic-sync'
        with patch.dict(os.environ, {}, clear=True), patch.object(provision, 'read_token', side_effect=lambda path: (
                deploy_value if path == deploy_token else sync_value)) as read, \
            patch.object(provision, 'Cloudflare') as factory, patch.object(provision, 'resources', return_value=VALUES), \
            patch.object(provision, 'deployment_config') as deploy, patch.object(provision, 'local_config') as local, \
            patch.object(provision, 'verify_sync_token') as verify_sync, \
            patch.object(provision, 'configure_github') as github, patch.object(provision,'assert_provision_allowed',return_value={}):
            with patch.object(sys, 'argv', [*args, '--repo', 'other/fixture']):
                self.assertEqual(provision.main(), 1)
                read.assert_not_called()
                factory.assert_not_called()
            for additional, expected, enabled in (([], None, False), (['--sync-token-file', str(sync_token), '--enable'], sync_token, True)):
                read.reset_mock()
                factory.reset_mock()
                with patch.object(sys, 'argv', [*args, '--repo', REPO, *additional]):
                    self.assertEqual(provision.main(), 0)
                self.assertEqual(read.call_args_list, [call(deploy_token)] + ([call(expected)] if expected else []))
                self.assertEqual(deploy.call_args.args[0]['CONTACTS_DATABASE_ID'], ENV['CONTACTS_DATABASE_ID'])
                if expected:
                    self.assertEqual(factory.call_args.args[0]['CLOUDFLARE_API_TOKEN'], sync_value)
                    verify_sync.assert_called_once_with(factory.return_value, VALUES)
                    local.assert_called_once_with(VALUES, expected)
                else:
                    verify_sync.assert_not_called()
                    local.assert_not_called()
                github.assert_called_with(REPO, VALUES, deploy_value, enable=enabled)

    def test_same_sync_token_stops_before_cloudflare_changes(self):
        args = ['provision.py', '--account-id', ENV['CLOUDFLARE_ACCOUNT_ID'], '--token-file', 'fixture',
                '--sync-token-file', 'second-fixture', '--repo', REPO]
        with patch.object(provision, 'assert_provision_allowed', return_value={}), \
                patch.object(provision, 'read_token', return_value='synthetic-same-value'), \
                patch.object(provision, 'Cloudflare') as factory, patch.object(sys, 'argv', args), \
                patch('sys.stderr', new_callable=StringIO) as stderr:
            self.assertEqual(provision.main(), 1)
            factory.assert_not_called()
            self.assertIn('異なる専用APIトークン', stderr.getvalue())
            self.assertNotIn('synthetic-same-value', stderr.getvalue())

    def test_sync_token_accesses_data_but_cannot_access_pages(self):
        client = Mock()
        page = f'pages/projects/{cf.PROJECT_NAME}'
        for status in (None, 401, 403, 500):
            with self.subTest(status=status):
                client.reset_mock()
                response = {'name': cf.PROJECT_NAME} if status is None else HTTPError('https://fixture.invalid', status, 'fixture', {}, None)
                client.request.side_effect = [
                    {'name': cf.DATABASES['ANALYTICS_HISTORY_DB'][2], 'uuid': ENV['HISTORY_DATABASE_ID']},
                    {'title': cf.ANALYTICS_KV_NAME, 'id': ENV['ANALYTICS_KV_ID']}, response,
                ]
                if status in (401, 403):
                    provision.verify_sync_token(client, VALUES)
                else:
                    with self.assertRaises(provision.SyncTokenError if status is None else HTTPError):
                        provision.verify_sync_token(client, VALUES)
                client.query.assert_called_once_with(ENV['HISTORY_DATABASE_ID'], 'SELECT 1', [])
                self.assertEqual(client.request.call_args_list, [
                    call('GET', f"d1/database/{ENV['HISTORY_DATABASE_ID']}"),
                    call('GET', f"storage/kv/namespaces/{ENV['ANALYTICS_KV_ID']}"), call('GET', page),
                ])
