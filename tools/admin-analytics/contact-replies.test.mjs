import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import { createContactFixtureDb } from './contact-fixture.mjs';
import { fixtureEnv, fetchKeys, token } from './fixture.mjs';
import { onRequest as admin } from '../../functions/admin/analytics.js';
import { onRequest as adminPathAlias } from '../../functions/admin/analytics/[[path]].js';
import { onRequest as webhook } from '../../functions/api/contact/google-form.js';
import { onRequest as aiWorker } from '../../functions/api/contact/ai-draft-worker.js';
import { getContactContext } from './contact-store.mjs';
import { renderContactPage, renderPeoplePage } from './contact-pages.mjs';
import { getReplyContext, getPersonReplies, gmailRaw } from './contact-replies.mjs';

const secret = 'fixture-secret-never-used-in-production';
const origin = 'https://senpai-lab.com';
const sender = 'manjumoto.daishi@senpai-lab.com';
const credentials = { CONTACT_GMAIL_CLIENT_ID: 'test', CONTACT_GMAIL_CLIENT_SECRET: 'test', CONTACT_GMAIL_REFRESH_TOKEN: 'test', CONTACT_AI_WORKER_SECRET:secret };
const contactUrl = `${origin}/admin/analytics/?view=contacts`;

test('管理者画面の末尾スラッシュを含む経路にも同一の認可ハンドラを適用する',async()=>{
  const response=await adminPathAlias({request:new Request(contactUrl),env:{}});
  assert.equal(adminPathAlias,admin);
  assert.equal(response.status,403);
});
function fields(overrides = {}) {
  return { operation:'reply_send', id:'c-001', nonce:crypto.randomUUID(), subject:'返信の件名', body:'ご相談ありがとうございます。', send_confirm:'yes', ...overrides };
}

async function post(env, form, { authorized = true, requestOrigin = origin } = {}) {
  const headers = { Origin: requestOrigin, 'Content-Type':'application/x-www-form-urlencoded' };
  if (authorized) headers['Cf-Access-Jwt-Assertion'] = await token();
  return admin({env, request:new Request(contactUrl,{method:'POST',headers,body:new URLSearchParams(form)})});
}

async function importForm(env, payload) {
  return webhook({ env:{...env,CONTACT_FORM_SECRET:secret},request:new Request(`${origin}/api/contact/google-form`,{
    method:'POST',headers:{'X-Form-Secret':secret,'Content-Type':'application/json'},body:JSON.stringify(payload),
  })});
}

test('Apps Scriptが質問ID・日本語ラベル・配列・空欄を維持し、旧版再送で個人別の回答詳細を補完する', async () => {
  const item = (id,title,type='TEXT') => ({getId:()=>id,getTitle:()=>title,getType:()=>type});
  const items = [item(1,'相談したいこと'),item(2,'返信用メールアドレス'),item(3,'希望内容','CHECKBOX'),item(4,'希望日時','DATE'),item(5,'見出し','SECTION_HEADER')];
  const values = ['相談原文 <script>x</script>','taro@example.invalid',['資料','打ち合わせ']];
  const response = {getItemResponses:()=>values.map((value,index)=>({getItem:()=>items[index],getResponse:()=>value})),getId:()=> 'gf-resp-001', getTimestamp:()=>new Date('2026-12-01T10:30:00Z')};
  const sandbox = {FormApp:{getActiveForm:()=>({getItems:()=>items,getTitle:()=> '相談フォーム'})}};
  vm.runInNewContext(readFileSync(new URL('./google-forms-bridge.gs',import.meta.url),'utf8'),sandbox);
  const payload = JSON.parse(JSON.stringify(sandbox.extractPayload_(response,{emailId:'2',bodyId:'1'})));
  assert.deepEqual(payload.metadata.answers.map(answer=>answer.title),['相談したいこと','返信用メールアドレス','希望内容','希望日時']);
  assert.deepEqual(payload.metadata.answers[2].value,values[2]);
  const {db,env} = createContactFixtureDb();
  assert.equal((await importForm(env,payload)).status,200);
  assert.equal((await importForm(env,payload)).status,200);
  const saved = db.prepare("SELECT * FROM contacts WHERE source_id='gf-resp-001'").first();
  assert.equal(saved.status,'resolved');
  assert.equal(saved.person_id,'p-001');
  assert.deepEqual(JSON.parse(saved.metadata).answers,payload.metadata.answers);
  const detail = await getContactContext(env,new URLSearchParams('id=c-001'),'contacts');
  assert.match(renderContactPage(detail), /希望内容/);
  assert.match(renderContactPage(detail), /相談原文 &lt;script&gt;x&lt;\/script&gt;/);
  assert.match(renderContactPage(detail), /（未回答）/);
  const person = await getContactContext(env,new URLSearchParams('id=p-001'),'people');
  assert.match(renderPeoplePage(person), /希望内容/);
  const list = await getContactContext(env,new URLSearchParams('q=打ち合わせ'),'contacts');
  assert.equal(list.total,1);
  assert.match(renderContactPage(list),/taro@example.invalid/);
  assert.equal((await importForm(env,{...payload,metadata:{answers:[null]}})).status,400);
});

