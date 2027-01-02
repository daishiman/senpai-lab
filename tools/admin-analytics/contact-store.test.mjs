import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createContactFixtureDb, FIXTURE_CONTACTS, FIXTURE_PEOPLE } from './contact-fixture.mjs';
import { getContactContext, handleContactStatus, handleManualContact, upsertContact, upsertLineEvent, markLineUnsent, updateLineProfile } from './contact-store.mjs';

// ---- フィクスチャ DB の作成と基本検証 ----

test('フィクスチャDBが合成データ付きで作成される', () => {
  const { db } = createContactFixtureDb();
  const count = db.prepare('SELECT COUNT(*) as c FROM contacts').first();
  assert.equal(count.c, FIXTURE_CONTACTS.length);
  const people = db.prepare('SELECT COUNT(*) as c FROM people').first();
  assert.equal(people.c, FIXTURE_PEOPLE.length);
  const events = db.prepare('SELECT COUNT(*) as c FROM line_events').first();
  assert.equal(events.c, 3);
});

function temporaryDb(t) {
  const folder = mkdtempSync(join(tmpdir(), 'contact-fixture-'));
  t.after(() => rmSync(folder, { recursive: true, force: true }));
  return join(folder, 'contacts.sqlite');
}
const migrationNames = sqliteDb => sqliteDb.prepare('SELECT name FROM fixture_migrations ORDER BY name').all().map(row => row.name);

test('永続DBは何度開いてもデータを保ち、同じマイグレーションを繰り返さない', t => {
  const path = temporaryDb(t);
  const first = createContactFixtureDb(path);
  const names = migrationNames(first.sqliteDb);
  assert.ok(names.includes('0006_admin_review_ack.sql'));
  first.sqliteDb.prepare("INSERT INTO people (id, name, first_contact_at, last_contact_at) VALUES ('kept', '保持する人', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')").run();
  first.sqliteDb.close();
  for (const seed of [false, true]) {
    const next = createContactFixtureDb(path, { seed });
    assert.deepEqual(migrationNames(next.sqliteDb), names);
    assert.equal(next.sqliteDb.prepare('SELECT COUNT(*) AS c FROM people').get().c, FIXTURE_PEOPLE.length + 1);
    assert.equal(next.sqliteDb.prepare('SELECT COUNT(*) AS c FROM contacts').get().c, FIXTURE_CONTACTS.length);
    next.sqliteDb.close();
  }
});

test('適用記録のない以前のDBは不足分だけ移行し、途中まで変更されたDBは壊さず止める', t => {
  const path = temporaryDb(t);
  const { sqliteDb: old } = createContactFixtureDb(path);
  old.exec('DROP TABLE fixture_migrations; DROP TABLE admin_review_ack; DROP TABLE estimates');
  old.close();
  const { sqliteDb: migrated } = createContactFixtureDb(path, { seed: false });
  assert.equal(migrationNames(migrated).length, 8);
  assert.ok(migrationNames(migrated).includes('0008_estimate_retention.sql'));
  assert.ok(migrated.prepare("SELECT 1 FROM sqlite_master WHERE name = 'admin_review_ack'").get());
  assert.equal(migrated.prepare('SELECT COUNT(*) AS c FROM contacts').get().c, FIXTURE_CONTACTS.length);
  migrated.exec("DROP TABLE fixture_migrations; ALTER TABLE admin_login_send_limit DROP COLUMN last_outcome");
  migrated.close();
  assert.throws(() => createContactFixtureDb(path, { seed: false }), /duplicate column name/);
  const broken = new DatabaseSync(path);
  assert.equal(migrationNames(broken).includes('0005_admin_login_delivery.sql'), false);
  assert.equal(broken.prepare("SELECT 1 FROM pragma_table_info('admin_login_send_limit') WHERE name = 'last_outcome'").get(), undefined);
  broken.close();
});

// ---- getContactContext: overview ----

