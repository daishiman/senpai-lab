// 相談案件台帳の規則テスト。合成データのみ。本番 D1 へは接続しない。
import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { caseWindows, handleCaseAction, judgeVerdict, loadCaseContext, tokyoDate } from './case-store.mjs';
import { caseStyles, renderCasePanel, renderCaseSummary, renderReachSummary, renderRecognitionSummary } from './case-pages.mjs';
import { intakeByKey } from './intake-form.mjs';

const root = dirname(fileURLToPath(import.meta.url));
const NOW = '2026-12-19T03:00:00.000Z';
const contactSchema = readFileSync(join(root, '../../migrations/contacts/0001_contacts.sql'), 'utf8');
const caseSchema = readFileSync(join(root, '../../migrations/contacts/0002_consultation_cases.sql'), 'utf8');
const storeSource = readFileSync(join(root, 'case-store.mjs'), 'utf8');

function wrap(sqlite) {
  return {
    prepare(sql) {
      return {
        _sql: sql,
        _bindings: [],
        bind(...args) {
          this._bindings = args;
          return this;
        },
        all() {
          try {
            return { results: sqlite.prepare(this._sql).all(...this._bindings), success: true };
          } catch (error) {
            throw new Error(`D1 query failed: ${error.message}\nSQL: ${this._sql}`);
          }
        },
        first() {
          try {
            return sqlite.prepare(this._sql).get(...this._bindings) ?? null;
          } catch (error) {
            throw new Error(`D1 query failed: ${error.message}\nSQL: ${this._sql}`);
          }
        },
        run() {
          try {
            const { changes } = sqlite.prepare(this._sql).run(...this._bindings);
            return { success: true, meta: { changes } };
          } catch (error) {
            throw new Error(`D1 query failed: ${error.message}\nSQL: ${this._sql}`);
          }
        },
      };
    },
    batch(statements) {
      sqlite.exec('BEGIN');
      try {
        const results = statements.map(statement => statement.run());
        sqlite.exec('COMMIT');
        return results;
      } catch (error) {
        sqlite.exec('ROLLBACK');
        throw error;
      }
    },
  };
}

function createDb({ schema = true } = {}) {
  const sqlite = new DatabaseSync(':memory:');
  sqlite.exec(contactSchema);
  if (schema) sqlite.exec(caseSchema);
  const d1 = wrap(sqlite);
  return { sqlite, d1, env: { ADMIN_CONTACTS: d1 } };
}

function insertContact(d1, { id, source = 'google_form', name = 'テスト相談者', email = null, subject = '相談', body = '合成データ', receivedAt, metadata = {} }) {
  const stamp = '2026-12-19T00:00:00.000Z';
  d1.prepare(
    `INSERT INTO contacts (id, source, source_id, person_id, name, email, subject, body, status, received_at, created_at, updated_at, metadata)
     VALUES (?, ?, ?, NULL, ?, ?, ?, ?, 'new', ?, ?, ?, ?)`
  ).bind(id, source, `src-${id}`, name, email, subject, body, receivedAt, stamp, stamp, JSON.stringify(metadata)).run();
}

function post(env, fields) {
  return handleCaseAction({ method: 'POST' }, env, fields, NOW);
}

function summary(env) {
  return loadCaseContext(env, null, NOW);
}

function detail(env, contactId) {
  return loadCaseContext(env, contactId, NOW);
}

test('判定は条件外が優先され、三つとも適合のときだけ有効', () => {
  assert.equal(judgeVerdict('fit', 'fit', 'fit'), 'valid');
  assert.equal(judgeVerdict('out', 'fit', 'fit'), 'excluded');
  assert.equal(judgeVerdict('fit', 'out', 'unknown'), 'excluded');
  assert.equal(judgeVerdict('fit', 'fit', 'unknown'), 'pending');
  assert.equal(judgeVerdict('unknown', 'unknown', 'unknown'), 'pending');
});

