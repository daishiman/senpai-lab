import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import test from 'node:test';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { estimate } from '../../site/src/lib/ai-estimate.mjs';
import { estimateKind, readEstimateInsights, readEstimates, visibleEstimates } from './estimate-store.mjs';
import { onRequest as admin } from '../../functions/admin/analytics.js';
import { request as signedRequest, fetchKeys, mockEnv } from './fixture.mjs';
import { createContactFixtureDb } from './contact-fixture.mjs';

const origin = 'https://senpai-lab.com';
const schema = readFileSync(new URL('../../migrations/contacts/0007_estimates.sql', import.meta.url), 'utf8');
const retentionSchema = readFileSync(new URL('../../migrations/contacts/0008_estimate_retention.sql', import.meta.url), 'utf8');
// 保存を受け付けていた最後の算式の版。
const version = 5;
const now = 1800000000000;
const cutoff = now - 90 * 86400000;
const id = n => '00000000-0000-4000-8000-' + String(n).padStart(12, '0');

function sample(n = 1) {
  return {
    id: id(n),
    input: {
      people: 2, days: 20, wage: 2000, seats: 1, price: 3000,
      flow: { basis: 'month', fee: 10000, count: 12, focus: 1, concern: 'other', detail: '確認の手間', method: 'manual' },
      jobs: [{ task: 'A', detail: '資料の検索', count: 12, before: 20, after: 5 }],
      options: { percent: 100, fee: 10000, tools: 0, setup: 0, months: 4 },
    },
  };
}

// D1 のバッチは書き込みと照合用の SELECT を同じトランザクションで実行する。
function database(t) {
  t.mock.method(Date, 'now', () => now);
  const sqlite = new DatabaseSync(':memory:');
  t.after(() => sqlite.close());
  sqlite.exec(schema + retentionSchema);
  const db = {
    prepare(sql) {
      const statement = sqlite.prepare(sql);
      return {
        bind(...values) {
          return { all: () => ({ success: true, results: statement.all(...values) }) };
        },
      };
    },
    async batch(statements) {
      sqlite.exec('BEGIN');
      try {
        const replies = statements.map(statement => statement.all());
        sqlite.exec('COMMIT');
        return replies;
      } catch (error) {
        sqlite.exec('ROLLBACK');
        throw error;
      }
    },
  };
  function seed(n, created) {
    sqlite.prepare('INSERT INTO estimates (id,created,version,conditions,result) VALUES (?, ?, ?, ?, ?)').run(id(n), created, version, '{}', '{}');
  }
  return { db, sqlite, seed };
}

// 以前の試算ページが保存した記録と同じ形。受付は終えたため、記録だけを直接用意する。
function save(sqlite, body, created = Date.now()) {
  sqlite.prepare(`INSERT INTO estimates (id,created,version,conditions,result,retention,kind) VALUES (?, ?, ?, ?, ?, ?, ?)`)
    .run(body.id, created, version, JSON.stringify(body.input), JSON.stringify(estimate(body.input)),
      body.retention ?? '90d', estimateKind(body.input));
}

const read = (db, query = '') => readEstimates(db, new URLSearchParams(query));

test('読み込みの欠落、失敗応答、通信例外では、件数0と表示せず失敗として扱う', async () => {
  const ok = { success: true, results: [] };
  const prepare = () => ({ bind: () => ({}) });
  for (const batch of [
    async () => [ok, ok],
    async () => [ok, { success: false }, ok],
    async () => { throw new Error('通信失敗'); },
  ]) await assert.rejects(read({ prepare, batch }));
});

test('旧版の90日保存だけを期限切れで削除し、境界の記録は詳細でも読める', async t => {
  const { db, seed, sqlite } = database(t);
  seed(1, cutoff - 1);
  seed(2, cutoff);
  save(sqlite, sample(3));
  assert.equal((await read(db)).total, 2);
  const ids = () => sqlite.prepare('SELECT id FROM estimates ORDER BY id').all().map(row => row.id);
  assert.deepEqual(ids(), [id(2), id(3)]);
  seed(4, cutoff - 1);
  const history = await read(db, 'id=' + id(4));
  assert.equal(history.selected, null);
  assert.equal(history.total, 2);
  assert.deepEqual(ids(), [id(2), id(3)]);
  assert.equal((await read(db, 'id=' + id(2))).selected.created, cutoff);
});

