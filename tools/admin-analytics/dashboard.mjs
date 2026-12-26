import { renderHourlyTraffic } from './hourly-traffic.mjs';
import { renderImprovementRecords } from './improvement-records.mjs';
import { findReview, renderReviewControl, renderReviews, reviewKey, reviewStyles } from './review-panel.mjs';
import { renderContentJourney } from './content-journey.mjs';
import theme from '../../site/src/data/theme.json' with { type: 'json' };
import site from '../../site/src/data/site.json' with { type: 'json' };
import interest from '../../site/src/data/interest.json' with { type: 'json' };
import technologyReviews from '../../knowledge/aio/search-technology-reviews.json' with { type: 'json' };
import { badge, change, chartStyles, dataTable, escape, externalLink, finite, lineChart, meter, number, rankedBars, rate, shortDate, statTile } from './charts.mjs';
import { ADMIN_PAGES, renderAdminShell, adminLayoutStyles, adminReadingStyles } from './layout.mjs';
import { trendPage, historyStyles } from './history-panel.mjs';
import { trafficOverview, searchOverview, destinationsPage, audienceBreakdown, analyticsPageStyles, pageName, pageKey, publishedPageCatalog, publishedPageRows, publishedPagesSummary, formClickMetric, pageLabel } from './analytics-pages.mjs';
import { renderCaseSummary, renderCasePanel, caseStyles, renderReachSummary } from './case-pages.mjs';
import { aioSummary, block, brandReview, conclusion, discoveryPage, discoveryStyles, failureKey, fold, isWebSearch, lateBrandReviews, observedAt, providerName, relatedPages, searchSummary, splitObserved } from './discovery-summary.mjs';
import { decision, officialBoard, publication, resultBoard, resultFacts, resultStyles, resultTable, searchStopped } from './result-board.mjs';
import { renderContactPage, renderPeoplePage, contactStyles } from './contact-pages.mjs';
import { renderOperationAlert, renderOperationHistory } from './operation-history.mjs';
import { visitorSummary, visitorDetails, snsReaction, visitorStyles } from './visitor-panel.mjs';
import { tableSortHash, tableSortScript, tableSortStyles } from './table-sort.mjs';

const headers = {
  'Content-Type': 'text/html; charset=utf-8',
  'Cache-Control': 'private, no-store, max-age=0',
  'CDN-Cache-Control': 'no-store',
  'Cloudflare-CDN-Cache-Control': 'no-store',
  'X-Robots-Tag': 'noindex, nofollow, noarchive',
  'X-Content-Type-Options': 'nosniff',
  'X-Frame-Options': 'DENY',
  'Strict-Transport-Security': 'max-age=31536000',
  // 同一オリジンのHTMLフォームではOriginを維持し、外部リンクへ参照元を送らない。
  'Referrer-Policy': 'same-origin',
  'Content-Security-Policy': `default-src 'none'; script-src 'sha256-${tableSortHash}'; img-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'`,
};

export function response(body, status = 200, extra = {}) {
  return new Response(body, { status, headers: { ...headers, ...extra } });
}

const object = value => value && typeof value === 'object' && !Array.isArray(value);
const date = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value);
const list = value => Array.isArray(value) ? value : [];
const dayCount = list => 7 - list.length;
const views = pages => Object.values(pages ?? {}).reduce((sum, page) => sum + page.views, 0);
const total = (rows, index) => Object.values(rows ?? {}).reduce((sum, values) => sum + values[index], 0);
const ratio = (part, whole) => finite(part) && finite(whole) && whole > 0 ? part / whole : null;
const points = value => finite(value) ? `${change(Math.round(value * 1000) / 10)}pt` : '—';

// 状態は記録ごとに文言だけ変え、色と記号は「良い・注意・問題」の段階でそろえる。
const TONE = { updated: 'good', published: 'good', submitted: 'good', resolved: 'good', pending: 'warning', awaiting_push: 'warning', preparing: 'warning', skipped: 'neutral', rejected: 'serious', failed: 'critical' };
// 検収した読みものの公開の進み具合は、集計側の判定（publication）を使う。updated の表示名は、その項目がない過去の記録だけに使う。
const READING = { updated: '公開済み', pending: '確認待ち', skipped: '見送り', rejected: '評価で差し戻し', failed: '停止' };
const RELEASE = { published: '公開確認済み', submitted: 'PR作成済み', awaiting_push: '送信待ち', preparing: 'コミット準備中', pending: '保留中', resolved: '保留は解消済み', failed: '失敗' };
const AUTOMATION = { auto: 'good', semi: 'warning', manual: 'serious' };
const EFFORT = { small: '工数 小', medium: '工数 中', large: '工数 大' };
const state = (status, labels) => badge(TONE[status] ?? 'neutral', labels[status] ?? '記録なし');

// 見出しと同じ文を caption にも入れ、表だけを読み上げたときにも内容が分かるようにする。
function table(title, columns, rows, level = 3, context = '') {
  return `<section class="analytics-table-group"><h${level}>${escape(title)}</h${level}>${dataTable(columns, rows, { caption: context ? `${context}：${title}` : title })}</section>`;
}

function groupedTables(groups, level, emptyLabel = '取得済みの行がない項目', context = '') {
  const tables = groups.filter(([, , rows]) => rows.length);
  const missing = groups.filter(([, , rows]) => !rows.length).map(([title]) => title);
  return `${tables.length ? `<div class="analytics-table-stack">${tables.map(([title, columns, rows]) => table(title, columns, rows, level, context)).join('')}</div>` : ''}
    ${missing.length ? `<p class="data-empty data-empty-group"><strong>${escape(emptyLabel)}</strong><span>${escape(missing.join('、'))}</span></p>` : ''}`;
}

function sorted(entries, value) {
  return Object.entries(entries ?? {}).sort((a, b) => value(b[1]) - value(a[1])).slice(0, 15);
}

function checkScope(scope) {
  if (!object(scope) || !date(scope.end) || !Array.isArray(scope.missing) || !Array.isArray(scope.previous_missing) ||
      scope.missing.length > 7 || scope.previous_missing.length > 7 || !object(scope.current) || !object(scope.previous)) {
    throw new Error('集計形式が不正');
  }
  return scope;
}

function period(scope) {
  checkScope(scope);
  const empty = list(scope.collection?.empty_days).length;
  const previousEmpty = list(scope.previous_collection?.empty_days).length;
  const excluded = list(scope.collection?.excluded_days).length;
  const previousExcluded = list(scope.previous_collection?.excluded_days).length;
  const emptyNote = empty || previousEmpty ? `<p class="notice">API取得済み・訪問記録なし　今期${empty}日／前期${previousEmpty}日。実測値は未確認です。</p>` : '';
  return `<p class="muted">終了日 ${escape(scope.end)}・直近7日（${dayCount(scope.missing)}/7日${empty ? '実測' : '取得'}）・前の7日（${dayCount(scope.previous_missing)}/7日${previousEmpty ? '実測' : '取得'}）</p>${emptyNote}${excluded || previousExcluded ? `<p class="notice">${date(scope.comparison_start) ? `比較基準日（${scope.comparison_start}）より前の期間` : '計測条件切替前の期間'}を除外しています（今期${excluded}日／前期${previousExcluded}日）。</p>` : ''}${scope.missing.length > empty + excluded || scope.previous_missing.length > previousEmpty + previousExcluded ? '<p role="status" class="notice">取得が完了していない日を含みます。欠けた日数は集計に含めていません。日次の取得・補完で確認します。</p>' : ''}`;
}

function metric(label, current, previous, scope) {
  const currentText = dayCount(scope.missing) ? number(current) : '—';
  const previousText = dayCount(scope.previous_missing) ? number(previous) : '—';
  return `<div class="metric"><span>${escape(label)}</span><strong>${currentText}</strong><small>前の7日 ${previousText}</small></div>`;
}

function interestLabel(key, prefix, labels) {
  const separator = ' / ' + prefix;
  const position = key.lastIndexOf(separator);
  if (position < 0) return key;
  const code = key.slice(position + separator.length);
  const label = labels[code] ?? (code.startsWith(interest.articleSectionPrefix) ? interest.articleSectionLabel.replace('{id}', code.slice(interest.articleSectionPrefix.length)) : code);
  return `${key.slice(0, position)} / ${label}`;
}

function ga(scope) {
  const recent = scope.current;
  const earlier = scope.previous;
  const groups = [
    ['閲覧されたページ', ['ページ', '閲覧回数', '平均アクティブ時間（秒）'], sorted(recent.pages, item => item.views).map(([path, item]) => [path, number(item.views), number(item.seconds_per_view)])],
    ['流入元', ['経路', 'セッション'], sorted(recent.sources, item => item).map(([key, count]) => [key, number(count)])],
    ['入口ページ', ['ページ', 'セッション'], sorted(recent.entries, item => item).map(([key, count]) => [key, number(count)])],
    ['入口ページ別の流入元', ['ページ・経路', 'セッション'], attributionRows(recent.landing_sources)],
    ['閲覧ページ別の流入元', ['ページ・経路', '閲覧回数'], attributionRows(recent.page_sources)],
    ['リンクへの反応', ['リンク', '表示', 'クリック', 'クリック率'], sorted(recent.link_rates, item => item.views).map(([key, item]) => [interestLabel(key, 'interest_view_', interest.links), number(item.views), number(item.actions), rate(item.rate)])],
    ['本文の閲覧', ['セクション', '表示', '20秒以上閲覧', '割合'], sorted(recent.section_rates, item => item.views).map(([key, item]) => [interestLabel(key, 'interest_section_view_', interest.sections), number(item.views), number(item.actions), rate(item.rate)])],
  ];
  return `<section id="ga4" class="analytics-detail-panel"><h3>Google Analytics</h3>${period(scope)}<div class="metrics">${metric('セッション数', recent.sessions, earlier.sessions, scope)}${metric('ページ閲覧数', views(recent.pages), views(earlier.pages), scope)}</div>
    <p class="muted">ページ別流入元の取得状況 ${number(recent.attribution_days)}/7日。セッションの開始経路で集計しています。</p>
    ${groupedTables(groups, 4)}</section>`;
}

function attributionRows(grouped) {
  return Object.entries(grouped ?? {}).flatMap(([path, counts]) => Object.entries(counts).map(([source, count]) => [path, source, count]))
    .sort((a, b) => b[2] - a[2]).slice(0, 30).map(([path, source, count]) => [`${path} / ${source}`, number(count)]);
}

function querySearch(scope, catalog) {
  const compare = !scope.missing.length && !scope.previous_missing.length;
  const rows = Object.entries(scope.current).flatMap(([path, terms]) => Object.entries(terms).map(([query, counts]) => {
    const old = scope.previous[path]?.[query];
    return [path, query, counts, compare && old ? counts[1] - old[1] : null];
  })).sort((a, b) => b[2][1] - a[2][1] || b[2][0] - a[2][0]).slice(0, 50);
  return block('search-queries', '検索語と訪問先', `${period(scope)}<h4>Google検索で使われた語句</h4>${dataTable(['検索語', '訪問先ページ', '表示', 'クリック', 'クリック率', '前期比クリック'], rows.map(([path, query, counts, delta]) => [query, pageLabel(path, catalog), number(counts[0]), number(counts[1]), rate(counts[0] ? counts[1] / counts[0] : null), change(delta)]), {caption:'Google検索で使われた語句',text:[1]})}<p class="muted">匿名化された語句と取得上限外の行を含みません。前期比は両期間で取得された語句を対象とします。</p>`);
}

function trafficMetric(label, value, unit, comparison = false) {
  const available = finite(value) && (comparison || value >= 0);
  const text = available ? (comparison ? change(value) : number(value)) : comparison ? '比較待ち' : '未取得';
  const direction = comparison && available ? value > 0 ? ' trend-up' : value < 0 ? ' trend-down' : '' : '';
  return `<div><dt>${escape(label)}</dt><dd class="traffic-metric-value${available ? '' : ' unavailable'}${direction}"><strong>${escape(text)}</strong>${available ? `<small>${escape(unit)}</small>` : ''}</dd></div>`;
}

function trafficGroups(page) {
  return [
    ['流入元', ['経路', '閲覧', '前期比'], list(page.sources).map(item => [item.source, number(item.views), change(item.change)])],
    ['検索語', ['検索語', '表示', 'クリック', '前期比クリック'], list(page.queries).map(item => [item.query, number(item.impressions), number(item.clicks), change(item.change)])],
    ['注目された内容', ['本文の内容', '表示', '20秒以上', '割合', '前期比20秒以上'], list(page.sections).map(item => [item.label, number(item.views), number(item.actions), rate(item.rate), change(item.change)])],
    ['期間中の編集記録（公開日は別途確認）', ['内容', '日付'], list(page.changes).map(item => [`${item.kind}・${item.label}`, item.date])],
  ];
}

function trafficPageCard(page, groups, hasRelatedRecords, catalog) {
  const name = pageName(page.path, catalog);
  const recordedCount = groups.filter(([, , rows]) => rows.length).length;
  const details = recordedCount
    ? `<details class="traffic-records"><summary>関連情報を見る <span>${recordedCount}項目</span></summary><div class="traffic-records-content">${groupedTables(groups, 5, '取得・記録済みの行がない項目', name ?? page.path)}</div></details>`
    : hasRelatedRecords ? '<p class="traffic-records-empty">取得・記録済みの関連情報なし</p>' : '';
  return `<article class="traffic-page">
    <div class="traffic-page-row"><div class="traffic-page-label"><h4>${escape(name ?? page.path)}</h4>${name ? `<p class="traffic-path">${escape(page.path)}</p>` : ''}</div>
    <dl class="traffic-metrics">${trafficMetric('閲覧', page.views, '回')}${trafficMetric('前期比', page.change, '回', true)}${trafficMetric('平均アクティブ時間', page.seconds_per_view, '秒')}</dl></div>
    ${details}</article>`;
}

function traffic(pages, publicRows, catalog) {
  // 公開ページは全件。過去に観測されたページも従来の上位15件を残す。
  const observed = list(pages).filter((page, index) => index < 15 || catalog.has(pageKey(page.path)));
  const known = new Set(observed.map(page => pageKey(page.path)));
  const cards = [...observed, ...publicRows.filter(page => !known.has(page.path))]
    .map(page => ({ page, groups: trafficGroups(page) }));
  const hasRelatedRecords = cards.some(({ groups }) => groups.some(([, , rows]) => rows.length));
  const unavailable = cards.length && !hasRelatedRecords
    ? '<p class="data-empty data-empty-group"><strong>各ページの関連記録</strong><span>流入元・検索語・本文の反応・期間中の編集記録の取得・記録済みの行がありません。</span></p>' : '';
  return `<section id="traffic" class="analytics-detail-panel"><h3>閲覧の増減と関連する情報</h3>
    <p class="muted">流入元・検索語・本文の反応をページごとに比較します。各集計の対象日と計測条件は異なります。因果関係は追加検証が必要です。</p>
    ${cards.length ? `<div class="traffic-list">${cards.map(({ page, groups }) => trafficPageCard(page, groups, hasRelatedRecords, catalog)).join('')}</div>${unavailable}`
      : '<p class="data-empty">集計を待っています。</p>'}</section>`;
}

// 出典・単位・期間を同じ形で並べ、Codexの引用観測とSearch Consoleの集計を取り違えないようにする。
function sourceFacts(rows) {
  return `<dl class="source-facts">${rows.map(([label, value]) => `<div><dt>${label}</dt><dd>${escape(value)}</dd></div>`).join('')}</dl>`;
}

function search(scope, title, id, description) {
  const range = period(scope);
  const facts = sourceFacts([
    ['出典', 'Google Search Console（検索結果のうち生成AI面の区分）'],
    ['単位', '回（表示回数・クリック数。取得したページ行の合計）'],
    ['期間', `直近7日（${scope.end}まで）と前の7日`],
  ]);
  return block(id, title, `<p class="muted">${description}</p>${facts}${range}<div class="metrics">${metric('表示回数（取得行合計）', total(scope.current, 0), total(scope.previous, 0), scope)}${metric('クリック数（取得行合計）', total(scope.current, 1), total(scope.previous, 1), scope)}</div>
    <section class="analytics-table-group"><h4>ページ別の検索結果</h4>${dataTable(['ページ', '表示回数', 'クリック数', 'クリック率'], sorted(scope.current, item => item[0]).map(([path, counts]) => [path, number(counts[0]), number(counts[1]), rate(counts[0] ? counts[1] / counts[0] : null)]), { caption:'ページ別の検索結果', stacked:true })}</section>
    <p class="muted">検索全体と生成AI面には重複があります。取得行の合計です。</p>`);
}

// ---- 用途別画面の共通描画 ----

function tile(label, scope, read, spark) {
  if (!scope) return statTile({ label, value: null, note: '未接続' });
  checkScope(scope);
  const value = dayCount(scope.missing) ? read(scope.current) : null;
  const previous = dayCount(scope.previous_missing) ? read(scope.previous) : null;
  const comparable = !scope.missing.length && !scope.previous_missing.length;
  const note = comparable ? '' : `${dayCount(scope.missing)}/7日取得・比較待ち`;
  return statTile({ label, value, previous, comparable, spark, note });
}

function series(trend, key) {
  const values = list(trend[key]);
  return list(trend.days).map((_, index) => finite(values[index]) ? values[index] : null);
}

const anchor = id => typeof id === 'string' && /^[a-z0-9-]+$/i.test(id) ? `action-${id}` : null;
const improvementKey = row => row.cycle_id ?? row.period_end;
const improvementLabel = row => row.slot ? `${row.period_end} ${row.slot}:00` : row.period_end;
const improvementAnchor = key => /^\d{4}-\d{2}-\d{2}(?:-\d{2})?$/.test(key ?? '') ? `improvement-${key}` : null;
const DECISION = { apply: '反映を提案', skip: '見送りを提案' };
const FIELDS = { title: 'タイトル', description: '説明文', cta: '行動の呼びかけ', intro: '冒頭の補足説明', body: '本文', faq: 'よくある質問の補足' };

// 推奨施策の id と改善の記録の recommendation_id は同じ施策を指す。新しい記録から並べる。
function recordsByRecommendation(items) {
  const result = new Map();
  for (const row of items) {
    if (typeof row.recommendation_id !== 'string' || !row.recommendation_id) continue;
    result.set(row.recommendation_id, [...(result.get(row.recommendation_id) ?? []), row]);
  }
  for (const rows of result.values()) rows.sort((a, b) => String(improvementKey(b) ?? b.recorded_at).localeCompare(String(improvementKey(a) ?? a.recorded_at)));
  return result;
}

// 効果を再観測した媒体。名前は観測の記録から出す。
function reobserved(effect) {
  const provider = effect.observation?.provider;
  if (!provider) return '定点観測で再観測（媒体は記録なし）';
  const key = String(provider).toLowerCase();
  return `${providerName(key)}${isWebSearch(key) ? 'の定点検索で再観測' : 'への定点質問で再観測'}`;
}

