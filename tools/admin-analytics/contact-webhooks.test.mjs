import test from 'node:test';
import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import { createContactFixtureDb } from './contact-fixture.mjs';
import { onRequest as line } from '../../functions/api/contact/line-webhook.js';
import { onRequest as form } from '../../functions/api/contact/google-form.js';

const SECRET = 'fixture-secret-not-a-real-credential';
const at = Date.UTC(2026, 11, 19);
const message = (id, text, userId = 'Unew-fixture') => ({type:'message', webhookEventId:`fixture-${id}`, timestamp:at, source:{type:'user',userId},message:{id,type:'text',text},replyToken:'must-not-save'});
const cancellation = id => ({type:'unsend',timestamp:at+1,source:{type:'user',userId:'Unew-fixture'},unsend:{messageId:id}});

function signedLineRequest(body, valid = true) {
  return new Request('https://senpai-lab.com/api/contact/line-webhook',{method:'POST',headers:{'x-line-signature':valid?createHmac('sha256',SECRET).update(body).digest('base64'):'invalid'},body});
}

function lineRequest(events, valid = true) {
  return signedLineRequest(JSON.stringify({events}), valid);
}

test('署名検証、再送の冪等性、同じLINE連絡者への集約と取消', async () => {
  const {env,db} = createContactFixtureDb();
  env.LINE_CHANNEL_SECRET=SECRET;
  const first=message('new-001','相談内容の原文');
  assert.equal((await line({request:lineRequest([first],false),env})).status,401);
  assert.equal((await line({request:lineRequest([first]),env})).status,200);
  assert.equal((await line({request:lineRequest([first,message('new-002','続けて相談します')]),env})).status,200);
  const contacts=db.prepare("SELECT person_id,body FROM contacts WHERE source_id IN ('new-001','new-002')").all().results;
  assert.equal(contacts.length,2); assert.ok(contacts[0].person_id); assert.equal(contacts[0].person_id,contacts[1].person_id);
  const event=db.prepare("SELECT payload,reply_token FROM line_events WHERE message_id='new-001'").first();
  assert.equal(event.payload,'{}'); assert.equal(event.reply_token,null);
  const unsend={type:'unsend',timestamp:at+1,source:{type:'user',userId:'Unew-fixture'},unsend:{messageId:'new-001'}};
  assert.equal((await line({request:lineRequest([unsend,first]),env})).status,200);
  assert.equal(db.prepare("SELECT body FROM contacts WHERE source_id='new-001'").first().body,'（送信取消されました）');
  const before={...unsend,unsend:{messageId:'new-003'}};
  await line({request:lineRequest([before,message('new-003','取消済みの文')]),env});
  assert.equal(db.prepare("SELECT COUNT(*) AS n FROM contacts WHERE source_id='new-003'").first().n,0);
});

test('プロフィール取得中の取消は、受信処理が再開しても原文を書き込ませない', async t => {
  const {env, db} = createContactFixtureDb();
  env.LINE_CHANNEL_SECRET = SECRET;
  env.LINE_CHANNEL_ACCESS_TOKEN = 'synthetic-profile-token';
  let startProfile, releaseProfile;
  const started = new Promise(resolve => { startProfile = resolve; });
  const release = new Promise(resolve => { releaseProfile = resolve; });
  t.mock.method(globalThis, 'fetch', async () => {
    startProfile();
    await release;
    return Response.json({displayName:'合成プロフィール'});
  });
  const original = message('parallel-cancel', '取消対象の合成原文');
  const pending = line({request:lineRequest([original]),env});
  await started;
  try {
    assert.equal((await line({request:lineRequest([cancellation('parallel-cancel')]),env})).status,200);
    assert.equal(db.prepare("SELECT unsent FROM line_events WHERE message_id='parallel-cancel'").first().unsent,1);
  } finally {
    releaseProfile();
  }
  assert.equal((await pending).status,200);
  assert.equal((await line({request:lineRequest([original]),env})).status,200);
  assert.equal(db.prepare("SELECT COUNT(*) AS n FROM contacts WHERE source_id='parallel-cancel'").first().n,0);
  assert.equal(globalThis.fetch.mock.callCount(),1);
});

