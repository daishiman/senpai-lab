import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { loadOperationHistory, renderOperationHistory } from './operation-history.mjs';

const run = {run_id:'1',attempt:1,kind:'deployment',commit_sha:'a'.repeat(40),status:'success',stage:'complete',run_url:'https://github.com/daishiman/senpai-lab/actions/runs/1',checked_at:'2026-12-18T00:00:00Z'};
const health={date:'2026-12-19T00:00:00Z',origin:'https://senpai-lab.com',checks:[{label:'/',http_status:200,status:'ok',elapsed_ms:80},{label:'/contact/',http_status:500,status:'fail',elapsed_ms:10,detail:'想定外のHTTP応答'}]};

function sqliteEnvironment() {
  const sqlite = new DatabaseSync(':memory:');
  for (const name of ['0001_analytics_history.sql','0002_operation_runs.sql','0003_monitor_history_indexes.sql']) {
    sqlite.exec(readFileSync(new URL(`../../migrations/analytics/${name}`,import.meta.url),'utf8'));
  }
  return {sqlite,env:{ANALYTICS_HISTORY_DB:{prepare(query){
    const statement=sqlite.prepare(query);
    return {bind(...params){return {all:async()=>({results:statement.all(...params)})}},first:async()=>statement.get()??null};
  }}}};
}

test('直近30件の定期監視が埋まっても配信履歴を独立して取得する', async () => {
  const {sqlite,env}=sqliteEnvironment();
  try {
    const insert=sqlite.prepare('INSERT INTO operation_runs(run_id,attempt,kind,commit_sha,status,stage,run_url,checked_at) VALUES(?,?,?,?,?,?,?,?)');
    insert.run(...Object.values(run));
    for (let index=0;index<48;index++) {
      const checkedAt=new Date(Date.parse(health.date)+index*1800000).toISOString();
      insert.run(`cf-${index}`,1,'health','b'.repeat(40),'success','public-check','',checkedAt);
    }
    sqlite.prepare('INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at) VALUES(?,?,?,?)').run('cloudflare_health','cf-1',JSON.stringify(health),health.date);
    const value=await loadOperationHistory(env);
    assert.equal(value.status,'ready');
    assert.equal(value.deployment.runs.length,1);
    assert.equal(value.monitor.runs.length,30);
    assert.equal(value.monitor.runs[0].run_id,'cf-47');
    const html=renderOperationHistory(value);
    for (const expected of ['成功','GitHub Actionsログ','Cloudflare監視','Cloudflareの直近の定期点検','正常','失敗','想定外のHTTP応答','定期監視の実行履歴','配信の実行履歴','監視実行の版','管理者本人のログイン']) assert.match(html,new RegExp(expected));
    assert.doesNotMatch(html,/の表<\/caption>/);
  } finally {
    sqlite.close();
  }
});

function mockEnvironment({ deployment=[run],monitor=[],payload=null, failDeployment=false, failMonitor=false, failHealth=false }={}) {
  return {ANALYTICS_HISTORY_DB:{prepare(query){
    return {bind(kind){return {all:async()=>{
      if ((kind==='deployment'&&failDeployment)||(kind==='health'&&failMonitor)) throw Error('private');
      return {results:kind==='deployment'?deployment:monitor};
    }}},first:async()=>{
      if (query.includes('pages_health')) return null;
      assert.match(query,/cloudflare_health/);
      if(failHealth) throw Error('private');
      return payload===null?null:{payload_json:payload};
    }};
  }}};
}

test('未接続、全件取得不能、初回の点検待ちを区別する', async () => {
  assert.match(renderOperationHistory(await loadOperationHistory({})),/接続を待って/);
  assert.match(renderOperationHistory(await loadOperationHistory({ANALYTICS_HISTORY_DB:{prepare(){throw Error('private')}}})),/読み込めません/);
  const value=await loadOperationHistory(mockEnvironment({deployment:[]}));
  assert.equal(value.health.status,'pending');
  assert.match(renderOperationHistory(value),/初回定期点検を待って/);
  assert.match(renderOperationHistory(value),/取得済みのデータがありません/);
  assert.doesNotMatch(renderOperationHistory(value),/private/);
});

