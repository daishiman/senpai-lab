import test from 'node:test';
import assert from 'node:assert/strict';
import { trafficOverview, searchOverview, destinationsPage, formJourneyPanel, audienceBreakdown, publishedPageCatalog, publishedPageRows, publishedPagesSummary } from './analytics-pages.mjs';
import { trendPage } from './history-panel.mjs';
import { renderAdminShell } from './layout.mjs';

const period = (current, previous, extra = {}) => ({ end: '2026-12-18', missing: [], previous_missing: [], current, previous, ...extra });

test('アクセスと検索の前期比較は未取得・ゼロ・増減を区別する', () => {
  assert.match(trafficOverview(), /集計を待っています/);
  assert.match(trafficOverview(period({}, {}, { missing: Array(7).fill('missing') })), /集計を待っています/);
  assert.match(searchOverview(), /確定データを待っています/);
  assert.match(trafficOverview(period({}, {})), /閲覧されたページ/);
  const traffic = period({ pages: { '/lost': { views: 2 }, '/new': { views: 5 } }, sources: { direct: 4 } },
    { pages: { '/lost': { views: 10 }, '/old': { views: 5 } }, sources: { search: 5 } });
  const report = trafficOverview(traffic)
  assert.match(report, /<tr[^>]*>[^<]*<t[hd][^>]*>\/old<\/t[hd]><td[^>]*>未取得<\/td>/)
  assert.doesNotMatch(report.split('閲覧が減ったページ').at(-1), /\/old/)
  assert.match(trafficOverview(traffic), /閲覧が減ったページ/);
  // 表だけを読み上げたときも内容が分かるよう、列名を並べただけの既定の名前にしない。
  assert.doesNotMatch(trafficOverview(traffic), /の表<\/caption>/);
  assert.match(trafficOverview({ ...traffic, previous_missing: ['欠測'] }), /未取得/);
  assert.doesNotMatch(trafficOverview({ ...traffic, previous_missing: ['欠測'] }), /閲覧が減ったページ/);
  const search = period({ '/new': [120, 3], '/same': [10, 0] }, { '/old': [50, 4], '/same': [10, 1] });
  assert.match(searchOverview(search), /クリック率/);
  assert.match(searchOverview(search), /\/old/);
  assert.match(searchOverview({ ...search, missing: ['欠測'] }), /未取得/);
  assert.match(searchOverview(period({}, undefined)), /クリック数/);
});

