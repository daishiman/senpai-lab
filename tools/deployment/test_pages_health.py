import io
import json
import sqlite3
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pages_health as ph
from cloudflare import Cloudflare, DATABASES, ROOT

NOW = datetime(2027, 1, 1, 1, 0, tzinfo=timezone.utc)
END = NOW - timedelta(minutes=10)
AT = '2027-01-01T00:18:00Z'
DB = '00000000-0000-4000-8000-000000000001'
ENV = {'HISTORY_DATABASE_ID': DB, 'CLOUDFLARE_ACCOUNT_ID': 'a'*32, 'CLOUDFLARE_API_TOKEN': 'private'}
RAY = 'a'*16 + '-KIX'


def group(minute=AT, status='exceededResources', requests=3, errors=3, cpu=89367):
    return {'dimensions': {'datetimeMinute': minute, 'status': status},
            'sum': {'requests': requests, 'errors': errors}, 'quantiles': {'cpuTimeP99': cpu}}


def raw(*items):
    return {'data': {'viewer': {'accounts': [{'total': [group(requests=500, errors=3)], 'faults': list(items)}]}}}


class Fixture:
    account = ENV['CLOUDFLARE_ACCOUNT_ID']

    def __init__(self, db):
        self.db = db
        self.script = 'pages-worker--123-production'
        self.raw = raw(group())

    def request(self, method, path, payload=None):
        if path.startswith('pages/projects/'):
            return {'name': ph.PROJECT_NAME, 'production_script_name': self.script}
        if method == 'GET':
            return {'uuid': DB, 'name': DATABASES['ANALYTICS_HISTORY_DB'][2]}
        rows = self.db.execute(payload['sql'], payload.get('params', [])).fetchall()
        return [{'success': True, 'results': [dict(row) for row in rows]}]

    def graphql(self, query, variables):
        self.variables = variables
        return self.raw

    def query(self, database, sql, params):
        self.db.execute(sql, params)


class HealthTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript((ROOT / 'migrations/analytics/0001_analytics_history.sql').read_text())
        self.client = Fixture(self.db)

    def test_resource_failure_replay_and_cleanup(self):
        for key, stamp in [('1', AT), ('2', '2026-12-31T17:59:00Z')]:
            self.db.execute("INSERT INTO monitor_snapshots VALUES('admin_screen',?,?,?)",
                            (key, json.dumps({'improvements': RAY, 'unknown': 'private', 'contacts': 'email@example.com'}), stamp))
        self.db.execute("INSERT INTO monitor_snapshots VALUES('cloudflare_health','other','{}','2020-01-01')")
        for _ in range(2):
            data = ph.collect(self.client, DB, NOW)
            self.assertEqual(len(data['incidents']), 1)
            entry, = data['incidents']
            self.assertEqual(entry['errors'], 3)
            self.assertEqual(entry['cpu_us'], 89367)
            self.assertEqual(entry['screens'], {'improvements': RAY})
        self.assertEqual(self.client.variables['end'], '2027-01-01T00:50:00Z')
        self.assertEqual(self.client.variables['start'], '2026-12-31T18:50:00Z')
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM monitor_snapshots').fetchone()[0], 3)
        self.assertNotIn('private', self.db.execute(ph.READ).fetchone()[0])
        self.client.raw = raw(group(cpu=None, errors=2))
        data = ph.collect(self.client, DB, NOW + timedelta(hours=1))
        self.assertEqual(data['incidents'][0]['errors'], 2)
        self.assertIsNone(data['incidents'][0]['cpu_us'])
        self.client.raw = raw()
        self.assertEqual(ph.collect(self.client, DB, NOW + timedelta(days=1))['incidents'], data['incidents'])
        self.assertFalse(ph.collect(self.client, DB, NOW + timedelta(days=31))['incidents'])
        ph.collect(self.client, DB, NOW)
        self.assertEqual(json.loads(self.db.execute(ph.READ).fetchone()[0])['incidents'], [])
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM monitor_snapshots').fetchone()[0], 2)

    def test_limit_and_privacy(self):
        incidents = [group(ph.iso(END-timedelta(minutes=i+1))) for i in range(41)]
        hints = {incident['dimensions']['datetimeMinute']: {key:RAY for key in ph.VIEWS} for incident in incidents}
        data = ph.snapshot(raw(*incidents)['data']['viewer']['accounts'][0], {}, hints, END)
        self.assertTrue(data['limited'])
        self.assertEqual(len(data['incidents']), 40)
        self.assertLessEqual(len(json.dumps(data,separators=(',', ':'))), ph.MAX_BYTES)
        self.assertEqual(data['incidents'][-1]['at'], ph.iso(END-timedelta(minutes=40)))
        self.assertFalse(ph.snapshot(raw(group(errors=0))['data']['viewer']['accounts'][0], {}, {}, END)['incidents'])
        self.assertFalse(ph.screen_hints([{'payload_json': 'not json'}, {'payload_json':'[]'}]))

    def test_fail_closed(self):
        for result in [{'data':None,'errors':[{'message':'private'}]}, raw(group(status='bad!')),
                       raw(group(minute=ph.iso(END))), raw(group(minute='2027-01-01T00:11:11Z')),
                       raw(group(cpu=-1)), raw(group(errors=999)), raw(group(requests=True))]:
            self.client.raw = result
            with self.assertRaises(ValueError):
                ph.collect(self.client, DB, NOW)
        self.client.raw = raw()
        self.client.raw['data']['viewer']['accounts'][0]['faults'] = {}
        with self.assertRaises(ValueError):
            ph.collect(self.client, DB, NOW)
        self.client.script = 'pages-worker--123-preview'
        with self.assertRaises(ValueError):
            ph.collect(self.client, DB, NOW)
        self.assertIsNone(self.db.execute(ph.READ).fetchone())

    def test_graphql_and_cli(self):
        def opener(req, timeout):
            self.assertTrue(req.full_url.endswith('/client/v4/graphql'))
            self.assertNotIn('private', req.data.decode())
            return io.BytesIO(b'{"data":{}}')
        self.assertEqual(Cloudflare(ENV, opener).graphql(ph.QUERY, {}), {'data': {}})
        output = io.StringIO()
        with patch.dict(ph.os.environ, ENV), patch.object(ph, 'Cloudflare', return_value=self.client), redirect_stdout(output), redirect_stderr(output):
            self.client.raw = raw()
            self.assertEqual(ph.main(),0)
            with patch.object(ph,'MAX_BYTES',10):
                self.assertEqual(ph.main(),1)
        self.assertNotIn('private', output.getvalue())
