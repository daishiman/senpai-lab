// 検索・AI引用・クリック先・次の施策の構成と、欠測の書き分けを確かめる。値はすべて合成データ。
import test from 'node:test';
import assert from 'node:assert/strict';
import { adminDashboard } from './dashboard.mjs';
import { nextSearch, officialBoard } from './result-board.mjs';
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
const cleanGoogle = { session: 'fresh-browser-context', account: 'signed-out', query_confirmed: true, initial_cookie_count: 0, cache_disabled: true,
  language_requested: 'ja', region_requested: 'jp', personalization: 'disabled-requested', location_method: 'simulated-device', city_requested: '東京', location_text: '印位置' };
const cleanBing = { ...cleanGoogle, personalization: 'fresh-session', location_method: undefined, city_requested: undefined };
const metric = (positive, negative, unknown = 0) => ({ positive, negative, unknown, eligible: positive + negative + unknown });
const quality = (provider, observed, extra = {}) => ({ provider, question_kind: 'discovery', planned: 7, observed, partial: 0, repeated_days: observed ? 41 : 0, confounded: observed ? 43 : 0,
  metrics: observed ? { citation: metric(1, 2), mention: metric(2, 1), candidate: metric(0, 3), recommendation: metric(0, 0, 3) } : {},
  accuracy_correct: observed ? 11 : 0, accuracy_incorrect: observed ? 12 : 0, accuracy_unreviewed: observed ? 13 : 0,
  comparison_aligned: observed ? 21 : 0, comparison_misaligned: observed ? 22 : 0, comparison_unreviewed: observed ? 23 : 0, ...extra });
const observation = (provider, kind, id, extra = {}) => ({ provider, kind, id, query: `印${id}`, hit: true, target_hit: true, position: 3, result_count: 9, citation_position: 2,
  search_context: provider === 'bing' ? cleanBing : cleanGoogle, history: [{ date: '2026-12-22', slot: 7, target_hit: true, hit: true }], ...extra });

