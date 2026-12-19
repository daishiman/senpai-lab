import test from 'node:test';
import assert from 'node:assert/strict';
import { createContactFixtureDb } from './contact-fixture.mjs';
import {
  claimAiDraft, completeAiDraft, failAiDraft, enqueueAiDraft, getAiDraftContext, draftInput,
} from './contact-ai-drafts.mjs';

const iso = ms => new Date(ms).toISOString();
const draft = {subject:'確認',body:'合成本文'};
const form = () => new URLSearchParams({ai_nonce:crypto.randomUUID(),guidance:'方針'});

async function queued() {
  const {db} = createContactFixtureDb();
  const contact = db.prepare("SELECT * FROM contacts WHERE id='c-001'").first();
  const {jobId} = await enqueueAiDraft(db,contact,form());
  return {db,contact,jobId};
}

test('リース切れ後の完了・失敗は、リクエスト時刻が期限前でもD1の現在時刻で拒否する', async t => {
  const {db,jobId} = await queued();
  const job = (await claimAiDraft(db)).job;
  const actual = Date.now();
  const expired = iso(actual-1000);
  db.prepare('UPDATE contact_ai_requests SET lease_expires_at=? WHERE id=?').bind(expired,jobId).run();

  // リクエスト開始時に読んだ古い時刻を再現。SQLの実行時刻はその後になる。
  t.mock.method(Date,'now',()=>actual-2000);
  const request = {id:job.id,leaseToken:job.leaseToken};
  assert.equal((await completeAiDraft(db,{...request,draft})).statusCode,409);
  assert.equal((await failAiDraft(db,{...request,errorCode:'runner_error',retryable:true})).statusCode,409);
  const reclaimed = (await claimAiDraft(db)).job;
  assert.equal(reclaimed.attempt,2);
  assert.notEqual(reclaimed.leaseToken,job.leaseToken);
  assert.equal((await completeAiDraft(db,{...request,draft})).statusCode,409);
  const newRequest = {id:reclaimed.id,leaseToken:reclaimed.leaseToken,draft};
  assert.equal((await completeAiDraft(db,newRequest)).status,'completed');
  assert.equal((await completeAiDraft(db,newRequest)).status,'completed');
  assert.equal(db.prepare('SELECT input_json FROM contact_ai_requests WHERE id=?').bind(jobId).first().input_json,'{}');
});

test('要求期限ぎりぎりのリースを全体期限で打ち切り、期限と同時の完了は許可しない', async () => {
  const {db,jobId} = await queued();
  const end = Date.now()+1000;
  db.prepare('UPDATE contact_ai_requests SET expires_at=? WHERE id=?').bind(iso(end),jobId).run();
  const job = (await claimAiDraft(db,end-1)).job;
  assert.equal(job.leaseExpiresAt,iso(end));
  assert.equal((await completeAiDraft(db,{id:job.id,leaseToken:job.leaseToken,draft},end)).statusCode,409);
  assert.equal((await claimAiDraft(db,end)).job,null);
  assert.equal(db.prepare('SELECT status,input_json FROM contact_ai_requests WHERE id=?').bind(jobId).first().status,'failed');
  assert.equal(db.prepare('SELECT input_json FROM contact_ai_requests WHERE id=?').bind(jobId).first().input_json,'{}');
});

test('画面の取得だけで最終試行の期限切れを失敗として保存し、入力とリースを消す', async () => {
  const {db,jobId,contact} = await queued();
  const job = (await claimAiDraft(db)).job;
  db.prepare('UPDATE contact_ai_requests SET attempt=3,lease_expires_at=? WHERE id=?').bind(iso(Date.now()-1000),jobId).run();
  const context = await getAiDraftContext(db,contact.id,new URLSearchParams({ai_job:jobId}));
  assert.equal(context.job.status,'failed');
  assert.equal(context.job.error_code,'timeout');
  assert.deepEqual({...db.prepare('SELECT status,input_json,lease_token,lease_expires_at FROM contact_ai_requests WHERE id=?').bind(jobId).first()},
    {status:'failed',input_json:'{}',lease_token:null,lease_expires_at:null});
  assert.equal((await completeAiDraft(db,{id:job.id,leaseToken:job.leaseToken,draft})).statusCode,409);
  assert.equal((await claimAiDraft(db)).job,null);
});

test('同じ失敗通知だけを再受付し、同じリースで異なる再試行指示を受理しない', async () => {
  const {db} = await queued();
  const job = (await claimAiDraft(db)).job;
  const failure = {id:job.id,leaseToken:job.leaseToken,errorCode:'runner_error',retryable:true};
  assert.equal((await failAiDraft(db,failure)).status,'queued');
  assert.equal((await failAiDraft(db,failure)).status,'queued');
  assert.equal((await failAiDraft(db,{...failure,retryable:false})).statusCode,409);
});

test('表示用AI入力とキューへ実際に渡す入力の伏せ字・長さが一致する',async()=>{
  const {db,contact,jobId} = await queued();
  const job=(await claimAiDraft(db)).job;
  assert.equal(job.id,jobId);
  assert.deepEqual(job.input,draftInput(contact,'方針'));
  assert.equal(draftInput(contact,null).guidance,'');
});
