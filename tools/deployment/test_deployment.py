import json
from pathlib import Path
import sqlite3
import runpy
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from cloudflare import Cloudflare, COMPATIBILITY_DATE, CompatibilityError, deployment_config, record, monitor_config
import migrations
from migrations import ROOT, apply_migrations, verify
from provision import find_or_create, resources


class DeploymentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = Path(self.tmp.name) / 'output.json'
        self.env = {'CLOUDFLARE_ACCOUNT_ID': 'a' * 32, 'CLOUDFLARE_API_TOKEN': 'fake', 'PAGES_PROJECT': 'senpai-lab',
                    'ANALYTICS_KV_ID': 'b' * 32, 'CONTACTS_DATABASE_ID': '00000000-0000-4000-8000-000000000001',
                    'HISTORY_DATABASE_ID': '00000000-0000-4000-8000-000000000002',
                    'GITHUB_RUN_ID': '123', 'GITHUB_RUN_ATTEMPT': '1', 'GITHUB_SHA': 'c' * 40,
                    'GITHUB_REPOSITORY': 'daishiman/senpai-lab'}
        self.client = MagicMock(account=self.env['CLOUDFLARE_ACCOUNT_ID'])

    def test_schemas_and_safe_additions(self):
        verify()
        with sqlite3.connect(':memory:') as db:
            files = sorted((ROOT / 'migrations/contacts').glob('*.sql'))
            apply_migrations(db, files[:1])
            db.execute("INSERT INTO people (id,first_contact_at,last_contact_at) VALUES ('keep','2026-12-19','2026-12-19')")
            apply_migrations(db, files[1:])
            self.assertEqual(db.execute('SELECT id FROM people').fetchone(), ('keep',))
            sql = Path(self.tmp.name) / 'unsafe.sql'
            sql.write_text('ALTER TABLE people ADD COLUMN public_label TEXT DEFAULT "";')
            apply_migrations(db,[sql])
            self.assertEqual(db.execute('SELECT id,public_label FROM people').fetchone(), ('keep',''))
            sql.write_text('DROP TABLE people;')
            with self.assertRaises(ValueError):
                apply_migrations(db, [sql])

    def test_migration_gate_checks_incomplete_sql_sequence_schema_and_prior_versions(self):
        with self.assertRaisesRegex(ValueError, '未完了'):
            list(migrations.statements("CREATE TABLE IF NOT EXISTS extra (id TEXT)"))
        sql = Path(self.tmp.name) / 'required.sql'
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE people (id TEXT)')
            sql.write_text('ALTER TABLE people ADD COLUMN required TEXT NOT NULL;')
            with self.assertRaisesRegex(ValueError, '既存行を保持'):
                apply_migrations(db, [sql])
        root = Path(self.tmp.name) / 'migration-fixture'
        shutil.copytree(ROOT / 'migrations', root / 'migrations')
        for sources in migrations.SOURCES.values():
            for source in sources:
                target = root / source
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(ROOT / source, target)
        extra = root / 'migrations/contacts/9999_extra.sql'
        extra.write_text('CREATE TABLE IF NOT EXISTS extra (id TEXT);')
        with self.assertRaisesRegex(ValueError, '連番が欠けています'):
            verify(root)
        invalid = extra.with_name('wrong.sql')
        extra.rename(invalid)
        with self.assertRaisesRegex(ValueError, '連番を確認'):
            verify(root)
        invalid.unlink()
        expected = root / migrations.SOURCES['contacts'][0]
        expected.write_text(expected.read_text() + '\nCREATE TABLE fixture_extra (id TEXT);\n')
        with self.assertRaisesRegex(ValueError, '実装とマイグレーションが一致しません'):
            verify(root)
        with patch.object(migrations.subprocess, 'check_output') as git:
            migrations.verify_immutable('', root)
            migrations.verify_immutable('0' * 40, root)
            git.assert_not_called()
            git.return_value = 'A\tmigrations/contacts/0004_new.sql\n'
            migrations.verify_immutable('base', root)
            git.return_value = 'M\tmigrations/contacts/0001_contacts.sql\n'
            with self.assertRaisesRegex(ValueError, '適用済み'):
                migrations.verify_immutable('base', root)
        with patch.object(sys, 'argv', ['migrations.py']):
            runpy.run_path(str(ROOT / 'tools/deployment/migrations.py'), run_name='__main__')

    def test_existing_bindings_preserved_and_new_ones_added(self):
        self.client.request.side_effect = [*self.resource_responses(),
            {'name': 'senpai-lab', 'production_branch': 'main', 'deployment_configs': {'production': {
                'd1_databases': {'EXISTING': {'id': 'other'}}, 'env_vars': {'EXISTING': {'type': 'secret_text'}},
                'compatibility_date': '2026-01-01', 'always_use_latest_compatibility_date': True}}},
            self.updated_project()]
        deployment_config(self.env, self.client, self.output)
        config = json.loads(self.output.read_text())
        self.assertEqual([row['binding'] for row in config['d1_databases']], ['ADMIN_CONTACTS', 'ANALYTICS_HISTORY_DB'])
        self.assertEqual(config['compatibility_date'], COMPATIBILITY_DATE)
        patch = self.client.request.call_args.args[2]['deployment_configs']['production']
        self.assertEqual(patch['d1_databases']['EXISTING']['id'], 'other')
        self.assertEqual(patch['kv_namespaces']['ADMIN_ANALYTICS']['namespace_id'], self.env['ANALYTICS_KV_ID'])
        self.assertEqual(patch['compatibility_date'], COMPATIBILITY_DATE)
        self.assertIs(patch['always_use_latest_compatibility_date'], False)
        self.assertNotIn('env_vars', patch)

    def updated_project(self):
        return {'deployment_configs': {'production': {'compatibility_date': COMPATIBILITY_DATE, 'compatibility_flags': ['nodejs_compat'],
                                                      'always_use_latest_compatibility_date': False}}}

    def test_deployed_compatibility_conflicts_stop_before_mutation(self):
        for deployment, production in (
            ({'canonical_deployment': {'id': 'fixture'}}, {'compatibility_date': '2026-01-01'}),
            ({'latest_deployment': {'environment': 'production'}}, {'compatibility_date': COMPATIBILITY_DATE,
                 'always_use_latest_compatibility_date': True}),
            ({}, {'compatibility_date': COMPATIBILITY_DATE, 'compatibility_flags': ['unsupported_flag']}),
        ):
            with self.subTest(production=production):
                self.client.reset_mock()
                self.client.request.side_effect = [*self.resource_responses(), {'name': 'senpai-lab',
                    'production_branch': 'main', **deployment, 'deployment_configs': {'production': production}}]
                with self.assertRaises(CompatibilityError):
                    deployment_config(self.env, self.client, self.output)
                self.assertTrue(all(call.args[0] == 'GET' for call in self.client.request.call_args_list))
                self.assertFalse(self.output.exists())

    def test_date_rejected_when_patch_does_not_reflect_runtime_setting(self):
        self.client.request.side_effect = [*self.resource_responses(), {'name': 'senpai-lab',
            'production_branch': 'main'}, {'deployment_configs': {'production': {'compatibility_date': '2026-01-01'}}}]
        with self.assertRaises(CompatibilityError):
            deployment_config(self.env, self.client, self.output)
        self.assertFalse(self.output.exists())

    def test_reject_conflicting_binding_or_git_integration(self):
        for project in [
            {'production_branch': 'main', 'source': {'type': 'github'}},
            {'production_branch': 'develop'},
            {'production_branch': 'main', 'deployment_configs': {'production': {'d1_databases': {'ADMIN_CONTACTS': {'id': 'wrong'}}}}},
        ]:
            self.client.reset_mock()
            self.client.request.side_effect = [*self.resource_responses(), {'name': 'senpai-lab', **project}]
            with self.assertRaises(ValueError):
                deployment_config(self.env, self.client, self.output)
            self.assertTrue(all(call.args[0] == 'GET' for call in self.client.request.call_args_list))

    def resource_responses(self):
        return [
            {'name': 'senpai-lab-contacts', 'uuid': self.env['CONTACTS_DATABASE_ID']},
            {'name': 'senpai-lab-analytics-history', 'uuid': self.env['HISTORY_DATABASE_ID']},
            {'title': 'senpai-lab-admin-analytics', 'id': self.env['ANALYTICS_KV_ID']},
        ]

    def test_reject_existing_but_unrelated_database_namespace_or_project(self):
        for index, patch in ((0, {'name': 'other-contacts'}), (0, {'uuid': self.env['HISTORY_DATABASE_ID']}),
                             (1, {'name': 'other-history'}), (1, {'uuid': self.env['CONTACTS_DATABASE_ID']}),
                             (2, {'title': 'other-kv'}), (2, {'id': 'c' * 32}),
                             (3, {'name': 'other-project'})):
            with self.subTest(index=index, patch=patch):
                self.client.reset_mock()
                results = [*self.resource_responses(), {'name': 'senpai-lab', 'production_branch': 'main'}]
                results[index].update(patch)
                self.client.request.side_effect = results
                with self.assertRaises(ValueError):
                    deployment_config(self.env, self.client, self.output)
                self.assertTrue(all(call.args[0] == 'GET' for call in self.client.request.call_args_list))
                self.assertFalse(self.output.exists())
        self.client.reset_mock()
        with self.assertRaises(ValueError):
            deployment_config({**self.env, 'PAGES_PROJECT': 'other-project'}, self.client, self.output)
        self.client.request.assert_not_called()
        with self.assertRaises(ValueError):
            deployment_config({**self.env, 'DOMAIN_CONNECTED':'true','SITE_ORIGIN':'https://other.invalid'}, self.client, self.output)
        self.client.request.assert_not_called()

    def test_validate_plain_text_access_issuer_before_modify_bindings(self):
        env = {**self.env, 'DOMAIN_CONNECTED':'true','SITE_ORIGIN':'https://senpai-lab.com'}
        issuer = 'https://example-test.cloudflareaccess.com'
        for value in (None, {'type':'secret_text','value':issuer},
                      {'type':'plain_text','value':'https://evil.example.com'},
                      {'type':'plain_text','value':issuer + '/'}):
            with self.subTest(value=value):
                self.client.reset_mock()
                project = {'name':'senpai-lab','production_branch':'main','deployment_configs': {'production': {'env_vars': {'ADMIN_ACCESS_ISSUER':value}}}}
                self.client.request.side_effect = [*self.resource_responses(), project]
                with self.assertRaises(ValueError):
                    deployment_config(env, self.client, self.output)
                self.assertTrue(all(call.args[0] == 'GET' for call in self.client.request.call_args_list))
                self.assertFalse(self.output.exists())
        project['deployment_configs']['production']['env_vars']['ADMIN_ACCESS_ISSUER'] = {'type':'plain_text','value':issuer}
        self.client.request.side_effect = [*self.resource_responses(), project, self.updated_project()]
        self.assertEqual(deployment_config(env, self.client, self.output),issuer)

    def test_email_auth_configuration_allows_domain_without_access_subscription(self):
        env = {**self.env, 'DOMAIN_CONNECTED':'true', 'SITE_ORIGIN':'https://senpai-lab.com'}
        project = {'name':'senpai-lab','production_branch':'main','deployment_configs': {'production': {
            'compatibility_date': COMPATIBILITY_DATE, 'compatibility_flags': ['nodejs_compat'],
            'env_vars': {name: {'type':'secret_text'} for name in ('ADMIN_AUTH_SECRET','CONTACT_GMAIL_CLIENT_ID','CONTACT_GMAIL_CLIENT_SECRET','CONTACT_GMAIL_REFRESH_TOKEN')}}}}
        self.client.request.side_effect = [*self.resource_responses(), project, self.updated_project()]
        self.assertEqual(deployment_config(env, self.client, self.output), 'email-otp')
        monitor_config(env,self.output,access_issuer='email-otp')
        result=json.loads(self.output.read_text())
        self.assertTrue(result['vars']['ADMIN_EMAIL_AUTH'])
        self.assertEqual(result['vars']['ACCESS_ISSUER'],'')

    def test_record_is_idempotent_and_does_not_include_secrets(self):
        record(self.env, self.client, self.output, kind='deployment', status='success', stage='complete')
        payload = json.loads(self.output.read_text())
        self.assertEqual(payload['status'], 'success')
        self.assertNotIn('fake', self.output.read_text())
        database, sql, params = self.client.query.call_args.args
        self.assertEqual(database, self.env['HISTORY_DATABASE_ID'])
        self.assertIn('ON CONFLICT', sql)
        self.assertEqual(params[0], self.env['GITHUB_RUN_ID'])
        self.client.query.reset_mock()
        folder=Path(self.tmp.name)
        bookmark='00000085-0000024c-00004c6d-8e61117bf38d7adb71b934ebbf891683'
        (folder/'ADMIN_CONTACTS.json').write_text(json.dumps({'bookmark':bookmark}))
        record(self.env,self.client,self.output,kind='deployment',status='success',stage='complete',restore_folder=folder)
        self.assertEqual(self.client.query.call_count,2)
        self.assertIn(bookmark,self.client.query.call_args.args[2][1])
        self.assertNotIn(bookmark,self.output.read_text())

    def test_invalid_token_and_account_rejected(self):
        with self.assertRaises(ValueError):
            Cloudflare({})
        with self.assertRaises(ValueError):
            Cloudflare({**self.env, 'CLOUDFLARE_API_TOKEN': ''})

    def test_provision_reuses_existing_resources(self):
        self.client.request.side_effect = [[{'name':'senpai-lab','production_branch':'main'}],
            [{'name':'senpai-lab-contacts','uuid':self.env['CONTACTS_DATABASE_ID']}],
            [{'name':'senpai-lab-analytics-history','uuid':self.env['HISTORY_DATABASE_ID']}],
            [{'title':'senpai-lab-admin-analytics','id':self.env['ANALYTICS_KV_ID']}]]
        values = resources(self.client)
        self.assertEqual(values['SENPAI_CONTACTS_DATABASE_ID'], self.env['CONTACTS_DATABASE_ID'])
        self.assertEqual(values['SENPAI_ANALYTICS_KV_ID'], self.env['ANALYTICS_KV_ID'])
        self.assertTrue(all(call.args[0] == 'GET' for call in self.client.request.call_args_list))
        self.client.reset_mock()
        self.client.request.side_effect = [[], {'name':'new'}]
        self.assertEqual(find_or_create(self.client,'d1/database','name','new',{'name':'new'}),{'name':'new'})
        self.assertEqual(self.client.request.call_args.args[:2], ('POST','d1/database'))

    def test_provision_does_not_create_databases_if_deployed_pages_date_conflicts(self):
        self.client.request.side_effect = [[{'name': 'senpai-lab', 'production_branch': 'main',
            'canonical_deployment': {'id': 'fixture'}, 'deployment_configs': {'production': {
                'compatibility_date': '2026-01-01'}}}]]
        with self.assertRaises(CompatibilityError):
            resources(self.client)
        self.client.request.assert_called_once_with('GET', 'pages/projects?page=1&per_page=10')

    def test_monitor_worker_has_no_public_endpoint_and_runs_twice_hourly(self):
        monitor_config(self.env,self.output)
        result=json.loads(self.output.read_text())
        self.assertEqual(result['compatibility_date'], COMPATIBILITY_DATE)
        self.assertFalse(result['workers_dev'])
        self.assertFalse(result['preview_urls'])
        self.assertEqual(result['triggers']['crons'],['*/30 * * * *'])
        self.assertEqual(result['vars']['PUBLIC_ORIGIN'],'https://senpai-lab.pages.dev')
        self.assertEqual(result['vars']['ACCESS_ISSUER'],'')
        env = {**self.env,'DOMAIN_CONNECTED':'true','SITE_ORIGIN':'https://senpai-lab.com'}
        with self.assertRaises(ValueError):
            monitor_config(env,self.output)
        issuer = 'https://example-test.cloudflareaccess.com'
        monitor_config(env,self.output,access_issuer=issuer)
        result = json.loads(self.output.read_text())
        self.assertEqual(result['vars']['PUBLIC_ORIGIN'],'https://senpai-lab.com')
        self.assertEqual(result['vars']['ACCESS_ISSUER'],issuer)
