import test from 'node:test';
import assert from 'node:assert/strict';
import { runHealth } from './health-worker.mjs';

function fixture() {
  const writes=[];
  return {writes,env:{PUBLIC_ORIGIN:'https://senpai-lab.pages.dev',RELEASE_SHA:'a'.repeat(40),ANALYTICS_HISTORY_DB:{
    prepare(sql){return {bind(...params){return {sql,params}}}},
    async batch(rows){writes.push(rows);return rows.map(()=>({success:true}))},
  }}};
}

test('CloudflareのCron監視は8件を点検し、同じ実行IDで結果を非公開D1に保存する',async()=>{
  const {env,writes}=fixture();
  const calls=[];
  const source=async(url,options)=>{calls.push({url,options});return new Response(null,{status:url.includes('/admin/')?403:200})};
  const scheduledTime=Date.parse('2026-12-19T04:30:00Z');
  assert.equal((await runHealth({scheduledTime},env,source)).status,'success');
  assert.equal(calls.length,8);
  assert.ok(calls.every(call=>call.options.method==='HEAD'&&call.options.redirect==='manual'));
  assert.equal(writes[0].length,2);
  assert.equal(writes[0][0].params[0],`cf-${scheduledTime}`);
  assert.equal(JSON.parse(writes[0][1].params[1]).checks.length,8);
  await runHealth({scheduledTime},env,source);
  assert.equal(writes[1][0].params[0],writes[0][0].params[0]);
});

test('公開ページの異常・管理者ページの露出・通信障害を失敗として記録する',async()=>{
  const {env,writes}=fixture();
  const result=await runHealth({scheduledTime:0},env,async url=>{
    if(url.endsWith('/contact/'))throw Error('private error');
    if(url.endsWith('/robots.txt'))return new Response(null,{status:500});
    if(url.endsWith('/services/'))return new Response(null,{status:200,headers:{'X-Robots-Tag':'noindex'}});
    return new Response(null,{status:200});
  });
  assert.equal(result.status,'failure');
  assert.equal(result.checks.filter(check=>check.status==='fail').length,5);
  assert.doesNotMatch(writes[0][1].params[1],/private error/);
  await assert.rejects(runHealth({scheduledTime:0},{...env,PUBLIC_ORIGIN:'https://invalid.example'},fetch));
});

test('共有Access点検の発行者をCron監視でも確認する',async()=>{
  const {env,writes}=fixture();
  env.PUBLIC_ORIGIN='https://senpai-lab.com';
  const issuer='https://senpai-test.cloudflareaccess.com';
  const source=async url=>url.includes('/admin/')?new Response(null,{status:302,headers:{Location:`${issuer}/cdn-cgi/access/login/senpai-lab.com?private=synthetic`}}):new Response(null,{status:200});
  const safe=await runHealth({scheduledTime:0},{...env,ACCESS_ISSUER:issuer},source);
  assert.equal(safe.status,'success');
  assert.match(safe.checks.at(-1).detail,/Accessのログイン要求/);
  const unsafe=await runHealth({scheduledTime:1},{...env,ACCESS_ISSUER:'https://other.cloudflareaccess.com'},source);
  assert.equal(unsafe.status,'failure');
  const denied=await runHealth({scheduledTime:2},{...env,ACCESS_ISSUER:issuer},async url=>new Response(null,{status:url.includes('/admin/')?403:200}));
  assert.equal(denied.status,'failure');
  assert.match(denied.checks.at(-1).detail,/Accessログイン要求の確認待ち/);
  assert.doesNotMatch(writes[0][1].params[1],/synthetic|private=/);
});
