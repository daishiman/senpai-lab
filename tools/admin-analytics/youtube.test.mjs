import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { mockEnv, request, fetchKeys, snapshotV2 } from './fixture.mjs';
import { createD1Wrapper } from './contact-fixture.mjs';
import { onRequest } from '../../functions/admin/analytics.js';
import { studioScript } from './youtube-studio.mjs';
import { recordingData } from './youtube-store.mjs';

const migration = readFileSync(new URL('../../migrations/analytics/0005_youtube_plans.sql',import.meta.url),'utf8');
const example = { id:'T01',jobs:['総務・庶務','労務・勤怠'],title:'確認の手間',industry:['倉庫','製造'],done:false,script:'問い' };
const measure = { count:10, before:60, after:20, extra:5, workdays:1 };

test('Q06を1本収録し再読込・取り消しをしても、他の台本の状態と履歴は維持する', async t => {
  const sql = new DatabaseSync(':memory:');
  t.after(()=>sql.close());
  sql.exec(migration);
  const db = createD1Wrapper(sql);
  const rows = Array.from({length:225},(_,i)=>({...example,id:'T'+i,done:i<63}));
  rows[63].id='Q06';
  const seed=await recordingData(db,{operation:'import',rows});
  const saved={operation:'save',id:'Q06',previous:'',done:true,recordedOn:'2026-12-28',measurement:measure};
  const done=({rows,history})=>rows.filter(t=>history.find(e=>e.id===t.id)?.done??t.done).map(t=>t.id);
  assert.equal(done(seed).length,63);
  const after=await recordingData(db,saved);
  assert.deepEqual(done(after),['Q06',...done(seed)]);
  assert.deepEqual(after.history.map(e=>e.id),['Q06']);
  assert.equal(await recordingData(db,saved),409);
  assert.deepEqual(await recordingData(db),after);
  const undo=await recordingData(db,{...saved,previous:after.history[0].previous,done:false,recordedOn:null});
  assert.deepEqual(done(undo),done(seed));
  assert.deepEqual(undo.history.map(e=>[e.id,e.done,e.recordedOn]),[['Q06',false,null],['Q06',true,'2026-12-28']]);
  assert.deepEqual(undo.history[0].measurement,measure);
});

test('収録の取り消し・実測・再登録で履歴を残し、古い画面からの上書きを防ぐ', async t => {
  const sql = new DatabaseSync(':memory:');
  t.after(()=>sql.close());
  sql.exec(migration);
  const db = createD1Wrapper(sql);
  const load = data=>recordingData(db,data);
  const add = rows=>load({operation:'import',rows});
  const save = { operation:'save',id:example.id,previous:'',done:true,recordedOn:'2026-12-01',measurement:measure };
  for (const rows of [null,[],[example,example],[{}],[{...example,id:'<div>'}],[{...example,volume:12}],[{...example,jobs:'営業'}]]) {
    assert.equal(await add(rows),400);
  }
  for (const patch of [{operation:'clear'},{id:'../a'},{done:0},{previous:'old'},{measurement:{}},
      {recordedOn:'2026-02-29'},{recordedOn:42},{done:false,recordedOn:'2026-12-01'},
      {measurement:{...measure,workdays:0}},{measurement:{...measure,count:-1}}]) {
    assert.equal(await load({...save,...patch}),400);
  }
  assert.equal(await load(save),409);
  const seed=await add([example,{...example,id:'D02',done:true}]);
  assert.equal(seed.rows[0].done,true);
  const result=await load(save);
  assert.deepEqual(result.history[0].measurement,measure);
  assert.equal(result.history[0].recordedOn,'2026-12-01');
  assert.equal(await load(save),409);
  const revised=await add([{...example,title:'引継ぎ'}]);
  assert.equal(revised.rows[1].title,'引継ぎ');
  assert.deepEqual(revised.history,result.history);
  const undo=await load({...save,previous:result.history[0].previous,done:false,recordedOn:null,measurement:null});
  assert.deepEqual(undo.history.map(e=>e.done),[false,true]);
  assert.deepEqual(await load(),undo);
  sql.exec('DELETE FROM youtube_plan_events');
  const restore = history => load({operation:'import',rows:undo.rows,history});
  assert.equal(await restore([{}]),400);
  const last=undo.history[0];
  for (const history of [[last,last],[{...last,id:'MISSING'}],[{...last,at:'invalid'}]]) {
    assert.equal(await restore(history),400);
    assert.deepEqual((await load()).history,[]);
  }
  assert.deepEqual(await restore(undo.history),undo);
  assert.deepEqual(await restore(undo.history),undo);
  const legacy=await load({...save,id:'D02',recordedOn:undefined});
  assert.equal(legacy.history[0].recordedOn,null);
});