test('7日窓は日本時間で、日付の境界を前日と当日に分ける', () => {
  assert.equal(tokyoDate('2026-12-12T14:59:00.000Z'), '2026-12-12');
  assert.equal(tokyoDate('2026-12-12T15:00:00.000Z'), '2026-12-13');
  assert.deepEqual(caseWindows(NOW), {
    timezone: 'Asia/Tokyo',
    current: { start: '2026-12-13', end: '2026-12-19' },
    previous: { start: '2026-12-06', end: '2026-12-12' },
  });
});

test('未接続とテーブル未作成は件数を0にしない', async () => {
  const missing = await loadCaseContext({}, null, NOW);
  assert.equal(missing.connected, false);
  assert.equal(missing.ready, false);
  assert.equal(missing.current, null);
  assert.equal(missing.previous, null);
  assert.equal(missing.undated, null);
  assert.equal(missing.reason, 'unbound');
  assert.equal('estimate' in missing, false);
  const html = renderCaseSummary(missing);
  assert.match(html, /件数は出していません/);
  assert.doesNotMatch(html, /case-tile-value/);
  assert.doesNotMatch(html, /<script/i);

  const bare = createDb({ schema: false });
  const unready = await summary(bare.env);
  assert.equal(unready.connected, false);
  assert.equal(unready.reason, 'schema');
  assert.equal(unready.current, null);
  const refused = await post(bare.env, { operation: 'case_create', contact_id: 'c-1', channel: 'line', service_class: 'training' });
  assert.equal(refused.ok, false);
  assert.match(refused.error, /未作成/);
});

test('接続済みで案件が無いときは取得できたゼロで、受信件数は実受付にしない', async () => {
  const { d1, env } = createDb();
  insertContact(d1, { id: 'c-1', receivedAt: '2026-12-18T03:00:00.000Z', email: 'secret@example.invalid', name: 'SECRET_NAME' });
  insertContact(d1, { id: 'c-2', source: 'line', receivedAt: '2026-12-10T03:00:00.000Z' });
  insertContact(d1, { id: 'c-3', source: 'manual', receivedAt: '2026-11-01T03:00:00.000Z' });
  const context = await summary(env);
  assert.equal(context.connected, true);
  assert.equal(context.ready, true);
  assert.deepEqual(context.current, { registered: 0, valid: 0, pending: 0, excluded: 0 });
  assert.equal(JSON.stringify(context).includes('SECRET_NAME'), false);
  assert.equal(JSON.stringify(context).includes('secret@example.invalid'), false);
  assert.equal('estimate' in context, false);
  assert.equal('messageCount' in context, false);
});

test('同じ案件の複数受信は1件で、初回受付日は最古の受信日時', async () => {
  const { d1, env } = createDb();
  insertContact(d1, { id: 'older', source: 'line', receivedAt: '2026-12-10T03:00:00.000Z', subject: 'LINEの再送' });
  insertContact(d1, { id: 'newer', receivedAt: '2026-12-18T03:00:00.000Z', subject: 'フォーム' });
  const created = await post(env, { operation: 'case_create', contact_id: 'newer', channel: 'google_form', service_class: 'workflows', inflow: '' });
  assert.equal(created.ok, true);
  assert.equal(created.id, 'newer');
  assert.equal(created.error, null);
  const attached = await post(env, { operation: 'case_attach', contact_id: 'newer', case_id: created.caseId, link_contact_id: 'older' });
  assert.equal(attached.ok, true);
  const context = await summary(env);
  assert.equal(context.previous.registered, 1);
  assert.equal(context.current.registered, 0);
  assert.equal(context.previous.pending, 1);
  assert.equal(context.inflows[0].label, '不明');
  assert.equal(context.inflows[0].previous.registered, 1);
  const view = await detail(env, 'newer');
  assert.equal(view.linkedCase.links.length, 2);
  assert.equal(view.linkedCase.firstReceivedAt, '2026-12-10T03:00:00.000Z');
  const duplicate = await post(env, { operation: 'case_create', contact_id: 'older', channel: 'line', service_class: 'training' });
  assert.equal(duplicate.ok, false);
  assert.equal((await summary(env)).previous.registered, 1);
});