test('管理画面の一覧再読込は新着Webhookを即時反映し検索条件を保持する',async t=>{
  const {env:base}=createContactFixtureDb();
  const env={...base,...fixtureEnv};
  t.mock.method(globalThis,'fetch',fetchKeys);
  const params=new URLSearchParams({view:'contacts',source:'google_form',status:'new',q:'timely-fixture'});
  const url=`${origin}/admin/analytics/?${params}`;
  const headers={'Cf-Access-Jwt-Assertion':await token()};
  const get=()=>admin({env,request:new Request(url,{headers})});
  const before=await get();
  assert.match(before.headers.get('cache-control'),/no-store/);
  assert.match(await before.text(),/絞り込み条件に一致する受信記録はありません/);
  const data={responseId:'timely-fixture-id',timestamp:new Date().toISOString(),email:'timely-fixture@example.invalid',body:'新着の合成相談',metadata:{answers:[{id:'1',title:'相談したいこと',value:'新着の合成相談'}]}};
  assert.equal((await importForm(env,data)).status,200);
  const after=await get();
  const html=await after.text();
  assert.match(html,/新着の合成相談/);
  assert.match(html,/最新の受信記録を表示/);
  assert.match(html,/status=new&amp;source=google_form&amp;q=timely-fixture&amp;page=1/);
  const people=await admin({env,request:new Request(`${origin}/admin/analytics/?view=people&q=timely-fixture`,{headers})});
  assert.match(await people.text(),/timely-fixture@example.invalid/);
});

