// 検索・AI引用・クリック先・次の施策の構成と、欠測の書き分けを確かめる。値はすべて合成データ。
import test from 'node:test';
import assert from 'node:assert/strict';
import { adminDashboard } from './dashboard.mjs';
import { nextReview, officialBoard } from './result-board.mjs';
import { snapshotV2 } from './fixture.mjs';
import site from '../../site/src/data/site.json' with { type: 'json' };

const page = (data, view) => adminDashboard(data, new URLSearchParams({ view }));
const main = html => html.slice(html.indexOf('<main'), html.indexOf('</main>'));
const part = (html, id) => {
  const start = html.indexOf(`<section id="${id}"`);
  assert.ok(start >= 0, `${id} の区画がない`);
  let depth = 0;
  for (const tag of html.slice(start).matchAll(/<(\/?)section\b/g)) {
    depth += tag[1] ? -1 : 1;
    if (!depth) return html.slice(start, start + tag.index);
  }
  throw new Error(`${id} が閉じていない`);
};
// 開いていない details の外側（最初から見える部分）だけを残す。
const closedRemoved = html => {
  let result = html, previous;
  do { previous = result; result = result.replace(/<details(?![^>]*\sopen)[^>]*>(?:(?!<details)[\s\S])*?<\/details>/g, ''); } while (result !== previous);
  return result;
};
const pricing = site.services.map(service => ({ slug: service.slug, prices: service.prices ?? [], agreement: service.agreement ?? {} }));
const boardRow = (group, extra = {}) => ({ group, date: '2026-12-25', slot: 7, planned: 35, observed: 35, hits: 9, first: 4, compared: 30, gained: 2, lost: 1, up: 0, down: 0, missed_since: false, found: [], absent: [], ...extra });

// 毎日の確認が1回終わった後の入力。画面の自動検索は、止める前の最後の結果だけが残る。
function full() {
  const input = structuredClone(snapshotV2);
  input.insights.aio = {
    visibility: {
      index: { date: '2026-12-23', checked_at: '印登録検査の時刻', status: 'warning', detail: '印登録状態の詳細', indexed_count: 1, judged_count: 2, total: 3, sitemap_registered: true,
        public_checks: [{ path: '/印公開検査', status: 'ok', detail: '印公開検査の詳細' }],
        checks: [{ url: 'https://senpai-lab.com/印登録URL/', verdict: 'PASS', coverage: '印登録済みの判定' }, { url: 'https://senpai-lab.com/b/', verdict: 'NEUTRAL', coverage: '印未登録の理由' }] },
      findings: { date: '2026-12-23', reference: '印参考サイト', items: [
        { title: '印要因の題', status: '対応必要', gap: '印不足', action: '印取り組み', validation: '印確かめ方', observation: '印差分', effect: '印効果', sources: ['印根拠'] },
        { title: '印反映済みの題', status: '反映済み', gap: '印不足2', action: '印取り組み2', validation: '印確かめ方2', observation: '印差分2', sources: ['https://example.com/印根拠2'] }] },
    },
    bing_webmaster: { registration: { status: 'verified', detail: '印Bing登録' }, api_connection: { status: 'observed', detail: '印Bing接続' }, sitemap: { status: 'observed', detail: '印Bingサイトマップ' },
      search: { status: 'observed', scope: 'all_verticals', start: '2026-12-01', end: '2026-12-20', impressions: 7101, clicks: 7102, detail: '印Bing検索実績' },
      ai_performance: { status: 'observed', start: '2026-12-02', end: '2026-12-19', citations: 7103, average_cited_pages: 7104, detail: '印BingのAI実績',
        grounding_queries: [{ label: '印根拠検索語', citations: 7105 }], topics: [{ label: '印テーマ', citations: 7106 }], pages: [{ label: '/印引用ページ/', citations: 7107 }], time_series: [{ label: '印日別', citations: 7108 }] } },
    cycle: {
      date: '2026-12-27', review_hours: [11], runs: [],
      official: { date: '2027-01-05', from: '2026-12-26', end: '2027-01-02', days: 8, signals: [
        { kind: 'query', path: '/services/', reason: '印選んだ理由', evidence: ['印根拠1', '印根拠2'] }, { kind: 'rotation', path: '/articles/a/', reason: '印順番', evidence: ['印最後の確認'] }] },
      current_results: [
        boardRow('google', { found: [{ text: '印両方の語', rank: 2 }, { text: '印順位不明の語', rank: null }], absent: ['印東京だけ不掲載', '印どちらもなし'] }),
        boardRow('google-local', { date: '2026-12-24', slot: 13, observed: 12, hits: 2, missed_since: true, found: [{ text: '印両方の語', rank: 1 }, { text: '印東京だけ不掲載', rank: 5 }], absent: ['印どちらもなし'] }),
        boardRow('bing', { observed: 0, hits: null, first: null, compared: 0, gained: 0, lost: 0 }),
        boardRow('chatgpt-web', { planned: 11, observed: 10, hits: 1, unclear: 3, first: null, compared: 0, found: [{ text: '印AIの質問', rank: null }], absent: ['印AIの掲載なし'] })],
      brand_service_review: { status: 'reviewed', date: '2026-12-23', pricing_facts: pricing, rows: [{ provider: 'chatgpt-web', status: 'incorrect', observed_at: '印説明の観測時刻', checks: [{ field: '印説明の項目', status: 'incorrect', path: '/印説明の確認先/', action: 'information' }] }] },
      regional_gsc: [{ region: '印地域平均', start: '2026-12-14', end: '2026-12-20', days: 6, impressions: 6411, average_position: 64.12 }],
      round_evaluations: [{ date: '2026-12-26', slot: 11, status: 'updated', policy: ['印前日の方針'], results: [] },
        { date: '2026-12-27', slot: 11, status: 'skipped', detail: '印統合改善の詳細', policy: ['印今後の方針', '印2つ目'], release: { detail: '印公開処理' }, results: [] }],
      improvement: { selection: { reason: { explanation: '印選定理由' } },
        metrics: { overall: { previous: [6501, 6502], current: [6503, 6504], previous_missing: [], missing: [] },
          ga4: { previous: { sessions: 6505, active_users_daily_average: 6506, new_users: 6507, form_clicks: 6508, form_referral_days: 7, contact_link: { actions: 6509, views: 6510 }, form_link: { actions: 6511, views: 6512 } },
            current: { sessions: 6513, active_users_daily_average: 6514, new_users: 6515, form_clicks: 6516, form_referral_days: 7, contact_link: { actions: 6517, views: 6518 }, form_link: { actions: 6519, views: 6520 } }, previous_missing: [], missing: [] } } },
    },
  };
  return input;
}

const strings = (value, found = new Set()) => {
  if (typeof value === 'string' && value.includes('印')) found.add(value);
  else if (Number.isInteger(value) && value >= 6100 && value < 7200) found.add(value.toLocaleString('ja-JP'));
  else if (value && typeof value === 'object') Object.values(value).forEach(item => strings(item, found));
  return found;
};

test('検索・AI引用に出ていた各行と注意書きは、検索・AI引用・認知と相談のどこかに必ず残る', () => {
  const input = full();
  const union = ['search', 'aio', 'reach'].map(view => main(page(input, view))).join('');
  const marks = strings(input.insights.aio);
  assert.ok(marks.size > 60);
  assert.deepEqual([...marks].filter(mark => !union.includes(mark)), []);
  for (const note of ['回答での推薦やサイト訪問数とは別の値', '匿名化された語句と取得上限外の行を含みません', '検索者の所在地は確認できません', '掲載の有無は未確認です', '認知経路の集計は未取得です'])
    assert.ok(union.includes(note), note);
});