test('認知経路の記録は相談台帳の受付日に基づき、異なる取得元の率を作らない', async () => {
  const { d1, env } = createDb();
  insertContact(d1, { id:'reach-1', receivedAt:'2026-12-18T01:00:00.000Z' });
  await post(env,{operation:'case_create',contact_id:'reach-1',channel:'google_form',service_class:'workflows',inflow:'YouTube'});
  const context = await summary(env);
  assert.equal(context.inflows[0].label,'YouTube');
  assert.equal(context.inflows[0].current.registered,1);
  const snapshot = {scopes:{ga4:{missing:[],end:'2026-12-18',current:{sessions:12,events:{'/contact/ / interest_click_contact_form':3},form_clicks:10,form_referral_days:2,form_referral_full_days:1,campaign_days:7,campaigns:{'youtube / social / ai-intro':3}},previous:{campaign_days:7,campaigns:{'note / social / previous':2}}},overall:{missing:[],end:'2026-12-16',current:{'/':[50,2]}}}};
  const html = renderReachSummary(context,snapshot);
  assert.match(html,/YouTube/);
  assert.match(html,/確認済み 1\/1件/);
  assert.match(html,/Googleフォームへのクリック<\/span><strong class="tile-value">10/);
  assert.match(html,/従来のLINE・フォーム案内リンクの計測（3回）/);
  assert.match(html,/取得 2\/7日（全日 1日）/);
  assert.match(html,/youtube \/ social \/ ai-intro/);
  assert.doesNotMatch(html,/の表<\/caption>/);
  assert.match(html,/note \/ social \/ previous/);
  snapshot.scopes.ga4.previous.campaign_days=3;
  assert.doesNotMatch(renderReachSummary(context,snapshot),/note \/ social \/ previous/);
  assert.match(renderReachSummary(null,{}), /取得 0\/7日/);
  assert.match(renderReachSummary(null,{}), /相談台帳は未接続/);
});

test('フォーム自己申告の複数回答は未案件も含め、有効相談への紐づけでは同じ経路を重複計上しない', async () => {
  const { d1, env } = createDb();
  const field = intakeByKey.get('recognition_paths');
  const [google, , chatgptSearch, chatgpt] = field.options;
  const unknown = field.options.at(-1);
  const metadata = value => ({ answers: [{ id: String(field.verifiedId || 'new-id'), title: field.title, value }] });
  const newer = '2026-12-22T03:00:00.000Z';
  const now = '2026-12-23T03:00:00.000Z';
  insertContact(d1, { id: 'first', receivedAt: newer, metadata: metadata([google, chatgptSearch, google]), name: 'SECRET_FORM' });
  insertContact(d1, { id: 'second', receivedAt: newer, metadata: metadata([chatgptSearch, chatgpt]) });
  insertContact(d1, { id: 'unlinked', receivedAt: newer, metadata: metadata([unknown]) });
  insertContact(d1, { id: 'empty', receivedAt: newer, metadata: metadata('') });
  insertContact(d1, { id: 'invalid', receivedAt: newer, metadata: metadata(['選択肢にない値']) });
  insertContact(d1, { id: 'old', receivedAt: '2026-12-19T03:00:00.000Z' });
  const created = await post(env, { operation: 'case_create', contact_id: 'first', channel: 'google_form', service_class: 'workflows', inflow: '従来メモ' });
  assert.equal(created.ok, true);
  assert.equal((await post(env, { operation: 'case_attach', contact_id: 'first', case_id: created.caseId, link_contact_id: 'second' })).ok, true);
  const classified = await post(env, { operation: 'case_classify', contact_id: 'first', case_id: created.caseId,
    condition_region: 'fit', condition_service: 'fit', condition_next: 'fit', version_label: '認知経路テスト', effective_from: '2026-12-19' });
  assert.equal(classified.ok, true);
  const context = await loadCaseContext(env, null, now);
  const raw = context.recognition.forms.current;
  assert.equal(raw.total, 6);
  assert.equal(raw.answered, 3);
  assert.equal(raw.confirmed, 2);
  assert.equal(raw.unknownOnly, 1);
  assert.equal(raw.unanswered, 1);
  assert.equal(raw.invalid, 1);
  assert.equal(raw.unavailable, 1);
  assert.equal(raw.selections, 5);
  assert.equal(raw.channels[chatgptSearch], 2);
  const valid = context.recognition.validCases.current;
  assert.equal(valid.total, context.current.valid);
  assert.equal(valid.total, 1);
  assert.equal(valid.selections, 3);
  assert.equal(valid.channels[chatgptSearch], 1);
  assert.equal(valid.channels[chatgpt], 1);
  assert.equal(context.inflows[0].label, '従来メモ');
  assert.doesNotMatch(JSON.stringify(context), /SECRET_FORM|選択肢にない値/);
  const html = renderRecognitionSummary(context);
  assert.match(html, /延べ選択数/);
  assert.match(html, /質問記録なし/);
  assert.match(html, /100%と一致しません/);
  assert.match(html, /1\/1（100.0%）/);
  assert.match(renderRecognitionSummary(null), /未取得/);
});