test('認証・CSRF・明示確認・宛先を検証し、Gmail送信を1回だけ実行して履歴に表示する',async t=>{
  const {db,env:base} = createContactFixtureDb();
  const env = {...base,...fixtureEnv,...credentials};
  const sent = [];
  t.mock.method(globalThis,'fetch',async (url,options)=>{
    if (url==='https://oauth2.googleapis.com/token') return Response.json({access_token:'fake'});
    if (url==='https://openidconnect.googleapis.com/v1/userinfo') return Response.json({email:sender,email_verified:true});
    if (url==='https://gmail.googleapis.com/gmail/v1/users/me/messages/send') {
      sent.push(Buffer.from(JSON.parse(options.body).raw,'base64url').toString('utf8'));
      return Response.json({id:'mock-gmail-message'});
    }
    return fetchKeys();
  });
  assert.equal((await post(env,fields(),{authorized:false})).status,403);
  assert.equal((await post(env,fields(),{requestOrigin:'https://evil.example.invalid'})).status,403);
  assert.equal((await post(env,fields({send_confirm:''}))).status,400);
  assert.equal((await post(env,fields({subject:'hello\r\nBcc: other@example.invalid'}))).status,400);
  assert.equal((await post(env,fields({id:'c-007'}))).status,400);
  assert.equal(sent.length,0);
  const data=fields({recipient:'attacker@example.invalid'});
  const [first,second]=await Promise.all([post(env,data),post(env,data)]);
  assert.equal(first.status,303);
  assert.equal(second.status,303);
  assert.equal(sent.length,1);
  assert.match(sent[0],/To: taro@example.invalid\r\n/);
  assert.match(sent[0],new RegExp(`From: ${sender}`));
  assert.match(sent[0],new RegExp(`Bcc: ${sender}`));
  assert.doesNotMatch(sent[0],/attacker/);
  assert.match(sent[0],/Subject: =\?UTF-8\?B\?/);
  assert.ok(sent[0].includes(Buffer.from(data.body).toString('base64')));
  assert.equal(db.prepare('SELECT status FROM contact_replies WHERE id=?').bind(data.nonce).first().status,'sent');
  assert.equal(db.prepare('SELECT mode FROM contact_reply_delivery WHERE reply_id=?').bind(data.nonce).first().mode,'both');
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM contacts').first().n,7);
  const detail=await getContactContext(env,new URLSearchParams('id=c-001'),'contacts');
  assert.match(renderContactPage(detail),/送信済み/);
  assert.match(renderContactPage(detail),/mock-gmail-message/);
  const person=await getContactContext(env,new URLSearchParams('id=p-001'),'people');
  assert.match(renderPeoplePage(person),/返信の件名/);
});

test('別アカウントは送信しない。通信切断は結果不明として保存し同じ操作を再実行しない',async t=>{
  const {db,env:base}=createContactFixtureDb();
  const env={...base,...fixtureEnv,...credentials};
  let account='different@example.invalid',sendCount=0;
  t.mock.method(globalThis,'fetch',async url=>{
    if (url==='https://oauth2.googleapis.com/token') return Response.json({access_token:'fake'});
    if (url==='https://openidconnect.googleapis.com/v1/userinfo') return Response.json({email:account,email_verified:true});
    if (url==='https://gmail.googleapis.com/gmail/v1/users/me/messages/send') {sendCount++;throw new Error('network interrupted');}
    return fetchKeys();
  });
  const failed=fields();
  assert.equal((await post(env,failed)).status,303);
  assert.equal(sendCount,0);
  assert.equal(db.prepare('SELECT status FROM contact_replies WHERE id=?').bind(failed.nonce).first().status,'failed');
  account=sender;
  const unknown=fields();
  assert.equal((await post(env,unknown)).status,303);
  assert.equal((await post(env,unknown)).status,303);
  assert.equal(sendCount,1);
  assert.equal(db.prepare('SELECT status FROM contact_replies WHERE id=?').bind(unknown.nonce).first().status,'uncertain');
  const detail=await getContactContext(env,new URLSearchParams(`id=c-001&retry=${failed.nonce}`),'contacts');
  assert.match(renderContactPage(detail),/Gmailの送信済みメールで確認/);
  assert.equal(detail.replies.draft.body,failed.body);
});

