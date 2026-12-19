import test from 'node:test';
import assert from 'node:assert/strict';
import { isAdministrator } from './access.mjs';
import { adminDashboard, dashboard } from './dashboard.mjs';
import { average, badge, delta, lineChart, meter, rankedBars, shortDate, sparkline } from './charts.mjs';
import { onRequest } from '../../functions/admin/analytics.js';
import { fixtureEnv, fetchKeys, mockEnv, now, request, snapshot, snapshotV2 } from './fixture.mjs';

test('許可された管理者の署名付きトークンのみ受け入れる', async () => {
  assert.equal(await isAdministrator(await request(), fixtureEnv, fetchKeys), true);
  for (const claims of [
    { aud: ['other-app'] }, { iss: 'https://other.cloudflareaccess.com' },
    { exp: now() - 1 }, { iat: now() + 3600 }, { nbf: now() + 1_000 },
    { email: 'other@example.invalid' }, { type: 'org' }, { email: null }, { exp: undefined },
  ]) assert.equal(await isAdministrator(await request(claims), fixtureEnv, fetchKeys), false);
  for (const metadata of [{ alg: 'none' }, { kid: 'bad-key' }, { alg: 'HS256' }]) {
    assert.equal(await isAdministrator(await request({}, metadata), fixtureEnv, fetchKeys), false);
  }
  const valid = await request();
  const token = valid.headers.get('Cf-Access-Jwt-Assertion');
  const parts = token.split('.');
  parts[2] = (parts[2][0] === 'A' ? 'B' : 'A') + parts[2].slice(1);
  assert.equal(await isAdministrator(new Request(valid.url, { headers: { 'Cf-Access-Jwt-Assertion': parts.join('.') } }), fixtureEnv, fetchKeys), false);
  assert.equal(await isAdministrator(await request({}, {}, 'https://senpai.pages.dev/admin/analytics/'), fixtureEnv, fetchKeys), false);
  assert.equal(await isAdministrator(new Request(valid.url), fixtureEnv, fetchKeys), false);
  for (const env of [{}, { ...fixtureEnv, ADMIN_EMAILS: '*' }, { ...fixtureEnv, ADMIN_ACCESS_ISSUER: 'https://invalid.com' }]) {
    assert.equal(await isAdministrator(valid, env, fetchKeys), false);
  }
  assert.equal(await isAdministrator(valid, fixtureEnv, async () => { throw new Error('offline'); }), false);
  assert.equal(await isAdministrator(valid, fixtureEnv, async () => new Response(null, { status: 502 })), false);
});

test('匿名・非管理者はKVを読み込まず、キャッシュと検索掲載を拒否する', async () => {
  const env = { ...mockEnv, ADMIN_ANALYTICS: { get() { assert.fail('未認証でKV読み取り'); } } };
  for (const request of [new Request('https://senpai-lab.com/admin/analytics/'), new Request('https://senpai-lab.com/admin/analytics/', { headers: { 'Cf-Access-Authenticated-User-Email': fixtureEnv.ADMIN_EMAILS } })]) {
    const response = await onRequest({ request, env });
    assert.equal(response.status, 403);
    assert.match(response.headers.get('Cache-Control'), /no-store/);
    assert.match(response.headers.get('X-Robots-Tag'), /noindex/);
    assert.match(await response.text(), /管理者専用/);
  }
  const response = await onRequest({ request: new Request('https://senpai-lab.com/admin/analytics/', { method: 'POST' }), env });
  assert.equal(response.status, 405);
});

