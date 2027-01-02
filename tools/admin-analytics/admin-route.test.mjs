import test from 'node:test';
import assert from 'node:assert/strict';
import { onRequest } from '../../functions/admin/analytics.js';
import { fetchKeys, mockEnv, token } from './fixture.mjs';
import { createContactFixtureDb } from './contact-fixture.mjs';

function locationId(response) { return new URL(response.headers.get('Location'),'https://senpai-lab.com').searchParams.get('id'); }

test('認証済みの受信登録・状態変更・案件と有効判定が管理画面のPOST入口で動作する', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = fetchKeys;
  const fixture=createContactFixtureDb();
  const env={...mockEnv,...fixture.env};
  try {
    const makeRequest=async (values,origin='https://senpai-lab.com',authorized=true)=>new Request('https://senpai-lab.com/admin/analytics/?view=contacts',{method:'POST',headers:{Origin:origin,'Content-Type':'application/x-www-form-urlencoded',...(authorized?{'Cf-Access-Jwt-Assertion':await token()}: {})},body:new URLSearchParams(values)});
    const form={operation:'manual_contact',nonce:'11111111-2222-3333-4444-555555555555',received_at:'2026-12-19T09:00',channel:'電話',name:'合成氏名',email:'local@example.invalid',subject:'検査用',body:'相談内容'};
    assert.equal((await onRequest({request:await makeRequest(form,'https://other.invalid'),env})).status,403);
    assert.equal((await onRequest({request:await makeRequest(form,'https://senpai-lab.com',false),env})).status,403);
    let response=await onRequest({request:await makeRequest(form),env}); assert.equal(response.status,303);
    const id=locationId(response);assert.ok(id);
    response=await onRequest({request:await makeRequest(form),env}); assert.equal(locationId(response),id);
    response=await onRequest({request:await makeRequest({id,status:'in_progress'}),env});assert.equal(response.status,303);assert.equal(locationId(response),id);
    response=await onRequest({request:await makeRequest({operation:'case_create',contact_id:id,channel:'phone',service_class:'workflows'}),env});assert.equal(response.status,303);
    const caseId=fixture.db.prepare('SELECT case_id FROM case_links WHERE contact_id=?').bind(id).first().case_id;
    response=await onRequest({request:await makeRequest({operation:'case_classify',contact_id:id,case_id:caseId,condition_region:'fit',condition_service:'fit',condition_next:'fit',version_label:'検査用定義',effective_from:'2026-12-01'}),env});assert.equal(response.status,303);
    assert.equal(fixture.db.prepare('SELECT verdict FROM consultation_cases WHERE id=?').bind(caseId).first().verdict,'valid');
    const rendered=await onRequest({request:new Request(`https://senpai-lab.com/admin/analytics/?view=contacts&id=${id}`,{headers:{'Cf-Access-Jwt-Assertion':await token()}}),env});
    assert.equal(rendered.status,200);const html=await rendered.text();assert.match(html,/この連絡の相談案件/);assert.match(html,/相談内容/);
  } finally {globalThis.fetch=original;fixture.sqliteDb.close();}
});

test('分析KVの形式が不正でも受信・連絡者画面を閲覧でき、分析は失敗を明示する', async t => {
  t.mock.method(globalThis,'fetch',fetchKeys);
  const fixture=createContactFixtureDb();
  try {
    const invalidSnapshots=[{version:4,origin:'https://senpai-lab.com',scopes:{},configured:[]},{version:1,origin:'https://other.invalid',scopes:{},configured:[]},false];
    const headers={'Cf-Access-Jwt-Assertion':await token()};
    for (const value of invalidSnapshots) {
      const env={...mockEnv,...fixture.env,ADMIN_ANALYTICS:{get:async()=>value}};
      for (const [view,expected] of [['contacts','登録済みの受信記録'],['people','件の連絡者']]) {
        const url=`https://senpai-lab.com/admin/analytics/?view=${view}`;
        const result=await onRequest({request:new Request(url,{headers}),env});
        assert.equal(result.status,200);
        const html=await result.text();
        assert.ok(html.includes(expected));
        assert.doesNotMatch(html,/最終同期 同期待ち/);
        assert.equal((await onRequest({request:new Request(url),env})).status,403);
      }
      const analytical=await onRequest({request:new Request('https://senpai-lab.com/admin/analytics/',{headers}),env});
      assert.equal(analytical.status,503);
      assert.match(await analytical.text(),/分析データの形式が不正/);
    }
  } finally {fixture.sqliteDb.close();}
});