function full() {
  const input = structuredClone(snapshotV2);
  input.insights.aio = {
    end: '2026-12-18', status: 'observed', detail: '印Codex定点の詳細',
    questions: [{ question: '印Codex質問', cited: true, target: '/印対応/', official_urls: 1, provider: 'codex' }],
    history: [{ date: '2026-12-11', judged: 31, cited: 17, status: 'ok' }],
    visibility: {
      index: { date: '2026-12-23', checked_at: '印登録検査の時刻', status: 'warning', detail: '印登録状態の詳細', indexed_count: 1, judged_count: 2, total: 3, sitemap_registered: true,
        public_checks: [{ path: '/印公開検査', status: 'ok', detail: '印公開検査の詳細' }],
        checks: [{ url: 'https://senpai-lab.com/印登録URL/', verdict: 'PASS', coverage: '印登録済みの判定' }, { url: 'https://senpai-lab.com/b/', verdict: 'NEUTRAL', coverage: '印未登録の理由' }] },
      independent: [{ id: 'Q001', question: '印比較質問', target: '/印比較対象/', providers: [{ provider: 'claude', cited: true, date: '2026-12-22', leading_example: '印冒頭候補' }, { provider: 'codex', cited: false, date: '2026-12-22', mentioned: true }] }],
      google_overviews: { observed_at: '印AI概要の時刻', condition: '印AI概要の条件', observations: [{ query_id: 'O1', query: '印AI概要の語', overview_seen: true, official_link_observed: false, detail: '印AI概要の範囲' }] },
      google_ai_mode: { observed_at: '印AIモードの時刻', condition: '印AIモードの条件', observations: [{ query_id: 'M1', query: '印AIモードの語', answer_seen: true, official_link_observed: true, detail: '印AIモードの範囲' }] },
      chatgpt_search: { observed_at: '印ChatGPTの時刻', condition: '印ChatGPTの条件', observations: [{ query_id: 'C1', query: '印ChatGPTの語', answer_seen: true, official_link_observed: true, detail: '印ChatGPTの範囲' }] },
      google_results: { observed_at: '印実画面の時刻', condition: '印実画面の条件', observations: [{ query_id: 'G1', query: '印実画面の語', displayed_source_count: 9, official_link_observed: true, first_position: 4, detail: '印実画面の範囲', search_context: cleanGoogle }] },
      web_search: { observed_at: '印Web検索の時刻', condition: '印Web検索の条件', observations: [{ query_id: 'W1', query: '印Web検索の語', displayed_source_count: 8, official_link_observed: true, detail: '印Web検索の範囲' }] },
      findings: { date: '2026-12-23', reference: '印参考サイト', items: [
        { title: '印要因の題', status: '対応必要', gap: '印不足', action: '印取り組み', validation: '印確かめ方', observation: '印差分', effect: '印効果', sources: ['印根拠'] },
        { title: '印反映済みの題', status: '反映済み', gap: '印不足2', action: '印取り組み2', validation: '印確かめ方2', observation: '印差分2', sources: ['https://example.com/印根拠2'] }] },
    },
    bing_webmaster: { registration: { status: 'verified', detail: '印Bing登録' }, api_connection: { status: 'observed', detail: '印Bing接続' }, sitemap: { status: 'observed', detail: '印Bingサイトマップ' },
      search: { status: 'observed', scope: 'all_verticals', start: '2026-12-01', end: '2026-12-20', impressions: 7101, clicks: 7102, detail: '印Bing検索実績' },
      ai_performance: { status: 'observed', start: '2026-12-02', end: '2026-12-19', citations: 7103, average_cited_pages: 7104, detail: '印BingのAI実績',
        grounding_queries: [{ label: '印根拠検索語', citations: 7105 }], topics: [{ label: '印テーマ', citations: 7106 }], pages: [{ label: '/印引用ページ/', citations: 7107 }], time_series: [{ label: '印日別', citations: 7108 }] } },
    cycle: {
      date: '2026-12-23', web_conditions: 'fresh-signed-out', google_search_city: '東京', google_location_conditions: ['no-override', 'simulated-device'], scheduled_hours: [7, 13, 19],
      runs: [{ date: '2026-12-23', slot: 7, status: 'partial', plan_version: 'v-tokyo-device', failures: { 'chatgpt-web': '印AI失敗理由', 'gemini-Q305': '印CLI失敗理由', 'google-local': '印通常検索失敗理由' }, providers: [
        { provider: 'chatgpt-web', planned: 51, observed: 0, hits: null, role: 'primary' }, { provider: 'claude', planned: 52, observed: 42, hits: 5, role: 'fallback' },
        { provider: 'google', planned: 53, observed: 43, hits: 6, role: 'primary' }, { provider: 'web', planned: 54, observed: 44, hits: 7, role: 'fallback' }] }],
      plan: { questions: [{ id: 'Q100', text: '印AI質問文', fixed: true, focus: true, path: '/印AI照合先/' }], web_queries: [{ id: 'S100', text: '印検索語文', fixed: true, path: '/印検索照合先/' }] },
      aio_quality: { groups: [quality('claude', 3), quality('chatgpt-web', 0), quality('gemini-web', 0, { question_kind: 'brand', planned: 6101, partial: 6102 })], source_urls_total: 91,
        source_urls: [{ url: 'https://example.com/印出典候補', observations: 6103, citation_observations: 6104, verified_observations: 6105, mismatch_observations: 0 }] },
      brand_service_review: { status: 'reviewed', date: '2026-12-23', pricing_facts: pricing, rows: [{ provider: 'chatgpt-web', status: 'incorrect', observed_at: '印説明の観測時刻', checks: [{ field: '印説明の項目', status: 'incorrect', path: '/印説明の確認先/', action: 'information' }] }] },
      competitor_candidates_total: 6201, competitor_pending_total: 6202, competitor_reviewed_total: 6203,
      competitor_candidates: [{ url: 'https://example.com/印候補', observations: 6204, ai_observations: 6205, web_observations: 6206, citation_observations: 6207, best_web_position: 6208, best_ai_candidate_position: 6209, reviewed_observations: 1,
        contexts: [{ provider: 'gemini-web', question_id: 'Q9', query: '印候補の質問', date: '印候補の観測日', position: 6210 }], category_counts: { conditions_price: { confirmed: 6211, unknown: 6212 } },
        public_findings: [{ category: 'conditions_price', public_summary: '印照合の要約', question: '印本人への質問', action: 'ask_owner' }] }],
      competitor_review_queue: [{ url: 'https://example.com/印優先候補', observations: 6213, citation_observations: 6214, reason: '印確認理由', required_categories: ['expertise'] }],
      focus_results: [{ cluster: '印重点AI', provider: 'claude', observed: 6301, hits: 6302, target_hits: 6303, first: 6304 }, { cluster: '印重点検索', provider: 'web', observed: 6305, hits: 6306, target_hits: 6307, first: 6308 },
        { cluster: '印重点AI未観測', provider: 'grok-web', observed: 0 }, { cluster: '印重点検索未観測', provider: 'bing', observed: 0 }],
      regional_results: [{ region: '印地域AI', provider: 'codex', observed: 6401, hits: 6402, unlisted: 6403, rank_checked: 6404, top: 6405 }, { region: '印地域検索', provider: 'google-local', observed: 6406, hits: 6407, unlisted: 6408, rank_checked: 6409, top: 6410 },
        { region: '印地域AI未観測', provider: 'copilot-web', observed: 0 }, { region: '印地域検索未観測', provider: 'google', observed: 0 }],
      regional_gsc: [{ region: '印地域平均', start: '2026-12-14', end: '2026-12-20', days: 6, impressions: 6411, average_position: 64.12 }],
      latest: [observation('claude', 'ai', 'Q200'), observation('google', 'web', 'S200'), observation('bing', 'web', 'S201')],
      legacy_latest: [observation('grok', 'ai', 'Q300'), observation('web', 'web', 'S300')],
      verification: { date: '印別途確認日', results: [{ id: 'V1', provider: 'gemini-web', hit: true, query: '印別途確認AI', detail: '印別途確認AIの内容' }, { id: 'V2', provider: 'google', hit: false, query: '印別途確認検索', detail: '印別途確認検索の内容', search_context: cleanGoogle }] },
      round_evaluations: [{ slot: 7, status: 'updated', detail: '印統合改善の詳細', policy: ['/印改善対象/ を印次の評価に確かめる'], release: { detail: '印公開処理' }, results: [] }],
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
  assert.ok(marks.size > 150);
  assert.deepEqual([...marks].filter(mark => !union.includes(mark)), []);
  for (const note of ['検索順位は別の指標', '個別の判定', '各指標の分母', '原典との照合が必要', '回答での推薦やサイト訪問数とは別の値', '匿名化された語句と取得上限外の行を含みません', '重複があります',
    'ログイン・新規セッション', '東京回線は未確認', '検索者の所在地は確認できません', '地域住民全体の検索順位は未確認', '定期観測の集計とは別', '○は対象ページ', '媒体別の取得成功件数を母数', '候補として推奨されたかを意味しません',
    '原文と掲載条件、独立性', '認知経路の集計は未取得です']) assert.ok(union.includes(note), note);
});

test('検索とAI引用は同じ区画を重ねず、もう一方へ現在の数値つきで案内する', () => {
  const input = full();
  const search = main(page(input, 'search')), aio = main(page(input, 'aio'));
  const ids = html => [...html.matchAll(/ id="([^"]+)"/g)].map(match => match[1]);
  assert.deepEqual(ids(search).filter(id => ids(aio).includes(id) && !['main', 'admin-content', 'related'].includes(id)), []);
  for (const only of ['印優先候補', '印登録URL', '印Bing登録', '印検索語文', '印通常検索失敗理由', '印地域検索', '印統合改善の詳細']) {
    assert.ok(search.includes(only), only);
    assert.ok(!aio.includes(only), only);
  }
  for (const only of ['印AI質問文', '印AI失敗理由', '印CLI失敗理由', '印地域AI', '印テーマ', '印要因の題', '印出典候補']) {
    assert.ok(aio.includes(only), only);
    assert.ok(!search.includes(only), only);
  }
  const related = part(aio, 'related');
  assert.match(related, /6,201件[\s\S]*6,202件[\s\S]*href="\/admin\/analytics\/\?view=search#competitor-evidence"/);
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
      assert.ok(groups.length >= 4 && groups.every(([, attributes]) => !attributes.includes('open')));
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
  assert.match(aio, /AI回答で公式サイトが引用された数[\s\S]*?>1<[\s\S]*?判定できた3回答[\s\S]*?直近7日/);
  assert.match(aio, /説明の誤り・不足 1件[\s\S]*href="#brand-service"/);
  assert.match(aio, /ChatGPT・Gemini[\s\S]*印AI失敗理由/);
  const search = part(main(page(input, 'search')), 'search-summary');
  assert.match(search, /Google検索の表示回数[\s\S]*?>340<[\s\S]*?Search Console/);
  assert.match(search, /印登録状態の詳細[\s\S]*href="#search-availability"/);
  assert.match(search, /印通常検索失敗理由/);
  const empty = part(main(page({ version: 1, origin: 'https://senpai-lab.com', configured: [], scopes: {} }, 'search')), 'search-summary');
  assert.match(empty, /Search Consoleが未接続/);
  assert.doesNotMatch(empty, />0</);
});

test('観測のない媒体は件数と理由を出して分け、観測なしを「0 / 0 / 0」と表示しない', () => {
  const html = main(page(full(), 'aio'));
  const body = part(html, 'aio-quality');
  assert.match(body, /未観測の媒体・質問 2件/);
  const visible = closedRemoved(body);
  assert.match(visible, /Claude Code・用途・条件/);
  assert.doesNotMatch(visible, /ChatGPT・用途・条件/);
  assert.match(body, /Gemini・指名[\s\S]*0\/6,101（部分6,102）/);
  assert.match(body, /11 \/ 12 \/ 13/);
  assert.doesNotMatch(body, /0 \/ 0 \/ 0/);
  assert.match(html, /Gemini CLI・Q305/);
  for (const view of ['aio', 'search']) assert.doesNotMatch(main(page(full(), view)), />(?:chatgpt-web|gemini-web|claude-web|grok-web|copilot-web|google-ai-mode|google-local)[・<]/);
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
  assert.match(part(html, 'aio-summary'), /前回合格した判定/);
  const changed = structuredClone(input);
  changed.insights.aio.cycle.brand_service_review.pricing_facts = [];
  assert.doesNotMatch(part(main(page(changed, 'aio')), 'brand-service'), /前回合格した判定/);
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
  assert.match(part(main(page(input, 'aio')), 'brand-service'), /待機[\s\S]*印過去の項目/);
  review.late_reviews[0].pricing_facts = [];
  assert.doesNotMatch(part(main(page(input, 'aio')), 'brand-service'), /印過去の項目/);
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

test('判定が1問もない定点質問は、引用0問ではなく未取得として示す', () => {
  const input = full();
  const aio = input.insights.aio;
  aio.questions = [{ question: '印未判定の質問', cited: null, target: '/a/', official_urls: null, provider: 'codex' }];
  aio.history = [{ date: '2026-12-13', judged: 0, cited: 0, status: 'pending' }];
  const pending = part(main(page(input, 'aio')), 'aio');
  assert.doesNotMatch(pending, /0<small>\/0問|引用 0\/0問/);
  assert.match(pending, /<strong>—<\/strong>[\s\S]*判定できた質問はまだありません/);
  assert.match(pending, /2026-12-13<\/th><td class="num">0<\/td><td class="num">—<\/td>/);
  aio.questions = [{ ...aio.questions[0], cited: false }];
  assert.match(part(main(page(input, 'aio')), 'aio'), /0<small>\/1問/);
});

test('観測日時は日本時間の読みやすい形にそろえ、日付だけの値と日時でない値は変えない', () => {
  const input = full();
  const { visibility, cycle } = input.insights.aio;
  visibility.google_results.observed_at = '2026-12-22T18:24:27+09:00';
  visibility.google_overviews.observed_at = '2026-12-20T16:37:06.363394+00:00';
  visibility.google_ai_mode.observed_at = '2026-12-21';
  visibility.index.checked_at = '2026-12-23T05:01:02Z';
  cycle.brand_service_review.rows[0].observed_at = '2026-12-22T07:10:11+09:00';
  const search = main(page(input, 'search')), aio = main(page(input, 'aio'));
  assert.match(part(search, 'search-summary'), /確認した1語中・2026-12-22 18:24/);
  assert.match(part(search, 'google-results'), /観測 2026-12-22 18:24・/);
  assert.match(part(search, 'search-availability'), /観測 2026-12-23 14:01・/);
  assert.match(part(aio, 'google-overviews'), /観測 2026-12-21 01:37・/);
  assert.match(part(aio, 'google-ai-mode'), /観測 2026-12-21・/);
  assert.match(part(aio, 'chatgpt-search'), /観測 印ChatGPTの時刻・/);
  assert.match(part(aio, 'brand-service'), /2026-12-22 07:10/);
  for (const html of [search, aio]) assert.doesNotMatch(html, /\d{4}-\d{2}-\d{2}T\d{2}:/);
});

test('要点の文は、実画面の確認と自動の定点検索を区別し、題名だけでなく行動を示す', () => {
  const input = full();
  input.insights.aio.bing_webmaster.ai_performance = { status: 'unavailable', detail: '公式画面では未表示。' };
  const search = part(main(page(input, 'search')), 'search-summary');
  assert.match(search, /Google検索の画面で自社が見えた検索語/);
  input.insights.aio.cycle.runs[0].providers[2].observed = 0;
  assert.match(part(main(page(input, 'search')), 'search-summary'), /自動の定点検索では、Google通常検索の結果を直近7日で1件も取得できていません。/);
  const html = main(page(input, 'aio'));
  assert.match(part(html, 'aio-summary'), /対応が必要な要因「印要因の題」の不足と取り組みを確かめる/);
  assert.doesNotMatch(html, /。。/);
});

test('外部由来の文字列は、要点・関連画面・効果測定待ちでも必ずescapeする', () => {
  const input = full();
  const attack = '<img src=x onerror=alert(1)>';
  input.insights.aio.cycle.runs[0].failures = { 'chatgpt-web': attack, google: attack };
  input.insights.aio.visibility.index.detail = attack;
  input.insights.aio.bing_webmaster.ai_performance = { status: 'unavailable', detail: attack };
  input.insights.aio.bing_webmaster.search = { status: 'error', detail: attack };
  input.insights.aio.visibility.findings.items[0].title = attack;
  for (const view of ['search', 'aio']) assert.doesNotMatch(page(input, view), /<img src=x/);
});

const openLedger = () => ({ updated_at: '2027-01-05T07:40:00+09:00', open: [
  { key: 'connection:google-ai-mode', owner: 'owner', title: '印ログイン復旧', detail: 'ログイン切れ', next_action: '印ログインする', first_seen: '2026-12-24T07:00:00+09:00', attempts: 3 },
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
  assert.match(visible, /view=aio#brand-service/);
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
  assert.ok(visible.includes('印ログインする'));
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

test('やめたログインありの検索は、今日の不足として数えない', () => {
  const input = full(), run = input.insights.aio.cycle.runs[0];
  const summary = html => html.slice(0, html.indexOf('<section id="search-availability"'));
  const before = main(page(input, 'search'));
  run.failures = { ...run.failures, 'google-signed-in': '印やめた検索の理由' };
  const after = main(page(input, 'search'));
  assert.ok(!summary(after).includes('印やめた検索の理由'));
  assert.equal(summary(after), summary(before));
});

test('位置指定なしと東京指定を並べ、取れなかった側は理由つきの未確認にする', () => {
  const input = full(), cycle = input.insights.aio.cycle;
  assert.ok(!page(input, 'search').includes('id="google-location-comparison"'));
  cycle.location_comparisons = [
    { slot: 19, query: '印両方ある語', no_location: { position: 3, hit: true }, tokyo: { position: null, hit: false } },
    { slot: 19, query: '印片方だけの語', no_location: { position: null, hit: false }, tokyo: null }];
  cycle.connections = { ...cycle.connections, google: { reason: '印東京の理由' } };
  const section = part(page(input, 'search'), 'google-location-comparison');
  assert.match(section, /比較できた件数 1\/2件/);
  assert.match(section, /東京指定は1件が未取得（印東京の理由）/);
  assert.match(section, /印両方ある語[\s\S]*3番目[\s\S]*取得範囲に公式URLなし[\s\S]*印片方だけの語[\s\S]*取得範囲に公式URLなし[\s\S]*未確認/);
  assert.match(section, /東京の回線からの検索ではありません/);
});

test('東京と位置指定なしを別の回に行う日は、各回の時刻と日ごとの集計を示す', () => {
  const input = full(), cycle = input.insights.aio.cycle;
  cycle.google_hours = { google: [7, 19], 'google-local': [13] };
  cycle.location_trend = [{ date: '2026-12-25', planned: 48, paired: 47, tokyo_higher: 5, same: 21, local_higher: 6, tokyo_only: 2, local_only: 3, neither: 9, unknown: 1 }];
  const waiting = part(page(input, 'search'), 'google-location-comparison');
  assert.match(waiting, /本日の比較は、両方の回が終わると表示します/);
  assert.match(waiting, /東京指定は7時・19時、位置指定なしは13時に行います/);
  assert.match(waiting, /2026-12-25[\s\S]*47\/48[\s\S]*5[\s\S]*21[\s\S]*6[\s\S]*2[\s\S]*3[\s\S]*9[\s\S]*1/);
  cycle.location_comparisons = [{ slot: 13, query: '印別の回', no_location: { position: 2, hit: true, slot: 13 }, tokyo: { position: 1, hit: true, slot: 7 } }];
  assert.match(part(page(input, 'search'), 'google-location-comparison'), /指定なし 13時・東京 7時[\s\S]*印別の回/);
});

test('各回の統合改善は2027年以降も続く', () => {
  const input = full();
  input.insights.aio.cycle.date = '2027-02-01';
  input.insights.aio.cycle.round_evaluations = [{ slot: 7, status: 'skipped', detail: '印見送りの根拠' }];
  const section = part(page(input, 'search'), 'improvement-cycle');
  assert.match(section, /各回の評価結果と今後の方針/);
  assert.match(section, /2027-02-01 7:00の回[\s\S]*変更見送り[\s\S]*印見送りの根拠/);
  assert.match(section, /13:00・19:00の回は実行待ちです/);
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
  assert.match(section, /位置指定なし・明石）：取得できず（予定35語）/);
  assert.match(section, /13:00の回[\s\S]*評価待ち[\s\S]*印評価後の方針[\s\S]*7:00の回[\s\S]*本番確認済み[\s\S]*印&lt;b&gt;反映[\s\S]*印次の確認[\s\S]*印観測の継続[\s\S]*検収で不合格：印照合/);
  assert.match(section, /取り直した分は、この回の判断には使っていません/);
  assert.match(section, /19:00の回は実行待ちです/);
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

const boardRow = (group, extra = {}) => ({ group, date: '2026-12-25', slot: 7, planned: 35, observed: 35, hits: 9, first: 4, compared: 30, gained: 2, lost: 1, up: 0, down: 0, missed_since: false, found: [], absent: [], ...extra });
function withBoard() {
  const input = full();
  Object.assign(input.insights.aio.cycle, { date: '2026-12-25', google_hours: { google: [7, 19], 'google-local': [13] }, runs: [],
    current_results: [
      boardRow('google', { found: [{ text: '印両方の語', rank: 2 }, { text: '印順位不明の語', rank: null }], absent: ['印東京だけ不掲載', '印どちらもなし'] }),
      boardRow('google-local', { date: '2026-12-24', slot: 13, observed: 12, hits: 2, missed_since: true, found: [{ text: '印両方の語', rank: 1 }, { text: '印東京だけ不掲載', rank: 5 }], absent: ['印どちらもなし'] }),
      boardRow('bing', { planned: 35, observed: 0, hits: null, first: null, compared: 0, gained: 0, lost: 0 }),
      boardRow('ai', { planned: 59, observed: 52, hits: 0, unclear: 3, first: null, compared: 0 }),
      boardRow('chatgpt-web', { planned: 11, observed: 10, hits: 1, first: null, found: [{ text: '印AIの質問', rank: null }], absent: ['印AIの掲載なし'] })],
    round_evaluations: [{ date: '2026-12-24', slot: 19, status: 'updated', policy: ['印前日の方針'], results: [] }, { date: '2026-12-25', slot: 7, status: 'skipped', policy: ['印今後の方針', '印2つ目'], results: [] }, { date: '2026-12-25', slot: 13, policy: ['印評価待ち'], results: [] }] });
  return input;
}

test('今日の要点は、媒体ごとの最新の結果を最初に示し、取れていない媒体を0件と書かない', () => {
  const input = withBoard();
  input.scopes.ga4.comparison_start = '2026-12-23';
  const html = main(page(input, 'overview')), board = part(html, 'latest-results');
  assert.ok(html.indexOf('<h2>') === html.indexOf('<h2>検索とAIの最新の結果'));
  assert.ok(html.indexOf('admin-comparison') > html.indexOf('直近7日の成果'));
  assert.match(board, /公式サイトが出たのは、Google検索（東京）で35語中9語、Google検索（明石）で12語中2語、AIの回答で52件中0件。Bing検索は、直近7日でまだ取れていません。/);
  const cards = board.split('<li class="result-card">').slice(1);
  assert.equal(cards.length, 4);
  assert.match(cards[0], /前回も調べた30語：▲新しく出た 2・▼出なくなった 1<[\s\S]*12月25日 7:00の回<[\s\S]*毎日 7:00・19:00に検索/);
  assert.match(cards[1], /12月24日 13:00の回・予定35語のうち12語まで確認[\s\S]*この後の回は取得できていません/);
  assert.match(cards[2], /—<small>まだ取れていません<[\s\S]*出なかったという意味ではありません/);
  assert.doesNotMatch(cards[2], />0</);
  assert.match(cards[3], />0<small>\/ 52件で掲載[\s\S]*判定できない 3件（掲載なしには数えません）[\s\S]*前回と比べられる記録はまだありません/);
  assert.match(board, /サイトの変更<[\s\S]*変更見送り[\s\S]*12月25日 7:00の回[\s\S]*次にすること<\/dt><dd>印今後の方針</);
  assert.doesNotMatch(board, /印2つ目|印評価待ち|印前日の方針/);
});

// 画面の自動検索を止めた後の入力。止める前の記録は残っている。
function stoppedBoard(official = {}) {
  const input = withBoard();
  input.scopes.overall.comparison_start = '2026-12-26';
  Object.assign(input.insights.aio.cycle, { search_stopped_on: '2026-12-26', review_hours: [11], official, top_pages: null });
  return input;
}

test('自動検索を止めた後は、成果と公式の実績から選んだ候補を先に示し、過去の自動検索を今の結果に見せない', () => {
  const input = stoppedBoard({ date: '2027-01-05', from: '2026-12-26', end: '2027-01-02', days: 8, signals: [
    { kind: 'query', path: '/services/', reason: '印<選んだ理由>', evidence: ['印根拠1', '印根拠2'] },
    { kind: 'rotation', path: '/articles/a/', reason: '印順番', evidence: ['印最後の確認'] }] });
  const overview = main(page(input, 'overview')), board = part(overview, 'latest-results');
  assert.ok(overview.indexOf('直近7日の成果') < overview.indexOf('改善の候補と、次にすること'));
  assert.match(overview, /検索の表示・クリックの比較基準日 2026-12-26/);
  assert.match(board, /実績に根拠がある改善の候補は1件です[\s\S]*印&lt;選んだ理由&gt;[\s\S]*印根拠1／印根拠2/);
  assert.match(board, /8日分（12月26日〜1月2日）の実績[\s\S]*1月5日に確認[\s\S]*次の確認<\/dt>/);
  assert.doesNotMatch(board, /次の検索|35語中/);
  const search = main(page(input, 'search'));
  assert.doesNotMatch(part(search, 'search-summary'), /35語中|取得できていません。/);
  assert.match(part(search, 'search-last'), /印両方の語/);
  assert.match(search, /過去の自動検索の記録[\s\S]*今後は増えません/);
  assert.match(part(search, 'top-pages'), /まだ読んだページはありません。本人が選んだURLを渡すと/);
  const aio = main(page(input, 'aio'));
  assert.doesNotMatch(part(aio, 'aio-summary'), /Codexの定点質問|印AIの質問/);
  assert.match(part(aio, 'ai-last'), /印AIの質問/);
});

test('自動検索を止めた後の候補は、確認前・集計待ち・候補なしを別の状態として示す', () => {
  const cycle = official => ({ search_stopped_on: '2026-12-26', official });
  assert.match(officialBoard(cycle()), /次の確認が終わると表示します/);
  const waiting = officialBoard(cycle({ date: '2026-12-27', from: null, end: '2026-12-24', days: 0, signals: [{ kind: '新しい種類', path: '/', reason: '印', evidence: [] }] }));
  assert.match(waiting, /混ざっていない日の集計は、まだ届いていません/);
  assert.match(waiting, /新しい種類/);
  assert.match(officialBoard(cycle({ date: '2027-01-05', from: '2026-12-26', end: '2027-01-02', days: 8, signals: [] })), /実績に根拠がある改善の候補は、まだありません/);
});

test('検索とAI引用は、語・質問ごとの順位を先に見せ、どこにも出なかったものを畳む', () => {
  const input = withBoard();
  const search = part(main(page(input, 'search')), 'search-summary'), visible = closedRemoved(search);
  const cells = text => [...visible.slice(visible.indexOf(`>${text}<`)).split('</tr>')[0].matchAll(/<td[^>]*>([^<]*)</g)].map(match => match[1]);
  assert.deepEqual([cells('印両方の語'), cells('印東京だけ不掲載'), cells('印順位不明の語')], [['2位', '1位'], ['なし', '5位'], ['あり', '未確認']]);
  assert.ok(visible.indexOf('印両方の語') < visible.indexOf('印東京だけ不掲載'));
  assert.ok(!visible.includes('印どちらもなし') && search.includes('公式サイトが出なかった検索語（1件）'));
  // 別の日の実画面の件数を、最新の結果と並べない。
  assert.doesNotMatch(search, /画面で自社が見えた検索語/);
  const aio = part(main(page(input, 'aio')), 'aio-summary');
  assert.match(aio, /ChatGPTで10問中1問/);
  assert.match(closedRemoved(aio), /印AIの質問[\s\S]*あり/);
  assert.match(part(main(page(full(), 'search')), 'search-summary'), /次の集計が終わると表示します/);
});

test('次の検索は日本時間の定点で示し、検索中と最終回の後を区別する', () => {
  const cycle = { date: '2026-12-25', scheduled_hours: [7, 13, 19], runs: [] };
  const at = time => nextSearch(cycle, Date.parse(`2026-12-25T${time}:00+09:00`));
  assert.deepEqual([at('06:59'), at('07:00'), at('18:59'), at('19:30')], ['今日 7:00', '今日 13:00', '今日 19:00', '明日 7:00']);
  assert.equal(nextSearch({ ...cycle, runs: [{ date: '2026-12-25', slot: 13, status: 'running' }] }), '13:00の回を検索中');
  // 自動検索を止めた後は、毎日の確認の時刻を示す。
  const daily = { ...cycle, search_stopped_on: '2026-12-26', review_hours: [11], scheduled_hours: [] };
  assert.deepEqual(['10:59', '11:00'].map(time => nextSearch(daily, Date.parse(`2026-12-27T${time}:00+09:00`))), ['今日 11:00', '明日 11:00']);
});

test('本人ヒアリングと、検索を進めるための操作を二重に数えない', () => {
  const input = withBoard();
  input.insights.owner_interviews = [{ id: 'a', status: 'pending' }];
  input.insights.aio.cycle.open_items = { open: [{ key: 'interview:a', owner: 'owner' }, { key: 'login', owner: 'owner' }, { key: 'auto', owner: 'auto' }] };
  assert.match(part(main(page(input, 'overview')), 'latest-results'), /本人ヒアリング 1件が確認待ちです[\s\S]*検索・改善を進めるための操作 1件/);
  input.insights.owner_interviews = [];
  input.insights.aio.cycle.open_items = { open: [] };
  assert.match(part(main(page(input, 'overview')), 'latest-results'), /本人の操作<\/dt><dd>必要な操作はありません/);
});
