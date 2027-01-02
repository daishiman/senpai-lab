"""Bright Dataの公開形式を模した応答のみで、順位・送信先・課金防止を検証する。"""
from datetime import date, datetime, timedelta
from itertools import cycle
import json
from collections import Counter
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import free_rank as rank

NOW = datetime(2027, 1, 1, 7, tzinfo=rank.JAPAN)
KEY = 'abcdefgh123456789012345678901234'
ZONE = 'senpai_serp'
DOMAIN = urlsplit(rank.ORIGIN).hostname


def account(left=5000, **changes):
    return {'is_enabled': True, 'included_credits': 5000, 'used_credits': 5000-left, 'left_credits': left, **changes}


def no_recharge():
    return {'regular': {'enabled': False}, 'dataset': {'enabled': False}}


def organic(host=DOMAIN):
    return {'organic': [
        {'global_rank': 2, 'link': 'https://example.org/page?token=private', 'title': '試す'},
        {'global_rank': 4, 'link': 'https://'+host+'/services/#menu', 'title': 'サービス'},
        *({'global_rank': n, 'link': f'https://example.net/{n}', 'title': '例'} for n in range(5, 8))]}


class BrightDataTest(unittest.TestCase):
    def setUp(self):
        clock = patch.object(rank, 'japan_day', return_value=NOW.date())
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        timer = patch.object(rank,'datetime',wraps=datetime)
        timer.start().now.side_effect = lambda tz: datetime.combine(self.clock.return_value,NOW.timetz())
        self.addCleanup(timer.stop)
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.private = Path(scratch.name)
        self.history = self.private/'records'
        self.keyfile = self.private/rank.KEY_NAME
        self.path = self.history/'organic-ranks/latest.json'
        self.sent = []
        self.waived = set()
        self.keyfile.write_text(json.dumps({'key':KEY,'zone':ZONE}))
        self.keyfile.chmod(0o600)

    def send(self, route, secret, body=None):
        self.assertEqual(secret,KEY)
        if route == rank.CREDITS:
            return account(5000-len(self.sent)+len(self.waived))
        if route == rank.BILLING:
            return no_recharge()
        self.assertEqual(route,rank.SEARCH)
        self.assertEqual(body['zone'],ZONE)
        self.assertEqual(body['data_format'],'parsed_light')
        self.assertEqual(body['headers'],{'x-unblock-resolve-links':'all'})
        url=urlsplit(body['url'])
        self.assertEqual((url.hostname,url.path),('www.google.com','/search'))
        args=parse_qs(url.query)
        self.assertEqual((args['brd_mobile'],args['hl'],args['gl']),(['1'],['ja'],['jp']))
        self.sent.append((args['q'][0],args['uule'][0]))
        return organic()

    def daily(self, day=NOW, fetch=None):
        self.clock.return_value = day.date()
        rank.refresh(self.history, self.private, rank.ORIGIN, day, fetch=fetch or self.send,wait=lambda _: None)
        return rank.summary(self.history)

    def test_partial_outage_finishes_the_plan_and_caps_charged_retries(self):
        waits = []
        def every_other(route, secret, body=None):
            answer = self.send(route,secret,body)
            if route == rank.SEARCH and len(self.sent)%2:
                return rank.notes.decode(b'',200,{'Proxy-Status':'edge; error=unknown; details="'+KEY+'"'})
            return answer
        rank.morning(self.history,self.private,rank.ORIGIN,NOW,fetch=every_other,wait=waits.append)
        self.assertEqual(len(self.sent),20)
        self.assertTrue(rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=13),
                                          fetch=every_other,wait=waits.append))
        result = rank.summary(self.history)
        # 課金されたとみなす失敗の再送は、その日の配分164件の8分の1までに収める。
        self.assertEqual((result['used'],result['checked'],len(set(self.sent))),(184,92,164))
        self.assertLessEqual(max(Counter(self.sent).values()),rank.notes.MAX_CHARGES)
        rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=16),fetch=every_other)
        self.assertEqual(len(self.sent),184)
        self.assertIn(120,waits)
        self.assertIn('再開',result['message'])
        self.assertIn('中継通知',result['issues'][0]['detail'])
        self.assertNotIn(KEY,self.path.read_text())

    def test_small_quota_selects_gaps_before_cutting_the_schedule(self):
        def tight(route,secret,body=None):
            if route==rank.CREDITS:
                return account(4500-len(self.sent))
            return self.send(route,secret,body)
        planned = rank.plan(NOW.date(),5000)
        last = {place:{q:{'day':'2026-12-31','links':[]} for q,_ in planned} for place in rank.LOCATIONS}
        gap=planned[159]
        del last[gap[1]][gap[0]]
        rank.store_json(self.path,{'locations':last,'current':{'day':'2026-12-31','status':'partial'}})
        result=self.daily(fetch=tight)
        self.assertEqual((len(self.sent),len(set(self.sent)),result['used']),(148,148,148))
        self.assertEqual({term for term,city in self.sent[:40]},set(rank.schedule()[:20]))
        self.assertEqual(sum(q==gap[0] for q,c in self.sent),2)

    def test_interleaved_provider_outage_pauses_before_the_next_unsubmitted_condition(self):
        waits = []
        def faulty(route, secret, body=None):
            answer = self.send(route,secret,body)
            if route == rank.SEARCH and len(self.sent) in range(1,20,2):
                return rank.notes.decode(b'', 200, {'x-brd-error': KEY})
            return answer
        rank.morning(self.history,self.private,rank.ORIGIN,NOW,fetch=faulty,wait=waits.append)
        data = rank.summary(self.history)
        self.assertEqual((data['used'], data['checked'], data['unconfirmed']), (20, 10, 10))
        self.assertEqual(waits.count(60),1)
        self.assertTrue(data['can_resume'])
        self.assertIn('10件中5件',data['message'])
        self.assertIn('未送信',data['health']['next'])
        self.assertTrue(rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=13),
                                          fetch=self.send,wait=waits.append))
        report = rank.summary(self.history)
        self.assertEqual((len(self.sent),len(set(self.sent)),report['used'],report['checked']),(174,164,174,164))
        self.assertEqual((report['health']['days'][0]['held'],report['health']['days'][0]['sent']),(0,160))
        self.assertFalse(rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=16),fetch=self.send))
        self.assertNotIn(KEY,self.path.read_text())

    def test_isolated_cluster_keeps_going_and_rechecks_billing(self):
        waits=[]
        def sometimes(route,secret,body=None):
            answer = self.send(route,secret,body)
            if route == rank.SEARCH and len(self.sent) in (1,3,5,7,9):
                return rank.notes.decode(b'?',200,{'x-brd-error':KEY})
            return answer
        rank.morning(self.history,self.private,rank.ORIGIN,NOW,fetch=sometimes,wait=waits.append)
        report = rank.summary(self.history)
        self.assertEqual((report['used'],report['checked'],waits.count(60)), (169,164,1))
        self.assertIn('1回',report['message'])
        self.assertNotIn('直近3回',report['message'])
        self.assertIn('通知集中',report['health']['days'][0]['order'])

    def test_overlap_skips_the_lock_without_reporting_a_billing_failure(self):
        self.path.parent.mkdir(parents=True)
        with (self.path.parent/'run.lock').open('a') as lock,patch('builtins.print') as warning:
            rank.fcntl.flock(lock,rank.fcntl.LOCK_EX)
            self.assertFalse(rank.refresh(self.history,self.private,rank.ORIGIN,NOW,fetch=self.send))
            warning.assert_not_called()
        self.assertFalse(self.sent)
        self.assertFalse(self.path.exists())

    def test_prior_day_pending_does_not_move_the_primary_terms_outside_their_group(self):
        def failed(route,secret,body=None):
            answer = self.send(route,secret,body)
            if route==rank.SEARCH and (len(self.sent) in (35,36,81,96,149) or len(self.sent)>164):
                raise TimeoutError()
            return answer
        self.daily(fetch=failed)
        first=self.sent[:]
        self.sent.clear()
        self.daily(day=NOW+timedelta(days=1))
        self.assertEqual(first[:16],self.sent[:16])
        self.assertEqual(set(first[:40]),set(self.sent[:40]))
        self.assertEqual(set(first[:160]),set(self.sent[:160]))
        self.assertEqual((len(self.sent),len(set(self.sent))), (164,164))
        self.assertTrue({first[34],first[35]} <= set(self.sent[16:20]))
        self.assertTrue({first[80],first[95],first[148]} <= set(self.sent[40:48]))

    def test_provider_names_are_allowlisted_and_rejections_never_look_like_a_listing(self):
        for name, cause in [('sr_rate_limit','throttle'), ('bucket_rate_limit','throttle'),
                            ('unexpected_q','changed'),('verifying','upstream'),('failed_query_rejected','upstream'),
                            ('invalid_x_resolve_links','upstream')]:
            with self.subTest(name=name),self.assertRaises(rank.notes.Issue) as caught:
                rank.notes.decode(b'',200,{'X-Brd-Error-Code':name})
            self.assertEqual(caught.exception.cause,cause)
            self.assertEqual(caught.exception.retryable,name in rank.notes.QUERY_CODES)
        flags=rank.notes.notification({'x-brd-error-code':KEY})
        self.assertNotIn(KEY, str(flags))
        for suffix in ('"', ': '+KEY+'"'):
            flags = rank.notes.notification({'Proxy-Status':'edge; details="bucket_rate_limit'+suffix,
                                             'x-brd-error-code':'unexpected_q'})
            self.assertEqual(flags['provider_code'],'bucket_rate_limit')
            self.assertNotIn(KEY,str(flags))
        self.assertEqual(rank.notes.notification({'x-brd-err-code':'verifying',
                                                 'x-brd-error-code':'invalid_x_resolve_links'})['provider_code'],
                         'invalid_x_resolve_links')

    def test_empty_serp_errors_retry_in_two_batches_with_a_gap_between_locations(self):
        waits, times = [], []
        def unstable(route, key, body=None):
            if route == rank.CREDITS:
                # 先に2件まとめて反映した後、表示が1件戻る。
                return account([100,100,100,100,98,99,98,98][min(len(self.sent),7)])
            result = self.send(route,key,body)
            if route == rank.SEARCH:
                times.append(sum(waits))
                n = len(self.sent)
                if n in (1,3,5):
                    code = 'captcha' if n == 3 else 'no_peers'
                    return rank.notes.decode(b'',200,{'x-brd-error-code':code,'x-brd-status-code':'502'})
            return result
        with patch.object(rank,'datetime',wraps=datetime) as clock:
            clock.now.return_value=NOW
            rank.morning(self.history,self.private,rank.ORIGIN,NOW,fetch=unstable,wait=waits.append)
        report=rank.summary(self.history)
        self.assertEqual(self.sent[4:],[self.sent[0],self.sent[2],self.sent[0]])
        self.assertTrue(all(times[i]-times[i-1] >= 15 for i in (4,5,6)))
        self.assertEqual((report['status'],report['checked'],report['unconfirmed'],report['left']),('ok',4,0,96))
        self.assertEqual(report['rechecks'],3)
        self.assertEqual([r['reason'] for r in report['recovered']],
                         ['取得元の一時的な混雑','取得元が検索エンジン側の確認画面に当たった'])
        for row,code in zip(report['recovered'], ('no_peers','captcha')):
            self.assertIn(code,row['detail'])
            self.assertIn('非課金',row['detail'])
        self.assertNotIn('上限が変わった',report['message'])
        self.assertFalse(self.reserve_round())

    def test_unresolved_retry_is_eligible_again_until_the_final_slot(self):
        waits=[]
        def temporary(route,key,body=None):
            if route == rank.CREDITS:
                return account(100-len(self.sent)+len(self.waived))
            result=self.send(route,key,body)
            if route==rank.SEARCH and (len(self.sent)==1 or 5 <= len(self.sent) <= 12):
                self.waived.add(len(self.sent))
                return rank.notes.decode(b'',200,{'x-brd-error-code':'no_peers'})
            return result
        with patch.object(rank,'datetime',wraps=datetime) as clock:
            clock.now.return_value=NOW
            rank.morning(self.history,self.private,rank.ORIGIN,NOW,fetch=temporary,wait=waits.append)
            for i,hour in enumerate((12,15,18,21)):
                report=rank.summary(self.history)
                self.assertEqual((report['used'],report['checked'],report['unconfirmed']),(6+2*i,3,1))
                self.assertIn('再確認も保留',report['issues'][0]['action'])
                self.assertIn('予備回',report['issues'][0]['action'])
                self.assertFalse(report['recovered'])
                at=NOW.replace(hour=hour,minute=30)
                clock.now.return_value=at
                self.assertTrue(rank.resume_if_due(self.history,self.private,rank.ORIGIN,at,fetch=temporary,wait=waits.append))
                self.assertFalse(rank.resume_if_due(self.history,self.private,rank.ORIGIN,at,fetch=temporary))
        report=rank.summary(self.history)
        self.assertEqual((report['used'],report['checked'],report['unconfirmed'],report['status']),(13,4,0,'ok'))
        self.assertEqual(self.sent[4:],[self.sent[0]]*9)
        self.assertEqual(len(report['recovered']),1)
        self.assertIn('日中の再開は4回',report['message'])

    def test_resume_account_or_pause_finishes_plan_before_legacy_failures(self):
        day=NOW.date().isoformat()
        pairs=[[f'確認用{i}',city] for i in range(4) for city in rank.LOCATIONS]
        issues=[dict(seq=i+1,term=pairs[i][0],city=pairs[i][1],cause=cause,http=200,
                     credit_cap=5000,credits_before=5000,credits_after=4999)
                for i,cause in ((1,'empty'),(2,'non_json'))]
        for status in ('blocked','paused'):
            self.sent.clear()
            current=dict(day=day,provider='brightdata',status=status,step='account',plan=pairs,
                         sent=pairs[:3],used=3,checked=1,quota=8,unconfirmed=2,cap=5000,left=4997,
                         credit_open=5000,credit_gap=True,credit_moved=True,issues=issues,
                         timings={str(x['seq']):dict(at='07:01:00',ms=100,outcome=x['cause']) for x in issues})
            locations={pairs[0][1]:{pairs[0][0]:dict(day=day,links=[])}}
            rank.store_json(self.path,dict(current=current,locations=locations,budget=dict(month='2027-01',left=4997)))
            self.assertNotIn('上限が',rank.summary(self.history)['message'])
            with patch.object(rank,'datetime',wraps=datetime) as clock:
                clock.now.return_value=NOW.replace(hour=18,minute=30)
                self.assertTrue(rank.resume_if_due(self.history,self.private,rank.ORIGIN,clock.now.return_value,
                                                  fetch=self.send,wait=lambda _:None))
            report=rank.summary(self.history)
            self.assertEqual(self.sent,[(t,rank.LOCATIONS[c]) for t,c in pairs[3:]+pairs[1:3]])
            # 旧記録の先頭は自然検索が空。再送した2件が解消しても、この1件は保留。
            self.assertEqual((report['status'],report['checked'],report['unconfirmed'],report['left']),('partial',7,1,4990))
            self.assertEqual(report['issues'][0]['seq'],1)
            self.assertEqual((len(report['recovered']),report['used'],report['quota']),(2,10,10))

    def test_unbilled_retry_failures_keep_every_hold_and_cost_nothing(self):
        waits=[]
        def outage(route,key,body=None):
            if route==rank.CREDITS:
                return account(200-len(self.sent)+len(self.waived))
            result=self.send(route,key,body)
            if route==rank.SEARCH and (len(self.sent)%2 or len(self.sent)>8):
                self.waived.add(len(self.sent))
                return rank.notes.decode(b'',200,{'x-brd-error-code':'captcha'})
            return result
        with patch.object(rank,'datetime',wraps=datetime) as clock:
            clock.now.return_value=NOW
            rank.morning(self.history,self.private,rank.ORIGIN,NOW,fetch=outage,wait=waits.append)
        report=rank.summary(self.history)
        self.assertEqual((report['used'],report['rechecks'],report['unconfirmed'],report['left']),(16,8,4,196))
        self.assertLessEqual(sum(waits),300)
        self.assertEqual(len(report['issues']),4)
        self.assertFalse(report['recovered'])

    def test_reserve_forecast_matches_the_remaining_share_and_plan(self):
        pairs=[list(pair) for pair in rank.plan(NOW,100)]
        issues=[dict(seq=i,term=q,city=c,cause='empty') for i,(q,c) in enumerate(pairs,1)]
        current=dict(day=NOW.date().isoformat(),status='partial',provider='brightdata',order='spread-5',
                     quota=4,used=4,checked=0,sent=pairs,focus=pairs,issues=issues,left=97,no_charge=1)
        for plan,room,hour,count in ((pairs,0,7,0),(pairs[::-1],1,7,0),(pairs,1,13,0),(pairs,1,7,1)):
            current.update(plan=plan,retry_room=room,no_charge=room)
            for item in issues:
                item['retry_after']=NOW.replace(hour=hour).isoformat()
            rank.store_json(self.path,dict(current=current))
            report=rank.summary(self.history)
            self.assertEqual([x['seq'] for x in report['issues'] if '予備回' in x['action']],list(range(1,count+1)))
            self.assertEqual('予備回で再送' in report['message'],bool(count))
            self.assertEqual('1件は予備回で再送' in report['health']['next'],bool(count))
            self.assertNotIn('時間を空けて再送',report['health']['next'])
        self.assertTrue(self.reserve_round(self.send_from(97)))
        self.assertEqual(self.sent,[(pairs[0][0],rank.LOCATIONS[pairs[0][1]])])

    def test_small_daily_share_counts_the_charged_failure_before_any_retry(self):
        def mixed(route,key,body=None):
            if route==rank.CREDITS:
                return account(100-len(self.sent)+len(self.waived))
            result=self.send(route,key,body)
            if route==rank.SEARCH and len(self.sent)==1:
                raise TimeoutError()
            if route==rank.SEARCH and len(self.sent)==2:
                self.waived.add(2)
                return rank.notes.decode(b'',200,{'x-brd-error-code':'no_peers'})
            return result
        report=self.daily(fetch=mixed)
        # 配分4件のうち戻るのは非課金の1件だけ。残る保留を、翌日の分を使って再送しない。
        self.assertEqual(self.sent[4:],[self.sent[0]])
        self.assertEqual((report['checked'],report['unconfirmed'],report['left']),(3,1,96))
        self.assertEqual(report['issues'][0]['seq'],2)
        self.assertEqual(report['recovered'][0]['seq'],1)

    def test_shared_balance_after_wait_shrinks_the_morning_share(self):
        balances = iter([136, 135, 134])
        def shared(route,key,body=None):
            if route == rank.CREDITS:
                return account(next(balances, 135-len(self.sent)))
            result = self.send(route,key,body)
            if route == rank.SEARCH and len(self.sent) == 1:
                raise TimeoutError()
            return result
        report = self.daily(fetch=shared)
        self.assertEqual((len(self.sent),report['used'],report['status']), (4,4,'limit'))

    def test_retry_wait_rechecks_cap_recharge_reserve_and_unexpected_debit(self):
        for stop in ('cap','billing','reserve','debit'):
            with self.subTest(stop=stop):
                self.path.unlink(missing_ok=True)
                self.sent.clear()
                waiting=False
                def wait(delay):
                    nonlocal waiting
                    waiting = len(self.sent)==4
                def restricted(route,key,body=None):
                    if route==rank.CREDITS:
                        if waiting and stop=='cap':
                            return account(97,included_credits=200,used_credits=103)
                        if waiting and stop in ('reserve','debit'):
                            return account(rank.RESERVE if stop=='reserve' else 96)
                        return account(100-max(0,len(self.sent)-1))
                    if route==rank.BILLING and waiting and stop=='billing':
                        return {**no_recharge(),'regular':{'enabled':True}}
                    result=self.send(route,key,body)
                    if route==rank.SEARCH and len(self.sent)==1:
                        return rank.notes.decode(b'',200,{'x-brd-error-code':'captcha'})
                    return result
                rank.morning(self.history,self.private,rank.ORIGIN,NOW,fetch=restricted,wait=wait)
                report=rank.summary(self.history)
                self.assertTrue(waiting)
                # 残高だけの減少では止めず、減った残高を引き継いで再送する。
                expected=(5,1,0) if stop=='debit' else (4,0,1)
                self.assertEqual((len(self.sent),report['rechecks'],report['unconfirmed']),expected)
                self.assertEqual(report['status'],dict(reserve='limit',debit='ok').get(stop,'blocked'))
                if stop=='debit':
                    self.assertEqual(report['left'],95)
                self.assertFalse(self.reserve_round())
                self.assertEqual(len(self.sent),expected[0])

    def test_monthly_ledger_at_reserve_prevents_retry_even_with_delayed_balance(self):
        rank.store_json(self.path,{'budget':dict(month='2027-01',left=rank.RESERVE+4)})
        def delayed(route,key,body=None):
            if route==rank.CREDITS:
                return account()
            result=self.send(route,key,body)
            if route==rank.SEARCH and len(self.sent)==1:
                raise TimeoutError()
            return result
        report=self.daily(fetch=delayed)
        self.assertEqual((report['left'],report['unconfirmed'],report['rechecks']),(rank.RESERVE,1,0))
        # 枠を使い切った日は、送れない再送を予告しない。
        self.assertIn('配分を使い切った',report['message'])
        self.assertNotIn('予備回で再送',report['message'])
        self.assertFalse(self.reserve_round(delayed))
        self.assertEqual(len(self.sent),4)
        self.assertEqual(json.loads(self.path.read_text())['budget']['left'],rank.RESERVE)

    def test_shared_pool_drift_during_wait_and_cap_change_stop_rechecks(self):
        self.measure_failure(header='billed=false')
        saved=self.path.read_bytes()
        def changed(route,key,body=None):
            if route==rank.CREDITS:
                return account(4800,included_credits=4800,used_credits=0)
            return self.send(route,key,body)
        self.assertTrue(self.reserve_round(changed))
        data=rank.summary(self.history)
        self.assertEqual((len(self.sent), data['left'],data['status']), (164,4800,'blocked'))
        self.assertNotIn('日中の再開は',data['message'])
        self.path.write_bytes(saved)
        raw=json.loads(saved)
        state=raw['current']
        rank.capture_credits(state,{'credits_before':4837},5000,4838)
        self.assertEqual((state['left'],state['credit_close']), (4837,4838))
        self.assertFalse(state['credit_moved'])
        self.assertIn('上限が変わった',data['message'])

    def test_delayed_balance_counts_billed_responses_and_retries_every_temporary_error(self):
        from urllib.error import HTTPError
        # 残高反映は遅れ、課金済みも毎回同じ残高に見える。
        def provider(route,key,body=None):
            if route == rank.CREDITS:
                return account()
            answer = self.send(route,key,body)
            if route != rank.SEARCH:
                return answer
            n = len(self.sent)
            if n == 1:
                return rank.notes.decode(b'',200,{'X-Brd-Debug':'key='+KEY+'; billed=false; ip=secret'})
            if n == 3:
                return rank.notes.decode(b'Not JSON',200,{'X-Brd-Error':KEY})
            if n == 5:
                return rank.notes.decode(b'',200,{'X-Brd-Debug':'billed=true'})
            if n == 7:
                raise HTTPError('',429,'',{'X-Brd-Err-Code':'failed_query_rejected'},None)
            if n == 9:
                raise TimeoutError()
            if n == 166:
                self.waived.add(len(self.sent))
                return rank.notes.decode(b'',200,{'X-Brd-Debug':'billed=false'})
            return answer
        with patch.object(rank,'datetime',wraps=datetime) as clock:
            clock.now.return_value=NOW.replace(hour=12,minute=20)
            first=self.daily(fetch=provider)
        # 課金された条件も1件引いたうえで再送する。再送の失敗は、ほかの条件を終えてから2巡目へ。
        self.assertEqual((first['used'],first['checked'],first['unconfirmed'],first['left']),(170,164,0,4833))
        self.assertCountEqual(self.sent[164:169],[self.sent[i] for i in (0,2,4,6,8)])
        self.assertEqual(self.sent[165],self.sent[169])
        self.assertEqual((first['rechecks'],len(first['recovered']),len(set(self.sent))),(6,5,164))
        self.assertFalse(first['issues'])
        self.assertIn('課金対象',next(r for r in first['recovered'] if r['seq']==5)['detail'])
        self.assertEqual(first['health']['days'][0]['held'],0)
        self.assertEqual(first['health']['days'][0]['sent'],160)
        self.assertIn('再確認',first['recovered'][0]['timing'])
        self.assertNotIn(KEY,self.path.read_text())
        self.assertNotIn('ip=secret',self.path.read_text())
        self.assertFalse(self.reserve_round(provider))
        self.assertFalse(rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(day=2,hour=13),fetch=provider))
        self.assertEqual(len(self.sent),170)

    def before_rechecks(self, fetch):
        # 初回の計画を送り切った直後に中断し、予備回の照合を独立して試す。
        def interrupt(delay):
            if len(self.sent) == 164:
                raise KeyboardInterrupt
        with patch.object(rank,'datetime',wraps=datetime) as clock, self.assertRaises(KeyboardInterrupt):
            clock.now.return_value = NOW
            rank.refresh(self.history,self.private,rank.ORIGIN,NOW,fetch=fetch,wait=interrupt)
        return rank.summary(self.history)

    def measure_failure(self, *, charged=False, delayed=False, header=None):
        def observe(route,key,body=None):
            if delayed and route == rank.CREDITS:
                return account()
            result = self.send(route,key,body)
            if route == rank.SEARCH and len(self.sent) == 1:
                if not charged:
                    self.waived.add(1)
                return rank.notes.decode(b'',200,{'x-brd-debug':header} if header else {})
            return result
        if charged:
            with patch.object(rank,'datetime',wraps=datetime) as clock:
                clock.now.return_value = NOW
                return self.daily(fetch=observe)
        return self.before_rechecks(observe)

    def reserve_round(self, fetch=None):
        return rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=13),
                                  fetch=fetch or self.send,wait=lambda _:None)

    def test_new_month_waits_for_the_renewed_free_tier(self):
        before=dict(month='2026-12',left=60,open=90)
        rank.store_json(self.path,{'budget':before})
        old=lambda route,key,body=None: account(60) if route==rank.CREDITS else self.send(route,key,body)
        report=self.daily(fetch=old)
        self.assertEqual((report['status'],report['used'],self.sent),('limit',0,[]))
        self.assertIn('無料枠が新しい月の分に更新されるまで',report['message'])
        self.assertEqual(json.loads(self.path.read_text())['budget'],before)
        self.assertTrue(self.reserve_round())
        self.assertFalse(self.reserve_round())
        self.assertEqual((len(self.sent),rank.summary(self.history)['left']),(164,4836))
        self.assertEqual(json.loads(self.path.read_text())['budget'],dict(month='2027-01',left=4836,open=5000))

    def test_legacy_balance_does_not_confirm_a_renewal(self):
        for opening in ({'credit_open':5000}, {}):
            rank.store_json(self.path,dict(budget=dict(month='2026-12',left=4836),
                                           current=dict(day='2026-12-31',status='ok',**opening)))
            self.assertEqual(self.daily()['used'],0)
            self.assertTrue(self.reserve_round())
            self.assertFalse(self.sent)

    def test_full_balance_after_a_full_opening_is_not_a_renewal(self):
        # 前月の最後の観測を満額で始めた場合、満額の表示は反映の遅れでも起きる。
        before=dict(month='2026-12',left=4840,open=5000)
        rank.store_json(self.path,{'budget':before})
        report=self.daily()
        self.assertEqual((report['status'],self.sent),('limit',[]))
        self.assertEqual(json.loads(self.path.read_text())['budget'],before)
        # 2日目は前月の台帳のまま続け、止めたままにしない。
        report=self.daily(NOW+timedelta(days=1))
        self.assertTrue(self.sent)
        self.assertEqual(report['checked'],len(self.sent))
        self.assertEqual(json.loads(self.path.read_text())['budget']['month'],'2026-12')

    def test_few_results_without_our_site_are_held_and_sent_again(self):
        full=organic('other.'+DOMAIN)['organic']
        for size in range(1,rank.MIN_DEPTH):
            with self.assertRaises(rank.notes.Issue) as caught:
                rank.extract({'organic':full[:size]},'明石')
            self.assertEqual((caught.exception.cause,caught.exception.retryable),('few',True))
        self.assertEqual(len(rank.extract({'organic':full},'明石')),rank.MIN_DEPTH)
        # 自社があれば、少ない件数でも掲載は確定できる。
        self.assertEqual(rank.position(rank.extract({'organic':organic()['organic'][:2]},'明石')),2)
        def short(route,key,body=None):
            answer=self.send(route,key,body)
            return {'organic':full[:3]} if route==rank.SEARCH and len(self.sent)==1 else answer
        report=self.daily(fetch=short)
        self.assertEqual((report['checked'],report['unconfirmed'],report['rechecks']),(164,0,1))
        self.assertEqual(self.sent[-1],self.sent[0])

    def test_old_shallow_results_are_held_until_the_next_day_confirms_them(self):
        # 旧版は空の応答と深さ不足を成功として保存した。少数でも自社があれば判定済み。
        with patch.object(rank,'extract',side_effect=[[],rank.extract(organic('example.org'),'')[:3],
                                                     rank.extract(organic(),'')[:2],rank.extract(organic(),'')]):
            report=self.daily(fetch=self.send_from(100))
        self.assertEqual((report['used'],report['left'],report['checked'],report['unconfirmed']),(4,96,2,2))
        self.assertEqual([item['seq'] for item in report['issues']],[1,2])
        self.assertEqual(report['health']['days'][0]['held'],2)
        health=self.daily(NOW+timedelta(days=1),fetch=self.send_from(100))['health']
        self.assertEqual((health['days'][1]['decided'],health['comparison']['recovered']),(2,2))

    def test_late_balance_display_is_not_a_renewal(self):
        before=dict(month='2026-12',left=2999,open=3000)
        rank.store_json(self.path,{'budget':before})
        shown=lambda route,key,body=None: account(3001) if route==rank.CREDITS else self.send(route,key,body)
        report=self.daily(fetch=shown)
        self.assertEqual((report['status'],self.sent),('limit',[]))
        self.assertEqual(json.loads(self.path.read_text())['budget'],before)
        self.assertTrue(rank.renewed(before,5000,4990))
        self.assertTrue(rank.renewed(dict(left=8,open=170),5000,4700))

    def test_retries_keep_the_fewest_attempts_first_and_space_the_same_term(self):
        waits, times = [], []
        fails = {1,2,5,6,9,10,13,15}
        def flaky(route,key,body=None):
            if route==rank.CREDITS:
                return account(1000-len(self.sent)+len(self.waived))
            result=self.send(route,key,body)
            if route==rank.SEARCH:
                times.append(sum(waits))
                if len(self.sent) in fails or len(self.sent) > first:
                    self.waived.add(len(self.sent))
                    return rank.notes.decode(b'',200,{'x-brd-error-code':'no_peers'})
            return result
        first=len(rank.plan(NOW,1000))
        with patch.object(rank,'datetime',wraps=datetime) as clock:
            clock.now.return_value=NOW
            rank.morning(self.history,self.private,rank.ORIGIN,NOW,fetch=flaky,wait=waits.append)
            for hour in (12,15,18,21):
                at=NOW.replace(hour=hour,minute=30)
                clock.now.return_value=at
                rank.resume_if_due(self.history,self.private,rank.ORIGIN,at,fetch=flaky,wait=waits.append)
        tries={}
        for i,pair in enumerate(self.sent[first:]):
            waiting=[tries.get(self.sent[n-1],0) for n in fails]
            # まだ試していない条件を、再送済みの条件が追い越さない。
            self.assertEqual(tries.get(pair,0),min(waiting))
            tries[pair]=tries.get(pair,0)+1
            previous=[times[j] for j in range(first+i) if self.sent[j][0]==pair[0]]
            self.assertGreaterEqual(times[first+i]-max(previous),rank.RETRY_DELAY)
        self.assertGreaterEqual(min(tries.values()),1)
        self.assertEqual(len(tries),len(fails))

    def test_interrupted_retry_does_not_reuse_the_previous_free_notice(self):
        def unstable(route,key,body=None):
            if route==rank.CREDITS:
                return account(200-len(self.sent)+len(self.waived))
            result=self.send(route,key,body)
            if route==rank.SEARCH and len(self.sent)==1:
                self.waived.add(1)
                return rank.notes.decode(b'',200,{'x-brd-error-code':'no_peers'})
            if route==rank.SEARCH and len(self.sent)==size+1:
                self.waived.add(size+1)
                return rank.notes.decode(b'',200,{'x-brd-error-code':'failed_query_rejected'})
            if route==rank.SEARCH and len(self.sent)==size+2:
                raise KeyboardInterrupt
            return result
        size=len(rank.plan(NOW,200))
        with patch.object(rank,'datetime',wraps=datetime) as clock:
            clock.now.return_value=NOW
            with patch.object(rank,'store_json',wraps=rank.store_json), self.assertRaises(KeyboardInterrupt):
                rank.morning(self.history,self.private,rank.ORIGIN,NOW,fetch=unstable,wait=lambda _:None)
            raw=json.loads(self.path.read_text())
            item=next(x for x in raw['current']['issues'] if x['seq']==1)
            self.assertEqual(item['recheck'],'interrupted')
            self.assertNotIn('evidence',item)
            self.assertEqual(raw['current']['timings'][str(size+1)]['evidence']['provider_code'],'failed_query_rejected')
            self.assertNotIn('retry_after',item)
            report=rank.summary(self.history)
            self.assertNotIn('再確認も非課金',report['issues'][0]['action'])
            at=NOW.replace(hour=12,minute=30)
            clock.now.return_value=at
            self.assertTrue(rank.resume_if_due(self.history,self.private,rank.ORIGIN,at,fetch=self.send_from(200),wait=lambda _:None))
        report=rank.summary(self.history)
        self.assertEqual((report['unconfirmed'],self.sent[-1]),(0,self.sent[0]))

    def send_from(self, balance):
        return lambda route,key,body=None: (account(balance-len(self.sent)+len(self.waived))
                                            if route==rank.CREDITS else self.send(route,key,body))

    def test_old_records_without_conditions_stay_on_hold_today_and_in_history(self):
        today=NOW.date().isoformat()
        for extra in ({}, {'unconfirmed':0}, {'unconfirmed':2}, {'sent':[],'unconfirmed':0}):
            with self.subTest(extra=extra):
                raw=dict(day=today,provider='brightdata',used=2,checked=0,status='partial',**extra)
                state={'current':raw,'locations':{}}
                self.path.parent.mkdir(parents=True,exist_ok=True)
                self.path.write_text(json.dumps(state))
                report=rank.summary(self.history)
                self.assertEqual(report['unconfirmed'],2)
                self.assertEqual(report['reasons'],{'送信した条件の記録なし':2})
                self.assertEqual(report['health']['days'][0]['unknown'],2)
                self.assertNotIn('held',report['health']['days'][0])
                self.assertNotIn('保留は0件',report['health']['next'])
                self.clock.return_value=NOW.date()+timedelta(days=1)
                rank.refresh(self.history,self.private,rank.ORIGIN,NOW+timedelta(days=1),fetch=self.send,wait=lambda _:None)
                self.assertEqual({d['day']:d.get('unknown') for d in rank.summary(self.history)['health']['days']}[today],2)
                self.clock.return_value=NOW.date()

    def test_resolved_first_interruption_stays_in_the_daily_summary(self):
        def stop(route,key,body=None):
            if route==rank.SEARCH:
                self.send(route,key,body)
                raise KeyboardInterrupt
            return account(200) if route==rank.CREDITS else self.send(route,key,body)
        with patch.object(rank,'datetime',wraps=datetime) as clock:
            clock.now.return_value=NOW
            with self.assertRaises(KeyboardInterrupt):
                rank.morning(self.history,self.private,rank.ORIGIN,NOW,fetch=stop,wait=lambda _:None)
            at=NOW.replace(hour=12,minute=30)
            clock.now.return_value=at
            self.assertTrue(rank.resume_if_due(self.history,self.private,rank.ORIGIN,at,fetch=self.send_from(200),wait=lambda _:None))
        report=rank.summary(self.history)
        self.assertEqual(report['unconfirmed'],0)
        self.assertEqual((report['health']['days'][0]['sent'],report['health']['days'][0]['held']),(report['checked'],0))

    def test_second_day_without_a_renewal_keeps_the_previous_ledger(self):
        rank.store_json(self.path,{'budget':dict(month='2026-12',left=900,open=900)})
        def old(route,key,body=None):
            return account(900-len(self.sent)) if route==rank.CREDITS else self.send(route,key,body)
        report=self.daily(NOW+timedelta(days=1),old)
        self.assertEqual(len(self.sent),len(rank.plan(date(2027,1,2),900)))
        self.assertEqual(report['left'],900-len(self.sent))
        self.assertEqual(json.loads(self.path.read_text())['budget']['month'],'2026-12')

    def test_day_change_while_saving_returns_the_unsent_reservation(self):
        real=rank.store_json
        def save(path,state):
            real(path,state)
            if state['current'].get('used')==3:
                self.clock.return_value=NOW.date()+timedelta(days=1)
        with patch.object(rank,'store_json',side_effect=save):
            rank.refresh(self.history,self.private,rank.ORIGIN,NOW,fetch=self.send,wait=lambda _:None)
        saved=json.loads(self.path.read_text())
        current=saved['current']
        self.assertEqual((len(self.sent),current['used'],len(current['sent']),current['status']),(2,2,2,'partial'))
        self.assertEqual((current['left'],saved['budget']['left']),(4998,4998))
        self.assertEqual(rank.summary(self.history)['unconfirmed'],0)

    def test_first_balance_timeout_starts_the_morning_plan_in_a_reserve_slot(self):
        def offline(route,key,body=None):
            raise TimeoutError(KEY)
        report=self.daily(fetch=offline)
        self.assertEqual((report['used'],report['status']),(0,'blocked'))
        self.assertIn('残高の照会に失敗',report['message'])
        self.assertTrue(self.reserve_round(offline))
        self.assertFalse(self.reserve_round())
        self.assertTrue(rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=16),
                                           fetch=self.send,wait=lambda _:None))
        report=rank.summary(self.history)
        self.assertEqual((len(self.sent),report['checked'],report['unconfirmed']),(164,164,0))

    def test_sends_without_a_recorded_condition_stay_on_hold(self):
        term=rank.schedule()[0]
        raw=dict(day=NOW.date().isoformat(),used=5,checked=2,unconfirmed=3,status='partial',
                 sent=[[term,'明石'],[term,'東京'],['別の語','東京']],issues=[])
        done={'明石':{term:{'day':raw['day']}},'東京':{term:{'day':raw['day']}}}
        for _ in range(2):
            rank.notes.restore(raw,done)
            log=rank.notes.report({'current':raw,'locations':done})
            self.assertEqual((raw['unconfirmed'],raw['unlisted']),(3,2))
            self.assertEqual(log['reasons']['送信した条件の記録なし'],2)
            self.assertEqual(sum(log['reasons'].values()),3)

    def test_incomplete_read_preserves_billing_and_stop_notices(self):
        with patch.object(rank, 'build_opener') as factory:
            response = factory().open.return_value.__enter__.return_value
            response.status = 200
            response.headers = {'X-Brd-Debug':'billed=true'}
            response.read.side_effect = TimeoutError(KEY)
            with self.assertRaises(rank.notes.Issue) as failure:
                rank.request_json(rank.SEARCH,KEY,{})
            self.assertEqual(failure.exception.facts['billing_signal'],'billed_true')
            billed = dict(seq=1,cause='timeout',**failure.exception.facts)
            self.assertFalse(rank.notes.non_billable(billed))
            self.assertEqual(rank.notes.charges({},billed),1)
            with self.assertRaises(TimeoutError):
                rank.request_json(rank.CREDITS,KEY)
            self.assertEqual(factory().open.call_args.args[0].get_header('Cache-control'),'no-cache')
            for code,cause in (('sr_rate_limit','throttle'),('policy_20000','upstream'),('invalid_x_resolve_links','upstream')):
                response.headers = {'x-brd-err-code':code}
                with self.assertRaises(rank.notes.Issue) as failure:
                    rank.request_json(rank.SEARCH,KEY,{})
                self.assertEqual((failure.exception.cause,failure.exception.retryable),(cause,False))

    def test_balance_timeout_after_wait_resumes_with_unsent_terms(self):
        values=iter((100,99))
        def offline(route,key,body=None):
            if route==rank.CREDITS:
                if left:=next(values,None):
                    return account(left)
                raise TimeoutError()
            result=self.send(route,key,body)
            if route==rank.SEARCH:
                raise TimeoutError()
            return result
        self.assertEqual(self.daily(fetch=offline)['status'],'paused')
        self.assertTrue(self.reserve_round(self.send_from(100)))
        self.assertEqual((len(self.sent),len(set(self.sent))),(4,4))

    def test_late_debit_lowers_the_balance_without_blocking_the_retry(self):
        self.measure_failure(header='billed=false')
        def late(route,key,body=None):
            if route == rank.CREDITS:
                return account(5000-len(self.sent))
            return self.send(route,key,body)
        self.assertTrue(self.reserve_round(late))
        report=rank.summary(self.history)
        self.assertEqual((len(self.sent),report['unconfirmed'],report['left']),(165,0,4835))
        # 非課金の通知は本日の配分へ戻すが、減った残高は残枠から引いたままにする。
        self.assertEqual(rank.spent(json.loads(self.path.read_text())['current']),164)
        self.assertIn('少ない方に合わせています',report['message'])
        self.assertFalse(self.reserve_round())

    def test_reserve_round_keeps_balance_evidence_for_each_send(self):
        report = self.measure_failure()
        self.assertIn('5,000 → 5,000',report['issues'][0]['timing'])
        self.assertEqual((report['checked'],report['left']), (163,4836))
        self.assertTrue(self.reserve_round())
        self.assertFalse(self.reserve_round())
        self.assertEqual(self.sent[164:],[self.sent[0]])
        data = json.loads(self.path.read_text())['current']
        self.assertEqual((data['checked'],data['unconfirmed'],data['used']),(164,0,165))
        self.assertEqual(data['credit_close'],4836)
        self.assertLessEqual(data['left'],data['credit_close'])
        self.assertIn('4,837 → 4,836',rank.summary(self.history)['recovered'][0]['timing'])

    def test_debit_lowers_the_balance_despite_a_free_notification(self):
        report = self.measure_failure(charged=True,header='billed=false')
        self.assertEqual((len(self.sent),report['unconfirmed'],report['left']),(165,0,4835))
        # 非課金の通知は本日の配分へ戻すが、減った残高は残枠から引いたままにする。
        self.assertEqual(rank.spent(json.loads(self.path.read_text())['current']),164)
        self.assertIn('少ない方に合わせています',report['message'])

    def test_delayed_debit_after_a_free_response_is_counted_once(self):
        def provider(route, key, body=None):
            if route == rank.CREDITS and len(self.sent) == 1:
                if self.waived:
                    self.waived.clear()
                    return account(5000)
            result = self.send(route,key,body)
            if route == rank.SEARCH and len(self.sent) == 1:
                self.waived.add(1)
                return rank.notes.decode(b'',200,{'x-brd-debug':'billed=false'})
            return result
        with patch.object(rank,'datetime',wraps=datetime) as clock:
            clock.now.return_value=NOW
            self.daily(fetch=provider)
        report=rank.summary(self.history)
        self.assertEqual((len(self.sent),report['left'],report['rechecks'],report['unconfirmed']),(165,4835,1,0))
        self.assertFalse(self.reserve_round())

    def test_reserve_balance_timeout_defers_to_next_slot_without_sending(self):
        self.measure_failure()
        def offline(route, key, body=None):
            self.assertEqual(route,rank.CREDITS)
            raise TimeoutError(KEY)
        self.assertTrue(self.reserve_round(offline))
        self.assertFalse(self.reserve_round())
        self.assertIn('次の予備回で再照合', rank.summary(self.history)['message'])
        self.assertEqual(len(self.sent),164)
        self.assertTrue(rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=16),
                                           fetch=self.send,wait=lambda _:None))
        self.assertEqual(self.sent[164:],[self.sent[0]])
        self.assertNotIn(KEY,self.path.read_text())

    def test_retry_after_lost_balance_uses_the_latest_send_time(self):
        self.measure_failure()
        def offline(route,key,body=None):
            if len(self.sent)>164 and route==rank.CREDITS:
                raise TimeoutError()
            result=self.send(route,key,body)
            if route==rank.SEARCH:
                raise TimeoutError()
            return result
        at=NOW.replace(hour=13)
        with patch.object(rank,'datetime',wraps=datetime) as clock:
            clock.now.return_value=at
            self.assertTrue(self.reserve_round(offline))
        current=json.loads(self.path.read_text())['current']
        rank.restore_retries(current)
        self.assertFalse(rank.due_rechecks(current,at+timedelta(seconds=1)))
        self.assertEqual(len(rank.due_rechecks(current,at+timedelta(seconds=17))),1)

    def test_only_a_changed_cap_or_billing_stops_reserve_round(self):
        for mode in ('stale','changed','debit','increased','autopay'):
            with self.subTest(mode=mode):
                self.path.unlink(missing_ok=True)
                self.sent.clear()
                self.waived.clear()
                self.measure_failure(delayed=mode=='stale')
                def verify(route,key,body=None):
                    if route == rank.CREDITS:
                        if mode == 'changed':
                            return account(4837,included_credits=4900,used_credits=63)
                        return account(dict(stale=5000,debit=4836,increased=4838,autopay=4837)[mode])
                    if route == rank.BILLING and mode=='autopay':
                        return {}
                    return self.send(route,key,body)
                self.reserve_round(verify)
                expected = int(mode in ('stale','increased','debit'))
                self.assertEqual(len(self.sent),164+expected)
                report=rank.summary(self.history)
                self.assertEqual(report['rechecks'],expected)
                self.assertEqual(report['unconfirmed'],1-expected)
                self.assertEqual(report['left'],4836-expected)

    def test_post_send_balance_timeout_keeps_the_reservation_and_resumes_unsent_terms(self):
        def lost(route,key,body=None):
            if route == rank.CREDITS and self.sent:
                raise OSError()
            result = self.send(route,key,body)
            if route == rank.SEARCH:
                return rank.notes.decode(b'',200,{'x-brd-debug':'billed=false'})
            return result
        report = self.daily(fetch=lost)
        self.assertEqual(report['status'],'paused')
        self.assertEqual(report['left'],4999)
        self.assertIn('残高不明',report['issues'][0]['timing'])
        self.assertNotIn('直近の送信後',report['message'])
        self.assertTrue(self.reserve_round())
        self.assertEqual((len(self.sent),len(set(self.sent))), (164,164))
        self.assertFalse(self.reserve_round())
        self.assertEqual(rank.summary(self.history)['rechecks'],0)

    def test_interrupted_recheck_goes_behind_the_untried_originals(self):
        def reject(route,key,body=None):
            answer=self.send(route,key,body)
            if route==rank.SEARCH and len(self.sent) in (2,11,16):
                self.waived.add(len(self.sent))
                return rank.notes.decode(b'',200,{'x-brd-debug':'billed=false'})
            return answer
        self.before_rechecks(reject)
        state=json.loads(self.path.read_text())
        # 重複した保留ログがあっても、1巡で再送するのは各検索条件につき一度だけ。
        state['current']['issues'].append(dict(state['current']['issues'][0]))
        self.path.write_text(json.dumps(state))
        def crash(route,key,body=None):
            result=self.send(route,key,body)
            if route==rank.SEARCH:raise KeyboardInterrupt
            return result
        def reserve(hour,fetch):
            return rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=hour),fetch=fetch,wait=lambda _:None)
        with self.assertRaises(KeyboardInterrupt):
            reserve(13,crash)
        self.assertFalse(reserve(13,self.send))
        self.assertTrue(reserve(16,self.send))
        self.assertFalse(reserve(19,self.send))
        report=rank.summary(self.history)
        self.assertEqual(self.sent[164],self.sent[1])
        self.assertEqual(Counter(self.sent[165:]),Counter([self.sent[1],self.sent[10],self.sent[15]]))
        self.assertNotEqual(self.sent[165],self.sent[1])
        self.assertEqual((report['used'],report['checked'],report['unconfirmed']),(168,164,0))
        self.assertEqual(report['checked']+report['unconfirmed'],len(set(self.sent)))

    def test_unbilled_holds_clear_within_the_daily_send_limit(self):
        def shortage(route,key,body=None):
            answer=self.send(route,key,body)
            if route == rank.SEARCH and len(self.sent) <= 164 and len(self.sent)%4==0:
                self.waived.add(len(self.sent))
                return rank.notes.decode(b'?',200,{'x-brd-debug':'billed=false'})
            return answer
        for limit,used,held in ((rank.MAX_SENDS,205,0),(180,180,25)):
            with self.subTest(limit=limit),patch.object(rank,'MAX_SENDS',limit),\
                    patch.object(rank,'datetime',wraps=datetime) as clock:
                self.path.unlink(missing_ok=True)
                self.sent.clear()
                self.waived.clear()
                clock.now.return_value=NOW
                data=self.daily(fetch=shortage)
                self.assertEqual((data['used'],data['unconfirmed'],data['left']),(used,held,5000-used+41))
                for hour in (13,16,19,22):
                    self.assertFalse(rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=hour),
                                                        fetch=self.send,wait=lambda _: None))
                report=rank.summary(self.history)
                self.assertEqual((report['used'],report['checked'],report['rechecks']),(used,164-held,used-164))
                self.assertNotIn('予備回で再送',report['health']['next'])
                self.assertEqual(len(set(self.sent)),164)
                self.assertEqual(max(Counter(self.sent).values()),2)

    def test_rechecks_require_consistent_records_and_fifteen_full_seconds(self):
        def interrupt(route,key,body=None):
            answer=self.send(route,key,body)
            if route==rank.SEARCH and len(self.sent)==1:
                self.waived.add(len(self.sent))
                return rank.notes.decode(b'',200,{'x-brd-debug':'billed=false'})
            if route==rank.SEARCH and len(self.sent)==164:
                raise KeyboardInterrupt()
            return answer
        with patch.object(rank,'datetime',wraps=datetime) as clock:
            clock.now.return_value=NOW.replace(microsecond=750000)
            with self.assertRaises(KeyboardInterrupt):
                self.daily(fetch=interrupt)
        raw=json.loads(self.path.read_text())
        state=raw['current']
        self.assertEqual(state['used'],state['quota'])
        at=NOW.replace(second=15,microsecond=750000)
        self.assertFalse(rank.due_rechecks(state,at.replace(microsecond=749999)))
        self.assertEqual(len(rank.due_rechecks(state,at)),1)
        edited=json.loads(self.path.read_text())['current']
        edited['sent'][0][0]='想定外'
        edited['issues'][0]['term']='想定外'
        self.assertFalse(rank.due_rechecks(edited,at))
        contradictory=json.loads(self.path.read_text())['current']
        contradictory['issues'].append(dict(contradictory['issues'][0],billing_signal='billed_true'))
        for cause in ('empty','interrupted'):
            contradictory['issues'][1]['cause']=cause
            for order in (1,-1):
                opposite=json.loads(json.dumps(contradictory))
                opposite['issues']=opposite['issues'][::order]
                # 記録が食い違う条件も再送するが、非課金の通知は使わず1件と数える。
                for _ in range(2):
                    item,=rank.due_rechecks(opposite,at)
                    self.assertEqual((item['billing_signal'],rank.notes.charges(opposite,item)),('conflict',1))
                    rank.notes.restore(opposite,{})
        for stamp in ('2027-01-01T03:30:00.750000+00:00','2027-01-01T00:01:12','2027-01-01Tbad'):
            state['issues'][0]['retry_after']=stamp
            self.assertFalse(rank.due_rechecks(state,at.replace(hour=12, minute=30, second=0, microsecond=749999)))
        state['issues'][0]['retry_after']='2027-01-01T03:30:00.750000+00:00'
        self.assertEqual(len(rank.due_rechecks(state,at.replace(hour=12, minute=30, second=0))),1)
        self.assertTrue(rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=13),fetch=self.send))
        result=rank.summary(self.history)
        # 送信記録の直後に中断した164件目も、課金されたとみなしたうえで取り直す。
        self.assertCountEqual(self.sent[164:],[self.sent[0],self.sent[163]])
        self.assertEqual((result['checked'],result['unconfirmed'],result['left']),(164,0,4835))

    def test_duplicate_unsent_terms_in_a_recovered_plan_are_not_sent_twice(self):
        def unavailable(route,key,body=None):
            result=self.send(route,key,body)
            if route==rank.SEARCH:
                raise TimeoutError()
            return result
        self.daily(fetch=unavailable)
        state=json.loads(self.path.read_text())
        plan=state['current']['plan']
        plan[7:9]=[plan[6],plan[6]]
        self.path.write_text(json.dumps(state))
        self.assertTrue(self.reserve_round())
        self.assertEqual((len(self.sent),len(set(self.sent))),(162,162))

    def test_resume_with_less_capacity_shrinks_the_daily_share(self):
        def fail(route,key,body=None):
            answer = self.send(route,key,body)
            if route==rank.SEARCH:
                return rank.notes.decode(b'',200,{'x-brd-debug':'billed=false'})
            return answer
        self.daily(fetch=fail)
        def tight(route,key,body=None):
            if route==rank.CREDITS:return account(4000-len(self.sent))
            return self.send(route,key,body)
        self.assertTrue(rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=13),fetch=tight))
        report=rank.summary(self.history)
        self.assertEqual((report['status'],report['quota'],report['used'],report['rechecks']),('limit',164,154,0))
        self.assertFalse(rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=16),fetch=tight))
        self.assertEqual(len(self.sent),len(set(self.sent)))

    def test_recheck_cannot_cross_the_payment_or_daily_limit(self):
        def fail(route,key,body=None):
            answer = self.send(route,key,body)
            if route==rank.SEARCH and len(self.sent)==1:
                self.waived.add(len(self.sent))
                return rank.notes.decode(b'',200,{'x-brd-debug':'billed=false'})
            return answer
        self.before_rechecks(fail)
        original=self.path.read_bytes()
        for route,data in [(rank.CREDITS,account(8)), (rank.BILLING,{})]:
            self.path.write_bytes(original)
            def restricted(url,key,body=None):
                return data if route==url else self.send(url,key,body)
            ran=rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=13),fetch=restricted)
            self.assertEqual(ran,route==rank.CREDITS)
            self.assertEqual(len(self.sent),164)
            self.assertIn(rank.summary(self.history)['status'],('blocked','limit'))
        self.path.write_bytes(original)
        at=NOW.replace(hour=12,minute=30)
        self.assertEqual(rank.due_rechecks(json.loads(original)['current'],at.replace(hour=7,minute=0,second=14)),[])
        self.assertEqual(len(rank.due_rechecks(json.loads(original)['current'],at.replace(hour=7,minute=0,second=15))),1)
        self.assertFalse(rank.resume_if_due(self.history,self.private,rank.ORIGIN,at.replace(day=2),fetch=self.send))

    def test_conflicting_and_non_individual_charges_never_qualify(self):
        for values in ['true','false; billed=true','false, billed=true', 'false; billed=none','0','',KEY]:
            with self.subTest(values=values):
                flags=rank.notes.notification({'X-Brd-Debug':'billed='+values, 'X-Brd-Err-Code':'verifying'})
                self.assertFalse(rank.notes.non_billable(flags))
                self.assertNotIn(KEY,str(flags))
        for field in ('code=1, billed=true','billed=false; billed=xyz', 'billed=true; billed=false'):
            flags = rank.notes.notification({'X-Brd-Debug':field,'X-Brd-Err-Code':'verifying'})
            self.assertFalse(rank.notes.non_billable(flags))
        self.assertFalse(rank.notes.non_billable(rank.notes.notification({'X-Brd-Debug':'billed=false',
                                                                        'X-Brd-Err-Code':'sr_rate_limit'})))
        for headers in ({'X-Brd-Error':'verifying: '+KEY}, {'X-Brd-Err-Code':'unknown'},
                        {'Proxy-Status':'edge; error=timeout; details="verifying"'}):
            self.assertFalse(rank.notes.non_billable(rank.notes.notification(headers)))
        for cause in ('throttle','format','http','upstream','changed','legacy'):
            self.assertFalse(rank.notes.temporary(dict(cause=cause,billing_signal='billed_false')))

    def test_recheck_reserves_before_send_and_stops_after_three_possible_charges(self):
        def initial(route,key,body=None):
            answer=self.send(route,key,body)
            if route==rank.SEARCH and len(self.sent)==1:
                self.waived.add(len(self.sent))
                return rank.notes.decode(b'',200,{'X-Brd-Debug':'billed=false'})
            return answer
        self.before_rechecks(initial)
        def crash(route,key,body=None):
            answer=self.send(route,key,body)
            if route==rank.SEARCH:
                raise KeyboardInterrupt
            return answer
        for count,hour in enumerate((13,16,19),1):
            with self.assertRaises(KeyboardInterrupt):
                rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=hour),fetch=crash)
            data=rank.summary(self.history)
            self.assertEqual((data['rechecks'],data['unconfirmed'],data['used'],data['left']),(count,1,164+count,4837-count))
        self.assertFalse(rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=22),fetch=self.send))
        self.assertEqual(self.sent[164:],[self.sent[0]]*3)
        self.assertEqual(len(data['issues']),1)
        self.assertIn('3回に達した',data['issues'][0]['action'])

    def test_query_rejections_allow_other_conditions_after_waiting(self):
        from urllib.error import HTTPError
        waits=[]
        def reject(route,secret,body=None):
            answer = self.send(route,secret,body)
            if route == rank.SEARCH and len(self.sent) in (1,5):
                code = 'repeat_query_rejected' if len(self.sent)==1 else 'failed_query_rejected'
                raise HTTPError('',429,'',{'x-brd-error-code':code,'x-brd-error':KEY},None)
            if route==rank.SEARCH and len(self.sent)==3:
                raise HTTPError('',502,'',{'x-brd-err-code':'verifying'},None)
            return answer
        rank.morning(self.history,self.private,rank.ORIGIN,NOW,fetch=reject,wait=waits.append)
        report=rank.summary(self.history)
        self.assertEqual(waits,[15,15,15,15,15])
        self.assertEqual((len(set(self.sent)),report['checked']), (164,164))
        self.assertIn('repeat_query_rejected',self.path.read_text())
        self.assertNotIn(KEY,self.path.read_text())
        self.assertEqual(len(report['recovered']),3)
        for http,code in [(429,'sr_rate_limit'),(403,'unexpected_q'),(401,'failed_query_rejected')]:
            self.assertFalse(rank.notes.describe(HTTPError('',http,'',{'x-brd-error-code':code},None)).retryable)

    def test_extend_only_the_missing_terms_and_cities(self):
        def fill():
            rank.refresh(self.history, self.private, rank.ORIGIN, NOW, fetch=self.send, extend=True)
        fill()
        self.assertFalse(self.sent)
        stage = {'current':{'provider':'brightdata','day':NOW.date().isoformat(),'status':'ok',
                           'quota':2,'used':2,'checked':2},'locations':{},'budget':{'month':'2027-01','left':4998}}
        term=rank.terms(rank.PRIMARY)[0]
        for city in rank.LOCATIONS:
            stage['locations'][city]={term:{'day':stage['current']['day'],'links':[]}}
        rank.store_json(self.path,stage)
        fill()
        items=rank.summary(self.history)
        self.assertEqual((items['checked'],items['quota'],len(self.sent)),(164,164,162))
        self.assertNotIn(term,[t for t,c in self.sent])
        fill()
        self.assertEqual(self.daily(),items)
        self.assertEqual(len(self.sent),162)

    def test_isolated_invalid_links_and_repeated_invalid_responses(self):
        def incomplete(route,secret,body=None):
            response=self.send(route,secret,body)
            if route==rank.SEARCH and len(self.sent) in [1,166,167,168,169,170,171]:
                return {'organic':[{'link':'/unsupported'}]}
            return response
        result=self.daily(fetch=incomplete)
        self.assertEqual((result['status'],result['checked'],result['unconfirmed']),('ok',164,0))
        self.assertEqual(result['left'],5000-165)
        self.assertEqual(self.daily(fetch=incomplete),result)
        stop=self.daily(NOW+timedelta(days=1),incomplete)
        self.assertEqual((stop['status'],stop['checked'],stop['unconfirmed']),('paused',0,6))
        self.assertEqual(len(self.sent),171)

    def test_resume_only_unsent_requests_after_an_outage(self):
        waits = []
        def interrupted(route, key, body=None):
            result = self.send(route,key,body)
            if route == rank.SEARCH and 2 <= len(self.sent) <= 4:
                raise json.JSONDecodeError('empty','',0)
            return result
        rank.morning(self.history,self.private,rank.ORIGIN,NOW,fetch=interrupted,wait=waits.append)
        data = rank.summary(self.history)
        self.assertEqual(waits,[10,30,60,15,15])
        self.assertEqual((data['checked'],data['used'],data['quota'],data['status']),(164,167,167,'ok'))
        self.assertEqual(len(set(self.sent)),164)
        self.assertEqual(data['left'],4833)
        self.assertFalse(rank.plan(date(2027,1,31),10))
        self.assertEqual(len(rank.plan(date(2027,1,31),5000)),200)

    def test_sent_record_and_recheck_share_one_observation(self):
        import rank_notes as notes
        term = rank.schedule()[0]
        raw = {'day':NOW.date().isoformat(), 'checked':1, 'used':4,
               'sent':[[term,'明石'], [term,'東京'], ['東京の続き','東京']],
               'repairs':[{'seq':2,'original':1,'term':term,'city':'明石'}],
               'issues':[{'seq':1,'term':term,'city':'明石','cause':'empty','recheck':'ok'},
                         {'seq':2,'term':term,'city':'東京','cause':'interrupted'},
                         {'seq':3,'term':term,'city':'東京','cause':'timeout'}]}
        state = {'current':raw, 'locations':{}}
        for _ in range(2):
            notes.restore(raw,state['locations'])
            log = notes.report(state)
            self.assertEqual([i['seq'] for i in log['issues']], [3,4])
            self.assertEqual(len(log['recovered']),1)
            self.assertEqual(raw['unconfirmed'],2)
            self.assertEqual(sum(log['reasons'].values()),2)
            self.assertIn(notes.WHY['timeout'],log['reasons'])
            self.assertEqual(raw['checked'] + raw['unconfirmed'],len(raw['sent']))

    def test_official_notice_is_not_a_rank_even_with_usable_json(self):
        from email.message import Message
        from urllib.error import HTTPError
        import rank_notes as notes
        for name,value in [('X-Brd-Err-Code','target_40020'),('x-brd-error-code','target_40020'),
                           ('Proxy-Status','brd.superproxy.io; error=connection_timeout; details="target_40020: '+KEY+'"')]:
            headers=Message()
            headers[name]=value
            for raw in (b'', b'upstream', json.dumps(organic()).encode()):
                with self.assertRaises(notes.Issue) as observation:
                    notes.decode(raw,200,headers)
                issue=observation.exception
                self.assertEqual(issue.facts['provider_code'],'target_40020')
                self.assertTrue(issue.facts['provider_flag'])
                self.assertNotIn(KEY,str(issue.facts))
            error=notes.describe(HTTPError('',502,'',headers,None))
            self.assertEqual(error.facts['provider_code'],'target_40020')
            self.assertNotIn(KEY,str(error.facts))
        self.assertEqual(notes.decode(b'{}',200,{'Proxy-Status':'brd.superproxy.io; received-status=200'}),{})
        for name in ('x-brd-err-msg','x-brd-err-code','x-brd-error-code'):
            with self.assertRaises(notes.Issue) as failed:
                notes.decode(b'{"organic":[]}',200,{name:KEY})
            self.assertTrue(failed.exception.facts['provider_flag'])
            self.assertNotIn(KEY,str(failed.exception.facts))

    def test_provider_stop_signals_do_not_spend_the_next_slot(self):
        import rank_notes as notes
        for i,code in enumerate(['policy_20220','client_10110','client_10001','policy_20000']):
            def stopped(route,secret,body=None):
                response=self.send(route,secret,body)
                if route==rank.SEARCH:
                    return notes.decode(b'',200,{'x-brd-err-code':code,'x-brd-error':KEY})
                return response
            data=self.daily(NOW+timedelta(days=i),stopped)
            self.assertEqual((data['status'],data['used'],data['checked']),('blocked',1,0))
            self.assertIn(code,data['issues'][0]['detail'])
            self.assertNotIn(KEY,self.path.read_text())
            self.assertNotIn('can_resume',data)

    def test_failures_do_not_feed_the_same_query_to_the_next_location(self):
        def flaky(route,key,body=None):
            answer=self.send(route,key,body)
            if route == rank.SEARCH and len(self.sent) in (1,4,39,49,159):
                return rank.notes.decode(b'',200,{'x-brd-error':'unavailable'})
            return answer
        result=self.daily(fetch=flaky)
        self.assertEqual((result['checked'],result['unconfirmed'],result['used']),(164,0,169))
        self.assertEqual(len(set(self.sent)),164)
        self.assertFalse(any(a[0]==b[0] for a,b in zip(self.sent,self.sent[1:])))
        self.assertEqual([row['term'] for row in result['recovered']], [self.sent[n-1][0] for n in (1,4,39,49,159)])
        self.assertIn(rank.notes.WHY['upstream'],result['recovered'][0]['reason'])
        self.assertNotIn('unavailable',str(result))
        self.assertEqual(result['daily'],rank.schedule()[:80])

    def test_absolute_google_redirects_are_not_direct_results(self):
        row=organic()
        row['organic'].append({'link':'https://www.google.com/goto?token='+KEY})
        with self.assertRaises(rank.notes.Issue) as problem:
            rank.extract(row,'明石 AI')
        self.assertEqual(problem.exception.cause,'redirect')
        self.assertNotIn(KEY,str(problem.exception.facts))
        row['organic'][-1]['link']='https://example.org/goto'
        self.assertEqual(len(rank.extract(row,'明石 AI')),6)

    def test_stricter_limit_wins_when_the_provider_sends_two_codes(self):
        import rank_notes as notes
        from urllib.error import HTTPError
        headers={'x-brd-err-code':'server_50200',
                 'Proxy-Status':'brd.superproxy.io; error=connection_refused; details="peer_30050: '+KEY+'"'}
        with self.assertRaises(notes.Issue) as failed:
            notes.decode(b'',200,headers)
        http=notes.describe(HTTPError('',502,'',headers,None))
        for outcome in (http,failed.exception):
            self.assertEqual(outcome.cause,'throttle')
            self.assertFalse(outcome.retryable)
            self.assertEqual(outcome.facts['provider_code'],'peer_30050')
            self.assertNotIn(KEY,str(outcome.facts))

    def test_preserves_a_safe_clock_for_each_outcome_and_compares_matching_pairs(self):
        from unittest.mock import patch
        import rank_notes as notes
        def outage(route, token, body=None):
            answer = self.send(route, token, body)
            if route==rank.SEARCH and (len(self.sent) in (1,2,5,9) or len(self.sent)>164):
                return notes.decode(b'',200,{'X-Brd-Err-Code':'target_40020','x-brd-error':KEY})
            return answer
        with patch.object(rank,'monotonic',side_effect=cycle((10,10.125))):
            partial = self.daily(fetch=outage)
        day=partial['health']['days'][0]
        self.assertEqual((day['decided'],day['sent'],day['goal'],day['notices']),(156,160,160,4))
        self.assertEqual((day['adjacent'],day['elapsed_ms']),(0,125))
        self.assertNotIn('comparison',partial['health'])
        self.assertIn('4件',partial['health']['next'])
        self.assertIn('本文が空の応答は4件',partial['health']['next'])
        state=json.loads(self.path.read_text())
        self.assertEqual(state['current']['order'],'spread-5')
        # 旧方式の保存済み記録との比較を確かめる。
        state['current']['order']='spread-4'
        rank.store_json(self.path,state)
        log=state['current']['timings']
        self.assertEqual(len(log),172)
        self.assertRegex(log['2']['at'],r'^\d\d:\d\d:\d\d$')
        self.assertEqual((log['2']['ms'],log['2']['wait'],log['2']['outcome']),(125,10,'empty'))
        self.assertEqual(log['3']['outcome'],'ok')
        self.assertIn('125ミリ秒',partial['issues'][0]['timing'])
        self.assertIn('target_40020',partial['issues'][0]['detail'])
        self.assertNotIn(KEY,self.path.read_text())
        self.assertNotIn(KEY,json.dumps(partial))
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
        self.sent.clear()
        second=self.daily(NOW+timedelta(days=1))
        self.assertEqual(len(self.sent),164)
        compare=second['health']['comparison']
        self.assertEqual(second['health']['baseline'],compare)
        self.assertIn('15秒',second['health']['days'][0]['order'])
        self.assertEqual((compare['count'],compare['recovered'],compare['new'],compare['both']),(160,4,0,0))
        self.assertEqual((compare['before'],compare['after']),(156,160))
        self.assertEqual(len(json.loads(self.path.read_text())['diagnostics'][partial['day']]['timings']),172)

    def test_health_survives_stops_without_fake_results(self):
        def outage(route,key,body=None):
            response=self.send(route,key,body)
            if route==rank.SEARCH:
                raise TimeoutError(KEY)
            return response
        data=self.daily(fetch=outage)
        row=data['health']['days'][0]
        self.assertEqual((row['sent'],row['held'],row['goal']),(6,6,160))
        self.assertIn('未送信',data['health']['next'])
        self.assertTrue(rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=13),
                                           fetch=self.send,wait=lambda _:None))
        state=json.loads(self.path.read_text())
        self.assertEqual(state['current']['timings']['7']['slot'],12)
        self.assertEqual((len(set(self.sent)),len(self.sent)),(164,170))
        self.assertEqual(rank.summary(self.history)['health']['days'][0]['decided'],160)
        self.sent.clear()
        data=self.daily(NOW+timedelta(days=1),fetch=lambda *args:account(is_enabled=False))
        self.assertEqual(data['status'],'blocked')
        self.assertEqual(data['health']['stop'],'無料枠の確認')
        self.assertFalse(self.sent)
        self.assertNotIn('comparison',data['health'])
        self.assertNotIn(KEY,str(data['health']))

    def test_improvement_log_handles_new_and_old_rows_without_guessing(self):
        import rank_notes as notes
        import rank_health as health
        loc=['明石 AI 自動化','東京']
        d={'day':'2027-01-02','used':1,'status':'partial','sent':[loc],'focus':[loc],
           'checked':0,'timings':{'1':{'at':'12:30:19','ms':42,'slot':12,'outcome':'empty'}}}
        notes.add(d,*loc,notes.Issue('empty',provider_flag=True,provider_code=KEY,endpoint=KEY,http=KEY,body=KEY))
        out={'current':d}
        self.assertNotIn(KEY,str(out))
        self.assertIn('障害番号の記録がない',health.summary(out,[],[])['next'])
        self.assertIn('予備回',notes.report(out)['issues'][0]['timing'])
        old={**d,'issues':[],'checked':1,'order':'spread-1','day':'2027-01-01'}
        out['diagnostics']={old['day']:old}
        older={**old,'day':'2026-12-31','order':'old'}
        out['diagnostics'][older['day']]=older
        d['order']='spread-1'
        view=health.summary(out,[],[])
        self.assertEqual(view['comparison']['day'],old['day'])
        self.assertEqual(view['baseline']['day'],older['day'])
        self.assertEqual(view['comparison']['new'],1)
        self.assertFalse(health.summary({'current':{'status':'unset'}},[],[]))
        # 30日ちょうど、30日超の境界。古い語を今日の重点に加えない。
        notes.archive(out,dict(d, day='2027-01-30'))
        self.assertEqual(set(out['diagnostics']),{'2027-01-30','2027-01-01'})
        d['checked']=1
        d['sent']=[['兵庫 AI 改善','東京']]
        row, pairs, held = health.outcome(d)
        self.assertEqual((row['used'],row['checked'],row['unknown'],pairs,held),(1,1,1,None,None))
        self.assertNotIn('decided',row)

    def test_diagnostic_retention_and_equal_denominators(self):
        import rank_health as health
        prev={'day': '2026-12-31', 'sent':[['旧語','明石'],['同じ語','東京'],['継続','東京']],
              'focus':[['旧語','明石'],['同じ語','東京'],['継続','東京']],'checked':2,
              'issues':[{'term':'継続','city':'東京','cause':'legacy'}]}
        date_key='2027-01-01'
        pairs=[['同じ語','明石'],['同じ語','東京'],['継続','東京'],['新語','明石']]
        log={'day':date_key,'focus':pairs,'sent':pairs,'checked':1, 'status':'partial','order':'spread-1',
             'issues':[{'term':q,'city':place,'cause':'redirect'} for q,place in pairs[1:]]}
        state={'current':log,'diagnostics':{prev['day']:prev,'2026-11-01':prev,
                                            '2026-12-30':{'checked':2,'issues':[]}}}
        result=health.summary(state,[],[])
        # 送信した条件が残っていない日も、件数だけは消さない。
        self.assertEqual([row['day'] for row in result['days']],[date_key,'2026-12-31','2026-12-30'])
        self.assertEqual(result['days'][2]['checked'],2)
        self.assertNotIn('decided',result['days'][2])
        compare=result['comparison']
        self.assertEqual((compare['count'],compare['recovered'],compare['new'],compare['both']),(2,0,1,1))
        self.assertEqual(result['baseline'],compare)
        self.assertIn('中継',result['next'])
        log['checked']=0
        unclear=health.summary(state,[],[])
        self.assertIn('記録がそろわない',unclear['next'])
        self.assertEqual(len(unclear['days']),3)
        self.assertNotIn('comparison',unclear)
        log.update(checked=1,focus=pairs+[['未送信','東京']])
        self.assertIn('未送信',health.summary(state,[],[])['next'])
        log['status']='limit'
        self.assertIn('無料枠',health.summary(state,[],[])['next'])
        log['status']='running'
        log['timings']={'1':{'outcome':'pending'}}
        log['checked']=0
        self.assertEqual(health.summary(state,[],[])['days'][0]['sent'],3)

    def test_previous_day_is_restored_even_when_an_interruption_is_followed_by_new_day(self):
        def crash(route,key,body=None):
            answer=self.send(route,key,body)
            if route==rank.SEARCH:
                raise KeyboardInterrupt()
            return answer
        with self.assertRaises(KeyboardInterrupt):
            self.daily(fetch=crash)
        self.sent.clear()
        report=self.daily(NOW+timedelta(days=1))
        self.assertEqual(report['health']['comparison']['recovered'],1)
        self.assertIn('中断',report['past_issues'][0]['reason'])
        old=json.loads(self.path.read_text())['diagnostics'][NOW.date().isoformat()]
        self.assertEqual(old['timings']['1']['outcome'],'pending')
        self.assertIsNone(report['health']['days'][1]['elapsed_ms'])
        self.assertEqual(len(set(self.sent)),len(self.sent))

    def test_diagnostic_priorities_and_untrusted_values(self):
        import rank_notes as notes
        for raw,codes in [(b'',{'x-brd-err-code':'client_10001','x-brd-error-code':'peer_30050'}),
                          (b'{}',{'x-brd-err-code':'policy_20220','x-brd-error-code':'client_10001'})]:
            with self.assertRaises(notes.Issue) as guarded:
                notes.decode(raw,200,codes)
            self.assertEqual(guarded.exception.cause,'throttle')
            self.assertFalse(guarded.exception.retryable)
        bad={'day':'2026-12-31','used':1,'checked':0,'sent':[['明石 AI','明石']],
             'timings':{'1':{'at':KEY,'ms':KEY,'wait':KEY,'outcome':KEY}},
             'issues':[{'seq':1,'term':'明石 AI','city':'明石','cause':'missing','provider_code':KEY}]}
        log=notes.report({'current':bad})
        self.assertNotIn(KEY,str(log))

    def test_diagnostic_code_excludes_arbitrary_provider_text(self):
        import rank_notes as notes
        cur = {'day':NOW.date().isoformat(), 'used':0}
        for code in ('server_50200', 'policy_20000', KEY, 'client_10050?secret='+KEY):
            with self.assertRaises(notes.Issue) as caught:
                notes.decode(b'',200,{'x-brd-error-code':code})
            cur['used']+=1
            notes.add(cur,f"確認用{cur['used']}",'明石',caught.exception)
        report = notes.report({'current':cur})
        self.assertIn('server_50200',report['issues'][0]['detail'])
        self.assertIn('policy_20000',report['issues'][1]['detail'])
        self.assertNotIn(KEY,json.dumps([report,cur]))

    def test_resume_on_changed_schedule_does_not_overrun_daily_budget(self):
        self.daily()
        data = json.loads(self.path.read_text())
        data['current'].update(used=165,quota=165,status='paused',can_resume=True)
        data['current']['repairs']=[{'seq':165,'original':2}]
        self.path.write_text(json.dumps(data))
        once = len(self.sent)
        rank.refresh(self.history,self.private,rank.ORIGIN,NOW,extend=True,fetch=self.send)
        self.assertEqual(len(self.sent),once)

    def test_repair_calls_count_towards_the_limit_without_preventing_resume(self):
        def problem(uri, key, body=None):
            data = self.send(uri,key,body)
            if uri == rank.SEARCH and len(self.sent) > 1:
                raise TimeoutError()
            return data
        self.daily(NOW.replace(day=31), problem)
        data=json.loads(self.path.read_text())
        state=data['current']
        state['repairs']=[dict(seq=8,term=state['sent'][1][0],city=state['sent'][1][1],original=2)]
        state['used']+=1
        self.path.write_text(json.dumps(data))
        rank.refresh(self.history,self.private,rank.ORIGIN,NOW.replace(day=31),extend=True,fetch=self.send)
        self.assertEqual(rank.summary(self.history)['used'],200)
        self.assertEqual(len(set(self.sent)),199)
        # 再確認分が通常送信リストと別でも、実際の失敗を中断として二重計上しない。
        result = rank.summary(self.history)
        self.assertEqual(result['checked'] + result['unconfirmed'],199)

    def test_stop_when_resuming_does_not_help(self):
        waits = []
        def broken(route, key, body=None):
            result = self.send(route,key,body)
            if route == rank.SEARCH and len(self.sent)>1:
                raise TimeoutError()
            return result
        rank.morning(self.history,self.private,rank.ORIGIN,NOW,fetch=broken,wait=waits.append)
        self.assertEqual(waits,[10,30,60,10,30])
        self.assertEqual(len(self.sent),7)
        self.assertEqual(len(set(self.sent)),7)

    def test_recovery_from_zero_and_reset_after_a_valid_response(self):
        waits=[]
        def flaky(route, key, body=None):
            data=self.send(route,key,body)
            if route == rank.SEARCH and len(self.sent) in (1,2,3,5,7,8,9):
                raise TimeoutError()
            return data
        rank.morning(self.history,self.private,rank.ORIGIN,NOW,fetch=flaky,wait=waits.append)
        result=rank.summary(self.history)
        self.assertEqual(waits,[10,30,60,10,10,30,120,15,15])
        self.assertEqual((result['checked'],result['used'],result['unconfirmed']),(164,171,0))
        self.assertIn('計300秒',result['message'])
        self.assertEqual(len(set(self.sent)),164)

    def test_first_six_empty_then_finish_unsent_before_the_holds(self):
        waits = []
        def unavailable(route, key, body=None):
            result = self.send(route, key, body)
            if route == rank.SEARCH:
                raise rank.notes.Issue('empty', retryable=True)
            return result
        self.daily(fetch=unavailable)
        data = rank.summary(self.history)
        self.assertTrue(data['can_resume'])
        self.assertIn('直近3回', data['message'])
        self.assertEqual((data['checked'], data['used']), (0, 6))
        data_before = self.path.read_bytes()
        self.keyfile.chmod(0o644)
        rank.refresh(self.history, self.private, rank.ORIGIN, NOW, fetch=self.send, extend=True)
        self.keyfile.unlink()
        rank.refresh(self.history, self.private, rank.ORIGIN, NOW, fetch=self.send, extend=True)
        self.assertEqual(self.path.read_bytes(), data_before)
        self.keyfile.write_text(json.dumps({'key':KEY,'zone':ZONE}))
        self.keyfile.chmod(0o600)
        # 共有残高の増減で中断前の予定を広げない。
        with patch.object(rank, 'plan', return_value=rank.plan(date(2027,1,31),5000)):
            rank.morning(self.history, self.private, rank.ORIGIN, NOW, fetch=self.send, extend=True, wait=waits.append)
        self.assertEqual((len(set(self.sent)), len(self.sent)), (164, 170))
        self.assertCountEqual(self.sent[164:], self.sent[:6])
        self.assertEqual(rank.summary(self.history)['checked'], 164)

    def test_block_on_throttle_and_quota_at_end_of_plan(self):
        from urllib.error import HTTPError
        def limited(route, key, body=None):
            answer = self.send(route, key, body)
            if route == rank.SEARCH:
                raise HTTPError('',429,'',{},None)
            return answer
        self.assertEqual(self.daily(fetch=limited)['status'], 'blocked')
        self.assertEqual(len(self.sent), 1)
        def empty(route, key, body=None):
            if route==rank.CREDITS:
                return account(rank.RESERVE + 4)
            result = self.send(route, key, body)
            if route == rank.SEARCH:
                raise TimeoutError()
            return result
        result=self.daily(NOW+timedelta(days=1), empty)
        self.assertEqual((result['used'],result['left'],result['status']),(4,8,'partial'))
        self.assertNotIn('can_resume',result)

    def test_in_flight_and_abandoned_requests_are_distinct(self):
        def observe(route, key, body=None):
            out = self.send(route, key, body)
            if route == rank.SEARCH:
                progress = rank.summary(self.history)
                self.assertEqual((progress['status'], progress['unconfirmed']), ('running', 0))
                self.assertFalse(progress['issues'])
                raise KeyboardInterrupt()
            return out
        with self.assertRaises(KeyboardInterrupt):
            self.daily(fetch=observe)
        result = rank.summary(self.history)
        self.assertEqual((result['status'], result['unconfirmed']), ('paused', 1))
        self.assertIn('中断',result['issues'][0]['reason'])
        # 初回計画を送り切るまでは、再送を確約しない。
        self.assertIn('予備回は未送信分を優先',result['issues'][0]['action'])

    def test_wait_revalidates_day_payment_and_shared_balance(self):
        for i,reason in enumerate(['date','billing','credits','cap','provider']):
            day=NOW+timedelta(days=i)
            self.path.unlink(missing_ok=True)  # 残枠を使い切る例を独立して試す。
            self.sent.clear()
            def fails(route,key,body=None):
                if self.sent:
                    if route==rank.BILLING and reason=='billing':
                        return {}
                    if route==rank.CREDITS and reason=='credits':
                        return account(8)
                    if route==rank.CREDITS and reason=='cap':
                        return account(3,included_credits=3,used_credits=0)
                data=self.send(route,key,body)
                if route==rank.SEARCH:
                    if reason=='provider':
                        raise ValueError()
                    raise TimeoutError()
                return data
            def wait(delay):
                if reason=='date':
                    self.clock.return_value=day.date()+timedelta(days=1)
            self.clock.return_value=day.date()
            rank.morning(self.history,self.private,rank.ORIGIN,day,fetch=fails,wait=wait)
            result=rank.summary(self.history)
            self.assertEqual(len(self.sent),1)
            self.assertEqual(result['used'],1)
            self.assertNotIn('can_resume',result)

    def test_note_response_and_backfill(self):
        import rank_notes as notes
        from urllib.error import HTTPError, URLError
        with patch.object(rank,'build_opener') as build:
            stream = build.return_value.open.return_value.__enter__.return_value
            stream.status = 200
            stream.headers = {'x-brd-error':'token=private'+KEY}
            stream.read.return_value = b''
            data=self.daily(fetch=lambda uri,*args: rank.request_json(uri,*args) if uri==rank.SEARCH else self.send(uri,*args))
            self.assertEqual(data['reasons'],{notes.WHY['upstream']+'（'+notes.WHY['empty']+'）':6})
            self.assertEqual(data['issues'][0]['detail'], 'HTTP 200・0バイト・エラー通知あり（説明欄）')
            self.assertNotIn('private',self.path.read_text())
            self.assertNotIn(KEY,json.dumps(data))
        self.assertEqual(notes.decode(b'{}',200,{}),{})
        with self.assertRaises(notes.Issue) as cause:
            notes.decode(b'not-json',200,{'x-brd-err-code':'target_40020'})
        current={'day':NOW.date().isoformat(),'used':1}
        notes.add(current,'明石 AI','東京',cause.exception)
        self.assertIn(notes.WHY['non_json'],notes.report({'current':current})['issues'][0]['reason'])
        for body,reason in [(b'not-json','non_json'),(b'[]','upstream'),(b'{"error":"private"}','upstream')]:
            with self.assertRaises(notes.Issue) as caught:
                notes.decode(body,200,{})
            self.assertEqual(caught.exception.cause,reason)
        for e,reason in [(URLError(TimeoutError()),'timeout'),(OSError(),'network'),(KeyError(),'format'),
                         (HTTPError('',429,'',{},None),'throttle'),(HTTPError('',401,'',{},None),'http')]:
            self.assertEqual(notes.describe(e).cause,reason)
        state=json.loads(self.path.read_text())
        cur=state['current']
        del cur['issues']
        notes.restore(cur,state['locations'],{2:{'cause':'empty','source':'log'}})
        notes.restore(cur,state['locations'])
        self.assertEqual(cur['unconfirmed'],6)
        cur['issues'][0]['recheck']='ok'
        cur['issues'][2].update(recheck='empty',evidence={'http':200,'bytes':0})
        notes.archive(state,cur)
        log=notes.report(state)
        self.assertEqual(len(log['recovered']),1)
        self.assertEqual(len(log['issues']),5)
        self.assertIn('復元',log['issues'][0]['detail'])
        self.assertIn('再確認も保留',log['issues'][1]['action'])
        rank.store_json(self.path,state)
        self.assertEqual(len(self.daily(NOW+timedelta(days=1))['past_issues']),6)
        self.assertEqual(self.daily(NOW+timedelta(days=31))['past_issues'],[])

    def test_failure_details_on_non_retryable_response(self):
        def failed(route, secret, body=None):
            if route==rank.SEARCH:raise ValueError(secret)
            return self.send(route,secret,body)
        data=self.daily(fetch=failed)
        self.assertEqual([x['term'] for x in data['issues']],['明石 AI 業務効率化'])
        self.assertEqual(data['status'],'blocked')
        self.assertFalse(self.sent)

    def test_pressure_and_unavailable_result_are_distinct(self):
        from urllib.error import HTTPError
        def fail(route, secret, body=None):
            if route==rank.SEARCH:
                raise HTTPError('https://example.org/',429,'private',{},None)
            return self.send(route,secret,body)
        result = self.daily(fetch=fail)
        self.assertEqual(result['status'],'blocked')
        self.assertEqual(result['issues'][0]['detail'],'HTTP 429')
        self.assertNotIn('private',json.dumps(result))
        self.assertEqual(result['used'],1)

    def test_credit_boundary(self):
        for change in [dict(is_enabled=False),dict(included_credits=5500),dict(used_credits=True),
                       dict(left_credits=-1),dict(included_credits=0),dict(used_credits=2)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                rank.credits(account(**change))
        self.assertEqual(self.daily(fetch=lambda route,*a:no_recharge() if route==rank.BILLING else account(11))['status'],'limit')
        self.assertFalse(self.sent)

    def test_unfinished_request_is_reserved_across_a_crash_and_restart(self):
        def interrupted(route,key,body=None):
            response = self.send(route,key,body)
            if route == rank.SEARCH:
                raise KeyboardInterrupt()
            return response
        with self.assertRaises(KeyboardInterrupt):
            self.daily(fetch=interrupted)
        with patch.object(rank,'datetime',wraps=datetime) as clock:
            clock.now.return_value=NOW.replace(hour=13)
            self.assertTrue(rank.resume_if_due(self.history,self.private,rank.ORIGIN,NOW.replace(hour=13),
                                               fetch=self.send,wait=lambda _:None))
        data = rank.summary(self.history)
        # 応答を受け取れなかった1件目は、課金されたとみなして残りの後に取り直す。
        self.assertEqual(self.sent[164:],[self.sent[0]])
        self.assertEqual((data['checked'],data['unconfirmed'],data['left']),(164,0,4835))

    def test_recovery_slots_resume_frozen_plan_at_most_once(self):
        waits=[]
        def unavailable(route, key, body=None):
            data = self.send(route, key, body)
            if route == rank.SEARCH:
                raise TimeoutError()
            return data
        def recover(now,fetch=unavailable):
            return rank.resume_if_due(self.history,self.private,rank.ORIGIN,now,fetch=fetch,wait=waits.append)
        self.assertFalse(recover(NOW.replace(hour=12,minute=30)))
        self.daily(fetch=unavailable)
        self.assertFalse(recover(NOW.replace(hour=12,minute=29)))
        self.assertFalse(recover(NOW+timedelta(days=1,hours=6)))
        self.assertTrue(recover(NOW.replace(hour=12,minute=30)))
        self.assertFalse(recover(NOW.replace(hour=13)))
        self.assertEqual(len(self.sent),12)
        self.assertTrue(recover(NOW.replace(hour=15,minute=30),self.send))
        self.assertEqual((len(self.sent),len(set(self.sent))),(176,164))
        report=rank.summary(self.history)
        self.assertEqual((report['checked'],report['unconfirmed']), (164,0))
        self.assertIn('日中の再開は2回',report['message'])
        self.assertFalse(recover(NOW.replace(hour=21,minute=30)))

    def test_display_legacy_day_with_its_original_terms_until_next_collection(self):
        self.daily()
        raw=json.loads(self.path.read_text())
        current=raw['current']
        del current['plan']
        current['sent'] = [[q.replace(' AI 自動化',' 業務自動化'),c] for q,c in current['sent']]
        rank.store_json(self.path,raw)
        self.assertIn('明石 業務自動化',rank.summary(self.history)['daily'])
        result=self.daily(NOW+timedelta(days=1))
        self.assertIn('明石 AI 自動化',result['daily'])
        self.assertNotIn('明石 業務自動化',result['daily'])

    def test_all_eight_area_names_have_the_same_ten_topics_and_two_mobile_locations(self):
        areas = {'明石','神戸','姫路','尼崎','西宮','加古川','伊丹','兵庫'}
        self.assertEqual(set(rank.PRIORITY),areas)
        self.assertEqual(len(set(rank.TOPICS)),10)
        self.assertTrue(all('AI' in q for q in rank.schedule()))
        self.assertEqual(set(rank.schedule()[:80]), {f'{area} {topic}' for area in areas for topic in rank.TOPICS})
        self.assertEqual(len(set(rank.schedule())),100)
        self.daily()
        for term, where in self.sent[:160]:
            self.assertIn(term.split(' ')[0],areas)
            self.assertIn(where,rank.LOCATIONS.values())
        self.assertEqual(len(set(self.sent[:160])),160)

    def test_gaps_keep_both_locations_together_without_dislodging_akashi_and_hyogo(self):
        requests = rank.plan(NOW.date(),5000)
        remaining=requests[40:160]
        last={place:{q:{'day':'2026-12-31'} for q,_ in remaining} for place in rank.LOCATIONS}
        missing=remaining[-1]
        del last[missing[1]][missing[0]]
        ordered = rank.prioritize_gaps(requests, last)
        self.assertEqual((ordered[:40],ordered[160:]),(requests[:40],requests[160:]))
        self.assertEqual(ordered[40:42],requests[158:160])
        self.assertEqual(set(ordered),set(requests))

    def test_months_use_the_same_core_on_both_devices(self):
        self.assertEqual(len(set(rank.TOPICS)),len(rank.TOPICS))
        self.assertEqual(len(rank.terms(rank.PRIMARY)),8)
        self.assertEqual(rank.summary(self.history)['daily'],rank.schedule()[:80])
        for start, days in [(2027,28),(2028,29),(2027,30),(2027,31)]:
            left=5000
            month = {28:2,29:2,30:4,31:1}[days]
            for d in range(1,days+1):
                plan = rank.plan(date(start,month,d),left)
                self.assertEqual(len(plan),len(set(plan)))
                self.assertEqual(plan[:16],[(t,c) for t in rank.terms(rank.PRIMARY) for c in ('明石','東京')])
                self.assertEqual(set(plan[:40]), {(t,c) for t in rank.terms(rank.TOPICS) for c in rank.LOCATIONS})
                self.assertTrue(set(rank.PRIORITY) <= {t.split(' ')[0] for t,c in plan})
                self.assertTrue(all(t.split(' ')[0] in rank.PRIORITY for t,c in plan))
                self.assertTrue(all('AI' in t and '議事録' not in t and 'ChatGPT' not in t for t,c in plan))
                self.assertTrue({'兵庫 競合AI','明石 AI 自動化','尼崎 AI 業務改善','西宮 AI 導入支援'} <= {t for t,c in plan})
                self.assertTrue(all(plan[i][0]==plan[i+1][0] for i in range(0,len(plan),2)))
                self.assertEqual({t for t,c in plan[:160]}, {r+' '+t for r in rank.PRIORITY for t in rank.TOPICS})
                self.assertTrue({'明石 '+t for t in rank.TOPICS} <= {t for t,c in plan[:28]})
                left-=len(plan)
            self.assertEqual(left,rank.RESERVE)

    def test_mobile_results_and_restart(self):
        data=self.daily()
        self.assertEqual(data['status'],'ok')
        self.assertEqual(data['checked'],164)
        self.assertEqual(data['left'],4836)
        self.assertEqual(self.daily(),data)
        self.assertEqual(len(self.sent),164)
        first,second=rank.schedule()[:2]
        self.assertEqual(self.sent[:4],[(first,rank.LOCATIONS['明石']), (second,rank.LOCATIONS['明石']),
                                        (first,rank.LOCATIONS['東京']), (second,rank.LOCATIONS['東京'])])
        self.assertTrue(all(r['position']==2 and r['page']=='/services/' for r in data['rows']))
        for hidden in (KEY, ZONE, 'token=private', '#menu', 'global_rank'):
            self.assertNotIn(hidden,self.path.read_text())
        sample=self.daily(NOW+timedelta(days=1))['rows'][0]['samples']
        self.assertEqual([x['day'] for x in sample],['2027-01-01','2027-01-02'])

    def test_new_result_survives_a_missing_sample_list(self):
        rank.store_json(self.path,{'last':{rank.schedule()[0]:dict(day='2026-12-31',samples=None)}})
        report=self.daily(fetch=self.send_from(100))
        self.assertEqual((report['checked'],len(report['rows'][0]['samples'])),(4,1))

    def test_prior_history_is_not_assigned_to_tokyo(self):
        self.path.parent.mkdir(parents=True)
        term=rank.terms(rank.PRIMARY)[0]
        self.path.write_text(json.dumps({'last':{term:{'day':'2026-12-31','links':rank.extract(organic(),term)}},
                                         'current':{'status':'ok','renewal':'2027-01-02'}}))
        data=rank.summary(self.history)
        self.assertEqual(data['status'],'unset')
        self.assertEqual([r['city'] for r in data['rows']],['明石'])
        def local(route,secret,body=None):
            if route==rank.BILLING:return no_recharge()
            if route==rank.CREDITS:
                return account(12)
            if 'Tokyo' in body['url']:
                return organic('other.'+DOMAIN)
            return self.send(route,secret,body)
        results=self.daily(fetch=local)
        self.assertEqual([(r['city'],r['position']) for r in results['rows'][:2]],[('明石',2),('東京',None)])

    def test_unset_and_private_files(self):
        rank.refresh(self.history,self.private,'https://other.test',NOW,fetch=self.send)
        self.assertEqual(rank.summary(self.history)['status'],'unset')
        self.keyfile.unlink()
        (self.private/'serpapi-free-key').write_text('a'*64)
        self.assertEqual(self.daily()['status'],'unset')
        self.assertEqual(self.daily(NOW+timedelta(days=1))['status'],'unset')
        self.keyfile.write_text('wrong')
        self.keyfile.chmod(0o644)
        self.assertEqual(self.daily()['status'],'blocked')
        self.keyfile.chmod(0o600)
        self.assertEqual(self.daily(NOW+timedelta(days=1))['status'],'blocked')
        self.assertFalse(self.sent)
        self.path.write_text('broken')
        self.assertEqual(self.daily()['status'],'blocked')

    def test_shared_pool_and_failed_request(self):
        def shared(route, secret, body=None):
            if route==rank.CREDITS:
                return account(8 if self.sent else 5000)
            return self.send(route,secret,body)
        self.assertEqual(self.daily(fetch=shared)['status'],'limit')
        self.assertEqual(self.daily(NOW+timedelta(days=1))['status'],'limit')
        self.assertEqual(len(self.sent),1)
        self.path.unlink()  # 次は空の台帳で通信失敗を検査する。
        def broken(route, secret, body=None):
            if route==rank.BILLING:return no_recharge()
            if route==rank.CREDITS:
                return account()
            raise TimeoutError('must-never-print-'+secret)
        with patch('builtins.print') as log:
            current=self.daily(NOW+timedelta(days=1),broken)
        self.assertEqual(current['status'],'paused')
        self.assertEqual(self.daily(NOW+timedelta(days=1)),current)
        self.assertNotIn(KEY,str(log.call_args))
        self.assertEqual(self.daily(NOW+timedelta(days=2),lambda *a:account(is_enabled=False))['status'],'blocked')
        self.assertEqual(len(self.sent),1)

    def test_auto_recharge_or_unknown_billing_stops_before_search(self):
        for change in ({'regular':{'enabled':True}},{'dataset':{'enabled':True}},{'regular':{}},{'dataset':{'enabled':0}}):
            with self.assertRaises(ValueError):
                rank.require_no_recharge({**no_recharge(),**change})
        def missing(route, key, body=None):
            if route==rank.CREDITS:
                return account()
            self.assertEqual(route,rank.BILLING)
            return {}
        self.assertEqual(self.daily(fetch=missing)['status'],'blocked')
        self.assertEqual(self.sent,[])

    def test_mobile_redirects_are_not_treated_as_absence(self):
        items=organic('example.jp')['organic']
        items.append({'global_rank':6,'link':'/goto?url=unresolved','link_resolved':False})
        with self.assertRaises(ValueError):
            rank.extract({'organic':items},'AI')
        items[-1].update(link=rank.ORIGIN+'/consult/',link_resolved=True)
        links=rank.extract({'organic':items},'AI')
        self.assertEqual(links[5]['host'],DOMAIN)
        self.assertEqual(rank.position(links),6)

    def test_missing_results_and_changed_queries(self):
        # 元の語の結果が空なら、両地域とも判定を保留する。
        send = self.send_from(100)
        def empty(route,key,body=None):
            result = send(route,key,body)
            return {'organic':[],'spelling':{'original_empty':True}} if route == rank.SEARCH else result
        report = self.daily(fetch=empty)
        self.assertEqual((report['status'],report['checked'],report['unconfirmed']), ('partial',0,4))
        self.assertCountEqual([(item['term'],rank.LOCATIONS[item['city']]) for item in report['issues']], self.sent)
        self.assertEqual(report['health']['days'][0]['held'], 4)
        self.assertEqual(report['rows'], [])
        for row in [{'organic':None},{'organic':[]},{'error':'quota','organic':[]},
                    {**organic(),'general':{'detected_query':'別の語'}},
                    {'organic':[{'link':'https://bad host/page'}]}]:
            with self.assertRaises(ValueError):
                rank.extract(row,'AI')
        self.assertEqual(rank.extract({'organic':[{'link':rank.ORIGIN}]},'AI')[0]['title'],DOMAIN)

    def test_key_is_only_in_header_and_setup_fails_closed(self):
        with patch.object(rank,'build_opener') as build:
            client=build.return_value
            response=client.open.return_value.__enter__.return_value
            response.read.return_value=b'{"ok":true}'
            self.assertTrue(rank.request_json(rank.CREDITS,KEY)['ok'])
            self.assertEqual(client.open.call_args.args[0].get_method(),'GET')
            response.read.return_value=b'{"error":"hidden"}'
            with self.assertRaises(ValueError):
                rank.request_json(rank.SEARCH,KEY,rank.payload('a','東京',ZONE))
            req=client.open.call_args.args[0]
            self.assertEqual(req.get_method(),'POST')
            self.assertEqual(req.get_header('Authorization'),'Bearer '+KEY)
            self.assertNotIn(KEY,req.full_url+req.data.decode())
            with self.assertRaises(ValueError):
                rank.RejectRedirect().redirect_request()
        self.keyfile.unlink()
        with patch('sys.stdin.isatty',return_value=False), self.assertRaises(ValueError):
            rank.setup(self.private)
        with patch('sys.stdin.isatty',return_value=True),patch('builtins.input',return_value=ZONE),patch.object(rank,'getpass',side_effect=['short',KEY,KEY]):
            with self.assertRaises(ValueError):
                rank.setup(self.private)
            with self.assertRaises(ValueError):
                rank.setup(self.private,fetch=lambda route,key: no_recharge() if route==rank.BILLING else account(10))
            self.assertFalse(self.keyfile.exists())
            rank.setup(self.private,fetch=lambda route,key: no_recharge() if route==rank.BILLING else account())
            self.assertEqual(self.keyfile.stat().st_mode&0o777,0o600)
        result=subprocess.run([sys.executable,'-I',str(Path(rank.__file__).resolve()),'--enable-free'],
                              cwd=self.private,stdin=subprocess.DEVNULL,text=True,capture_output=True)
        self.assertIn('接続を中止しました',result.stderr)
        self.assertNotIn('Traceback',result.stderr)