test('取消の消去中にDB障害が起きたら全書込を戻し、再送で原文を消去する',async()=>{
  const {env,db,sqliteDb}=createContactFixtureDb();
  env.LINE_CHANNEL_SECRET=SECRET;
  const id='cancel-failure';
  const original=message(id,'消去前の合成原文');
  assert.equal((await line({request:lineRequest([original]),env})).status,200);
  sqliteDb.exec(`CREATE TRIGGER fixture_unsend_failure BEFORE UPDATE OF body ON contacts
    WHEN OLD.source_id='cancel-failure' BEGIN SELECT RAISE(ABORT,'synthetic storage failure'); END;`);
  assert.equal((await line({request:lineRequest([cancellation(id)]),env})).status,503);
  assert.equal(db.prepare('SELECT unsent FROM line_events WHERE message_id=?').bind(id).first().unsent,0);
  assert.equal(db.prepare('SELECT body FROM contacts WHERE source_id=?').bind(id).first().body,'消去前の合成原文');
  sqliteDb.exec('DROP TRIGGER fixture_unsend_failure');
  assert.equal((await line({request:lineRequest([cancellation(id),original]),env})).status,200);
  assert.equal(db.prepare('SELECT unsent FROM line_events WHERE message_id=?').bind(id).first().unsent,1);
  assert.equal(db.prepare('SELECT body FROM contacts WHERE source_id=?').bind(id).first().body,'（送信取消されました）');
});

test('旧版の取消後に原文が残存した受信記録も、正規の再送で消去する', async()=>{
  const {env,db}=createContactFixtureDb();
  env.LINE_CHANNEL_SECRET=SECRET;
  const id='legacy-restore';
  const original=message(id,'旧版で残存した合成原文');
  assert.equal((await line({request:lineRequest([original]),env})).status,200);
  // 旧版の途中失敗に相当する合成状態。取消フラグだけ設定され、原文消去が失敗していた。
  db.prepare('UPDATE line_events SET unsent=1 WHERE message_id=?').bind(id).run();
  assert.equal((await line({request:lineRequest([original]),env})).status,200);
  assert.deepEqual({...db.prepare('SELECT body,subject,metadata FROM contacts WHERE source_id=?').bind(id).first()},
    {body:'（送信取消されました）',subject:'',metadata:'{}'});
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM contacts WHERE source_id=?').bind(id).first().n,1);
});

test('LINEの認証、サイズ、署名後のJSON検査、対象経路の応答を維持する', async()=>{
  const {env,db}=createContactFixtureDb();
  env.LINE_CHANNEL_SECRET=SECRET;
  const url='https://senpai-lab.com/api/contact/line-webhook';
  for (const [request,context,status,error] of [
    [new Request(url),env,405,'Method not allowed'],
    [lineRequest([]),{},503,'Server configuration error'],
    [lineRequest([]),{LINE_CHANNEL_SECRET:SECRET},503,'Database not configured'],
    [new Request(url,{method:'POST',body:'{}'}),env,401,'Invalid signature'],
    [signedLineRequest('{broken'),env,400,'Invalid JSON'],
    [signedLineRequest(Uint8Array.of(0xff)),env,400,'Invalid JSON'],
    [signedLineRequest('{}'),env,400,'Invalid events'],
    [signedLineRequest('x'.repeat(1000001)),env,413,'Request too large'],
  ]) {
    const response=await line({request,env:context});
    assert.equal(response.status,status);
    assert.deepEqual(await response.json(),{error});
    assert.equal(response.headers.get('Cache-Control'),'no-store');
    assert.equal(response.headers.get('Content-Type'),'application/json');
    assert.equal(response.headers.get('X-Content-Type-Options'),'nosniff');
    assert.equal(response.headers.get('X-Robots-Tag'),'noindex, nofollow, noarchive');
  }
  const before=db.prepare('SELECT COUNT(*) AS n FROM contacts').first().n;
  const group={...message('ignored-group','合成'),source:{type:'group'}};
  const follow={type:'follow',webhookEventId:'follow-fixture',timestamp:at,source:{type:'user',userId:'Unew-fixture'}};
  assert.equal((await line({request:lineRequest([group,follow]),env})).status,200);
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM contacts').first().n,before);
  assert.ok(db.prepare("SELECT id FROM line_events WHERE id='follow-fixture'").first());
});

