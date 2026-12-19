import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock

from cloudflare import Cloudflare, deployment_config, record, monitor_config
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

    def test_existing_bindings_preserved_and_new_ones_added(self):
        self.client.request.side_effect = [{'name': 'contacts'}, {'name': 'history'}, {'title': 'kv'},
            {'production_branch': 'main', 'deployment_configs': {'production': {'d1_databases': {'EXISTING': {'id': 'other'}}}}}, {}]
        deployment_config(self.env, self.client, self.output)
        config = json.loads(self.output.read_text())
        self.assertEqual([row['binding'] for row in config['d1_databases']], ['ADMIN_CONTACTS', 'ANALYTICS_HISTORY_DB'])
        patch = self.client.request.call_args.args[2]['deployment_configs']['production']
        self.assertEqual(patch['d1_databases']['EXISTING']['id'], 'other')
        self.assertEqual(patch['kv_namespaces']['ADMIN_ANALYTICS']['namespace_id'], self.env['ANALYTICS_KV_ID'])

    def test_reject_conflicting_binding_or_git_integration(self):
        for project in [
            {'production_branch': 'main', 'source': {'type': 'github'}},
            {'production_branch': 'develop'},
            {'production_branch': 'main', 'deployment_configs': {'production': {'d1_databases': {'ADMIN_CONTACTS': {'id': 'wrong'}}}}},
        ]:
            self.client.reset_mock()
            self.client.request.side_effect = [{'name': 'contacts'}, {'name': 'history'}, {'title': 'kv'}, project]
            with self.assertRaises(ValueError):
                deployment_config(self.env, self.client, self.output)
            self.assertTrue(all(call.args[0] == 'GET' for call in self.client.request.call_args_list))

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

    def test_monitor_worker_has_no_public_endpoint_and_runs_twice_hourly(self):
        monitor_config(self.env,self.output)
        result=json.loads(self.output.read_text())
        self.assertFalse(result['workers_dev'])
        self.assertFalse(result['preview_urls'])
        self.assertEqual(result['triggers']['crons'],['*/30 * * * *'])
        self.assertEqual(result['vars']['PUBLIC_ORIGIN'],'https://senpai-lab.pages.dev')
        monitor_config({**self.env,'DOMAIN_CONNECTED':'true','SITE_ORIGIN':'https://senpai-lab.com'},self.output)
        self.assertEqual(json.loads(self.output.read_text())['vars']['PUBLIC_ORIGIN'],'https://senpai-lab.com')
