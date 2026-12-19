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