test('別案件への再紐付けは移動で、二重に数えない', async () => {
  const { d1, env } = createDb();
  insertContact(d1, { id: 'a1', receivedAt: '2026-12-18T01:00:00.000Z' });
  insertContact(d1, { id: 'a2', receivedAt: '2026-12-18T02:00:00.000Z' });
  insertContact(d1, { id: 'b1', receivedAt: '2026-12-17T01:00:00.000Z' });
  const caseA = await post(env, { operation: 'case_create', contact_id: 'a1', channel: 'line', service_class: 'workflows' });
  await post(env, { operation: 'case_attach', contact_id: 'a1', case_id: caseA.caseId, link_contact_id: 'a2' });
  const caseB = await post(env, { operation: 'case_create', contact_id: 'b1', channel: 'phone', service_class: 'training' });
  const blocked = await post(env, { operation: 'case_attach', contact_id: 'b1', case_id: caseB.caseId, link_contact_id: 'a2' });
  assert.equal(blocked.ok, false);
  assert.match(blocked.error, /別の案件/);
  const moved = await post(env, { operation: 'case_transfer', contact_id: 'a1', case_id: caseB.caseId, link_contact_id: 'a2' });
  assert.equal(moved.ok, true);
  const left = await detail(env, 'a1');
  const right = await detail(env, 'b1');
  assert.deepEqual(left.linkedCase.links.map(link => link.contactId), ['a1']);
  assert.deepEqual(right.linkedCase.links.map(link => link.contactId).sort(), ['a2', 'b1']);
  assert.equal((await summary(env)).current.registered, 2);
  const again = await post(env, { operation: 'case_attach', contact_id: 'a1', case_id: caseA.caseId, link_contact_id: 'a2' });
  assert.equal(again.ok, false);
});

test('登録解除した連絡は別案件へ付け直せて、解除済みは数えない', async () => {
  const { d1, env } = createDb();
  insertContact(d1, { id: 'c-1', receivedAt: '2026-12-18T03:00:00.000Z' });
  const first = await post(env, { operation: 'case_create', contact_id: 'c-1', channel: 'manual', service_class: 'ai-adoption' });
  const denied = await post(env, { operation: 'case_withdraw', contact_id: 'c-1', case_id: first.caseId });
  assert.equal(denied.ok, false);
  assert.equal((await summary(env)).current.registered, 1);
  const withdrawn = await post(env, { operation: 'case_withdraw', contact_id: 'c-1', case_id: first.caseId, confirm: 'yes' });
  assert.equal(withdrawn.ok, true);
  assert.equal((await detail(env, 'c-1')).linkedCase, null);
  assert.equal((await summary(env)).current.registered, 0);
  const second = await post(env, { operation: 'case_create', contact_id: 'c-1', channel: 'manual', service_class: 'training' });
  assert.equal(second.ok, true);
  assert.notEqual(second.caseId, first.caseId);
  assert.equal((await summary(env)).current.registered, 1);
});