test('収録画面は管理者のみ。台本の取得・更新は同一サイトから行う', async t => {
  const sql=new DatabaseSync(':memory:');
  t.after(()=>sql.close());
  sql.exec(migration);
  const original=globalThis.fetch;
  globalThis.fetch=fetchKeys;
  t.after(()=>{globalThis.fetch=original});
  const origin=snapshotV2.origin;
  const url=origin+'/admin/analytics/?view=youtube';
  const env={...mockEnv,ANALYTICS_HISTORY_DB:createD1Wrapper(sql)};
  const valid=await request({}, {},url);
  const call=(req,bindings=env)=>onRequest({request:req,env:bindings});
  const post=(body,headers={})=>call(new Request(url,{method:'POST',
    headers:{...Object.fromEntries(valid.headers),Origin:origin,'Content-Type':'application/json',...headers},body}));
  assert.equal((await call(new Request(url))).status,403);
  const home=await call(await request({}, {},origin+'/admin/analytics/?view=overview'));
  assert.match(await home.text(),/href="\/admin\/analytics\/\?view=youtube">YouTube収録管理/);
  const html=await call(valid);
  assert.equal(html.status,200);
  assert.ok(html.headers.get('content-security-policy').includes(createHash('sha256').update(studioScript).digest('base64')));
  const page=await html.text();
  assert.ok(page.includes(studioScript));
  for (const label of ['業種から探す','職種から探す','収録済み','実測を保存'])assert.ok(page.includes(label));
  assert.equal((await call(new Request(valid,{method:'HEAD'}))).status,200);
  assert.equal((await post('{}',{Origin:'https://invalid.example'})).status,403);
  assert.equal((await post('{}',{'Content-Type':'text/plain'})).status,415);
  assert.equal((await post('{}',{'Content-Length':'3000001'})).status,413);
  assert.equal((await post('{')).status,400);
  assert.equal((await post('null')).status,400);
  assert.equal((await post('{}')).status,400);
  assert.equal((await post(JSON.stringify({operation:'import',rows:[example]}))).status,200);
  const getData=()=>new Request(url+'&format=json',{headers:valid.headers});
  const result=await call(getData());
  assert.equal((await result.json()).rows[0].title,example.title);
  assert.equal((await call(getData(),mockEnv)).status,503);
});

test('企画ごとの課題と接続例を保持し、追加項目のない元データも再読込できる', async t => {
  const sql = new DatabaseSync(':memory:');
  t.after(()=>sql.close());
  sql.exec(migration);
  const db = createD1Wrapper(sql);
  const add = item=>recordingData(db,{operation:'import',rows:[item]});
  const workflow = {
    problem:'変更が届かない', connections:['受付票','担当表'], steps:['AIが差分を整理','担当が更新']
  };
  for (const patch of [{problem:''},{steps:[]},{connections:[2,'受付表']},{proposal:'false'}]) {
    assert.equal(await add({...example,workflow:{...workflow,...patch}}),400);
  }
  const full={...example,workflow};
  assert.deepEqual((await add(full)).rows,[full]);
  assert.deepEqual((await add(example)).rows,[full]);
  const proposal={...example,workflow:{...workflow,proposal:true}};
  assert.deepEqual((await add(proposal)).rows,[proposal]);
  const agent=['伝票を番号で照合','受付','AIで照合','担当に通知','責任者が承認','回答を記録','相違は確認待ち'];
  for (const invalid of ['入力',agent.slice(1),[...agent,'追加'],[...agent.slice(1),42]]) {
    assert.equal(await add({...example,workflow:{...workflow,agent:invalid}}),400);
  }
  const guided={...example,workflow:{...workflow,agent}};
  assert.deepEqual((await add(guided)).rows,[guided]);
  assert.deepEqual((await add(full)).rows,[guided]);
  assert.deepEqual((await add(example)).rows,[guided]);
  assert.deepEqual((await add({...example,workflow:null})).rows,[guided]);
  assert.deepEqual((await add({...example,workflow:{...workflow,agent:null}})).rows,[guided]);
  const update={...example,workflow:{...workflow,problem:'連絡が重なる'}};
  assert.deepEqual((await add(update)).rows,[update]);
  const other={...example,title:'別のテーマ'};
  assert.deepEqual((await add(other)).rows,[other]);
});