test('認証済み管理者のダッシュボードと未接続・障害表示', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = fetchKeys;
  try {
    const req = await request();
    const result = await onRequest({ request: req, env: mockEnv });
    assert.equal(result.status, 200);
    assert.match(result.headers.get('Content-Security-Policy'), /default-src 'none'/);
    assert.match(result.headers.get('Cache-Control'), /private, no-store/);
    const html = await result.text();
    assert.match(html, /今日の要点/);
    assert.match(html, /直近7日の成果/);
    assert.match(html, /aria-current="page"/);
    assert.ok(!html.includes('入口ページ別の流入元'), '概要に詳細分析を並べない');
    const pages = {
      traffic: ['どのページに人が集まっているか', 'google / organic', '入口ページ別の流入元', '&lt;img src=x'],
      reach: ['認知から相談までの観測値', '発信媒体の到達範囲'],
      search: ['検索語と訪問先', 'AI 構築', '&lt;script&gt;private&lt;/script&gt;'],
      trend: ['過去の推移', 'セッションの推移', '期間合計'],
      destinations: ['実際にクリックされた遷移先', '現在の遷移先設定'],
      actions: ['次の施策', 'AIの見立て（推論・未検証）'],
      aio: ['Search Console（生成AI面）'],
      audience: ['訪問者の利用状況'],
      contacts: ['問い合わせ'], people: ['顧客'], system: ['稼働状況', '履歴データベース'],
    };
    for (const [page, words] of Object.entries(pages)) {
      const selected = await onRequest({ request: await request({}, {}, `https://senpai-lab.com/admin/analytics/?view=${page}`), env: mockEnv });
      assert.equal(selected.status, 200, page);
      const content = await selected.text();
      for (const word of words) assert.ok(content.includes(word), `${page}: ${word}`);
      assert.ok(!content.includes('<img src=x'));
      assert.ok(!content.includes('<script>private</script>'));
    }
    const empty = await onRequest({ request: req, env: { ...mockEnv, ADMIN_ANALYTICS: { get: async () => null } } });
    assert.match(await empty.text(), /初回の日次集計/);
    const failure = await onRequest({ request: req, env: { ...mockEnv, ADMIN_ANALYTICS: { get: async () => { throw Error('private error'); } } } });
    assert.equal(failure.status, 503);
    assert.ok(!(await failure.text()).includes('private error'));
    const missing = await onRequest({ request: req, env: fixtureEnv });
    assert.equal(missing.status, 503);
    const nested = await onRequest({ request: await request({}, {}, 'https://senpai-lab.com/admin/analytics/other'), env: mockEnv });
    assert.equal(nested.status, 404);
    const head = await onRequest({ request: new Request(req.url, { method: 'HEAD', headers: req.headers }), env: mockEnv });
    assert.equal(head.status, 200);
    assert.equal(await head.text(), '');
  } finally {
    globalThis.fetch = original;
  }
});

test('欠測をゼロと見せず、接続準備と古い集計を伝える', () => {
  const input = structuredClone(snapshot);
  input.scopes.ga4.missing = Array(7).fill('2026-12-01');
  input.collection_failed = true;
  const html = dashboard(input);
  assert.match(html, /0\/7日取得/);
  assert.match(html, /<strong>—<\/strong>/);
  assert.match(html, /最新の集計を確認できていません/);
  assert.match(dashboard({ ...input, configured: [] }), /初回接続を待っています/);
  assert.throws(() => dashboard({ ...input, origin: 'https://other.invalid' }));
});

test('概要では取得済みの日数と集計終了日が分かり、全欠測はゼロにしない', () => {
  const input = structuredClone(snapshot);
  input.scopes.ga4.missing = Array(7).fill('2026-12-01');
  input.scopes.overall.missing = Array(6).fill('2026-12-01');
  input.scopes.overall.current = {};
  const html = adminDashboard(input);
  assert.match(html, /訪問セッション<\/span><strong class="tile-value">—<\/strong><span class="delta muted">0\/7日取得・比較待ち/);
  assert.match(html, /検索表示<\/span><strong class="tile-value">—<\/strong><span class="delta muted">取得済み・データ行なし/);
  assert.match(html, /検索 \d+\/\d+まで/);
});

test('検索語と流入元は欠測時に変化を算出せず、旧集計も表示する', () => {
  const input = structuredClone(snapshot);
  input.scopes.queries.missing = ['2026-12-15'];
  input.scopes.queries.current['/new/'] = { '未取得の比較対象': [0, 0] };
  const partial = dashboard(input);
  assert.match(partial, /未取得の比較対象/);
  assert.match(partial, /6\/7日取得/);
  delete input.scopes.queries;
  delete input.scopes.ga4.current.attribution_days;
  delete input.scopes.ga4.current.page_sources;
  delete input.scopes.ga4.current.landing_sources;
  delete input.traffic;
  const old = dashboard(input);
  assert.ok(!old.includes('検索語と訪問先'));
  assert.match(old, /集計を待っています/);
});

