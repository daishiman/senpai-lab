import test from 'node:test';
import assert from 'node:assert/strict';
import { gzipSync } from 'node:zlib';
import { DatabaseSync } from 'node:sqlite';
import { loadHourlyTraffic, renderHourlyTraffic } from './hourly-traffic.mjs';
import monitoring from '../../knowledge/monitoring/catalog.json' with { type: 'json' };

const origin = 'https://senpai-lab.com';
const hour = time => `2026-12-22T${time}:00:00+09:00`;
const row = (time, path, views) => [[hour(time), path], [views, 10, 1]];
const report = (rows = [row('11', '/', 987654), row('13', '/services', 3), row('14', '/services/', 2)]) => ({
  status: 'ok', dimensions: ['dateHour', 'pagePath'],
  metrics: ['screenPageViews', 'userEngagementDuration', 'scrolledUsers'],
  timezone: 'Asia/Tokyo', state: 'provisional', start: '2026-12-20', end: '2026-12-22', rows,
});
const record = (pages = report()) => ({origin, checked_at: '2026-12-22T15:05:00+09:00', reports: {pages}});
const encode = value => JSON.stringify({encoding: 'gzip+base64', body: gzipSync(JSON.stringify(value)).toString('base64')});
const stored = value => ({record_key: value.checked_at, updated_at: value.checked_at, payload_json: encode(value)});
function envFor(value = record(), inspect = () => {}) {
  return {ANALYTICS_HISTORY_DB: {prepare(sql) {
    inspect(sql);
    return {first: async () => value === null ? null : stored(value)};
  }}};
}
const catalog = new Map([['/', 'トップページ'], ['/services/', 'サービス一覧'], ['/contact/', 'ご相談']]);

