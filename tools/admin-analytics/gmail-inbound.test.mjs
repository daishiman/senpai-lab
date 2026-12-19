import test from 'node:test';
import assert from 'node:assert/strict';
import { createContactFixtureDb } from './contact-fixture.mjs';
import { onRequest as inbound } from '../../functions/api/contact/gmail-inbound.js';
import { getContactContext } from './contact-store.mjs';
import { handleContactReply } from './contact-replies.mjs';
import { loadCaseContext } from './case-store.mjs';
import { renderContactPage, renderPeoplePage } from './contact-pages.mjs';

const url='https://senpai-lab.com/api/contact/gmail-inbound';
const secret='synthetic-gmail-inbound-secret-for-tests';
const sender='manjumoto.daishi@senpai-lab.com';
const label='Label_45';
const timestamp=new Date().toISOString();
const message=(overrides={})=>({id:crypto.randomUUID(),threadId:'test-thread',fromEmail:'taro@example.invalid',fromName:'合成氏名',subject:'相談の追加',body:'<img src=x onerror=alert(1)>',receivedAt:timestamp,labels:['INBOX'],rfcMessageId:'<valid@example.invalid>',...overrides});
const req=(body,supplied=secret)=>new Request(url,{method:'POST',headers:{'X-Contact-Gmail-Inbound-Secret':supplied},body:typeof body==='string'?body:JSON.stringify(body)});

function setup(){const {db,env}=createContactFixtureDb();env.CONTACT_GMAIL_INBOUND_SECRET=secret;env.CONTACT_GMAIL_INBOUND_LABEL_ID=label;return {db,env,post:body=>inbound({request:req(body),env}),receive:m=>inbound({request:req({action:'ingest',message:m}),env})};}

test('フォーム既存顧客・問い合わせラベル・送信スレッド・旧送信IDのみ受け入れ、Gmail経路に表示する',async()=>{
  const {db,env,post,receive}=setup();
  const unknown=message({fromEmail:'unknown@example.invalid'});
  assert.deepEqual(await (await receive(unknown)).json(),{ok:true,ignored:true});
  const known=message();let response=await receive(known);const saved=await response.json();assert.equal(saved.created,true);
  assert.equal((await (await receive(known)).json()).created,false);
  const row=db.prepare('SELECT * FROM contacts WHERE id=?').bind(saved.id).first();assert.equal(row.person_id,'p-001');
  assert.equal(JSON.parse(row.metadata).rfcMessageId,'<valid@example.invalid>');
  assert.equal((await (await receive({...unknown,threadId:known.threadId})).json()).created,true);
  assert.equal((await (await receive(message({threadId:'label-thread',fromEmail:'label@example.invalid',labels:[label],rfcMessageId:'bad'}))).json()).created,true);
  db.prepare("INSERT INTO contact_replies(id,contact_id,recipient,subject,body,status,provider_id,created_at,updated_at) VALUES ('sent-created','c-001','old@example.invalid','件名','本文','sent','old-provider',?,?)").bind(timestamp,timestamp).run();
  assert.equal((await (await receive(message({threadId:'old-thread',relatedMessageId:'old-provider',fromEmail:'old@example.invalid'}))).json()).created,true);
  db.prepare("INSERT INTO contact_reply_delivery(reply_id,mode,bcc,thread_id) VALUES ('sent-created','both',?,'saved-outbound-thread')").bind(sender).run();
  assert.equal((await (await receive(message({threadId:'saved-outbound-thread',fromEmail:'thread@example.invalid'}))).json()).created,true);
  const listing=await getContactContext(env,new URLSearchParams('source=gmail'),'contacts');
  assert.equal(listing.total,5);assert.ok(listing.contacts.every(c=>c.source==='gmail'));
  assert.match(renderContactPage(listing),/Gmail/);
  const detail=await getContactContext(env,new URLSearchParams(`id=${saved.id}`),'contacts');assert.equal(detail.contact.source,'gmail');assert.match(renderContactPage(detail),/&lt;img src=x onerror=alert\(1\)&gt;/);
  const customer=await getContactContext(env,new URLSearchParams('id=p-001'),'people');assert.match(renderPeoplePage(customer),/Gmail/);
  const cases=await loadCaseContext(env,saved.id,new Date());assert.equal(cases.contact.source,'gmail');
  const manual=await getContactContext(env,new URLSearchParams('source=manual'),'contacts');assert.equal(manual.total,1);
  const result=await(await post({action:'targets'})).json();assert.ok(result.threadIds.includes('saved-outbound-thread'));assert.ok(result.threadIds.includes('test-thread'));assert.ok(result.messageIds.includes('old-provider'));assert.ok(result.emails.includes('taro@example.invalid'));
});

