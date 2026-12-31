"""実際の検索を送らずに、利用枠と日次の記録を確認する。"""
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import free_rank as rank

DAY = date(2027, 1, 1)
NOW = datetime(2027, 1, 1, 7, tzinfo=rank.JAPAN)
FREE = dict(account_status='Active', plan_name='Free', plan_monthly_price=0, searches_per_month=250,
            plan_searches_left=250, total_searches_left=250, extra_credits=0, this_month_usage=0,
            this_hour_searches=0, account_rate_limit_per_hour=50, plan_renewal_date='2027-02-01')
KEY = 'a'*64
DOMAIN = rank.ORIGIN.split('//')[1]


def account(used=0, **changes):
    return {**FREE, 'plan_searches_left':250-used, 'total_searches_left':250-used, 'this_month_usage':used, **changes}


def organic(host=DOMAIN):
    return {'search_metadata':{'status':'Success'}, 'organic_results':[
        {'position':1, 'link':'https://example.org/page?token=private', 'title':'試す'},
        {'position':2, 'link':'https://'+host+'/services/#menu', 'title':'サービス'}]}


class FreeRotationTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.private = Path(scratch.name)
        self.history = self.private/'records'
        self.keyfile = self.private/rank.KEY_NAME
        self.path = self.history/'organic-ranks/latest.json'
        self.sent = []
        self.keyfile.write_text(KEY)
        self.keyfile.chmod(0o600)

    def send(self, route, secret, **params):
        self.assertEqual(secret,KEY)
        if route == 'account.json':
            return account(len(self.sent))
        self.assertEqual(route,'search.json')
        self.assertEqual(params['device'],'mobile')
        self.sent.append((params['q'],params['location']))
        return organic()

    def daily(self, day=NOW, fetch=None):
        rank.refresh(self.history, self.private, rank.ORIGIN, day, fetch=fetch or self.send)
        return rank.summary(self.history)

    def test_no_paid_addons_or_uncertain_account(self):
        for change in [dict(account_status='Closed'),dict(plan_name='Starter'),dict(plan_monthly_price=1),
                       dict(plan_renewal_date='2026-12-31'),dict(plan_renewal_date='2027-03-01'),
                       dict(searches_per_month=251),dict(extra_credits=1),dict(plan_searches_left=20),
                       dict(total_searches_left=900),dict(this_hour_searches=-1),dict(this_month_usage=False)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                rank.budget(account(**change),DAY)
        self.assertEqual(rank.budget(account(249),DAY)['quota'],0)
        self.assertEqual(rank.budget(account(this_hour_searches=48),DAY)['quota'],2)
        self.assertEqual(rank.budget(account(),DAY.replace(day=31))['quota'],50)
        self.assertEqual(rank.budget(account(240),DAY.replace(day=31))['quota'],9)

    def test_whole_month_then_cross_renewal_repeats_only_focused_queries(self):
        for days in range(37):
            tick=NOW + timedelta(days=days)
            def fake(route,secret,**params):
                if route=='account.json' and tick.month==2:
                    return account(len(self.sent)-249,plan_renewal_date='2027-03-01')
                return self.send(route,secret,**params)
            start = len(self.sent)
            data=self.daily(tick,fake)
            day = self.sent[start:]
            self.assertEqual(len(set(day)),data['checked'])
            self.assertEqual(day[:4], [(term, city) for term in rank.DAILY for city in rank.LOCATIONS.values()])
            self.assertEqual([term.split()[0] for term, _ in day[:8:2]].count('明石'),2)
            self.assertEqual({term.split()[-1] for term, _ in day[:8]}, {'業務効率化','業務自動化','業務改善'})
            for i in range(0,8,2):
                self.assertEqual(day[i][0], day[i+1][0])
                self.assertEqual({city for _,city in day[i:i+2]}, {'Akashi,Hyogo,Japan','Tokyo,Tokyo,Japan'})
            self.assertEqual(data['status'],'ok')
            self.assertIn(data['checked'],[8,9])
            self.assertEqual(self.daily(tick,fake),data)
            if days==30:
                self.assertEqual((len(self.sent),data['left']), (249,1))
        self.assertEqual({term for term, _ in self.sent}, set(rank.TERMS))
        self.assertEqual(self.sent[8],('明石 AI 事務 自動化','Akashi,Hyogo,Japan'))
        self.assertEqual(len(data['rows']),2*len(rank.TERMS))
        self.assertEqual(len(data['rows'][0]['samples']),30)
        self.assertEqual(data['rows'][0]['samples'][0]['day'],'2027-01-08')
        for term in rank.REPEAT:
            self.assertIn(self.sent[:249].count((term,rank.LOCATIONS['東京'])),(15,16))
        self.assertTrue(all(row['position']==2 and row['page']=='/services/' for row in data['rows']))
        for private in [KEY, 'token=private', '#menu', 'search_metadata']:
            self.assertNotIn(private,self.path.read_text())

    def test_same_term_by_location_and_legacy_akashi(self):
        import json
        self.path.parent.mkdir(parents=True)
        term = rank.DAILY[0]
        old = {'day':'2026-12-31','links':rank.extract(organic())}
        self.path.write_text(json.dumps({'last':{term:old, '神戸 AI':old},'current':{'status':'ok'}}))
        rows=rank.summary(self.history)['rows']
        self.assertEqual([(r['city'],r['position']) for r in rows],[('明石',2)])
        def local(route,key,**params):
            if route=='search.json' and params['location']=='Tokyo,Tokyo,Japan':
                self.sent.append((params['q'],params['location']))
                return organic('other.example')
            return self.send(route,key,**params)
        data=self.daily(fetch=local)
        self.assertEqual([(r['city'],r['position']) for r in data['rows'][:2]],[('明石',2),('東京',None)])
        self.assertEqual(data['rows'][-1]['city'],'明石')
        self.assertEqual(self.daily(NOW+timedelta(days=1),local)['rows'][1]['samples'][0]['position'],None)

    def test_skip_if_unset_and_fail_closed_on_invalid_file(self):
        rank.refresh(self.history,self.private,'https://other.test',NOW,fetch=self.send)
        self.assertEqual(rank.summary(self.history)['status'],'unset')
        self.keyfile.unlink()
        self.assertEqual(self.daily()['status'],'unset')
        self.assertEqual(self.daily(NOW+timedelta(days=1))['status'],'unset')
        self.keyfile.write_text('wrong')
        self.keyfile.chmod(0o644)
        self.assertEqual(self.daily()['status'], 'blocked')
        self.keyfile.chmod(0o600)
        self.daily(NOW + timedelta(days=1))
        self.assertEqual(self.sent,[])
        self.path.write_text('invalid')
        self.assertEqual(self.daily()['status'],'blocked')

    def test_restart_failure_and_previous_result(self):
        live=self.daily()
        self.assertEqual(live['checked'],9)
        def broken(endpoint, key, **args):
            if endpoint=='account.json':
                return account(9)
            raise TimeoutError('must-never-print-'+key)
        with patch('builtins.print') as log:
            status=self.daily(NOW+timedelta(days=1),broken)
        self.assertNotIn(KEY,str(log.call_args))
        self.assertEqual(status['status'],'paused')
        self.assertEqual(status['rows'],live['rows'])
        self.assertEqual(self.daily(NOW+timedelta(days=1)),status)
        self.assertEqual(len(self.sent),9)

    def test_live_quota_or_plan_change_stops_further_queries(self):
        def slow(route, key, **params):
            return account() if route=='account.json' else self.send(route,key,**params)
        self.assertEqual(self.daily(fetch=slow)['status'],'blocked')
        self.assertEqual(len(self.sent),1)
        self.assertEqual(self.daily(NOW+timedelta(days=1),lambda *a:account(249))['status'],'limit')
        self.assertEqual(self.daily(NOW+timedelta(days=2),lambda *a:account(plan_monthly_price=5))['status'],'blocked')
        self.assertEqual(len(self.sent),1)

    def test_missing_results_not_counted_as_out_of_range(self):
        empty={'search_metadata':{'status':'Success'},'search_information':{'organic_results_state':'Fully empty'}}
        self.assertEqual(rank.extract(empty),[])
        for row in [{'search_metadata':{'status':'Error'}},{'search_metadata':{'status':'Success'}},
                    {**organic(),'organic_results':[{'link':'http://bad host/','position':1,'title':'x'}]}]:
            with self.assertRaises(ValueError):
                rank.extract(row)
        def external(route,key,**params):
            return account(248) if route=='account.json' else organic('other.'+DOMAIN)
        self.assertIsNone(self.daily(fetch=external)['rows'][0]['position'])

    def test_terminal_setup_can_run_outside_the_repo_without_a_key(self):
        import subprocess
        import sys
        result = subprocess.run([sys.executable, '-I', str(Path(rank.__file__).resolve()), '--enable-free'],
                                cwd=self.private, stdin=subprocess.DEVNULL, text=True, capture_output=True)
        self.assertEqual(result.returncode,1)
        self.assertIn('接続を中止しました', result.stderr)
        self.assertNotIn('Traceback', result.stderr)

    def test_network_boundary_and_explicit_local_setup(self):
        with patch.object(rank,'build_opener') as build:
            response=build.return_value.open.return_value.__enter__.return_value
            response.read.return_value=b'{"ok":true}'
            self.assertTrue(rank.request_json('account.json',KEY)['ok'])
            response.read.return_value=b'{"error":"secret"}'
            with self.assertRaises(ValueError):
                rank.request_json('search.json',KEY,q='sample')
            with self.assertRaises(ValueError):
                rank.RejectRedirect().redirect_request()
        with patch('sys.stdin.isatty',return_value=False), self.assertRaises(ValueError):
            rank.setup(self.private)
        self.keyfile.unlink()
        with patch('sys.stdin.isatty',return_value=True),patch('getpass.getpass',side_effect=['bad',KEY,KEY]):
            with self.assertRaises(ValueError):
                rank.setup(self.private)
            with self.assertRaises(ValueError):
                rank.setup(self.private,fetch=lambda *a:account(plan_name='Paid'))
            self.assertFalse(self.keyfile.exists())
            rank.setup(self.private,fetch=lambda *a:account(plan_renewal_date=(datetime.now(rank.JAPAN).date()+timedelta(days=5)).isoformat()))
            self.assertEqual(self.keyfile.stat().st_mode&0o777,0o600)