test('overview ビューで問い合わせの概況を返す', async () => {
  const { env } = createContactFixtureDb();
  const result = await getContactContext(env, new URLSearchParams(), 'overview');
  assert.equal(result.connected, true);
  assert.equal(result.view, 'overview');
  assert.equal(Object.values(result.byStatus).reduce((sum, count) => sum + count, 0), FIXTURE_CONTACTS.length);
  assert.equal(result.totalPeople, FIXTURE_PEOPLE.length);
  assert.ok(result.byStatus.new >= 1);
  assert.deepEqual(Object.keys(result).sort(), ['byStatus','connected','totalPeople','view']);
});

// ---- getContactContext: contacts 一覧 ----

test('contacts ビューで問い合わせ一覧を返す', async () => {
  const { env } = createContactFixtureDb();
  const result = await getContactContext(env, new URLSearchParams(), 'contacts');
  assert.equal(result.connected, true);
  assert.equal(result.view, 'contacts');
  assert.ok(Number.isInteger(result.summary.received));
  assert.ok(Number.isInteger(result.summary.receivedPrevious));
  assert.deepEqual(Object.keys(result.summary).sort(), ['byStatus','received','receivedPrevious']);
  assert.ok(result.contacts.length > 0);
  assert.ok(result.total > 0);
  assert.equal(result.page, 1);
  // received_at の降順
  for (let i = 1; i < result.contacts.length; i++) {
    assert.ok(result.contacts[i - 1].received_at >= result.contacts[i].received_at);
  }
});

test('contacts ビューでステータスと経路で絞り込める', async () => {
  const { env } = createContactFixtureDb();
  const newOnly = await getContactContext(env, new URLSearchParams('status=new'), 'contacts');
  assert.ok(newOnly.contacts.every(c => c.status === 'new'));
  assert.ok(newOnly.total < FIXTURE_CONTACTS.length);

  const lineOnly = await getContactContext(env, new URLSearchParams('source=line'), 'contacts');
  assert.ok(lineOnly.contacts.every(c => c.source === 'line'));
});

test('contacts ビューでテキスト検索ができる', async () => {
  const { env } = createContactFixtureDb();
  const search = await getContactContext(env, new URLSearchParams('q=AI導入'), 'contacts');
  assert.ok(search.contacts.length >= 1);
  assert.ok(search.contacts.some(c => c.body.includes('AI導入')));
});

test('contacts ビューで個別の詳細を取得できる', async () => {
  const { env } = createContactFixtureDb();
  const result = await getContactContext(env, new URLSearchParams('id=c-001'), 'contacts');
  assert.equal(result.view, 'contact_detail');
  assert.ok(result.contact);
  assert.equal(result.contact.id, 'c-001');
  assert.equal(result.contact.person_name, '山田 太郎');
});

// ---- getContactContext: people ----

test('people ビューで連絡者一覧を返す', async () => {
  const { env } = createContactFixtureDb();
  const result = await getContactContext(env, new URLSearchParams(), 'people');
  assert.equal(result.connected, true);
  assert.equal(result.view, 'people');
  assert.ok(result.people.length > 0);
  assert.ok(result.people[0].contact_count >= 0);
});

test('people ビューで個別の連絡者と受信履歴を取得できる', async () => {
  const { env } = createContactFixtureDb();
  const result = await getContactContext(env, new URLSearchParams('id=p-001'), 'people');
  assert.equal(result.view, 'person_detail');
  assert.ok(result.person);
  assert.equal(result.person.name, '山田 太郎');
  assert.ok(result.contacts.length >= 1);
});

// ---- D1 未接続 ----

test('D1 未接続時に明示的なメッセージを返す', async () => {
  const result = await getContactContext({}, new URLSearchParams(), 'overview');
  assert.equal(result.connected, false);
  assert.match(result.message, /ADMIN_CONTACTS/);
});

// ---- handleContactStatus ----

test('対応状況を変更できる', async () => {
  const { env } = createContactFixtureDb();
  const formData = new URLSearchParams();
  formData.set('id', 'c-003');
  formData.set('status', 'in_progress');
  const request = new Request('https://senpai-lab.com/admin/analytics/?view=contacts', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/x-www-form-urlencoded',
      'Referer': 'https://senpai-lab.com/admin/analytics/?view=contacts',
    },
    body: formData.toString(),
  });
  const result = await handleContactStatus(request, env);
  assert.equal(result.ok, true);
  assert.equal(result.previous, 'new');
  assert.equal(result.current, 'in_progress');

  // DB で確認
  const updated = env.ADMIN_CONTACTS.prepare('SELECT status FROM contacts WHERE id = ?').bind('c-003').first();
  assert.equal(updated.status, 'in_progress');
});