// 判断の根拠が数値ではない変更（他社ページの反映点・FAQの補足・公開した後の見直し）。公開ページに載ったことで確かめ、公開前後28日の数字は参考にする。insights.py の UNMEASURED と同じ。
const unmeasured = row => ['top-page', 'editorial', 'rereview'].includes(row.baseline?.scope);

// 効果測定の前に示す、次の確認方法。
function nextCheck(row) {
  if (publication(row)?.state === 'withdrawn') return '対象外（公開せずに終えました）';
  if (unmeasured(row)) return publicationDate(row) ? '公開ページに載ったことを確認済み（公開前後28日の数字は参考として比べます）' : '公開ページに載ったことで確かめます';
  return row.next_evaluation ? `${row.next_evaluation}に測定予定` : '';
}

// 再観測で、想定ページが引用されたか。記録が無いときは「記録なし」とする。
function citation(observation) {
  if (typeof observation?.official_hit === 'boolean') return observation.official_hit ? '公式URLの掲載あり' : '確認範囲に公式URLの掲載なし';
  if (!object(observation) || typeof observation.target_cited !== 'boolean') return '引用の判定は記録なし';
  return observation.target_cited ? '想定ページの引用あり' : '想定ページの引用なし';
}

function decisionSummary(row) {
  const ai = object(row.ai) ? row.ai : {};
  const proposal = DECISION[ai.decision] ?? (ai.decision ? '提案あり' : '提案は記録なし');
  const review = ai.review_passed === true ? '合格' : ai.review_passed === false ? '不合格' : '記録なし';
  return `AIの${proposal}・独立評価 ${review}`;
}

function changeSummary(row) {
  if (row.status !== 'updated') return `変更なし（${decision(row)?.[1] ?? '状態は記録なし'}）`;
  const fields = Object.keys(object(row.after) ? row.after : {}).map(key => FIELDS[key] ?? key);
  return `${row.path ?? 'ページ未選定'} の${fields.length ? fields.join('・') : '表示'}を変更`;
}

function publicationDate(row) {
  const at = publication(row)?.verified_at;
  return typeof at === 'string' && Number.isFinite(Date.parse(at)) ? at : null;
}

function effectSummary(row) {
  const effect = object(row.effect) ? row.effect : null;
  if (effect && finite(effect.difference)) return `${publicationDate(row) ? '' : '参考（公開確認待ち）・'}クリック率 ${rate(effect.baseline_rate)} → ${rate(effect.observed_rate)}（${points(effect.difference)}）・${effect.observation_end ?? '—'}まで`;
  if (effect?.status === 'unmeasurable') return `測定不能：${effect.reason ?? '比べられる記録が足りません'}`;
  if (effect) return `${effect.scope === 'aio' ? `${reobserved(effect)}（${effect.observation_end ?? '日付不明'}）・${citation(effect.observation)}` : '測定値は記録なし'}`;
  if (row.status !== 'updated') return '対象外（変更していません）';
  return unmeasured(row) || date(row.next_evaluation) ? nextCheck(row) : '記録なし';
}

function recordTrail(records) {
  const heading = '<h4>判断・変更・効果測定の記録</h4>';
  if (!records.length) return `<div class="action-records">${heading}<p class="muted">記録なし（この施策の改善の記録はまだありません）</p></div>`;
  const items = records.slice(0, 3).map(row => {
    const target = improvementAnchor(improvementKey(row));
    const label = `${improvementLabel(row)}の改善の記録`;
    return `<li><p class="when">${target ? `<a href="/admin/analytics/?view=improvements#${target}">${escape(label)}</a>` : escape(label)} ${badge(...(decision(row) ?? ['neutral', '記録なし']))}</p>
      <dl class="facts record-facts"><div><dt>判断</dt><dd>${escape(decisionSummary(row))}${row.ai?.reason ? `<p>${escape(row.ai.reason)}</p>` : ''}</dd></div><div><dt>変更</dt><dd>${escape(changeSummary(row))}${row.detail ? `<p>${escape(row.detail)}</p>` : ''}</dd></div><div><dt>効果測定</dt><dd>${escape(effectSummary(row))}</dd></div></dl></li>`;
  }).join('');
  const more = records.length > 3 ? `<p><a href="/admin/analytics/?view=improvements">ほかの記録 ${records.length - 3}件を改善の記録で見る</a></p>` : '';
  return `<div class="action-records">${heading}<ol>${items}</ol>${more}</div>`;
}

function aiNote(note) {
  return `<aside class="ai-note"><p class="ai-label"><span class="ai-mark" aria-hidden="true">AI</span>AIの見立て（推論・未検証）</p><dl class="facts">${
    [['見立て', note.analysis], ['検証したい仮説', note.hypothesis], ['最初の一歩', note.first_step], ['注意点', note.risk]]
      .filter(([, value]) => value).map(([label, value]) => `<div><dt>${label}</dt><dd>${escape(value)}</dd></div>`).join('')}</dl></aside>`;
}

// 観測と施策の原文を保ち、長い説明は文単位で読みやすくする。
function prose(value) {
  const sentences = String(value ?? '').split(/(?<=。)(?![」』）])|\n+/u).map(part => part.trim()).filter(Boolean);
  return sentences.length > 1
    ? `<ul class="fact-points">${sentences.map(part => `<li>${escape(part)}</li>`).join('')}</ul>`
    : escape(sentences[0] ?? '—');
}

const actionReviewKind = rec => rec.id === 'monitor-failure' ? 'system' : rec.id.startsWith('audience-') ? 'audience' : 'actions';

function evidenceItem(value) {
  const text = String(value ?? '');
  const match = text.match(/^(https?:\/\/[^\s・]+)(.*)$/u);
  return match ? externalLink(match[1]) + escape(match[2]) : escape(text);
}

function actionCard(rec, note, rankNumber, records = [], review = '', operations = [], competitor = '') {
  const id = anchor(rec.id);
  return `<article class="action"${id ? ` id="${id}"` : ''}>
    <div class="action-head"><span class="priority"><strong>${number(rankNumber)}</strong><small>優先順</small></span><div><h3>${escape(rec.title)}</h3>
    <p class="chips"><span class="chip">${escape(rec.area_label)}</span>${badge(AUTOMATION[rec.automation] ?? 'neutral', rec.automation_label ?? '対応方法 不明')}<span class="chip">${escape(EFFORT[rec.effort] ?? '工数 不明')}</span></p></div></div>
    ${object(rec.waiting) ? `<p class="notice"><strong>効果測定待ち・次の判断 ${date(rec.waiting.until) ? `${rec.waiting.until}以降` : '時期未定'}</strong>${rec.waiting.reason && rec.waiting.reason !== rec.how ? `<br>${escape(rec.waiting.reason)}` : ''}</p>` : ''}
    <dl class="facts action-facts"><div><dt>理由</dt><dd>${prose(rec.why)}</dd></div><div><dt>進め方</dt><dd>${prose(rec.how)}</dd></div><div><dt>確認する指標</dt><dd>${prose(rec.metric)}</dd></div></dl>
    ${operatorComments(operations)}${competitor}
    ${records.length ? recordTrail(records) : ''}
    ${review}
    <details class="action-details"><summary>根拠・判断の記録を見る${records.length ? `（${records.length}件）` : ''}</summary>
      <dl class="facts action-facts"><div><dt>優先度の理由</dt><dd>${prose(rec.priority_reason ?? '観測された課題から順に確認')}</dd></div><div><dt>根拠（観測データ）</dt><dd>${list(rec.evidence).length ? `<ul class="fact-points">${list(rec.evidence).map(item => `<li>${evidenceItem(item)}</li>`).join('')}</ul>` : '—'}</dd></div></dl>
      ${note ? aiNote(note) : ''}${records.length ? '' : recordTrail(records)}</details></article>`;
}

// 効果測定待ちは順位を保ったまま除き、いま行動できる先頭の施策を示す。
function hero(recs, notes) {
  const index = recs.findIndex(row => !object(row.waiting));
  const rec = recs[index];
  if (!rec) return `<div class="hero"><p class="hero-label">いま最優先の施策</p><p>現在のデータから優先すべき施策はありません。${recs.length ? `効果測定待ちの施策が${recs.length}件あります。` : ''}</p></div>`;
  const note = notes[rec.id];
  const id = anchor(rec.id);
  return `<div class="hero"><p class="hero-label">いま最優先の施策</p><div class="hero-body"><span class="priority"><strong>${index + 1}</strong><small>優先順</small></span><div>
    <p class="chips"><span class="chip">${escape(rec.area_label)}</span>${badge(AUTOMATION[rec.automation] ?? 'neutral', rec.automation_label ?? '対応方法 不明')}</p>
    <h3>${escape(rec.title)}</h3>
    <p class="next-step"><strong>${note?.first_step ? '最初の一歩（AIの見立て）' : '進め方'}</strong>${escape(note?.first_step || rec.how)}</p>
    <details class="more hero-reason"><summary>優先する理由を見る</summary><p>${escape(rec.why)}</p></details>
    ${id ? `<a href="/admin/analytics/?view=actions#${id}">施策の詳細を見る</a>` : ''}</div></div></div>`;
}

function actions(recs, ai, notes, records = new Map(), review = () => '', operatorRecords = new Map(), cycle = {}) {
  const old = ai.reference_only === true;
  const analysisLabel = ai.generated_at ? `分析日時 ${escape(ai.generated_at.slice(0,16).replace('T',' '))}` : (ai.end ? `集計末日 ${escape(ai.end)}` : '');
  const summary = ai.status === 'generated'
    ? `<aside class="ai-note ai-summary"><p class="ai-label"><span class="ai-mark" aria-hidden="true">AI</span>AIの見立て（${old ? '過去の参考' : '推論・未検証'}）・週次補足${analysisLabel ? `<small>${analysisLabel}</small>` : ''}</p><p>${escape(ai.summary)}</p><p class="next-step"><strong>${old ? '分析時の重点' : '今週の重点'}</strong>${escape(ai.focus)}</p></aside>`
    : `<p class="ai-pending">${badge('neutral', '週次の補足分析')}${escape(ai.detail || '週次のAI分析待ち')}</p>`;
  let active = 0;
  const cards = recs.map((rec, index) => {
    const control = review(actionReviewKind(rec), rec.id, anchor(rec.id));
    const waiting = object(rec.waiting);
    return { waiting, control: Boolean(control), visible: !waiting && (active++ < 3 || Boolean(control)), html: actionCard(rec, notes[rec.id], index + 1, records.get(rec.id) ?? [], control,
      operatorRecords.get(rec.id) ?? [], rec.id === 'competitor-source-review' ? competitorActionComments(cycle) : '') };
  });
  const visible = cards.filter(card => card.visible), waiting = cards.filter(card => card.waiting);
  const rest = cards.filter(card => !card.visible && !card.waiting);
  return `<section id="actions"><h2>次の施策</h2><p class="muted">観測データに基づく優先順。SEO・AIOの改善判断は日次で実施し、週次の補足分析も参照できます。</p>
    ${visible.length ? `<div class="actions">${visible.map(card => card.html).join('')}</div>` : '<p>現在のデータから優先すべき施策はありません。</p>'}
    ${rest.length ? `<details class="more"><summary>ほかの施策 ${rest.length}件</summary><div class="actions">${rest.map(card => card.html).join('')}</div></details>` : ''}
    ${waiting.length ? `<details class="more"${waiting.some(card => card.control) ? ' open' : ''}><summary>効果測定待ち ${waiting.length}件</summary><p class="muted">直近の更新の効果を測定している施策です。いま必要な対応はありません。優先順は全体の順位のまま表示します。</p><div class="actions">${waiting.map(card => card.html).join('')}</div></details>` : ''}${summary}</section>`;
}

function audienceActions(recs, notes, records, review, operatorRecords) {
  const candidates = recs.filter(rec => actionReviewKind(rec) === 'audience');
  if (!candidates.length) return '';
  return `<section><h2>訪問者の分析と施策</h2><div class="actions">${candidates.map(rec => actionCard(rec, notes[rec.id], recs.indexOf(rec) + 1,
    records.get(rec.id) ?? [], review('audience', rec.id, anchor(rec.id)), operatorRecords.get(rec.id) ?? [])).join('')}</div></section>`;
}

function interviewSection(interviews, review = () => '') {
  const pending = list(interviews).filter(row => row.status === 'pending');
  if (!pending.length) return '<section><h2>本人ヒアリング</h2><p>現在、公開内容について回答待ちの質問はありません。</p></section>';
  return `<section id="owner-interviews"><h2>本人ヒアリング ${number(pending.length)}件</h2><p class="muted">公開原稿を作る前に意図と実際の根拠、公開可能な範囲を確認します。担当AIとの会話で回答してください。</p>${pending.map(row => `<details class="more"><summary>${escape(row.target)} ${badge('warning', '本人確認待ち')}</summary><p>${escape(row.purpose)}</p><ul>${Object.values(object(row.questions) ? row.questions : {}).map(question => `<li>${escape(question)}</li>`).join('')}</ul><small>受付 ${escape(row.created_at)}・識別子 ${escape(row.id)}</small>${review('actions', 'interview-' + row.id, 'owner-interviews')}</details>`).join('')}</section>`;
}

function brandServiceSection(review) {
  const title = '自社サービスの説明は正しいか';
  const { kind, rows, label } = brandReview(review);
  const lead = '<p class="muted">会社・3サービス・追加説明について、AIへの指名質問の回答を公式情報と照合します。</p>';
  const statuses = {correct: '適切', missing: '説明不足', incorrect: '誤り', unconfirmed: '未確認'};
  const actions = {information: '対象ページの説明を改善検討', source_check: '出典・再観測を確認', reobserve: '公式原文を確認済み・回答の再観測待ち', cited_source: '回答が示した出典と照合済み・回答の再観測待ち', none: '確認済み'};
  const checksOf = values => values.flatMap(row => list(row.checks).map(check => ({ row, check })));
  const checks = checksOf(rows);
  const render = (values, caption) => dataTable(['媒体', '観測日時', '全体判定', '確認項目', '公開情報の確認先', '次の対応'], values.map(({ row, check }) => [providerName(row.provider), observedAt(row.observed_at) ?? '未記録', statuses[row.status] ?? '未確認', `${check.field}（${statuses[check.status] ?? '未確認'}）`, check.path, actions[check.action] ?? '確認待ち']), {caption, text:[1,3,4,5]});
  const late = lateBrandReviews(review).map(row => {
    const found = checksOf(row.rows).filter(({ check }) => check.status !== 'correct');
    return fold(`${row.date} の回答を後から評価した結果（適切でない項目 ${found.length}件）`, found.length ? render(found, `${row.date} の指名回答の説明確認`) : '<p>すべて適切と確認しました。</p>');
  }).join('');
  if (kind === 'stale') return block('brand-service', title, `${lead}<p class="notice">現在の料金・契約条件と旧評価の再照合待ちです。</p>${late}`);
  if (kind === 'none') return block('brand-service', title, `${lead}<p class="notice">${escape(review?.detail || '指名質問の検索確認済み回答と公式情報の照合待ちです。')}</p>${late}`);
  const rest = checks.filter(({ check }) => check.status === 'correct'), open = checks.filter(({ check }) => check.status !== 'correct');
  const count = status => checks.filter(({ check }) => check.status === status).length;
  return block('brand-service', title, `${lead}${kind === 'previous' ? `<p class="notice">最新の再評価は未確定です。${escape(review.detail ?? '')} 以下は${escape(label)}です。</p>` : `<p class="muted">${escape(label)}</p>`}
    ${conclusion(`確認項目 ${checks.length}件：適切 ${count('correct')}・説明不足 ${count('missing')}・誤り ${count('incorrect')}・未確認 ${checks.length - count('correct') - count('missing') - count('incorrect')}`)}
    ${open.length ? render(open, '指名回答の説明確認') : ''}${rest.length ? fold(`適切と確認した項目 ${rest.length}件`, render(rest, '指名回答で適切と確認した項目')) : ''}${late}`);
}

function aioQualitySection(quality, cycle) {
  const title = 'AI回答の質と比較';
  const groups = list(quality?.groups);
  if (!groups.length) return block('aio-quality', title, '<p class="notice">定点質問の観測待ちです。</p>');
  const kinds = {brand: '指名', discovery: '用途・条件', comparison: '比較', topic: '情報収集'};
  const measured = metric => {
    if (!metric || !metric.eligible) return '—';
    const judged = (metric.positive ?? 0) + (metric.negative ?? 0);
    if (!judged) return `未判定${number(metric.unknown)}件`;
    return `${number(metric.positive)}/${number(judged)}件${metric.unknown ? `（未判定${number(metric.unknown)}）` : ''}`;
  };
  const triple = values => values.some(value => value > 0) ? values.map(number).join(' / ') : '—';
  const render = rows => dataTable(['媒体・質問', '完全回答/予定', '引用', '言及', '候補', '条件付き推奨', '別日の再質問数', '条件の交絡', '説明（正/誤/未確認）', '比較（同条件/不一致/未確認）'], rows.map(row => [
    `${providerName(row.provider)}・${kinds[row.question_kind] ?? row.question_kind}${row.branded && row.question_kind !== 'brand' ? '（指名）' : ''}`,
    `${number(row.observed)}/${number(row.planned)}（部分${number(row.partial)}）`,
    measured(row.metrics?.citation), measured(row.metrics?.mention), measured(row.metrics?.candidate), measured(row.metrics?.recommendation),
    number(row.repeated_days), number(row.confounded),
    triple([row.accuracy_correct, row.accuracy_incorrect, row.accuracy_unreviewed]),
    triple([row.comparison_aligned, row.comparison_misaligned, row.comparison_unreviewed]),
  ]), {caption: 'AI回答の質の観測', text: [1, 2, 3, 4, 5]});
  const sources = [...list(quality.source_urls)].sort((a,b)=>((b.verified_observations??0)+(b.mismatch_observations??0))-((a.verified_observations??0)+(a.mismatch_observations??0)));
  const sourceTable = sources.length ? fold(`回答に現れた出典候補 ${number(quality.source_urls_total ?? sources.length)}件（優先${number(sources.length)}件）`, `<p class="muted">原文と掲載条件、独立性、情報の時点を別途確認する必要があります。</p>${dataTable(['URL', '区分', '出典として表示', '出現', '原文'], sources.filter((source,index)=>index<50||source.verified_observations||source.mismatch_observations).map(source => [source.url, source.official ? '公式サイト' : '外部サイト', number(source.citation_observations), number(source.observations), source.query_removed ? `識別用クエリ省略・確認済${number(source.verified_observations)} / 不一致${number(source.mismatch_observations)}` : `確認済${number(source.verified_observations)} / 不一致${number(source.mismatch_observations)} / 未照合${number(Math.max(0,(source.observations ?? 0)-(source.verified_observations ?? 0)-(source.mismatch_observations ?? 0)))}`]), {caption: '出典候補一覧', text: [1, 4], links: [0]})}`) : '';
  const sum = (key, field) => groups.reduce((result, row) => result + (row.metrics?.[key]?.[field] ?? 0), 0);
  const share = key => sum(key, 'positive') + sum(key, 'negative') ? `${number(sum(key, 'positive'))}/${number(sum(key, 'positive') + sum(key, 'negative'))}件` : '判定待ち';
  return block('aio-quality', title, `<p class="muted">直近7日の媒体・質問種別ごとの定点観測です。引用、本文での言及、比較候補、条件に合う推奨は個別の判定です。各指標の分母は判定可能な完全回答数で、説明の正確さと比較条件は原典との照合が必要です。</p>
    ${conclusion(`公式サイトの引用 ${share('citation')}・名称の言及 ${share('mention')}・条件に合う推奨 ${share('recommendation')}`)}${splitObserved(groups, render, cycle)}${sourceTable}`);
}

