import test from 'node:test';
import assert from 'node:assert/strict';
import { runHealth } from './health-worker.mjs';

function fixture() {
  const writes=[];
  return {writes,env:{PUBLIC_ORIGIN:'https://senpai-lab.com',RELEASE_SHA:'a'.repeat(40),ANALYTICS_HISTORY_DB:{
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
