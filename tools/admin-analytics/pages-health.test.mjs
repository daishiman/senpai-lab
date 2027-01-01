import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { loadPagesHealth, noteAdminScreen, renderPagesHealth } from './pages-health.mjs';
import { loadOperationHistory, renderOperationHistory } from './operation-history.mjs';
import { onRequest } from '../../functions/admin/analytics.js';
import { fetchKeys, mockEnv, request } from './fixture.mjs';

const now = Date.parse('2027-01-01T01:00:00Z');
const ray = '0123456789abcdef-KIX';
const at = '2027-01-01T00:18:00Z';
const event = { at, status: 'exceededResources', requests: 3, errors: 3, cpu_us: 89367, screens: {improvements: ray} };
const sample = { start: '2026-12-31T18:50:00Z', end: '2027-01-01T00:50:00Z', requests: 600, errors: 3, cpu_us: 12340, incidents: [event] };
function fixture(t) {
  const db = new DatabaseSync(':memory:');
  t.after(() => db.close());
  db.exec(readFileSync(new URL('../../migrations/analytics/0001_analytics_history.sql', import.meta.url),'utf8'));
  return {
    prepare(sql) {
      const stmt = db.prepare(sql.replace(/\?[1-4]/g, '?'));
      return {
        bind: (...params) => ({ run: async () => stmt.run(...params) }),
        first: async () => stmt.get() ?? null,
        run: (...params) => stmt.run(...params),
        all: () => stmt.all(),
      };
    },
  };
}

test('6時間の固定枠は画面ごとに最初の値のみを残し、認証情報・入力文字列を除外する', async t => {
  const db = fixture(t);
  const read = () => db.prepare("SELECT * FROM monitor_snapshots WHERE kind='admin_screen'").all();
  await noteAdminScreen(db, 'improvements', ray, now);
  await noteAdminScreen(db, 'improvements', 'f'.repeat(16), now + 1);
  await noteAdminScreen(db, 'system', 'private@example.com', now);
  await noteAdminScreen(db, 'unknown<script>', ray, now);
  await noteAdminScreen(null, 'people', ray, now);
  assert.deepEqual(JSON.parse(read()[0].payload_json), { improvements: ray, system: '' });
  const minute = 60_000;
  for (let i=1; i<=360; i++) await noteAdminScreen(db, 'people', null, now+i*minute);
  await noteAdminScreen(db, 'improvements', ray, now);
  assert.equal(read().length, 360);
  assert.ok(read().every(row => row.payload_json === '{"people":""}'));
});

test('管理者のGETだけが記録対象で、照合用DBが停止しても表示できる', async t => {
  const original = globalThis.fetch;
  t.after(() => { globalThis.fetch = original; });
  globalThis.fetch = fetchKeys;
  const tasks = [];
  const env = { ...mockEnv, ANALYTICS_HISTORY_DB: { prepare() { throw Error('private'); } } };
  const handle = req => onRequest({ request: req, env, waitUntil(p) { tasks.push(p); } });
  const url = 'https://senpai-lab.com/admin/analytics/?view=improvements';
  const rejected = await handle(new Request(url));
  assert.equal(rejected.status, 403);
  assert.equal(tasks.length, 0);
  const authorized = await request({}, {}, url);
  await handle(new Request(authorized, {method:'HEAD'}));
  assert.equal(tasks.length, 0);
  const res = await handle(await request({}, {}, url));
  assert.equal(res.status, 200);
  assert.equal(tasks.length, 1);
  await Promise.all(tasks);
  assert.doesNotMatch(await res.text(), /private/);
});

test('稼働状況に日時・件数・CPU時間・画面の候補を表示し、古い履歴と不正な入力を除外する', async t => {
  const db = fixture(t);
  const put = data => db.prepare("INSERT OR REPLACE INTO monitor_snapshots VALUES('pages_health','production',?,?)").run(JSON.stringify(data), at);
  assert.match(renderPagesHealth(await loadPagesHealth(db)), /初回集計/);
  assert.match(renderPagesHealth(await loadPagesHealth({})), /読み込めません/);
  for (const invalid of [null, { ...sample, end: 'bad' }, { ...sample, incidents: {} }, { ...sample, incidents: Array(41).fill(event) },
    { ...sample, incidents: [{ ...event, at: 'bad' }] }, { ...sample, incidents: [{ ...event, status: 1 }] },
    { ...sample, errors: 900 }, { ...sample, cpu_us: -1 }]) {
    put(invalid);
    assert.equal((await loadPagesHealth(db)).status, 'unavailable');
  }
  put(sample);
  const ready = await loadPagesHealth(db);
  const html = renderPagesHealth(ready, now);
  for (const expected of ['09:18','リソース上限超過','89.37','12.34','改善の記録',ray,'候補','3件']) assert.ok(html.includes(expected), expected);
  assert.doesNotMatch(html,/集計が遅れ/);
  const env = { ANALYTICS_HISTORY_DB: db };
  assert.match(renderOperationHistory(await loadOperationHistory(env)), /本番の処理負荷/);
  assert.match(renderPagesHealth(ready, now + 3 * 3600000), /集計が遅れ/);
  assert.doesNotMatch(renderPagesHealth(ready, now + 31 * 86400000), /リソース上限超過/);
  const other = {...sample, limited: true, cpu_us:null, incidents:[
    { ...event, status:'exception', cpu_us:null, screens:{contacts:'<script>',unknown:'private'} },
    { ...event, status:'<script>', screens:null }]};
  put(other);
  const extra = renderPagesHealth(await loadPagesHealth(db), now);
  assert.match(extra,/保存件数に上限/);
  assert.match(extra,/問い合わせ/);
  assert.match(extra,/未取得/);
  assert.doesNotMatch(extra,/<script>|private/);
  put({...sample,incidents:[], errors:0});
  assert.match(renderPagesHealth(await loadPagesHealth(db), now), /保存中のエラー記録はありません/);
});
