import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { readFileSync } from 'node:fs';
import { ADMIN_EMAIL, createEmailAuth, emailAdministrator, emailAuthReady, reserveLoginEmail, finishLoginEmail } from './email-auth.mjs';
import { sendAdministratorLoginCode } from './contact-replies.mjs';
import { onRequest as login } from '../../functions/admin/login.js';
import { onRequest as analytics } from '../../functions/admin/analytics.js';
import { snapshotV2 } from './fixture.mjs';
import { probeAdminAccess } from '../deployment/access-probe.mjs';

const origin = 'https://senpai-lab.pages.dev';
const path = '/admin/login/';
const secret = 'fixture-secret-with-sufficient-entropy-0000000000000000000';
function database() {
  const db = new DatabaseSync(':memory:');
  db.exec(readFileSync(new URL('../../migrations/contacts/0004_admin_auth.sql', import.meta.url), 'utf8'));
  db.exec(readFileSync(new URL('../../migrations/contacts/0005_admin_login_delivery.sql', import.meta.url), 'utf8'));
  const d1 = {
    exec: async sql=>db.exec(sql),
    batch: async statements=>Promise.all(statements.map(stmt=>stmt.all())),
    prepare(sql) {
      const stmt = db.prepare(sql);
      let values = [];
      return {
        bind(...params) { values = params; return this; },
        async all() {
          if (/^\s*(select|pragma|with)\b/i.test(sql) || /\breturning\b/i.test(sql)) return {results:stmt.all(...values),meta:{changes:0,last_row_id:0}};
          const result=stmt.run(...values); return {results:[],meta:{changes:result.changes,last_row_id:result.lastInsertRowid}};
        },
        async first() { return stmt.get(...values)??null; },
        async run() { const result=stmt.run(...values); return {meta:{changes:result.changes,last_row_id:result.lastInsertRowid},success:true}; },
      };
    },
  };
  const env = {ADMIN_CONTACTS:d1, ADMIN_AUTH_SECRET:secret, CONTACT_GMAIL_CLIENT_ID:'test',CONTACT_GMAIL_CLIENT_SECRET:'test',CONTACT_GMAIL_REFRESH_TOKEN:'test',ADMIN_ANALYTICS:{get:async()=>snapshotV2}};
  return {db,d1,env};
}
function request(method='GET', form, host=origin, cookie='') {
  const headers = {'CF-Connecting-IP':'192.0.2.1',Origin:host};
  if (cookie) headers.Cookie=cookie;
  return new Request(host+path,{method,headers,...(form ? {body:new URLSearchParams(form)}:{})});
}

