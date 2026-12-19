import test from 'node:test';
import assert from 'node:assert/strict';
import { createContactFixtureDb } from './contact-fixture.mjs';
import { getContactContext, upsertContact } from './contact-store.mjs';
import { renderContactPage, renderPeoplePage, renderContactSummary, contactStyles } from './contact-pages.mjs';

// ---- renderContactSummary ----

test('概況サマリが安全にレンダリングされる', async () => {
  const { env } = createContactFixtureDb();
  const context = await getContactContext(env, new URLSearchParams(), 'overview');
  const html = renderContactSummary(context);
  assert.ok(html.includes('総問い合わせ数'));
  assert.ok(html.includes('登録済み連絡者'));
  assert.ok(html.includes('未対応'));
  assert.ok(html.includes('問い合わせ一覧を見る'));
  // XSS チェック: 合成データの <script> タグがエスケープされていること
  assert.ok(!html.includes('<script>'));
});

test('D1 未接続時に設定案内を表示する', () => {
  const html = renderContactSummary({ connected: false, message: 'D1（ADMIN_CONTACTS）が未接続です。' });
  assert.ok(html.includes('ADMIN_CONTACTS'));
  assert.ok(html.includes('wrangler.toml'));
});

// ---- renderContactPage ----

test('問い合わせ一覧が安全にレンダリングされる', async () => {
  const { env } = createContactFixtureDb();
  const context = await getContactContext(env, new URLSearchParams(), 'contacts');
  context.params = new URLSearchParams();
  const html = renderContactPage(context);
  assert.ok(html.includes('<table>'));
  assert.ok(html.includes('絞り込む'));
  assert.ok(html.includes('view=contacts'));
  // XSS フィクスチャ（c-007）のエスケープ確認
  assert.ok(!html.includes('<script>alert(1)</script>'));
  assert.ok(html.includes('&lt;script&gt;'));
});

test('問い合わせ詳細が安全にレンダリングされる', async () => {
  const { env } = createContactFixtureDb();
  const context = await getContactContext(env, new URLSearchParams('id=c-001'), 'contacts');
  const html = renderContactPage(context);
  assert.ok(html.includes('AI導入の相談'));
  assert.ok(html.includes('対応状況の変更'));
  assert.ok(html.includes('← 一覧に戻る'));
  assert.ok(html.includes('method="POST"'));
  assert.ok(html.includes('山田 太郎'));
});

test('XSS入りの問い合わせ詳細がエスケープされる', async () => {
  const { env } = createContactFixtureDb();
  const context = await getContactContext(env, new URLSearchParams('id=c-007'), 'contacts');
  const html = renderContactPage(context);
  assert.ok(!html.includes('<script>alert(1)</script>'));
  assert.ok(!html.includes('<img src=x'));
  assert.ok(html.includes('&lt;script&gt;'));
  assert.ok(html.includes('&lt;img src=x'));
});

test('絞り込みフォームがGETでview=contactsを保持する', async () => {
  const { env } = createContactFixtureDb();
  const params = new URLSearchParams('status=new');
  const context = await getContactContext(env, params, 'contacts');
  context.params = params;
  const html = renderContactPage(context);
  assert.ok(html.includes('name="view" value="contacts"'));
  assert.ok(html.includes('selected'));
  // 全件が new ステータス
  const allNew = context.contacts.every(c => c.status === 'new');
  assert.ok(allNew);
});

// ---- renderPeoplePage ----

test('連絡者一覧が安全にレンダリングされる', async () => {
  const { env } = createContactFixtureDb();
  const context = await getContactContext(env, new URLSearchParams(), 'people');
  context.params = new URLSearchParams();
  const html = renderPeoplePage(context);
  assert.ok(html.includes('<table>'));
  assert.ok(html.includes('view=people'));
  assert.ok(html.includes('山田 太郎') || html.includes('佐藤 花子'));
});

test('連絡者詳細と受信履歴が表示される', async () => {
  const { env } = createContactFixtureDb();
  const context = await getContactContext(env, new URLSearchParams('id=p-001'), 'people');
  const html = renderPeoplePage(context);
  assert.ok(html.includes('山田 太郎'));
  assert.ok(html.includes('受信履歴'));
  assert.ok(html.includes('← 一覧に戻る'));
});

// ---- contactStyles ----

