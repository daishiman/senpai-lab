import { createHash } from 'node:crypto';
import { tableSortScript } from './table-sort.mjs';
import { journeyFixture } from './fixture.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import { isAdministrator } from './access.mjs';
import { adminDashboard, document as adminDocument } from './dashboard.mjs';
import { average, badge, colors, dataTable, delta, lineChart, meter, rankedBars, shortDate, sparkline, statuses } from './charts.mjs';
import theme from '../../site/src/data/theme.json' with { type: 'json' };
import site from '../../site/src/data/site.json' with { type: 'json' };
import { onRequest } from '../../functions/admin/analytics.js';
import { fixtureEnv, fetchKeys, mockEnv, now, request, snapshot, snapshotV2 } from './fixture.mjs';

const page = (data, view = 'overview', extra = {}) => adminDashboard(data, new URLSearchParams({view, ...extra}));

test('施策・稼働状況・改善記録の同じ根拠に確認ボタンと実際の対応記録を表示する', () => {
  const input = structuredClone(snapshotV2);
  const example = input.insights.recommendations[1];
  input.insights.recommendations.push({...example, id:'monitor-failure', title:'監視を再確認する'}, {...example, id:'competitor-source-review', title:'他社情報を照合する', evidence:['https://example.com/service・原文照合', 'javascript:alert(1)']});
  input.insights.operator_actions = [{recommendation_id:'competitor-source-review', title:'実際の原文確認', status:'completed', recorded_at:'2026-12-22T18:00:00+09:00', detail:'公開ページの提供範囲を照合', verification:'原文で確認', next_step:'自社の公開情報を比較'}];
  input.insights.aio.cycle = {competitor_candidates:[{url:'https://example.com/service', reviewed_observations:1, public_findings:[{category:'audience_use',public_summary:'法人向け',action:'ask_owner',question:'対象の事業者は誰か'}]}]};
  input.history = {monitoring:{days:[{date:'2026-12-22',failed_runs:1}],latest:{checked_at:'2026-12-22T18:00:00+09:00',checks:[{label:'検索',status:'fail',detail:'再取得が必要'}]}}};
  const event = (kind,key) => ({kind,key,revision:'1',title:'確認対象',description:'根拠',observed_on:'2026-12-22'});
  const date = input.insights.improvements[0].period_end;
  const reviews = {groups:{actions:[event('actions','competitor-source-review')],system:[event('system','monitor-failure')],improvements:[event('improvements',date)]},counts:{actions:1,system:1,improvements:1},unavailable:[]};
  const render = view => adminDashboard(input,new URLSearchParams({view}),null,'',null,null,false,null,reviews);
  const actions = render('actions');
  const competitor = actionCardOf(actions,'competitor-source-review');
  assert.match(competitor,/name="item_key" value="competitor-source-review"/);
  assert.match(competitor,/実際の原文確認/);
  assert.match(competitor,/公開ページの提供範囲を照合/);
  assert.match(competitor,/href="https:\/\/example\.com\/service"/);
  assert.match(competitor,/本人の情報を確認する/);
  assert.doesNotMatch(competitor,/href="javascript:/);
  assert.equal(actions.split('name="item_key" value="competitor-source-review"').length,2);
  assert.doesNotMatch(actions,/class="review-panel"/);
  assert.match(actionCardOf(actions,'monitor-failure'),/name="kind" value="system"/);
  const system = render('system');
  assert.match(system,/直近の点検[\s\S]*再取得が必要[\s\S]*name="item_key" value="monitor-failure"/);
  assert.doesNotMatch(system,/class="review-panel"/);
  const improvements = render('improvements');
  assert.match(improvements,new RegExp('name="item_key" value="'+date+'"'));
  assert.doesNotMatch(improvements,/class="review-panel"/);
});

test('本番公開の点検結果と過去の自動更新履歴を独立して表示する', () => {
  const input = structuredClone(snapshotV2);
  input.insights.system.release = {status:'pending', date:'2026-12-19', detail:'当時の自動公開保留'};
  input.history = {monitoring:{latest:{checked_at:'2026-12-23T06:54:12+09:00', checks:[
    {label:'独自ドメイン', status:'ok', detail:'34ページ正常'},
    {label:'GitHub Actions', status:'ok', detail:'日次配信成功'},
  ]}}};
  let html = page(input, 'system');
  assert.match(html, /本番サイトの公開状況[\s\S]*?最終点検で正常[\s\S]*?34ページ正常/);
  assert.match(html, /自動更新の公開履歴[\s\S]*?保留中[\s\S]*?2026-12-19・当時の自動公開保留/);
  input.insights.system.release = {status:'resolved', date:'2026-12-19', detail:'2026-12-23に未公開の更新がないことを確認'};
  html = page(input, 'system');
  assert.match(html, /自動更新の公開履歴[\s\S]*?保留は解消済み[\s\S]*?2026-12-19・2026-12-23に未公開の更新がないことを確認/);
  input.history.monitoring.latest.checks[0].status = 'fail';
  html = page(input, 'system');
  assert.match(html, /本番サイトの公開状況[\s\S]*?最終点検で失敗/);
  delete input.history.monitoring.latest;
  html = page(input, 'system');
  assert.match(html, /本番サイトの公開状況[\s\S]*?確認待ち[\s\S]*?公開監視の記録なし/);
});

test('Googleの実画面では新規シークレット検索の順位だけを表示する', () => {
  const input = structuredClone(snapshotV2);
  const context = {session:'fresh-incognito-window',account:'signed-out',fresh_session_confirmed:true,query_confirmed:true,personalization:'disabled-requested',language_requested:'ja',region_requested:'jp'};
  input.insights.aio.visibility = {google_results:{observed_at:'2026-12-22T18:24:00+09:00',condition:'未ログインで実測',observations:[
    {query_id:'S135',query:'明石 AI 業務効率化',first_position:1,official_link_observed:true,displayed_source_count:9,search_context:context},
    {query_id:'S203',query:'兵庫 AI 業務効率化',first_position:null,official_link_observed:false,displayed_source_count:9,search_context:context},
    {query_id:'S137',query:'旧条件の検索語',first_position:2,official_link_observed:true,search_context:{account:'signed-in'}},
  ]}};
  const html = page(input, 'search');
  assert.match(html,/明石 AI 業務効率化[\s\S]*1位/);
  assert.match(html,/兵庫 AI 業務効率化[\s\S]*確認範囲に掲載なし/);
  assert.doesNotMatch(html,/旧条件の検索語/);
});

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
  const pagesUrl = 'https://senpai-lab.pages.dev/admin/analytics/?view=aio';
  const pagesEnv = { ...fixtureEnv, ADMIN_ACCESS_PAGES_AUD: 'pages-aud' };
  const pagesRequest = await request({ aud: ['pages-aud'] }, {}, pagesUrl);
  assert.equal(await isAdministrator(pagesRequest, fixtureEnv, fetchKeys), false);
  assert.equal(await isAdministrator(pagesRequest, pagesEnv, fetchKeys), true);
  assert.equal(await isAdministrator(await request({}, {}, pagesUrl), pagesEnv, fetchKeys), false);
  assert.equal(await isAdministrator(await request({ aud: ['pages-aud'] }), pagesEnv, fetchKeys), false);
  assert.equal(await isAdministrator(await request({ aud: ['pages-aud'] }, {}, 'https://preview.senpai-lab.pages.dev/admin/analytics/'), pagesEnv, fetchKeys), false);
  assert.equal(await isAdministrator(await request({ aud: ['pages-aud'], email: 'other@example.invalid' }, {}, pagesUrl), pagesEnv, fetchKeys), false);
  assert.equal(await isAdministrator(new Request(pagesUrl), pagesEnv, fetchKeys), false);
  assert.equal(await isAdministrator(new Request(valid.url), fixtureEnv, fetchKeys), false);
  for (const env of [{}, { ...fixtureEnv, ADMIN_EMAILS: '*' }, { ...fixtureEnv, ADMIN_ACCESS_ISSUER: 'https://invalid.com' }]) {
    assert.equal(await isAdministrator(valid, env, fetchKeys), false);
  }
  assert.equal(await isAdministrator(valid, fixtureEnv, async () => { throw new Error('offline'); }), false);
  assert.equal(await isAdministrator(valid, fixtureEnv, async () => new Response(null, { status: 502 })), false);
  assert.equal(await isAdministrator(valid, fixtureEnv, async (_url, options) => {
    assert.equal(options.redirect, 'manual');
    return new Response(null, { status: 302, headers: { Location: 'https://other.example.invalid/' } });
  }), false);
});