test('不正なステータスを拒否する', async () => {
  const { env } = createContactFixtureDb();
  const formData = new URLSearchParams();
  formData.set('id', 'c-003');
  formData.set('status', 'deleted');
  const request = new Request('https://senpai-lab.com/admin/analytics/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded', Origin: 'https://senpai-lab.com' },
    body: formData.toString(),
  });
  const result = await handleContactStatus(request, env);
  assert.equal(result.ok, false);
  assert.match(result.error, /不正なステータス/);
});

test('他オリジンの Referer を拒否する', async () => {
  const { env } = createContactFixtureDb();
  const request = new Request('https://senpai-lab.com/admin/analytics/', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/x-www-form-urlencoded',
      'Referer': 'https://evil.example.com/attack',
    },
    body: 'id=c-001&status=archived',
  });
  const result = await handleContactStatus(request, env);
  assert.equal(result.ok, false);
  assert.match(result.error, /オリジン/);
});

// ---- upsertContact: 冪等性 ----

test('同じ source_id で重複挿入されない', async () => {
  const { env } = createContactFixtureDb();
  const d1 = env.ADMIN_CONTACTS;
  const before = d1.prepare('SELECT COUNT(*) as c FROM contacts').first().c;
  const result = await upsertContact(d1, {
    source: 'google_form', source_id: 'gf-resp-001',
    name: '山田 太郎', email: 'taro@example.invalid',
    subject: 'テスト', body: 'テスト', received_at: new Date().toISOString(),
  });
  assert.equal(result.created, false);
  const after = d1.prepare('SELECT COUNT(*) as c FROM contacts').first().c;
  assert.equal(before, after);
});

test('新しい source_id で挿入され、連絡者が関連付けられる', async () => {
  const { env } = createContactFixtureDb();
  const d1 = env.ADMIN_CONTACTS;
  const result = await upsertContact(d1, {
    source: 'google_form', source_id: 'gf-new-unique',
    name: '新規 テスト', email: 'new@example.invalid',
    subject: '新規', body: '新規の問い合わせ', received_at: '2026-12-19T12:00:00Z',
  });
  assert.equal(result.created, true);
  assert.ok(result.id);
  const contact = d1.prepare('SELECT * FROM contacts WHERE id = ?').bind(result.id).first();
  assert.equal(contact.source, 'google_form');
  assert.ok(contact.person_id);
});

test('問い合わせの挿入に失敗した場合、連絡者の新規作成・更新を取り消す', async () => {
  const { db, sqliteDb } = createContactFixtureDb();
  const before = db.prepare("SELECT * FROM people WHERE id='p-001'").first();
  sqliteDb.exec(`CREATE TRIGGER reject_contact BEFORE INSERT ON contacts
    WHEN NEW.source_id LIKE 'reject-%' BEGIN SELECT RAISE(ABORT, 'fixture contact failure'); END`);
  const send = (source_id, email) => upsertContact(db, {
    source: 'google_form', source_id, email, name: 'テスト', received_at: '2025-01-01T00:00:00Z',
  });
  await assert.rejects(send('reject-new', 'rollback@example.invalid'), /fixture contact failure/);
  await assert.rejects(send('reject-existing', 'taro@example.invalid'), /fixture contact failure/);
  assert.equal(db.prepare("SELECT * FROM people WHERE email='rollback@example.invalid'").first(), null);
  assert.deepEqual(db.prepare("SELECT * FROM people WHERE id='p-001'").first(), before);
  assert.equal(db.prepare("SELECT COUNT(*) AS count FROM contacts WHERE source_id LIKE 'reject-%'").first().count, 0);
});