test('次の施策は現在の受信状態と古い判定保留案件の詳細へ案内する', async t => {
  t.mock.method(globalThis,'fetch',fetchKeys);
  const fixture=createContactFixtureDb();
  const env={...mockEnv,...fixture.env};
  const headers={'Cf-Access-Jwt-Assertion':await token()};
  const get=async query=>onRequest({request:new Request(`https://senpai-lab.com/admin/analytics/?${query}`,{headers}),env});
  try {
    fixture.db.prepare("UPDATE contacts SET status='resolved'").run();
    fixture.db.prepare("UPDATE contacts SET status='in_progress' WHERE id='c-002'").run();
    const actions=await (await get('view=actions')).text();
    assert.match(actions,/新規連絡 0件・対応中 1件/);
    assert.match(actions,/2026-12-12〜2026-12-18（日本時間）[\s\S]*→ 受信 2件/);
    assert.match(actions,/status=in_progress">対応中の受信内容を確認する/);
    assert.doesNotMatch(actions,/status=new">新規の受信内容を確認する/);
    const filtered=await (await get('view=contacts&status=in_progress')).text();
    assert.match(filtered,/料金について/);
    fixture.db.prepare("UPDATE contacts SET status='new' WHERE id='c-003'").run();
    assert.match(await (await get('view=actions')).text(),/status=new">新規の受信内容を確認する/);
    const post=await onRequest({request:new Request('https://senpai-lab.com/admin/analytics/?view=contacts',{
      method:'POST',headers:{...headers,Origin:'https://senpai-lab.com','Content-Type':'application/x-www-form-urlencoded'},
      body:new URLSearchParams({operation:'case_create',contact_id:'c-001',channel:'google_form',service_class:'workflows'}),
    }),env});
    assert.equal(post.status,303);
    const pending=await (await get('view=actions')).text();
    assert.match(pending,/判定保留案件を確認する（1件）/);
    assert.match(pending,/view=contacts&amp;id=c-001/);
    assert.match(await (await get('view=contacts&id=c-001')).text(),/この連絡の相談案件/);
  } finally {fixture.sqliteDb.close();}
});

test('確認バッジを明示的に消し、再訪・再送・新規受信でも状態を保持する', async t => {
  t.mock.method(globalThis,'fetch',fetchKeys);
  const fixture = createContactFixtureDb();
  const headers = {'Cf-Access-Jwt-Assertion':await token()};
  const env = {...mockEnv,...fixture.env};
  const get = async view => (await onRequest({request:new Request('https://senpai-lab.com/admin/analytics/?view='+view,{headers}),env})).text();
  const post = async (values, extra = headers, origin = 'https://senpai-lab.com') => onRequest({
    request: new Request('https://senpai-lab.com/admin/analytics/?view=contacts',{
      method:'POST', headers:{...extra,Origin:origin}, body:new URLSearchParams({operation:'review_ack',...values}),
    }),env,
  });
  try {
    const row = fixture.db.prepare("SELECT id FROM contacts WHERE status IN ('new','in_progress') LIMIT 1").first();
    const values = {kind:'contacts',item_key:row.id,revision:'1'};
    assert.match(await get('contacts'),/確認済みにする/);
    assert.equal((await post(values, {})).status,403);
    assert.equal((await post(values, headers,'https://other.invalid')).status,403);
    assert.equal((await post({...values,kind:'unknown'})).status,400);
    assert.equal((await post({...values,item_key:'nonexistent'})).status,409);
    assert.equal((await post(values)).status,303);
    assert.equal((await post(values)).status,303);
    const html = await get('contacts');
    assert.ok(!html.includes('name="item_key" value="'+row.id+'"'));
    assert.notEqual(fixture.db.prepare('SELECT status FROM contacts WHERE id=?').bind(row.id).first().status,'resolved');
    const person = fixture.db.prepare('SELECT id FROM people LIMIT 1').first();
    assert.equal((await post({kind:'people',item_key:person.id,revision:'1'})).status,303);
    assert.ok(!(await get('people')).includes('name="item_key" value="'+person.id+'"'));
    fixture.db.prepare("INSERT INTO contacts(id,source,person_id,received_at,subject) VALUES ('new-contact','manual',?,'2026-12-22T10:00:00Z','追加相談')").bind(person.id).run();
    assert.match(await get('contacts'),/name="item_key" value="new-contact"/);
    fixture.db.prepare("UPDATE contacts SET status='resolved' WHERE id='new-contact'").run();
    assert.doesNotMatch(await get('contacts'),/name="item_key" value="new-contact"/);
    assert.equal((await post({kind:'audience',item_key:'2026-12-22',revision:'1'})).status,503);
  } finally {fixture.sqliteDb.close();}
});
