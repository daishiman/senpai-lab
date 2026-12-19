import test from 'node:test';
import assert from 'node:assert/strict';
import { isAdministrator } from './access.mjs';
import { adminDashboard } from './dashboard.mjs';
import { average, badge, colors, delta, lineChart, meter, rankedBars, shortDate, sparkline, statuses } from './charts.mjs';
import theme from '../../site/src/data/theme.json' with { type: 'json' };
import { onRequest } from '../../functions/admin/analytics.js';
import { fixtureEnv, fetchKeys, mockEnv, now, request, snapshot, snapshotV2 } from './fixture.mjs';

const page = (data, view = 'overview', extra = {}) => adminDashboard(data, new URLSearchParams({view, ...extra}));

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
  const html = page(input);
  assert.match(html, /訪問セッション<\/span><strong class="tile-value">—<\/strong><span class="delta muted">0\/7日取得・比較待ち/);
  assert.match(html, /最新の分析データは同期待ちです/);
  assert.match(page({...input, configured:[]}), /訪問セッション<\/span><strong class="tile-value">—<\/strong><span class="delta muted">未接続/);
  assert.throws(() => page({ ...input, origin: 'https://other.invalid' }));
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
  const partial = page(input, 'search');
  assert.match(partial, /未取得の比較対象/);
  assert.match(partial, /6\/7日取得/);
  const queryRow = partial.match(/<tr>[^<]*<[^>]*>AI 構築[^>]*<\/[^>]*>.*?<\/tr>/)?.[0];
  assert.ok(queryRow?.includes('—'), '欠測時に検索語の前期比クリックを算出しない');
  input.scopes.ga4.previous_missing = ['2026-12-15'];
  assert.match(page(input,'traffic'), /比較待ち|未取得/);
  delete input.scopes.queries;
  delete input.scopes.ga4.current.attribution_days;
  delete input.scopes.ga4.current.page_sources;
  delete input.scopes.ga4.current.landing_sources;
  delete input.traffic;
  assert.doesNotMatch(page(input,'search'), /検索語と訪問先/);
  assert.match(page(input,'traffic'), /集計を待っています/);
});