const COMPETITOR_CATEGORIES = {audience_use:'対象・用途',conditions_price:'提供条件・料金',experience_evidence:'実践・根拠',expertise:'専門性',differentiation:'違い',external_evaluation:'外部評価'};
const COMPETITOR_ACTIONS = {already_present:'自社に記載済み',ask_owner:'本人の情報を確認する',not_applicable:'自社への適用対象外',verify_source:'根拠を追加確認する'};

function competitorFindings(row) {
  return list(row.public_findings).filter(finding => finding.public_summary || finding.question).map(finding => `<li><strong>${escape(COMPETITOR_CATEGORIES[finding.category] ?? finding.category)}</strong> ${escape(finding.public_summary)}${finding.action ? `<p>対応判断 ${escape(COMPETITOR_ACTIONS[finding.action] ?? finding.action)}</p>` : ''}${finding.question ? `<p>本人への確認 ${escape(finding.question)}</p>` : ''}</li>`).join('');
}

function competitorActionComments(cycle) {
  const reviewed = list(cycle.competitor_candidates).filter(row => row.reviewed_observations > 0 && competitorFindings(row));
  const pending = list(cycle.competitor_review_queue);
  return `<div class="action-records"><h4>原文照合の対応結果</h4>${reviewed.length ? `<p>原文照合の記録がある情報源 ${number(cycle.competitor_reviewed_total ?? reviewed.length)}件</p><details class="more"><summary>照合内容と次の対応を見る</summary>${reviewed.slice(0, 8).map(row => `<section><h5>${externalLink(row.url)}</h5><ul>${competitorFindings(row)}</ul></section>`).join('')}</details>` : '<p class="muted">原文照合結果の記録待ちです。</p>'}${pending.length ? `<details class="more"><summary>優先して照合する情報源 ${pending.length}件</summary><ul>${pending.map(row => `<li>${externalLink(row.url)}<p>${escape(row.reason)}${list(row.required_categories).length ? `・${escape(row.required_categories.map(key => COMPETITOR_CATEGORIES[key] ?? key).join('・'))}` : ''}</p></li>`).join('')}</ul></details>` : ''}<p><a href="/admin/analytics/?view=search#competitor-evidence">原文・観測の詳細を確認</a></p></div>`;
}

const PAGE_KINDS = { business: '事業者のサービスページ', public: '公的機関・支援機関', listing: '比較・一覧の記事', article: '記事・報道', document: 'PDFなどの資料' };
const FIT_STATES = { fit: '両AIとも自社に合うと判断。次の改善で反映', unfit: '両AIとも合わないと判断。反映しない', disputed: '両AIの判断が分かれたため反映しない' };
const TRAIT_STATES = { uncommon: 'よく表示されるページでも少ない', no_difference: '表示が少ないページとの差が10ポイント未満', insufficient: '比べるページが足りない' };

const POINT_FIELDS = { description: '検索用の説明文', intro: '冒頭の補足文', body: '本文・途中の見出し', site: '構成・構造化データ', owner: '題名・料金・実績など' };
const POINT_STATES = { waiting: '反映待ち', asking: '本人の確認・編集での反映待ち', publishing: '公開の確認待ち', applied: 'HPに反映', settled: 'HPに載っていることを確認', declined: '改善で検討し見送り', obsolete: '自社に合わなくなり終了', unfit: '両AIとも合わないと判断', disputed: '両AIの判断が分かれた' };

function topPagesSection(report, stopped = '') {
  const title = stopped ? '参考にした他社ページと、HPへの反映' : '今日読んだ上位10ページと、HPへの反映';
  if (!report?.date) return block('top-pages', title, `<p class="notice">${stopped ? 'まだ読んだページはありません。本人が選んだURLを渡すと、次の確認で読みます。' : '上位10ページの分析は、次の回の終了後に表示します。'}</p>`);
  const sites = list(report.sites), open = list(report.open), closed = list(report.closed), dropped = list(report.dropped);
  const applied = closed.filter(row => ['applied', 'settled'].includes(row.state));
  const reasons = row => Object.entries(row.reviewers ?? {}).map(([name, value]) => `${name}：${value}`).join('／') || '記録なし';
  const place = row => `${row.path}（${POINT_FIELDS[row.field] ?? row.field}）`;
  const next = row => ['asking', 'publishing'].includes(row.state) ? POINT_STATES[row.state] : ({ site: '改修が必要', owner: '本人の確認が必要' })[row.field] ?? '次の改善で反映';
  const counts = object(report.counts) ? report.counts : null, short = Boolean(report.shortage) && sites.length > 0;
  return block('top-pages', title, `${conclusion(`${escape(report.date)}に${number(sites.length)}件を読みました。${short ? '取得できた分で分析済み（10件に届かず）。' : ''}HPに反映 ${number(applied.length)}件・反映待ち ${number(open.length)}件`)}
    ${report.shortage ? `<p class="notice">${escape(report.shortage)}。${report.complete === false ? '同じ日の次の回で、足りない分だけを読みます。' : ''}</p>` : ''}
    ${report.unjudged ? `<p class="notice">${escape(report.unjudged)}。</p>` : ''}
    ${counts ? `<p class="muted">取得できた ${number(counts.read)}件・サイト側が拒否 ${number(counts.refused)}件・ほかの理由で読めない ${number(counts.failed)}件・次の順位で補った ${number(counts.substituted)}件${finite(counts.judged) ? `・両AIの判断がそろった ${number(counts.judged)}件` : ''}</p>` : ''}
    <p class="muted">${stopped ? '他社のページは、本人が選んで渡したURLだけを読みます。' : '事業者のページを、直近30日の検索・AIの回答に出た回数が多い順に1社1ページずつ、1日1回読みます。'}反映するのは、CodexとClaude Codeの両方が自社に合うと判断し、自社の公開文に裏付けがある点だけです。</p>
    ${open.length ? `<h4>これから反映する点</h4>${dataTable(['場所', '反映すること', '自社に合う理由', 'いまの状態'], open.map(row => [place(row), row.change, row.reason, next(row)]), { caption: 'これから反映する点', text: [0, 1, 2, 3], stacked: true })}` : '<p class="notice">いま反映を待っている点はありません。</p>'}
    ${applied.length ? `<h4>HPに反映した点</h4>${dataTable(['場所', '反映したこと', '結果'], applied.map(row => [place(row), row.change, POINT_STATES[row.state]]), { caption: 'HPに反映した点', text: [0, 1, 2], stacked: true })}` : ''}
    ${open.length ? fold('反映する点の判断理由と、参考にしたページ', dataTable(['反映すること', '両AIの判断理由', '参考にしたページ'], open.map(row => [row.change, reasons(row), list(row.sites).join('、') || '記録なし']), { caption: '反映する点の判断理由', text: [0, 1, 2], stacked: true })) : ''}
    ${fold(`読んだページのよい点 ${sites.length}件`, `<ul>${sites.map(row => `<li>${externalLink(row.url)}<p class="muted">${row.reference ? '本人が選んだページ' : `表示 ${number(row.observations)}回`}</p>${Object.entries(row.strengths ?? {}).map(([name, value]) => `<p>${escape(name)}：${escape(value)}</p>`).join('') || '<p>原文で確かめられた説明はありません。</p>'}</li>`).join('')}</ul>${list(report.unread).length ? `<p class="muted">読めなかったページ ${number(report.unread.length)}件${counts?.substituted ? `（次の順位のページ${number(counts.substituted)}件で補いました）` : ''}：${escape(report.unread.map(row => row.url).join('、'))}</p>` : ''}`)}
    ${dropped.length || closed.length > applied.length ? fold('反映しないと決めた点', dataTable(['場所', '提案', '結果', '理由'], [...dropped, ...closed.filter(row => !applied.includes(row))].map(row => [row.path, row.change, POINT_STATES[row.state] ?? row.state, reasons(row)]), { caption: '反映しないと決めた点', text: [0, 1, 2, 3], stacked: true })) : ''}`);
}

function rankingPagesSection(report, stopped = '') {
  const title = 'よく表示されるページの共通点と、自社に合う差';
  const traits = list(report?.traits);
  if (!traits.length) return block('ranking-pages', title, '<p class="notice">よく表示されるページのタグ・見出しを調べています。次の回の終了後に表示します。</p>');
  const of = state => traits.filter(row => row.state === state);
  const share = value => value.pages ? `${Math.round(value.have / value.pages * 100)}%（${number(value.have)}/${number(value.pages)}件）` : '比較対象なし';
  const table = (rows, last, caption) => dataTable(['特徴', 'よく表示されるページ', '表示が少ないページ', last.label], rows.map(row => [row.label, share(row.frequent), share(row.rare), last.value(row)]), { caption, text: [3], stacked: true });
  const candidates = of('candidate'), owner = of('owner'), excluded = of('excluded'), closed = list(report.closed);
  const others = traits.filter(row => TRAIT_STATES[row.state]);
  const fits = row => list(row.evidence).map(entry => `${entry.target}：${(entry.fit?.state === 'fit' && !row.copy ? '両AIとも自社に合うと判断。サイトの改修で反映' : FIT_STATES[entry.fit?.state]) ?? '両AIの判断待ち'}`).join('／');
  const evidence = candidates.flatMap(row => list(row.evidence).map(entry => [row.label, entry.target, `${entry.path}「${entry.quote}」`, Object.entries(entry.fit?.reviewers ?? {}).map(([name, value]) => `${name}：${value.reason}`).join('／') || '判断待ち']));
  const pages = list(report.pages).map(page => {
    const outline = page.outline;
    return `<section><h4>${externalLink(page.url)}</h4><p class="muted">${escape(PAGE_KINDS[page.kind] ?? page.kind)}・表示 ${number(page.observations)}回・${escape(list(page.providers).map(providerName).join('・'))}</p>${outline ? dataTable(['タグ・構成', '内容'], [
      ['タイトル', outline.title || '記載なし'], ['検索用の説明文', outline.description || '記載なし'], ['主な見出し', list(outline.headings).map(row => row.text).join('／') || '記載なし'],
      ['構造化データ', list(outline.schema_types).join('・') || 'なし'], ['更新日', outline.updated || '記載なし'], ['本文の量', `${number(outline.text_length)}字・表${number(outline.tables)}・画像${number(outline.images)}・動画${number(outline.videos)}`],
    ], { caption: `${page.url} のタグと構成`, text: [1] }) : '<p>HTMLではないため、タグの記録はありません。</p>'}<p class="muted">表示された検索・質問：${escape(list(page.queries).join('／'))}</p></section>`;
  }).join('');
  return block('ranking-pages', title, `${conclusion(`自社に足りない点のうち、反映の候補 ${candidates.length}件・本人の確認待ち ${owner.length}件・自社に合わないので反映しない ${excluded.length}件`)}
    <p class="muted">${stopped ? `${escape(stopped)}までの自動検索で、自社が載らなかったときに出たページの記録です。他社のページは読み直さず、自社ページだけを毎日読み直して差を更新します` : '自社が載らなかった検索・AIの回答に出たページのタグと構成を毎回調べ、事業者のサービスページどうしで比べています'}（確認済み ${number(report.inspected_total)}件・未確認 ${number(report.waiting)}件・${escape(report.date)}時点）。「よく表示される」は直近30日に${number(report.frequent_from)}回以上です。多い特徴が順位の原因とは限らないため、自社の公開文に裏付けがあり、両AIが自社に合うと判断したものだけを反映します。</p>
    ${candidates.length ? `<h4>反映の候補</h4>${table(candidates, { label: '対象ページと判断', value: fits }, '自社に合う可能性がある差')}` : '<p class="notice">いま反映の候補はありません。</p>'}
    ${owner.length ? `<h4>本人の確認が必要</h4>${table(owner, { label: '確認すること', value: row => row.reason }, '本人の確認が必要な差')}` : ''}
    ${excluded.length ? `<h4>自社に合わないので反映しない</h4>${table(excluded, { label: '理由', value: row => row.reason }, '反映しない差')}` : ''}
    ${closed.length ? `<h4>前回から自社ページで直った点</h4><ul>${closed.map(row => `<li>${escape(row.label)}（${escape(row.pages.join('、'))}）</li>`).join('')}</ul>` : ''}
    ${evidence.length ? fold('反映の候補の裏付けと、両AIの判断理由', dataTable(['特徴', '対象ページ', '自社の公開文にある裏付け', '判断理由'], evidence, { caption: '反映の候補の裏付け', text: [1, 2, 3], stacked: true })) : ''}
    ${of('present').length ? fold(`自社にもある特徴 ${of('present').length}件`, table(of('present'), { label: '自社', value: () => '対象のページすべてにあり' }, '自社にもある特徴')) : ''}
    ${others.length ? fold(`差として扱わない特徴 ${others.length}件`, table(others, { label: '理由', value: row => TRAIT_STATES[row.state] }, '差として扱わない特徴')) : ''}
    ${pages ? fold(`よく表示されるページのタグと構成 ${list(report.pages).length}件`, pages) : ''}`);
}

function competitorSection(cycle = {}) {
  const stopped = searchStopped(cycle);
  const title = '自社が載らなかった検索と情報源';
  const rows = [...list(cycle.competitor_candidates)].sort((a,b)=>(b.reviewed_observations??0)-(a.reviewed_observations??0)||(b.observations??0)-(a.observations??0));
  if (!rows.length) return block('competitor-evidence', title, '<p class="notice">自社の未掲載が確認された質問・検索の比較対象を収集中です。</p>');
  const categories = COMPETITOR_CATEGORIES;
  const prioritized = list(cycle.competitor_review_queue), pendingTotal = cycle.competitor_pending_total;
  const reviewQueue = prioritized.length ? `<h4>次に原文を確認する情報源</h4>${dataTable(['URL','観測数','出典表示','確認理由','確認する情報'],prioritized.map(row=>[row.url,number(row.observations),number(row.citation_observations),row.reason,list(row.required_categories).map(key=>categories[key]??key).join('・')]),{caption:'原文照合・再確認の優先候補',text:[3,4],links:[0]})}` : '';
  const listed = rows.filter((row,index)=>index<50||row.reviewed_observations);
  const candidates = dataTable(['情報源候補','観測','AI回答','Web検索','出典表示','Web最良順位','AI候補順','原文照合'],listed.map(row=>[row.url,number(row.observations),number(row.ai_observations),number(row.web_observations),number(row.citation_observations),number(row.best_web_position),number(row.best_ai_candidate_position),`${number(row.reviewed_observations)}件`]),{caption:'未掲載質問に現れた他社情報候補',links:[0]});
  const details = rows.filter((row,index)=>index<25||row.reviewed_observations).map(row=>`<section><h4>${externalLink(row.url)}</h4><p class="muted">${row.query_removed ? '識別用クエリは省略しています。' : ''} ${row.reviewed_observations ? `原文照合 ${number(row.reviewed_observations)}件` : '原文未確認'}</p>${dataTable(['媒体','質問','観測日','掲載位置'],list(row.contexts).slice(0,8).map(context=>[providerName(context.provider),`${context.question_id ?? ''} ${context.query ?? ''}`,context.date,number(context.position)]),{caption:'観測した質問と掲載位置',text:[1,2]})}${Object.keys(row.category_counts ?? {}).length ? `<p>${Object.entries(row.category_counts).map(([key,value])=>`${escape(categories[key] ?? key)} 確認${number(value.confirmed)}・未確認${number(value.unknown)}`).join('／')}</p>` : ''}${list(row.public_findings).length ? `<ul>${competitorFindings(row)}</ul>` : ''}</section>`).join('');
  return block('competitor-evidence', title, `<p class="muted">${stopped ? `${escape(stopped)}までの自動検索で、自社が載らなかったときに出ていた情報源の記録です。新しい情報源は自動では増えません。` : '自社が掲載されなかった確認済みの観測から、他社・外部情報の原文を調べる候補を抽出します。原文との照合で確認した情報を次のヒアリングと改善判断に使います。直近30日・確認済みを優先して表示します。'}</p>
    ${conclusion(`情報源の候補 ${number(cycle.competitor_candidates_total ?? rows.length)}件${finite(cycle.competitor_reviewed_total) ? `・原文照合の記録あり ${number(cycle.competitor_reviewed_total)}件` : ''}${finite(pendingTotal) ? `・未照合・再確認 ${number(pendingTotal)}件のうち優先 ${number(prioritized.length)}件` : prioritized.length ? `・優先 ${number(prioritized.length)}件・全数未確認` : ''}`)}
    ${reviewQueue}${listed.length > 10 ? fold(`情報源候補の一覧 ${listed.length}件`, candidates) : candidates}${fold('観測条件・原文照合の内訳', details)}`);
}

const BING_LABELS = {verified:'認証済み',unverified:'認証待ち',not_registered:'未登録',not_connected:'未接続',observed:'取得済み',unavailable:'未取得',error:'取得失敗',submitted:'送信済み',processed:'処理済み'};
const bingState = value => BING_LABELS[value] ?? '未確認';
const bingValue = (report, key) => report.status === 'observed' ? number(report[key]) : '—';
const bingPeriod = report => report.start && report.end ? `${report.start} ～ ${report.end}` : '期間未確認';
const bingLink = '<p><a href="https://www.bing.com/webmasters/">Bing Webmaster Toolsを開く →</a></p>';

function bingSearchSection(bing) {
  const data = bing ?? {};
  const registration = data.registration ?? {}, connection = data.api_connection ?? {}, sitemap = data.sitemap ?? {}, report = data.search ?? {};
  const failed = [sitemap.status === 'error' && 'サイトマップ', report.status === 'error' && '検索実績'].filter(Boolean);
  const status = connection.status === 'error' ? '公式データへの接続に失敗しています。'
    : connection.status !== 'observed' ? `公式データへの接続は「${bingState(connection.status)}」です。`
      : failed.length === 1 ? `接続は確認済みです。${failed[0]}の取得だけが失敗しています。`
        : failed.length ? `接続は確認済みです。${failed.join('と')}の取得に失敗しています。`
          : report.status === 'observed' ? '接続と検索実績の取得を確認済みです。' : '接続は確認済みです。検索実績は未取得です。';
  return block('bing-webmaster', 'Bing検索（Bing Webmaster Toolsの公式集計）', `<p class="muted">Bing検索での掲載と訪問を、検索事業者の公式集計で確認します。未取得の項目は「—」で示します。</p>${conclusion(status)}
    ${dataTable(['公式報告','数値','期間'],[['検索表示回数',bingValue(report,'impressions'),bingPeriod(report)],['検索クリック数',bingValue(report,'clicks'),bingPeriod(report)]],{caption:'Bing検索の公式実測',text:[2]})}
    ${dataTable(['確認項目','状態','確認内容'],[['サイト所有登録',bingState(registration.status),registration.detail ?? '登録確認待ち'],['公式API接続',bingState(connection.status),connection.detail ?? '未接続'],['サイトマップ',bingState(sitemap.status),sitemap.detail ?? '登録確認待ち'],['Search Performance',bingState(report.status),`${bingPeriod(report)}・${report.scope==='all_verticals'?'検索面合算':report.scope ?? '対象面未確認'}・${report.detail ?? ''}`]],{caption:'Bingの認証・検索計測',text:[1,2]})}${bingLink}`);
}

