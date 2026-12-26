// 「検索」「AI引用」画面の骨組みと要点。結論を先頭に置き、根拠は目次から区画ごとに確かめる。
import site from '../../site/src/data/site.json' with { type: 'json' };
import { escape, finite, number, statTile } from './charts.mjs';
import { searchMetrics } from './analytics-pages.mjs';

const object = value => value && typeof value === 'object' && !Array.isArray(value);
const list = value => Array.isArray(value) ? value : [];
const sum = values => values.reduce((total, value) => total + (finite(value) ? value : 0), 0);

const PROVIDERS = {
  claude: 'Claude Code', codex: 'Codex', grok: 'Grok CLI', gemini: 'Gemini CLI', 'claude-web': 'Claude', 'gemini-web': 'Gemini',
  'chatgpt-web': 'ChatGPT', 'grok-web': 'Grok', 'google-ai-mode': 'Google AIモード', 'copilot-web': 'Microsoft Copilot',
  web: 'Web検索（検索ツール）', google: 'Google検索（東京）', 'google-local': 'Google検索（明石）', 'google-signed-in': 'Google検索（ログインあり）', bing: 'Bing検索', ai: 'AIの回答',
};

export const providerName = value => PROVIDERS[value] ?? String(value ?? '');

// 観測日時は日本時間の分まで示す。日付だけの値と日時でない記録は、原文のまま残す。
export function observedAt(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}.*(?:Z|[+-]\d{2}:\d{2})$/.test(value) || Number.isNaN(Date.parse(value))) return value;
  return new Date(value).toLocaleString('sv-SE', { timeZone: 'Asia/Tokyo' }).slice(0, 16);
}

export const conclusion = text => `<p class="conclusion">${escape(text)}</p>`;
export const fold = (summary, html, open = false) => `<details class="more"${open ? ' open' : ''}><summary>${escape(summary)}</summary>${html}</details>`;

export function block(id, title, body) {
  return { id, title, body };
}

export function discoveryPage({ id, summary, groups, related }) {
  const shown = groups.map(group => ({ ...group, blocks: group.blocks.filter(Boolean) })).filter(group => group.blocks.length);
  return `<section id="${id}-summary" class="page-summary"><h2>最新の結果</h2>${summary}</section>
    <p class="page-details-lead"><strong>くわしく見る</strong>　見出しを押すと、記録と根拠が開きます。</p>
    ${shown.map(group => `<details id="${group.id}" class="page-group"><summary><h2>${escape(group.title)}</h2><span>${escape(group.lead)}</span></summary>${group.blocks.map(item => `<section id="${item.id}" class="page-block"><h3>${escape(item.title)}</h3>${item.body}</section>`).join('')}</details>`).join('')}
    <section id="related"><h2>関連する画面</h2><ul class="fact-points">${related.map(([text, href, label]) => `<li>${escape(text)} <a href="/admin/analytics/?view=${href}">${escape(label)} →</a></li>`).join('')}</ul></section>`;
}

function summaryBody(title, tiles, todo, unknown, metricNote = '') {
  const known = tiles.filter(row => finite(row.value)), missing = tiles.filter(row => !finite(row.value));
  const items = (rows, empty) => rows.length ? `<ul class="fact-points">${rows.map(([text, href, label]) => `<li>${escape(text)} <a href="${escape(href)}">${escape(label)}</a></li>`).join('')}</ul>` : `<p>${empty}</p>`;
  return `<h3>${escape(title)}</h3>${known.length ? `<div class="tiles">${known.map(statTile).join('')}</div>` : ''}${missing.length ? `<p class="muted">まだ数字がないもの：${missing.map(row => `${escape(row.label)}（${escape(row.note)}）`).join('、')}</p>` : ''}${metricNote ? `<p class="muted">${escape(metricNote)}</p>` : ''}
    <h3>いま対応すること</h3>${items(todo, '現在のデータから、この画面で対応が必要と判断できる項目はありません。')}
    ${fold(`まだ分からないこと（${number(unknown.length)}件）`, items(unknown, '未取得として記録された項目はありません。'))}`;
}

const received = scope => object(scope) && Array.isArray(scope.missing) && scope.missing.length < 7;
const scopeTotal = (scope, index) => received(scope) ? sum(Object.values(scope.current ?? {}).map(row => row[index])) : null;
const scopeNote = (scope, connected) => received(scope) ? `Search Console・${scope.end}までの7日（${7 - scope.missing.length}/7日取得）` : connected ? 'Search Consoleの確定データ待ち' : 'Search Consoleが未接続';

// ログインや承認など、本人の操作で再開する作業。台帳の記録だけを数える。
function ownerTasks(cycle) {
  const count = list(cycle.open_items?.open).filter(row => row.owner === 'owner').length;
  return count ? [[`検索・改善を進めるために本人の操作が必要な作業 ${count}件`, '/admin/analytics/?view=search#open-items', '操作を見る']] : [];
}