test('三条件の記録だけが判定を変え、定義は受付日より後へ遡らない', async () => {
  const { d1, env } = createDb();
  insertContact(d1, { id: 'old', receivedAt: '2026-12-10T03:00:00.000Z' });
  insertContact(d1, { id: 'new', receivedAt: '2026-12-18T03:00:00.000Z' });
  const older = await post(env, { operation: 'case_create', contact_id: 'old', channel: 'line', service_class: 'workflows' });
  const newer = await post(env, { operation: 'case_create', contact_id: 'new', channel: 'google_form', service_class: 'workflows' });
  const missing = await post(env, { operation: 'case_classify', contact_id: 'new', case_id: newer.caseId, condition_region: 'fit', condition_service: 'fit', condition_next: 'fit' });
  assert.match(missing.error, /適用開始日/);
  assert.equal((await detail(env, 'new')).linkedCase.verdict, 'pending');
  const late = await post(env, {
    operation: 'case_classify', contact_id: 'old', case_id: older.caseId,
    condition_region: 'fit', condition_service: 'fit', condition_next: 'fit',
    version_label: '遅すぎる版', effective_from: '2026-12-15',
  });
  assert.equal(late.ok, false);
  assert.equal((await summary(env)).definitions.length, 0);
  const defined = await post(env, { operation: 'case_define', contact_id: 'new', version_label: '初版', effective_from: '2026-12-01' });
  assert.equal(defined.ok, true);
  assert.equal((await detail(env, 'old')).linkedCase.definitionVersion, '');
  const definitionId = (await summary(env)).definitions[0].id;
  const pending = await post(env, {
    operation: 'case_classify', contact_id: 'new', case_id: newer.caseId, definition_id: definitionId,
    condition_region: 'fit', condition_service: 'unknown', condition_next: 'fit',
  });
  assert.equal(pending.ok, true);
  assert.equal((await detail(env, 'new')).linkedCase.verdict, 'pending');
  const excluded = await post(env, {
    operation: 'case_classify', contact_id: 'new', case_id: newer.caseId, definition_id: definitionId,
    condition_region: 'fit', condition_service: 'out', condition_next: 'fit',
  });
  assert.equal(excluded.ok, true);
  const valid = await post(env, {
    operation: 'case_classify', contact_id: 'old', case_id: older.caseId, definition_id: definitionId,
    condition_region: 'fit', condition_service: 'fit', condition_next: 'fit',
  });
  assert.equal(valid.ok, true);
  const counts = await summary(env);
  assert.equal(counts.previous.valid, 1);
  assert.equal(counts.current.excluded, 1);
  assert.equal(counts.current.registered, 1);
  assert.equal((await detail(env, 'old')).linkedCase.definitionVersion, '初版');
  assert.equal((await detail(env, 'old')).linkedCase.definitionEffectiveFrom, '2026-12-01');
  const renamed = await post(env, { operation: 'case_define', contact_id: 'new', version_label: '初版', effective_from: '2020-01-01' });
  assert.equal(renamed.ok, false);
  assert.equal((await detail(env, 'old')).linkedCase.definitionEffectiveFrom, '2026-12-01');
});

test('受付日が定義より前になる紐付けは拒否し、外すと期間集計から落ちる', async () => {
  const { d1, env } = createDb();
  insertContact(d1, { id: 'early', receivedAt: '2026-12-10T03:00:00.000Z' });
  insertContact(d1, { id: 'late', receivedAt: '2026-12-18T03:00:00.000Z' });
  const created = await post(env, { operation: 'case_create', contact_id: 'late', channel: 'google_form', service_class: 'other' });
  await post(env, {
    operation: 'case_classify', contact_id: 'late', case_id: created.caseId,
    condition_region: 'unknown', condition_service: 'unknown', condition_next: 'unknown',
    version_label: '12月中旬', effective_from: '2026-12-13',
  });
  const blocked = await post(env, { operation: 'case_attach', contact_id: 'late', case_id: created.caseId, link_contact_id: 'early' });
  assert.equal(blocked.ok, false);
  assert.equal((await detail(env, 'early')).linkedCase, null);
  const detached = await post(env, { operation: 'case_detach', contact_id: 'late', case_id: created.caseId, link_contact_id: 'late' });
  assert.equal(detached.ok, true);
  const counts = await summary(env);
  assert.equal(counts.current.registered, 0);
  assert.equal(counts.undated, 1);
});