test('Googleフォームは共有秘密・日時を検証し再送で件数を重複させない',async()=>{
  const {env,db}=createContactFixtureDb(); env.CONTACT_FORM_SECRET=SECRET;
  const data={responseId:'response-new-1',timestamp:new Date(at).toISOString(),email:'fixture@example.invalid',body:'相談したい'};
  const req=(secret,payload=data)=>new Request('https://senpai-lab.com/api/contact/google-form',{method:'POST',headers:{'X-Form-Secret':secret,'Content-Type':'application/json'},body:JSON.stringify(payload)});
  assert.equal((await form({request:req('bad'),env})).status,401);
  assert.equal((await form({request:req(SECRET,{...data,timestamp:'invalid'}),env})).status,400);
  for(let i=0;i<2;i++)assert.equal((await form({request:req(SECRET),env})).status,200);
  assert.equal(db.prepare("SELECT COUNT(*) AS n FROM contacts WHERE source_id='response-new-1'").first().n,1);
});

test('Googleフォーム受信の未認証・異常入力・設定不足・保存障害を成功として扱わない',async()=>{
  const {env,db}=createContactFixtureDb();
  env.CONTACT_FORM_SECRET=SECRET;
  const url='https://senpai-lab.com/api/contact/google-form';
  const payload={responseId:'invalid-test-response',timestamp:new Date(at).toISOString()};
  const request=(body=JSON.stringify(payload),secret=SECRET)=>new Request(url,{method:'POST',headers:{'X-Form-Secret':secret,'Content-Type':'application/json'},body});
  const before=db.prepare('SELECT COUNT(*) AS n FROM contacts').first().n;
  const cases=[
    [new Request(url),env,405], [request(),{},503], [request(),{...env,CONTACT_FORM_SECRET:42},503],
    [request(),{...env,CONTACT_FORM_SECRET:'short'},503], [request(undefined,'x'.repeat(SECRET.length)),env,401],
    [request(),{CONTACT_FORM_SECRET:SECRET},503], [request('x'.repeat(200001)),env,413], [request('{broken'),env,400],
    [request('null'),env,400], [request('123'),env,400], [request(JSON.stringify({...payload,responseId:''})),env,400],
    [request(JSON.stringify({...payload,responseId:'x'.repeat(301)})),env,400], [request(JSON.stringify({...payload,timestamp:99})),env,400],
    [request(JSON.stringify({...payload,metadata:{answers:'invalid'}})),env,400],
    [request(JSON.stringify({...payload,metadata:{answers:[{id:17,title:'質問',value:'回答'}]}})),env,400],
    [request(JSON.stringify({...payload,metadata:{answers:[{id:'id',title:1,value:'回答'}]}})),env,400],
    [request(JSON.stringify({...payload,metadata:{answers:[{id:'id',title:'質問'}]}})),env,400],
    [request(),{...env,ADMIN_CONTACTS:{prepare(){throw new Error('private database failure');}}},500],
  ];
  for(const [req,context,status] of cases){
    const response=await form({request:req,env:context});
    assert.equal(response.status,status);
    assert.equal(response.headers.get('cache-control'),'no-store');
    assert.equal(response.headers.get('X-Robots-Tag'),'noindex, nofollow, noarchive');
    assert.equal((await response.json()).ok,undefined);
  }
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM contacts').first().n,before);
});