test('連絡者の更新に失敗した場合、同じバッチの問い合わせも取り消す', async () => {
  const { db, sqliteDb } = createContactFixtureDb();
  sqliteDb.exec(`CREATE TRIGGER reject_person_update BEFORE UPDATE ON people
    BEGIN SELECT RAISE(ABORT, 'fixture person failure'); END`);
  await assert.rejects(upsertContact(db, {
    source: 'google_form', source_id: 'person-failure', email: 'rollback@example.invalid',
  }), /fixture person failure/);
  assert.equal(db.prepare("SELECT * FROM contacts WHERE source_id='person-failure'").first(), null);
  assert.equal(db.prepare("SELECT * FROM people WHERE email='rollback@example.invalid'").first(), null);
});

test('同じ受信IDの同時再送で別の連絡者を作成・更新せず、問い合わせIDを共有する', async () => {
  const { db } = createContactFixtureDb();
  const before = db.prepare("SELECT * FROM people WHERE id='p-001'").first();
  const source = { source: 'google_form', source_id: 'concurrent' };
  const results = await Promise.all([
    upsertContact(db, { ...source, email: before.email, received_at: '2025-01-01T00:00:00Z' }),
    upsertContact(db, { ...source, email: 'second@example.invalid' }),
  ]);
  assert.equal(results.filter(result => result.created).length, 1);
  assert.equal(results[0].id, results[1].id);
  const saved = db.prepare('SELECT person_id,email FROM contacts WHERE id=?').bind(results[0].id).first();
  const people = db.prepare('SELECT id,email FROM people').all().results;
  assert.equal(people.length, FIXTURE_PEOPLE.length + (results[1].created ? 1 : 0));
  assert.equal(db.prepare('SELECT COUNT(*) AS count FROM contacts').first().count, FIXTURE_CONTACTS.length + 1);
  assert.equal(people.find(person => person.id === saved.person_id).email, saved.email);
  if (!results[0].created) {
    assert.deepEqual(db.prepare("SELECT * FROM people WHERE id='p-001'").first(), before);
  }
});

test('原本項目を含むフォーム回答の同時再送で欠落項目が補完される', async () => {
  const { db } = createContactFixtureDb(undefined, { seed: false });
  const source = { source: 'google_form', source_id: 'concurrent-answers', email: 'test@example.invalid' };
  const answers = [{ id: '1', title: '相談内容', value: '原文' }];
  const results = await Promise.all([
    upsertContact(db, { ...source, metadata: { formTitle: 'フォーム' } }),
    upsertContact(db, { ...source, metadata: { answers } }),
  ]);
  assert.equal(results[0].id, results[1].id);
  const saved = db.prepare('SELECT metadata FROM contacts WHERE id=?').bind(results[0].id).first();
  assert.deepEqual(JSON.parse(saved.metadata).answers, answers);
});

test('同じメールの異なる問い合わせを並行保存しても同じ連絡者に関連付ける', async () => {
  const { db } = createContactFixtureDb(undefined, { seed: false });
  const email = 'unique@example.invalid';
  await Promise.all([
    upsertContact(db, { source: 'google_form', source_id: 'first', email, received_at: '2025-01-01T00:00:00Z' }),
    upsertContact(db, { source: 'manual', source_id: 'second', email, received_at: '2026-01-01T00:00:00Z' }),
  ]);
  const people = db.prepare('SELECT * FROM people').all().results;
  const contacts = db.prepare('SELECT person_id FROM contacts').all().results;
  assert.equal(people.length, 1);
  assert.equal(contacts.length, 2);
  assert.ok(contacts.every(contact => contact.person_id === people[0].id));
  assert.equal(people[0].first_contact_at, '2025-01-01T00:00:00.000Z');
  assert.equal(people[0].last_contact_at, '2026-01-01T00:00:00.000Z');
});

test('LINE IDをメールより優先し、既存の人物識別を維持する', async () => {
  const { db } = createContactFixtureDb();
  const result = await upsertContact(db, {
    source: 'line', source_id: 'line-priority', email: 'hanako@example.invalid', metadata: { lineUserId: 'U0001test' },
  });
  assert.equal(db.prepare('SELECT person_id FROM contacts WHERE id=?').bind(result.id).first().person_id, 'p-001');
  assert.equal(db.prepare('SELECT COUNT(*) AS count FROM people').first().count, FIXTURE_PEOPLE.length);
});