test('日本時間の境界と、登録日時ではなく初回受付日で期間を分ける', async () => {
  const { d1, env } = createDb();
  insertContact(d1, { id: 'edge-current', receivedAt: '2026-12-12T15:00:00.000Z' });
  insertContact(d1, { id: 'edge-previous', receivedAt: '2026-12-12T14:59:00.000Z' });
  insertContact(d1, { id: 'outside', receivedAt: '2026-11-01T03:00:00.000Z' });
  await post(env, { operation: 'case_create', contact_id: 'edge-current', channel: 'phone', service_class: 'training' });
  await post(env, { operation: 'case_create', contact_id: 'edge-previous', channel: 'reservation', service_class: 'ai-adoption' });
  await post(env, { operation: 'case_create', contact_id: 'outside', channel: 'unknown', service_class: 'other' });
  const counts = await summary(env);
  assert.equal(counts.current.registered, 1);
  assert.equal(counts.previous.registered, 1);
  assert.equal(counts.current.registered + counts.previous.registered, 2);
});

test('社内テストは実受付に入れず、同じ人の別案件は別件', async () => {
  const { d1, env } = createDb();
  insertContact(d1, { id: 'one', name: '同じ人', receivedAt: '2026-12-18T01:00:00.000Z' });
  insertContact(d1, { id: 'two', name: '同じ人', receivedAt: '2026-12-18T05:00:00.000Z' });
  const real = await post(env, { operation: 'case_create', contact_id: 'one', channel: 'line', service_class: 'workflows' });
  const practice = await post(env, { operation: 'case_create', contact_id: 'two', channel: 'line', service_class: 'training' });
  await post(env, { operation: 'case_update', contact_id: 'two', case_id: practice.caseId, channel: 'line', service_class: 'training', inflow: '不明', countable: '0', note: '社内テスト' });
  const counts = await summary(env);
  assert.equal(counts.current.registered, 1);
  assert.equal(counts.heldOut, 1);
  assert.notEqual(real.caseId, practice.caseId);
});