// 施策は順位どおりの先頭を示す。効果測定待ちは、いま行動する対象に含めない。
function firstAction(recs, area) {
  const rec = recs.find(row => row.area === area && !row.waiting && /^[a-z0-9-]+$/i.test(row.id));
  return rec ? [[`優先順${recs.indexOf(rec) + 1}の施策「${rec.title}」`, `/admin/analytics/?view=actions#action-${rec.id}`, '進め方を見る']] : [];
}

// 評価時の料金・契約条件が現在の公開内容と違う判定は、結果として表示しない。
const canonical = value => JSON.stringify(value, (_, item) => object(item) ? Object.fromEntries(Object.keys(item).sort().map(key => [key, item[key]])) : item);
const currentPricing = canonical(site.services.map(service => ({ slug: service.slug, prices: service.prices ?? [], agreement: service.agreement ?? {} })));

export function brandReview(review) {
  if (review?.status === 'reviewed' && canonical(review.pricing_facts) !== currentPricing) return { kind: 'stale', rows: [] };
  if (list(review?.rows).length) return { kind: 'current', rows: review.rows, label: `${review.date ?? '日付未記録'}の判定` };
  const previous = review?.previous_review;
  if (list(previous?.rows).length && (!review.pricing_facts || canonical(review.pricing_facts) === currentPricing)) {
    const at = new Date(previous.reviewed_at);
    return { kind: 'previous', rows: previous.rows, label: `前回合格した判定（${Number.isNaN(at.valueOf()) ? previous.date ?? '日時未記録' : at.toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' })}）` };
  }
  return { kind: 'none', rows: [] };
}

// 過ぎた日の回答を後から評価した結果。今日の判定の件数には混ぜない。
export const lateBrandReviews = review => list(review?.late_reviews).filter(row => list(row.rows).length && canonical(row.pricing_facts) === currentPricing);

export function aioSummary({ scope, connected, aio, recs }) {
  const cycle = aio.cycle ?? {}, visibility = aio.visibility ?? {};
  const review = brandReview(cycle.brand_service_review);
  const bing = aio.bing_webmaster?.ai_performance ?? {};
  const tiles = [
    { label: 'Googleの生成AI面での表示', value: scopeTotal(scope, 0), note: scopeNote(scope, connected) },
    { label: 'BingなどのAI回答での引用', value: bing.status === 'observed' ? bing.citations : null, note: bing.status === 'observed' ? `Bing公式集計・${bing.start ?? '開始日不明'}〜${bing.end ?? '終了日不明'}` : 'Bing公式集計は未取得' },
  ];
  const checks = review.rows.flatMap(row => list(row.checks)).filter(check => ['incorrect', 'missing'].includes(check.status));
  const fix = checks.filter(check => check.action === 'information').length;
  const todo = [
    ...ownerTasks(cycle),
    ...(fix ? [[`AIによる自社の説明の誤り・不足 ${fix}件に対し、確認先ページの説明を見直す`, '#brand-service', '判定を見る']] : []),
    ...list(visibility.findings?.items).filter(row => row.status === '対応必要').map(row => [`対応が必要な要因「${row.title}」の不足と取り組みを確かめる`, '#search-findings', '内容を見る']),
    ...firstAction(recs, 'aio'),
  ];
  const unknown = [
    ...(bing.status !== 'observed' ? [['BingなどのAI回答での引用数は未取得です。', '#bing-ai', '理由を見る']] : []),
  ];
  return summaryBody('直近の集計', tiles, todo, unknown);
}