test('期限なしで保存した入力・結果・集計は10年後の閲覧でも保持する', async t => {
  const { db, sqlite } = database(t);
  const old = sample(1);
  const keep = {...sample(2), retention:'indefinite'};
  keep.input.flow.target = 1;
  save(sqlite, old);
  save(sqlite, keep);
  const selected = (await read(db,'id='+keep.id)).selected;
  assert.deepEqual({ ...selected }, {
    id: keep.id, created: now, version, retention: 'indefinite',
    conditions: JSON.stringify(keep.input), result: JSON.stringify(estimate(keep.input)),
  });
  assert.equal((await read(db,'id='+old.id)).selected.retention, '90d');
  Date.now.mock.mockImplementation(() => now + 3653*86400000);
  const history = await read(db,'target=A&id='+keep.id);
  assert.equal(history.total, 1);
  assert.deepEqual(history.selected, selected);
  assert.equal((await read(db,'id='+old.id)).selected, null);
  assert.equal((await readEstimateInsights(db)).inputs.length, 1);
  assert.equal(sqlite.prepare('SELECT COUNT(*) AS n FROM estimates').get().n, 1);
});

test('保存月は日本時間。前月末と翌月初を分け、作業・種類・詳細・集計に共通で適用する', async t => {
  const { db, sqlite } = database(t);
  const first = Date.parse('2026-12-01T00:00:00+09:00');
  const next = Date.parse('2027-01-01T00:00:00+09:00');
  for (const [index,created] of [first-1,first,next-1,next].entries()) {
    const body = {...sample(index+1), retention:'indefinite'};
    body.input.flow.target = 1;
    save(sqlite, body, created);
  }
  const scope = 'month=2026-12&target=A&kind=試算';
  const month = await read(db, scope+'&id='+id(2));
  assert.equal(month.total, 2);
  assert.deepEqual(month.rows.map(row=>row.id), [id(3), id(2)]);
  assert.equal(month.selected.created, first);
  assert.equal((await read(db,scope+'&id='+id(4))).selected, null);
  const insights = await readEstimateInsights(db,new URLSearchParams(scope));
  assert.equal(insights.demand[0].total, 2);
  assert.equal(insights.inputs.length, 2);
  assert.equal((await read(db,'month=2027-01')).total, 1);
  assert.equal((await read(db,'month=2027-13')).month, null);
  assert.equal((await read(db)).total, 4);
});

test('新着順で同時刻はID降順、20件ごとに区切り、別ページのIDも単独取得する', async t => {
  const { db, seed } = database(t);
  for (let n = 1; n <= 21; n++) seed(n, now - 1);
  seed(0, now);
  const first = await read(db, 'page=-2&id=' + id(1));
  assert.equal(first.page, 1);
  assert.equal(first.total, 22);
  assert.equal(first.rows.length, 20);
  assert.equal(first.rows[0].id, id(0));
  assert.equal(first.rows[19].id, id(3));
  assert.equal(first.selected.id, id(1));
  const second = await read(db, 'page=2');
  assert.equal(second.page, 2);
  assert.deepEqual(second.rows.map(row => row.id), [id(2), id(1)]);
  assert.equal(second.selected, null);
});