test('本番配信完了の75分経過後に初回監視記録がなければ警告する', async () => {
  const completedBefore=(minutes,overrides={})=>({...run,checked_at:new Date(Date.now()-minutes*60000).toISOString(),...overrides});
  for (const deployment of [[completedBefore(74)],[completedBefore(76,{status:'failure'})],[completedBefore(76,{stage:'monitor'})],[{...run,checked_at:'invalid'}],[]]) {
    const waiting=await loadOperationHistory(mockEnvironment({deployment}));
    assert.match(renderOperationHistory(waiting),/初回定期点検を待って/);
    assert.doesNotMatch(renderOperationHistory(waiting),/初回定期点検の記録がありません/);
  }
  const overdue=await loadOperationHistory(mockEnvironment({deployment:[completedBefore(74),completedBefore(75)]}));
  const html=renderOperationHistory(overdue);
  assert.match(html,/75分以上、Cloudflareの初回定期点検の記録がありません/);
  assert.doesNotMatch(html,/初回定期点検を待って/);
});

test('定期点検の取得不能・壊れた記録でも配信履歴を残す', async () => {
  for(const payload of ['invalid JSON','null',JSON.stringify({...health,date:'invalid'}),JSON.stringify({...health,origin:1}),JSON.stringify({...health,checks:{}}),JSON.stringify({...health,checks:[null]}),JSON.stringify({...health,checks:[{label:1,status:'unknown'}]}),JSON.stringify({...health,checks:[{label:'/',status:'unknown'}]})]) {
    const value=await loadOperationHistory(mockEnvironment({payload}));
    const html=renderOperationHistory(value);
    assert.equal(value.health.status,'unavailable');
    assert.match(html,/定期点検の詳細を読み込めません/);
    assert.match(html,/GitHub Actionsログ/);
  }
  const value=await loadOperationHistory(mockEnvironment({failHealth:true,failMonitor:true}));
  assert.equal(value.deployment.status,'ready');
  assert.match(renderOperationHistory(value),/実行記録を読み込めません/);
  assert.match(renderOperationHistory(value),/GitHub Actionsログ/);
});

test('配信履歴のみ取得不能でも正常な定期監視を確認できる', async () => {
  const monitor=[{...run,run_id:'manual',kind:'health',status:'unknown',stage:'unknown',commit_sha:null}];
  const value=await loadOperationHistory(mockEnvironment({failDeployment:true,monitor,payload:JSON.stringify({...health,date:new Date().toISOString()})}));
  assert.equal(value.status,'ready');
  const html=renderOperationHistory(value);
  assert.match(html,/実行記録を読み込めません/);
  assert.match(html,/定期監視/);
  assert.match(html,/不明/);
  assert.doesNotMatch(html,/75分以上新しい記録がありません/);
  const stale=await loadOperationHistory(mockEnvironment({payload:JSON.stringify({...health,date:'2020-01-01T00:00:00Z'})}));
  assert.match(renderOperationHistory(stale),/75分以上新しい記録がありません/);
  const unsafe=await loadOperationHistory(mockEnvironment({deployment:[{...run,run_url:'javascript:alert(1)'}]}));
  assert.doesNotMatch(renderOperationHistory(unsafe),/javascript:/);
});

test('直近の公開ページ巡回範囲を表示し、旧記録・未確認の巡回も読める',async()=>{
  for (const [coverage,expected] of [
    [undefined,/旧版の記録/],
    [{status:'unavailable'},/巡回対象は未確認/],
    [{status:'ready',sitemap_pages:28,checked_pages:15,batch:2,batch_count:3},/公開ページ 28件のうち今回 15件を点検（巡回 2\/3回）/],
    [{status:'ready',sitemap_pages:3,checked_pages:3,batch:0,batch_count:0},/公開ページ 3件のうち今回 3件を点検/],
    [{status:'ready',sitemap_pages:3,checked_pages:4,batch:1,batch_count:1},/巡回対象は未確認/],
    [{status:'ready',sitemap_pages:'<script>',checked_pages:3,batch:1,batch_count:1},/巡回対象は未確認/],
  ]) {
    const html=renderOperationHistory(await loadOperationHistory(mockEnvironment({payload:JSON.stringify({...health,coverage})})));
    assert.match(html,expected);
    assert.match(html,/想定外のHTTP応答/);
    assert.doesNotMatch(html,/<script>/);
    if(coverage?.batch_count===3)assert.match(html,/今回の点検対象外のページは、この記録では未確認/);
    if(coverage?.batch_count===0)assert.doesNotMatch(html,/今回の点検対象外/);
  }
});