test('唯一の管理者のみメール認証でき、コード再使用・匿名・別ホスト・ログアウトを拒否',async()=>{
  const {db,env}=database();
  let otp;
  let sends=0;
  const old=globalThis.fetch;
  globalThis.fetch=async (url,options)=>{
    assert.equal(options.redirect,'manual');
    if (url==='https://oauth2.googleapis.com/token') return Response.json({access_token:'fixture'});
    if (url==='https://openidconnect.googleapis.com/v1/userinfo') return Response.json({email:ADMIN_EMAIL,email_verified:true});
    assert.equal(url,'https://gmail.googleapis.com/gmail/v1/users/me/messages/send');
    sends++;
    const mime=Buffer.from(JSON.parse(options.body).raw,'base64url').toString();
    assert.match(mime,new RegExp(`To: ${ADMIN_EMAIL}`));
    const body=Buffer.from(mime.split('\r\n\r\n')[1],'base64').toString();
    otp=body.match(/\d{8}/)[0];
    return Response.json({id:'fixture-message-id'});
  };
  try {
    const adminUrl=origin+'/admin/analytics/?view=aio';
    assert.equal((await analytics({request:new Request(adminUrl),env})).status,303);
    assert.match(await (await login({request:request(),env})).text(),/管理者ログイン/);
    assert.equal((await login({request:request('POST',{action:'send'},'https://preview.senpai-lab.pages.dev'),env})).status,403);
    assert.equal((await login({request:new Request(origin+path,{method:'POST',headers:{Origin:'https://evil.example'},body:new URLSearchParams({action:'send'})}),env})).status,403);
    assert.equal((await login({request:request('PUT'),env})).status,405);
    assert.equal((await login({request:request('POST',{action:'verify',otp:'bad'}),env})).status,400);
    assert.equal((await login({request:request('POST',{action:'send',email:'other@example.invalid'}),env})).status,400);
    assert.equal(sends,0);
    const send=await login({request:request('POST',{action:'send',email:ADMIN_EMAIL}),env});
    assert.equal(send.status,200,await send.text());
    assert.equal(sends,1);
    const waiting=await login({request:request('POST',{action:'send',email:ADMIN_EMAIL}),env});
    assert.equal(waiting.status,429);
    assert.match(await waiting.text(),/再送まであと/);
    assert.ok(Number(waiting.headers.get('Retry-After'))>0);
    assert.equal((await login({request:request('POST',{action:'verify',otp:otp==='00000000'?'00000001':'00000000'}),env})).status,400);
    const verify=await login({request:request('POST',{action:'verify',otp}),env});
    assert.equal(verify.status,303,await verify.text());
    const cookie=verify.headers.getSetCookie().map(value=>value.split(';')[0]).join('; ');
    assert.ok(cookie);
    assert.match(verify.headers.get('Set-Cookie'),/HttpOnly/i);
    assert.match(verify.headers.get('Set-Cookie'),/Secure/i);
    assert.equal(db.prepare('SELECT COUNT(*) AS count FROM admin_auth_user').get().count,1);
    assert.equal(db.prepare('SELECT email FROM admin_auth_user').get().email,ADMIN_EMAIL);
    assert.equal(await emailAdministrator(new Request(adminUrl,{headers:{Cookie:cookie}}),env),true);
    const failedDb={...env,ADMIN_CONTACTS:{...env.ADMIN_CONTACTS,prepare(){throw new Error('offline');}}};
    assert.equal(await emailAdministrator(new Request(adminUrl,{headers:{Cookie:cookie}}),failedDb),false);
    const page=await analytics({request:new Request(adminUrl,{headers:{Cookie:cookie}}),env});
    assert.equal(page.status,200);
    assert.match(await page.text(),/ログアウト/);
    assert.equal((await login({request:request('POST',{action:'verify',otp}),env})).status,400);
    assert.equal(await emailAdministrator(new Request('https://preview.senpai-lab.pages.dev/admin/analytics/',{headers:{Cookie:cookie}}),env),false);
    assert.equal(await emailAdministrator(new Request(adminUrl,{headers:{Cookie:'__Secure-better-auth.session_token=fake'}}),env),false);
    assert.equal((await login({request:request('GET',undefined,origin,cookie),env})).status,303);
    assert.match(await (await login({request:new Request(origin+path+'?logout=1',{headers:{Cookie:cookie}}),env})).text(),/ログアウト/);
    assert.equal((await login({request:request('POST',{action:'logout'},origin,cookie),env})).status,303);
    assert.equal(await emailAdministrator(new Request(adminUrl,{headers:{Cookie:cookie}}),env),false);
  } finally { globalThis.fetch=old;db.close(); }
});

test('送信回数の制限と翌日のリセット、未設定・送信失敗を確認',async()=>{
  const {db,d1,env}=database();
  try {
    const now=1_800_000_000_000;
    const first=await reserveLoginEmail(d1,now);
    assert.equal(first.allowed,true);
    assert.equal((await reserveLoginEmail(d1,now+1000)).reason,'sending');
    await finishLoginEmail(d1,first,true,null,now+1000);
    assert.equal((await reserveLoginEmail(d1,now+20_000)).reason,'wait');
    for (let i=1;i<10;i++) {
      const attempt=await reserveLoginEmail(d1,now+i*60_000);
      assert.equal(attempt.allowed,true);
      await finishLoginEmail(d1,attempt,true,null,now+i*60_000);
    }
    assert.equal((await reserveLoginEmail(d1,now+10*60_000)).reason,'daily');
    assert.equal((await reserveLoginEmail(d1,now+86_400_000)).allowed,true);
    assert.equal(emailAuthReady(request(),{}),false);
    assert.equal(emailAuthReady(request(),{...env,ADMIN_AUTH_SECRET:'short'}),false);
    assert.equal(emailAuthReady(request(),{...env,ADMIN_GMAIL_CLIENT_ID:'dedicated'}),false);
    assert.equal(emailAuthReady(request(),{...env,ADMIN_GMAIL_CLIENT_ID:'dedicated',ADMIN_GMAIL_CLIENT_SECRET:'dedicated',ADMIN_GMAIL_REFRESH_TOKEN:'dedicated',CONTACT_GMAIL_REFRESH_TOKEN:undefined}),true);
    assert.equal(await sendAdministratorLoginCode({},'12345678'),false);
    assert.equal(await sendAdministratorLoginCode(env,'invalid'),false);
  } finally {db.close();}
});