test('contactStyles が空でない CSS 文字列を返す', () => {
  assert.ok(typeof contactStyles === 'string');
  assert.ok(contactStyles.length > 100);
  assert.ok(contactStyles.includes('.contact-'));
});

// ---- エラー表示 ----

test('エラー時にアラート表示を返す', () => {
  const html = renderContactSummary({ connected: true, error: true, message: 'テストエラー' });
  assert.ok(html.includes('テストエラー'));
  assert.ok(html.includes('role="alert"'));
});

test('未接続・受信ゼロ・検索結果ゼロ・存在しない詳細・手動登録画面を表示する',async()=>{
  const {env}=createContactFixtureDb(undefined,{seed:false});
  for(const render of [renderContactPage,renderPeoplePage]){
    assert.match(render({connected:false}),/ADMIN_CONTACTS/);
    assert.match(render({connected:true,error:true}),/role="alert"/);
  }
  const summary=await getContactContext(env,new URLSearchParams(),'overview');
  assert.match(renderContactSummary(summary),/総問い合わせ数/);
  assert.doesNotMatch(renderContactSummary(summary),/最近の問い合わせ/);
  const contacts=await getContactContext(env,new URLSearchParams(),'contacts');
  assert.match(renderContactPage(contacts),/問い合わせはまだありません/);
  const people=await getContactContext(env,new URLSearchParams('q=なし'),'people');
  assert.match(renderPeoplePage(people),/登録された連絡者はまだいません/);
  const missing=await getContactContext(env,new URLSearchParams('id=missing'),'contacts');
  assert.match(renderContactPage(missing),/問い合わせが見つかりません/);
  const missingPerson=await getContactContext(env,new URLSearchParams('id=missing'),'people');
  assert.match(renderPeoplePage(missingPerson),/連絡者が見つかりません/);
  const manual=await getContactContext(env,new URLSearchParams('mode=new'),'contacts');
  const html=renderContactPage(manual);
  assert.match(html,/受信記録を手動で追加/);assert.match(html,/受信記録を保存/);assert.match(html,new RegExp(manual.nonce));
});

test('名前なし・返信先なし・LINE受信・古い日時や原本メタデータの形式を安全に描画する',async()=>{
  const {env,db}=createContactFixtureDb();
  const anonymous=await upsertContact(db,{source:'google_form',source_id:'empty-form',name:'',email:'',metadata:{answers:[{id:'1',title:'表',value:[['甲','乙'],null]},{id:'2',title:'その他',value:{text:'<script>alert(1)</script>'}},{id:'3',title:'未回答',value:null}]}});
  const detail=await getContactContext(env,new URLSearchParams(`id=${anonymous.id}`),'contacts');
  const html=renderContactPage(detail);
  assert.match(html,/Googleフォームのご相談/);assert.match(html,/甲、乙/);assert.match(html,/&lt;script&gt;alert\(1\)&lt;\/script&gt;/);assert.match(html,/（未回答）/);
  for(const metadata of ['','null','legacy-non-json']){
    db.prepare('UPDATE contacts SET metadata=?,received_at=? WHERE id=?').bind(metadata,'invalid-date',anonymous.id).run();
    const legacy=await getContactContext(env,new URLSearchParams(`id=${anonymous.id}`),'contacts');
    assert.match(renderContactPage(legacy),/原本項目はまだ同期されていません/);
  }
  const line=await getContactContext(env,new URLSearchParams('id=c-003'),'contacts');
  assert.match(renderContactPage(line),/はじめまして/);assert.match(renderContactPage(line),/LINE太郎/);
  db.prepare("UPDATE contacts SET metadata='{\"備考\":[\"1\",\"2\"]}' WHERE id='c-003'").run();
  assert.match(renderContactPage(await getContactContext(env,new URLSearchParams('id=c-003'),'contacts')),/追加フィールド（1件）/);
  const phone=await getContactContext(env,new URLSearchParams('id=c-006'),'contacts');
  assert.match(renderContactPage(phone),/電話問い合わせ/);assert.doesNotMatch(renderContactPage(phone),/Gmailから送信する/);
  const person=await getContactContext(env,new URLSearchParams('id=p-003'),'people');
  assert.match(renderPeoplePage(person),/LINE太郎/);
  // 受信者情報が旧形式で空欄、最終連絡が不正でも画面を開ける。
  db.prepare("UPDATE people SET last_contact_at='invalid', name='',line_display_name=NULL,line_user_id=NULL WHERE id='p-003'").run();
  assert.match(renderPeoplePage(await getContactContext(env,new URLSearchParams('id=p-003&page=2'),'people')),/受信履歴はありません/);
  const noName=await upsertContact(db,{source:'manual',email:'name-less@example.invalid'});
  const noNameId=db.prepare('SELECT person_id FROM contacts WHERE id=?').bind(noName.id).first().person_id;
  assert.match(renderPeoplePage(await getContactContext(env,new URLSearchParams(`id=${noNameId}`),'people')),/name-less@example.invalid/);
  const list=await getContactContext(env,new URLSearchParams('source=google_form'),'contacts');
  assert.match(renderContactPage(list),/連絡者未確認/);assert.match(renderContactPage(list),/（件名なし）/);
  assert.match(renderPeoplePage(await getContactContext(env,new URLSearchParams(),'people')),/（名前なし）/);
});

