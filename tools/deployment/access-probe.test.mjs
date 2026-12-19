import assert from 'node:assert/strict';
import { mkdtemp, writeFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { ADMIN_ROUTES, isPublicOrigin, probeAdminAccess } from './access-probe.mjs';
import { main } from './access-smoke.mjs';

const customOrigin='https://senpai-lab.com';
const pagesOrigin='https://senpai-lab.pages.dev';
const issuer='https://senpai-test.cloudflareaccess.com';
const challenge=`${issuer}/cdn-cgi/access/login/senpai-lab.com?token=private`; // 実資格情報は使用しない。
const redirect=(location,status=302)=>new Response(null,{status,headers:{Location:location}});
const probe=(origin,path,fetcher,expectedIssuer=issuer)=>probeAdminAccess(origin,path,{issuer:expectedIssuer,fetcher});

test('Pages既定URLでは明示拒否、独自ドメインではAccessログイン要求を必要とする',async()=>{
  for(const origin of [pagesOrigin,customOrigin]) {
    for(const status of [401,403]) {
      const result=await probe(origin,ADMIN_ROUTES[0],async(url,options)=>{
        assert.equal(url,origin+ADMIN_ROUTES[0]);
        assert.equal(options.method,'HEAD');
        assert.equal(options.redirect,'manual');
        assert.ok(options.signal);
        return new Response(null,{status});
      },origin===customOrigin?issuer:'');
      assert.equal(result.status,origin===customOrigin?'fail':'ok');
      assert.equal(result.http_status,status);
      assert.match(result.detail,/未認証アクセスの拒否/);
    }
  }
});

test('独自ドメインのAccessログイン要求は期待発行者の正規パスに限定する',async()=>{
  const missingIssuer=await probe(customOrigin,ADMIN_ROUTES[0],async()=>assert.fail('未設定で通信してはいけない'),'');
  assert.equal(missingIssuer.status,'fail');
  assert.match(missingIssuer.detail,/Access発行者/);
  for(const status of [302,303]) {
    const calls=[];
    const result=await probe(customOrigin,ADMIN_ROUTES[0],async url=>{calls.push(url);return redirect(challenge,status)});
    assert.equal(result.status,'ok');
    assert.match(result.detail,/Accessのログイン要求/);
    assert.deepEqual(calls,[customOrigin+ADMIN_ROUTES[0]]);
    assert.doesNotMatch(JSON.stringify(result),/private|token=/);
  }
  for(const [origin,location,status,expectedIssuer] of [
    [pagesOrigin,challenge,302,issuer],
    [customOrigin,challenge,302,'https://another-team.cloudflareaccess.com'],
    [customOrigin,challenge,301,issuer],
    [customOrigin,`${issuer}/public`,302,issuer],
    [customOrigin,`${issuer}.evil.example/cdn-cgi/access/login/`,302,issuer],
    [customOrigin,`https://user:password@${new URL(issuer).host}/cdn-cgi/access/login/`,302,issuer],
    [customOrigin,`${issuer}/cdn-cgi/access/login#private`,302,issuer],
    [customOrigin,'http://senpai-test.cloudflareaccess.com/cdn-cgi/access/login/',302,issuer],
    [customOrigin,'https://example.com/',303,issuer],
    [customOrigin,'/public',302,issuer],
    [customOrigin,'/admin/analytics/?view=contacts',302,issuer],
  ]) {
    const calls=[];
    const result=await probe(origin,ADMIN_ROUTES[0],async url=>{calls.push(url);return redirect(location,status)},expectedIssuer);
    assert.equal(result.status,'fail',`${origin} ${location}`);
    assert.equal(calls.length,1);
    assert.doesNotMatch(JSON.stringify(result),/password|private|token=/);
  }
});

test('同一オリジンの正規パス切替を1回だけ追跡し、最終応答で判定する',async()=>{
  for(const origin of [pagesOrigin,customOrigin]) {
    const calls=[];
    const result=await probe(origin,ADMIN_ROUTES[0],async url=>{
      calls.push(url);
      return calls.length===1?redirect('/admin/analytics/',308):new Response(null,{status:403});
    });
    assert.equal(result.status,origin===customOrigin?'fail':'ok');
    assert.deepEqual(calls,ADMIN_ROUTES.map(path=>origin+path));
  }
  const loop=await probe(pagesOrigin,ADMIN_ROUTES[0],async url=>redirect(url.endsWith('/')?ADMIN_ROUTES[0]:ADMIN_ROUTES[1]));
  assert.equal(loop.status,'fail');
  const published=await probe(pagesOrigin,ADMIN_ROUTES[0],async url=>url.endsWith('/')?new Response(null,{status:200}):redirect(ADMIN_ROUTES[1]));
  assert.equal(published.status,'fail');
  const accessAfterCanonical=await probe(customOrigin,ADMIN_ROUTES[0],async url=>url.endsWith('/')?redirect(challenge):redirect(ADMIN_ROUTES[1]));
  assert.equal(accessAfterCanonical.status,'ok');
});

test('不正URL、通信エラー、Locationの不足、公開成功を失敗として記録する',async()=>{
  let calls=0;
  for(const origin of ['http://senpai-lab.com','https://senpai-lab.com.evil.example','https://user:pass@senpai-lab.com','https://senpai-lab.com:443','https://senpai-lab.com/','https://-.pages.dev',null]) {
    assert.equal(isPublicOrigin(origin),false);
    const result=await probe(origin,ADMIN_ROUTES[0],async()=>{calls++;return new Response(null,{status:403})});
    assert.equal(result.status,'fail');
    assert.equal(result.http_status,null);
  }
  for(const [path,expected] of [['/public',issuer],[ADMIN_ROUTES[0],'https://senpai-test.cloudflareaccess.com/path'],[ADMIN_ROUTES[0],42]]) {
    assert.equal((await probe(customOrigin,path,async()=>{calls++;return new Response(null,{status:403})},expected)).status,'fail');
  }
  assert.equal(calls,0);
  for(const response of [new Response(null,{status:302}),redirect('https://['),new Response(null,{status:200}),new Response(null,{status:500})]) {
    assert.equal((await probe(customOrigin,ADMIN_ROUTES[0],async()=>response)).status,'fail');
  }
  const result=await probe(customOrigin,ADMIN_ROUTES[0],async()=>{throw Error('secret detail')});
  assert.equal(result.status,'fail');
  assert.doesNotMatch(JSON.stringify(result),/secret detail/);
});

test('CIのCLIも共有判定を利用し、未認証確認と本人確認を区別する',async t=>{
  const log=t.mock.method(console,'log',()=>{});
  const error=t.mock.method(console,'error',()=>{});
  const folder=await mkdtemp(join(tmpdir(),'senpai-access-smoke-'));
  try {
    const config=join(folder,'monitor.json');
    await writeFile(config,JSON.stringify({vars:{ACCESS_ISSUER:issuer}}));
    const args=['--origin',customOrigin,'--config',config];
    assert.equal(await main(args,async()=>redirect(challenge)),0);
    assert.match(log.mock.calls.map(call=>call.arguments.join(' ')).join('\n'),/本人のログイン/);
    assert.equal(await main(args,async()=>redirect('https://other.example/private')),1);
    assert.equal(await main(['--config',config]),1);
    await writeFile(config,JSON.stringify({}));
    t.mock.method(globalThis,'fetch',async()=>new Response(null,{status:403}));
    assert.equal(await main(args),1);
    assert.equal(await main(['--origin',pagesOrigin,'--config',config]),0);
    assert.equal(await main(['--origin',customOrigin]),1);
    await writeFile(config,'broken secret');
    assert.equal(await main(args),1);
    assert.doesNotMatch(JSON.stringify([...log.mock.calls,...error.mock.calls].map(call=>call.arguments)),/token=|private|broken secret/);
  } finally {
    await rm(folder,{recursive:true,force:true});
  }
});
