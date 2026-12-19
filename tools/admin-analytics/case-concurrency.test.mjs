// D1 batch直前に2操作を揃えて、異なる読み取りから生じる競合を再現する。
import test from 'node:test';
import assert from 'node:assert/strict';
import { createContactFixtureDb } from './contact-fixture.mjs';
import { handleCaseAction, loadCaseContext } from './case-store.mjs';

const NOW = '2026-12-19T03:00:00.000Z';
const request = { method: 'POST' };
const post = (env, operation, contact_id, fields = {}) =>
  handleCaseAction(request, env, { operation, contact_id, ...fields }, NOW);
const create = (env, contactId) =>
  post(env, 'case_create', contactId, { channel: 'google_form', service_class: 'workflows' });
const attach = (env, caseId, contactId) =>
  post(env, 'case_attach', contactId, { case_id: caseId });
const classify = (env, caseId, contactId) =>
  post(env, 'case_classify', contactId, {
    case_id: caseId, condition_region: 'fit', condition_service: 'fit',
    condition_next: 'fit', version_label: '新定義', effective_from: '2026-12-10',
  });

function simultaneous(db, first, second) {
  const waiting = [];
  const connection = index => ({
    ADMIN_CONTACTS: {
      prepare: sql => db.prepare(sql),
      batch(statements) {
        return new Promise((resolve, reject) => {
          waiting.push({ index, statements, resolve, reject });
          if (waiting.length === 2) {
            // 両方の事前読み取り完了後に、指定した順で各batchをコミットする。
            for (const call of waiting.sort((a,b)=>a.index-b.index)) {
              try { call.resolve(db.batch(call.statements)); }
              catch (error) { call.reject(error); }
            }
          }
        });
      },
    },
  });
  return Promise.all([first(connection(0)), second(connection(1))]);
}

function assertOldest(db, caseId) {
  const actual = db.prepare('SELECT first_received_at FROM consultation_cases WHERE id=?').bind(caseId).first().first_received_at;
  const expected = db.prepare(
    "SELECT MIN(strftime('%Y-%m-%dT%H:%M:%fZ',c.received_at)) AS oldest FROM case_links l JOIN contacts c ON c.id=l.contact_id WHERE l.case_id=?"
  ).bind(caseId).first().oldest;
  assert.equal(actual, expected);
}

test('古い連絡2件を並行追加しても最古の受付日が後勝ちで上書きされない', { timeout: 3000 }, async () => {
  const {db,env} = createContactFixtureDb();
  const {caseId} = await create(env, 'c-004');
  const results = await simultaneous(db, e => attach(e,caseId,'c-001'), e => attach(e,caseId,'c-002'));
  assert.ok(results.every(result => result.ok));
  assertOldest(db,caseId);
  assert.equal(db.prepare('SELECT first_received_at FROM consultation_cases WHERE id=?').bind(caseId).first().first_received_at, '2026-12-01T10:30:00.000Z');
});

test('並行する付替えと解除の後も両案件の最古日時が実際のリンクと一致する', { timeout: 3000 }, async () => {
  const {db,env} = createContactFixtureDb();
  const a = (await create(env,'c-004')).caseId;
  const b = (await create(env,'c-003')).caseId;
  await attach(env,a,'c-001');
  await attach(env,a,'c-002');
  const results = await simultaneous(db,
    e => post(e,'case_transfer','c-001',{case_id:b}),
    e => post(e,'case_detach','c-002',{case_id:a}));
  assert.ok(results.every(result => result.ok));
  assertOldest(db,a);
  assertOldest(db,b);
});