test('v2の各現行画面で施策、AI推論、取得済みデータの推移を分けて表示する', () => {
  const overview = page(snapshotV2);
  assert.match(overview, /今日の要点/);
  assert.match(overview, /いま最優先の施策/);
  assert.match(overview, /最初の一歩（AIの見立て）/);
  assert.match(overview, /▲<\/span>\+8（\+20%）/);
  const actions = page(snapshotV2,'actions');
  assert.ok(actions.indexOf('/services/ の検索結果の見出しを見直す') < actions.indexOf('週次記事を再開する'));
  assert.match(actions, /AIの見立て（推論・未検証）/);
  assert.match(actions, /今週の重点/);
  assert.match(actions, /id="action-ctr-1a2b3c4d"/);
  assert.match(actions, /ほかの施策 2件/);
  assert.match(actions, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  const trend = page(snapshotV2,'trend');
  assert.match(trend, /セッションの推移/);
  assert.match(trend, /未取得/);
  assert.match(trend, /直近7日平均/);
  assert.match(page(snapshotV2,'trend',{metric:'impressions'}), /保存済み 2026-11-21 〜 2026-12-15/);
  const traffic = page(snapshotV2,'traffic');
  assert.match(traffic, /Google Analytics/);
  assert.match(traffic, /入口ページ別の流入元/);
  const search = page(snapshotV2,'search');
  assert.match(search, /検索語と訪問先/);
  assert.match(search, /\+0\.7pt/);
  const aio = page(snapshotV2,'aio');
  assert.match(aio, /AI検索での引用（AIO）/);
  assert.match(aio, /1<small>\/2問/);
  const essence = page(snapshotV2,'essence');
  assert.match(essence, /記事と本質メッセージ/);
  assert.match(essence, /href="\/articles\/weekly-2026-12-13\/"/);
  assert.doesNotMatch(essence, /\.\.\/evil/);
  const improvements = page(snapshotV2,'improvements');
  assert.match(improvements, /改善の記録/);
  assert.match(improvements, /\+1\.2pt/);
  const system = page(snapshotV2,'system');
  assert.match(system, /稼働状況/);
  for (const html of [overview,actions,trend,traffic,search,aio,essence,improvements,system]) {
    for (const raw of ['<script>', '<img src', '<i>小さく', '<a href=x']) assert.ok(!html.includes(raw), raw);
  }
});

test('v1・v2・v3の現行画面で欠測・未接続・未分析・不正データを区別する', () => {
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
  const overview=page(input);
  assert.match(overview, /比較待ち/);
  assert.match(overview, /未接続/);
  const actions=page(input,'actions');
  assert.match(actions, /AIの自動実行は停止中です/);
  assert.doesNotMatch(actions, /id="action-bad|ほかの施策/);
  assert.match(page(input,'aio'), /初回の観測待ち/);
  assert.match(page(input,'trend'), /日次集計の初回保存を待っています/);
  assert.match(page(input,'essence'), /週次記事の記録はまだありません/);
  assert.match(page(input,'improvements'), /改善の記録はまだありません/);
  const system=page(input,'system');
  assert.match(system, /有効（定額枠の確認後に実行）/);
  assert.match(system, /公開処理済み/);
  input.insights.recommendations = [];
  input.insights.aio = { end: '2026-12-14', detail: '', questions: [] };
  input.insights.system = {};
  input.configured = [];
  assert.match(page(input,'actions'), /現在のデータから優先すべき施策はありません/);
  assert.match(page(input,'aio'), /判定できた質問がありません/);
  assert.match(page(input,'system'), /記録なし/);
  // 旧版に無い分析項目も同期待ちとして扱う。版やサイトが不正な場合は拒否する。
  assert.match(page({...snapshotV2, insights:null},'actions'), /週次のAI分析待ち/);
  assert.throws(() => page({ ...snapshotV2, version:4 }));
  assert.match(page(snapshot,'overview'), /今日の要点/);
  assert.match(page(snapshot,'trend'), /日次集計の初回保存を待っています/);
  const v3={...snapshotV2,version:3,history:{database:{daily_rows:4,analysis_rows:2,monitor_rows:1,status:'保存済み',d1_status:'未接続'}}};
  assert.match(page(v3,'system'), /蓄積された履歴/);
  assert.match(page(v3,'system'), /日次集計<\/span><strong class="tile-value">4<\/strong>/);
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

test('管理のグラフと状態色を共通テーマから参照し、アイコンのコントラストを確保する', () => {
  const luminance = hex => {
    const rgb = [1, 3, 5].map(offset => parseInt(hex.slice(offset, offset + 2), 16) / 255);
    const linear = rgb.map(value => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4);
    return linear[0] * 0.2126 + linear[1] * 0.7152 + linear[2] * 0.0722;
  };
  const contrast = (a, b) => (Math.max(luminance(a), luminance(b)) + 0.05) / (Math.min(luminance(a), luminance(b)) + 0.05);
  assert.equal(colors.data, theme.accent);
  assert.equal(colors.wash, theme.surfaceAlt);
  assert.equal(colors.context, theme.chartContext);
  assert.equal(colors.axis, theme.chartContext);
  for (const [kind, expected] of Object.entries({ good: theme.accent, warning: theme.warning, serious: theme.serious, critical: theme.danger, neutral: theme.muted })) {
    assert.equal(statuses[kind].color, expected);
    assert.ok(contrast(expected, theme.accentText) >= 4.5, `${kind} のアイコン`);
    assert.ok(contrast(expected, theme.surfaceAlt) >= 4.5, `${kind} の状態表示`);
    assert.ok(badge(kind, '状態').includes(`--status:${expected}`));
    assert.ok(badge(kind, '状態').includes(`${statuses[kind].icon}</span>状態`));
  }
  assert.ok(contrast(colors.context, theme.surfaceAlt) >= 3);
  assert.ok(contrast(colors.data, theme.surfaceAlt) >= 3);
  assert.ok(contrast(theme.text, theme.surfaceAlt) >= 4.5);
  assert.ok(contrast(theme.muted, theme.surfaceAlt) >= 4.5);
});

test('ページ別の閲覧一覧は名称・値・欠測を区別し、関連記録をまとめる', () => {
  const input = structuredClone(snapshot);
  const empty = { sources: [], queries: [], sections: [], changes: [] };
  input.traffic = [
    { path: '/about/', views: 0, change: 0, seconds_per_view: null, ...empty },
    { path: '/contact/', views: null, change: null, seconds_per_view: 0, ...empty },
    { path: '/unknown/<img>', views: 7, change: -2, seconds_per_view: 10, ...empty },
  ];
  const html = page(input, 'traffic');
  assert.match(html, /<h4>事業概要<\/h4><p class="traffic-path">\/about\/<\/p>/);
  assert.match(html, /<h4>ご相談<\/h4><p class="traffic-path">\/contact\/<\/p>/);
  assert.match(html, /<h4>\/unknown\/&lt;img&gt;<\/h4>/);
  assert.match(html, /<dt>閲覧<\/dt><dd class="traffic-metric-value"><strong>0<\/strong><small>回/);
  assert.match(html, /<dt>閲覧<\/dt><dd class="traffic-metric-value unavailable"><strong>未取得<\/strong><\/dd>/);
  assert.match(html, /<dt>前期比<\/dt><dd class="traffic-metric-value unavailable"><strong>比較待ち<\/strong><\/dd>/);
  assert.match(html, /<dt>平均アクティブ時間<\/dt><dd class="traffic-metric-value"><strong>0<\/strong><small>秒/);
  assert.match(html, /<strong>各ページの関連記録<\/strong>/);
  assert.equal((html.match(/<strong>各ページの関連記録<\/strong>/g) ?? []).length, 1);
  assert.doesNotMatch(html, /<details class="traffic-records">/);
  input.traffic[0].sources = [{ source: '<test>', views: 0, change: null }];
  const populated = page(input, 'traffic');
  assert.match(populated, /<details class="traffic-records"><summary>関連情報を見る/);
  assert.equal((populated.match(/<details class="traffic-records">/g) ?? []).length, 1);
  assert.match(populated, /<h5>流入元<\/h5>/);
  assert.match(populated, /&lt;test&gt;/);
  assert.match(populated, /取得・記録済みの行がない項目/);
  assert.doesNotMatch(populated, /<strong>各ページの関連記録<\/strong>/);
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
      { query: '明石 AI導入支援', overview_seen: true, official_link_observed: false, coverage: 'visible_portion', opening_recommended: false, first_reference_is_target: false, references: ['https://example.invalid/'] },
      { query: '明石 AIハーネス', overview_seen: true, official_link_observed: true, coverage: 'complete', opening_recommended: true, first_reference_is_target: true, references: [] },
      { query: '別の検索語', overview_seen: false, official_link_observed: null, coverage: 'visible_portion' },
      { query: '未観測', overview_seen: null, official_link_observed: null },
    ] } };
  const aio = adminDashboard(input, new URLSearchParams('view=aio'));
  assert.match(aio, /取得済み・データ行なし/);
  assert.match(aio, /0 \/ 24ページ/);
  assert.match(aio, /サイトマップ<\/dt><dd>未登録/);
  assert.match(aio, /表示範囲で未確認/);
  assert.match(aio, /公式URLを確認/);
  assert.match(aio, /冒頭候補なし・先頭出典は他サイト/);
  assert.match(aio, /冒頭候補あり・先頭出典が当サイト/);
  assert.match(aio, /冒頭の判定待ち・先頭出典は判定待ち/);
  input.insights.aio.service_search = {date:'2026-12-19',observations:[
    {question:'AIハーネス構築を相談できる専門家',provider:'claude',cited:false,leading_example:'例示事業者'},
    {question:'AIハーネス構築を相談できる専門家',provider:'grok',cited:null},
    {question:'AIハーネス構築を相談できる専門家',provider:'codex',cited:true},
  ]};
  const comparison = adminDashboard(input,new URLSearchParams('view=aio'));
  assert.match(comparison,/サービス検索のAI比較/);
  assert.match(comparison,/例示事業者/);
  assert.match(comparison,/AIハーネス構築を相談できる専門家/);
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
  const html=adminDashboard(input,new URLSearchParams('view=improvements'));
  assert.match(html,/定点質問での直接出典 確認済み/);
  assert.match(html,/定点質問での直接出典 未確認/);
  assert.match(html,/定点質問での直接出典 判定待ち/);
});