export function searchSummary({ scope, connected, aio, recs }) {
  const cycle = aio.cycle ?? {}, index = aio.visibility?.index ?? {}, bing = aio.bing_webmaster ?? {};
  const labels = ['Google検索の表示回数', 'Google検索からのクリック', 'Google検索のクリック率'];
  const tiles = [
    ...searchMetrics(scope).map((metric,index) => ({ ...metric, label: labels[index] })),
    { label: 'Googleに登録済みのページ', value: index.indexed_count, note: index.date ? `対象${number(index.total)}ページ中・${index.date}の検査` : '登録状態の検査待ち' },
  ];
  const failedChecks = list(index.public_checks).filter(row => row.status === 'fail').length;
  const connection = bing.api_connection?.status, sitemapFailed = bing.sitemap?.status === 'error', searchFailed = bing.search?.status === 'error';
  const todo = [
    ...ownerTasks(cycle),
    ...(index.status === 'warning' ? [[`検索への登録に要対応の記録があります。${index.detail ?? ''}`, '#search-availability', '登録状態を見る']] : []),
    ...(failedChecks ? [[`公開検査で要対応 ${failedChecks}件`, '#search-availability', '検査結果を見る']] : []),
    ...(index.sitemap_registered === false ? [['サイトマップがSearch Consoleに未登録です。', '#search-availability', '登録状態を見る']] : []),
    ...(connection === 'error' || sitemapFailed || searchFailed ? [[`Bing公式データの取得に失敗しています（${connection === 'error' ? '接続' : [sitemapFailed && 'サイトマップ', searchFailed && '検索実績'].filter(Boolean).join('・')}）。`, '#bing-webmaster', '状態を見る']] : []),
    ...firstAction(recs, 'search'),
  ];
  const regional = list(cycle.regional_gsc);
  const unjudged = finite(index.total) && finite(index.judged_count) ? index.total - index.judged_count : 0;
  const unknown = [
    ...(!received(scope) ? [[connected ? '検索からの訪問は、Search Consoleの確定データを待っています。' : 'Search Consoleが未接続のため、検索からの訪問は分かりません。', '#search-traffic', '状態を見る']] : []),
    ...(bing.search?.status !== 'observed' ? [['Bing検索の表示・クリックは未取得です。', '#bing-webmaster', '理由を見る']] : []),
    ...(unjudged > 0 ? [[`Googleの登録判定が未取得のページが ${unjudged}件あります。`, '#search-availability', '内訳を見る']] : []),
    ...(regional.length && !regional.some(row => finite(row.average_position)) ? [['地域名を含む検索語の平均掲載順位は、取得行がなく未確認です。', '#regional-goals', '集計期間を見る']] : []),
  ];
  return summaryBody('検索から実際に来た数', tiles, todo, unknown, `表示・クリック・クリック率の集計：${scopeNote(scope, connected)}`);
}

export function relatedPages(view, { aio, cases }) {
  const cycle = aio.cycle ?? {}, index = aio.visibility?.index ?? {}, bing = aio.bing_webmaster ?? {};
  const forms = cases?.ready ? cases.recognition?.forms?.current : null;
  const recognition = [forms ? `認知経路の自己申告：今期の回答 ${number(forms.total)}件・経路確認済み ${number(forms.confirmed)}件。` : '認知経路の自己申告：集計は未取得です。', 'reach#recognition-paths', '認知と相談で見る'];
  const bingValue = (report, text) => report?.status === 'observed' ? text(report) : '未取得';
  if (view === 'aio') return [
    ...(cycle.date ? [['各回の評価結果と今後の方針：選んだ候補と判断の記録です。', 'search#improvement-cycle', '検索で見る']] : []),
    [index.date ? `公開・登録状態：Googleに登録済み ${number(index.indexed_count)}/${number(index.total)}ページ（${index.date}）。` : '公開・登録状態：初回検査待ちです。', 'search#search-availability', '検索で見る'],
    [`Bing検索：${bingValue(bing.search, row => `表示 ${number(row.impressions)}回・クリック ${number(row.clicks)}回`)}。`, 'search#bing-webmaster', '検索で見る'],
    recognition,
  ];
  return [
    [`BingなどのAI回答での引用：${bingValue(bing.ai_performance, row => `${number(row.citations)}件`)}。`, 'aio#bing-ai', 'AI引用で見る'],
    recognition,
  ];
}

export const discoveryStyles = `
.page-details-lead{margin:24px 0 8px}
.page-group{border-top:1px solid var(--border)}.page-group:last-of-type{border-bottom:1px solid var(--border)}
.page-group>summary{cursor:pointer;list-style:none;display:grid;grid-template-columns:1.25em minmax(0,1fr);gap:0 8px;padding:14px 4px;min-height:44px}
.page-group>summary::-webkit-details-marker{display:none}.page-group>summary::before{content:"＋";color:var(--accent);font-weight:700;line-height:1.5}.page-group[open]>summary::before{content:"−"}
.admin-workspace .page-group>summary h2{margin:0;font-size:1.125rem;color:var(--accent)}.page-group>summary span{grid-column:2;font-size:.875rem;color:var(--muted)}
.page-group>summary:hover h2{text-decoration:underline}.page-group>summary:focus-visible{outline:3px solid var(--accent);outline-offset:2px}.page-group+#related{margin-top:24px}
.admin-workspace .page-block{margin:0;padding:18px 0;border-top:1px solid var(--border)}.admin-workspace .page-block>h3{margin-top:0}.page-block>*+.table-wrap{margin-top:12px}
.page-block :is(td,th):not(:has(a)){overflow-wrap:break-word;word-break:auto-phrase}.page-block tbody th{min-width:9em}.page-block thead .num{white-space:normal;min-width:5em}
#recognition-paths :is(td,th){word-break:auto-phrase}#recognition-paths :is(td,th):not(.num){min-width:9em}#recognition-paths thead .num{min-width:6.5em}
.conclusion{font-weight:700;font-size:1.0625rem;margin:.4rem 0;overflow-wrap:anywhere}
.page-summary .fact-points a{white-space:nowrap}`;