test('自分だけの確認送信は先方に送らず、同じ宛先への控えは重複しない',async t=>{
  const {db,env:base}=createContactFixtureDb();const env={...base,...fixtureEnv,...credentials};
  const sent=[];
  t.mock.method(globalThis,'fetch',async (url,options)=>{
    if(url==='https://oauth2.googleapis.com/token')return Response.json({access_token:'fake'});
    if(url==='https://openidconnect.googleapis.com/v1/userinfo')return Response.json({email:sender,email_verified:true});
    if(url==='https://gmail.googleapis.com/gmail/v1/users/me/messages/send'){
      const data=JSON.parse(options.body);sent.push({raw:Buffer.from(data.raw,'base64url').toString('utf8'),threadId:data.threadId});
      return Response.json({id:`sent-${sent.length}`,threadId:`thread-${sent.length}`});
    }
    return fetchKeys();
  });
  const self=fields({send_mode:'self',id:'c-007',recipient:'attacker@example.invalid'});
  assert.equal((await post(env,self)).status,303);
  assert.match(sent[0].raw,new RegExp(`To: ${sender}`));assert.doesNotMatch(sent[0].raw,/Bcc:|attacker|taro@example.invalid/);
  const info=db.prepare('SELECT mode,bcc,thread_id FROM contact_reply_delivery WHERE reply_id=?').bind(self.nonce).first();
  assert.equal(info.mode,'self');assert.equal(info.bcc,null);assert.equal(info.thread_id,'thread-1');
  db.prepare("UPDATE contacts SET email=? WHERE id='c-001'").bind(sender).run();
  const same=fields({send_mode:'both'});assert.equal((await post(env,same)).status,303);assert.doesNotMatch(sent[1].raw,/Bcc:/);
  assert.equal((await post(env,fields({send_mode:'other'}))).status,400);
  db.prepare("UPDATE contacts SET email='taro@example.invalid',source='manual',source_id='gmail:inbound123',metadata=? WHERE id='c-001'").bind(JSON.stringify({gmailThreadId:'existing-thread',rfcMessageId:'<original@example.invalid>'})).run();
  const reply=fields({send_mode:'both'});assert.equal((await post(env,reply)).status,303);
  assert.equal(sent[2].threadId,'existing-thread');assert.match(sent[2].raw,/In-Reply-To: <original@example.invalid>/);
  const selfThread=fields({send_mode:'self'});assert.equal((await post(env,selfThread)).status,303);assert.equal(sent[3].threadId,undefined);assert.doesNotMatch(sent[3].raw,/In-Reply-To/);
  assert.match(renderContactPage(await getContactContext(env,new URLSearchParams('id=c-001'),'contacts')),/自分への確認送信/);
  assert.match(renderContactPage(await getContactContext(env,new URLSearchParams('id=c-001'),'contacts')),/控え（Bcc）/);
});

test('Codexは明示同意時だけ要求を受け付け、伏せ字済み入力と完成した編集可能な下書きを返す',async t=>{
  const {db,env:base}=createContactFixtureDb();
  const env={...base,...fixtureEnv,...credentials};
  db.prepare("UPDATE contacts SET body='山田 太郎とtaro@example.invalidの相談' WHERE id='c-001'").run();
  t.mock.method(globalThis,'fetch',async url=>{
    assert.doesNotMatch(String(url),/gmail.googleapis.com|api.openai.com/);
    return fetchKeys();
  });
  const input=fields({operation:'reply_ai',ai_confirm:'yes',ai_nonce:crypto.randomUUID()});
  assert.equal((await post(env,{...input,ai_confirm:''})).status,400);
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM contact_ai_requests').first().n,0);
  const response=await post(env,input);
  assert.equal(response.status,303);
  assert.equal((await post(env,input)).status,303);
  const request=body=>aiWorker({env,request:new Request(`${origin}/api/contact/ai-draft-worker`,{method:'POST',headers:{'X-Contact-AI-Worker-Secret':secret},body:JSON.stringify(body)})});
  const claim=await (await request({action:'claim'})).json();
  assert.equal(claim.job.id,input.ai_nonce);
  assert.doesNotMatch(JSON.stringify(claim.job.input),/taro@example.invalid|山田 太郎/);
  const completed=await request({action:'complete',id:claim.job.id,leaseToken:claim.job.leaseToken,draft:{subject:'ご相談ありがとうございます',body:'内容を確認しました。<script>確認</script>'}});
  assert.equal(completed.status,200);
  const context=await getContactContext(env,new URLSearchParams(`id=c-001&ai_job=${claim.job.id}`),'contacts');
  const html=renderContactPage(context);
  assert.match(html,/AI下書きの作成完了/);
  assert.match(html,/内容を確認しました。&lt;script&gt;確認&lt;\/script&gt;/);
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM contact_replies').first().n,0);
  assert.equal(db.prepare('SELECT input_json FROM contact_ai_requests').first().input_json,'{}');
  const now=new Date().toISOString();
  for(let i=1;i<30;i++)db.prepare("INSERT INTO contact_ai_requests(id,contact_id,status,input_json,available_at,expires_at,created_at,updated_at) VALUES (?,'c-001','completed','{}',?,?,?,?)").bind(`limit-${i}`,now,now,now,now).run();
  assert.match(await (await post(env,{...input,ai_nonce:crypto.randomUUID()})).text(),/本日のAI利用上限/);
});