test('解除と古い付替えが競合しても連絡を復元しない', { timeout: 3000 }, async () => {
  const {db,env} = createContactFixtureDb();
  const a = (await create(env,'c-004')).caseId;
  const b = (await create(env,'c-003')).caseId;
  await attach(env,a,'c-001');
  // 付替えと解除の両方を同じリンク世代から進める。どちらかだけ成立する。
  const results = await simultaneous(db,
    e => post(e,'case_detach','c-001',{case_id:a}),
    e => post(e,'case_transfer','c-001',{case_id:b}));
  assert.equal(results[0].ok,true);
  assert.equal(results[1].ok,false);
  assertOldest(db,a);
  assertOldest(db,b);
  assert.equal(db.prepare('SELECT case_id FROM case_links WHERE contact_id=?').bind('c-001').first(),null);
});

test('同時分類と古い受付の追加で定義を過去へ適用したり未使用の新規定義を残したりしない', { timeout: 3000 }, async () => {
  const {db,env} = createContactFixtureDb();
  const {caseId} = await create(env,'c-004');
  const results = await simultaneous(db,
    e => attach(e,caseId,'c-001'),
    e => classify(e,caseId,'c-004'));
  assert.equal(results[0].ok,true);
  assert.equal(results[1].ok,false);
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM case_definitions').first().n,0);
  assert.equal(db.prepare('SELECT verdict FROM consultation_cases WHERE id=?').bind(caseId).first().verdict,'pending');
  assertOldest(db,caseId);
});

test('同時分類を先にコミットすると古い受付の付替えを拒否する', { timeout:3000 }, async () => {
  const {db,env} = createContactFixtureDb();
  const a = (await create(env,'c-001')).caseId;
  const b = (await create(env,'c-004')).caseId;
  const results = await simultaneous(db,
    e => classify(e,b,'c-004'),
    e => post(e,'case_transfer','c-001',{case_id:b}));
  assert.equal(results[0].ok,true);
  assert.equal(results[1].ok,false);
  assert.equal(db.prepare('SELECT verdict FROM consultation_cases WHERE id=?').bind(b).first().verdict,'valid');
  assert.equal(db.prepare('SELECT case_id FROM case_links WHERE contact_id=?').bind('c-001').first().case_id,a);
  assertOldest(db,a);
  assertOldest(db,b);
});

test('判定保留が全期間から重複せず代表連絡で開ける', async () => {
  const {env} = createContactFixtureDb();
  const a = (await create(env,'c-004')).caseId;
  await attach(env,a,'c-001');
  const b = (await create(env,'c-003')).caseId;
  await post(env,'case_update','c-003',{case_id:b,countable:'0'});
  const c = (await create(env,'c-002')).caseId;
  await post(env,'case_detach','c-002',{case_id:c});
  const summary = await loadCaseContext(env,null,NOW);
  assert.deepEqual(summary.pendingCases.map(({id,contactId})=>({id,contactId})),[{id:a,contactId:'c-001'}]);
  assert.equal(summary.heldOut,1);
  assert.equal(summary.undated,1);
});

test('同時の登録解除を先に反映すると新しい受信の紐づけは復元されない', {timeout:3000}, async()=>{
  const {db,env}=createContactFixtureDb();
  const {caseId}=await create(env,'c-004');
  const results=await simultaneous(db,
    e=>post(e,'case_withdraw','c-004',{case_id:caseId,confirm:'yes'}),
    e=>attach(e,caseId,'c-001'));
  assert.equal(results[0].ok,true);
  assert.equal(results[1].ok,false);
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM case_links WHERE case_id=?').bind(caseId).first().n,0);
  assert.equal(db.prepare('SELECT status FROM consultation_cases WHERE id=?').bind(caseId).first().status,'withdrawn');
  assertOldest(db,caseId);
});

test('同じ連絡を同じ案件に同時に追加しても1リンクで成功する', {timeout:3000}, async()=>{
  const {db,env}=createContactFixtureDb();
  const {caseId}=await create(env,'c-004');
  const results=await simultaneous(db,
    e=>attach(e,caseId,'c-001'),
    e=>attach(e,caseId,'c-001'));
  assert.ok(results.every(result=>result.ok));
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM case_links WHERE contact_id=?').bind('c-001').first().n,1);
  assertOldest(db,caseId);
});
