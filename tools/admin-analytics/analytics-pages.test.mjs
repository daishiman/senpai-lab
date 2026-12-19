import test from 'node:test';
import assert from 'node:assert/strict';
import { trafficOverview, searchOverview, destinationsPage, audienceBreakdown } from './analytics-pages.mjs';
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
  assert.match(render('range=7&metric=sessions'), /trend-down/);
  assert.match(render('range=7&metric=ctr'), /trend-up/);
  assert.match(render('range=7&metric=ctr'), /ポイント/);
  assert.match(render('range=7&metric=active_users', 'audience'), /1日平均/);
  assert.match(render('range=all&metric=sessions'), /全期間表示/);
  assert.match(render('range=all&metric=sessions'), /日単位/);
  assert.match(render('range=365&metric=sessions'), /7日単位/);
  assert.match(render('range=unknown&metric=unknown'), /セッションの推移/);
  assert.match(render('range=7&metric=views'), /未取得/);
  assert.match(render('range=7&metric=ctr', 'trend', { ...history, impressions: days.map(() => 0), clicks: days.map(() => 0) }), /未取得/);
  assert.match(render('range=7&metric=ctr', 'trend', { ...history, clicks: days.map(() => 20) }), /未取得/);
  assert.match(render('range=7&metric=sessions', 'trend', { ...history, ga_end: '', sessions: days.map((_, i) => i < 393 ? 0 : 2) }), /trend-up/);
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