test('未接続や不正入力、過長の日本語件名のMIME分割、画面に設定案内を表示する',async()=>{
  const {db,env}=createContactFixtureDb();
  const empty=await getContactContext(env,new URLSearchParams('id=c-007'),'contacts');
  assert.match(renderContactPage(empty),/自分だけに確認送信できます/);
  const unconfigured=await getContactContext(env,new URLSearchParams('id=c-002'),'contacts');
  const html=renderContactPage(unconfigured);
  assert.match(html,/AI下書きはCodex連携設定後に利用できます/);
  assert.match(html,/Gmailの認証設定が必要です/);
  assert.equal(await getReplyContext(env,null,new URLSearchParams()),null);
  const person=await getPersonReplies(db,'p-002',new URLSearchParams('reply_page=2'));
  assert.equal(person.history.length,0);
  db.prepare('DROP TABLE contact_replies').run();
  assert.match((await getReplyContext(env,unconfigured.contact,new URLSearchParams())).error,/保存先が未設定/);
  assert.match((await getPersonReplies(db,'p-002',new URLSearchParams())).error,/保存先が未設定/);
  assert.throws(()=>gmailRaw({id:'bad',recipient:'x@example.invalid',subject:'件名',body:'本文'}));
  const raw=gmailRaw({id:crypto.randomUUID(),recipient:'x@example.invalid',subject:'長い日本語の件名'.repeat(15),body:'内容\n'.repeat(100)});
  const decoded=Buffer.from(raw,'base64url').toString('utf8');
  assert.match(decoded,/\r\n =\?UTF-8\?B\?/);
  assert.equal(Buffer.from(decoded.split('\r\n\r\n')[1],'base64').toString('utf8'),'内容\r\n'.repeat(100));
});

test('Gmailの拒否・不完全な応答を処理し、送信済みとして表示しない',async t=>{
  const {db,env:base}=createContactFixtureDb();
  const env={...base,...fixtureEnv,...credentials};
  let phase='token';
  let gmailCount=0;
  t.mock.method(globalThis,'fetch',async url=>{
    if (url==='https://oauth2.googleapis.com/token') return phase==='token' ? new Response('',{status:401}) : Response.json(phase==='token-empty'?{}:{access_token:'fake'});
    if (url==='https://openidconnect.googleapis.com/v1/userinfo') return phase==='identity'?new Response('',{status:403}):Response.json({email:sender,email_verified:phase!=='unverified'});
    if (url==='https://gmail.googleapis.com/gmail/v1/users/me/messages/send') {
      gmailCount++;
      if (phase==='gmail-500') return new Response('',{status:500});
      if (phase==='gmail-400') return new Response('',{status:400});
      return Response.json({});
    }
    return fetchKeys();
  });
  assert.equal((await post({...base,...fixtureEnv},fields())).status,400);
  assert.equal((await post(env,fields({operation:'reply_ai',id:'missing',ai_confirm:'yes'}))).status,400);
  for (const [type,expected] of [['token','failed'],['token-empty','failed'],['identity','failed'],['unverified','failed'],['gmail-500','uncertain'],['gmail-400','failed'],['gmail-no-id','uncertain']]) {
    phase=type;
    const data=fields();
    assert.equal((await post(env,data)).status,303);
    assert.equal(db.prepare('SELECT status FROM contact_replies WHERE id=?').bind(data.nonce).first().status,expected);
    if (expected === 'uncertain') {
      // 次の独立したエラー条件を試す前に、送信結果を管理者が照合した状態にする。
      const resolved=await post(env,{operation:'reply_reconcile',id:data.id,reply_id:data.nonce,reconcile_result:'failed',reconcile_confirm:'yes'});
      assert.equal(resolved.status,303);
    }
  }
  assert.equal(gmailCount,3);
});