function bingAiSection(bing) {
  const report = bing?.ai_performance ?? {};
  const details = [['grounding_queries','AI回答の根拠となる検索語'],['topics','検索テーマ'],['pages','AI回答で引用されたページ'],['time_series','日別引用実績']].filter(([key])=>list(report[key]).length).map(([key,label])=>fold(`${label} ${number(report[`${key}_total`] ?? report[key].length)}件`, `<p class="muted">${escape(bingPeriod(report))}・公式レポートの取得行</p>${dataTable([label,'引用数'],list(report[key]).map(row=>[row.label,number(row.citations)]),{caption:label})}`)).join('');
  return block('bing-ai', 'BingなどのAI回答での引用（公式集計）', `<p class="muted">Microsoft Copilot等のAI回答への掲載を、Bing Webmaster ToolsのAI Performanceで確認します。引用数は検索回答での推薦やサイト訪問数とは別の値です。定点質問、相談フォームの自己申告とは集計元が異なります。</p>
    ${conclusion(report.status === 'observed' ? `AI引用数 ${bingValue(report,'citations')}・1日あたり引用ページ平均 ${bingValue(report,'average_cited_pages')}` : `AI Performanceは「${bingState(report.status)}」です。`)}
    ${dataTable(['公式報告','数値','期間'],[['AI引用数',bingValue(report,'citations'),bingPeriod(report)],['1日あたり引用ページ平均',bingValue(report,'average_cited_pages'),bingPeriod(report)]],{caption:'BingのAI回答の公式実測',text:[2]})}
    <p class="muted">AI Performance ${escape(bingState(report.status))}${report.detail ? `・${escape(report.detail.replace(/。$/, ''))}` : ''}。データが取得された場合は引用ページ、根拠検索語・テーマも確認できます。</p>${details}${bingLink}`);
}

function aioSection(aio) {
  const questions = list(aio.questions);
  const judged = questions.filter(row => typeof row.cited === 'boolean');
  const cited = judged.filter(row => row.cited).length;
  const items = questions.length ? `<ul class="aio">${questions.map(row => `<li>${row.cited === true ? badge('good', '引用あり') : row.cited === false ? badge('critical', '引用なし') : badge('neutral', '判定できず')}<div><p>${escape(row.question)}</p><small>想定ページ ${escape(row.target)}・公式URL ${number(row.official_urls)}件・回答元 ${escape(row.provider ?? '不明')}</small></div></li>`).join('')}</ul>` : '<p class="muted">判定できた質問がありません。</p>';
  const body = aio.end ? `<div class="aio-summary">${judged.length ? `<strong>${cited}<small>/${judged.length}問</small></strong><div><span>当サイトが引用された質問（判定できた質問のうち）</span>${meter(cited, judged.length, `引用 ${cited}/${judged.length}問`)}</div>` : '<strong>—</strong><div><span>判定できた質問はまだありません。</span></div>'}</div>
    <p class="muted">観測日 ${escape(aio.end)}・${escape(aio.detail)}</p>${questions.length > 10 ? fold(`質問ごとの判定 ${questions.length}件`, items) : items}`
    : `<p>${escape(aio.detail || '初回の観測待ち')}</p>`;
  const observations = list(aio.history);
  const past = observations.length ? fold(`過去の引用観測（${observations.length}回）`, `${rankedBars(observations.slice(-8).map(row=>({label:row.date,value:row.judged ? row.cited : null,previous:null})),{unit:'問'})}${dataTable(['観測日','判定できた質問','引用あり','引用割合'],observations.slice().reverse().map(row=>[row.date,number(row.judged),row.judged ? number(row.cited) : '—',rate(ratio(row.cited,row.judged))]),{caption:'Codexへの定点質問の過去の引用観測'})}<p class="muted">判定できた質問の数を併記しています。</p>`) : '';
  const facts = sourceFacts([
    ['出典', 'Codexの検索回答（第三者AI）。決めた質問を当サイトが定期的に尋ねた結果'],
    ['単位', '質問数（当サイトが引用された質問 ÷ 判定できた質問）'],
    ['期間', aio.end ? `観測日 ${aio.end}（1回の観測）` : '観測待ち'],
  ]);
  return block('aio', 'Codexへの定点質問（引用観測）', `<p class="muted">決めた質問をCodexに定期的に尋ね、当サイトが回答に引用されたかを記録しています。第三者AIの回答であり、Google検索の生成AI面とは別の観測です。GoogleのAI Overviewsでの表示や引用を直接観測したものではありません。</p>${body}${facts}${past}`);
}

function searchVisibilitySection(visibility) {
  const title = '検索に掲載されるための公開・登録状態';
  const index = visibility.index;
  if (!index?.date) return block('search-availability', title, '<p class="notice">公開・登録状態の初回検査待ち</p>');
  const publicChecks = list(index.public_checks);
  const favicon = publicChecks.find(row => row.path === '/')?.favicon;
  const displayChecks = favicon ? [...publicChecks, { path: '検索結果ロゴ（公開画像）', ...favicon }] : publicChecks;
  const urls = list(index.checks);
  const published = publicChecks.find(row => row.path === '/sitemap.xml')?.published_urls;
  const registration = index.sitemap_registered === true ? '登録済み' : index.sitemap_registered === false ? '未登録' : '未確認';
  const stateLabel = index.status === 'ok' ? badge('good', '確認済み') : index.registration_waiting === true ? badge('neutral', '登録待ち') : index.status === 'warning' ? badge('critical', '要対応') : badge('neutral', '未確認');

  // 未登録理由別に集計
  const reasonCounts = new Map();
  const unindexedReasons = new Map();
  let undecidedCount = 0;
  for (const row of urls) {
    if (row.verdict === 'PASS') continue;
    const reason = row.coverage || 'Googleの理由未取得';
    if (row.verdict === 'FAIL') {
      reasonCounts.set(reason, (reasonCounts.get(reason) ?? 0) + 1);
    } else if (row.verdict === 'NEUTRAL') {
      unindexedReasons.set(reason, (unindexedReasons.get(reason) ?? 0) + 1);
    } else {
      undecidedCount++;
    }
  }

  if (Number.isInteger(index.total) && Number.isInteger(index.judged_count)) {
    undecidedCount = Math.max(undecidedCount, index.total - index.judged_count);
  }
  const failReasons = [...reasonCounts.entries()].sort((a,b) => b[1] - a[1]);
  const neutralReasons = [...unindexedReasons.entries()].sort((a,b) => b[1] - a[1]);
  const hasUnregisteredBreakdown = failReasons.length || neutralReasons.length || undecidedCount;
  const inspectionState = value => !value || String(value).endsWith('_UNSPECIFIED') ? '未確認' : ({
    INDEXING_ALLOWED: '許可', ALLOWED: '許可', SUCCESSFUL: '取得成功', DISALLOWED: '拒否',
    BLOCKED_BY_META_TAG: 'metaタグで拒否', BLOCKED_BY_HTTP_HEADER: 'HTTPヘッダーで拒否',
  }[value] ?? `要確認（${value}）`);

  const unregisteredSummary = !hasUnregisteredBreakdown ? '' : `
    <div class="tiles compact-tiles">
      ${failReasons.map(([reason, count]) => `<div class="tile"><span class="tile-label">${escape(reason)}</span><strong class="tile-value">${number(count)}</strong></div>`).join('')}
      ${neutralReasons.map(([reason, count]) => `<div class="tile"><span class="tile-label">${escape(reason)}</span><strong class="tile-value">${number(count)}</strong></div>`).join('')}
      ${undecidedCount ? `<div class="tile"><span class="tile-label">判定未取得</span><strong class="tile-value">${number(undecidedCount)}</strong></div>` : ''}
    </div>`;

  return block('search-availability', title, `<p>${stateLabel} ${escape(index.detail)}</p><p class="muted">観測 ${escape(observedAt(index.checked_at) ?? index.date)}・Search Console URL検査の対象範囲${Array.isArray(published) ? `・公開サイトマップ ${published.length}ページ／公開予定 ${number(index.total)}ページ` : ''}</p>
    <div class="tiles">${statTile({label:'Google登録済みURL',value:index.indexed_count,note:`判定 ${number(index.judged_count)} / 対象 ${number(index.total)}ページ`})}<div class="tile"><span class="tile-label">サイトマップ登録</span><strong class="tile-value">${registration}</strong><span class="delta muted">Search Consoleで確認</span></div></div>
    ${displayChecks.length ? dataTable(['公開検査','状態','詳細'], displayChecks.map(row => [row.path, row.status === 'ok' ? '確認済み' : row.status === 'fail' ? '要対応' : '未確認', row.detail]), {text:[1,2]}) : '<p class="muted">公開HTTPの個別検査は未取得です。</p>'}
    ${hasUnregisteredBreakdown ? `<h4>未登録・判定待ちの理由</h4>${unregisteredSummary}` : ''}
    ${urls.length ? `<details class="more"><summary>URLごとの検索登録状態（${urls.length}件）</summary>${dataTable(['URL','登録状態','Googleの判定','インデックス可否','robots.txt','ページ取得'],urls.map(row=>[row.url,row.verdict === 'PASS' ? '登録済み' : ['FAIL','NEUTRAL'].includes(row.verdict) ? '未登録' : '未確認',row.coverage,inspectionState(row.indexing_state),inspectionState(row.robots_txt_state),inspectionState(row.page_fetch_state)]),{text:[1,2,3,4,5]})}</details>` : ''}
    ${index.status === 'warning' ? '<p><a href="/admin/analytics/?view=actions#action-search-availability">公開・登録の改善施策を確認する →</a></p>' : ''}`);
}

function independentAioSection(visibility) {
  const title = 'Claude Code・Codex・Grokの独立検索比較';
  const rows = list(visibility.independent);
  if (!rows.length) return block('independent-aio', title, '<p class="notice">3AIの独立検索観測を待っています。</p>');
  const providers = ['claude','codex','grok'];
  const results = rows.flatMap(row => list(row.providers));
  const compared = results.filter(row => typeof row.cited === 'boolean');
  const outcome = row => {
    if (typeof row?.cited !== 'boolean') return '未確認';
    if (row.cited) return '対象URLの出典あり';
    if (row.official_urls > 0) return '他の公式URLあり';
    return row.mentioned ? '名称の言及あり・公式URLなし' : '公式URL・名称なし';
  };
  const cell = (row, provider) => {
    const found = list(row.providers).find(value => value.provider === provider);
    return found ? `${outcome(found)}（${found.date}）${found.candidate_position ? `／本人の候補順 ${found.candidate_position}番` : ''}${found.leading_example ? `／冒頭候補 ${found.leading_example}` : ''}` : '未観測';
  };
  const table = dataTable(['質問（対応ページ）','Claude Code','Codex','Grok'],rows.map(row=>[`${row.id} ${row.question}（${row.target}）`,...providers.map(provider=>cell(row,provider))]),{text:[1,2,3]});
  return block('independent-aio', title, `<p class="muted">質問ごとに新規会話で公開Web検索を実行した最新記録です。名称の言及は候補として推奨されたかを意味しません。AIの回答順序とGoogle検索順位は別の指標です。</p>
    <div class="tiles">${statTile({label:'検索・回答確認済み',value:compared.length,note:`予定 ${rows.length*providers.length}観測`})}${statTile({label:'対象ページの出典あり',value:compared.length ? compared.filter(row=>row.cited).length : null,note:`判定 ${compared.length}観測`})}</div>
    ${rows.length > 10 ? fold(`質問ごとの比較 ${rows.length}件`, table) : table}`);
}

const directWeb = provider => ['google-local', 'google', 'bing'].includes(provider);
function cleanWebContext(context, provider) {
  // シークレットウィンドウは、Bingと、位置指定なしか東京指定のGoogle検索を1語ごとに開き直した記録だけを扱う。
  const isolated = context?.session === 'fresh-browser-context' ? context.initial_cookie_count === 0 && context.cache_disabled === true :
    context?.session === 'work-chrome-incognito' && context.session_isolated === true &&
      (['google-local', 'bing'].includes(provider) || (provider === 'google' && context.city_requested === '東京'));
  return isolated && context.account === 'signed-out' && context.query_confirmed === true &&
    context.language_requested === 'ja' && context.region_requested === 'jp' &&
    context.personalization === (['google','google-local'].includes(provider) ? 'disabled-requested' : 'fresh-session');
}

function cleanManualGoogleContext(context) {
  return context?.session === 'fresh-incognito-window' && context.account === 'signed-out' &&
    context.fresh_session_confirmed === true && context.query_confirmed === true &&
    context.personalization === 'disabled-requested' && context.language_requested === 'ja' && context.region_requested === 'jp';
}

const cleanGoogleRows = record => list(record?.observations).filter(row => cleanWebContext(row.search_context, 'google') || cleanManualGoogleContext(row.search_context));

function publicSearchObservations(record, surface) {
  const rows = surface === 'google' ? cleanGoogleRows(record) : list(record?.observations);
  const [id, title, kind] = {
    overview: ['google-overviews','Google AIによる概要（実画面）','AI概要'],
    aiMode: ['google-ai-mode','Google AIモード（実画面）','AI回答'],
    chatgpt: ['chatgpt-search','ChatGPT Web検索（実画面）','AI回答'],
    google: ['google-results','Google通常検索（実画面）','確認結果数'],
    web: ['web-search','通常のWeb検索ツール観測','確認結果数'],
  }[surface];
  if (!rows.length) return block(id, title, '<p class="notice">観測待ち</p>');
  const seen = value => value === true ? '確認あり' : value === false ? '確認範囲に表示なし' : '未確認';
  const judged = rows.filter(row => typeof row.official_link_observed === 'boolean');
  const table = dataTable(['検索語',kind,'公式URL',...(surface === 'google' ? ['自然検索順位'] : []),'観測範囲・出典の例'],rows.map(row=>[`${row.query_id} ${row.query}`,kind === 'AI概要' ? seen(row.overview_seen) : kind === 'AI回答' ? seen(row.answer_seen) : number(row.displayed_source_count),seen(row.official_link_observed),...(surface === 'google' ? [Number.isInteger(row.first_position) ? `${row.first_position}位` : row.official_link_observed === false ? '確認範囲に掲載なし' : '順位未確認'] : []),row.detail ?? '']),{text:[1,2,3,4],caption:`${title}の検索語ごとの結果`});
  return block(id, title, `${conclusion(`公式URL確認 ${number(judged.filter(row=>row.official_link_observed).length)} / ${number(judged.length)}検索語・観測 ${rows.length}件`)}<p class="muted">観測 ${escape(observedAt(record.observed_at))}・${escape(record.condition)}</p>${rows.length > 10 ? fold(`検索語ごとの結果（${rows.length}件）`, table) : table}`);
}