test('フォームへの誘導元はクリック実績・不明・未取得を区別する', () => {
  const html = destinationsPage(period({form_referral_days: 2, form_clicks: 4,
    form_referrals: {'/services/workflows/': 3, '(不明)': 1}, form_via_contact: {'(不明)': 1}, events: {'/services/ / contact_guide_click': 5}}, {}));
  assert.match(html, /Googleフォームへの誘導/);
  assert.match(html, /\/services\/workflows\//);
  assert.match(html, /相談ページへの直前経路が不明/);
  assert.match(html, /取得 2\/7日/);
  const totalOnly = formJourneyPanel(period({form_referral_days: 2, form_clicks: 4}, {}));
  assert.match(totalOnly, /フォームへのクリック<\/span><strong class="tile-value">4<[^]*誘導元の内訳は未取得/);
  assert.doesNotMatch(totalOnly, /0回です/);
  assert.match(destinationsPage(period({form_referral_days: 1, form_clicks: 0, form_referrals: {}}, {})), /0回です/);
  assert.match(destinationsPage(period({}, {})), /誘導元の集計を待っています/);
});

test('フォーム誘導は両期の丸一日取得日数と比較可否を表の前に示す', () => {
  const current = { form_referral_days: 7, form_referral_full_days: 7, form_clicks: 4, form_referrals: { '/': 4 } };
  const previous = { ...current, form_clicks: 3, form_referrals: { '/': 3 } };
  const partial = formJourneyPanel(period({ ...current, form_referral_full_days: 6 }, previous));
  const intro = partial.split('<table')[0];
  assert.match(intro, /クリック数.*相談受付件数/);
  assert.match(intro, /比較待ち.*丸一日取得：今期 6\/7日・前期 7\/7日/);
  assert.match(partial, /取得 7\/7日/);
  assert.match(partial, /同じ利用者の複数回のクリック.*直前の自社ページ/);
  assert.match(partial, /計測開始日.*部分計測.*部分取得は集計のみ.*欠測は除外/);
  assert.match(partial, /<td[^>]*>比較待ち<\/td>/);
  const missingPrior = formJourneyPanel(period(current, {}));
  assert.match(missingPrior, /前期未取得.*今期 7\/7日・前期 0\/7日/);
  assert.match(missingPrior, /<td[^>]*>未取得<\/td>/);
  assert.doesNotMatch(partial, /<details\b[^>]*\sopen\b/);
  assert.match(formJourneyPanel(period(current, { ...previous, form_referral_full_days: 5 })), /比較待ち.*今期 7\/7日・前期 5\/7日/);
  assert.match(formJourneyPanel(period(current, previous, { previous_missing: ['欠測'] })), /比較待ち/);
  const full = formJourneyPanel(period(current, previous));
  assert.match(full, /比較できます.*今期 7\/7日・前期 7\/7日/);
  assert.match(full, /<td[^>]*>3<\/td>/);
});

test('フォーム誘導の未取得と取得済みのゼロを区別する', () => {
  for (const scope of [undefined, period({}, {}), period({}, {}, { missing: Array(7).fill('欠測') })]) {
    const html = formJourneyPanel(scope);
    assert.match(html, /前期未取得.*今期 0\/7日・前期 0\/7日/);
    assert.match(html, /誘導元の集計を待っています/);
    assert.equal(html.match(/class="tile-value">—/g)?.length, 2);
    assert.doesNotMatch(html, /0回です/);
  }
  const zero = formJourneyPanel(period({ form_referral_days: 1, form_clicks: 0, events: {} }, {}));
  assert.match(zero, /0回です/);
  assert.equal(zero.match(/class="tile-value">0</g)?.length, 2);
});

test('リンクの実測値と現行定義は別々に表示し、古い集計形式も読める', () => {
  assert.match(destinationsPage(), /遷移先の計測結果はまだ取得できていません/);
  assert.match(destinationsPage(period({ click_destination_days: 7, click_destinations: [] }, {})), /クリック先の記録はありません/);
  const current = {
    click_destinations: [
      { source: '/a', destination: '/b', link: 'interest_click_home_contact', clicks: 3 },
      { path: '/a', destination_path: '/b', event: 'interest_click_home_contact', count: 2 },
      { page: '/c', target: '/d', event_name: 'site_link_click', events: 4 },
      { page_path: '/e', target: '/f', label: 'custom', event_count: 1 },
      { page_path: '/g', target: '/h', event_count: 1 },
      { target: '/invalid', clicks: 5 }, { source: '/a', clicks: 2 }, { source: '/a', destination: '/b' },
    ],
    link_rates: { '/ / interest_view_home_contact': { actions: 5, views: 10, rate: 0.5 }, '/unknown': { actions: null, views: null } },
    click_destination_days: 7,
  };
  const previous = { click_destinations: [{ source: '/old', destination: '/gone', link: 'site_link_click', clicks: 2 },
    { source: '/a', destination: '/b', link: 'interest_click_home_contact', clicks: 1 }],
    click_destination_days: 7, link_rates: { '/ / interest_view_home_contact': { actions: 2 } } };
  const html = destinationsPage(period(current, previous));
  assert.match(html, /実測の遷移先/);
  assert.match(html, /\/gone/);
  assert.match(html, /その他のリンク/);
  assert.match(html, /設定確認が必要/);
  assert.doesNotMatch(html, /\/invalid/);
  assert.doesNotMatch(html, /の表<\/caption>/);
  assert.match(destinationsPage(period({ ...current, click_destination_days: 4 }, previous)), /未取得/);
  assert.match(destinationsPage(period(current, { ...previous, click_destination_days: 4 })), /未取得/);
  assert.match(destinationsPage(period({ ...current, click_destination_days: undefined }, { ...previous, click_destination_days: undefined })), /実測の遷移先/);
});

test('端末属性は未取得と比較可能期間、旧形式と未知の端末を表示する', () => {
  assert.match(audienceBreakdown(), /属性の集計を待っています/);
  const current = { audience_days: 7, devices: { mobile: 4, unknown: 1 }, new_returning: { new: 4, '(not set)': 1 } };
  const previous = { audience_days: 7, audience: { devices: { desktop: 3 }, new_returning: { returning: 3 } } };
  const html = audienceBreakdown(period(current, previous));
  assert.match(html, /スマートフォン/);
  assert.match(html, /パソコン/);
  assert.match(html, /unknown/);
  assert.match(html, /不明/);
  assert.match(audienceBreakdown(period({ ...current, audience_days: 2 }, previous)), /未取得/);
  assert.match(audienceBreakdown(period(previous, { ...current, audience_days: 2 })), /未取得/);
  assert.match(audienceBreakdown(period({ audience_days: 7 }, {})), /使用端末別の訪問/);
});

test('履歴表示の期間・指標指定、欠測、ゼロ割と長期集約を確認する', () => {
  assert.match(trendPage(), /初回保存/);
  assert.match(trendPage({ days: [null, 'invalid', '2026-99-99'] }), /初回保存/);
  assert.match(trendPage({ days: ['2026-12-18'], ga_end: '2026-12-17' }), /取得期間がありません/);
  const days = Array.from({ length: 400 }, (_, i) => new Date(Date.UTC(2025, 10, 1 + i)).toISOString().slice(0, 10));
  const values = days.map((_, i) => i < 393 ? 4 : 2);
  const history = { days, ga_end: days.at(-1), search_end: days.at(-1), sessions: values, active_users: values,
    impressions: days.map(() => 10), clicks: days.map((_, i) => i < 393 ? 1 : 3) };
  const render = (params, view, data = history) => trendPage(data, new URLSearchParams(params), view);
  assert.match(render('range=7&metric=sessions'), /増減<\/span><strong class="signal-down"><span class="signal-icon" aria-hidden="true">▼<\/span><span class="visually-hidden">はっきり減っている、<\/span>-14/);
  assert.match(render('range=7&metric=ctr'), /増減<\/span><strong class="signal-up"><span class="signal-icon" aria-hidden="true">▲<\/span><span class="visually-hidden">増えている、<\/span>\+20/);
  assert.match(render('range=7&metric=ctr'), /ポイント/);
  assert.match(render('range=7&metric=active_users', 'audience'), /1日平均/);
  const daily = trendPage(history, new URLSearchParams('range=7'), 'audience', (_, day) => day === days.at(-1) ? '<button>確認済みにする</button>' : '');
  assert.doesNotMatch(daily, /<details\b[^>]*\sopen\b/);
  assert.match(daily, /日別の記録をすべて表示（7日）.*未確認 1件.*<\/summary>[\s\S]*確認済みにする/);
  assert.match(render('range=all&metric=sessions'), /全期間表示/);
  assert.match(render('range=all&metric=sessions'), /日単位/);
  assert.match(render('range=365&metric=sessions'), /7日単位/);
  assert.match(render('range=unknown&metric=unknown'), /セッションの推移/);
  assert.match(render('range=7&metric=views'), /未取得/);
  assert.match(render('range=7&metric=ctr', 'trend', { ...history, impressions: days.map(() => 0), clicks: days.map(() => 0) }), /未取得/);
  assert.match(render('range=7&metric=ctr', 'trend', { ...history, clicks: days.map(() => 20) }), /未取得/);
  assert.match(render('range=7&metric=sessions', 'trend', { ...history, ga_end: '', sessions: days.map((_, i) => i < 393 ? 0 : 2) }), /増えている、<\/span>\+14/);
  assert.match(render('range=7&metric=sessions', 'trend', { ...history, sessions: days.map(() => -1) }), /未取得/);
});

test('管理画面のフォールバックとエスケープを検証する', () => {
  assert.match(renderAdminShell(), /アクセス分析/);
  const html = renderAdminShell({ view: 'contacts', heading: '<script>文字</script>', description: '<b>説明</b>', body: {}, statusHtml: false, updatedLabel: '<日付>' });
  assert.match(html, /&lt;script&gt;/);
  assert.match(html, /&lt;b&gt;説明/);
  assert.match(html, /&lt;日付&gt;/);
  assert.doesNotMatch(html, /\[object Object\]/);
  assert.match(renderAdminShell({ view: 'people', statusHtml: '<p>接続済み</p>', body: '<p>本文</p>' }), /<p>本文<\/p>/);
});

test('公開ページとGA計測はカタログで照合し、未取得・0・過去観測・URL表記差を区別する', () => {
  const nodes = [
    { path: '/new/', title: '新しく公開したページ' },
    { path: '/measured/', title: '計測ページ' },
    { path: '/zero/', title: '取得済み0' },
    { path: '/404/', title: '存在しないページ' },
    { path: 'google-form', title: '外部フォーム' },
    { path: '//outside.example.invalid/', title: '外部URL' },
    null, { path: '/invalid/', title: '' },
  ];
  const catalog = publishedPageCatalog({version:1,nodes});
  assert.equal(catalog.size,3);
  const scope=period({pages:{'/measured':{views:3,seconds_per_view:10},'/measured/':{views:2,seconds_per_view:20},'/zero/':{views:0,seconds_per_view:0},'/invalid/':{views:null}}},{pages:{'/measured/':{views:2,seconds_per_view:5}}});
  const rows = publishedPageRows(catalog,scope);
  assert.deepEqual(rows.map(row=>[row.path,row.views,row.previous_views,row.change,row.seconds_per_view]),[
    ['/new/',null,null,null,null],['/measured/',5,2,3,14],['/zero/',0,null,null,0]
  ]);
  const overview = trafficOverview(scope, catalog);
  assert.match(overview, /<tr[^>]*><t[hd][^>]*>\/measured\/<\/t[hd]><td[^>]*>5<\/td><td[^>]*>2<\/td><td data-sort-value="3"[^>]*><span class="signal signal-up">.*?<\/span>\+3<span class="visually-hidden">、増えている<\/span><\/span><\/td>/);
  assert.doesNotMatch(overview, /<t[hd][^>]*>\/measured<\/t[hd]>/);
  const summary=publishedPagesSummary(rows,scope);
  assert.match(summary,/現在の公開ページ 3件・閲覧データあり 2件/);
  assert.match(summary,/新しく公開したページ.*閲覧記録なし/);
  assert.match(publishedPagesSummary(publishedPageRows(catalog,undefined), undefined),/集計待ち 3件/);
  assert.match(publishedPagesSummary(rows, {...scope, missing:['欠測']}),/一部未取得 1件/);
  assert.doesNotMatch(summary,/外部フォーム|存在しないページ|外部URL/);
  assert.equal(publishedPageRows(catalog,{...scope,previous_missing:['欠測']})[1].change,null);
  assert.equal(publishedPageRows(catalog,{...scope,missing:Array(7).fill('欠測')})[1].views,null);
  assert.equal(publishedPageRows(catalog,undefined)[0].views,null);
  assert.equal(publishedPageCatalog({version:2,nodes}).size,0);
  assert.equal(publishedPageCatalog({version:1,nodes:null}).size,0);
  assert.match(publishedPagesSummary([],scope),/公開版のページ一覧を取得できません/);
});