test('v2は次の施策・AIの見立て・日々の推移を、観測とAI推論を分けて表示する', () => {
  const html = dashboard(snapshotV2);
  for (const text of ['今日の要点', 'いま最優先の施策', '次の施策', '日々の推移', '週ごとの合計', '流入と検索', 'AI検索での引用（AIO）', '記事と本質メッセージ', '改善の記録', '稼働状況', '詳細データ', 'Google Analytics', '検索語と訪問先']) assert.ok(html.includes(text), text);
  assert.ok(html.indexOf('/services/ の検索結果の見出しを見直す') < html.indexOf('週次記事を再開する'));
  assert.match(html, /AIの見立て（推論・未検証）/);
  assert.match(html, /最初の一歩（AIの見立て）/);
  assert.match(html, /今週の重点/);
  assert.match(html, /▲<\/span>\+8（\+20%）/);
  assert.match(html, /\+0\.7pt/);
  assert.match(html, /未取得/);
  assert.match(html, /確定待ち/);
  assert.match(html, /直近7日平均/);
  assert.match(html, /1<small>\/2問/);
  assert.match(html, /\+1\.2pt/);
  assert.match(html, /href="\/articles\/weekly-2026-12-13\/"/);
  assert.ok(!html.includes('../evil'));
  assert.match(html, /id="action-ctr-1a2b3c4d"/);
  assert.match(html, /ほかの施策 2件/);
  for (const raw of ['<script>', '<img src', '<b>相談', '<i>小さく', '<a href=x']) assert.ok(!html.includes(raw), raw);
  assert.ok(html.includes('&lt;script&gt;alert(1)&lt;/script&gt;'));
});

test('v2は欠測・未接続・未分析・不正データでも誤った数値を出さない', () => {
  const input = structuredClone(snapshotV2);
  input.scopes.ga4.previous_missing = ['2026-12-05'];
  input.configured = ['GA4'];
  Object.assign(input.insights, {
    recommendations: [{ id: 'bad id!', title: '識別子が不正', priority: 10, evidence: [] }],
    ai: { status: 'pending', detail: 'AIの自動実行は停止中です' }, aio: { status: 'pending', detail: '初回の観測待ち', questions: [] },
    readings: [], improvements: [], essence: {},
    system: { collection: { exit_code: 1, admin_sync: '失敗' }, release: { status: 'submitted' }, ai_enabled: true, auto_reload_off_confirmed: true },
  });
  input.trend = { days: [] };
  const html = dashboard(input);
  assert.match(html, /比較待ち/);
  assert.match(html, /未接続/);
  assert.match(html, /AIの自動実行は停止中です/);
  assert.match(html, /初回の観測待ち/);
  assert.match(html, /推移の記録を待っています/);
  assert.match(html, /週次記事の記録はまだありません/);
  assert.match(html, /改善の記録はまだありません/);
  assert.match(html, /有効（定額枠の確認後に実行）/);
  assert.match(html, /公開処理済み/);
  assert.ok(!html.includes('id="action-bad'));
  assert.ok(!html.includes('ほかの施策'));
  input.insights.recommendations = [];
  input.insights.aio = { end: '2026-12-14', detail: '', questions: [] };
  input.insights.system = {};
  input.configured = [];
  const empty = dashboard(input);
  assert.match(empty, /現在のデータから優先すべき施策はありません/);
  assert.match(empty, /判定できた質問がありません/);
  assert.match(empty, /記録なし/);
  assert.throws(() => dashboard({ ...snapshotV2, insights: null }));
  assert.throws(() => dashboard({ ...snapshotV2, version: 4 }));
  const legacy = dashboard(snapshot);
  assert.match(legacy, /次回の日次集計から表示されます/);
  assert.ok(!legacy.includes('今日の要点'));
});