// ---- LINE イベント: 冪等性と送信取消 ----

test('LINE イベントが冪等に記録される', async () => {
  const { env } = createContactFixtureDb();
  const d1 = env.ADMIN_CONTACTS;
  const event = { type: 'message', message: { id: 'line-msg-003', type: 'text', text: 'テスト' }, source: { userId: 'U0003test' }, timestamp: 1733821500000 };
  const result = await upsertLineEvent(d1, event);
  assert.equal(result.created, false); // フィクスチャに既存
});

test('LINE 送信取消でメッセージ内容が置換される', async () => {
  const { env } = createContactFixtureDb();
  const d1 = env.ADMIN_CONTACTS;
  await markLineUnsent(d1, 'line-msg-003');
  const event = d1.prepare('SELECT unsent FROM line_events WHERE message_id = ?').bind('line-msg-003').first();
  assert.equal(event.unsent, 1);
  const contact = d1.prepare("SELECT body FROM contacts WHERE source = 'line' AND source_id = ?").bind('line-msg-003').first();
  assert.match(contact.body, /送信取消/);
});

test('匿名受信・氏名だけの受信・日時省略を保存し、メール表記違いは同一顧客に集約する',async()=>{
  const {db}=createContactFixtureDb();
  await assert.rejects(upsertContact(db,{source:'unknown'}),/不正な source/);
  await assert.rejects(upsertContact(db,{source:'manual',received_at:'invalid'}),/受付日時が不正/);
  const anonymous=await upsertContact(db,{source:'manual'});
  const row=db.prepare('SELECT * FROM contacts WHERE id=?').bind(anonymous.id).first();
  assert.equal(row.person_id,null);assert.equal(row.source_id,null);assert.equal(row.body,'');assert.ok(Date.parse(row.received_at));
  const named=await upsertContact(db,{source:'manual',name:'氏名のみ'});
  const namedRow=db.prepare('SELECT * FROM contacts WHERE id=?').bind(named.id).first();
  assert.ok(namedRow.person_id);assert.equal(db.prepare('SELECT name FROM people WHERE id=?').bind(namedRow.person_id).first().name,'氏名のみ');
  const first=await upsertContact(db,{source:'google_form',source_id:'case-insensitive',email:'  TARO@EXAMPLE.INVALID  ',received_at:'2025-01-01T00:00:00Z'});
  const existing=db.prepare('SELECT person_id FROM contacts WHERE id=?').bind(first.id).first();
  assert.equal(existing.person_id,'p-001');assert.equal(db.prepare('SELECT first_contact_at FROM people WHERE id=?').bind('p-001').first().first_contact_at,'2025-01-01T00:00:00.000Z');
  const blank=await upsertContact(db,{source:'google_form',source_id:'blank-email',email:'  ',name:''});
  assert.equal(db.prepare('SELECT person_id FROM contacts WHERE id=?').bind(blank.id).first().person_id,null);
});

test('旧回答のメタデータが空・null・破損でも原本項目を補完し、既存の対応状況を維持する',async()=>{
  const {db}=createContactFixtureDb();
  for(const metadata of ['','null','古い不正JSON']){
    db.prepare("UPDATE contacts SET metadata=? WHERE id='c-001'").bind(metadata).run();
    const answers=[{id:'1',title:'相談内容',value:'原文'}];
    const result=await upsertContact(db,{source:'google_form',source_id:'gf-resp-001',metadata:{answers}});
    assert.equal(result.created,false);
    const row=db.prepare("SELECT * FROM contacts WHERE id='c-001'").first();
    assert.deepEqual(JSON.parse(row.metadata).answers,answers);assert.equal(row.status,'resolved');
  }
});