// 定点検索の記録を、通常検索（web=true）とAI媒体（web=false）のどちらか一方へ必ず振り分ける。
function searchCycleParts(cycle, web) {
  if (!cycle?.date) return null;
  const own = provider => isWebSearch(provider) === web;
  const tokyo = cycle.google_search_city === '東京';
  // Googleだけは位置の条件で集計が分かれるため、東京指定と旧条件を名前で区別する。
  const name = (value, context) => value === 'google' && tokyo
    ? context && context.location_method !== 'simulated-device' ? 'Google通常検索（旧条件）' : 'Google通常検索（東京指定）' : providerName(value);
  const cleanAggregates = cycle.web_conditions === 'fresh-signed-out';
  const usable = row => own(row.provider) && (!directWeb(row.provider) || cleanAggregates);
  const usableObservation = row => own(row.provider) && (!directWeb(row.provider) || cleanWebContext(row.search_context, row.provider));
  const runs = list(cycle.runs).map(run => ({...run, providers: list(run.providers).filter(row => own(row.provider)).map(provider =>
    directWeb(provider.provider) && !cleanAggregates ? {...provider, observed:0, hits:null} : provider)}));
  const today = runs.filter(row => row.date === cycle.date);
  const scheduled = list(cycle.scheduled_hours);
  const displayedHours = [...new Set([...scheduled, ...today.map(row => row.slot)])].sort((a,b)=>a-b);
  const count = values => values.length ? `${values.reduce((sum,row)=>sum+row.observed,0)}/${values.reduce((sum,row)=>sum+row.planned,0)}` : '—';
  const slots = displayedHours.map(hour => {
    const run = today.find(row => row.slot === hour);
    if (!run) return [`${hour}:00`,'未実施','—','—'];
    const state = run.status === 'ok' ? '取得完了' : run.status === 'running' ? '実行中' : '一部未確認';
    const extra = run.mode === 'supplemental' ? '追加・' : run.mode === 'catchup' ? '欠測補完・' : '';
    return [`${hour}:00`,`${extra}${run.active === false ? `旧条件・${state}` : state}`,count(run.providers.filter(row => row.role !== 'fallback')),count(run.providers.filter(row => row.role === 'fallback'))];
  });
  const byRun = runs.slice().reverse().flatMap(run=>run.providers.map(row=>[
    `${run.date} ${run.slot}:00`,name(row.provider, row.provider === 'google' && (run.date < '2026-12-23' || (run.plan_version && !run.plan_version.includes('-tokyo-device'))) ? {} : undefined),`${row.observed}/${row.planned}`,typeof row.hits === 'number' ? number(row.hits) : '未確認',`${row.role === 'fallback' ? '補完 ' : run.active === false ? '旧条件 ' : ''}${row.hits === null ? '判定待ち' : ''}`
  ]));
  const webObservation = row => {
    const count = Number.isInteger(row.result_count) ? `取得${row.result_count}件` : '取得件数未確認';
    const position = Number.isInteger(row.position) ? `取得リンクの${row.position}番目` : row.hit ? '公式URLあり（順位は未確認）' : '取得範囲に公式URLなし';
    if (!directWeb(row.provider)) return `${position}／${count}`;
    const location = row.search_context?.location_method === 'simulated-device' && row.search_context?.city_requested === '東京'
      ? `東京のデバイス位置を指定（${row.search_context.location_text ?? '確認詳細なし'}・回線所在地未確認）` : row.search_context?.location_method === 'no-override' ? `位置指定なし（${row.search_context.location_text ?? '現在地未確認'}）` : '検索者の所在地未確認';
    return `${position}／${count}／未ログイン・新規セッション／日本・日本語指定／${location}`;
  };
  const observations = (values, caption) => dataTable(['検索語・質問','媒体','最新の掲載','補足','確認した推移'], values.map(row=>[
    `${row.id} ${row.query}`,name(row.provider,row.search_context),row.target_hit ? '対象ページあり' : row.hit && row.target_hit === null ? '公式サイトあり（ページは未確認）' : row.hit ? '他の公式ページあり' : row.unclear ? '判定できず（参照先のURLが不明）' : '確認範囲に表示なし',
    row.kind === 'web' ? `${webObservation(row)}${['google','google-local'].includes(row.provider) && row.overview_seen ? `／AI概要 ${row.overview_hit === true ? '公式URLあり' : row.overview_hit === false ? '確認範囲になし' : '出典未確認'}` : ''}` : [row.citation_position ? `公式URL ${row.citation_position}番目（回答内URL順）` : null, row.mentioned ? '名称の言及あり' : null].filter(Boolean).join('／') || '—',
    list(row.history).map(item=>`${item.date.slice(5)} ${item.slot}時${item.search_context?.city_requested === '東京' ? ' 東京' : row.provider === 'google-local' ? (item.local_hyogo_confirmed === true ? ' 兵庫県内' : item.local_hyogo_confirmed === false ? ' 県外（目標の評価対象外）' : ' 所在地未判定') : ''} ${item.target_hit ? '○' : item.hit && item.target_hit === null ? '□' : item.hit ? '△' : item.unclear ? '不明' : 'なし'}`).join(' / ')
  ]), {text:[1,2,3,4],caption});
  const latest = list(cycle.latest).filter(usableObservation), legacy = list(cycle.legacy_latest).filter(usableObservation);
  const catalog = list(web ? cycle.plan?.web_queries : cycle.plan?.questions);
  const focus = list(cycle.focus_results).filter(usable), regional = list(cycle.regional_results).filter(usable);
  const verification = list(cycle.verification?.results).filter(usableObservation);
  const failures = list(cycle.runs).filter(run => run.date === cycle.date).flatMap(run=>Object.entries(object(run.failures)?run.failures:{}).map(([key,value])=>({ ...failureKey(key), hour:`${run.slot}:00`, value }))).filter(row => own(row.provider));
  const listed = latest.filter(row => row.hit).length;
  const pageUnknown = latest.filter(row => row.hit && row.target_hit === null).length;
  return {
    observed: latest.length,
    regional: regional.length ? `<p class="muted">明石と兵庫県を重点地域に、神戸も毎回観測します。${web ? '通常検索は取得した掲載順を使います。補完検索はGoogle・Bingの実画面と区別します。位置指定なしの集計はGoogleが兵庫県内と表示した観測を採用します。' : 'AIは回答本文から候補番号と公式URLを確認できた件数で集計します。'}公式URLの未掲載件数と順位確認件数を区別します。地域は検索語に含まれる地域名です。取得順や1番目の確認は個別の条件での観測回数であり、地域住民全体の検索順位は未確認です。</p>
      ${splitObserved(regional, rows => dataTable(['地域','媒体','観測件数','公式URLあり','取得範囲に公式URLなし','取得順・候補順確認数','1番目の観測回数'],rows.map(row=>[row.region,name(row.provider),row.observed ? number(row.observed) : '未確認',number(row.hits),number(row.unlisted),number(row.rank_checked),number(row.top)]),{text:[0,1],caption:`明石・神戸・兵庫県の掲載状況（${web ? '通常検索' : 'AI回答'}）`}), cycle)}` : '',
    results: `${conclusion(latest.length ? `最新の確認 ${number(latest.length)}件のうち、公式サイトの掲載あり ${number(listed)}件（対象ページ ${number(latest.filter(row => row.target_hit).length)}件${pageUnknown ? `・ページ未確認 ${number(pageUnknown)}件` : ''}）` : '条件を確認できた観測はまだありません。')}
      ${focus.length ? fold(`重点検索の直近7日間の掲載状況（${focus.length}件）`, `<p class="muted">媒体別の取得成功件数を母数とします。観測のない媒体は未確認です。先頭は${web ? '通常検索の取得順' : 'AI回答内のURL出現順'}です。同じ検索IDで推移を比較できます。</p>${splitObserved(focus, rows => dataTable(['検索意図','媒体','観測件数','公式URLあり','対象ページあり','先頭のURLが公式'],rows.map(row=>[row.cluster,name(row.provider),row.observed > 0 ? number(row.observed) : '未確認',number(row.hits),`${number(row.target_hits)}${row.target_unconfirmed ? `（ほかにページ未確認 ${number(row.target_unconfirmed)}）` : ''}`,number(row.first)]),{text:[0,1],caption:'重点検索の掲載状況'}), cycle)}`) : ''}
      ${latest.length ? fold(`${web ? '検索語' : 'AI質問'}ごとの掲載推移（${latest.length}件）`, `<p class="muted">○は対象ページ、△はほかの公式ページ、□は公式サイトの掲載あり・ページは未確認、「なし」は取得範囲で未掲載。</p>${observations(latest, '最新条件の掲載推移')}`) : ''}`,
    conditions: `<p class="muted">${web ? `Google・Bingの未ログイン・新規セッションで、毎回同じ検索語を確認します。ログインを求められた回は検索せず、未取得として残します。${list(cycle.google_location_conditions).includes('no-override') && list(cycle.google_location_conditions).includes('simulated-device') ? 'Googleは位置指定なし（実際の現在地表示を記録）と東京デバイス位置指定で同じ検索語を観測します。${googleHours(cycle)}実際の東京回線は未確認です。' : tokyo ? 'Googleは東京のデバイス位置を指定し、確認済みの位置を集計します。実際の東京回線は未確認です。' : ''}` : 'ChatGPT・Gemini・Claude・Grokは仕事用Chromeのログイン状態で質問ごとに新しい会話を開き、Google AIモードはログインしていないシークレットウィンドウで質問ごとに開き直して観測します。ログインが切れているときや本人確認を求められたときは質問を送らず、未取得として残します。Microsoft Copilotは2026-12-25から対象外です。Google AIモードの、それ以前のログインした状態の記録は比較に使いません。'}</p>
      ${conclusion(`${cycle.date}の確認 ${count(today.flatMap(run => run.providers))}件・1日${scheduled.length || 1}回の予定`)}
      ${dataTable(['時刻','回全体の状態',web ? 'Google・Bing検索 確認/予定' : 'Web版AI 確認/予定','補完 確認/予定'],slots,{text:[1,2,3],caption:`${cycle.date}の時刻別の取得状況`})}
      ${failures.length ? fold(`取得できなかった条件（${failures.length}件）`, dataTable(['時間帯','媒体・質問','理由'],failures.map(row=>[row.hour,`${name(row.provider)}${row.question ? `・${row.question}` : ''}`,row.value]),{text:[1,2],caption:'今日取得できなかった条件'})) : ''}
      ${byRun.length ? fold('直近7日間・媒体別の掲載推移', dataTable(['日時','媒体','確認/予定','公式URL掲載','備考'],byRun,{text:[1,2,3,4],caption:'媒体別の掲載推移'})) : ''}
      ${catalog.length ? fold(web ? `現在のWeb検索語（短語・${catalog.length}語）` : `現在のAI質問（文章・${catalog.length}問）`, dataTable(['検索ID','質問・検索語','実行条件','照合先'], catalog.map(row=>[row.id,row.text,`${row.focus ? '重点・' : ''}${row.fixed ? '毎回' : '入れ替え'}`,row.path ?? '—']),{text:[1,2,3],caption:'定点検索に使う質問・検索語'})) : ''}
      ${verification.length ? fold(`改版後の別途確認（${verification.length}件）`, `<p class="muted">${escape(cycle.verification.date)}・定期観測の集計とは別の確認です。</p>${dataTable(['媒体','質問・検索語','公式URL','確認内容'],verification.map(row=>[name(row.provider),row.query ?? row.id,row.hit === true ? '掲載あり' : row.hit === false ? '確認範囲に表示なし' : '未確認',row.detail ?? '—']),{text:[1,2,3],caption:'改版後の別途確認'})}`) : ''}
      ${legacy.length ? fold(`旧条件の検索観測（${legacy.length}件）`, observations(legacy, '旧条件の検索観測')) : ''}`,
  };
}

function regionalSection(cycle, parts) {
  const rows = list(cycle?.regional_gsc);
  if (!parts?.regional && !rows.length) return null;
  const known = rows.filter(row => Number.isFinite(row.average_position));
  return block('regional-goals', '明石・神戸・兵庫県の上位掲載目標', `${parts?.regional ?? ''}${rows.length ? `<h4>Search Consoleの地域別平均掲載順位</h4>${known.length ? '' : '<p class="notice">取得行がないため、平均掲載順位は未確認です。</p>'}<p class="muted">確定したページと検索語の組み合わせを表示回数で加重します。検索語に含まれる地名で分類し、検索者の所在地は確認できません。ページ別集計であり、全員共通の順位ではありません。取得行がないときは未確認。複数の地域名を含む検索語は、明石、神戸、兵庫県の順で1地域に集計します。</p>${dataTable(['地域','期間','取得日数','表示回数','平均掲載順位'],rows.map(row=>[row.region,`${row.start}〜${row.end}`,`${row.days}/7日`,number(row.impressions),Number.isFinite(row.average_position) ? row.average_position.toFixed(2) : '未確認']),{text:[0,1,2],caption:'地域別の平均掲載順位'})}` : ''}`);
}

function googleHours(cycle) {
  const hours = provider => list(cycle.google_hours?.[provider]).map(hour => `${hour}時`).join('・');
  return hours('google') && hours('google-local') ? `東京指定は${hours('google')}、位置指定なしは${hours('google-local')}に行います。` : '';
}

function locationComparisonSection(cycle) {
  const rows = list(cycle?.location_comparisons), trend = list(cycle?.location_trend);
  if (!rows.length && !trend.length) return null;
  const result = observation => observation == null ? '未確認' : Number.isInteger(observation.position) ? `${observation.position}番目` : observation.hit ? '公式URLあり（順位は未確認）' : '取得範囲に公式URLなし';
  // 回を分けて比べた組は、それぞれの回を示す。片方が未取得なら後の回だけを示す。
  const times = row => row.no_location && row.tokyo && row.no_location.slot !== row.tokyo.slot
    ? `指定なし ${row.no_location.slot}時・東京 ${row.tokyo.slot}時` : `${row.slot}:00`;
  const paired = rows.filter(row => row.no_location && row.tokyo);
  const connections = object(cycle.connections) ? cycle.connections : {};
  const missing = [['no_location','google-local','位置指定なし'],['tokyo','google','東京指定']].filter(([key]) => rows.some(row => !row[key]))
    .map(([key,provider,label]) => `${label}は${number(rows.filter(row => !row[key]).length)}件が未取得${connections[provider]?.reason ? `（${connections[provider].reason}）` : ''}`);
  return block('google-location-comparison', 'Google検索の位置指定なしと東京指定の比較', `
    ${conclusion(rows.length ? `比較できた件数 ${number(paired.length)}/${number(rows.length)}件` : '本日の比較は、両方の回が終わると表示します。')}
    <p class="muted">どちらもログインしていない新しい画面で、同じ日に同じ検索語を調べた結果です。${googleHours(cycle)}東京指定は端末の位置を東京として伝えたもので、東京の回線からの検索ではありません。取得時刻も異なるため、差の原因は場所だけとは限りません。</p>
    ${missing.length ? `<p class="notice">比べられなかった理由：${escape(missing.join('、'))}。</p>` : ''}
    ${trend.length ? `<h4>日ごとの集計</h4><p class="muted">両方の結果を取得できた組だけを数えます。同じ日に東京指定を2回行う検索語は、2件と数えます。位置指定なしの現在地が兵庫県内と確認できない組と、順位を読めない組は「判定できない」に入れます。</p>${dataTable(['日付','比較できた件数','東京指定が上','同じ順位','位置指定なしが上','東京指定だけ掲載','位置指定なしだけ掲載','どちらも掲載なし','判定できない'],trend.map(row=>[row.date,`${number(row.paired)}/${number(row.planned)}`,...['tokyo_higher','same','local_higher','tokyo_only','local_only','neither','unknown'].map(key=>number(row[key]))]),{text:[0],caption:'Google検索の位置の条件別の日ごとの集計'})}` : ''}
    ${rows.length ? fold('検索語ごとの比較', dataTable(['時間帯','検索語','位置指定なし','東京指定'],rows.map(row=>[times(row),row.query,result(row.no_location),result(row.tokyo)]),{text:[0,1,2,3],caption:'Google検索の位置の条件別の掲載結果'}), true) : ''}`);
}

function openItemsSection(cycle) {
  const ledger = cycle?.open_items;
  if (!object(ledger) || !ledger.updated_at) return null;
  const items = list(ledger.open), owned = owner => items.filter(row => row.owner === owner);
  const when = value => typeof value === 'string' ? observedAt(value) : '—';
  const table = (rows, caption) => dataTable(['作業','いまの状態','次にすること','再開・確認の時期','最初に見つけた日時','確かめた回数'],
    rows.map(row => [row.title,row.detail || '—',row.next_action,when(row.resume_when),when(row.first_seen),number(row.attempts)]),{text:[0,1,2,3,4],caption});
  const groups = [['auto','自動で続ける作業'],['wait','時期・観測がそろうのを待つ作業']];
  const actionable = [...owned('owner'), ...owned('manual')];
  const nextSteps = actionable.map(row => {
    const who = row.owner === 'owner' ? '本人の操作' : '手動で確認';
    const reviewLink = row.reason_code === 'brand-source-check'
      ? '<a href="/admin/analytics/?view=aio#brand-service">媒体ごとの回答と公式情報の照合結果を見る →</a>' : '';
    return `<li><strong>${escape(row.title)}</strong>
      <p>${escape(row.detail || '状態の記録待ち')}</p>
      <p class="next-step"><strong>${who}</strong>${escape(row.next_action || '次の操作は未確認')}</p>
      ${reviewLink}
      ${row.resume_when ? `<p class="muted">再開・確認の時期　${escape(when(row.resume_when))}</p>` : ''}</li>`;
  });
  const results = {done:'完了を確認',carried:'次の回へ引き継ぎ',partial:'一部取得・欠測あり（終了）',short:'取得できた分で分析済み（10件に届かず）',unjudged:'両AIの判断がそろわないページを残して終了',missed:'欠測',expired:'評価しないまま引き継ぐ日数を過ぎた（終了）',withdrawn:'根拠・対象がなくなった',superseded:'後の編集で置き換え',merged_manually:'手動で統合'};
  const resolved = list(ledger.resolved), missed = list(ledger.missed);
  return block('open-items', '終わっていない作業と必要な操作', `${conclusion(items.length ? `未完了 ${number(items.length)}件（本人の操作待ち ${number(owned('owner').length)}件・自動で継続 ${number(owned('auto').length)}件・時期待ち ${number(owned('wait').length)}件・手動の候補 ${number(owned('manual').length)}件）` : '未完了の作業はありません')}
    <p class="muted">更新 ${escape(when(ledger.updated_at))}。終わったことを記録で確かめるまで残し、次の回へ引き継ぎます。</p>
    ${nextSteps.length ? `<h4>いま確認できる作業</h4><ul class="open-actions">${nextSteps.join('')}</ul>
      ${fold('確認履歴と再開時期', table(actionable, '本人の操作と手動対応の履歴'))}` : ''}
    ${groups.filter(([owner]) => owned(owner).length).map(([owner, title]) => fold(`${title}（${owned(owner).length}件）`, table(owned(owner), title))).join('')}
    ${missed.length ? fold(`欠測になった回・欠測のある回（終了・直近7日・${missed.length}件）`, dataTable(['日付','時間帯','扱い'],missed.map(row => [row.date,`${row.slot}:00`,row.detail]),{text:[0,1,2],caption:'欠測になった回'})) : ''}
    ${resolved.length ? fold(`一覧から外れた作業（最新${resolved.length}件）`, dataTable(['作業','結果','日時'],resolved.map(row => [row.title,results[row.resolution] ?? '未確認',when(row.resolved_at)]),{text:[0,1,2],caption:'一覧から外れた作業'})) : ''}`);
}

function improvementCycleSection(cycle) {
  if (!cycle?.date) return null;
  const improvement = cycle.improvement || {};
  const metrics = object(improvement.metrics) ? improvement.metrics : {};
  const ga = metrics.ga4 || {};
  const searchValue = period => Array.isArray(period) ? period.map(v => number(v)).join(' / ') : '未確認';
  const linkValue = link => finite(link?.actions) || finite(link?.views) ? `${number(link.actions)} / ${number(link.views)}` : '—';
  const metricRows = [];
  for (const [key,label] of [['overall','Google検索（ページ集計の表示 / クリック）'],['generativeAi','生成AI面（ページ集計の表示 / クリック）']]) {
    const m = metrics[key];
    if (m) metricRows.push([m.previous_total || m.current_total ? label : label.replace('ページ集計','トップURL集計'),searchValue(m.previous_total ?? m.previous),searchValue(m.current_total ?? m.current),`前期欠測 ${list(m.previous_missing).length}日・今期 ${list(m.missing).length}日`]);
  }
  if (object(metrics.ga4)) {
    for (const [key,label] of [['sessions','閲覧セッション'],['active_users_daily_average','1日平均アクティブユーザー'],['new_users','新規利用者']]) {
      metricRows.push([label,number(ga.previous?.[key]),number(ga.current?.[key]),`前期欠測 ${list(ga.previous_missing).length}日・今期 ${list(ga.missing).length}日`]);
    }
    metricRows.push(['トップの相談案内（クリック / 表示）',linkValue(ga.previous?.contact_link),linkValue(ga.current?.contact_link),'取得条件に合わせた比較']);
    metricRows.push(['トップの直接フォーム案内（クリック / 表示）',linkValue(ga.previous?.form_link),linkValue(ga.current?.form_link),'取得条件に合わせた比較']);
    metricRows.push(['Googleフォームへのクリック',number(ga.previous?.form_clicks),number(ga.current?.form_clicks),`前期 ${number(ga.previous?.form_referral_days ?? 0)}/7日・今期 ${number(ga.current?.form_referral_days ?? 0)}/7日取得`]);
  }
  const measured = metricRows.length ? dataTable(['統合する実測','前期間','今期間','確認範囲'],metricRows,{text:[3],caption:'統合改善に使った実測'}) : '';
  const explanation = improvement.selection?.reason?.explanation ? `<p>${escape(improvement.selection.reason.explanation)}</p>` : '';
  return block('improvement-cycle', '各回の評価結果と今後の方針', roundReports(cycle) +
    (explanation || measured ? fold('最新の判断で使った選び方と実測', `${explanation}<p class="muted">取得した日がない指標は「—」で示します。</p>${measured}`) : ''));
}