test('匿名・非管理者はKVを読み込まず、キャッシュと検索掲載を拒否する', async () => {
  const env = { ...mockEnv, ADMIN_ANALYTICS: { get() { assert.fail('未認証でKV読み取り'); } }, ASSETS:{ fetch(){ assert.fail('未認証で公開カタログを取得'); } } };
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

test('検索登録状態の表示で NEUTRAL の区別と未登録理由別の件数を正確に表示', async () => {
  const input = structuredClone(snapshotV2);
  input.insights.aio.visibility = {
    index: {
      date: '2026-12-20',
      checked_at: '2026-12-20T10:00:00+09:00',
      origin: 'https://senpai-lab.com',
      status: 'warning',
      detail: 'Google登録 2/5件・検査対象 5ページ',
      indexed_count: 2,
      judged_count: 5,
      total: 5,
      sitemap_registered: true,
      public_checks: [
        { path: '/', status: 'ok', detail: '確認済み', favicon: { status: 'ok', detail: '180×180 PNG・Google検索結果への反映は未確認です。' } },
        { path: '/robots.txt', status: 'ok', detail: '確認済み' },
        { path: '/sitemap.xml', status: 'ok', detail: '確認済み', published_urls: ['https://senpai-lab.com/', 'https://senpai-lab.com/article/', 'https://senpai-lab.com/policy/', 'https://senpai-lab.com/faq/', 'https://senpai-lab.com/blog/'] },
      ],
      checks: [
        { url: 'https://senpai-lab.com/', verdict: 'PASS', coverage: '送信して登録されました', google_canonical: 'https://senpai-lab.com/', user_canonical: 'https://senpai-lab.com/', last_crawl: '2026-12-20T03:58:39Z' },
        { url: 'https://senpai-lab.com/article/', verdict: 'PASS', coverage: '送信して登録されました', google_canonical: 'https://senpai-lab.com/article/', user_canonical: 'https://senpai-lab.com/article/', last_crawl: '2026-12-20T03:58:39Z' },
        { url: 'https://senpai-lab.com/policy/', verdict: 'NEUTRAL', coverage: 'URL が Google に認識されていません', google_canonical: null, user_canonical: null, last_crawl: null },
        { url: 'https://senpai-lab.com/faq/', verdict: 'NEUTRAL', coverage: 'URL が Google に認識されていません', google_canonical: null, user_canonical: null, last_crawl: null },
        { url: 'https://senpai-lab.com/blog/', verdict: 'NEUTRAL', coverage: '検出 - インデックス未登録', google_canonical: null, user_canonical: null, last_crawl: null },
      ],
      ready_since: { 'https://senpai-lab.com/': '2026-12-19T10:00:00+09:00', 'https://senpai-lab.com/article/': '2026-12-19T10:00:00+09:00' },
    },
    independent: [],
    google_overviews: {},
    web_search: {},
    google_ai_mode: {},
    google_results: {},
    chatgpt_search: {},
    findings: {},
  };
  const html = page(input, 'search');
  assert.match(html, /Google登録 2\/5件/);
  assert.match(html, /検索結果ロゴ（公開画像）/);
  assert.match(html, /Google検索結果への反映は未確認です/);
  assert.match(html, /送信して登録されました/);
  assert.match(html, /URL が Google に認識されていません/);
  assert.match(html, /検出 - インデックス未登録/);
  assert.ok(html.includes('https://senpai-lab.com/policy/'), '未認識ページのURLを表示');
  assert.ok(html.includes('https://senpai-lab.com/faq/'), '未認識ページのURLを表示');
  assert.ok(html.includes('https://senpai-lab.com/blog/'), '未登録ページのURLを表示');
  assert.match(html, /<h4>未登録・判定待ちの理由<\/h4>/);
  assert.match(html, /URL が Google に認識されていません[\s\S]*?<strong class="tile-value">2<\/strong>/);
  assert.match(html, /検出 - インデックス未登録[\s\S]*?<strong class="tile-value">1<\/strong>/);
  const index = input.insights.aio.visibility.index;
  index.registration_waiting = true;
  assert.match(page(input, 'search'), /登録待ち/);
  index.checks[2].indexing_state = 'INDEXING_STATE_UNSPECIFIED';
  index.checks[2].robots_txt_state = 'DISALLOWED';
  index.checks[2].page_fetch_state = 'PAGE_FETCH_STATE_UNSPECIFIED';
  assert.match(page(input, 'search'), /インデックス可否/);
  assert.match(page(input, 'search'), /URL が Google に認識されていません<\/td><td[^>]*>未確認<\/td><td[^>]*>拒否<\/td><td[^>]*>未確認/);
  index.registration_waiting = false;
  index.total = 7;
  assert.match(page(input, 'search'), /判定未取得[\s\S]*?<strong class="tile-value">2<\/strong>/);
});

test('認証済み管理者のダッシュボードと未接続・障害表示', async () => {
  const original = globalThis.fetch;
  globalThis.fetch = fetchKeys;
  try {
    const req = await request();
    const result = await onRequest({ request: req, env: mockEnv });
    assert.equal(result.status, 200);
    assert.match(result.headers.get('Content-Security-Policy'), /default-src 'none'/);
    const hash = createHash('sha256').update(tableSortScript).digest('base64');
    assert.ok(result.headers.get('Content-Security-Policy').includes(`script-src 'sha256-${hash}'`));
    assert.match(result.headers.get('Cache-Control'), /private, no-store/);
    const html = await result.text();
    assert.equal(html.split(`<script>${tableSortScript}</script>`).length, 2);
    assert.doesNotMatch(html.replace(`<script>${tableSortScript}</script>`, ''), /<script|onclick=|javascript:/i);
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
      aio: ['Google生成AI面（Search Console）', 'Codexへの定点質問（引用観測）'],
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
  assert.match(html, /検索表示<\/span><strong class="tile-value">0<\/strong><span class="delta muted">1\/7日取得・比較待ち/);
  assert.match(html, /検索 \d+\/\d+まで/);
});

test('検索語と流入元は欠測時に変化を算出せず、旧集計も表示する', () => {
  const input = structuredClone(snapshot);
  input.scopes.queries.missing = ['2026-12-15'];
  input.scopes.queries.current['/new/'] = { '未取得の比較対象': [0, 0] };
  const partial = page(input, 'search');
  assert.match(partial, /未取得の比較対象/);
  assert.match(partial, /6\/7日取得/);
  const queryRow = partial.match(/<tr\b[^>]*>[^<]*<[^>]*>AI 構築[^>]*<\/[^>]*>.*?<\/tr>/)?.[0];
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
  assert.match(aio, /Codexへの定点質問（引用観測）/);
  assert.match(aio, /Google検索の生成AI面とは別の観測/);
  assert.match(aio, /Google生成AI面（Search Console）/);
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
  // 届いた画面は同期の成功なので、やり直す前の失敗の記録を今の状態として見せない。
  const resynced = structuredClone(snapshotV2);
  resynced.insights.system.collection = { date: '2026-12-19', exit_code: 0, admin_sync: '失敗', detail: '集計は記録済み・管理者画面への同期失敗' };
  assert.match(page(resynced, 'system'), /管理画面への同期<\/dt><dd>(?:(?!<\/dd>).)*成功/);
  assert.doesNotMatch(page(resynced, 'system'), /同期失敗/);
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
  assert.match(page(input,'essence'), /読みものの記録はまだありません/);
  assert.match(page(input,'improvements'), /改善の記録はまだありません/);
  const system=page(input,'system');
  assert.match(system, /有効（定額枠の確認後に実行）/);
  assert.match(system, /PR作成済み/);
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

test('T16: Codex定点質問とSearch Console生成AI面の出典・説明が区別される', () => {
  const aio = page(snapshotV2, 'aio');
  // Codex定点質問のセクション
  assert.match(aio, /Codexへの定点質問（引用観測）/);
  assert.match(aio, /Google検索の生成AI面とは別の観測/);
  assert.match(aio, /回答元 Codex/);
  // Search Console生成AI面のセクション - 取得区分名（generativeAi）まで確認できる範囲で記述
  assert.match(aio, /Google生成AI面（Search Console）/);
  assert.match(aio, /Search Consoleから取得した生成AI面/);
  assert.doesNotMatch(aio, /生成AI面（AI Overviews）/);
  // 両セクションがそれぞれidを持つ
  assert.match(aio, /id="aio"/);
  assert.match(aio, /id="search-ai"/);
  // 実装にない取得条件が表示されていないこと
  assert.doesNotMatch(aio, /searchAppearance/);
  // Search Console未接続時は生成AI面を表示しない
  const noSC = structuredClone(snapshotV2);
  noSC.configured = ['GA4'];
  const limited = page(noSC, 'aio');
  assert.match(limited, /Codexへの定点質問/);
  assert.doesNotMatch(limited, /Google生成AI面/);
});

test('実際の運用施策と検証結果を改善記録へ表示する', () => {
  const input = structuredClone(snapshotV2);
  input.insights.operator_actions = [{title:'計測確認',status:'completed',recorded_at:'2026-12-22T16:53:00+09:00',detail:'ページ行取得',reason:'表示改善',verification:'同期成功',next_step:'確定待ち'},
    {title:'不正な行',status:'bad'}];
  const html = page(input,'improvements');
  assert.match(html,/実施した運用施策/);
  assert.match(html,/計測確認/);
  assert.match(html,/ページ行取得/);
  assert.match(html,/同期成功/);
  assert.doesNotMatch(html,/不正な行/);
});

test('T15: 改善記録に施策IDのリンクが表示され、消えた施策にはリンクしない', () => {
  const input = structuredClone(snapshotV2);
  input.insights.improvements = [
    { period_end: '2026-12-01', status: 'updated', path: '/services/', recommendation_id: 'ctr-1a2b3c4d',
      next_evaluation: '2026-12-22', after: { title: 'AI構築の相談' }, detail: '具体的な変更理由', recorded_at: '2026-12-01T13:00:00+09:00',
      ai: { decision: 'apply', reason: '検索語との一致', review_passed: true }, effect: null },
    { period_end: '2026-12-08', status: 'pending', path: null, recommendation_id: null,
      after: {}, ai: {}, effect: null },
  ];
  // ctr-1a2b3c4d は現在の recommendations に含まれているのでリンクが出る
  const html = page(input, 'improvements');
  assert.match(html, /href="\/admin\/analytics\/\?view=actions#action-ctr-1a2b3c4d"/);
  assert.match(html, /施策を見る/);
  assert.match(html, /具体的な変更理由/);
  assert.match(html, /<small>公開待ち<\/small>/);
  assert.doesNotMatch(html, /反映済み/);
  assert.match(html, /具体的な変更内容/);
  assert.match(html, /記録日時 2026-12-01/);
  // 前の形で保存された表示も、同じ判定で読む。
  input.insights.improvements[0].publication_verified_at = '2026-12-02T12:00:00+09:00';
  assert.match(page(input, 'improvements'), /<small>本番確認済み 2026-12-02/);
  // recommendation_id が無い場合はリンクなし
  const cards = html.split('<article class="improvement">');
  assert.ok(!cards[2].includes('施策を見る'));
  // 現在の recommendations に含まれない施策IDはリンクしない
  const stale = structuredClone(input);
  stale.insights.improvements[0].recommendation_id = 'ctr-removed99';
  const staleHtml = page(stale, 'improvements');
  assert.doesNotMatch(staleHtml, /施策を見る/);
});

// ---- 表示の受け入れ条件（T16・T15・狭い画面・キーボード・読み上げ・欠測） ----

const VIEWS = ['overview', 'actions', 'trend', 'traffic', 'reach', 'destinations', 'search', 'aio', 'audience', 'essence', 'improvements', 'system'];
const sectionOf = (html, id) => {
  const start = html.indexOf(`<section id="${id}"`);
  assert.ok(start >= 0, `${id} の区画がない`);
  const end = html.indexOf('</section>', start);
  return html.slice(start, end);
};

test('T16: 出典・単位・期間で区別し、Codexの観測をAI Overviewsの観測として出さない', () => {
  const input = structuredClone(snapshotV2);
  input.insights.aio.history = [{ date: '2026-12-07', judged: 2, cited: 1 }, { date: '2026-12-14', judged: 2, cited: 1 }];
  const html = page(input, 'aio');
  const codex = sectionOf(html, 'aio');
  const console = sectionOf(html, 'search-ai');
  // Codex 定点質問：出典は第三者AI、単位は質問数、期間は1回の観測日
  assert.match(codex, /<dt>出典<\/dt><dd>Codexの検索回答（第三者AI）/);
  assert.match(codex, /<dt>単位<\/dt><dd>質問数（当サイトが引用された質問 ÷ 判定できた質問）/);
  assert.match(codex, /<dt>期間<\/dt><dd>観測日 2026-12-14（1回の観測）/);
  assert.match(codex, /GoogleのAI Overviewsでの表示や引用を直接観測したものではありません/);
  assert.doesNotMatch(codex, /Search Console|表示回数|クリック数/);
  // Search Console 生成AI面：出典・単位・期間が Codex と異なる
  assert.match(console, /<dt>出典<\/dt><dd>Google Search Console（検索結果のうち生成AI面の区分）/);
  assert.match(console, /<dt>単位<\/dt><dd>回（表示回数・クリック数。取得したページ行の合計）/);
  assert.match(console, new RegExp(`<dt>期間</dt><dd>直近7日（${snapshotV2.scopes.generativeAi.end}まで）と前の7日`));
  assert.doesNotMatch(console, /Codexの検索回答|引用された質問|観測日/);
  // 見出しも別々で、「AI Overviews」は否定の説明文の中にだけ出る
  assert.match(codex, /<h3>Codexへの定点質問（引用観測）<\/h3>/);
  assert.match(console, /<h3>Google生成AI面（Search Console）<\/h3>/);
  assert.doesNotMatch(html, /<h[1-6][^>]*>[^<]*AI Overviews/);
  assert.equal((html.match(/AI Overviews/g) ?? []).length, (html.match(/AI Overviewsでの表示や引用を直接観測したものではありません/g) ?? []).length);
  // 表の caption も取得元を名乗る
  assert.match(codex, /<caption class="visually-hidden">Codexへの定点質問の過去の引用観測<\/caption>/);
  // 観測前は期間を「観測待ち」と出す
  const pending = structuredClone(snapshotV2);
  pending.insights.aio = { status: 'pending', detail: '初回の観測待ち', questions: [], history: [] };
  assert.match(sectionOf(page(pending, 'aio'), 'aio'), /<dt>期間<\/dt><dd>観測待ち<\/dd>/);
});

test('狭い画面：表は横スクロールの容器に入り、キーボードで動かせる', () => {
  for (const view of VIEWS) {
    const html = page(snapshotV2, view);
    const tables = (html.match(/<table>/g) ?? []).length;
    const wrapped = (html.match(/<div class="table-wrap" role="region" tabindex="0" aria-label="[^"]+"><table>/g) ?? []).length;
    assert.equal(wrapped, tables, `${view} に容器のない表がある`);
  }
  const css = adminDocument('管理', '', true);
  assert.match(css, /\.table-wrap\{overflow:auto\}/);
  assert.match(css, /\.table-wrap:focus-visible\{outline:3px solid/);
  // 375px では表の最小幅を外し、文字の列が1文字ずつ折り返さない幅を確保する
  const narrow = css.slice(css.indexOf('@media (max-width:520px){.bars li'));
  assert.ok(narrow.length < css.length);
  assert.match(narrow, /\.table-wrap table\{min-width:0\}/);
  assert.match(narrow, /\.table-wrap :is\(th,td\):not\(\.num\)\{min-width:7\.5em\}/);
  assert.match(narrow, /\.chart \.axis,\.chart \.ref\{font-size:12px\}/);
  // SVG は容器の幅に合わせて縮む
  assert.match(css, /\.chart svg\{display:block;width:100%;height:auto/);
  // 欄の名前（ページ名）を caption に付け、同じ見出しの表を区別できる
  assert.match(page(snapshotV2, 'traffic'), /<caption class="visually-hidden">[^<：]+：流入元<\/caption>/);
});

test('キーボード操作：フォーカス順が見た目と合い、フォーカスの表示がある', () => {
  for (const view of VIEWS) {
    const html = page(snapshotV2, view);
    assert.doesNotMatch(html, /tabindex="[1-9]/, `${view} に正の tabindex がある`);
    assert.doesNotMatch(html, /<script|onclick=|javascript:/i, `${view} に許可外のスクリプトがある`);
  }
  const html = page(snapshotV2, 'trend');
  const order = ['本文へ', 'admin-brand', 'HPへ戻る', 'admin-nav-wide', 'admin-mobile-menu', 'id="admin-content"'].map(text => html.indexOf(text));
  assert.ok(order.every(index => index >= 0));
  assert.deepEqual([...order].sort((a, b) => a - b), order);
  const css = adminDocument('管理', '', true);
  assert.match(css, /\.admin-shell a:focus-visible,\.admin-shell summary:focus-visible\{\s*outline:3px solid/);
  assert.match(css, /\.admin-shell \[tabindex="0"\]:focus-visible\{outline:3px solid/);
  // 期間と指標の切り替えは名前付きのグループで、選択中を aria-current で示す
  assert.match(html, /<div class="segment-control" role="group" aria-label="表示期間">/);
  assert.match(html, /<div class="segment-control" role="group" aria-label="表示指標">/);
  assert.match(html, /<a href="[^"]+" aria-current="true"/);
  // 施策・改善の記録へのリンクで移った先を枠で示す
  assert.match(css, /\.action:target,\.improvement:has\(>\.when:target\)\{outline:3px solid/);
});

test('読み上げ：SVGには role・title・aria-label、表には caption と th scope がある', () => {
  for (const view of VIEWS) {
    const html = page(snapshotV2, view);
    for (const svg of html.match(/<svg[^>]*>(?:<title>[^<]+<\/title>)?/g) ?? []) {
      assert.match(svg, /role="img"/, `${view}: ${svg}`);
      assert.match(svg, /aria-label="[^"]+"/, `${view}: ${svg}`);
      assert.match(svg, /<title>[^<]+<\/title>$/, `${view}: SVG の最初の子に title がない`);
    }
    const tables = (html.match(/<table>/g) ?? []).length;
    assert.equal((html.match(/<table><caption[^>]*>[^<]+<\/caption>/g) ?? []).length, tables, `${view} に caption のない表がある`);
    assert.doesNotMatch(html, /<th(?![a-z])(?![^>]*scope=)[^>]*>/, `${view} に scope のない th がある`);
  }
  const overview = page(snapshotV2, 'overview');
  assert.ok((overview.match(/<svg /g) ?? []).length >= 3);
  // 軸と値は文字で示し、色だけに頼らない
  const chart = lineChart({ title: '閲覧', days: ['2026-12-01', '2026-12-02', '2026-12-03'], values: [1, 4, 2] });
  assert.match(chart, /<title>閲覧。12\/1から12\/3、最新 2、直近7日平均 2\.3、未取得 0日。<\/title>/);
  assert.match(chart, /class="axis">12\/1<\/text>/);
  assert.match(chart, /class="value">2<\/text>/);
  assert.match(chart, /<caption class="visually-hidden">閲覧（日付ごとの値）<\/caption>/);
  assert.match(sparkline([1, null, 3], '閲覧'), /aria-label="閲覧。最小 1、最大 3、最新 3、未取得 1日。"><title>閲覧。最小 1/);
  assert.match(badge('good', '引用あり'), /aria-hidden="true">✓<\/span>引用あり/);
  assert.match(dataTable(['日付', '値'], [['2026-12-01', '1']]), /aria-label="日付・値の表"><table><caption class="visually-hidden">日付・値の表<\/caption>/);
  // 監視の履歴の表も、何の記録かを caption で名乗る（偽の点検記録）
  const monitored = structuredClone(snapshotV2);
  monitored.history = { monitoring: {
    days: [{ date: '2026-12-13', runs: 4, failed_runs: 0, warning_runs: 1, pending_runs: 0 }, { date: '2026-12-14', runs: 4, failed_runs: 1, warning_runs: 0, pending_runs: 0 }],
    latest: { checked_at: '2026-12-14T09:00:00Z', checks: [{ label: '偽の点検', status: 'ok', detail: '正常' }] },
  } };
  const system = page(monitored, 'system');
  assert.match(system, /<caption class="visually-hidden">直近の点検の結果<\/caption>/);
  assert.match(system, /<caption class="visually-hidden">過去の監視記録（日別）<\/caption>/);
  assert.match(system, /<svg[^>]*role="img"[^>]*aria-label="1日に失敗が含まれた点検回数[^"]*"><title>/);
});

test('欠測：データが無いときは「データなし」と理由を出し、壊れた図を描かない', () => {
  const empty = lineChart({ title: '閲覧', days: ['2026-12-01', '2026-12-02'], values: [null, null] });
  assert.match(empty, /<figure class="chart chart-empty">/);
  assert.match(empty, /<strong class="data-empty-label">データなし<\/strong>閲覧：この期間に取得済みのデータがありません。/);
  assert.doesNotMatch(empty, /<svg|<table/);
  assert.match(lineChart({ title: 'x', days: ['2026-12-01'], values: [null], empty: '検索の確定待ちです。' }), /データなし<\/strong>検索の確定待ちです。/);
  assert.equal(sparkline([null, null], '閲覧'), '<p class="spark-empty muted">閲覧：データなし（未取得）</p>');
  assert.match(dataTable(['a', 'b'], []), /<strong class="data-empty-label">データなし<\/strong>取得済みのデータがありません。/);
  assert.match(dataTable(['a', 'b'], [], { empty: '連携が未設定です。' }), /データなし<\/strong>連携が未設定です。/);
  assert.match(rankedBars([]), /データなし/);
  // 全指標が欠けた推移・欠測した各画面でも、NaN や空の図にならない
  const missing = structuredClone(snapshotV2);
  missing.trend = { ...missing.trend, sessions: missing.trend.days.map(() => null) };
  missing.insights.aio = {};
  missing.insights.improvements = [];
  for (const view of VIEWS) {
    const html = page(missing, view);
    assert.doesNotMatch(html, /NaN|undefined|Infinity/, view);
    assert.doesNotMatch(html, /<svg[^>]*>(?:<title>[^<]*<\/title>)?<\/svg>/, `${view} に中身のない SVG がある`);
  }
  const trend = page(missing, 'trend', { metric: 'sessions' });
  assert.match(trend, /データなし/);
  assert.match(page(missing, 'improvements'), /改善の記録/);
});

const improvementRecord = (period_end, extra = {}) => ({
  period_end, status: 'updated', detail: '', path: '/services/', next_evaluation: null, recommendation_id: 'ctr-1a2b3c4d',
  after: { title: '偽のタイトル' }, ai: { decision: 'apply', reason: '偽の理由', review_passed: true },
  effect: { scope: 'overall', baseline_rate: 0.05, observed_rate: 0.062, difference: 0.012, views: 300, observation_end: '2026-12-14' }, ...extra,
});
const actionCardOf = (html, id) => {
  const start = html.indexOf(`<article class="action" id="action-${id}">`);
  assert.ok(start >= 0, `${id} の施策カードがない`);
  return html.slice(start, html.indexOf('</article>', start));
};

test('T15: 推奨施策のカードから、同じ施策IDの判断・変更・効果測定の記録へたどれる', () => {
  const input = structuredClone(snapshotV2);
  input.insights.improvements = [
    improvementRecord('2026-11-17'),
    improvementRecord('2026-12-08', { status: 'pending', path: null, after: {}, ai: { decision: 'skip', review_passed: false }, effect: null }),
    improvementRecord('2026-11-24', { effect: null, next_evaluation: '2026-12-15', ai: { decision: 'update' } }),
    improvementRecord('2026-12-01', { after: { title: '偽', description: '偽', cta: '偽' } }),
    improvementRecord('2026-12-15', { recommendation_id: 'aio-Q01', effect: { scope: 'aio', observation_end: '2026-12-14', observation: { target_cited: true, provider: 'codex' } } }),
  ];
  const actionsHtml = page(input, 'actions');
  const ctr = actionCardOf(actionsHtml, 'ctr-1a2b3c4d');
  assert.match(ctr, /<h4>判断・変更・効果測定の記録<\/h4>/);
  // 新しい順に3件。4件目以降は件数で示す
  const links = [...ctr.matchAll(/href="\/admin\/analytics\/\?view=improvements#improvement-(\d{4}-\d{2}-\d{2})"/g)].map(match => match[1]);
  assert.deepEqual(links, ['2026-12-08', '2026-12-01', '2026-11-24']);
  assert.match(ctr, /ほかの記録 1件を改善の記録で見る/);
  // 判断・変更・効果測定を文字で並べる
  assert.match(ctr, /<dt>判断<\/dt><dd>AIの見送りを提案・独立評価 不合格<\/dd>/);
  assert.match(ctr, /<dt>変更<\/dt><dd>変更なし（比較・利用条件待ち）<\/dd>/);
  assert.match(ctr, /<dt>効果測定<\/dt><dd>対象外（変更していません）<\/dd>/);
  assert.match(ctr, /<dt>変更<\/dt><dd>\/services\/ のタイトル・説明文・行動の呼びかけを変更<\/dd>/);
  assert.match(ctr, /<dt>効果測定<\/dt><dd>参考（公開確認待ち）・クリック率 5% → 6\.2%（\+1\.2pt）・2026-12-14まで<\/dd>/);
  assert.match(ctr, /<dt>判断<\/dt><dd>AIの提案あり・独立評価 記録なし<\/dd>/);
  assert.match(ctr, /<dt>効果測定<\/dt><dd>2026-12-15に測定予定<\/dd>/);
  // AI引用の施策は Codex の再観測として出す
  const aio = actionCardOf(actionsHtml, 'aio-Q01');
  assert.match(aio, /Codexへの定点質問で再観測（2026-12-14）・想定ページの引用あり/);
  // 記録の無い施策は「記録なし」
  assert.match(actionCardOf(actionsHtml, 'query-9f8e7d6c'), /記録なし（この施策の改善の記録はまだありません）/);
  // リンク先の id が改善の記録の画面にあり、そこから施策へ戻れる
  const improvements = page(input, 'improvements');
  for (const day of links) assert.match(improvements, new RegExp(`<p class="when" id="improvement-${day}">`));
  assert.match(improvements, /href="\/admin\/analytics\/\?view=actions#action-ctr-1a2b3c4d" class="muted">施策を見る<span class="visually-hidden">：[^<]+<\/span><\/a>/);
  assert.match(actionsHtml, /id="action-ctr-1a2b3c4d"/);
  // 既存の画面（改善の記録・概要）は崩れない
  assert.equal(improvements.split('<article class="improvement">').length, 6);
});

test('T15: 記録が欠けたとき・施策が消えたときも「記録なし」と文字で示す', () => {
  const input = structuredClone(snapshotV2);
  input.insights.improvements = [
    improvementRecord('2026-12-15', { recommendation_id: 'aio-Q01', effect: { scope: 'aio', observation_end: null } }),
    improvementRecord('2026-12-08', { recommendation_id: 'ctr-removed99', before_display: { title: '偽の旧タイトル', description: '' } }),
    improvementRecord('2026-12-01', { recommendation_id: '<b>x</b>', ai: {}, effect: { scope: 'overall' } }),
    improvementRecord('bad-date', { status: 'mystery', effect: null, ai: { review_passed: null } }),
    improvementRecord('2026-11-24', { effect: null, next_evaluation: null, after: null }),
    improvementRecord('2026-11-17', { recommendation_id: '' }),
  ];
  const improvements = page(input, 'improvements');
  const cards = improvements.split('<article class="improvement">').slice(1);
  // AIO の効果で引用の判定が無い
  assert.match(cards[0], /定点観測で再観測（媒体は記録なし） <strong>引用の判定は記録なし<\/strong><small>日付不明の観測。第三者AIの回答で、Google検索の生成AI面の観測ではありません。/);
  assert.match(cards[0], /<h4>変更前<\/h4><p class="muted">記録なし<\/p>/);
  // 消えた施策は ID を文字で示し、リンクしない
  assert.match(cards[1], /施策ID ctr-removed99（現在の施策一覧にはありません）/);
  assert.doesNotMatch(cards[1], /施策を見る/);
  assert.match(cards[1], /<h4>変更前<\/h4><dl class="facts"><div><dt>タイトル<\/dt><dd>偽の旧タイトル<\/dd><\/div><\/dl>/);
  // 不正な ID は文字として逃がす。測定値の無い効果は「記録なし」
  assert.match(cards[2], /施策ID &lt;b&gt;x&lt;\/b&gt;（現在の施策一覧にはありません）/);
  assert.match(cards[2], /効果測定 <strong>記録なし<\/strong>/);
  // 日付が不正な記録には id を付けない
  assert.doesNotMatch(cards[3], /id="improvement-/);
  assert.doesNotMatch(cards[5], /施策ID|施策を見る/);
  // 施策カード側の表示
  const actionsHtml = page(input, 'actions');
  const aio = actionCardOf(actionsHtml, 'aio-Q01');
  assert.match(aio, /定点観測で再観測（媒体は記録なし）（日付不明）・引用の判定は記録なし/);
  const ctr = actionCardOf(actionsHtml, 'ctr-1a2b3c4d');
  assert.match(ctr, /<dt>判断<\/dt><dd>AIの提案は記録なし・独立評価 記録なし<\/dd>/);
  assert.match(ctr, /bad-dateの改善の記録 <span class="badge"[^>]*><span class="badge-icon" aria-hidden="true">–<\/span>記録なし<\/span>/);
  assert.match(ctr, /<dt>変更<\/dt><dd>変更なし（状態は記録なし）<\/dd>/);
  assert.match(ctr, /<dt>変更<\/dt><dd>\/services\/ の表示を変更<\/dd>/);
  assert.match(ctr, /<dt>効果測定<\/dt><dd>記録なし<\/dd>/);
  assert.doesNotMatch(ctr, /ほかの記録/);
  // ページ未選定の変更・効果の予定が無い変更・測定値の無い効果
  const unknown = structuredClone(input);
  unknown.insights.improvements = [improvementRecord('2026-11-24', { path: null, effect: null, next_evaluation: 'soon' }), improvementRecord('2026-11-17', { effect: { scope: 'overall' } })];
  const card = actionCardOf(page(unknown, 'actions'), 'ctr-1a2b3c4d');
  assert.match(card, /<dt>変更<\/dt><dd>ページ未選定 のタイトルを変更<\/dd>/);
  assert.match(card, /<dt>効果測定<\/dt><dd>記録なし<\/dd>/);
  assert.match(card, /<dt>効果測定<\/dt><dd>測定値は記録なし<\/dd>/);
  // 記録が1件も無いとき
  const none = structuredClone(snapshotV2);
  delete none.insights.improvements;
  assert.match(actionCardOf(page(none, 'actions'), 'ctr-1a2b3c4d'), /記録なし（この施策の改善の記録はまだありません）/);
});

test('検索の公開・登録、独立AI観測、比較による不足情報を分けて表示する', () => {
  const input = structuredClone(snapshotV2);
  input.insights.aio.visibility = {
    index: { date: '2026-12-19', status: 'warning', indexed_count: 1, judged_count: 2, total: 3, sitemap_registered: true,
      detail: '登録検査と公開状態が異なる', public_checks: [{path:'/',status:'fail',detail:'noindex'},{path:'/robots.txt',status:'ok',detail:'取得'},{path:'/sitemap.xml',status:'unknown',detail:'応答なし'}],
      checks:[{url:'https://senpai-lab.com/',verdict:'PASS',coverage:'登録済み'},{url:'https://senpai-lab.com/services/',verdict:'NEUTRAL',coverage:'検出'},{url:'https://senpai-lab.com/faq/',verdict:null,coverage:'未取得'}]},
    independent:[{id:'Q211',question:'法人研修',target:'/services/training/',providers:[{provider:'claude',cited:true,date:'2026-12-19',official_urls:1},{provider:'codex',cited:false,date:'2026-12-19',official_urls:0,mentioned:false},{provider:'grok',cited:false,date:'2026-12-19',official_urls:0,mentioned:true,candidate_position:2,leading_example:'他社<script>'}]},
      {id:'Q212',question:'AI導入',target:'/services/ai-adoption/',providers:[{provider:'claude',cited:null,date:'2026-12-19'},{provider:'codex',cited:false,date:'2026-12-19',official_urls:1}]}],
    google_overviews:{observed_at:'2026-12-19',condition:'初期表示',observations:[{query_id:'S1',query:'AI',overview_seen:true,official_link_observed:false},{query_id:'S2',query:'AI導入',overview_seen:null,official_link_observed:null}]},
    web_search:{observed_at:'2026-12-19',condition:'公開検索',observations:[{query_id:'S3',query:'AI',displayed_source_count:3,official_link_observed:true}]},
    findings:{date:'2026-12-19',reference:'セルフアチーブ',items:[{status:'対応必要',title:'顧客事例',observation:'公開例',gap:'測定条件',action:'根拠整理',validation:'再観測',sources:['https://selfachieve.jp/']},{status:'ローカル反映済み',title:'研修',observation:'名称'}]}
  };
  const rendered = page(input,'aio') + page(input,'search');
  for (const label of ['Google登録済みURL','判定 2 / 対象 3ページ','サイトマップ登録','要対応','未登録','未確認','対象URLの出典あり','他の公式URLあり','本人の候補順 2番','名称の言及あり・公式URLなし','未観測','セルフアチーブ','測定条件','Google AIによる概要','確認範囲に表示なし']) assert.ok(rendered.includes(label),label);
  assert.match(rendered,/他社&lt;script&gt;/);
  assert.doesNotMatch(rendered,/他社<script>/);
  assert.match(page(input,'search'),/通常のWeb検索ツール観測/);
  input.insights.aio.visibility.index.status='ok';
  input.insights.aio.visibility.index.sitemap_registered=false;
  input.insights.aio.visibility.index.public_checks=[];
  input.insights.aio.visibility.index.checks=[];
  assert.match(page(input,'search'),/公開HTTPの個別検査は未取得/);
  input.insights.aio.visibility.index.status='unknown';
  input.insights.aio.visibility.index.sitemap_registered=null;
  input.insights.aio.visibility.independent=[{id:'Q1',question:'欠測',providers:[]}];
  assert.match(page(input,'aio'),/予定 3観測/);
});


test('地域の依頼先検索の現行条件・実測と旧条件を表示する', () => {
  const input = structuredClone(snapshotV2);
  input.insights.aio.cycle = {date:'2026-12-19',scheduled_hours:[7,13,19],plan:{questions:[{id:'Q265',text:'明石でAI導入を相談できる会社はありますか。',fixed:true}],web_queries:[{id:'S111',text:'神戸 AI導入支援',fixed:false}]},
    runs:[{date:'2026-12-19',slot:7,status:'partial',active:false,providers:[{provider:'claude',planned:8,observed:4,hits:0}],failures:{codex:'通常利用枠待ち'}}],
    regional_results:[{region:'明石',provider:'google',observed:3,hits:1,rank_checked:3,top:1},{region:'神戸',provider:'grok',observed:2,hits:1,rank_checked:1,top:0},{region:'兵庫県',provider:'gemini',observed:0,hits:null,rank_checked:0,top:null}],
    regional_gsc:[{region:'明石',start:'2026-12-11',end:'2026-12-17',days:7,impressions:null,average_position:null},{region:'神戸',start:'2026-12-11',end:'2026-12-17',days:7,impressions:4,average_position:3.25}],
    focus_results:[{cluster:'明石の業務自動化',path:'/services/workflows/',provider:'claude',observed:3,hits:1,target_hits:1,first:1},{cluster:'未観測の重点',provider:'gemini',observed:0,hits:null,target_hits:null,first:null}],
    latest:[{id:'Q305',query:'業務自動化',provider:'claude',kind:'ai',hit:true,target_hit:true,citation_position:2,history:[]},{id:'S137',query:'明石 AI',provider:'google',kind:'web',hit:true,target_hit:true,position:3,result_count:9,search_context:{account:'signed-in',personalization:'unconfirmed',query_confirmed:true},history:[]}],legacy_latest:[{id:'Q204',query:'旧質問',provider:'claude',hit:false,kind:'ai',history:[]},{id:'Q223',query:'行き先不明の質問',provider:'google-ai-mode',hit:false,unclear:true,kind:'ai',history:[{date:'2026-12-18',slot:7,hit:false,unclear:true}]}],verification:{date:'2026-12-19T20:16:00+09:00',results:[{provider:'claude',id:'Q265',hit:false}]},improvement:{status:'pending'}};
  const rendered = page(input,'aio') + page(input,'search');
  for (const label of ['現在のAI質問（文章・1問）','現在のWeb検索語（短語・1語）','明石でAI導入を相談できる会社はありますか。','神戸 AI導入支援','旧条件・一部未確認','改版後の別途確認','旧条件の検索観測','確認範囲に表示なし','通常利用枠待ち']) assert.ok(rendered.includes(label),label);
  assert.match(rendered,/行き先不明の質問[\s\S]*?判定できず（参照先のURLが不明）[\s\S]*?12-18 7時 不明/);
  assert.match(rendered,/重点検索の直近7日間の掲載状況/);
  assert.match(rendered,/明石・神戸・兵庫県の上位掲載目標/);
  assert.match(rendered,/Search Consoleの地域別平均掲載順位/);
  assert.match(rendered,/神戸.*3\.25/);
  assert.match(rendered,/公式URL 2番目（回答内URL順）/);
  assert.doesNotMatch(rendered,/取得リンクの3番目|ログイン済み/);
  assert.match(rendered,/地域住民全体の検索順位は未確認/);
  assert.match(rendered,/未観測の重点.*Gemini.*未確認/);
});

test('位置指定なしと東京指定のGoogle検索結果を別々に表示する', () => {
  const input = structuredClone(snapshotV2);
  const clean = {session:'fresh-browser-context', account:'signed-out', query_confirmed:true, initial_cookie_count:0,
    cache_disabled:true, language_requested:'ja', region_requested:'jp', personalization:'disabled-requested'};
  const row = {id:'S203',query:'兵庫 AI 業務効率化',kind:'web',result_count:9,history:[]};
  input.insights.aio.cycle = {date:'2026-12-23',web_conditions:'fresh-signed-out',scheduled_hours:[7,13,19],
    google_search_city:'東京',google_location_conditions:['no-override','simulated-device'],
    runs:[{date:'2026-12-23',slot:13,status:'ok',providers:[
      {provider:'google-local',role:'primary',planned:34,observed:34,hits:1},
      {provider:'google',role:'primary',planned:34,observed:34,hits:0}]}],
    latest:[{...row,provider:'google-local',hit:true,position:2,search_context:{...clean,location_method:'no-override',location_text:'明石市、兵庫県 - IP アドレスに基づく'},history:[{date:'2026-12-22',slot:13,target_hit:true,local_hyogo_confirmed:false},{date:'2026-12-23',slot:13,target_hit:true,local_hyogo_confirmed:true},{date:'2026-12-21',slot:13,target_hit:true}]},
      {...row,provider:'google',hit:false,search_context:{...clean,city_requested:'東京',location_method:'simulated-device',location_text:'東京都新宿区 - デバイスに基づく'}}]};
  const rendered = page(input,'search');
  assert.match(rendered,/Google通常検索（位置指定なし）/);
  assert.match(rendered,/Google通常検索（東京指定）/);
  assert.match(rendered,/位置指定なし（明石市、兵庫県 - IP アドレスに基づく）/);
  assert.match(rendered,/東京のデバイス位置を指定（東京都新宿区/);
  assert.match(rendered,/68\/68/);
  assert.match(rendered,/県外（目標の評価対象外）/);
  assert.match(rendered,/兵庫県内 ○/);
  assert.match(rendered,/所在地未判定 ○/);
  // 仕事用Chromeのシークレット画面の記録も、同じ2つの条件として表示する。
  const cycle = input.insights.aio.cycle;
  for (const item of cycle.latest) Object.assign(item.search_context,{session:'work-chrome-incognito',session_isolated:true,initial_cookie_count:null,cache_disabled:null});
  cycle.location_comparisons = [{date:'2026-12-23',slot:13,id:'S203',query:row.query,path:'/',no_location:{position:2,hit:true},tokyo:null}];
  const incognito = page(input,'search');
  assert.match(incognito,/位置指定なし（明石市、兵庫県 - IP アドレスに基づく）/);
  // Bingも同じシークレットの条件だけを、条件を確認できた観測として扱う。
  const bingShown = change => {
    const local = structuredClone(input), item = local.insights.aio.cycle.latest[0];
    Object.assign(item,{provider:'bing'});
    Object.assign(item.search_context,{personalization:'fresh-session'},change);
    local.insights.aio.cycle.latest = [item];
    return !/条件を確認できた観測はまだありません/.test(page(local,'search'));
  };
  assert.deepEqual([bingShown({}),bingShown({session_isolated:false}),bingShown({account:'signed-in'})],[true,false,false]);
  assert.match(incognito,/東京のデバイス位置を指定（東京都新宿区/);
  assert.match(incognito,/比較できた件数 0\/1件/);
  assert.match(incognito,/東京指定は1件が未取得/);
  // どのページかを読めない掲載を「対象ページ0件・△」と言い切らず、上に判定できない結果がある語は順位を出さない。
  Object.assign(cycle.latest[0],{target_hit:null,position:null,history:[{date:'2026-12-23',slot:13,hit:true,target_hit:null,local_hyogo_confirmed:true}]});
  cycle.location_comparisons[0].no_location = {position:null,hit:true};
  cycle.focus_results = [{cluster:'重点',provider:'google-local',observed:3,hits:2,target_hits:0,target_unconfirmed:2,first:0}];
  const unknown = page(input,'search');
  assert.match(unknown,/対象ページ 0件・ページ未確認 1件/);
  assert.match(unknown,/兵庫県内 □/);
  assert.match(unknown,/□は公式サイトの掲載あり・ページは未確認/);
  assert.match(unknown,/0（ほかにページ未確認 2）/);
  assert.match(unknown,/公式URLあり（順位は未確認）／取得9件/);
  assert.equal(unknown.match(/公式URLあり（順位は未確認）/g).length,2);
});

test('1日1回の定点と必要時の追加観測を混同せず、読みものの予定を表示する', () => {
  const input = structuredClone(snapshotV2);
  input.insights.aio.cycle = {date:'2026-12-28', web_conditions:'fresh-signed-out', scheduled_hours:[13], runs:[
    {date:'2026-12-28',slot:13,status:'ok',active:true,mode:'routine',providers:[{provider:'google',role:'primary',planned:14,observed:14,hits:3}]},
    {date:'2026-12-28',slot:19,status:'ok',active:true,mode:'supplemental',providers:[{provider:'google',role:'primary',planned:2,observed:2,hits:1}]}
  ]};
  const rendered = page(input,'search');
  assert.match(rendered,/1日1回の予定/);
  assert.match(rendered,/13:00.*14\/14/);
  assert.match(rendered,/19:00.*追加・取得完了.*2\/2/);
  input.insights.essence.schedule = {article_interval:3,next_article:'2026-12-30',theme:'具体的な実践',review_dates:['2027-01-20']};
  const readings = page(input,'essence');
  assert.match(readings,/3日に1回.*2026-12-30/);
  assert.match(readings,/2027-01-20/);
});

test('読みものの更新記録は、本番で確かめるまで公開済みと示さず、記事へのリンクも付けない', () => {
  const input = structuredClone(snapshotV2);
  const [record] = input.insights.readings;
  const shown = publication => {
    input.insights.readings = [{ ...record, ...(publication ? { publication } : {}) }];
    const html = page(input, 'essence');
    return [html.includes('公開済み'), html.includes(`href="/articles/${record.slug}/"`), html];
  };
  for (const [state, label] of [['waiting', '検収済み・送信待ち'], ['waiting', '検収済み・統合待ち'], ['waiting', '統合済み・本番の確認待ち'], ['withdrawn', '公開せずに終了']]) {
    const [published, linked, html] = shown({ state, label });
    assert.deepEqual([published, linked, html.includes(label)], [false, false, true], label);
  }
  assert.deepEqual(shown({ state: 'verified', label: '公開済み' }).slice(0, 2), [true, true]);
  // 公開の判定を持たない過去の記録は、公開済みとして読む。
  assert.deepEqual(shown(null).slice(0, 2), [true, true]);
});

test('認証済み情報のつながり画面は公開版の資産を取得し、失敗時も表示できる', async t => {
  const previous = globalThis.fetch;
  globalThis.fetch = fetchKeys;
  t.after(() => { globalThis.fetch = previous; });
  const original = await request({}, {}, 'https://senpai-lab.com/admin/analytics/?view=journey');
  for (const asset of [
    async req => { assert.equal(new URL(req.url).pathname,'/content-journey.json'); return Response.json(journeyFixture); },
    async () => new Response(null,{status:404}),
    async () => { throw Error('asset unavailable'); },
    null,
  ]) {
    const env = {...mockEnv, ...(asset ? {ASSETS:{fetch:asset}} : {})};
    const result = await onRequest({request:original,env});
    assert.equal(result.status,200);
    assert.match(await result.text(),/情報のつながり/);
  }
});

test('訪問者・フォーム誘導・検索のページ名は公開版のカタログに追従する', async t => {
  t.mock.method(globalThis, 'fetch', fetchKeys);
  const graph = structuredClone(journeyFixture);
  graph.nodes.find(row => row.path === '/services/').title = '現在のサービス案内';
  const data = structuredClone(snapshotV2);
  Object.assign(data.scopes.ga4.current, { form_referral_days: 1, form_referrals: { '/services/': 2 }, form_clicks: 2 });
  data.scopes.overall.current['/services/'] = [120, 12];
  const env = { ...mockEnv, ASSETS: { fetch: async () => Response.json(graph) }, ADMIN_ANALYTICS: { get: async () => data } };
  for (const view of ['audience', 'destinations', 'search']) {
    const response = await onRequest({ request: await request({}, {}, `https://senpai-lab.com/admin/analytics/?view=${view}`), env });
    assert.equal(response.status, 200);
    assert.match(await response.text(), /現在のサービス案内/);
  }
});

test('新しい公開ページは集計前でも概要・閲覧一覧へ自動掲載され、名前は公開版に追従する', async t => {
  t.mock.method(globalThis,'fetch',fetchKeys);
  const graph = structuredClone(journeyFixture);
  graph.nodes.push(
    ...Array.from({length:20},(_,i)=>({path:`/additional-${i}/`,title:`新規公開ページ${i}`,stage:'疑問・条件を確認する'})),
    {path:'/alias/',title:'新しいページ名 <img>',stage:'入口'},
    {path:'/zero/',title:'取得済みゼロ',stage:'入口'}
  );
  const data=structuredClone(snapshotV2);
  data.scopes.ga4.current.pages['/alias']={views:5,seconds_per_view:10};
  data.scopes.ga4.current.pages['/zero/']={views:0,seconds_per_view:0};
  data.traffic.push({path:'/alias',views:5,change:null,seconds_per_view:10,sources:[],queries:[],sections:[],changes:[]});
  let calls=0;
  const env={...mockEnv,ASSETS:{fetch:async req=>{
    assert.equal(new URL(req.url).pathname,'/content-journey.json');
    calls++;
    return Response.json(graph);
  }},ADMIN_ANALYTICS:{get:async()=>data}};
  for(const view of ['overview','traffic']){
    const result=await onRequest({request:await request({}, {}, `https://senpai-lab.com/admin/analytics/?view=${view}`),env});
    assert.equal(result.status,200);
    const html=await result.text();
    assert.match(html,/新規公開ページ19/);
    assert.match(html,/新しいページ名 &lt;img&gt;/);
    assert.match(html,/新規公開ページ19[\s\S]*?未取得/);
    assert.match(html,/取得済みゼロ/);
    if(view==='traffic'){
      const card=html.match(/<article class="traffic-page">[\s\S]*?<\/article>/g);
      assert.equal(card.filter(row=>row.includes('新しいページ名')).length,1);
      assert.match(card.find(row=>row.includes('新規公開ページ19')),/<dt>閲覧<\/dt><dd class="traffic-metric-value unavailable"><strong>未取得/);
      assert.match(card.find(row=>row.includes('取得済みゼロ')),/<dt>閲覧<\/dt><dd class="traffic-metric-value"><strong>0/);
    } else {
      assert.match(html,/公開ページ一覧（26件）/);
      assert.match(html,/新規公開ページ19<\/th>|新規公開ページ19<\/td>/);
    }
  }
  assert.equal(calls,2);
  // GA4初回集計前にも公開ページと未取得表示が使える。既存の認証・KV状態は維持する。
  const noSnapshot={...env,ADMIN_ANALYTICS:{get:async()=>null}};
  for(const view of ['overview','traffic']){
    const result=await onRequest({request:await request({}, {}, `https://senpai-lab.com/admin/analytics/?view=${view}`),env:noSnapshot});
    assert.equal(result.status,200);
    const html=await result.text();
    assert.match(html,/新規公開ページ19/);
    assert.match(html,/未取得/);
  }
  const unavailable={...env,ASSETS:{fetch:async()=>{throw Error('asset unavailable')}}};
  const result=await onRequest({request:await request({}, {}, 'https://senpai-lab.com/admin/analytics/'),env:unavailable});
  assert.equal(result.status,200);
  assert.match(await result.text(),/公開版のページ一覧を取得できません/);
});


test('AI検索の回答品質と本人確認待ちを独立して表示する', () => {
  const data = structuredClone(snapshotV2);
  data.insights.owner_interviews = [{id:'test-id', target:'/service/', purpose:'意図の確認', status:'pending', questions:{intent:'どんな思いですか？'}, created_at:'2026-12-21', answers:{intent:'非公開の回答'}}];
  data.insights.aio.cycle = {aio_quality:{groups:[{provider:'chatgpt',question_kind:'comparison',branded:true,planned:4,observed:3,partial:1,repeated_days:1,accuracy_unreviewed:2,comparison_unreviewed:3,metrics:{citation:{eligible:3,positive:1,negative:1,unknown:1},mention:{eligible:3,positive:2,negative:1,unknown:0},candidate:{eligible:3,positive:1,negative:2,unknown:0},recommendation:{eligible:3,positive:0,negative:1,unknown:2}}}],source_urls:[{url:'https://example.invalid/source',official:false,citation_observations:1,observations:2}]}};
  data.insights.aio.bing_webmaster = {registration:{status:'verified'},sitemap:{status:'observed'},search:{status:'observed',scope:'all_verticals',start:'2026-12-14',end:'2026-12-20',clicks:5,impressions:123},ai_performance:{status:'unavailable',detail:'集計待ち'}};
  data.insights.aio.cycle.competitor_candidates = [{url:'https://example.invalid/company',observations:5,ai_observations:3,web_observations:2,citation_observations:1,reviewed_observations:1,contexts:[{provider:'web',question_id:'Q267',query:'支援先を探す',date:'2026-12-21',position:1}],category_counts:{conditions_price:{confirmed:1,unknown:0}},public_findings:[{category:'conditions_price',public_summary:'契約前の確認条件を掲載',question:'初回の確認内容は何ですか？'}]}];
  data.insights.aio.cycle.competitor_review_queue = [{url:'https://example.invalid/another-company',observations:2,citation_observations:1,reason:'出典で複数回表示'}];
  data.insights.aio.cycle.brand_service_review = {date:'2026-12-21',status:'reviewed',pricing_facts:site.services.map(service=>({slug:service.slug,prices:service.prices??[],agreement:service.agreement??{}})),rows:[{provider:'codex',status:'missing',checks:[{field:'AI業務自動化',status:'missing',path:'/services/workflows/',action:'information'},{field:'研修',status:'correct',path:'/services/training/',action:'none'},{field:'事業の説明',status:'incorrect',path:'/services/',action:'source_check'}]}]};
  const actions = page(data,'actions');
  assert.match(page(data), /本人ヒアリング 1件が確認待ち/);
  assert.match(actions,/どんな思いですか？/);
  assert.doesNotMatch(actions,/非公開の回答/);
  const aio = page(data,'aio'), search = page(data,'search');
  assert.match(aio,/自社サービスの説明は正しいか/);
  assert.match(aio,/説明不足/);
  assert.match(aio,/対象ページの説明を改善検討/);
  const reordered = structuredClone(data);
  reordered.insights.aio.cycle.brand_service_review.pricing_facts = JSON.parse(JSON.stringify(reordered.insights.aio.cycle.brand_service_review.pricing_facts, (_, v) => v && typeof v === 'object' && !Array.isArray(v) ? Object.fromEntries(Object.keys(v).sort().map(k=>[k,v[k]])) : v));
  assert.match(page(reordered,'aio'),/対象ページの説明を改善検討/);
  const stale = structuredClone(data);
  delete stale.insights.aio.cycle.brand_service_review.pricing_facts;
  assert.match(page(stale,'aio'),/現在の料金・契約条件と旧評価の再照合待ち/);
  assert.doesNotMatch(page(stale,'aio'),/対象ページの説明を改善検討/);
  assert.match(aio,/出典・再観測を確認/);
  const sourceConfirmed = structuredClone(data);
  sourceConfirmed.insights.aio.cycle.brand_service_review.rows[0].checks[2].action = 'reobserve';
  const reobserve = page(sourceConfirmed,'aio');
  assert.match(reobserve,/公式原文を確認済み・回答の再観測待ち/);
  assert.match(reobserve,/事業の説明（誤り）/);
  sourceConfirmed.insights.aio.cycle.brand_service_review.rows[0].checks[2].action = 'cited_source';
  assert.match(page(sourceConfirmed,'aio'),/回答が示した出典と照合済み・回答の再観測待ち/);
  assert.match(aio,/条件付き推奨/);
  assert.match(search,/Bing検索（Bing Webmaster Toolsの公式集計）/);
  assert.match(search,/認証済み/);
  assert.match(search,/検索面合算/);
  assert.match(aio,/集計待ち/);
  data.insights.aio.bing_webmaster.ai_performance = {status:'observed',start:'2026-12-14',end:'2026-12-20',citations:10,grounding_queries:[{label:'AI業務効率化',citations:3}]};
  assert.match(page(data,'aio'),/AI回答の根拠となる検索語 1件/);
  assert.match(search,/契約前の確認条件を掲載/);
  assert.match(search,/初回の確認内容は何ですか？/);
  assert.match(page(data,'search'),/出典で複数回表示/);
  assert.match(aio,/0\/1件（未判定2）/);
  assert.match(aio,/https:\/\/example.invalid\/source/);
});

test('他社情報の優先候補は総未照合件数と再確認を区別して表示する', () => {
  const input = structuredClone(snapshotV2);
  input.insights.aio.cycle = { competitor_candidates: [{url:'https://example.com/', observations:1}],
    competitor_candidates_total: 70, competitor_pending_total: 32,
    competitor_review_queue: [{url:'https://example.com/', reason:'前回照合から30日経過したため再確認', required_categories:[]}] };
  const html = page(input, 'search');
  assert.match(html, /原文照合・再確認の優先候補/);
  assert.match(html, /未照合・再確認 32件のうち優先 1件/);
  assert.match(html, /前回照合から30日経過したため再確認/);
  delete input.insights.aio.cycle.competitor_pending_total;
  assert.match(page(input, 'search'), /優先 1件・全数未確認/);
});

test('上位ページの共通点は反映の候補・本人確認・反映しないものを分けて先に示す', () => {
  const input = structuredClone(snapshotV2);
  const trait = (key, label, state, extra = {}) => ({key, label, state, reason: '', evidence: [], frequent: {pages:44, have:33}, rare: {pages:33, have:22}, ...extra});
  const entry = (target, fit) => ({target, path: target, quote: '明石の企業向けに支援します', ...(fit ? {fit} : {})});
  const reviewers = {codex:{fit:true,reason:'相談先か判断しやすい'}, claude:{fit:true,reason:'対象が伝わる'}};
  input.insights.aio.cycle = { ranking_pages: { date:'2026-12-24', inspected_total:105, waiting:661, frequent_from:10,
    traits: [
      trait('g','サービスの構造化データがある','candidate',{evidence:[entry('/services/',{state:'fit',reviewers})]}),
      trait('a','説明文に対象者がある','candidate',{copy:true, evidence:[entry('/services/',{state:'fit',reviewers}), entry('/services/workflows/'), entry('/services/training/',{state:'disputed',reviewers})]}),
      trait('b','所在地の構造化データがある','owner',{reason:'所在地を公開してよいか'}),
      trait('c','補助金・助成金の案内がある','excluded',{reason:'自社の支援範囲にない'}),
      trait('d','見出しに地域がある','uncommon'), trait('e','よくある質問がある','present')],
    closed: [{label:'見出しにサービス名がある', pages:['/services/ai-adoption/']}],
    pages: [{url:'https://example.com/<b>', kind:'business', observations:83, providers:['codex'], queries:['神戸 AI導入'], outline:{title:'<img src=x onerror=1>', description:'', headings:[{level:1,text:'AI導入支援'}], schema_types:['Service'], updated:'', text_length:1200, tables:0, images:1, videos:0}},
      {url:'https://example.com/x.pdf', kind:'document', observations:4, providers:[], queries:[], outline:null}] } };
  const html = page(input, 'search');
  assert.match(html, /反映の候補 2件・本人の確認待ち 1件・自社に合わないので反映しない 1件/);
  assert.match(html, /\/services\/：両AIとも自社に合うと判断。次の改善で反映／\/services\/workflows\/：両AIの判断待ち／\/services\/training\/：両AIの判断が分かれたため反映しない/);
  assert.match(html, /\/services\/：両AIとも自社に合うと判断。サイトの改修で反映/);
  assert.match(html, /75%（33\/44件）/);
  assert.match(html, /自社の支援範囲にない/);
  assert.match(html, /見出しにサービス名がある（\/services\/ai-adoption\/）/);
  assert.match(html, /順位の原因とは限らない/);
  assert.doesNotMatch(html, /<img src=x/);
  assert.ok(html.indexOf('id="ranking-pages"') < html.indexOf('id="competitor-evidence"'));
  delete input.insights.aio.cycle.ranking_pages;
  assert.match(page(input, 'search'), /タグ・見出しを調べています/);
});

test('検索技術の新しい情報は反映待ちを先に示し、読めなかった情報源と外部の文字列をそのまま実行しない', () => {
  const input = structuredClone(snapshotV2);
  const row = (id, state, result) => ({id, date:'2026-12-24', topic:'構造化データ <script>', change:`変更 ${id}`, url:'https://example.com/a', source:'Google', state, field:'タグ・構造化データ・構成', result, reasons:{Codex:'<img src=x onerror=1>', 'Claude Code':'自社に合う'}});
  input.insights.aio.cycle = { search_practices: { sources:35, read:33, checked_at:'2026-12-24T07:00:00+09:00', waiting:2, open:[row('a','adopt','採用')], closed:[row('b','disputed','両AIの判断が一致しない')],
    changes:[{url:'https://example.com/a', topic:'Google', found_at:'2026-12-24T07:00:00+09:00', summary:'仕様が増えた <script>', truncated:true}],
    failed:[{url:'https://example.com/x', topic:'Meta AI', reason:'HTTP 403', last_read_at:null}] } };
  const html = page(input, 'improvements');
  assert.match(html, /採用してこれから反映 1件・両AIの判断待ち 2件・情報源 35件のうち 33件を確認/);
  for (const text of ['変更 a', '最近の変化 1件', '（先頭だけを確認）', '両AIの判断が一致しない', '読めなかった情報源 1件', 'HTTP 403', '未取得']) assert.ok(html.includes(text), text);
  assert.doesNotMatch(html, /<img src=x|構造化データ <script>|増えた <script>/);
  input.insights.aio.cycle.search_practices = { sources:35, read:35, checked_at:'2026-12-24T07:00:00+09:00', waiting:0, open:[], closed:[], changes:[], failed:[] };
  assert.match(page(input, 'improvements'), /いま反映を待っている点はありません/);
  delete input.insights.aio.cycle.search_practices;
  assert.match(page(input, 'improvements'), /検索技術の情報源の確認は、次の回の終了後に表示します/);
});

test('今日読んだ上位10ページは反映の結果を先に示し、外部の文字列を画面に実行させない', () => {
  const input = structuredClone(snapshotV2);
  const point = (state, field, change, extra = {}) => ({id:`p-${change}`, date:'2026-12-24', path:'/services/', field, change, reason:'公開済みの対応地域で説明できる', state, sites:['https://example.com/a'], reviewers:{Codex:'<img src=x onerror=1>', 'Claude Code':'相談先か分かる'}, ...extra});
  input.insights.aio.cycle = { top_pages: { date:'2026-12-24', sites:[{url:'https://example.com/a', observations:83, strengths:{Codex:'対象と地域が先に分かる <script>'}}, {url:'https://example.com/b', observations:50, strengths:{}}],
    unread:[{url:'https://example.com/x', reason:'取得できない'}],
    open:[point('waiting','description','対応地域を説明文で示す'), point('waiting','site','流れの見出しを直す'), point('waiting','body','困りごとを具体的にする'), point('waiting','owner','題名を変える'), point('publishing','intro','準備を伝える'), point('asking','body','費用の決め方を伝える')],
    closed:[point('applied','intro','無料相談の内容を伝える'), point('declined','intro','見送った提案')],
    dropped:[{path:'/', change:'補助金を案内する', state:'unfit', reviewers:{Codex:'自社にない'}}] } };
  const html = page(input, 'search');
  assert.match(html, /2026-12-24に2件を読みました。HPに反映 1件・反映待ち 6件/);
  for (const text of ['次の改善で反映', '本人の確認・編集での反映待ち', '改修が必要', '本人の確認が必要', '（本文・途中の見出し）', '公開の確認待ち', '改善で検討し見送り', '両AIとも合わないと判断', '読めなかったページ 1件', '原文で確かめられた説明はありません']) assert.ok(html.includes(text), text);
  assert.doesNotMatch(html, /<img src=x|示す <script>|分かる <script>/);
  assert.ok(html.indexOf('id="top-pages"') < html.indexOf('id="ranking-pages"'));
  delete input.insights.aio.cycle.top_pages;
  assert.match(page(input, 'search'), /上位10ページの分析は、次の回の終了後に表示します/);
});

test('10件に届かない日は理由と件数を示し、補っていないページを補ったと表示しない', () => {
  const input = structuredClone(snapshotV2);
  const sites = count => Array.from({length:count}, (_, index) => ({url:`https://example.com/${index}`, observations:9, strengths:{}}));
  const show = report => {
    input.insights.aio.cycle = { top_pages: { date:'2026-12-24', unread:[{url:'https://example.com/x', reason:'HTTP 403'}], ...report } };
    return page(input, 'search');
  };
  const short = show({ sites:sites(9), complete:true, shortage:'10件のうち9件を読んだ。次に読む候補が足りない', counts:{read:9, refused:1, failed:0, substituted:0} });
  assert.match(short, /取得できた分で分析済み（10件に届かず）/);
  assert.match(short, /次に読む候補が足りない。<\/p>/);
  assert.match(short, /取得できた 9件・サイト側が拒否 1件・ほかの理由で読めない 0件・次の順位で補った 0件/);
  assert.doesNotMatch(short, /補いました/);
  const full = show({ sites:sites(10), complete:true, shortage:'', counts:{read:10, refused:1, failed:0, substituted:1} });
  assert.match(full, /読めなかったページ 1件（次の順位のページ1件で補いました）/);
  assert.doesNotMatch(full, /10件に届かず/);
  // 読めた件数と、両AIの判断がそろった件数を分けて示す。
  assert.doesNotMatch(full, /判断がそろった/);
  const unjudged = show({ sites:sites(10), complete:true, shortage:'', unjudged:'読めた10件のうち1件は、判断できなかった（<b>example.com</b>: Codexの引用を原文で確かめられない）', counts:{read:10, judged:9, refused:0, failed:0, substituted:0} });
  assert.match(unjudged, /両AIの判断がそろった 9件/);
  assert.match(unjudged, /1件は、判断できなかった（&lt;b&gt;/);
  // 件数の内訳がない過去の記録では、補ったとは示さない。
  assert.doesNotMatch(show({ sites:sites(10), complete:true, shortage:'' }), /補いました|次の順位で補った/);
});

test('検索技術の採用点は番号・内容・状態と、対応結果の根拠を示す', () => {
  const input = structuredClone(snapshotV2);
  const row = (id, state, result, evidence = '') => ({id, date:'2026-12-24', topic:'構造化データ', change:`変更 ${id}`, url:'https://example.com/a', source:'Google', state, field:'構成', result, evidence, reasons:{Codex:'合う'}});
  input.insights.aio.cycle = { search_practices: { sources:35, read:35, checked_at:'2026-12-24T07:00:00+09:00', waiting:0, failed:[],
    open:[row('20261224-1','adopt','対応待ち'), row('20261224-2','adopt','本人の確認')], closed:[row('20261224-3','done','本番確認済み','本番の構造化データと照合'), row('20261224-4','done','変更不要','既に載っている')],
    changes:[{url:'https://example.com/a', topic:'Google', found_at:'2026-12-24T07:00:00+09:00', summary:'仕様が増えた', truncated:false, parts:3}] } };
  const html = page(input, 'improvements');
  for (const text of ['20261224-1', '変更 20261224-1', '対応待ち', '20261224-2', '本人の確認', '20261224-3', '本番確認済み', '本番の構造化データと照合', '変更不要', '長い更新を3件に分けて全部を確認']) assert.ok(html.includes(text), text);
});

test('効果は重なった更新の件数と実際の媒体で示し、数値で比べない変更は次の確認方法を示す', () => {
  const input = structuredClone(snapshotV2);
  const measured = overlapping_updates => ({ scope:'overall', baseline_rate:0.05, observed_rate:0.06, difference:0.01, views:120, observation_end:'2026-12-14', overlapping_updates });
  input.insights.improvements = [
    improvementRecord('2026-12-15', { effect: measured([]) }),
    improvementRecord('2026-12-08', { effect: measured(['2026-12-10-07', '2026-12-11-07']) }),
    improvementRecord('2026-12-01', { effect: { scope:'aio', observation_end:'2026-12-14', observation:{ provider:'chatgpt-web', official_hit:true } } }),
    improvementRecord('2026-11-24', { effect: { scope:'aio', observation_end:'2026-12-14', observation:{ provider:'google', target_cited:false } } }),
    improvementRecord('2026-11-17', { effect:null, next_evaluation:'2026-12-08', baseline:{ scope:'top-page' }, place:'services.workflows.concern', before:{ body:'前の<b>文' }, before_display:{ title:'題名', description:'説明' }, after:{ body:'後の文' } }),
    improvementRecord('2026-11-10', { effect:null, next_evaluation:'2026-12-01', baseline:{ scope:'editorial' }, before:{}, after:{ faq:'回答に足した一文' } }),
    improvementRecord('2026-11-03', { effect:null, next_evaluation:'2026-11-24', baseline:{ scope:'rereview' } }),
    improvementRecord('2026-10-27', { effect:null, next_evaluation:'2026-11-17', publication:{ state:'withdrawn', label:'公開せず終了' } }),
    improvementRecord('2026-10-20', { effect:{ scope:'official', status:'unmeasurable', reason:'公開前の記録が7日に届きません', observation_end:'2026-11-17' } }),
  ];
  const cards = page(input, 'improvements').split('<article class="improvement">').slice(1);
  assert.doesNotMatch(cards[0], /後続の更新/);
  assert.match(cards[1], /後続の更新が2件重なっている/);
  assert.match(cards[2], /ChatGPTへの定点質問で再観測 <strong>公式URLの掲載あり/);
  assert.match(cards[3], /Google通常検索の定点検索で再観測/);
  assert.doesNotMatch(cards.slice(2).join(''), /Codexへの/);
  assert.match(cards[4], /公開ページに載ったことで確かめます/);
  assert.doesNotMatch(cards[4], /測定予定/);
  assert.match(cards[4], /変えた箇所 <code>services\.workflows\.concern<\/code>[\s\S]*<h4>変更後<\/h4><dl class="facts"><div><dt>本文<\/dt><dd>後の文<\/dd><\/div><\/dl><h4>変更前<\/h4><dl class="facts"><div><dt>本文<\/dt><dd>前の&lt;b&gt;文<\/dd><\/div><\/dl>/);
  assert.match(cards[5], /公開ページに載ったことで確かめます/);
  assert.match(cards[5], /<dt>よくある質問の補足<\/dt><dd>回答に足した一文<\/dd>/);
  assert.match(cards[6], /公開ページに載ったことで確かめます/);
  assert.match(cards[7], /対象外（公開せずに終えました）/);
  assert.doesNotMatch(cards[7], /測定予定/);
  assert.match(cards[8], /効果測定 <strong>測定不能<\/strong><small>公開前の記録が7日に届きません。成功にも、変化なしにも数えません/);
  assert.doesNotMatch(cards[8], /クリック率 <strong>/);
});

test('GA4の比較基準日と除外日を管理画面で明示し検索集計は残す', () => {
  const input = structuredClone(snapshotV2);
  input.scopes.ga4.comparison_start = '2026-12-23';
  input.scopes.ga4.collection = {empty_days:[], excluded_days:['2026-12-22']};
  const html = page(input, 'traffic');
  assert.match(html, /GA4の訪問・クリックの比較基準日 2026-12-23/);
  assert.match(html, /検索者単位の除外はできません/);
  assert.match(page(input, 'destinations'), /今期1日・前期0日を除外/);
  assert.match(page(input, 'improvements'), /SEO・AI検索の技術情報と適用記録/);
  assert.match(page(input, 'improvements'), /検索コンソール|生成AI検索計測の拡張/);
});