test('共通管理画面で認証・一覧・種類・詳細・集計・保存先の障害を確認する', async t => {
  const {db, sqliteDb} = createContactFixtureDb();
  t.after(() => sqliteDb.close());
  const url = origin + '/admin/analytics/?view=estimates';
  const env = {...mockEnv, ADMIN_CONTACTS:db, ADMIN_ANALYTICS:undefined};
  const body = sample();
  body.input.flow.detail = '確認 <b>照合テスト</b>';
  body.input.flow.method = 'measured';
  save(sqliteDb, body);
  save(sqliteDb, sample(2));
  t.mock.method(globalThis, 'fetch', fetchKeys);
  const get = async (query = '', config = env) =>
    admin({request: await signedRequest({}, {}, url + query), env:config});
  const denied = await admin({request:new Request(url + '&id=' + body.id),env});
  assert.equal(denied.status, 403);
  assert.doesNotMatch(await denied.text(), /照合テスト/);
  const list = await get('&kind=実測入力');
  assert.equal(list.status, 200);
  assert.match(list.headers.get('Cache-Control'), /no-store/);
  const html = await list.text();
  assert.match(html, /試算履歴/);
  assert.match(html, /view=contacts/);
  assert.match(html, /view=people/);
  assert.match(html, /view=overview/);
  assert.match(html, new RegExp(body.id));
  assert.doesNotMatch(html, new RegExp(id(2)));
  assert.doesNotMatch(html, /照合テスト/);
  const detail = await (await get('&id=' + body.id)).text();
  assert.match(detail, /確認 &lt;b&gt;照合テスト&lt;\/b&gt;/);
  assert.match(detail, /3時間短縮/);
  assert.match(detail, /7,000円/);
  const insights = await (await get('&tab=insights')).text();
  assert.match(insights, /確認 &lt;b&gt;照合テスト&lt;\/b&gt;/);
  assert.doesNotMatch(insights, /<b>照合テスト/);
  assert.match(await (await get('&id=' + id(3))).text(), /id="selected" role="status"/);
  const unavailable = await get('', {...env, ADMIN_CONTACTS:undefined});
  assert.equal(unavailable.status, 503);
  assert.match(await unavailable.text(), /読み込めません/);
  assert.equal(sqliteDb.prepare('SELECT COUNT(*) AS n FROM estimates').get().n, 2);
});

test('困りごとの集計は参考例を除外し、取得上限と超過を区別する', async t => {
  const { db, seed, sqlite } = database(t);
  for (let i=1; i<=1001; i++) seed(i, now);
  sqlite.exec("UPDATE estimates SET kind='参考例' WHERE id='" + id(1) + "'");
  const list = await readEstimateInsights(db);
  assert.equal(list.inputs.length, 1000);
  assert.equal(list.truncated, false);
  seed(1002, now);
  const summary = await readEstimateInsights(db);
  assert.equal(summary.truncated, true);
  assert.deepEqual(summary.demand.map(row => row.total), [1001]);
});

test('短縮希望と負担は別に記録し、分類別集計から該当する保存内容だけを開く', async t => {
  const {db, sqlite} = database(t);
  for (let n=1; n<=5; n++) {
    const body = sample(n);
    const {flow, jobs} = body.input;
    jobs.push({...jobs[0], detail:'伝票の転記 <例>'});
    if (n !== 5) flow.target = n === 3 ? 0 : 2;
    if (n === 2) flow.method = 'measured';
    if (n === 4) flow.target = 1;
    save(sqlite, body, n === 4 ? cutoff - 1 : now);
  }
  const summary = await readEstimateInsights(db);
  assert.equal(summary.inputs.length, 4);
  assert.equal(summary.demand.find(row => row.task === null).total, 2);
  assert.equal(summary.demand.find(row => row.kind === '実測入力').total, 1);
  const page = await read(db,'target=A&id='+id(1));
  assert.equal(page.total, 2);
  const data = JSON.parse(page.selected.conditions);
  assert.equal(data.flow.focus, 1);
  assert.equal(data.flow.target, 2);
  assert.equal(data.jobs[1].detail, '伝票の転記 <例>');
  assert.equal((await read(db,'target=A&kind=実測入力')).rows.length, 1);
  assert.equal((await read(db,'target=A&id='+id(3))).selected, null);
  assert.equal((await read(db,'target=D06')).total, 0);
  assert.equal((await read(db,'target=constructor')).target, null);
});