// 各回の掲載結果・前回との差・判断・今後の方針。本日分を開いて示し、前日以前は日ごとに畳む。
function roundReports(cycle) {
  const groups = { google: 'Google検索（東京指定）', 'google-local': 'Google検索（位置指定なし・明石）', bing: 'Bing検索', ai: 'AIの回答' };
  const editorialStates = { published: '公開済み', ready: '公開前の候補あり', skipped: '追加なし', rejected: '検収で不合格', failed: '照合できず', pending: '照合待ち' };
  const reports = list(cycle.round_evaluations).map(row => ({ ...row, date: row.date ?? cycle.date }));
  const result = row => {
    const name = groups[row.group] ?? row.group, unit = row.group === 'ai' ? '問' : '語';
    if (!row.observed) return `${name}：取得できず（予定${number(row.planned)}${unit}）`;
    const changes = [['新たに掲載', row.gained], ['掲載されなくなった', row.lost], ['順位が上昇', row.up], ['順位が下降', row.down]].filter(([, count]) => count > 0).map(([label, count]) => `${label} ${number(count)}`);
    return `${name}：${number(row.observed)}/${number(row.planned)}${unit}を確認し、公式サイトの掲載は${number(row.hits)}${unit}${row.first ? `（1位 ${number(row.first)}${unit}）` : ''}。${row.compared ? `前回と比べられた${number(row.compared)}${unit}のうち、${changes.join('・') || '変化なし'}` : '前回と比べられる記録なし'}`;
  };
  const items = rows => rows.length ? `<ul class="fact-points">${rows.map(text => `<li>${escape(text)}</li>`).join('')}</ul>` : '—';
  const card = row => {
    const state = decision(row) ?? ['neutral', row.run_status === 'running' ? '検索中' : row.run_status ? '評価待ち' : '実行待ち'];
    const fact = (label, html) => html ? `<div><dt>${label}</dt><dd>${html}</dd></div>` : '';
    return `<article class="action"><div><h4>${row.slot == null ? `${escape(row.date)}の評価` : `${escape(row.date)} ${number(row.slot)}:00の回`}</h4><p class="chips">${badge(...state)}</p></div><dl class="facts action-facts">
      ${fact('掲載結果', list(row.results).length ? `${items(row.results.map(result))}${row.results_after_decision ? '<p class="muted">判断の後に取り直した結果を含みます。取り直した分は、この回の判断には使っていません。</p>' : ''}` : '')}
      ${fact('判断と理由', row.detail ? prose(row.detail) : '')}
      ${fact('今後の方針', list(row.policy).length ? items(row.policy) : '')}
      ${fact('公開', row.release?.detail ? prose(row.release.detail) : '')}
      ${fact('note・YouTubeとの照合', row.editorial ? `${escape(editorialStates[row.editorial.status] ?? '確認中')}${row.editorial.detail ? `：${escape(row.editorial.detail)}` : ''}` : '')}</dl></article>`;
  };
  const cards = rows => `<div class="actions">${rows.map(card).join('')}</div>`;
  const today = reports.filter(row => row.date === cycle.date);
  const stopped = searchStopped(cycle);
  const waiting = list(cycle.review_hours ?? cycle.scheduled_hours).filter(hour => !today.some(row => row.slot === hour));
  const past = [...new Set(reports.filter(row => row.date !== cycle.date).map(row => row.date))].sort().reverse();
  return `<p class="muted">${stopped ? `毎日1回、Search ConsoleとGA4の実績からサイトを変更するかを判断した記録です。公開は週に1件までです。終わらなかった判断と公開は、同じ日の予備の時刻に続けます。${escape(stopped)}までの回には、自動検索の掲載結果も残しています。` : '検索のたびに、掲載結果を前回と比べ、サイトを変更するかを判断した記録です。終わらなかった判断と公開は、毎時の取り直しで続けます。前回との差は、同じ媒体・同じ検索語（質問）どうしだけを比べています。1回の差だけでは、変更の効果とは判断しません。'}</p>
    ${today.length ? cards([...today].sort((a, b) => (b.slot ?? 0) - (a.slot ?? 0))) : ''}
    ${waiting.length ? `<p class="notice">${waiting.map(hour => `${number(hour)}:00`).join('・')}の回は実行待ちです。</p>` : ''}
    ${past.map(date => fold(`${date}の評価と方針`, cards(reports.filter(row => row.date === date)))).join('')}`;
}

function searchFindingsSection(findings) {
  const title = '表示される・されない要因と改善方針';
  const rows = list(findings?.items);
  if (!rows.length) return block('search-findings', title, '<p class="notice">要因の調査記録を待っています。</p>');
  const card = row => `<article class="action"><div><h4>${escape(row.title)}</h4><p class="chips">${badge(row.status === '対応必要' ? 'warning' : 'neutral', row.status)}</p></div><dl class="facts action-facts">
      <div><dt>要因・不足情報</dt><dd>${prose(row.gap)}</dd></div>
      <div><dt>改善の取り組み</dt><dd>${prose(row.action)}</dd></div><div><dt>確かめ方</dt><dd>${prose(row.validation)}</dd></div></dl>
      <details class="action-details"><summary>観測と根拠を見る</summary><dl class="facts action-facts">
      <div><dt>観測・差分</dt><dd>${prose(row.observation)}</dd></div>
      ${row.effect ? `<div><dt>効果の判定</dt><dd>${prose(row.effect)}</dd></div>` : ''}
      <div><dt>根拠</dt><dd>${list(row.sources).map(source => typeof source === 'string' && source.startsWith('https://') ? `<a href="${escape(source)}" rel="noreferrer">${escape(source)}</a>` : escape(source)).join('<br>')}</dd></div></dl></details></article>`;
  const cards = values => `<div class="actions">${values.map(card).join('')}</div>`;
  const needed = rows.filter(row => row.status === '対応必要'), rest = rows.filter(row => row.status !== '対応必要');
  return block('search-findings', title, `<p class="muted">調査 ${escape(findings.date)}・参考サイト ${escape(findings.reference)}。実測と改善仮説、公開に必要な材料を確認できます。</p>
    ${conclusion(`対応が必要な要因 ${needed.length}件・反映や確認が済んだ要因などの記録 ${rest.length}件`)}${needed.length ? cards(needed) : ''}${rest.length ? fold(`そのほかの要因 ${rest.length}件（${[...new Set(rest.map(row => row.status))].join('・')}）`, cards(rest)) : ''}`);
}

function searchPage(snapshot, aio, recs, cases, catalog) {
  const { scopes } = snapshot, visibility = aio.visibility ?? {}, cycle = aio.cycle ?? {};
  const parts = searchCycleParts(cycle, true);
  const waiting = '<p class="notice">定点検索の記録を待っています。</p>', stopped = searchStopped(cycle), groups = ['google', 'google-local', 'bing'];
  const table = resultTable(cycle, groups, { title: '検索語ごとの掲載順位', item: '検索語', labels: { google: 'Google（東京）', 'google-local': 'Google（明石）', bing: 'Bing' } });
  const observed = resultBoard(cycle, groups) + (stopped ? '' : resultFacts(cycle)) + table;
  return discoveryPage({
    id: 'search',
    summary: (stopped ? officialBoard(cycle) + resultFacts(cycle) : observed) + searchSummary({ scope: scopes.overall, connected: snapshot.configured.includes('Search Console'), aio, recs, googleRows: cleanGoogleRows(visibility.google_results) }),
    groups: [
      { id: 'search-improvement', title: '評価結果と今後の方針', lead: stopped ? '毎日の確認で何を選び、どう判断したかの記録です。' : '毎回の検索結果をどう評価し、次に何をするかの記録です。', blocks: [improvementCycleSection(cycle)] },
      { id: 'search-visits', title: '検索からの訪問', lead: '検索結果に表示された回数と、そこからサイトへ来た回数です。', blocks: [
        block('search-traffic', '検索結果からどれだけ訪問されたか', searchOverview(scopes.overall, { showTotals: false, catalog })), scopes.queries ? querySearch(scopes.queries, catalog) : null, bingSearchSection(aio.bing_webmaster)] },
      { id: 'search-ranking', title: stopped ? '検索結果での掲載順（過去の自動検索の記録）' : '検索結果での掲載順', lead: stopped ? `${stopped}までの自動検索で、公式サイトが見えた位置の記録です。今後は増えません。` : '決めた検索語で実際に検索し、公式サイトが見えた位置を確かめた結果です。', blocks: [
        stopped && list(cycle.current_results).length ? block('search-last', '最後の自動検索の結果', observed) : null,
        publicSearchObservations(visibility.google_results, 'google'), regionalSection(cycle, parts), block('search-cycle', '通常検索の定点観測', parts ? parts.results : waiting), locationComparisonSection(cycle), publicSearchObservations(visibility.web_search, 'web')] },
      { id: 'search-status', title: '登録・公開状態', lead: '各ページが公開され、Googleに登録されているかを確かめます。', blocks: [searchVisibilitySection(visibility)] },
      { id: 'search-competitors', title: '他社情報と自社の不足点', lead: '自社の代わりに載っていた情報源を調べ、足りない情報を見つけます。', blocks: [topPagesSection(cycle.top_pages, stopped), rankingPagesSection(cycle.ranking_pages, stopped), competitorSection(cycle)] },
      { id: 'search-conditions', title: '観測の状況と条件', lead: stopped ? '終わっていない作業と、止める前の自動検索の条件の記録です。' : 'いつ・どの条件で検索し、どこまで取得できたかの記録です。', blocks: [
        openItemsSection(cycle), block('search-rounds', '通常検索の時刻別の状況と検索語', parts ? parts.conditions : waiting)] },
    ],
    related: relatedPages('search', { aio, cases }),
  });
}

// 毎回同じ質問をする、Web版のAI。
const AI_WEB = ['chatgpt-web', 'gemini-web', 'claude-web', 'grok-web', 'google-ai-mode'];

function aioPage(snapshot, aio, recs, cases) {
  const { scopes } = snapshot, visibility = aio.visibility ?? {}, cycle = aio.cycle ?? {};
  const connected = snapshot.configured.includes('Search Console');
  const parts = searchCycleParts(cycle, false), stopped = searchStopped(cycle);
  const observed = resultBoard(cycle, AI_WEB) + (stopped ? '' : resultFacts(cycle)) + resultTable(cycle, AI_WEB, { title: '質問ごとの公式サイトの掲載', item: '質問', labels: { 'google-ai-mode': 'AIモード' } });
  return discoveryPage({
    id: 'aio',
    summary: (stopped ? officialBoard(cycle) + resultFacts(cycle) : observed) + aioSummary({ scope: connected ? scopes.generativeAi : null, connected, aio, recs }),
    groups: [
      { id: 'aio-presence', title: stopped ? 'AIの答えに出ていたか（過去の自動検索の記録）' : 'AIの答えに出ているか', lead: stopped ? `${stopped}までに決めた質問をAIへ尋ねた記録です。今後は増えません。` : '決めた質問をAIに尋ね、公式サイトの引用と説明の正しさを確かめた結果です。', blocks: [
        stopped && list(cycle.current_results).length ? block('ai-last', '最後の自動検索の結果', observed) : null,
        aioSection(aio), brandServiceSection(cycle.brand_service_review), aioQualitySection(cycle.aio_quality, cycle), independentAioSection(visibility),
        publicSearchObservations(visibility.google_overviews, 'overview'), publicSearchObservations(visibility.google_ai_mode, 'aiMode'), publicSearchObservations(visibility.chatgpt_search, 'chatgpt')] },
      { id: 'aio-reasons', title: '出る・出ない理由と次の改善', lead: '観測から考えられる要因と、改善の取り組みです。', blocks: [searchFindingsSection(visibility.findings)] },
      { id: 'aio-official', title: '公式集計', lead: '検索事業者が集計した、実際の利用者への表示と引用です。', blocks: [
        connected && scopes.generativeAi ? search(scopes.generativeAi, 'Google生成AI面（Search Console）', 'search-ai', 'Search Consoleから取得した生成AI面での表示回数とクリック数です。AIへ質問した記録とは、取得元・単位・対象が異なります。') : null, bingAiSection(aio.bing_webmaster)] },
      { id: 'aio-conditions', title: '観測の状況と条件', lead: stopped ? '止める前に、いつ・どのAIに尋ねたかの記録です。' : 'いつ・どのAIに尋ね、どこまで取得できたかの記録です。', blocks: [
        block('ai-cycle', 'AI媒体の定点観測', parts ? `${parts.conditions}<h4>掲載の結果</h4>${parts.results}${parts.regional ? `<h4>明石・神戸・兵庫県の掲載状況</h4>${parts.regional}` : ''}` : '<p class="notice">定点検索の記録を待っています。</p>')] },
    ],
    related: relatedPages('aio', { aio, cases }),
  });
}

function essenceSection(essence, readings) {
  const slug = value => typeof value === 'string' && /^[a-z0-9-]+$/.test(value);
  const passed = checks => {
    const values = Object.values(object(checks) ? checks : {});
    return values.length ? `評価 ${values.filter(value => value === true).length}/${values.length}項目合格` : '評価 未実施';
  };
  const timeline = readings.length ? `<ol class="timeline">${readings.map(row => `<li><p class="when">${escape(row.weekEnd)}（対象期間終了） ${row.publication ? badge(...decision(row)) : state(row.status, READING)}</p>
    <h4>${slug(row.slug) && row.title && (row.publication?.state ?? 'verified') === 'verified' ? `<a href="/articles/${row.slug}/">${escape(row.title)}</a>` : escape(row.title || row.detail || '記事は未作成です')}</h4>
    ${row.coreMessage ? `<blockquote class="core"><small>この記事で伝えたいこと</small>${escape(row.coreMessage)}</blockquote>` : ''}
    <p class="muted">一次情報 ${number(row.sources)}件・${passed(row.checks)}・Xの主張 ${number(list(row.signals).length)}件</p></li>`).join('')}</ol>`
    : '<p class="muted">読みものの記録はまだありません。</p>';
  const claims = list(essence.x_claims);
  const schedule = essence.schedule || {};
  const scheduleText = schedule.next_article ? `<p>記事の更新目安 ${schedule.article_interval === 3 ? '3日に1回' : '週1回'}・次の編集予定 ${escape(schedule.next_article)}</p><p class="muted">${schedule.theme ? `重点テーマ ${escape(schedule.theme)}・` : ''}効果の評価予定 ${list(schedule.review_dates).map(escape).join('・')}</p>` : '';
  return `<section id="essence"><h2>記事と本質メッセージ</h2><div class="split">
    <div class="essence"><h3>このサイトが伝えること</h3><p>主力サービス <strong>${escape(essence.main_service ?? '—')}</strong></p>
      <h4>運用原則</h4><ul>${list(essence.principles).map(item => `<li>${escape(item)}</li>`).join('')}</ul>
      <h4>Xで語られている論点</h4><p class="muted">次の記事テーマの候補です。根拠には使いません。</p>${claims.length ? `<ul class="chips">${claims.map(item => `<li class="chip">${escape(item)}</li>`).join('')}</ul>` : '<p class="muted">まだ記録がありません。</p>'}</div>
    <div><h3>読みものの更新記録</h3>${scheduleText}${timeline}</div></div></section>`;
}

function effectParagraph(effect, publicDate) {
  if (!effect) return '';
  const overlap = list(effect.overlapping_updates).length;
  if (finite(effect.difference)) return `<p class="effect">${publicDate ? '' : '参考（公開確認待ち）・'}クリック率 ${rate(effect.baseline_rate)} → ${rate(effect.observed_rate)} ${publicDate ? `<strong>${points(effect.difference)}</strong>` : points(effect.difference)}<small>表示 ${number(effect.views)}回・${escape(effect.observation_end ?? '—')}まで。${overlap ? `期間中に後続の更新が${number(overlap)}件重なっているため、この変更だけの効果とは分けられません。` : ''}因果関係は追加検証が必要です。</small></p>`;
  if (effect.status === 'unmeasurable') return `<p class="effect">効果測定 <strong>測定不能</strong><small>${escape(effect.reason ?? '比べられる記録が足りません')}。成功にも、変化なしにも数えません。</small></p>`;
  if (effect.scope === 'aio') return `<p class="effect">${escape(reobserved(effect))} <strong>${escape(citation(effect.observation))}</strong><small>${escape(effect.observation_end ?? '日付不明')}の観測。${isWebSearch(String(effect.observation?.provider ?? '').toLowerCase()) ? '検索結果は時刻や場所でも変わります。' : '第三者AIの回答で、Google検索の生成AI面の観測ではありません。'}${overlap ? `後続の更新が${number(overlap)}件重なっています。` : ''}</small></p>`;
  return '<p class="effect">効果測定 <strong>記録なし</strong><small>測定値が記録されていません。</small></p>';
}

function changedText(entries) {
  return `<dl class="facts">${entries.map(([key, value]) => `<div><dt>${escape(FIELDS[key] ?? key)}</dt><dd>${escape(value)}</dd></div>`).join('')}</dl>`;
}

function practiceUpdatesSection(report) {
  const section = body => `<section id="practice-updates"><h2>検索技術の新しい情報と、HPへの反映</h2>${body}</section>`;
  if (!report?.checked_at) return section('<p class="notice">検索技術の情報源の確認は、次の回の終了後に表示します。</p>');
  const open = list(report.open), closed = list(report.closed), changes = list(report.changes), failed = list(report.failed);
  const reasons = row => Object.entries(row.reasons ?? {}).map(([name, value]) => `${name}：${value}`).join('／') || '記録なし';
  return section(`${conclusion(`採用してこれから反映 ${number(open.length)}件・両AIの判断待ち ${number(report.waiting)}件・情報源 ${number(report.sources)}件のうち ${number(report.read)}件を確認`)}
    <p class="muted">公式の4資料は毎日、ほかは3日に1回読みます。増えた文だけをCodexとClaude Codeが別々に判断し、両方が採用とした点だけを反映します（${escape(observedAt(report.checked_at))}時点）。</p>
    ${open.length ? dataTable(['番号', '新しい情報', '反映すること', '反映する場所', '状態'], open.map(row => [row.id, row.topic, row.change, row.field, row.result]), { caption: 'これから反映する点', text: [0, 1, 2, 3, 4], stacked: true }) : '<p class="notice">いま反映を待っている点はありません。</p>'}
    ${changes.length ? fold(`最近の変化 ${changes.length}件`, `<ul>${changes.map(row => `<li>${escape(row.topic)}：${escape(row.summary)}${row.truncated ? '（先頭だけを確認）' : row.parts > 1 ? `（長い更新を${number(row.parts)}件に分けて全部を確認）` : ''}<p>${externalLink(row.url)}</p></li>`).join('')}</ul>`) : ''}
    ${open.length || closed.length ? fold('両AIの判断と理由', dataTable(['番号', '提案', '状態', '両AIの理由', '対応結果の根拠'], [...open, ...closed].map(row => [row.id, row.change, row.result, reasons(row), row.evidence || '記録なし']), { caption: '両AIの判断と理由', text: [0, 1, 2, 3, 4], stacked: true })) : ''}
    ${failed.length ? fold(`読めなかった情報源 ${failed.length}件`, dataTable(['情報源', '理由', '最後に読めた日時'], failed.map(row => [`${row.topic} ${row.url}`, row.reason, row.last_read_at ? observedAt(row.last_read_at) : '未取得']), { caption: '読めなかった情報源', text: [0, 1, 2], stacked: true })) : ''}`);
}