test('最新1件の取得済み安全時間帯だけを集計し、混在値や他レポートは返さない', async () => {
  const source = record();
  source.reports.traffic = {rows: [['本人を含む', 777777]]};
  source.private = '返してはいけない情報';
  const value = await loadHourlyTraffic(envFor(source, sql => {
    assert.match(sql, /kind\s*=\s*'hourly_analytics'/);
    assert.match(sql, /ORDER BY record_key DESC LIMIT 1/);
  }));
  assert.equal(value.status, 'ok');
  assert.equal(value.views, 5);
  assert.equal(value.provisional, true);
  assert.equal(value.separate_from_daily, true);
  assert.equal(value.from, monitoring.ga4_hourly_policy.from);
  assert.equal(value.comparison_from, monitoring.ga4_comparison_policy.from);
  assert.equal(value.checked_at, source.checked_at);
  assert.equal(value.reached_at, hour('14'));
  assert.deepEqual(value.pages, [{path: '/services/', views: 5, first_hour: hour('13'), last_hour: hour('14'), observed_hours: 2}]);
  assert.doesNotMatch(JSON.stringify(value), /987654|777777|返してはいけない|userEngagementDuration/);
  const html = renderHourlyTraffic(value, catalog);
  assert.match(html, /ページ閲覧速報/);
  assert.match(html, /サービス一覧/);
  assert.match(html, /https:\/\/senpai-lab\.com\/services\//);
  assert.match(html, /日次確定比較.*加算しません/);
  assert.match(html, /<caption/);
  assert.match(html, /scope="col"/);
  assert.match(html, /tabindex="0"/);
});

test('13時以降の行なしと、実測された0を区別する', async () => {
  const pending = await loadHourlyTraffic(envFor(record(report([row('11', '/', 987654)]))));
  assert.equal(pending.status, 'unreflected');
  assert.equal(pending.views, null);
  assert.deepEqual(pending.pages, []);
  assert.equal(pending.reached_at, hour('11'));
  assert.match(renderHourlyTraffic(pending, catalog), /未反映/);
  assert.match(renderHourlyTraffic(pending, catalog), /ゼロアクセスとは断定できません/);
  const empty = await loadHourlyTraffic(envFor(record({...report([]), status: 'no_rows'})));
  assert.equal(empty.status, 'unreflected');
  assert.equal(empty.reached_at, null);
  const zero = await loadHourlyTraffic(envFor(record(report([row('13', '/', 0)]))));
  assert.equal(zero.status, 'ok');
  assert.equal(zero.views, 0);
  assert.match(renderHourlyTraffic(zero, catalog), /実測0/);
});

test('旧ルート相当の引数省略・DB未設定・初回待ち・取得障害を区別し、機密の例外本文を出さない', async () => {
  for (const env of [undefined, {}, {ANALYTICS_HISTORY_DB: {}}, {ANALYTICS_HISTORY_DB: {prepare: true}}]) {
    assert.equal((await loadHourlyTraffic(env)).status, 'not_configured');
  }
  assert.equal((await loadHourlyTraffic(envFor(null))).status, 'pending');
  const failed = await loadHourlyTraffic({ANALYTICS_HISTORY_DB: {prepare() {throw Error('機密の接続情報');}}});
  assert.equal(failed.status, 'unavailable');
  assert.deepEqual(failed.pages, []);
  assert.equal(failed.views, null);
  assert.doesNotMatch(JSON.stringify(failed), /機密/);
  assert.match(renderHourlyTraffic(failed, catalog), /取得失敗/);
  assert.match(renderHourlyTraffic(), /初回取得を待っています/);
  assert.match(renderHourlyTraffic({status: '<script>'}), /初回取得を待っています/);
  assert.match(renderHourlyTraffic(await loadHourlyTraffic()), /未設定/);
});

test('割当量による制限・部分取得・API未設定・API障害では未取得を0にしない', async () => {
  for (const [sourceStatus, expected] of [['quota_wait', 'limited'], ['not_configured', 'not_configured'], ['unavailable', 'unavailable']]) {
    const value = await loadHourlyTraffic(envFor(record({status: sourceStatus, detail: '返してはいけない機密', rows: [row('13', '/', 888888)]})));
    assert.equal(value.status, expected);
    assert.equal(value.views, null);
    assert.deepEqual(value.pages, []);
    assert.doesNotMatch(JSON.stringify(value), /888888|返してはいけない/);
    assert.doesNotMatch(renderHourlyTraffic(value, catalog), />実測0<\/td>/);
  }
  const partial = await loadHourlyTraffic(envFor(record({...report([row('13', '/', 2)]), status: 'limited'})));
  assert.equal(partial.views, 2);
  assert.equal(partial.status, 'limited');
  assert.match(renderHourlyTraffic(partial, catalog), /取得制限/);
  const empty = await loadHourlyTraffic(envFor(record({...report([]), status: 'limited'})));
  assert.equal(empty.views, null);
  assert.match(renderHourlyTraffic(empty, catalog), /ゼロアクセスとは断定できません/);
});

test('圧縮済み・展開後の上限、不正base64・gzip・UTF-8・JSONを安全に拒否する', async () => {
  const packet = bytes => JSON.stringify({encoding: 'gzip+base64', body: bytes.toString('base64')});
  const compressed = gzipSync(JSON.stringify(record()));
  const corrupt = Buffer.from(compressed); corrupt[corrupt.length - 8] ^= 1;
  const invalidPayloads = [null, {}, 'x'.repeat(250101), '{', 'null', '[]',
    JSON.stringify({encoding: 'other', body: 'AAAA'}),
    JSON.stringify({encoding: 'gzip+base64', body: ''}),
    JSON.stringify({encoding: 'gzip+base64', body: 2}),
    JSON.stringify({encoding: 'gzip+base64', body: 'A'.repeat(250004)}),
    JSON.stringify({encoding: 'gzip+base64', body: '###='}),
    JSON.stringify({encoding: 'gzip+base64', body: 'AB=='}),
    packet(Buffer.from('gzipではない')), packet(compressed.subarray(0, -6)), packet(corrupt),
    packet(gzipSync(Buffer.from([0xff]))), packet(gzipSync('JSONではない')),
    packet(gzipSync(' '.repeat(2_000_001))),
    encode(null), encode([]), encode({origin, checked_at: '不正', reports: {}}),
  ];
  for (const payload_json of invalidPayloads) {
    const value = await loadHourlyTraffic({ANALYTICS_HISTORY_DB: {prepare: () => ({first: async () => ({...stored(record()), payload_json})})}});
    assert.equal(value.status, 'unavailable');
    assert.equal(value.views, null);
    assert.deepEqual(value.pages, []);
  }
});

test('実際の履歴テーブルでは同期順ではなく最新観測1件を読み、重複加算しない', async t => {
  const db = new DatabaseSync(':memory:');
  t.after(() => db.close());
  t.mock.method(globalThis, 'fetch', () => {throw Error('外部呼出しは禁止');});
  db.exec('CREATE TABLE monitor_snapshots(kind TEXT, record_key TEXT, payload_json TEXT, updated_at TEXT, PRIMARY KEY(kind, record_key))');
  const insert = db.prepare('INSERT INTO monitor_snapshots VALUES(?,?,?,?)');
  const old = record(report([row('13', '/', 999999)]));
  old.checked_at = '2026-12-22T14:00:00+09:00';
  insert.run('hourly_analytics', old.checked_at, encode(old), '2026-12-22T23:00:00+09:00');
  const latest = record(report([row('13', '/', 2)]));
  insert.run('hourly_analytics', latest.checked_at, encode(latest), latest.checked_at);
  insert.run('cloudflare_health', '2026-12-22T23:00:00+09:00', '他の観測', '2026-12-22T23:00:00+09:00');
  const env = {ANALYTICS_HISTORY_DB: {prepare: sql => ({first: async () => db.prepare(sql).get()})}};
  const first = await loadHourlyTraffic(env);
  assert.equal(first.views, 2);
  assert.equal(first.checked_at, latest.checked_at);
  assert.deepEqual(await loadHourlyTraffic(env), first);
  assert.equal(db.prepare('SELECT COUNT(*) AS n FROM monitor_snapshots').get().n, 3);
});

test('他サイト・時刻の不整合・報告の項目違い・不正指標は値を一切返さない', async () => {
  const mutations = [
    r => {r.origin = 'https://other.invalid';},
    r => {r.checked_at = '2026-12-22T15:05:00Z';},
    r => {r.checked_at = '2026-02-30T15:05:00+09:00';},
    r => {r.reports = [];}, r => {r.reports.pages = null;},
    r => {r.reports.pages.status = 'unknown';},
    r => {r.reports.pages.timezone = 'UTC';}, r => {delete r.reports.pages.state;},
    r => {r.reports.pages.dimensions.reverse();}, r => {r.reports.pages.metrics.reverse();},
    r => {r.reports.pages.rows = {};},
    r => {r.reports.pages.status = 'no_rows';},
    r => {r.reports.pages.start = '2026-02-30';},
    r => {r.reports.pages.end = '2026-12-32';},
    r => {r.reports.pages.start = '2026-12-23';},
    r => {r.reports.pages.end = '2026-12-23';},
    r => {r.reports.pages.rows.push(row('13', '/', 2), row('13', '/', 2));},
    ...[null, [], [[], []], [[hour('13'), '/'], [1]], [[hour('13')], [1, 1, 1]],
      [['2026-12-22T13:30:00+09:00', '/'], [1, 1, 1]],
      [['2026-12-22T16:00:00+09:00', '/'], [1, 1, 1]],
      [['2026-12-19T13:00:00+09:00', '/'], [1, 1, 1]],
      [['2026-12-23T13:00:00+09:00', '/'], [1, 1, 1]],
      ...[-1, 1.1, '1', null, Number.MAX_SAFE_INTEGER + 1].map(n => [[hour('13'), '/'], [n, 1, 1]]),
      ...[-1, '1', null].map(n => [[hour('13'), '/'], [1, n, 1]]),
      [[hour('13'), '/'], [1, 1, -1]],
    ].map(bad => r => {r.reports.pages.rows = [bad];}),
  ];
  for (const mutate of mutations) {
    const source = record(); mutate(source);
    const value = await loadHourlyTraffic(envFor(source));
    assert.equal(value.status, 'unavailable');
    assert.equal(value.views, null);
    assert.deepEqual(value.pages, []);
  }
  for (const overrides of [{record_key: '別の観測'}, {updated_at: '不正'}]) {
    const value = await loadHourlyTraffic({ANALYTICS_HISTORY_DB: {prepare: () => ({first: async () => ({...stored(record()), ...overrides})})}});
    assert.equal(value.status, 'unavailable');
  }
});

test('除外開始前の対象外パスが最新の閲覧速報を妨げない', async () => {
  const value = await loadHourlyTraffic(envFor(record(report([row('11', '/過去:対象外/', 999999), row('13', '/', 2)]))));
  assert.equal(value.status, 'ok');
  assert.equal(value.views, 2);
  assert.deepEqual(value.pages.map(page => page.path), ['/']);
  assert.doesNotMatch(JSON.stringify(value), /999999|対象外/);
});

test('管理用・外部・クエリ・符号化された危険なパスを拒否し、対象外の行を集計しない', async () => {
  const invalid = [null, '', 'x'.repeat(2049), 'https://evil.invalid/', '//evil.invalid/', '/a//b/',
    '/api/', '/admin', '/ADMIN/', '/%61dmin/', '/a?email=個人', '/a#個人', '/a\\b',
    '/a%2fb/', '/a%5cb/', '/a%3fb/', '/a%23b/', '/%252f/', '/a%00/', '/a%ZZ/',
    '/../b/', '/%2e/b/', '/a b/', '/<script>/', '/a"/', '/a`/', '/a:123/'];
  for (const path of invalid) {
    const value = await loadHourlyTraffic(envFor(record(report([row('13', path, 999999)]))));
    assert.equal(value.status, 'unavailable');
    assert.equal(value.views, null);
    assert.doesNotMatch(JSON.stringify(value), /999999|個人/);
  }
  const excluded = await loadHourlyTraffic(envFor(record(report([row('13', '(対象外)', 999999)]))));
  assert.equal(excluded.status, 'unreflected');
  assert.equal(excluded.views, null);
  assert.doesNotMatch(JSON.stringify(excluded), /999999/);
});

test('伏せ字・対象外の行が同じ時間帯に複数あっても、特定できるページの速報を止めない', async () => {
  const hidden = ['/articles/:redacted/', '/articles/:redacted/', '/:redacted/', '/:redacted/', '(対象外)', '(対象外)'];
  const value = await loadHourlyTraffic(envFor(record(report([
    ...hidden.map(path => row('13', path, 999999)), row('13', '/', 2)]))));
  assert.equal(value.status, 'ok');
  assert.equal(value.views, 2);
  assert.deepEqual(value.pages.map(page => page.path), ['/']);
  assert.doesNotMatch(JSON.stringify(value), /999999|redacted/);
  // 伏せ字を含んでいても、危険なパスや不正な指標は従来どおり全体を拒否する。
  for (const bad of [row('13', '/admin/:redacted/', 1), row('13', '/a:123/:redacted/', 1), row('13', '/a:redacted/', 1),
    row('13', '//:redacted/', 1), row('13', '/:redacted/', -1)]) {
    assert.equal((await loadHourlyTraffic(envFor(record(report([bad]))))).status, 'unavailable');
  }
});

test('時間境界・行の順序・取得範囲を正しく扱い、日次や別スナップショットへ足さない', async () => {
  const source = record(report([row('14', '/', 2), row('12', '/', 999999), row('13', '/', 1)]));
  const value = await loadHourlyTraffic(envFor(source));
  assert.equal(value.views, 3);
  assert.equal(value.pages[0].first_hour, hour('13'));
  assert.equal(value.pages[0].last_hour, hour('14'));
  assert.equal(value.pages[0].observed_hours, 2);
  assert.equal((await loadHourlyTraffic(envFor(source))).views, 3);
  const later = record(report([[['2026-12-25T10:00:00+09:00', '/'], [2, 1, 1]]]));
  later.checked_at = '2026-12-25T12:00:00+09:00';
  later.reports.pages.start = '2026-12-23'; later.reports.pages.end = '2026-12-25';
  const recent = await loadHourlyTraffic(envFor(later));
  assert.equal(recent.from, '2026-12-23T00:00:00+09:00');
  assert.match(renderHourlyTraffic(recent, catalog), /今回の取得範囲：2026-12-23 00:00 JST/);
  const overflow = await loadHourlyTraffic(envFor(record(report([row('13', '/', Number.MAX_SAFE_INTEGER), row('14', '/', 1)]))));
  assert.equal(overflow.status, 'unavailable');
});

test('API行上限への到達は制限として扱い、超過データは拒否する', async () => {
  const rows = Array.from({length: 5000}, (_, i) => row('13', `/page-${i}/`, 1));
  const limited = await loadHourlyTraffic(envFor(record(report(rows))));
  assert.equal(limited.status, 'limited');
  assert.equal(limited.views, 5000);
  assert.equal((await loadHourlyTraffic(envFor(record(report([...rows, row('13', '/extra/', 1)]))))).status, 'unavailable');
});

test('描画は公開カタログの名称・URLだけを利用し、不正な値・HTMLを出さない', async () => {
  const value = await loadHourlyTraffic(envFor(record(report([row('13', '/', 2), row('13', '/非公開/', 999999)]))));
  const names = new Map([...catalog, ['/unsafe?email=個人', '危険なリンク'], ['/404/', '404ページ'], ['/null/', null],
    ['/empty/', ''], ['/script/', '<script>名称</script>']]);
  const html = renderHourlyTraffic(value, names);
  assert.match(html, /&lt;script&gt;名称&lt;\/script&gt;/);
  assert.doesNotMatch(html, /<script>|非公開|999999|危険なリンク|個人|404ページ/);
  assert.match(renderHourlyTraffic(value), /公開版のページ一覧を取得できません/);
  const badPages = [null, {path: '/', views: -1}, {path: '/', views: 1, first_hour: hour('12'), last_hour: hour('13')},
    {path: '/', views: 1, first_hour: hour('14'), last_hour: hour('13')},
    {path: '/', views: 1, first_hour: hour('13'), last_hour: hour('16')}];
  assert.doesNotMatch(renderHourlyTraffic({...value, pages: badPages}, catalog), />実測0<\/td>/);
  assert.doesNotMatch(renderHourlyTraffic({...value, pages: {}}, catalog), />実測0<\/td>/);
  assert.doesNotMatch(renderHourlyTraffic({...value, checked_at: '<script>'}, catalog), /<script>/);
});

test('安全な開始時刻の設定が不正なら読み込みも描画も停止する', async () => {
  const original = {...monitoring.ga4_hourly_policy};
  for (const overrides of [{origin: 'https://evil.invalid'}, {timezone: 'UTC'}, {from: '不正'},
    {self_exclusion_verified_at: '不正'}, {self_exclusion_verified_at: hour('14')}]) {
    try {
      Object.assign(monitoring.ga4_hourly_policy, overrides);
      const value = await loadHourlyTraffic(envFor());
      assert.equal(value.reason, 'invalid_policy');
      assert.equal(value.views, null);
      assert.match(renderHourlyTraffic(value, catalog), /取得に失敗/);
    } finally { Object.assign(monitoring.ga4_hourly_policy, original); }
  }
});