test('任意の複数選択認知経路は未登録の質問IDでも回答原本として保存し、再送で増やさない', async () => {
  const {env,db}=createContactFixtureDb(); env.CONTACT_FORM_SECRET=SECRET;
  const recognition={id:'new-intake-question',title:'SenpAI Labをどこで知りましたか？（複数選択可・任意）',value:['Google検索（通常の検索結果）','ChatGPT検索（出典リンク付きのWeb検索）']};
  const original={responseId:'recognition-response',timestamp:new Date(at).toISOString(),metadata:{answers:[recognition]}};
  const send=payload=>form({request:new Request('https://senpai-lab.com/api/contact/google-form',{method:'POST',headers:{'X-Form-Secret':SECRET},body:JSON.stringify(payload)}),env});
  for (let count=0; count<2; count++) assert.equal((await send(original)).status,200);
  assert.equal(db.prepare("SELECT COUNT(*) AS n FROM contacts WHERE source_id='recognition-response'").first().n,1);
  const saved=JSON.parse(db.prepare("SELECT metadata FROM contacts WHERE source_id='recognition-response'").first().metadata);
  assert.deepEqual(saved.answers,[recognition]);
});

test('Googleフォーム受信は旧形式の任意項目を許容し、長文や型の異なる値を安全に保存する',async()=>{
  const {env,db}=createContactFixtureDb();env.CONTACT_FORM_SECRET=SECRET;
  const url='https://senpai-lab.com/api/contact/google-form';
  const send=body=>form({request:new Request(url,{method:'POST',headers:{'X-Form-Secret':SECRET},body:JSON.stringify(body)}),env});
  const payload={responseId:'old-format',timestamp:new Date(at).toISOString(),name:'名'.repeat(501),email:' FIXTURE@example.invalid ',subject:'件'.repeat(501),body:'文'.repeat(10001),metadata:['旧形式']};
  assert.equal((await send(payload)).status,200);
  const old=db.prepare("SELECT * FROM contacts WHERE source_id='old-format'").first();
  assert.equal(old.name.length,500);assert.equal(old.subject.length,500);assert.equal(old.body.length,10000);
  assert.equal(old.email,'fixture@example.invalid');assert.equal(old.metadata,'{}');
  const missing=await send({...payload,responseId:'optional-missing',name:5,email:{},subject:null,body:false,metadata:'旧形式'});
  assert.equal(missing.status,200);
  const record=db.prepare("SELECT * FROM contacts WHERE source_id='optional-missing'").first();
  assert.equal(record.person_id,null);assert.equal(record.name,'');assert.equal(record.email,null);assert.equal(record.subject,'');assert.equal(record.body,'');
});