test('同じ連絡の別nonceを原子的に止め、管理者による照合後だけ新たな返信を許す',async t=>{
  const fixture=createContactFixtureDb();
  const {db,env:base}=fixture;
  const env={...base,...fixtureEnv,...credentials};
  let sends=0;
  let releaseSend,enteredSend;
  const entered=new Promise(resolve=>{enteredSend=resolve;});
  const held=new Promise(resolve=>{releaseSend=resolve;});
  t.mock.method(globalThis,'fetch',async url=>{
    if(url==='https://oauth2.googleapis.com/token')return Response.json({access_token:'fake'});
    if(url==='https://openidconnect.googleapis.com/v1/userinfo')return Response.json({email:sender,email_verified:true});
    if(url==='https://gmail.googleapis.com/gmail/v1/users/me/messages/send'){
      sends++;
      if(sends===1){enteredSend();await held;throw new Error('結果不明');}
      return Response.json({id:'fixture-delivered'});
    }
    return fetchKeys();
  });
  const first=fields();
  const firstResponse=post(env,first);
  await entered;
  try {
    const other=fields();
    assert.equal((await post(env,other)).status,400);
    assert.equal((await post(env,first)).status,303);
    assert.equal(db.prepare('SELECT COUNT(*) AS n FROM contact_replies').first().n,1);
    const reconcile={operation:'reply_reconcile',id:first.id,reply_id:first.nonce,reconcile_result:'sent',reconcile_confirm:'yes'};
    const running=renderContactPage(await getContactContext(env,new URLSearchParams('id=c-001'),'contacts'));
    assert.match(running,/送信処理中です。5分以上経過/);
    assert.doesNotMatch(running,/照合結果を記録する/);
    assert.equal((await post(env,reconcile)).status,400);
    releaseSend();
    assert.equal((await firstResponse).status,303);
    assert.equal(sends,1);
    assert.equal(db.prepare('SELECT status FROM contact_replies WHERE id=?').bind(first.nonce).first().status,'uncertain');
    const detail=await getContactContext(env,new URLSearchParams('id=c-001'),'contacts');
    const html=renderContactPage(detail);
    assert.match(html,/照合結果を記録する/);
    assert.match(html,/value="reply_send" disabled/);
    assert.doesNotMatch(html,/Gmailでメールを作成する（先方と自分へ）/);
    assert.ok(html.indexOf('送信結果の確認が必要です')<html.indexOf('Gmailから送信する'));
    assert.equal((await post(env,other)).status,400);
    for(const invalid of [{reconcile_confirm:''},{reconcile_result:'uncertain'},{id:'c-002'},{reply_id:'not-a-uuid'}])assert.equal((await post(env,{...reconcile,...invalid})).status,400);
    assert.equal((await post(env,reconcile,{authorized:false})).status,403);
    assert.equal((await post(env,reconcile,{requestOrigin:'https://other.invalid'})).status,403);
    assert.equal((await post(env,reconcile)).status,303);
    assert.equal(db.prepare('SELECT status FROM contact_replies WHERE id=?').bind(first.nonce).first().status,'sent');
    assert.equal((await post(env,reconcile)).status,400);
    const restored=renderContactPage(await getContactContext(env,new URLSearchParams('id=c-001'),'contacts'));
    assert.match(restored,/送信済みの確認記録/);
    assert.doesNotMatch(restored,/value="reply_send" disabled/);
    assert.equal((await post(env,other)).status,303);
    assert.equal(sends,2);
    const stale=crypto.randomUUID();
    db.prepare("INSERT INTO contact_replies(id,contact_id,recipient,subject,body,status,created_at,updated_at) VALUES (?,'c-001','fixture@example.invalid','古い処理','本文','sending',?,?)").bind(stale,'2000-01-01T00:00:00.000Z','2000-01-01T00:00:00.000Z').run();
    assert.match(renderContactPage(await getContactContext(env,new URLSearchParams('id=c-001'),'contacts')),/照合結果を記録する/);
    assert.equal((await post(env,{...reconcile,reply_id:stale,reconcile_result:'failed'})).status,303);
    assert.equal(db.prepare('SELECT status FROM contact_replies WHERE id=?').bind(stale).first().status,'failed');
  }finally{releaseSend();await firstResponse;fixture.sqliteDb.close();}
});