function searchTechnologySection() {
  const entries = [...technologyReviews].sort((a, b) => b.reviewedOn.localeCompare(a.reviewedOn));
  const rows = entries.map(row => `<details class="more"><summary>${escape(row.reviewedOn)}　${escape(row.topic)}　${escape(row.decision)}</summary><p>${escape(row.implementation)}</p><p class="muted">確認方法 ${escape(row.verification)}</p><p><a href="${escape(row.source)}" target="_blank" rel="noopener noreferrer">原典を開く</a>${Number.isInteger(row.pullRequest) ? ` ・ <a href="https://github.com/daishiman/senpai-lab/pull/${row.pullRequest}">変更PRを確認</a>` : ''}</p></details>`).join('');
  return `<section id="search-technology"><h2>SEO・AI検索の技術情報と適用記録</h2><p class="muted">公式情報・論文・実務研究、採用した技術、判断理由と実施した確認を時系列で確認できます。</p>${rows}</section>`;
}

function operatorActionSection(items) {
  const states = {completed: ['good','対応済み'], partial: ['warning','一部対応'], waiting: ['neutral','観測・確認待ち'], failed: ['critical','失敗'], withdrawn: ['neutral','取り下げ']};
  const cards = list(items).filter(row => object(row) && Object.hasOwn(states, row.status)).map(row => `<article class="improvement"><p class="when">${badge(...states[row.status])} <small>${escape(row.recorded_at)}</small></p><h3>${escape(row.title)}</h3><dl class="facts action-facts">${[['対応内容','detail'],['理由','reason'],['検証結果','verification'],['次の対応','next_step']].filter(([,key]) => typeof row[key] === 'string' && row[key].trim()).map(([label,key]) => `<div><dt>${label}</dt><dd>${escape(row[key])}</dd></div>`).join('')}</dl></article>`);
  return cards.length ? `<section><h2>実施した運用施策</h2><p class="muted">実際の取得・確認・修正・見送りの結果を、元の運用記録に基づいて表示します。</p>${cards.join('')}</section>` : '';
}

function operatorComments(items) {
  const latest = list(items).slice(0, 3);
  if (!latest.length) return '';
  const states = {completed: ['good','対応済み'], partial: ['warning','一部対応'], waiting: ['neutral','観測・確認待ち'], failed: ['critical','失敗'], withdrawn: ['neutral','取り下げ']};
  return `<div class="action-records"><h4>対応記録</h4>${latest.map(row => `<div class="operator-comment"><p class="when">${badge(...(states[row.status] ?? ['neutral','記録あり']))}<small>${escape(observedAt(row.recorded_at))}</small></p><strong>${escape(row.title)}</strong><dl class="facts action-facts">${[['対応内容','detail'],['判断理由','reason'],['検証結果','verification'],['次の対応','next_step']].filter(([, key]) => row[key]).map(([label, key]) => `<div><dt>${label}</dt><dd>${prose(row[key])}</dd></div>`).join('')}</dl></div>`).join('')}</div>`;
}

function improvementSection(items, recommendations = [], reviewControl = () => '') {
  const active = new Map(list(recommendations).filter(object).map(rec => [rec.id, rec.title]));
  const step = (label, kind, detail) => `<li>${badge(kind, label)}${detail ? `<small>${escape(detail)}</small>` : ''}</li>`;
  const cards = items.map(row => {
    const ai = object(row.ai) ? row.ai : {};
    const effect = object(row.effect) ? row.effect : null;
    const review = ai.review_passed === true ? 'good' : ai.review_passed === false ? 'critical' : 'neutral';
    const hit = effect?.observation?.official_hit ?? effect?.observation?.target_cited;
    const cited = typeof hit === 'boolean' ? (hit ? 'good' : 'critical') : 'neutral';
    const measured = effect && finite(effect.difference) ? (effect.difference > 0 ? 'good' : effect.difference < 0 ? 'critical' : 'neutral') : cited;
    const after = object(row.after) ? Object.entries(row.after) : [];
    // 変えた項目の前の文を示す。題名・説明文は、変えていなくても画面に出ていた文を添える。本文だけを変えたときは、その文だけを示す。
    const beforeText = { ...(object(row.before) ? Object.fromEntries(Object.entries(row.before).filter(([key]) => after.some(([name]) => name === key))) : {}), ...(!row.after?.body && object(row.before_display) ? row.before_display : {}) };
    const before = Object.entries(beforeText).filter(([, value]) => value);
    const recId = typeof row.recommendation_id === 'string' && row.recommendation_id ? row.recommendation_id : null;
    // 同じ文言のリンクが並ぶため、読み上げ用に施策名を添える。
    const recLink = !recId ? '' : active.has(recId) && anchor(recId) ? `<a href="/admin/analytics/?view=actions#${anchor(recId)}" class="muted">施策を見る<span class="visually-hidden">：${escape(active.get(recId) ?? recId)}</span></a>`
      : `<span class="muted">施策ID ${escape(recId)}${active.has(recId) ? '' : '（現在の施策一覧にはありません）'}</span>`;
    const target = improvementAnchor(improvementKey(row));
    const publicDate = publicationDate(row);
    const recordedAt = typeof row.recorded_at === 'string' && Number.isFinite(Date.parse(row.recorded_at)) ? row.recorded_at : null;
    return `<article class="improvement"><p class="when"${target ? ` id="${target}"` : ''}><strong>${escape(improvementLabel(row))}</strong> ${badge(...(decision(row) ?? ['neutral', '記録なし']))} <code>${escape(row.path ?? 'ページ未選定')}</code>${recLink ? ` ${recLink}` : ''}</p>
      ${recordedAt ? `<p class="muted">記録日時 ${escape(recordedAt)}</p>` : ''}
      ${row.detail ? `<p class="next-step"><strong>対応内容・判断理由</strong>${escape(row.detail)}</p>` : ''}
      <ol class="steps">${step('AIの提案', ai.decision ? 'good' : 'neutral', ai.reason)}${step('独立評価', review, ai.review_reason)}${step('実装・公開', publication(row) ? decision(row)[0] : 'neutral', publication(row) ? `${publication(row).label}${publicDate ? ` ${publicDate}` : ''}` : '対応未実施')}${step('効果測定', publicDate ? measured : 'neutral', effect ? publicDate ? '' : '参考観測・公開確認待ち' : nextCheck(row))}</ol>
      ${effectParagraph(effect, publicDate)}
      ${after.length ? `<details class="table-view" open><summary>具体的な変更内容（変更後・変更前）</summary>${row.place ? `<p class="muted">変えた箇所 <code>${escape(row.place)}</code>（この1文だけ）</p>` : ''}<h4>変更後</h4>${changedText(after)}<h4>変更前</h4>${before.length ? changedText(before) : '<p class="muted">記録なし</p>'}</details>` : ''}${reviewControl('improvements', improvementKey(row), target)}</article>`;
  }).join('');
  return `<section id="improvements"><h2>自動改善の判断と実行記録</h2><p class="muted">施策を実施したか、保留・見送りになった理由、検査結果、公開確認とその後の効果を記録します。効果の比較は公開後の同条件の観測で行います。</p>${cards || '<p class="muted">改善の記録はまだありません。</p>'}</section>`;
}

function systemSection(system, snapshot) {
  const collection = object(system.collection) ? system.collection : {};
  const release = object(system.release) ? system.release : {};
  const collected = collection.exit_code === 0 ? badge('good', '正常') : finite(collection.exit_code) ? badge('critical', '失敗') : badge('neutral', '記録なし');
  // この表示が届いたこと自体が同期の成功。収集時の同期失敗は、やり直しで解消している。
  const collectionDetail = collection.admin_sync === '失敗' ? '' : collection.detail ?? '';
  const ai = system.ai_enabled && system.auto_reload_off_confirmed ? badge('good', '有効（定額枠の確認後に実行）') : badge('neutral', '停止中（費用条件の確認待ち）');
  const labels = { ga4: 'GA4', overall: '検索全体', generativeAi: '生成AI面', queries: '検索語' };
  const days = Object.entries(object(system.days) ? system.days : {}).map(([key, value]) => `<li><span>${escape(labels[key] ?? key)}</span>${meter(value, 7, `${labels[key] ?? key} ${value}/7日`)}<span class="num">${number(value)}/7日</span></li>`).join('');
  const latest = (snapshot.history ?? snapshot.insights?.history)?.monitoring?.latest;
  const publicChecks = list(latest?.checks).filter(row => ['独自ドメイン', 'GitHub Actions'].includes(row?.label));
  const checksReady = latest?.checked_at && publicChecks.length === 2 && new Set(publicChecks.map(row => row.label)).size === 2;
  const publication = latest?.checked_at && publicChecks.some(row => row.status === 'fail') ? badge('critical', '最終点検で失敗') :
    checksReady && publicChecks.every(row => row.status === 'ok') ? badge('good', '最終点検で正常') :
    badge('neutral', '確認待ち');
  const publicationDetail = latest?.checked_at ? [latest.checked_at, ...publicChecks.map(row => `${row.label} ${row.detail ?? row.status}`)].join('・') : '公開監視の記録なし';
  const rows = [
    ['日次収集', collected, collection.date ? [collection.date, collectionDetail].filter(Boolean).join('・') : ''],
    ['管理画面への同期', badge('good', '成功'), snapshot.updated_at ?? ''],
    ['本番サイトの公開状況', publication, publicationDetail],
    ['自動更新の公開履歴', state(release.status, RELEASE), [release.date, release.detail].filter(Boolean).join('・')],
    ['AIの自動実行', ai, '週次記事・改善提案・施策の見立てに使います'],
    ['接続済み', badge(snapshot.configured.length ? 'good' : 'warning', snapshot.configured.length ? snapshot.configured.join('・') : '未接続'), ''],
  ];
  return `<section id="system"><h2>稼働状況</h2><dl class="status-list">${rows.map(([label, value, detail]) => `<div><dt>${label}</dt><dd>${value}${detail ? `<small>${escape(detail)}</small>` : ''}</dd></div>`).join('')}</dl>
    ${days ? `<h3>直近7日の取得日数</h3><ul class="coverage">${days}</ul>` : ''}</section>`;
}

// 訪問・クリックの数字に付ける注記。今日の要点では、検索とAIの結果より後の「直近7日の成果」に置く。
function comparisonNotice(snapshot) {
  const gaStart = snapshot?.scopes?.ga4?.comparison_start;
  const searchStart = snapshot?.scopes?.overall?.comparison_start;
  const searchNote = date(searchStart) ? `<details class="admin-comparison"><summary>検索の表示・クリックの比較基準日 ${escape(searchStart)}</summary><p>それより前の表示回数には、自分の自動検索による表示が混ざっています。日別の推移には残し、7日間の合計と改善の判断からは外しています。</p></details>` : '';
  return searchNote + (date(gaStart) ? `<details class="admin-comparison"><summary>GA4の訪問・クリックの比較基準日 ${escape(gaStart)}（今期${list(snapshot.scopes.ga4.collection?.excluded_days).length}日・前期${list(snapshot.scopes.ga4.previous_collection?.excluded_days).length}日を除外）</summary><p>それ以前の本人検証を含む集計は成果に含めていません。検索クリックはSearch Consoleの集計で、検索者単位の除外はできません。</p></details>` : '');
}

function dashboardHeader(snapshot, view, message) {
  const currentPage = ADMIN_PAGES.find(page => page.id === view) ?? ADMIN_PAGES[0];
  const update = snapshot?.updated_at ? new Date(snapshot.updated_at) : null;
  const contactView = ['contacts', 'people'].includes(view);
  const updatedLabel = contactView ? '' : update && !Number.isNaN(update.valueOf()) ? update.toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' }) : '同期待ち';
  const stale = !update || Number.isNaN(update.valueOf()) || Date.now() - update.valueOf() > 48 * 3600 * 1000 || snapshot?.collection_failed;
  const dataMode = snapshot?.demo ? '<p class="preview-mode" role="status">表示確認用のサンプルデータ</p>' : snapshot?.local ? '<p class="local-mode" role="status">このMacに保存済みの実績と監視記録</p>' : '';
  const statusHtml = (['trend', 'traffic', 'reach', 'destinations', 'audience', 'journey', 'actions'].includes(view) ? comparisonNotice(snapshot) : '') + (!contactView && (message || stale) ? `<p role="status" class="notice">${escape(message || '最新の分析データは同期待ちです。')} <a href="/admin/analytics/?view=system">稼働状況を確認</a></p>` : '');
  return { view, heading: currentPage.title ?? currentPage.label, description: currentPage.description, updatedLabel, modeHtml: dataMode, statusHtml };
}

function compactContactSummary(contacts) {
  if (!contacts?.connected || contacts.error) return `<section><div class="panel-top"><h2>問い合わせ</h2><a href="/admin/analytics/?view=contacts">接続状況を見る →</a></div><p class="notice">${escape(contacts?.message ?? '問い合わせの集計待ち')}</p></section>`;
  const tiles = [['新規の連絡', contacts.byStatus?.new ?? 0, '件'], ['対応中', contacts.byStatus?.in_progress ?? 0, '件'], ['登録済み連絡者', contacts.totalPeople ?? 0, '人']];
  return `<section class="overview-contacts"><div class="panel-top"><h2>受信した連絡</h2><a href="/admin/analytics/?view=contacts">受信一覧へ →</a></div><dl class="overview-contact-counts">${tiles.map(([label,value,unit])=>`<div><dt>${escape(label)}</dt><dd>${number(value)}<small>${unit}</small></dd></div>`).join('')}</dl><p class="muted">台帳登録済み・現在の対応状況（全期間）</p></section>`;
}

function summaryPage(snapshot, trend, recs, notes, contacts, cases, publicRows, catalog) {
  const gaScope = snapshot.configured.includes('GA4') ? snapshot.scopes.ga4 : null;
  const searchScope = snapshot.configured.includes('Search Console') ? snapshot.scopes.overall : null;
  const recent = key => series(trend, key).slice(-28);
  const tiles = [
    statTile({label:'有効相談（登録済み）',value:cases?.ready?cases.current?.valid:null,previous:cases?.ready?cases.previous?.valid:null,comparable:cases?.ready===true,note:cases?.ready? '':'台帳未接続'}),
    statTile({label:'Googleフォームへのクリック',...formClickMetric(gaScope)}),
    tile('訪問セッション', gaScope, rows => rows.sessions, recent('sessions')),
    tile('検索表示', searchScope, rows => total(rows, 0), recent('impressions')),
    tile('検索クリック', searchScope, rows => total(rows, 1), recent('clicks')),
  ];
  const waiting = list(snapshot.insights?.owner_interviews).filter(row => row.status === 'pending').length;
  const cycle = snapshot.insights?.aio?.cycle ?? {};
  // 本人ヒアリングは台帳にも載るため、検索・AIの操作だけを別に数える。
  const operations = list(cycle.open_items?.open).filter(row => row.owner === 'owner' && !String(row.key).startsWith('interview:')).length;
  const manual = list(cycle.open_items?.open).filter(row => row.owner === 'manual').length;
  const owner = [waiting ? `<a href="/admin/analytics/?view=actions#owner-interviews">本人ヒアリング ${number(waiting)}件が確認待ちです →</a>` : '',
    operations ? `<a href="/admin/analytics/?view=search#open-items">検索・改善を進めるための操作 ${number(operations)}件 →</a>` : '',
    manual ? `<a href="/admin/analytics/?view=search#open-items">手動で確認できる改善候補 ${number(manual)}件 →</a>` : ''].filter(Boolean).join('<br>') || (cycle.open_items ? '必要な操作はありません' : '');
  const stopped = searchStopped(cycle);
  const results = stopped ? `<section id="latest-results" class="page-summary"><div class="panel-top"><h2>改善の候補と、次にすること</h2><a href="/admin/analytics/?view=search#search-improvement">判断の記録を見る →</a></div>${officialBoard(cycle)}${resultFacts(cycle, owner)}</section>`
    : `<section id="latest-results" class="page-summary"><div class="panel-top"><h2>検索とAIの最新の結果</h2><a href="/admin/analytics/?view=search">検索語ごとに見る →</a><a href="/admin/analytics/?view=aio">AIごとに見る →</a></div>${resultBoard(cycle, ['google', 'google-local', 'bing', 'ai'])}${resultFacts(cycle, owner)}</section>`;
  const priority = `<section class="overview-priority"><div class="panel-top"><h2>優先して取り組むこと</h2><a href="/admin/analytics/?view=actions">施策をすべて見る →</a></div>${hero(recs, notes)}</section>`;
  const focus = `<section class="overview-focus"><div class="panel-top"><h2>直近7日の成果</h2><a href="/admin/analytics/?view=trend">過去の推移を見る →</a></div><p class="muted overview-period">前の7日と比較・小さな線は28日の推移${gaScope ? `・訪問 ${shortDate(gaScope.end)}まで（GA4）` : ''}${searchScope ? `・検索 ${shortDate(searchScope.end)}まで（Search Console）` : ''}</p><div class="tiles">${tiles.join('')}</div>${comparisonNotice(snapshot)}</section>`;
  return `${stopped ? focus + results : results + focus}${compactContactSummary(contacts)}${priority}${visitorSummary(snapshot.insights?.audience, catalog)}${publishedPagesSummary(publicRows, gaScope)}`;
}

function contactAction(contacts, cases) {
  if (!contacts?.connected || contacts.error) return '';
  const count = contacts.byStatus?.new ?? 0;
  const inProgress = contacts.byStatus?.in_progress ?? 0;
  const pending = list(cases?.pendingCases);
  if (!(count > 0 || inProgress > 0 || pending.length)) return '';
  const links = [
    ['new', '新規の受信内容を確認する', count],
    ['in_progress', '対応中の受信内容を確認する', inProgress],
  ].filter(([, , value]) => value > 0).map(([status, label]) => `<li><a href="/admin/analytics/?view=contacts&amp;status=${status}">${label} →</a></li>`).join('');
  const pendingList = pending.map(item => `<li><a href="/admin/analytics/?view=contacts&amp;id=${escape(encodeURIComponent(item.contactId))}#case-panel">${escape(item.label)}</a></li>`).join('');
  return `<section class="contact-action"><h2>受信した連絡への対応</h2><p>記録された新規連絡 ${number(count)}件・対応中 ${number(inProgress)}件${pending.length ? `・判定保留案件 ${number(pending.length)}件` : ''}</p><p class="muted">問い合わせDBの現在の対応状況（全期間）です。</p>${links ? `<ul>${links}</ul>` : ''}${pendingList ? `<details class="more"><summary>判定保留案件を確認する（${number(pending.length)}件）</summary><ul>${pendingList}</ul></details>` : ''}</section>`;
}