test('受信記録・連絡者・個人別履歴・返信履歴のページ送りを確認し、既存の検索条件を保持する',async()=>{
  const {env,db}=createContactFixtureDb();
  const now='2026-12-19T00:00:00.000Z';
  for(let i=0;i<101;i++){
    db.prepare('INSERT INTO people(id,name,first_contact_at,last_contact_at) VALUES (?,?,?,?)').bind(`page-person-${i}`,`ページ確認 ${i}`,now,now).run();
    db.prepare("INSERT INTO contacts(id,source,person_id,subject,body,received_at) VALUES (?,'manual','p-001',?,?,?)").bind(`page-contact-${i}`,`ページ確認 ${i}`,'内容',now).run();
    db.prepare("INSERT INTO contact_replies(id,contact_id,recipient,subject,body,status,created_at,updated_at) VALUES (?,'c-001','fixture@example.invalid',?,?,'sent',?,?)").bind(`page-reply-${i}`,`返信 ${i}`,'合成内容',now,now).run();
  }
  const contact=await getContactContext(env,new URLSearchParams({source:'manual',q:'ページ確認',page:'2'}),'contacts');
  assert.equal(contact.total,101);assert.equal(contact.contacts.length,50);assert.equal(contact.totalPages,3);
  let html=renderContactPage(contact);assert.match(html,/2 \/ 3/);assert.match(html,/前へ/);assert.match(html,/次へ/);
  const person=await getContactContext(env,new URLSearchParams({q:'ページ確認',page:'2'}),'people');
  assert.equal(person.total,101);assert.equal(person.people.length,50);
  html=renderPeoplePage(person);assert.match(html,/2 \/ 3/);assert.match(html,/最新の連絡者を表示/);
  const detail=await getContactContext(env,new URLSearchParams('id=p-001&page=2&reply_page=2'),'people');
  html=renderPeoplePage(detail);assert.match(html,/返信履歴のページ送り/);assert.match(html,/reply_page=1/);assert.match(html,/reply_page=3/);
  const contactDetail=await getContactContext(env,new URLSearchParams('id=c-001&reply_page=3'),'contacts');
  assert.match(renderContactPage(contactDetail),/3 \/ 3/);
  const orphan=await getContactContext(env,new URLSearchParams('id=page-person-1'),'people');
  assert.match(renderPeoplePage(orphan),/受信履歴はありません/);
});

test('返信の保存先が欠けた場合と片側の連携だけ設定された場合も理由を画面に出す',async()=>{
  const {env,db}=createContactFixtureDb();
  env.CONTACT_FORM_SECRET='fixture';env.LINE_CHANNEL_SECRET='fixture';
  const list=await getContactContext(env,new URLSearchParams(),'contacts');
  assert.match(renderContactPage(list),/Googleフォーム 設定あり・LINE 設定あり/);
  db.prepare('DROP TABLE contact_replies').run();
  const detail=await getContactContext(env,new URLSearchParams('id=c-001'),'contacts');
  assert.match(renderContactPage(detail),/返信履歴の保存先が未設定/);
  assert.match(renderPeoplePage(await getContactContext(env,new URLSearchParams('id=p-001'),'people')),/返信履歴の保存先が未設定/);
});