test('旧AI案は先方送信後に自動反映せず、自分への確認送信では保持し、AI障害時もGmail履歴と送信を維持する',async()=>{
  const fixture=createContactFixtureDb();
  const {db,env:base}=fixture;
  const env={...base,...credentials};
  const old='2026-12-18T00:00:00.000Z',later='2026-12-19T00:00:00.000Z';
  try{
    const job=crypto.randomUUID();
    db.prepare("INSERT INTO contact_ai_requests(id,contact_id,status,input_json,draft_subject,draft_body,available_at,expires_at,created_at,updated_at) VALUES (?,'c-001','completed','{}','旧AI件名','旧AI本文',?,?,?,?)").bind(job,old,later,old,old).run();
    db.prepare("UPDATE contacts SET body='山田 太郎とtaro@example.invalidについて相談' WHERE id='c-001'").run();
    const insertReply=(mode,id=crypto.randomUUID())=>{
      db.prepare("INSERT INTO contact_replies(id,contact_id,recipient,subject,body,status,provider_id,created_at,updated_at) VALUES (?,'c-001',?,'編集後件名','編集後本文','sent','fixture-id',?,?)").bind(id,mode==='self'?sender:'taro@example.invalid',later,later).run();
      db.prepare('INSERT INTO contact_reply_delivery(reply_id,mode) VALUES (?,?)').bind(id,mode).run();
    };
    insertReply('self');
    insertReply('both','c-001'); // 自動受付メールは手動返信の代わりにはならない。
    const get=()=>getContactContext(env,new URLSearchParams('id=c-001'),'contacts');
    let detail=await get();
    assert.equal(detail.replies.draft.body,'旧AI本文');
    assert.doesNotMatch(detail.replies.aiInput.inquiry,/山田 太郎|taro@example.invalid/);
    assert.match(renderContactPage(detail),/Codexへ渡す問い合わせ内容を確認/);
    assert.match(renderContactPage(detail),/個人情報の開示・訂正・利用停止等の請求や本人確認資料はAIに渡さず/);
    assert.match(renderContactPage(detail),/自動受付メール/);
    insertReply('both');
    detail=await get();
    assert.equal(detail.replies.draft.body,'');
    assert.equal(detail.replies.aiDraftSuppressed,true);
    assert.match(renderContactPage(detail),/この下書きの要求後に先方への返信を送信済み/);
    db.prepare('DROP TABLE contact_ai_requests').run();
    detail=await get();
    assert.equal(detail.replies.gmailReady,true);
    assert.equal(detail.replies.aiReady,false);
    assert.equal(detail.replies.history.length,3);
    const html=renderContactPage(detail);
    assert.match(html,/AI下書きの履歴または保存先を読み込めません/);
    assert.match(html,/Gmailから送信する/);
    assert.match(html,/編集後件名/);
  }finally{fixture.sqliteDb.close();}
});