test('公開監視はメール認証への転送と非公開のログイン画面を両方確認',async()=>{
  const good=async url=>url.endsWith('/admin/login/')?new Response(null,{status:200,headers:{'Cache-Control':'no-store','X-Robots-Tag':'noindex'}}):new Response(null,{status:303,headers:{Location:'/admin/login/'}});
  for (const host of ['https://senpai-lab.com',origin]) assert.equal((await probeAdminAccess(host,'/admin/analytics/',{emailAuth:true,fetcher:good})).status,'ok');
  assert.equal((await probeAdminAccess(origin,'/admin/analytics/',{emailAuth:true,fetcher:async url=>url.endsWith('/admin/login/')?new Response(null,{status:200}):new Response(null,{status:303,headers:{Location:'/admin/login/'}})})).status,'fail');
});


test('メール送信失敗・許可外アドレスで認証コードの配信を拒否する',async()=>{
  const {db,d1}=database();
  const auth=createEmailAuth(d1,secret,origin,async()=>false);
  const attempt=email=>auth.handler(new Request(origin+'/api/auth/email-otp/send-verification-otp',{method:'POST',headers:{Origin:origin,'Content-Type':'application/json','CF-Connecting-IP':'192.0.2.1'},body:JSON.stringify({email,type:'sign-in'})}));
  try {
    await attempt(ADMIN_EMAIL);
    await attempt('other@example.invalid');
    assert.equal(db.prepare('SELECT COUNT(*) AS count FROM admin_auth_user').get().count,0);
  } finally {db.close();}
});


test('Gmailの送信失敗時には確認コード送信成功と表示しない',async()=>{
  const {db,env}=database();
  const old=globalThis.fetch;
  globalThis.fetch=async()=>new Response(null,{status:403});
  try {
    const result=await login({request:request('POST',{action:'send',email:ADMIN_EMAIL}),env});
    assert.equal(result.status,503);
    assert.match(await result.text(),/送信できませんでした/);
    assert.equal(db.prepare('SELECT last_reason FROM admin_login_send_limit').get().last_reason,'token-http-403');
    const state=db.prepare('SELECT sent_at,last_finished_at FROM admin_login_send_limit').get();
    assert.equal((await reserveLoginEmail(env.ADMIN_CONTACTS,state.last_finished_at+9999)).reason,'wait');
    assert.equal((await reserveLoginEmail(env.ADMIN_CONTACTS,state.last_finished_at+10000)).allowed,true);
  } finally {globalThis.fetch=old;db.close();}
});


test('Gmailの各認証・送信段階で転送を拒否し、転送先へ資格情報を渡さない',async t=>{
  const {db,env}=database();
  const urls=['https://oauth2.googleapis.com/token','https://openidconnect.googleapis.com/v1/userinfo','https://gmail.googleapis.com/gmail/v1/users/me/messages/send'];
  try {
    for (const [stage,reason] of ['token-http-302','identity-http-302','gmail-http-302'].entries()) {
      const calls=[];
      let failure;
      const mock=t.mock.method(globalThis,'fetch',async (url,options)=>{
        assert.equal(options.redirect,'manual');
        const position=calls.push(url)-1;
        assert.equal(url,urls[position]);
        if (position===stage) return new Response(null,{status:302,headers:{Location:'https://other.example.invalid/'}});
        return Response.json(position===0?{access_token:'fixture'}:{email:ADMIN_EMAIL,email_verified:true});
      });
      try {
        assert.equal(await sendAdministratorLoginCode(env,'12345678',value=>{failure=value;}),false);
        assert.equal(failure,reason);
        assert.deepEqual(calls,urls.slice(0,stage+1));
      } finally { mock.mock.restore(); }
    }
  } finally { db.close(); }
});