test('全1〜10工程で重複作業と未回答を含む全選択位置を、1保存につき1回だけ数える', async t => {
  const {db, sqlite} = database(t);
  const tasks = ['A01','A01','B11','D06','B11','D06','D06','C02','A01','D06'];
  const expected = new Map();
  let n = 0;
  for (let length = 1; length <= tasks.length; length++) {
    for (let target = 0; target <= length; target++) {
      const body = sample(++n);
      body.input.jobs = tasks.slice(0,length).map(task => ({
        task, count:12, before:2, after:1,
      }));
      body.input.flow.target = target;
      save(sqlite, body);
      const code = tasks[target-1] ?? null;
      expected.set(code, (expected.get(code) ?? 0) + 1);
    }
  }
  const {demand} = await readEstimateInsights(db);
  assert.deepEqual(new Map(demand.map(row => [row.task,row.total])), expected);
  assert.equal(expected.get(null), 10);
  for (const [code,total] of expected) {
    if (!code) continue;
    const page = await read(db, 'target='+code);
    assert.equal(page.total, total);
    for (const row of page.rows) {
      const input = JSON.parse(row.conditions);
      assert.equal(input.jobs[input.flow.target - 1].task, code);
    }
  }
});

test('専用ローカル版の既存記録を保持し、共通管理画面で新旧の保存区分を併せて読む', async t => {
  const folder = mkdtempSync(join(tmpdir(), 'local-estimate-'));
  const previous = process.env.ESTIMATE_DIR;
  const originalFetch = globalThis.fetch;
  process.env.ESTIMATE_DIR = folder;
  t.after(() => {
    if (previous === undefined) delete process.env.ESTIMATE_DIR;
    else process.env.ESTIMATE_DIR = previous;
    globalThis.fetch = originalFetch;
    rmSync(folder, {recursive:true, force:true});
  });
  const { estimateFile, openEstimates, previewAdmin } = await import('./local-estimates.mjs');
  const old = new DatabaseSync(estimateFile);
  old.exec('CREATE TABLE estimates (id TEXT PRIMARY KEY, created INTEGER, version INTEGER, conditions TEXT, result TEXT)');
  const row = sample();
  const conditions = JSON.stringify(row.input);
  const result = JSON.stringify(estimate(row.input));
  old.prepare('INSERT INTO estimates VALUES (?, ?, ?, ?, ?)').run(row.id, Date.now(), version, conditions, result);
  old.close();
  const db = openEstimates();
  t.after(() => db.close());
  assert.deepEqual({...db.prepare('SELECT kind,conditions,result FROM estimates').get()}, {kind:'試算',conditions,result});
  assert.equal(db.prepare('SELECT retention FROM estimates').get().retention, '90d');
  save(db, {...sample(2), retention:'indefinite'}, Date.now() - 365*86400000);
  assert.equal(visibleEstimates(db).length, 2);
  const url = new URL(origin + '/admin/analytics/?view=estimates');
  const page = await previewAdmin(url);
  assert.equal(page.status, 200);
  const text = await page.text();
  assert.match(text, new RegExp(row.id));
  assert.match(text, new RegExp(id(2)));
  assert.equal((await previewAdmin(new URL(origin + '/admin/analytics/?view=overview'))).status, 200);
});

test('空のDBからの開始と移行失敗時のロールバック', async t => {
  const { migrateEstimates } = await import('./local-estimates.mjs');
  const fresh = new DatabaseSync(':memory:');
  t.after(() => fresh.close());
  migrateEstimates(fresh);
  assert.equal(fresh.prepare('SELECT COUNT(*) AS n FROM estimates').get().n, 0);
  // 新旧どちらのローカル記録も、再度開いた際に保存区分を書き換えない。
  fresh.exec(schema);
  migrateEstimates(fresh);
  assert.equal(fresh.prepare("SELECT COUNT(*) AS n FROM pragma_table_info('estimates') WHERE name='retention'").get().n,1);
  const legacy = new DatabaseSync(':memory:');
  t.after(() => legacy.close());
  legacy.exec('CREATE TABLE estimates (id TEXT PRIMARY KEY, conditions TEXT)');
  legacy.prepare('INSERT INTO estimates VALUES (?, ?)').run('old', 'invalid');
  assert.throws(() => migrateEstimates(legacy), SyntaxError);
  assert.deepEqual(legacy.prepare('PRAGMA table_info(estimates)').all().map(field=>field.name), ['id','conditions']);
  assert.equal(legacy.prepare('SELECT conditions FROM estimates').get().conditions, 'invalid');
});