test('受付控えを回答者・業務Gmailへ一度だけ配送し、全回答と結果を管理画面に保存する', async t => {
  const {env,db}=createContactFixtureDb();
  Object.assign(env,{CONTACT_FORM_SECRET:SECRET,CONTACT_GMAIL_CLIENT_ID:'synthetic',CONTACT_GMAIL_CLIENT_SECRET:'synthetic',CONTACT_GMAIL_REFRESH_TOKEN:'synthetic'});
  const sender='manjumoto.daishi@senpai-lab.com', sent=[];
  let sendStatus=200;
  t.mock.method(globalThis,'fetch',async (url,options)=>{
    if (url==='https://oauth2.googleapis.com/token') return Response.json({access_token:'synthetic'});
    if (url==='https://openidconnect.googleapis.com/v1/userinfo') return Response.json({email:sender,email_verified:true});
    assert.equal(url,'https://gmail.googleapis.com/gmail/v1/users/me/messages/send');
    const mime=Buffer.from(JSON.parse(options.body).raw,'base64url').toString('utf8');
    sent.push({mime,body:Buffer.from(mime.split('\r\n\r\n')[1].replace(/\s/g,''),'base64').toString('utf8')});
    return Response.json({id:'synthetic-mail',threadId:'synthetic-thread'},{status:sendStatus});
  });
  const data={responseId:'receipt-new',timestamp:new Date(at).toISOString(),email:'applicant@example.invalid',name:'合成の相談者',body:'相談本文',metadata:{answers:[{id:'1',title:'相談内容',value:'日報を改善したい'},{id:'2',title:'希望する支援',value:['研修','自動化']},{id:'3',title:'候補日時',value:'2026/12/22 10:00〜11:00'},{id:'4',title:'空欄',value:''}]}};
  const send=payload=>form({request:new Request('https://senpai-lab.com/api/contact/google-form',{method:'POST',headers:{'X-Form-Secret':SECRET,'Content-Type':'application/json'},body:JSON.stringify(payload)}),env});
  assert.equal((await send({...data,responseId:'old-no-receipt'})).status,200);
  assert.equal((await send({...data,responseId:'string-flag',sendReceipt:'true'})).status,200);
  assert.equal(sent.length,0);
  const results=await Promise.all([send({...data,sendReceipt:true}),send({...data,sendReceipt:true})]);
  assert.deepEqual(results.map(r=>r.status),[200,200]);
  assert.equal(sent.length,1);
  assert.match(sent[0].mime,/From: manjumoto\.daishi@senpai-lab\.com\r\nTo: applicant@example\.invalid\r\nBcc: manjumoto\.daishi@senpai-lab\.com/);
  assert.match(sent[0].body,/お問い合わせいただき、誠にありがとうございます/);
  assert.match(sent[0].body,/日報を改善したい/); assert.match(sent[0].body,/研修、自動化/);
  assert.match(sent[0].body,/2026\/12\/22 10:00〜11:00/); assert.doesNotMatch(sent[0].body,/空欄/);
  const id=(await results[0].json()).id;
  assert.equal(db.prepare('SELECT status FROM contact_replies WHERE id=?').bind(id).first().status,'sent');
  assert.equal(db.prepare('SELECT bcc FROM contact_reply_delivery WHERE reply_id=?').bind(id).first().bcc,sender);
  // 再送された内容や返信先が変わっても、確定済みの控えをもう一度送らない。
  assert.equal((await send({...data,sendReceipt:true,email:'different@example.invalid'})).status,200);
  assert.equal(sent.length,1);
  await send({...data,responseId:'receipt-self',email:sender,sendReceipt:true});
  assert.match(sent.at(-1).mime,/To: manjumoto\.daishi@senpai-lab\.com/); assert.doesNotMatch(sent.at(-1).mime,/Bcc:/);
  await send({...data,responseId:'receipt-no-email',email:'invalid',sendReceipt:true,metadata:{},body:'合成の問合せ'});
  assert.match(sent.at(-1).body,/有効でない/); assert.match(sent.at(-1).body,/合成の問合せ/);
  sendStatus=500;
  const uncertain=await send({...data,responseId:'receipt-uncertain',sendReceipt:true});
  const unknownId=(await uncertain.json()).id;
  assert.equal(db.prepare('SELECT status FROM contact_replies WHERE id=?').bind(unknownId).first().status,'uncertain');
  const count=sent.length;
  await send({...data,responseId:'receipt-uncertain',sendReceipt:true}); assert.equal(sent.length,count);
  delete env.CONTACT_GMAIL_REFRESH_TOKEN;
  const failed=await send({...data,responseId:'receipt-failed',sendReceipt:true});
  assert.equal(db.prepare('SELECT status FROM contact_replies WHERE id=?').bind((await failed.json()).id).first().status,'failed');
  assert.equal(sent.length,count);
});