test('連絡者の検索・存在しないID・DB障害・不明な画面を正しく返す',async()=>{
  const {db,env}=createContactFixtureDb();
  const people=await getContactContext(env,new URLSearchParams('q=taro@example.invalid&page=0'),'people');
  assert.equal(people.total,1);assert.equal(people.page,1);assert.equal(people.people[0].id,'p-001');
  const noPerson=await getContactContext(env,new URLSearchParams('id=missing'),'people');
  assert.equal(noPerson.view,'person_detail');assert.equal(noPerson.person,undefined);
  const noContact=await getContactContext(env,new URLSearchParams('id=missing'),'contacts');
  assert.equal(noContact.contact,null);
  const unknown=await getContactContext(env,new URLSearchParams(),'invalid');assert.equal(unknown.view,'unknown');
  const fault={ADMIN_CONTACTS:{prepare(){throw new Error('private database error');}}};
  assert.equal((await getContactContext(fault,new URLSearchParams(),'contacts')).error,true);
});

test('状態の変更は未設定DB・不正Referer・入力欠落・存在しないID・保存障害で失敗する',async()=>{
  const {env}=createContactFixtureDb();
  const origin='https://senpai-lab.com';
  const request=(body,headers={})=>new Request(`${origin}/admin/analytics/`,{method:'POST',headers:{Origin:origin,'Content-Type':'application/x-www-form-urlencoded',...headers},body});
  assert.match((await handleContactStatus(request('id=c-001&status=new'),{})).error,/未接続/);
  assert.match((await handleContactStatus(request('id=missing&status=new',{Referer:'invalid://%%'}),env)).error,/見つかりません/);
  assert.match((await handleContactStatus(request('id=c-001'),env)).error,/必要/);
  assert.match((await handleContactStatus(request('id=c-001&status=new',{'Content-Type':'text/plain'}),env)).error,/Content-Type/);
  const malformed=new Request(`${origin}/admin/analytics/`,{method:'POST',headers:{Referer:'not-a-url','Content-Type':'application/x-www-form-urlencoded'},body:'id=c-001&status=new'});
  assert.match((await handleContactStatus(malformed,env)).error,/オリジン/);
  const fault={ADMIN_CONTACTS:{prepare(){throw new Error('database error');}}};
  assert.match((await handleContactStatus(request('id=c-001&status=new'),fault)).error,/変更に失敗/);
});

test('手動受信は各入力制約と日本時間を検証し、DB障害を失敗として返す',async()=>{
  const {db,env}=createContactFixtureDb();
  const base={received_at:'2026-12-19T09:30',channel:'電話',nonce:crypto.randomUUID(),body:'問い合わせ'};
  const form=fields=>new URLSearchParams({...base,...fields});
  assert.equal((await handleManualContact(form({}),{})).ok,false);
  for(const invalid of [{received_at:''},{received_at:'2026-99-99T09:30'},{channel:'invalid'},{nonce:'invalid'},{body:''},{body:'x'.repeat(10001)}]){
    assert.equal((await handleManualContact(form(invalid),env)).ok,false);
  }
  const saved=await handleManualContact(form({}),env);assert.equal(saved.ok,true);
  const record=db.prepare('SELECT * FROM contacts WHERE id=?').bind(saved.id).first();
  assert.equal(record.received_at,'2026-12-19T00:30:00.000Z');assert.equal(record.name,'');assert.equal(record.person_id,null);
  const fault={ADMIN_CONTACTS:{prepare(){throw new Error('database error');}}};
  assert.equal((await handleManualContact(form({}),fault)).ok,false);
});

test('LINEのメッセージなしイベント・プロフィール更新に対応し、欠落識別子を拒否せず安全に扱う',async()=>{
  const {db}=createContactFixtureDb();
  const event={webhookEventId:'follow-test',type:'follow',timestamp:Date.now()};
  const first=await upsertLineEvent(db,event);assert.equal(first.created,true);
  const repeat=await upsertLineEvent(db,event);assert.equal(repeat.created,false);assert.equal(first.id,repeat.id);
  const generated=await upsertLineEvent(db,{type:'unfollow',timestamp:Date.now()});assert.ok(generated.id);
  assert.equal(db.prepare('SELECT user_id FROM line_events WHERE id=?').bind(generated.id).first().user_id,'');
  await updateLineProfile(db,'','名前');await updateLineProfile(db,'U0001test','');
  await updateLineProfile(db,'U0001test','新しい表示名');
  assert.equal(db.prepare("SELECT line_display_name FROM people WHERE line_user_id='U0001test'").first().line_display_name,'新しい表示名');
});