test('グラフ部品は欠測を線の途切れにし、表で同じ値を確認できる', () => {
  const chart = lineChart({ title: '<x>', days: ['2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04'], values: [3, null, 5, 7], pendingFrom: '2026-12-03' });
  assert.equal((chart.match(/<path d="M[^"]*" fill="none"/g) ?? []).length, 1);
  assert.match(chart, /<circle cx="[\d.]+" cy="[\d.]+" r="2.5"/);
  assert.match(chart, /12\/2 &lt;x&gt; 未取得/);
  assert.match(chart, /<details class="table-view">/);
  assert.match(lineChart({ title: '空', days: ['2026-12-01'], values: [null] }), /取得済みのデータがありません/);
  assert.match(rankedBars([]), /取得済みのデータがありません/);
  assert.ok(!rankedBars([{ label: 'a', value: 3, previous: null }]).includes('legend'));
  assert.match(meter(Number.NaN, 0, 'x'), /width:0.0%/);
  assert.match(meter(12, 10, 'x'), /width:100.0%/);
  assert.match(delta(5, 5, true), /＝/);
  assert.match(delta(3, 0, true), /▲<\/span>\+3<small>/);
  assert.match(delta(2, 4, true), /▼<\/span>-2（-50%）/);
  assert.match(sparkline([null, 4, null], 's'), /<circle/);
  assert.equal(average([null, null]), null);
  assert.equal(shortDate('bad'), '');
  assert.match(badge('unknown', 'x'), /–/);
});

test('生成AI面の空応答・明示ゼロ・Google手動観測を区別する', () => {
  const input = structuredClone(snapshotV2);
  input.scopes.overall.current = {};
  input.scopes.overall.no_data = ['2026-12-15'];
  input.scopes.overall.previous_no_data = ['2026-12-08'];
  input.scopes.generativeAi.current = {};
  input.scopes.generativeAi.no_data = ['2026-12-15'];
  input.insights.aio = { end: '2026-12-19', questions: [], search_visibility:{date:'2026-12-19',status:'warning',detail:'点検済み',indexed_count:0,total:24,sitemap_registered:false},google_overviews: {
    observed_at: '2026-12-19', observations: [
      { query: '明石 AI導入支援', overview_seen: true, official_link_observed: false, coverage: 'visible_portion', references: ['https://example.invalid/'] },
      { query: '明石 AIハーネス', overview_seen: true, official_link_observed: true, coverage: 'complete', references: [] },
      { query: '別の検索語', overview_seen: false, official_link_observed: null, coverage: 'visible_portion' },
      { query: '未観測', overview_seen: null, official_link_observed: null },
    ] } };
  const aio = adminDashboard(input, new URLSearchParams('view=aio'));
  assert.match(aio, /取得済み・データ行なし/);
  assert.match(aio, /0 \/ 24ページ/);
  assert.match(aio, /サイトマップ<\/dt><dd>未登録/);
  assert.match(aio, /表示範囲で未確認/);
  assert.match(aio, /公式URLを確認/);
  assert.match(aio, /表示なし/);
  assert.match(aio, /引用の判定を待っています/);
  assert.doesNotMatch(aio, /0<small>\/0問/);
  input.insights.aio.search_visibility.indexed_count = null;
  input.insights.aio.search_visibility.sitemap_registered = null;
  assert.match(adminDashboard(input,new URLSearchParams('view=aio')), /Googleの登録確認<\/dt><dd>確認待ち/);
  input.insights.aio.search_visibility.indexed_count = 24;
  input.insights.aio.search_visibility.sitemap_registered = true;
  assert.match(adminDashboard(input,new URLSearchParams('view=aio')), /サイトマップ<\/dt><dd>登録済み/);
  input.scopes.generativeAi.current = { '/': [0, 0] };
  input.scopes.generativeAi.no_data = [];
  assert.match(adminDashboard(input, new URLSearchParams('view=aio')), /表示回数（取得行合計）<\/span><strong>0<\/strong>/);
});

test('AIOの改善効果はクリック率でなく同じ定点質問の直接出典を表示する', () => {
  const input = structuredClone(snapshotV2);
  input.insights.improvements = [
    {period_end:'2026-12-19',status:'updated',path:'/services/workflows/',effect:{scope:'aio',target_cited:true,question_id:'Q204',provider:'codex',observation_end:'2027-01-09'}},
    {period_end:'2026-12-12',status:'updated',path:'/services/workflows/',effect:{scope:'aio',target_cited:false,question_id:'Q205',provider:'codex'}},
    {period_end:'2026-12-05',status:'updated',path:'/services/workflows/',effect:{scope:'aio',target_cited:null}},
  ];
  const html=dashboard(input);
  assert.match(html,/定点質問での直接出典 確認済み/);
  assert.match(html,/定点質問での直接出典 未確認/);
  assert.match(html,/定点質問での直接出典 判定待ち/);
});