test('画面はPOSTとhidden operationだけで変更し、入力をエスケープする', async () => {
  const { d1, env } = createDb();
  insertContact(d1, { id: 'xss', name: '<b>名前</b>', subject: '<script>alert(1)</script>', receivedAt: '2026-12-18T03:00:00.000Z' });
  const created = await post(env, { operation: 'case_create', contact_id: 'xss', channel: 'manual', service_class: 'other', note: '<img src=x onerror=alert(2)>' });
  await post(env, {
    operation: 'case_classify', contact_id: 'xss', case_id: created.caseId,
    condition_region: 'fit', condition_service: 'fit', condition_next: 'unknown',
    version_label: '<script>alert(3)</script>', effective_from: '2026-12-01',
  });
  const context = await detail(env, 'xss');
  const panel = renderCasePanel(context);
  const overview = renderCaseSummary(context);
  assert.match(panel, /type="hidden" name="operation" value="case_classify"/);
  assert.match(panel, /method="POST"/);
  assert.match(panel, /action="\/admin\/analytics\/\?view=contacts"/);
  assert.doesNotMatch(panel, /<script/i);
  assert.doesNotMatch(overview, /<script/i);
  assert.match(panel, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  assert.match(panel, /&lt;img src=x onerror=alert\(2\)&gt;/);
  assert.match(overview, /&lt;script&gt;alert\(3\)&lt;\/script&gt;/);
  assert.doesNotMatch(panel, /name="verdict"/);
  assert.doesNotMatch(panel, /<[a-z][^>]*\son[a-z]+=/i);
  assert.doesNotMatch(caseStyles, /<script/i);
  const disconnected = renderCasePanel({ connected: false, ready: false, message: 'D1（ADMIN_CONTACTS）が未接続です。件数は出していません。' });
  assert.doesNotMatch(disconnected, /<form/i);
  assert.doesNotMatch(disconnected, /case-tile-value/);
});

test('不正な操作とIDでは台帳を変えない', async () => {
  const { d1, env } = createDb();
  insertContact(d1, { id: 'c-1', receivedAt: '2026-12-18T03:00:00.000Z' });
  assert.equal((await handleCaseAction({ method: 'GET' }, env, { operation: 'case_create', contact_id: 'c-1' }, NOW)).ok, false);
  assert.equal((await post(env, { contact_id: 'c-1' })).error, 'operation が必要です');
  assert.match((await post(env, { operation: 'case_drop', contact_id: 'c-1' })).error, /未対応/);
  assert.equal((await post(env, { operation: 'case_attach', contact_id: 'c-1', case_id: "c' OR 1=1", link_contact_id: 'c-1' })).ok, false);
  const bad = await loadCaseContext(env, '<script>', NOW);
  assert.equal(bad.contact, null);
  assert.match(bad.message, /不正/);
  assert.match(renderCasePanel(bad), /不正/);
  assert.doesNotMatch(renderCasePanel(bad), /<form/i);
  assert.equal((await summary(env)).current.registered, 0);
});

test('準備SQLは再実行でき、連絡テーブルを更新しない', () => {
  const { sqlite } = createDb();
  sqlite.exec(caseSchema);
  assert.match(caseSchema, /CREATE TABLE IF NOT EXISTS consultation_cases/);
  assert.doesNotMatch(caseSchema, /DROP\s+TABLE\s+contacts/i);
  assert.doesNotMatch(storeSource, /UPDATE\s+contacts/i);
  assert.doesNotMatch(storeSource, /INSERT\s+INTO\s+contacts/i);
  assert.doesNotMatch(storeSource, /contact-store/);
  assert.equal(sqlite.prepare("SELECT COUNT(*) AS total FROM sqlite_master WHERE name = 'consultation_cases'").get().total, 1);
});

test('案件の入力不備・存在しない連絡・再実行・未接続時の処理を確認する', async () => {
  const { d1, env } = createDb();
  insertContact(d1, { id: 'first', receivedAt: '2026-12-18T03:00:00Z' });
  insertContact(d1, { id: 'second', receivedAt: '2026-12-17T03:00:00Z' });
  insertContact(d1, { id: 'third', receivedAt: '2026-12-16T03:00:00Z' });
  const mutate = (operation, fields = {}) => post(env, { operation, contact_id: 'first', ...fields });
  const failWith = async (operation, fields, pattern) => {
    const result = await mutate(operation, fields);
    assert.equal(result.ok, false);
    assert.match(result.error, pattern);
  };
  assert.equal(tokyoDate('invalid'), null);
  assert.equal(caseWindows('invalid').timezone, 'Asia/Tokyo');
  assert.match((await post({}, { operation: 'case_create', contact_id: 'first' })).error, /未接続/);
  assert.match((await post(createDb({ schema: false }).env, { operation: 'case_create', contact_id: 'first' })).error, /未作成/);
  assert.match((await post(env, null)).error, /contact_id/);
  assert.match((await post(env, { operation: 'case_create', contact_id: 'missing' })).error, /見つかりません/);
  assert.match(renderCasePanel(await detail(env, 'missing')), /問い合わせが見つかりません/);
  const faulty = { ADMIN_CONTACTS: { prepare() { throw new Error('fixture failure'); } } };
  assert.match((await detail(faulty, 'first')).message, /読めません/);
  assert.match((await post(faulty, { operation: 'case_create', contact_id: 'first' })).error, /更新に失敗/);
  await failWith('case_create', {}, /窓口/);
  await failWith('case_create', { channel: 'manual' }, /サービス分類/);
  const a = await mutate('case_create', { channel: 'manual', service_class: 'other' });
  const b = await mutate('case_create', { contact_id: 'second', channel: 'line', service_class: 'training' });
  assert.equal(a.ok, true);
  assert.equal(b.ok, true);
  await failWith('case_create', { channel: 'manual', service_class: 'other' }, /すでに案件/);
  await failWith('case_attach', {}, /紐づけ先/);
  await failWith('case_attach', { case_id: 'missing' }, /案件が見つかりません/);
  await failWith('case_attach', { case_id: a.caseId, link_contact_id: 'missing' }, /紐づける連絡/);
  assert.equal((await mutate('case_attach', { case_id: a.caseId })).ok, true);
  await failWith('case_transfer', {}, /付け替え先/);
  await failWith('case_transfer', { case_id: b.caseId, link_contact_id: 'third' }, /紐づいていません/);
  assert.equal((await mutate('case_transfer', { case_id: a.caseId })).ok, true);
  await failWith('case_transfer', { case_id: 'missing' }, /付け替え先の案件/);
  await failWith('case_detach', {}, /案件が指定/);
  await failWith('case_detach', { case_id: b.caseId }, /紐づいていません/);
  await failWith('case_classify', {}, /案件が指定/);
  await failWith('case_classify', { case_id: a.caseId }, /三条件/);
  const conditions = { condition_region: 'fit', condition_service: 'fit', condition_next: 'fit' };
  await failWith('case_classify', { ...conditions, case_id: 'missing' }, /案件が見つかりません/);
  await failWith('case_classify', { ...conditions, case_id: a.caseId, definition_id: 'missing' }, /定義版が見つかりません/);
  await failWith('case_define', { definition_id: 'some-id' }, /新しい定義版/);
  await failWith('case_define', { version_label: '不正日付', effective_from: '2026-02-30' }, /適用開始日/);
  await failWith('case_update', {}, /案件が指定/);
  await failWith('case_update', { case_id: 'missing' }, /案件が見つかりません/);
  await failWith('case_update', { case_id: a.caseId, channel: 'invalid' }, /窓口とサービス分類/);
  assert.equal((await mutate('case_update', { case_id: a.caseId, countable: '0' })).ok, true);
  assert.equal((await summary(env)).heldOut, 1);
  assert.match(renderCasePanel(await detail(env, 'first')), /社内テスト・プレビューとして集計に入っていません/);
  await failWith('case_withdraw', {}, /案件が指定/);
  await failWith('case_withdraw', { case_id: a.caseId }, /確認が必要/);
  await failWith('case_withdraw', { case_id: 'missing', confirm: 'yes' }, /見つかりません/);
  assert.equal((await mutate('case_withdraw', { case_id: a.caseId, confirm: 'yes' })).ok, true);
  await failWith('case_withdraw', { case_id: a.caseId, confirm: 'yes' }, /すでに登録解除/);
});

test('案件画面は空の台帳・未確定受付日・付け替え候補を状態に応じて表示する', async () => {
  const { d1, env } = createDb();
  assert.match(renderCaseSummary(), /相談台帳は未接続/);
  assert.match(renderCasePanel(await summary(env)), /問い合わせを開くと/);
  assert.match(renderCaseSummary(await summary(env)), /定義版はまだありません/);
  insertContact(d1, { id: 'one', name: '', subject: '', receivedAt: '2026-12-15T00:00:00Z' });
  insertContact(d1, { id: 'two', name: '連絡者', subject: '長い'.repeat(30), receivedAt: '2026-12-17T00:00:00Z' });
  insertContact(d1, { id: 'three', receivedAt: '2026-12-19T00:00:00Z' });
  const first = await post(env, { operation: 'case_create', contact_id: 'one', channel: 'google_form', service_class: 'workflows' });
  await post(env, { operation: 'case_create', contact_id: 'two', channel: 'line', service_class: 'training' });
  const unlinked = await detail(env, 'three');
  assert.match(renderCasePanel(unlinked), /既存の案件に紐づける/);
  const linked = await detail(env, 'one');
  assert.match(renderCasePanel(linked), /別の案件へ付け替える/);
  assert.match(renderCasePanel(linked), /同じ案件に別の受信を紐づける/);
  assert.match(renderCasePanel(linked), /名前なし.*件名なし/);
  assert.match(renderCaseSummary(linked), /有効相談の推移/);
  assert.equal((await post(env, { operation: 'case_detach', contact_id: 'one', case_id: first.caseId })).ok, true);
  assert.match(renderCaseSummary(await summary(env)), /受付日が未確定の登録済み案件/);
  // 保存済みの定義不足や旧形式でも、詳細表示が破綻しない。
  const old = { connected: true, ready: true, contact: {}, contactId: 'one', linkedCase: { id: 'old', countable: false, firstReceivedAt: 'invalid', definitionVersion: '旧版', verdict: 'old' } };
  assert.match(renderCasePanel(old), /未確定/);
  assert.match(renderCasePanel(old), /適用開始日 未記録/);
  assert.match(renderCasePanel(old), /不明/);
});