test('本人・送信済み・下書き・自動通知・無関係メールは問い合わせラベルがあっても取り込まない',async()=>{
  const {db,receive}=setup();
  for(const overrides of [{fromEmail:sender},{labels:[label,'SENT']},{labels:[label,'DRAFT']},{labels:[label,'SPAM']},{labels:[label,'TRASH']},{autoSubmitted:'auto-replied'},{fromEmail:'noreply@example.invalid'},{fromEmail:'forms-receipts-noreply@google.com'},{fromEmail:'drive-shares-dm-noreply@google.com'},{fromEmail:'notifications@example.invalid'}]){
    const result=await(await receive(message({labels:[label],...overrides}))).json();assert.equal(result.ignored,true);
  }
  const allowed=await(await receive(message({autoSubmitted:'no'}))).json();assert.equal(allowed.created,true);
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM contact_gmail_messages').first().n,1);
});

test('Gmail受信APIの設定・認証・入力境界・保存障害を検証する',async()=>{
  const {env,post,receive}=setup();
  assert.equal((await inbound({request:new Request(url),env})).status,405);
  assert.equal((await inbound({request:req({action:'targets'}),env:{}})).status,503);
  assert.equal((await inbound({request:req({action:'targets'},'x'),env})).status,401);
  assert.equal((await inbound({request:req({action:'targets'},'x'.repeat(secret.length)),env})).status,401);
  assert.equal((await post('x'.repeat(100001))).status,413);
  assert.equal((await post('{bad')).status,400);assert.equal((await post('null')).status,400);assert.equal((await post({action:'send'})).status,400);
  for(const invalid of [{id:'bad!'},{threadId:'bad!'},{fromEmail:'a\r\nb@example.invalid'},{receivedAt:'invalid'},{labels:'INBOX'},{labels:[3]},{body:5},{body:'x'.repeat(10001)}])assert.equal((await receive(message(invalid))).status,400);
  const odd=await receive(message({subject:5,fromName:null,relatedMessageId:'invalid!'}));assert.equal(odd.status,200);
  assert.equal((await inbound({request:req({action:'targets'}),env:{...env,ADMIN_CONTACTS:{prepare(){throw new Error('db outage');}}}})).status,500);
});

test('フォーム外の照合済み送信は返信に問い合わせラベルを付けるとスレッド同期へつながる',async()=>{
  const {db,env,post,receive}=setup();
  const email='manual-reconciliation@example.invalid';
  const nonce=crypto.randomUUID();
  db.prepare("UPDATE contacts SET email=? WHERE id='c-006'").bind(email).run();
  db.prepare("INSERT INTO contact_replies(id,contact_id,recipient,subject,body,status,created_at,updated_at) VALUES (?,'c-006',?,'合成件名','合成本文','uncertain',?,?)").bind(nonce,email,timestamp,timestamp).run();
  db.prepare("INSERT INTO contact_reply_delivery(reply_id,mode) VALUES (?,'both')").bind(nonce).run();
  const reconciled=await handleContactReply(new URLSearchParams({id:'c-006',operation:'reply_reconcile',reply_id:nonce,reconcile_result:'sent',reconcile_confirm:'yes'}),env);
  assert.equal(reconciled.ok,true);
  const html=renderContactPage(await getContactContext(env,new URLSearchParams('id=c-006'),'contacts'));
  assert.match(html,/Gmailの受付IDが未復旧.*問い合わせ用ラベル/);

  const first=message({fromEmail:email,threadId:'reconciled-thread'});
  let targets=await(await post({action:'targets'})).json();
  assert.equal(targets.emails.includes(email),false);
  assert.equal(targets.threadIds.includes(first.threadId),false);
  assert.deepEqual(await(await receive(first)).json(),{ok:true,ignored:true});
  assert.equal((await(await receive({...first,labels:[label]})).json()).created,true);
  targets=await(await post({action:'targets'})).json();
  assert.ok(targets.threadIds.includes(first.threadId));
  const next=message({fromEmail:email,threadId:first.threadId});
  assert.equal((await(await receive(next)).json()).created,true);
});