function monitorHistory(history, review = '', operations = []) {
  const monitoring = history?.monitoring;
  const days = list(monitoring?.days);
  if (!monitoring || !days.length) return '<section><h2>監視の履歴</h2><p>点検記録の初回同期を待っています。</p></section>';
  const end = days.at(-1).date;
  const first = days[0].date;
  const length = Math.min(28, Math.round((Date.parse(end)-Date.parse(first))/86400000)+1);
  const byDay = new Map(days.map(row=>[row.date,row]));
  const recent = Array.from({length},(_,index)=>{
    const date = new Date(Date.parse(end)-(length-1-index)*86400000).toISOString().slice(0,10);
    return byDay.get(date)??{date,failed_runs:null};
  });
  const latest = monitoring.latest;
  const states = {ok:'正常',fail:'失敗',warning:'注意',pending:'設定・確認待ち',running:'実行中'};
  return `<section><h2>監視の履歴</h2><p class="muted">記録された各日の点検回数と、失敗が含まれた点検回数です。</p>${lineChart({title:'1日に失敗が含まれた点検回数',days:recent.map(row=>row.date),values:recent.map(row=>finite(row.failed_runs)?row.failed_runs:null),note:'直近28日・未点検日は空欄',showReference:false})}${latest ? `<h3 id="latest-monitor">直近の点検 ${escape(latest.checked_at?.slice(0,16).replace('T',' '))}</h3>${dataTable(['点検対象','状態','結果'],list(latest.checks).map(item=>[item.label,states[item.status]??item.status,item.detail]), {text:[1,2],caption:'直近の点検の結果'})}${operatorComments(operations)}${review}` : ''}<details class="more history-records"><summary>過去の監視記録（${days.length}日）</summary>${dataTable(['日付','点検回数','失敗あり','注意あり','確認待ち'],days.slice().reverse().map(row=>[row.date,number(row.runs),number(row.failed_runs),number(row.warning_runs),number(row.pending_runs)]),{caption:'過去の監視記録（日別）'})}</details></section>`;
}

function historyDatabaseSection(history) {
  const database = history?.database;
  if (!database) return '<section><h2>履歴データベース</h2><p class="notice">履歴DBの同期状況を取得していません。</p></section>';
  const rows = [['日次集計', database.daily_rows], ['分析記録', database.analysis_rows], ['運用・監視記録', database.monitor_rows]];
  return `<section><h2>蓄積された履歴</h2><div class="tiles">${rows.map(([label, value]) => statTile({ label, value, note: '保存済みレコード' })).join('')}</div><dl class="status-list"><div><dt>履歴DB</dt><dd>${escape(database.status ?? '未確認')}</dd></div><div><dt>クラウドDB同期</dt><dd>${escape(database.d1_status ?? '未接続')}</dd></div></dl><p><a href="/admin/analytics/?view=trend">過去の集計推移を見る →</a></p></section>`;
}

// 認証済み管理者が利用する用途別の画面。旧スナップショットも利用できる。
export function validAnalyticsSnapshot(snapshot) {
  return object(snapshot) && [1, 2, 3].includes(snapshot.version) && snapshot.origin === 'https://senpai-lab.com' && object(snapshot.scopes) && Array.isArray(snapshot.configured);
}

export function adminDashboard(input, params = new URLSearchParams(), contacts = null, message = '', cases = null, operations = null, emailLogin = false, journey = null, reviews = null, additional = {}) {
  const snapshot = input ?? { version: 1, origin: 'https://senpai-lab.com', configured: [], scopes: {} };
  if (!validAnalyticsSnapshot(snapshot)) throw new Error('集計形式が不正');
  const requested = params.get('view');
  const view = ADMIN_PAGES.some(page => page.id === requested) ? requested : 'overview';
  const insights = object(snapshot.insights) ? snapshot.insights : {};
  const trend = object(snapshot.trend) ? snapshot.trend : {};
  const recs = list(insights.recommendations).filter(object);
  const ai = object(insights.ai) ? insights.ai : {};
  const notes = ai.status === 'generated' && object(ai.actions) ? ai.actions : {};
  const scopes = snapshot.scopes;
  const catalog = publishedPageCatalog(journey);
  const gaScope = snapshot.configured.includes('GA4') ? scopes.ga4 : null;
  const publicRows = publishedPageRows(catalog, gaScope);
  const inline = new Set();
  const review = (kind, key, target = '', returnId = '') => {
    const item = findReview(reviews, kind, key);
    if (!item) return '';
    inline.add(reviewKey(kind, key));
    return renderReviewControl(item, view, target, returnId);
  };
  const records = recordsByRecommendation(list(insights.improvements).filter(object));
  const operatorRecords = recordsByRecommendation(list(insights.operator_actions).filter(object));
  let body;
  switch (view) {
    case 'trend': body = trendPage(trend, params); break;
    case 'traffic':
      body = `<nav class="admin-quicklinks" aria-label="閲覧分析の内容"><a href="#traffic-overview">直近7日の増減</a>${additional.hourlyTraffic ? '<a href="#hourly-traffic">ページ閲覧速報（暫定）</a>' : ''}${gaScope || publicRows.length ? '<a href="#traffic-details">ページ・流入の詳しい記録</a>' : ''}</nav>` + trafficOverview(gaScope, catalog) + (additional.hourlyTraffic ? renderHourlyTraffic(additional.hourlyTraffic, catalog) : '') + (gaScope || publicRows.length ? `<section id="traffic-details" class="traffic-details"><h2>ページ・流入の詳しい記録</h2>
        <details class="more analytics-disclosure" open><summary>ページ別の変化と関連情報を見る</summary>${traffic(gaScope ? snapshot.traffic ?? [] : [], publicRows, catalog)}</details>
        ${gaScope ? `<details class="more analytics-disclosure"><summary>Google Analyticsの集計表を見る</summary>${ga(gaScope)}</details>` : ''}</section>` : '');
      break;
    case 'reach': body = renderReachSummary(cases, snapshot); break;
    case 'destinations': body = destinationsPage(scopes.ga4, catalog); break;
    case 'search': body = searchPage(snapshot, object(insights.aio) ? insights.aio : {}, recs, cases, catalog); break;
    case 'aio': body = aioPage(snapshot, object(insights.aio) ? insights.aio : {}, recs, cases); break;
    case 'audience': body = visitorDetails(insights.audience, catalog, params) + snsReaction(gaScope) + audienceBreakdown(gaScope) + trendPage(trend, params, 'audience', review) + audienceActions(recs, notes, records, review, operatorRecords); break;
    case 'contacts': body = renderContactPage(contacts, review, cases) + (contacts?.view==='contacts' && contacts.connected && !contacts.error ? renderCaseSummary(cases, { compact: true }) : '') + (contacts?.view==='contact_detail'?renderCasePanel(cases):''); break;
    case 'people': body = renderPeoplePage(contacts, review); break;
    case 'actions': {
      const interviews = interviewSection(insights.owner_interviews, review);
      const waitingForOwner = list(insights.owner_interviews).some(row => row.status === 'pending');
      body = contactAction(contacts, cases) + actions(recs, ai, notes, records, review, operatorRecords, insights.aio?.cycle ?? {});
      body = waitingForOwner ? interviews + body : body + interviews;
      break;
    }
    case 'essence': body = essenceSection(object(insights.essence) ? insights.essence : {}, list(insights.readings).filter(object)); break;
    case 'journey': body = renderContentJourney(journey, scopes.ga4); break;
    case 'improvements': body = operatorActionSection(insights.operator_actions) + (additional.improvementRecords ? renderImprovementRecords(additional.improvementRecords) : '') + improvementSection(list(insights.improvements).filter(object), recs, review) + practiceUpdatesSection(insights.aio?.cycle?.search_practices) + searchTechnologySection(); break;
    case 'system': body = renderOperationAlert(operations) + systemSection(object(insights.system) ? insights.system : {}, snapshot) + historyDatabaseSection(snapshot.history ?? insights.history) + renderOperationHistory(operations, { showAlert: false }) + monitorHistory(snapshot.history ?? insights.history, (snapshot.history ?? insights.history)?.monitoring?.latest ? review('system', 'monitor-failure', 'latest-monitor') : '', operatorRecords.get('monitor-failure') ?? []); break;
    default: body = summaryPage(snapshot, trend, recs, notes, contacts, cases, publicRows, catalog);
  }
  if (additional.hourlyTraffic && view === 'overview') {
    body += renderHourlyTraffic(additional.hourlyTraffic, catalog, { compact: true });
  }
  const otherReviews = renderReviews(reviews, view, params, inline, item => {
    const prior = records.get(item.key) ?? [];
    return operatorComments(operatorRecords.get(item.key) ?? []) + (prior.length ? recordTrail(prior) : '');
  });
  const reviewLink = otherReviews.includes('id="other-reviews"') && !['contacts', 'people'].includes(view) ? '<nav class="admin-quicklinks" aria-label="確認待ちへの移動"><a href="#other-reviews">その他の確認待ちを見る ↓</a></nav>' : '';
  return renderAdminShell({ ...dashboardHeader(input, view, message), body: reviewLink + body + otherReviews, emailLogin, reviews });
}

export function document(title, body, workspace = false) {
  return `<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex,nofollow"><link rel="icon" href="/favicon.ico"><link rel="icon" type="image/svg+xml" href="/images/senpai-lab-mark.svg?v=20261220"><title>${escape(title)} | ${escape(site.brand)}</title><style>
:root{color-scheme:light;--page:${theme.page};--surface:${theme.surface};--alt:${theme.surfaceAlt};--ink:${theme.text};--muted:${theme.muted};--accent:${theme.accent};--accent-hover:${theme.accentHover};--on-accent:${theme.accentText};--border:${theme.border};--warning:${theme.warning};--danger:${theme.danger}}*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:64px}body{margin:0;font-family:system-ui,-apple-system,"Hiragino Sans",Meiryo,sans-serif;background:var(--page);color:var(--ink);line-height:1.6}header{background:var(--surface);border-bottom:1px solid var(--border)}header nav{max-width:1120px;margin:auto;padding:14px clamp(16px,4vw,32px);display:flex;align-items:center;justify-content:space-between;gap:16px}a{color:var(--accent);text-underline-offset:.2em}a:focus-visible{outline:3px solid var(--accent);outline-offset:3px}main{max-width:1120px;margin:auto;padding:clamp(16px,4vw,32px)}h1,h2,h3,h4{line-height:1.35;margin:0 0 12px;word-break:auto-phrase}h1{font-size:clamp(28px,5vw,38px)}h2{font-size:23px}h3{font-size:17px}h4{font-size:15px;margin-top:16px}main>section{background:var(--surface);padding:clamp(14px,3vw,28px);border:1px solid var(--border);border-radius:16px;margin:24px 0}section section{margin:24px 0}.muted,small{color:var(--muted)}.notice{background:var(--alt);border-left:4px solid var(--accent);padding:12px}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(210px,100%),1fr));gap:12px;margin:16px 0}.metric{border:1px solid var(--border);border-radius:12px;padding:16px;display:grid;gap:3px}.metric strong{font-size:32px;line-height:1.2;font-variant-numeric:tabular-nums}.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;min-width:300px}th,td{text-align:left;border-bottom:1px solid var(--border);padding:10px;overflow-wrap:anywhere}thead th{background:var(--alt)}tbody th{font-weight:normal}.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}footer{padding:12px 0;font-size:14px}
.hero{margin-top:16px;padding:18px;border-radius:14px;border:2px solid var(--accent);background:var(--surface)}.hero-label{margin:0 0 8px;font-size:13px;font-weight:700;color:var(--accent);letter-spacing:.04em}.hero-body{display:grid;grid-template-columns:auto 1fr;gap:16px;align-items:start}.hero h3{font-size:20px}.hero p{margin:6px 0}
.priority{display:grid;justify-items:center;min-width:64px;padding:8px;border-radius:12px;background:var(--alt)}.priority strong{font-size:30px;line-height:1;font-variant-numeric:tabular-nums}.priority small{font-size:11px}
.next-step{display:grid;gap:2px;padding:10px 12px;border-radius:10px;background:var(--alt)}.open-actions{list-style:none;margin:0;padding:0}.open-actions li{border-top:1px solid var(--border);padding-block:14px;overflow-wrap:anywhere}.open-actions p{margin:6px 0 0}.open-actions .next-step{margin-top:10px}
.next-step strong{font-size:13px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 8px;padding:0;list-style:none}.chip{display:inline-block;padding:2px 10px;border:1px solid var(--border);border-radius:999px;font-size:13px;background:var(--surface)}
.journey-pages{display:grid;gap:8px}.journey-page{border:1px solid var(--border);border-radius:8px;padding:8px 12px}.journey-page summary{cursor:pointer;line-height:1.6;padding-block:6px}.journey-edges{list-style:none;padding:0;margin:8px 0}.journey-edges li{border-top:1px solid var(--border);padding:9px 0;overflow-wrap:anywhere}.journey-edges small{display:block}.journey-edges .muted{font-size:13px}.actions{display:grid;grid-template-columns:minmax(0,1fr);gap:16px;margin-top:16px}.action{min-width:0;padding:clamp(14px,2vw,24px);border:1px solid var(--border);border-radius:12px;background:var(--surface);display:grid;gap:12px;align-content:start}.action-head{display:grid;grid-template-columns:auto minmax(0,1fr);gap:12px;align-items:start}.action-head h3{font-size:clamp(17px,2vw,21px);margin:0 0 8px}.action-head .priority{padding:7px;min-width:46px;border-radius:8px}.action-head .priority strong{font-size:24px}.action-head .priority small{font-size:10px}.action-head .chips{margin:0}.action-facts{gap:8px}.facts.action-facts>div{display:grid;grid-template-columns:minmax(0,7em) minmax(0,1fr);gap:12px;align-items:baseline}.action-facts dt{font-size:13px}.fact-points{margin:0;padding-inline-start:1.25em}.fact-points li+li{margin-top:4px}.action-details{border-top:1px solid var(--border);padding-top:8px}.action-details>summary{cursor:pointer;color:var(--accent);font-weight:650;min-height:36px;line-height:1.6;padding-block:5px}.action-details[open]>summary{margin-bottom:8px}.action-details .action-records{margin-top:12px}@media(max-width:620px){.facts.action-facts>div{grid-template-columns:1fr;gap:2px}.action-head{gap:8px}}
.facts{margin:0;display:grid;gap:8px}.facts div{display:grid;gap:2px}.facts dt{font-size:12px;font-weight:700;color:var(--muted)}.facts dd{margin:0;overflow-wrap:anywhere}
.ai-note{margin-top:4px;padding:12px 14px;border:1.5px dashed var(--accent);border-radius:12px;background:color-mix(in srgb,var(--accent) 5%,var(--surface))}.ai-label{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:0 0 8px;font-size:13px;font-weight:700}.ai-label small{font-weight:normal}.ai-mark{display:inline-grid;place-items:center;padding:0 6px;height:20px;border-radius:6px;background:var(--accent);color:var(--on-accent);font-size:11px;letter-spacing:.05em}.ai-summary{margin:12px 0}.ai-pending{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.more{margin-top:14px}.more>summary{cursor:pointer;color:var(--accent);font-weight:700}
.split{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(380px,100%),1fr));gap:24px}.split>div{min-width:0}main>section>h3,.split h3{margin-top:20px}
.aio-summary{display:grid;grid-template-columns:auto 1fr;gap:16px;align-items:center;padding:12px 0}.aio-summary strong{font-size:36px;line-height:1}.aio-summary strong small{font-size:15px}.aio-summary div{display:grid;gap:6px}
.aio{list-style:none;margin:0;padding:0;display:grid;gap:10px}.aio li{display:grid;justify-items:start;grid-template-columns:7.5em 1fr;gap:12px;align-items:start;padding:10px 0;border-bottom:1px solid var(--border)}.aio p{margin:0}
.timeline{list-style:none;margin:0;padding:0 0 0 16px;border-left:2px solid var(--border);display:grid;gap:16px}.timeline li{position:relative}.timeline li::before{content:"";position:absolute;left:-23px;top:8px;width:12px;height:12px;border-radius:50%;background:var(--surface);border:2px solid var(--accent)}.when{margin:0 0 4px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.core{margin:8px 0;padding:10px 14px;border-left:4px solid var(--accent);background:var(--alt);border-radius:0 10px 10px 0;font-weight:700}.core small{display:block;font-weight:normal;font-size:12px}
.essence ul:not(.chips){padding-left:1.2em;margin:0}
.improvement{padding:14px 0;border-bottom:1px solid var(--border)}.improvement code{font-size:13px;overflow-wrap:anywhere}.steps{list-style:none;margin:8px 0;padding:0;display:grid;gap:6px}.steps li{display:grid;grid-template-columns:minmax(0,8.5em) minmax(0,1fr);gap:8px;justify-items:start;align-items:start;padding:8px 0;border-bottom:1px solid var(--border)}.steps small{font-size:12px;overflow-wrap:anywhere}
.effect{display:flex;flex-wrap:wrap;gap:8px;align-items:baseline;font-variant-numeric:tabular-nums}.effect strong{font-size:20px}.effect small{flex-basis:100%}
.source-facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(220px,100%),1fr));gap:8px;margin:12px 0}.source-facts div{padding:8px 12px;border:1px solid var(--border);border-radius:10px;background:var(--alt)}.source-facts dt{font-size:12px;font-weight:700;color:var(--muted)}.source-facts dd{margin:0;font-size:14px;overflow-wrap:anywhere}
.action-records{border-top:1px solid var(--border);padding-top:10px}.action-records h4{margin:0 0 6px;font-size:14px}.action-records ol{list-style:none;margin:0;padding:0;display:grid;gap:8px}.action-records li{padding:8px 10px;border:1px solid var(--border);border-radius:10px}.action-records p{margin:0}.record-facts{gap:4px;margin-top:6px}.record-facts div{grid-template-columns:4.5em minmax(0,1fr);gap:8px}.record-facts dd{font-size:14px;word-break:auto-phrase}
.improvement .table-view h4{margin:12px 0 4px;font-size:14px;color:var(--muted)}
.action:target,.improvement:has(>.when:target){outline:3px solid var(--accent);outline-offset:4px;border-radius:12px}
.status-list{margin:0;display:grid;gap:0}.status-list div{display:grid;grid-template-columns:10em 1fr;gap:12px;padding:10px 0;border-bottom:1px solid var(--border)}.status-list dt{font-weight:700}.status-list dd{margin:0;display:flex;flex-wrap:wrap;gap:8px;align-items:center}.status-list small{flex-basis:100%}
.coverage{list-style:none;margin:0;padding:0;display:grid;gap:8px}.coverage li{display:grid;grid-template-columns:8em 1fr 4em;gap:10px;align-items:center}
@media (max-width:520px){.hero-body{grid-template-columns:1fr}.aio li{grid-template-columns:1fr}.status-list div{grid-template-columns:1fr}}
${chartStyles}
${workspace ? tableSortStyles : ''}
${workspace ? `${adminLayoutStyles}\n${reviewStyles}\n${historyStyles}\n${analyticsPageStyles}\n${visitorStyles}\n${contactStyles}\n${caseStyles}\n${discoveryStyles}\n${resultStyles}\n${adminReadingStyles}` : ''}
</style></head><body>${workspace ? body : `<header><nav><strong>${escape(site.brand)} 管理者画面</strong><a href="/">HPへ戻る</a></nav></header><main>${body}</main>`}${workspace ? `<script>${tableSortScript}</script>` : ''}</body></html>`;
}