test('検索とAI引用は同じ区画を重ねず、もう一方へ現在の数値つきで案内する', () => {
  const input = full();
  const search = main(page(input, 'search')), aio = main(page(input, 'aio'));
  const ids = html => [...html.matchAll(/ id="([^"]+)"/g)].map(match => match[1]);
  assert.deepEqual(ids(search).filter(id => ids(aio).includes(id) && !['main', 'admin-content', 'related'].includes(id)), []);
  for (const only of ['印登録URL', '印Bing登録', '印両方の語', '印地域平均', '印統合改善の詳細']) {
    assert.ok(search.includes(only), only);
    assert.ok(!aio.includes(only), only);
  }
  for (const only of ['印AIの質問', '印テーマ', '印要因の題', '印説明の項目']) {
    assert.ok(aio.includes(only), only);
    assert.ok(!search.includes(only), only);
  }
  const related = part(aio, 'related');
  assert.match(related, /1\/3ページ[\s\S]*\?view=search#search-availability/);
  assert.match(related, /\?view=reach#recognition-paths/);
  assert.match(part(search, 'related'), /7,103[\s\S]*\?view=aio#bing-ai/);
});

test('最新の結果を先に示し、詳しい記録は閉じた見出しの中に置き、画面内と画面間のリンク先が必ず存在する', () => {
  for (const input of [full(), snapshotV2]) {
    const pages = Object.fromEntries(['search', 'aio', 'reach', 'actions'].map(view => [view, page(input, view)]));
    for (const view of ['search', 'aio']) {
      const html = main(pages[view]);
      const summary = part(html, `${view}-summary`);
      assert.match(summary, /class="tiles/);
      assert.match(summary, /<h3>いま対応すること<\/h3>/);
      assert.match(summary, /<summary>まだ分からないこと（\d+件）<\/summary>/);
      const groups = [...html.matchAll(/<details id="[^"]+" class="page-group"([^>]*)><summary><h2>/g)];
      assert.ok(groups.length >= 2 && groups.every(([, attributes]) => !attributes.includes('open')));
      assert.ok(html.indexOf(`<section id="${view}-summary"`) < groups[0].index);
      for (const [, target] of html.matchAll(/href="#([^"]+)"/g)) assert.ok(html.includes(` id="${target}"`), target);
      for (const [, other, target] of html.matchAll(/href="\/admin\/analytics\/\?view=(search|aio|reach|actions)#([^"]+)"/g)) {
        if (!target.startsWith('action-') || input !== full) assert.ok(pages[other].includes(` id="${target}"`) || target === 'action-search-availability', `${other}#${target}`);
      }
      const levels = [...pages[view].matchAll(/<h([1-6])\b/g)].map(match => Number(match[1]));
      levels.slice(1).forEach((level, index) => assert.ok(level <= levels[index] + 1, `${view}: h${levels[index]}の次にh${level}`));
      assert.equal(new Set([...html.matchAll(/ id="([^"]+)"/g)].map(match => match[1])).size, [...html.matchAll(/ id="([^"]+)"/g)].length);
      assert.doesNotMatch(html, /<script|NaN|undefined|Infinity/);
    }
  }
});

test('要点は実測の母数・期間・出典を示し、対応が必要な根拠があるときだけ対応を挙げる', () => {
  const input = full();
  const aio = part(main(page(input, 'aio')), 'aio-summary');
  assert.match(aio, /BingなどのAI回答での引用[\s\S]*?>7,103<[\s\S]*?Bing公式集計・2026-12-02〜2026-12-19/);
  assert.match(aio, /説明の誤り・不足 1件[\s\S]*href="#brand-service"/);
  const search = part(main(page(input, 'search')), 'search-summary');
  assert.match(search, /Google検索の表示回数[\s\S]*?>340<[\s\S]*?Search Console/);
  assert.match(search, /印登録状態の詳細[\s\S]*href="#search-availability"/);
  const empty = part(main(page({ version: 1, origin: 'https://senpai-lab.com', configured: [], scopes: {} }, 'search')), 'search-summary');
  assert.match(empty, /Search Consoleが未接続/);
  assert.doesNotMatch(empty, />0</);
});

test('C2: 再評価が失敗・待機のときは、前回合格した判定を日時つきで区別して示す', () => {
  const input = full();
  const review = input.insights.aio.cycle.brand_service_review;
  const rows = [{ ...review.rows[0], status: 'correct', checks: [{ ...review.rows[0].checks[0], status: 'correct', action: 'none' }] }];
  input.insights.aio.cycle.brand_service_review = { status: 'pending', date: '2026-12-23', detail: '評価の実行に失敗しました。', rows: [], pricing_facts: pricing,
    previous_review: { reviewed_at: '2026-12-21T21:30:00+09:00', date: '2026-12-21', observed: 1, rows } };
  const html = main(page(input, 'aio'));
  const body = part(html, 'brand-service');
  assert.match(body, /評価の実行に失敗しました。/);
  assert.match(body, /前回合格した判定（2026\/12\/21 21:30:00）/);
  assert.match(body, /印説明の項目（適切）/);
  const changed = structuredClone(input);
  changed.insights.aio.cycle.brand_service_review.pricing_facts = [];
  assert.doesNotMatch(main(page(changed, 'aio')), /前回合格した判定/);
  delete input.insights.aio.cycle.brand_service_review.previous_review;
  assert.doesNotMatch(main(page(input, 'aio')), /前回合格した判定/);
});

test('C2: 過ぎた日の回答を後から評価した結果は、今日の件数に混ぜず日付ごとに示す', () => {
  const input = full(), cycle = input.insights.aio.cycle, review = cycle.brand_service_review;
  const count = html => part(html, 'brand-service').match(/確認項目 \d+件/)?.[0];
  const before = count(main(page(input, 'aio')));
  const row = { provider: 'gemini-web', status: 'missing', observed_at: '2026-12-20T13:00:00+09:00', checks: [{ field: '印過去の項目', status: 'missing', path: '/印過去の確認先/', action: 'information' }] };
  review.late_reviews = [{ date: '2026-12-20', reviewed_at: '2026-12-23T07:40:00+09:00', pricing_facts: pricing, rows: [row] }];
  const html = main(page(input, 'aio'));
  assert.equal(count(html), before);
  assert.match(part(html, 'brand-service'), /2026-12-20 の回答を後から評価した結果（適切でない項目 1件）[\s\S]*印過去の項目（説明不足）/);
  // 今日の評価を待つ間も示す。料金・契約条件が変わった後の判定は示さない。
  cycle.brand_service_review = { status: 'pending', date: '2026-12-23', detail: '待機', rows: [], late_reviews: review.late_reviews };
  assert.match(part(main(page(input, 'aio')), 'brand-service'), /印過去の項目/);
  review.late_reviews[0].pricing_facts = [];
  assert.doesNotMatch(main(page(input, 'aio')), /印過去の項目/);
});

test('C3: Bingは検索実績だけの失敗と接続失敗を別の状態として説明する', () => {
  const input = full();
  const bing = input.insights.aio.bing_webmaster;
  bing.search = { status: 'error', detail: '検索実績の応答を確認できません。', impressions: null, clicks: null };
  let body = part(main(page(input, 'search')), 'bing-webmaster');
  assert.match(body, /接続は確認済みです。検索実績の取得だけが失敗しています。/);
  assert.match(body, /検索表示回数<\/t[dh]><td class="num">—/);
  bing.api_connection = { status: 'error', detail: '接続失敗' };
  body = part(main(page(input, 'search')), 'bing-webmaster');
  assert.match(body, /公式データへの接続に失敗しています。/);
  assert.doesNotMatch(body, /接続は確認済みです/);
});

test('Bingの4つの件数を先に示し、今回と前回の結果は閉じた一覧で分ける', () => {
  const input = full();
  const section = () => part(main(page(input, 'search')), 'bing-webmaster');
  assert.match(section(), /公開ページの発見状況は未取得/);
  const report = input.insights.aio.bing_webmaster.url_info = {
    day: '2027-01-02', checked_on: '2027-01-02', sitemap_current: true,
    counts: { crawled: 1, discovered: 1, unseen: 1, unavailable: 1 },
    pages: {
      '/': { status: 'crawled', last: { day: '2027-01-02', discovered: '2026-04-03', crawled: '2026-11-17' } },
      '/a/': { status: 'discovered', last: { day: '2027-01-02', discovered: '2027-01-01' } },
      '/b/': { status: 'unseen', last: { day: '2027-01-02' } },
      '/<img>/': { status: 'unavailable', last: { day: '2026-12-31', status: 'unseen' } },
    },
  };
  const summary = part(main(page(input, 'search')), 'search-summary');
  assert.match(summary,/Bingの発見状況が未取得のページが 1件/);
  const body = section(), first = closedRemoved(body);
  assert.doesNotMatch(body,/発見状況の取得だけが失敗/);
  assert.match(first, /公開ページ 4件・最終確認日 2027-01-02/);
  for (const label of ['見つけて読みに来た', '見つけたが、まだ読みに来ていない', 'まだ見つかっていない', '取得できず']) {
    assert.ok(first.includes(label + '</th><td class="num">1</td>'));
  }
  assert.doesNotMatch(first, /2026-11-17|2026-12-31|\/b\//);
  assert.match(body, /<details class="more"><summary>ページごとの確認結果を見る[^]*2026-04-03[^]*2026-11-17/);
  assert.match(body, /&lt;img&gt;[^]*取得できず[^]*2026-12-31[^]*まだ見つかっていない/);
  assert.doesNotMatch(body, /<img>|登録済み/);
  report.sitemap_current = false;
  report.checked_on = null;
  report.pages['/<img>/'].last = null;
  assert.match(section(), /前回のサイトマップ 4件・最終確認日 未確認/);
});

test('AI Performanceの次回は日本の日付で7日後。集計がなくても確認日を示し、期限から本人の操作に出す', t => {
  const input = full();
  const report = input.insights.aio.bing_webmaster.ai_performance = { status: 'unavailable', citations: null };
  const section = () => part(main(page(input, 'aio')), 'bing-ai');
  assert.match(section(), /最終確認日 未確認・次回 未定/);
  report.checked_at = '2026-12-25T16:00:00Z';
  t.mock.timers.enable({ apis: ['Date'], now: Date.parse('2027-01-01T14:59:59Z') });
  assert.match(section(), /最終確認日 2026-12-26・次回 2027-01-02/);
  assert.match(section(), /AI引用数<\/th><td class="num">—/);
  assert.doesNotMatch(main(page(input, 'overview')) + section(), /公式画面での確認が必要/);
  t.mock.timers.tick(1000);
  assert.match(main(page(input, 'overview')), /本人の操作[^]*view=aio#bing-ai[^]*公式画面での確認が必要/);
  t.mock.timers.tick(86400000);
  assert.match(section(), /本人の作業[^]*公式画面での確認が必要/);
  assert.match(part(main(page(input, 'aio')), 'aio-summary'), /公式画面での確認が必要/);
  report.status = 'observed';
  report.citations = 0;
  report.checked_at = '2027-01-03T10:00:00+09:00';
  assert.match(section(), /AI引用数<\/th><td class="num">0/);
  assert.equal(section().split('AI引用数').length,2);
  report.citations = null;
  report.pages = [{label:'/',citations:1}];
  assert.match(part(main(page(input,'aio')),'aio-summary'),/BingなどのAI回答での引用数は未取得/);
  assert.doesNotMatch(section(), /公式画面での確認が必要/);
});

test('掲載先ごとに氏名・屋号・リンクを分け、以前の記録と未取得は未確認にする', () => {
  const input = full();
  const row = { label: '掲載例', status: 'matched', url: 'https://media.example/' };
  input.insights.aio.visibility.profile_checks = {date:'2026-12-23', items:[
    {...row, presence:{name:true, brand:false, link:false}}, row, {...row, status:'unconfirmed'},
  ]};
  const body = part(main(page(input, 'search')), 'external-profiles');
  assert.match(body, /確認済み[\s\S]*氏名">あり[\s\S]*屋号">なし[\s\S]*公式サイトへのリンク">なし/);
  assert.equal(body.match(/>未確認</g).length, 7);
  assert.match(body, /href="https:\/\/media\.example\/"/);
});

test('C5: 統合改善の取得日ゼロの指標は「—」で示し、実測の0は0のまま残す', () => {
  const input = full();
  const ga4 = input.insights.aio.cycle.improvement.metrics.ga4;
  ga4.current = Object.fromEntries(Object.keys(ga4.current).map(key => [key, key === 'form_referral_days' ? 0 : null]));
  ga4.previous.sessions = 0;
  const body = part(main(page(input, 'search')), 'improvement-cycle');
  assert.match(body, /閲覧セッション<\/t[dh]><td class="num">0<\/td><td[^>]*>—<\/td>/);
  assert.match(body, /トップの相談案内（クリック \/ 表示）<\/t[dh]><td[^>]*>6,509 \/ 6,510<\/td><td[^>]*>—<\/td>/);
  assert.doesNotMatch(body, /— \/ —/);
});

test('C4: 効果測定待ちは行動できる施策の後ろにまとめ、順番・リンク先・最優先の判断を保つ', () => {
  const input = structuredClone(snapshotV2);
  const recs = input.insights.recommendations;
  recs.splice(0, recs.length, ...['one', 'two', 'three', 'four', 'five'].map(id => ({ ...structuredClone(snapshotV2.insights.recommendations[0]), id, title: `施策${id}` })));
  recs[0].waiting = { until: '2027-01-10', reason: '更新後の<b>効果観測中' };
  recs[2].waiting = { until: null, reason: '比較日数待ち' };
  const html = main(page(input, 'actions'));
  const order = ['two', 'four', 'five', 'one', 'three'].map(id => html.indexOf(`id="action-${id}"`));
  assert.ok(order.every(index => index > 0));
  assert.deepEqual(order, [...order].sort((a, b) => a - b));
  const waiting = html.slice(html.indexOf('効果測定待ち 2件'));
  assert.match(waiting, /id="action-one"[\s\S]*<strong>1<\/strong>[\s\S]*2027-01-10[\s\S]*更新後の&lt;b&gt;効果観測中/);
  assert.match(waiting, /id="action-three"[\s\S]*時期未定/);
  assert.match(closedRemoved(html), /id="action-five"/);
  assert.doesNotMatch(closedRemoved(html), /id="action-one"/);
  const overview = main(page(input, 'overview'));
  assert.match(overview, /<strong>2<\/strong><small>優先順[\s\S]*施策two/);
  assert.doesNotMatch(overview, /施策one/);
  delete recs[0].waiting; delete recs[2].waiting;
  assert.doesNotMatch(main(page(input, 'actions')), /効果測定待ち/);
});

test('クリック先: 0/7日の理由と次に見られる時期を書き、除外期間の実測は成果と分ける', () => {
  const days = (start, count) => Array.from({ length: count }, (_, index) => new Date(Date.parse(start) + index * 86400000).toISOString().slice(0, 10));
  const input = structuredClone(snapshotV2);
  const empty = { ...input.scopes.ga4.current, click_destinations: null, click_destination_days: 0, form_referral_days: 0, form_clicks: null };
  input.scopes.ga4 = { end: '2026-12-22', comparison_start: '2026-12-23', missing: days('2026-12-16', 7), previous_missing: days('2026-12-09', 7), current: empty, previous: empty,
    collection: { excluded_days: days('2026-12-16', 7), empty_days: [] }, previous_collection: { excluded_days: days('2026-12-09', 7), empty_days: [] },
    excluded_reference: { start: '2026-12-09', end: '2026-12-22', days: ['2026-12-22'], click_destination_days: 1, click_destinations: [{ source: '/', event: 'contact_guide_click', destination: '/印参考の行き先/', clicks: 27 }], contact_guide_clicks: 5, form_referral_days: 0, form_clicks: null } };
  let html = main(page(input, 'destinations'));
  assert.doesNotMatch(html, /計測が接続された後に表示されます/);
  const status = part(html, 'destination-status');
  assert.match(status, /比較基準日（2026-12-23）より前のため除外 7日/);
  assert.match(status, /2026-12-24[\s\S]*2026-12-30[\s\S]*2027-01-06/);
  assert.doesNotMatch(status, /取得が完了していない日/);
  const reference = part(html, 'destination-reference');
  assert.match(reference, /比較対象外の参考実測/);
  assert.match(reference, /本人の動作確認を含む可能性[\s\S]*成果には含めていません/);
  assert.match(reference, /印参考の行き先[\s\S]*27/);
  assert.match(reference, /フォームへのクリック[\s\S]*—/);
  assert.doesNotMatch(html.replace(reference, ''), /印参考の行き先/);
  delete input.scopes.ga4.excluded_reference;
  input.scopes.ga4.collection = { excluded_days: days('2026-12-16', 4), empty_days: ['2026-12-20'] };
  html = main(page(input, 'destinations'));
  assert.doesNotMatch(html, /destination-reference/);
  assert.match(part(html, 'destination-status'), /除外 4日[\s\S]*訪問記録がない日 1日[\s\S]*取得が完了していない日 2日/);
  input.scopes.ga4.missing = []; input.scopes.ga4.collection = { excluded_days: [], empty_days: [] };
  assert.match(part(main(page(input, 'destinations')), 'destination-status'), /訪問は取得済みでクリック先が未取得の日 7日/);
  const old = structuredClone(snapshotV2);
  assert.doesNotMatch(main(page(old, 'destinations')), /NaN|undefined/);
});

test('観測日時は日本時間の読みやすい形にそろえ、日付だけの値と日時でない値は変えない', () => {
  const input = full();
  const { visibility, cycle } = input.insights.aio;
  visibility.index.checked_at = '2026-12-23T05:01:02Z';
  cycle.brand_service_review.rows[0].observed_at = '2026-12-22T07:10:11+09:00';
  const search = main(page(input, 'search')), aio = main(page(input, 'aio'));
  assert.match(part(search, 'search-availability'), /観測 2026-12-23 14:01・/);
  assert.match(part(main(page(full(), 'search')), 'search-availability'), /観測 印登録検査の時刻・/);
  assert.match(part(aio, 'brand-service'), /2026-12-22 07:10/);
  for (const html of [search, aio]) assert.doesNotMatch(html, /\d{4}-\d{2}-\d{2}T\d{2}:/);
});

test('要点の文は、題名だけでなく行動を示す', () => {
  const input = full();
  input.insights.aio.bing_webmaster.ai_performance = { status: 'unavailable', detail: '公式画面では未表示。' };
  const html = main(page(input, 'aio'));
  assert.match(part(html, 'aio-summary'), /対応が必要な要因「印要因の題」の不足と取り組みを確かめる/);
  assert.doesNotMatch(html, /。。/);
});

test('外部由来の文字列は、要点・関連画面・効果測定待ちでも必ずescapeする', () => {
  const input = full();
  const attack = '<img src=x onerror=alert(1)>';
  input.insights.aio.cycle.official.signals[0].reason = attack;
  input.insights.aio.cycle.current_results[0].found[0].text = attack;
  input.insights.aio.cycle.current_results[3].found[0].text = attack;
  input.insights.aio.visibility.index.detail = attack;
  input.insights.aio.bing_webmaster.ai_performance = { status: 'unavailable', detail: attack };
  input.insights.aio.bing_webmaster.search = { status: 'error', detail: attack };
  input.insights.aio.visibility.findings.items[0].title = attack;
  for (const view of ['overview', 'search', 'aio']) assert.doesNotMatch(page(input, view), /<img src=x/);
});

const openLedger = () => ({ updated_at: '2027-01-05T07:40:00+09:00', open: [
  { key: 'interview:a', owner: 'owner', title: '印本人への質問', detail: '回答待ち', next_action: '印質問に答える', first_seen: '2026-12-24T07:00:00+09:00', attempts: 3 },
  { key: 'round:2027-01-05-07', owner: 'auto', title: '印自動の再試行', next_action: '印再試行', first_seen: '2027-01-05T07:00:00+09:00', attempts: 1 }],
  resolved: [{ title: '印終えた作業', resolution: 'done', resolved_at: '2027-01-04T19:00:00+09:00' }, { title: '印置き換えた公開', resolution: 'superseded', resolved_at: '2027-01-04T18:00:00+09:00' }, { title: '印手動の統合', resolution: 'merged_manually', resolved_at: '2027-01-04T17:30:00+09:00' }, { title: '印期限切れ', resolution: 'expired', resolved_at: '2027-01-04T17:00:00+09:00' }], missed: [{ date: '2027-01-03', slot: 13, detail: '印欠測の扱い' }] });

test('自動処理だけが残る回と手動確認できる回で、概要の案内と作業の表示をそろえる', () => {
  const input = full();
  const cycle = input.insights.aio.cycle;
  cycle.open_items = openLedger();
  cycle.open_items.open = [{key: 'waiting:brand-source-check', owner: 'manual', reason_code: 'brand-source-check', title: '指名回答の根拠',
    detail: '<img src=x onerror=alert(1)>', next_action: '公式ページの原文を読む', attempts: 1}];
  const summary = page(input, 'search');
  const visible = closedRemoved(part(summary, 'open-items'));
  assert.match(visible, /指名回答の根拠[\s\S]*公式ページの原文を読む/);
  assert.doesNotMatch(visible, /<img src=x/);
  const overview = main(page(input, 'overview'));
  assert.match(overview, /手動で確認できる改善候補 1件/);
  assert.doesNotMatch(overview, /必要な操作はありません/);
  cycle.open_items.open = [];
  assert.doesNotMatch(main(page(input, 'overview')), /手動で確認できる改善候補/);
});

test('未完了の作業は本人の操作を最初に見せ、欠測と完了を区別し、概要の要対応からたどれる', () => {
  const input = full();
  input.insights.aio.cycle.open_items = openLedger();
  const html = page(input, 'search'), section = part(html, 'open-items');
  assert.match(section, /未完了 2件（本人の操作待ち 1件・自動で継続 1件/);
  const visible = closedRemoved(section);
  assert.ok(visible.includes('印質問に答える'));
  assert.ok(!visible.includes('印自動の再試行') && section.includes('印自動の再試行'));
  assert.match(section, /印終えた作業[\s\S]*完了を確認[\s\S]*印置き換えた公開[\s\S]*後の編集で置き換え[\s\S]*印手動の統合[\s\S]*手動で統合[\s\S]*印期限切れ[\s\S]*評価しないまま引き継ぐ日数を過ぎた/);
  assert.ok(section.includes('印欠測の扱い'));
  for (const view of ['search', 'aio']) assert.match(page(input, view), /本人の操作が必要な作業 1件[\s\S]*view=search#open-items/);
  input.insights.aio.cycle.open_items = { ...openLedger(), open: [] };
  const empty = page(input, 'search');
  assert.match(part(empty, 'open-items'), /未完了の作業はありません/);
  assert.ok(!empty.includes('本人の操作が必要な作業 1件'));
  delete input.insights.aio.cycle.open_items;
  assert.ok(!page(input, 'search').includes('id="open-items"')); // 記録がないことを「未完了なし」と見せない
});

test('各回の統合改善は2027年以降も続く', () => {
  const input = full();
  Object.assign(input.insights.aio.cycle, { date: '2027-02-01', review_hours: [7], review_minute: 30 });
  input.insights.aio.cycle.round_evaluations = [{ slot: 7, minute: 30, status: 'skipped', detail: '印見送りの根拠' }];
  const section = part(page(input, 'search'), 'improvement-cycle');
  assert.match(section, /各回の評価結果と今後の方針/);
  assert.match(section, /2027-02-01 7:30の回[\s\S]*変更見送り[\s\S]*印見送りの根拠/);
  assert.doesNotMatch(section, /実行待ち/);
  input.insights.aio.cycle.round_evaluations = [];
  assert.match(part(page(input, 'search'), 'improvement-cycle'), /7:30の回は実行待ちです/);
});

test('各回の掲載結果・前回との差・判断・今後の方針を示し、前日以前も日ごとに残す', () => {
  const input = full(), cycle = input.insights.aio.cycle;
  Object.assign(cycle, { date: '2026-12-25', improvement: { ...cycle.improvement, detail: '印重複' }, round_evaluations: [
    { date: '2026-12-25', slot: 13, run_status: 'ok', results: [{ group: 'google-local', planned: 35, observed: 0, hits: null, compared: 0 }], policy: ['印評価後の方針'] },
    { date: '2026-12-25', slot: 7, status: 'updated', detail: '印<b>反映', policy: ['印次の確認', '印観測の継続'], release: { status: 'published', detail: '印公開' }, publication: { state: 'verified', label: '本番確認済み' }, editorial: { status: 'rejected', detail: '印照合' }, results_after_decision: true,
      results: [{ group: 'google', planned: 35, observed: 34, hits: 9, first: 4, compared: 30, gained: 2, lost: 1, up: 3, down: 0 }, { group: 'ai', planned: 50, observed: 41, hits: 0, first: null, compared: 8, gained: 0, lost: 0 }] },
    { date: '2026-12-24', slot: 19, status: 'skipped', detail: '印前日の判断', policy: ['印前日の方針'], results: [] },
    { date: '2026-12-23', slot: null, status: 'pending', detail: '印1日1回の判断', policy: [], results: [] }] });
  const html = page(input, 'search'), section = part(html, 'improvement-cycle');
  assert.match(section, /34\/35語を確認し、公式サイトの掲載は9語（1位 4語）。前回と比べられた30語のうち、新たに掲載 2・掲載されなくなった 1・順位が上昇 3</);
  assert.match(section, /AIの回答：41\/50問を確認し、公式サイトの掲載は0問。前回と比べられた8問のうち、変化なし/);
  assert.match(section, /Google検索（明石）：取得できず（予定35語）/);
  assert.match(section, /13:00の回[\s\S]*評価待ち[\s\S]*印評価後の方針[\s\S]*7:00の回[\s\S]*本番確認済み[\s\S]*印&lt;b&gt;反映[\s\S]*印次の確認[\s\S]*印観測の継続[\s\S]*検収で不合格：印照合/);
  assert.match(section, /取り直した分は、この回の判断には使っていません/);
  assert.match(section, /11:00の回は実行待ちです/);
  assert.match(section, /<summary>2026-12-24の評価と方針<\/summary>[\s\S]*印前日の方針[\s\S]*<summary>2026-12-23の評価と方針<\/summary>[\s\S]*2026-12-23の評価[\s\S]*印1日1回の判断/);
  assert.ok(html.indexOf('id="improvement-cycle"') < html.indexOf('id="search-traffic"'));
  assert.match(part(page(input, 'aio'), 'related'), /\?view=search#improvement-cycle/);
});

test('変更した回は、本番で確かめるまでどの画面でも公開待ちと示す', () => {
  const input = full(), cycle = input.insights.aio.cycle, record = { ...input.insights.improvements[0], status: 'updated' };
  for (const [publication, label, others] of [[undefined, '公開待ち', /反映済み|本番確認済み/], [{ state: 'waiting', label: '公開待ち' }, '公開待ち', /反映済み|本番確認済み/],
    [{ state: 'verified', label: '本番確認済み', verified_at: '2026-12-25T07:40:00+09:00' }, '本番確認済み', /反映済み|公開待ち/], [{ state: 'withdrawn', label: '公開せずに終了' }, '公開せずに終了', /反映済み|本番確認済み|公開待ち/]]) {
    cycle.round_evaluations = [{ date: cycle.date, slot: 7, status: 'updated', policy: ['印方針'], results: [], publication }];
    input.insights.improvements = [{ ...record, publication }];
    const views = { overview: main(page(input, 'overview')).match(/<dt>サイトの変更<\/dt><dd>.*?<\/dd>/s)[0], search: part(page(input, 'search'), 'improvement-cycle'), improvements: part(page(input, 'improvements'), 'improvements') };
    for (const [view, html] of Object.entries(views)) {
      assert.ok(html.includes(label), `${view}: ${label}`);
      assert.doesNotMatch(html, others, view);
    }
  }
});

test('検索とAIの参考情報を各一覧にまとめ、旧集計で取れていない媒体は0件と書かない', () => {
  const html = main(page(full(), 'search')), board = part(html, 'search-last');
  for (const view of ['search','aio','overview']) {
    assert.doesNotMatch(main(page(full(), view)), /過去の自動検索の記録|最後の自動検索の結果|今後は増えません|すべて止めました|#search-last/);
  }
  assert.match(html, /id="search-terms"[^]*?id="search-last"[^]*?id="search-improvement"/);
  assert.match(main(page(full(), 'aio')), /id="aio-local"[^]*?id="ai-last"[^]*?id="aio-reasons"[^]*?id="brand-service"/);
  assert.match(board, /公式サイトが出たのは、Google検索（東京）で35語中9語、Google検索（明石）で12語中2語。Bing検索は、取れた記録がありません。/);
  const cards = board.split('<li class="result-card">').slice(1);
  assert.equal(cards.length, 3);
  assert.match(cards[0], /前回も調べた30語：<span class="signal signal-up">[^]*?新しく出た 2[^]*?<span class="signal signal-down">[^]*?出なくなった 1<[\s\S]*12月25日 7:00の回</);
  assert.match(cards[1], /12月24日 13:00の回・予定35語のうち12語まで確認[\s\S]*この後の回は取得できていません/);
  assert.match(cards[2], /—<small>記録なし<[\s\S]*掲載の有無は未確認です/);
  assert.doesNotMatch(cards[2], />0</);
  const ai = part(main(page(full(), 'aio')), 'ai-last');
  assert.match(ai, />1<small>\/ 10問で掲載[\s\S]*判定できない 3問（掲載なしには数えません）[\s\S]*前回と比べられる記録はまだありません/);
  assert.match(closedRemoved(ai), /印AIの質問[\s\S]*あり/);
  for (const view of ['aio', 'search']) assert.doesNotMatch(main(page(full(), view)), />(?:chatgpt-web|google-local)[・<]/);
});

test('今日の要点は、成果と公式の実績から選んだ候補を先に示し、過去の自動検索を今の結果に見せない', () => {
  const input = full();
  input.scopes.ga4.comparison_start = '2026-12-23';
  input.scopes.overall.comparison_start = '2026-12-26';
  input.insights.aio.cycle.official.signals[0].reason = '印<選んだ理由>';
  const overview = main(page(input, 'overview')), board = part(overview, 'latest-results');
  assert.ok(overview.indexOf('直近7日の成果') < overview.indexOf('改善の候補と、次にすること'));
  assert.ok(overview.indexOf('admin-comparison') > overview.indexOf('直近7日の成果'));
  assert.match(overview, /検索の表示・クリックの比較基準日 2026-12-26/);
  assert.match(board, /検索実績に基づく改善候補 1件[\s\S]*印&lt;選んだ理由&gt;[\s\S]*印根拠1／印根拠2/);
  assert.match(board, /8日分（12月26日〜1月2日）の実績[\s\S]*1月5日に確認/);
  assert.match(board, /サイトの変更<[\s\S]*変更見送り[\s\S]*12月27日 11:00の回[\s\S]*次にすること<\/dt><dd>印今後の方針<[\s\S]*次の確認<\/dt>/);
  assert.doesNotMatch(board, /印2つ目|印前日の方針|35語中/);
  const search = main(page(input, 'search'));
  assert.doesNotMatch(part(search, 'search-summary'), /35語中|印両方の語/);
  assert.match(part(search, 'top-pages'), /まだ読んだページはありません。本人が選んだURLを渡すと/);
  assert.doesNotMatch(part(main(page(input, 'aio')), 'aio-summary'), /10問中1問|印AIの質問/);
});

test('自動検索を止めた後の候補は、確認前・集計待ち・候補なしを別の状態として示す', () => {
  const cycle = official => ({ official });
  assert.match(officialBoard(cycle()), /次の確認が終わると表示します/);
  const waiting = officialBoard(cycle({ date: '2026-12-27', from: null, end: '2026-12-24', days: 0, signals: [{ kind: '新しい種類', path: '/', reason: '印', evidence: [] }] }));
  assert.match(waiting, /比較基準日以降の集計は、まだ届いていません/);
  assert.match(waiting, /新しい種類/);
  assert.match(officialBoard(cycle({ date: '2027-01-05', from: '2026-12-26', end: '2027-01-02', days: 8, signals: [] })), /検索実績に基づく改善候補はありません/);
});

test('検索語の順位表は、表示がなかった語も同じ行形式にし、調べられなかった媒体を区別する', () => {
  const last = part(main(page(full(), 'search')), 'search-last'), visible = closedRemoved(last);
  const cells = text => [...visible.slice(visible.indexOf(`>${text}<`)).split('</tr>')[0].matchAll(/<td[^>]*>([^<]*)</g)].map(match => match[1]);
  assert.deepEqual(cells('印両方の語'), ['2位', '1位']);
  assert.deepEqual(cells('印東京だけ不掲載'), ['表示なし', '5位']);
  assert.deepEqual(cells('印順位不明の語'), ['表示あり（順位不明）', '未確認']);
  assert.deepEqual(cells('印どちらもなし'), ['表示なし', '表示なし']);
  assert.ok(visible.indexOf('印両方の語') < visible.indexOf('印東京だけ不掲載'));
});

test('検索地点と語の先頭の地域を分け、兵庫県と兵庫をまとめ、地域名のない語を残す', () => {
  const input = full();
  input.insights.aio.cycle.current_results = [
    boardRow('google', { observed: 4, found: [{ text: '明石 AI 業務自動化', rank: 2 }, { text: '兵庫県 AI 自動化', rank: 1 }],
      absent: ['日報 記録 明石', '明石 AI 業務改善'] }),
    boardRow('google-local', { observed: 2, found: [], absent: ['明石 AI 業務自動化','兵庫 AI 自動化'] }),
  ];
  const html = part(page(input, 'search'), 'search-last');
  assert.match(html, /検索語の地域[\s\S]*明石<\/th><td[^>]*>1\/2語（50%）<[^]*?>0\/1語（0%）/);
  assert.match(html, /兵庫<\/th><td[^>]*>1\/1語（100%）<[^]*?>0\/1語（0%）/);
  const start = html.indexOf('<h4>明石（2語）'), next = html.indexOf('<h4>兵庫（2語）');
  assert.ok(start >= 0 && next > start);
  assert.match(html.slice(start, next), /明石 AI 業務自動化[\s\S]*?2位[\s\S]*?表示なし[\s\S]*?明石 AI 業務改善/);
  assert.match(html.slice(next), /兵庫県 AI 自動化[\s\S]*?兵庫 AI 自動化[\s\S]*?その他の検索語[\s\S]*?日報 記録 明石/);
});

test('過去の順位を重点語と照合し、地域の違う語と記録のない語に順位を付けない', () => {
  const input = full();
  input.scopes.queries.watch = ['明石 AI 業務自動化', '兵庫 AI 業務自動化', '明石 競合AI', '兵庫 競合AI']
    .map(term => ({ term, path: '/' }));
  input.insights.aio.cycle.current_results = [
    boardRow('google', { observed: 4, found: [{ text: '明石 ai 業務自動化', rank: 1 }, { text: '明石 AI 議事録 自動化', rank: 2 }],
      absent: ['兵庫 転記ミス 防止', '明石 ChatGPT 研修'] }),
    boardRow('bing', { observed: 1, absent: ['兵庫 競合AI'] }),
  ];
  const html = part(page(input, 'search'), 'search-last');
  assert.doesNotMatch(html, /議事録|転記ミス|ChatGPT 研修/);
  assert.match(html, /href="#search-region-1">兵庫<[^]*?id="search-region-1"><h4>兵庫/);
  assert.match(html, /明石（1語）[^]*?表示あり 1語・確認した範囲で表示なし 0語/);
  assert.match(html, /明石 AI 業務自動化[^]*?1位[^]*?未確認/);
  assert.match(html, /兵庫（1語）[^]*?表示あり 0語・確認した範囲で表示なし 1語/);
  assert.match(html, /兵庫 競合AI[^]*?未確認[^]*?表示なし/);
  assert.doesNotMatch(html, /明石 競合AI|兵庫 AI 業務自動化|35語中/);
  assert.match(html, /2026-12-25/);
  input.insights.aio.cycle.current_results[1].observed = 2;
  input.insights.aio.cycle.current_results[1].absent.push('明石 ＡＩ　業務自動化');
  assert.match(part(page(input, 'search'),'search-last'), /明石 AI 業務自動化[^]*?1位[^]*?表示なし/);
  assert.doesNotMatch(part(page(input,'search'),'search-summary'), /#search-last|表示なしの語/);
  input.scopes.queries.watch = [{ term:'神戸 AI 研修', path:'/' }];
  assert.doesNotMatch(page(input,'search'), /id="search-last"/);
});

test('次の確認は日本時間の時刻で示し、確認中と当日の回の後を区別する', () => {
  const cycle = { date: '2026-12-27', review_hours: [11], runs: [] };
  assert.deepEqual(['10:59', '11:00'].map(time => nextReview(cycle, Date.parse(`2026-12-27T${time}:00+09:00`))), ['今日 11:00', '明日 11:00']);
  assert.equal(nextReview({ ...cycle, runs: [{ date: '2026-12-27', slot: 11, status: 'running' }] }), '11:00の回を確認中');
  assert.equal(nextReview({ ...cycle, review_hours: [] }), '');
  const morning = { ...cycle, review_hours: [7], review_minute: 30 };
  assert.deepEqual(['07:29', '07:30'].map(time => nextReview(morning, Date.parse(`2026-12-27T${time}:00+09:00`))), ['今日 7:30', '明日 7:30']);
});

test('本人ヒアリングと、検索を進めるための操作を二重に数えない', () => {
  const input = full();
  input.insights.owner_interviews = [{ id: 'a', status: 'pending' }];
  input.insights.aio.cycle.open_items = { open: [{ key: 'interview:a', owner: 'owner' }, { key: 'login', owner: 'owner' }, { key: 'auto', owner: 'auto' }] };
  assert.match(part(main(page(input, 'overview')), 'latest-results'), /本人ヒアリング 1件が確認待ちです[\s\S]*検索・改善を進めるための操作 1件/);
  input.insights.owner_interviews = [];
  input.insights.aio.cycle.open_items = { open: [] };
  assert.match(part(main(page(input, 'overview')), 'latest-results'), /本人の操作<\/dt><dd>必要な操作はありません/);
});

test('通常検索とAI引用の再確認を分け、欠測・更新直後・単発の結果を改善根拠にしない', () => {
  const input = full();
  const cycle = input.insights.aio.cycle;
  const path = '/services/';
  cycle.plan = { web_queries: [{ id: 'W1', text: '検索語<確認>', path }], questions: [{ id: 'Q1', text: '生成AIへの質問', path }] };
  const row = { scope: 'web', id: 'W1', provider: 'bing', path, dates: ['2026-12-22','2026-12-21'] };
  const memory = input.insights.search_memory = {
    as_of: cycle.date, search_end: input.scopes.overall.end,
    active: [{ ...row, state: 'listed' }, { ...row, scope: 'ai', provider: 'gemini-web', id: 'Q1', state: 'absent' }],
    review: ['unknown','changed','waiting','single'].map(state => ({ ...row, state })),
    missing_by_scope: { web: 501, ai: 302 }, missing_periods: [],
    pages: [{path: '/new/', indexed: false, ga4: 'unseen'}, {path: '/', indexed: true, ga4: 'incomplete'}],
    metrics: [{ scope: 'overall', path, previous: [100, 3], current: [100, 5] }],
  };
  input.scopes.overall.missing = [];
  input.scopes.overall.previous_missing = [];
  const summary = part(page(input,'search'), 'search-summary');
  assert.match(summary, /href="#search-queries"/);
  assert.match(summary, /href="#search-verification"/);
  assert.match(part(page(input,'aio'), 'aio-summary'), /href="#aio-verification"/);
  const search = part(page(input,'search'), 'search-verification');
  assert.match(search, /検索語&lt;確認&gt;/);
  assert.match(search, /両日とも確認 1件/);
  assert.match(search, /再確認待ち 4件/);
  assert.match(search, /501件/);
  assert.match(search, /閲覧行なし/);
  assert.match(search, /集計不足/);
  assert.match(search, /URL検査と内部リンク/);
  cycle.search_stopped_on = '2026-12-26';
  const archived = part(page(input, 'search'), 'search-verification');
  assert.doesNotMatch(archived, /画面の自動検索は/);
  assert.match(archived, /公開ページの登録と閲覧/);
  assert.doesNotMatch(archived, /再確認待ち|検索語&lt;確認&gt;/);
  delete cycle.search_stopped_on;
  assert.match(search, /3% → <span class="signal signal-up">.*?<\/span>5%/);
  assert.doesNotMatch(search, /生成AIへの質問|302件/);
  const ai = part(page(input,'aio'), 'aio-verification');
  assert.match(ai, /生成AIへの質問/);
  assert.match(ai, /両日とも取得範囲で未確認 1件/);
  assert.match(ai, /302件/);
  assert.doesNotMatch(ai, /3% → 5%|検索語&lt;確認&gt;/);
  input.scopes.overall.previous_missing = ['2026-12-12'];
  assert.match(part(page(input, 'search'), 'search-verification'), /ページ比較を保留/);
  input.scopes.overall.previous_missing = [];
  memory.active.push({ ...row, state: 'absent', placement: 'other', shared_hosts: 2 });
  memory.review.push({ ...row, state: 'changed', placement: 'target', previous_placement: 'outside' });
  memory.api_comparison = [{profile: 'pilot', provider: 'google', paired: 2, google_only: 1, target_same: 1}];
  const gaps = part(page(input,'search'), 'search-verification');
  assert.match(gaps, /自社の別ページのみ/);
  assert.match(gaps, /共通の外部サイト 2件/);
  assert.match(gaps, /取得範囲に自社なし → 対象ページあり/);
  assert.match(gaps, /検索APIとGoogle検索画面の照合/);
  assert.doesNotMatch(part(page(input,'aio'), 'aio-verification'), /共通の外部サイト|検索APIとGoogle/);
  memory.search_end = '2026-12-11';
  assert.match(part(page(input,'search'), 'search-verification'), /ページ比較を保留/);
  memory.as_of = '2026-11-01';
  assert.match(part(page(input,'aio'), 'aio-verification'), /基準日/);
  delete input.insights.search_memory;
  assert.doesNotMatch(page(input, 'search'), /id="search-verification"/);
});

test('検索語の上位50件以降も含め、施策・前期比は同じ語句とページの一致した集計に限る', () => {
  const input = full();
  const terms = input.scopes.queries;
  const path = '/services/';
  const query = '説明<提案>';
  const id = 'query-00000001';
  terms.current = { [path]: { [query]: [100, 1], ...Object.fromEntries(Array.from({length: 51}, (_, i) => ['質問' + i, [20, 2]])) } };
  terms.previous = { [path]: { [query]: [120, 6] } };
  terms.targets = { [query]: ['/services'], '質問0': ['/faq/'] };
  terms.missing = terms.previous_missing = [];
  input.insights.end = terms.end;
  input.insights.acquisition = { queries: [{ query, path, impressions: 100, clicks: 1, recommendation_id: id }] };
  input.insights.recommendations.push({ id, title: query, why: '改善理由', metric: '検索語のクリック率' });
  const queries = () => part(page(input, 'search'), 'search-queries');
  assert.match(queries(), /ほかの検索語と訪問先 2件/);
  assert.match(queries(), /説明&lt;提案&gt;/);
  assert.match(queries(), /action-query-00000001/);
  assert.match(queries(), /予定ページと一致/);
  assert.match(queries(), /予定先を確認/);
  assert.match(queries(), /同じ語句なし/);
  assert.match(queries(), /5%/);
  assert.doesNotMatch(queries(), /説明<提案>/);
  terms.current[path][query][1] = 2;
  assert.doesNotMatch(queries(), /action-query/);
  terms.current[path][query][1] = 1;
  terms.missing = ['2026-12-13'];
  assert.doesNotMatch(queries(), /action-query|5%/);
  assert.match(queries(), /保留/);
  assert.match(queries(), /2026-12-13/);
  terms.missing = [];
  terms.previous_missing = ['2026-12-10'];
  assert.match(queries(), /前期比は集計待ち/);
  assert.doesNotMatch(queries(), /action-query|5%/);
});

test('重点検索語をページ間で合算し、クリックなしと実績を確認できない語を区別する', () => {
  const input = full(), terms = input.scopes.queries;
  terms.watch = [
    { term: '明石 ＡＩ 業務効率化', path: '/', priority: true },
    { term: '神戸 AI 業務改善', path: '/services/', priority: false },
    { term: '兵庫 AI 業務効率化', path: '/', priority: true },
    { term: '印<未確認>', path: '/services/', priority: false },
  ];
  terms.current = { '/': { '明石 ai 業務効率化': [4, 2] }, '/services/': {
    '明石 AI  業務効率化': [5, 0], '神戸 AI 業務改善': [7, 0], '兵庫 AI 業務効率化 企業': [22, 3] } };
  terms.missing = [];
  const html = () => page(input, 'search');
  assert.match(part(html(), 'search-summary'), /href="#search-keywords"/);
  const report = () => part(html(), 'search-keywords');
  assert.doesNotMatch(report(), /地域の検索語と案内先/);
  input.insights.regional_routes = [{ query: '神戸 AI 業務改善', role: '想定外', primary: '/', path: '/services/',
    impressions: 7, clicks: 0, position: 5, days: 3 }];
  assert.match(report(), /地域の検索語と案内先[^]*?神戸 AI 業務改善[^]*?想定外[^]*?5位/);
  assert.match(report(), /クリックあり 1件、表示のみ 1件、表示未確認 2件/);
  assert.match(report(), /地域名別の検索実績[\s\S]*?明石<\/th>[\s\S]*?>9<[^]*?>2</);
  assert.match(report(), /明石 ＡＩ 業務効率化[\s\S]*?>9<[^]*?>2<[^]*?サービス一覧/);
  assert.match(report(), /神戸 AI 業務改善[\s\S]*?>7<[^]*?>0</);
  assert.match(report(), /兵庫 AI 業務効率化<\/th>[\s\S]*?表示未確認/);
  assert.match(report(), /印&lt;未確認&gt;/);
  assert.doesNotMatch(report(), /印<未確認>|業務効率化 企業/);
  terms.current = {};
  terms.comparison_start = '2026-12-26';
  terms.missing = Array.from({ length: 7 }, (_, i) => '2026-12-' + (12 + i));
  terms.collection = { excluded_days: terms.missing };
  assert.match(report(), /集計待ち[\s\S]*2026-12-26より前の7日分を除外/);
  assert.doesNotMatch(report(), /地域の検索語と案内先|表示未確認 4件|>0<\/td>/);
  assert.doesNotMatch(part(html(), 'search-queries'), /未取得日 2026/);
});


test('地域別と同じ質問・媒体・日時の回答は一度だけ載せ、別の回や地域外の質問は区別する', () => {
  const input = full();
  const data = input.insights.aio.cycle.current_results.at(-1);
  const question = data.found[0].text;
  data.absent = [];
  const answer = {state:'cited', date:data.date, slot:data.slot, cited_path:'/'};
  input.regional_ai = { archive_end:data.date, prompts:[
    {id:'a',region:'明石',topic:'業務改善',question,results:{[data.group]:answer}},
  ] };
  const show = () => main(page(input,'aio'));
  const html = show();
  assert.equal(html.split(question).length - 1, 1);
  assert.match(html, /href="#ai-same"[^]*id="ai-same">同じ質問でAI別に比べる/);
  assert.doesNotMatch(html, /id="ai-last"|5媒体で比較できる過去|10問中1問/);
  data.absent = ['別の質問'];
  assert.match(part(show(),'ai-last'), /別の質問/);
  data.slot = 13;
  assert.match(part(show(),'ai-last'), /印AIの質問/);
  data.slot = answer.slot;
  answer.state = 'unclear';
  assert.match(part(show(),'ai-last'), /印AIの質問/);
  answer.state = 'cited';
  input.regional_ai.other = [{region:'明石',question:'別の質問',results:{[data.group]:{...answer,state:'absent'}}}];
  assert.doesNotMatch(show(), /id="ai-last"/);
});

test('地域別にある回答と同じ質問への別媒体の掲載なし・未確認・掲載を一覧で区別する', () => {
  const input = full();
  const cycle = input.insights.aio.cycle;
  const question = '神戸<比較>';
  cycle.current_results = [
    boardRow('chatgpt-web', {found:[{text:question,rank:null}]}),
    boardRow('claude-web', {observed:1, absent:[question]}),
    boardRow('gemini-web', {observed:1, absent:['別の地域の質問']}),
    boardRow('copilot-web', {observed:1, found:[{text:'会社への質問',rank:null}]}),
  ];
  input.regional_ai = {archive_end:'2026-12-25',prompts:[{
    id:'a',region:'神戸',topic:'相談',question,results:{'chatgpt-web':{date:'2026-12-25',slot:7,state:'cited'}},
  }]};
  const html = part(page(input,'aio'),'ai-last');
  assert.match(html,/Copilot/);
  assert.doesNotMatch(html, /ChatGPT|神戸<比較>/);
  const matrix = [...html.matchAll(/<tr[^>]*>(.*?)<\/tr>/gs)].map(row =>
    [...row[1].matchAll(/<t[hd][^>]*>(.*?)<\/t[hd]>/gs)].map(cell => cell[1]));
  assert.deepEqual(matrix, [
    ['質問','Gemini','Claude','Copilot'],
    ['会社への質問','未確認','未確認','あり'],
    ['神戸&lt;比較&gt;','未確認','なし','未確認'],
    ['別の地域の質問','なし','未確認','未確認'],
  ]);
});

test('照合先が明示的に空なら重点語から外した順位と空の地域比較を復活させない', () => {
  const input = full();
  input.scopes.queries.watch = [];
  assert.doesNotMatch(page(input, 'search'), /id="search-last"|印両方の語/);
});

test('公開の応答だけの失敗をGoogleの登録不足にしない',()=>{
  const input=full();
  Object.assign(input.insights.aio.visibility.index,{judged_count:1,total:1,checks:[{verdict:'PASS'}],
    public_checks:[{path:'/',status:'ok',response_checks:[{path:'www',status:'fail'}]}]});
  const html=main(page(input,'search'));
  assert.match(part(html,'search-availability'),/公開に要対応/);
  assert.match(part(html,'search-summary'),/公開検査で要対応 1件/);
  assert.doesNotMatch(html,/検索への登録に要対応/);
  Object.assign(input.insights.aio.visibility.index,{public_checks:[],indexed_count:0,registration_waiting:true});
  assert.doesNotMatch(part(main(page(input,'search')),'search-summary'),/登録に要対応/);
});

test('表示の欠損を概要、検索、検索語との比較、施策で0回や減少にしない',()=>{
  const input=full();
  for(const current of [{'/':[null,2]},{'/':[1,2],'/a/':[-1,0]}]){
    input.scopes.overall.current=current;
    assert.match(main(page(input,'overview')), /検索表示<\/span><strong class="tile-value">—/);
    assert.match(main(page(input,'reach')), /Google検索の表示<\/span><strong class="tile-value">—/);
    const html=main(page(input,'search'));
    assert.match(part(html,'search-summary'),/まだ数字がないもの：Google検索の表示回数/);
    assert.match(part(html,'search-queries'),/同じ7日間の表示回数は集計待ち/);
    assert.match(main(page(input,'actions')), /表示未取得/);
  }
  input.scopes.overall.current={'/':[0,0]};
  assert.match(main(page(input,'search')),/検索全体の表示 <strong>0回/);
  assert.match(main(page(input,'reach')), /Google検索の表示<\/span><strong class="tile-value">0/);
});

test('相談ページへのクリックに欠損や負数があれば合計を出さない',()=>{
  const input=full();
  for(const count of [null,-1]){
    input.scopes.ga4.current.events={'/ / contact_guide_click':count,'/a/ / contact_guide_click':2};
    assert.match(part(main(page(input,'destinations')),'form-journey'),/相談ページへのクリック<\/span><strong class="tile-value">—/);
    assert.match(main(page(input,'actions')), /相談ページへ 未取得/);
  }
});
