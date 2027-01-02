import { renderEstimates, estimateStyles } from '../../site/scripts/estimate-history.mjs';
import { addDays } from './case-store.mjs';
import { actionEvidence } from './action-evidence.mjs';
import { aiCheck, bingPages, bingStatus } from './bing-status.mjs';
import { externalProfiles } from './external-profiles.mjs';
import { renderHourlyTraffic } from './hourly-traffic.mjs';
import { queryImpressions, renderPageChanges } from './page-changes.mjs';
import { renderImprovementRecords } from './improvement-records.mjs';
import { findReview, renderReviewControl, renderReviews, reviewBadge, reviewKey, reviewStyles } from './review-panel.mjs';
import { renderContentJourney } from './content-journey.mjs';
import theme from '../../site/src/data/theme.json' with { type: 'json' };
import site from '../../site/src/data/site.json' with { type: 'json' };
import interest from '../../site/src/data/interest.json' with { type: 'json' };
import technologyReviews from '../../knowledge/aio/search-technology-reviews.json' with { type: 'json' };
import { averageRate, badge, block, change, changeCell, chartStyles, conclusion, dataTable, escape, externalLink, finite, fold, lineChart, meter, number, rate, rateCell, shortDate, statTile } from './charts.mjs';
import { ADMIN_PAGES, brandLogo, brandMark, renderAdminShell, adminLayoutStyles, adminReadingStyles } from './layout.mjs';
import { readingStyles, signedOutStyles } from './reading-style.mjs';
import { trendPage, historyStyles } from './history-panel.mjs';
import { complete, searchTotal, trafficOverview, searchOverview, destinationsPage, audienceBreakdown, analyticsPageStyles, pageName, pageKey, publishedPageCatalog, pendingViews, publishedPageRows, publishedPagesSummary, formClickMetric, pageLabel } from './analytics-pages.mjs';
import { renderCaseSummary, renderCasePanel, caseStyles, renderReachSummary } from './case-pages.mjs';
import { aioSummary, brandReview, discoveryPage, discoveryStyles, lateBrandReviews, observedAt, providerName, relatedPages, searchSummary, verificationBlock } from './discovery-summary.mjs';
import { decision, officialBoard, publication, aiReference, resultFacts, resultStyles, searchReference, termKey, regionalGroups, reviewTime, STOPPED, unit } from './result-board.mjs';
import { renderContactPage, renderPeoplePage, contactStyles } from './contact-pages.mjs';
import { renderOperationAlert, renderOperationHistory } from './operation-history.mjs';
import { visitorSummary, visitorDetails, snsReaction, visitorStyles } from './visitor-panel.mjs';
import { groundingAreas, regionComparison, regionalAnswers, regionalStyles, regionalReview } from './regional-discovery.mjs';
import { areaPanel, areaStyles } from './area-panel.mjs';
import { rankProgress } from './rank-progress.mjs';
import { rankDropAction } from './rank-drops.mjs';
import { searchObservations } from './rank-observations.mjs';
import { hyogoMarket } from './hyogo-market.mjs';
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
// 同期の時刻は、画面の上部でも稼働状況でも同じ日本時間の書き方にする。
const syncedAt = value => {
  const time = value ? new Date(value) : null;
  return time && !Number.isNaN(time.valueOf()) ? time.toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' }) : null;
};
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
  // 取得日数がそろわない期間どうしは比べない。欠けた日の分を、減ったように見せないため。
  const comparable = !scope.missing.length && !scope.previous_missing.length && finite(current) && finite(previous);
  const moved = comparable ? changeCell(current, current - previous).html : '';
  return `<div class="metric"><span>${escape(label)}</span><strong>${currentText}</strong><small>前の7日 ${previousText}${moved ? ` ${moved}` : ''}</small></div>`;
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
  const usual = rows => averageRate(Object.values(rows ?? {}).map(item => [item.actions, item.views]));
  const usualClick = usual(recent.link_rates), usualReading = usual(recent.section_rates);
  const groups = [
    ['閲覧されたページ', ['ページ', '閲覧回数', '平均アクティブ時間（秒）'], sorted(recent.pages, item => item.views).map(([path, item]) => [path, number(item.views), number(item.seconds_per_view)])],
    ['流入元', ['経路', 'セッション'], sorted(recent.sources, item => item).map(([key, count]) => [key, number(count)])],
    ['入口ページ', ['ページ', 'セッション'], sorted(recent.entries, item => item).map(([key, count]) => [key, number(count)])],
    ['入口ページ別の流入元', ['ページ・経路', 'セッション'], attributionRows(recent.landing_sources)],
    ['閲覧ページ別の流入元', ['ページ・経路', '閲覧回数'], attributionRows(recent.page_sources)],
    ['リンクへの反応', ['リンク', '表示', 'クリック', 'クリック率'], sorted(recent.link_rates, item => item.views).map(([key, item]) => [interestLabel(key, 'interest_view_', interest.links), number(item.views), number(item.actions), rateCell(item.actions, item.views, usualClick)])],
    ['本文の閲覧', ['セクション', '表示', '20秒以上閲覧', '割合'], sorted(recent.section_rates, item => item.views).map(([key, item]) => [interestLabel(key, 'interest_section_view_', interest.sections), number(item.views), number(item.actions), rateCell(item.actions, item.views, usualReading)])],
  ];
  return `<section id="ga4" class="analytics-detail-panel"><h3>Google Analytics</h3>${period(scope)}<div class="metrics">${metric('セッション数', recent.sessions, earlier.sessions, scope)}${metric('ページ閲覧数', views(recent.pages), views(earlier.pages), scope)}</div>
    <p class="muted">ページ別流入元の取得状況 ${number(recent.attribution_days)}/7日。セッションの開始経路で集計しています。</p>
    ${groupedTables(groups, 4)}</section>`;
}

function attributionRows(grouped) {
  return Object.entries(grouped ?? {}).flatMap(([path, counts]) => Object.entries(counts).map(([source, count]) => [path, source, count]))
    .sort((a, b) => b[2] - a[2]).slice(0, 30).map(([path, source, count]) => [`${path} / ${source}`, number(count)]);
}

const ratio = (part, whole) => finite(part) && finite(whole) && whole > 0 ? part / whole : null;

// Search Consoleのページ別の行を検索語単位にまとめる。行がない場合はゼロと区別する。
function keywordReport(scope, catalog, routes) {
  const watch = list(scope.watch);
  if (!watch.length) return null;
  checkScope(scope);
  const words = new Map(), aliasKeys = new Map();
  for (const { term, path, priority, topic, area, ranking, aliases } of watch) {
    const id = termKey(term);
    if (!words.has(id)) words.set(id, { term, priority, topic, area, ranking, targets: new Set(), paths: new Set(), views: 0, clicks: 0 });
    words.get(id).targets.add(pageKey(path));
    for (const variant of list(aliases)) aliasKeys.set(termKey(variant), id);
  }
  const days = dayCount(scope.missing);
  if (days) {
    for (const [path, queries] of Object.entries(scope.current)) {
      for (const [query, counts] of Object.entries(queries)) {
        const id = termKey(query);
        const word = words.get(id) ?? words.get(aliasKeys.get(id));
        if (!word || !counts || !(counts[0] > 0)) continue;
        word.views += counts[0];
        word.clicks += counts[1];
        word.paths.add(path);
      }
    }
  }
  const terms = [...words.values()].sort((a, b) => Number(b.priority) - Number(a.priority) || b.clicks - a.clicks || b.views - a.views);
  const visible = terms.filter(row => row.views > 0).length;
  const clicked = terms.filter(row => row.clicks > 0).length;
  const waiting = days === 0;
  const label = row => row.clicks ? 'クリックあり' : row.views ? '表示のみ' : waiting ? '集計待ち' : '表示未確認';
  const pages = paths => [...paths].map(path => pageLabel(path, catalog)).join('、');
  const regions = regionalGroups(terms, row => row.term);
  const rows = regions.flatMap(([region, group]) => group.map(row => [
    row.term, region, label(row), row.views ? number(row.views) : '—', row.views ? number(row.clicks) : '—',
    row.views ? pages(row.paths) : '—', pages(row.targets),
    row.views && row.ranking?.impressions === row.views && finite(row.ranking.position) ? row.ranking.position.toFixed(1) + '位' : '—',
  ]));
  const totals = regions.map(([name, group]) => {
    const views = group.reduce((sum, row) => sum + row.views, 0);
    const clicks = group.reduce((sum, row) => sum + row.clicks, 0);
    return [name, number(group.length), waiting ? '集計待ち' : number(group.filter(row => row.views).length),
      views ? number(views) : '—', views ? number(clicks) : '—'];
  });
  const count = number(terms.length);
  const summary = waiting ? `重点検索語${count}件の表示実績は集計待ちです。`
    : `重点検索語${count}件のうち、クリックあり ${number(clicked)}件、表示のみ ${number(visible - clicked)}件、表示未確認 ${number(terms.length - visible)}件。`;
  const excluded = list(scope.collection?.excluded_days).length;
  const note = excluded && date(scope.comparison_start) ? `自動検索の影響を除くため、${escape(scope.comparison_start)}より前の${number(excluded)}日分を除外しました。` : '';
  const section = block('search-keywords', '重点検索語ごとの表示とクリック', `${conclusion(summary)}
    <p class="muted">Google Search Console・${escape(scope.end)}までの7日間のうち${days}日分。${note}</p>
    <p>「表示のみ」はクリック0回。「表示未確認」は記録にない語です。匿名化もあるため、検索圏外とは断定できません。</p>
    <h4>地域別の表示とクリック</h4>
    <p class="muted">検索語の先頭の地名で分類します（兵庫県は兵庫に合算）。表示回数は自社ページの表示数です。検索総数や検索者の住所は分かりません。</p>
    ${dataTable(['地域', '重点語数', '表示を確認した語数', '表示回数', 'クリック数'], totals, { caption: '地域名別の検索実績' })}
    ${regionComparison(terms, days)}
    ${!waiting && list(routes).length ? fold('検索した方にどのページが表示されたか',
      '<p>直近28日以内の確定分から、2日以上で3回以上表示され、平均20位以内だった組み合わせを見ています。想定外のページからも相談先や事例を見つけられるか確認します。</p>' +
      dataTable(['検索語', '表示されたページ', '役割', '主な案内先', '表示回数', 'クリック数', '平均順位', '日数'],
        list(routes).map(row => [row.query, row.path, row.role, row.primary || '複数あり', number(row.impressions),
          number(row.clicks), number(row.position) + '位', number(row.days)]), { caption: '地域の検索語と案内先' })) : ''}
    <h4>重点語の一覧</h4>
    <label class="keyword-filter">検索語を絞り込む <input id="keyword-filter" type="search" placeholder="明石、兵庫、神戸、研修など" autocomplete="off" aria-controls="keyword-list"></label>
    <output for="keyword-filter" aria-live="polite" class="muted">${count}件</output>
    <div id="keyword-list">${dataTable(['重点検索語', '地域', '確認結果', '表示回数', 'クリック数', '表示されたページ', '狙っているページ', '平均掲載順位'], rows,
      { caption: '重点検索語とGoogle検索での表示状況', text: [1, 2, 5, 6, 7] })}</div>
    <p class="muted">全角・半角と英字の大小をそろえ、地域語では「兵庫AI業務自動化」のような空白なしの表記も一度だけ数えます。表示回数は検索結果に出たページごとの合計です。</p>
    <p><a href="#search-queries">登録外の語を含む検索実績を見る →</a></p>`);
  section.guide = summary;
  return section;
}

function querySearch(scope, catalog, insights, overall) {
  checkScope(scope);
  const compare = complete(scope);
  const actions = new Map(list(insights?.recommendations).map(row => [row.id, row]));
  const terms = compare && insights && insights.end === scope.end ? list(insights.acquisition?.queries) : [];
  const rows = Object.entries(scope.current).flatMap(([path, queries]) => Object.entries(queries).map(([query, counts]) => {
    const earlier = Object.hasOwn(scope.previous, path) ? scope.previous[path] : null;
    const old = earlier && Object.hasOwn(earlier, query) ? earlier[query] : null;
    const prior = compare ? old : null;
    return { path, query, counts, prior };
  })).sort((a, b) => b.counts[1] - a.counts[1] || b.counts[0] - a.counts[0]);
  const intention = (query, path) => {
    if (!object(scope.targets)) return '照合先の集計待ち';
    const targets = new Set(Object.hasOwn(scope.targets, query) ? list(scope.targets[query]).map(pageKey).filter(Boolean) : []);
    if (!targets.size) return '同じ語句なし';
    if (targets.has(pageKey(path))) return '予定ページと一致';
    return `予定先を確認　${[...targets].map(target => pageLabel(target, catalog)).join('・')}`;
  };
  const usualClick = averageRate(rows.map(({ counts }) => [counts[1], counts[0]]));
  const table = entries => dataTable(['検索語', '訪問先ページ', '表示', 'クリック', 'クリック率', '前期比クリック', '前期のクリック率', '想定したページとの照合'],
    entries.map(({ path, query, counts, prior }) => [
      query, pageLabel(path, catalog), number(counts[0]), number(counts[1]), rateCell(counts[1], counts[0], usualClick),
      changeCell(counts[1], prior ? counts[1] - prior[1] : null), rate(ratio(prior?.[1], prior?.[0])), intention(query, path),
    ]), { caption: 'Google検索で使われた語句', text: [1, 7] });
  const ideas = terms.flatMap(term => {
    const id = term.recommendation_id;
    const rec = actions.get(id);
    const counts = scope.current[term.path]?.[term.query];
    if (!rec || rec.waiting || !/^query-[a-f0-9]{8}$/.test(id)) return [];
    if (!counts || counts[0] !== term.impressions || counts[1] !== term.clicks) return [];
    return [`<li><a href="/admin/analytics/?view=actions#${anchor(id)}">${escape(rec.title)}</a>　${escape(rec.why)} 次回は${escape(rec.metric)}を確認します。</li>`];
  });
  let next = '';
  if (scope.missing.length && scope.missing.length === list(scope.collection?.excluded_days).length) {
    next = '<p class="notice">自動検索の影響を除くため、比較開始日以降の集計を待っています。</p>';
  } else if (scope.missing.length) {
    next = `<p class="notice">未取得日 ${escape(scope.missing.join('、'))}。検索語の比較と改善判断を保留します。</p>`;
  } else if (scope.previous_missing.length) {
    next = `<p class="notice">前の7日間で未取得の日 ${escape(scope.previous_missing.join('、'))}。前期比は集計待ちです。</p>`;
  } else if (ideas.length) {
    next = `<h4>回答を見直す候補</h4><ul class="fact-points">${ideas.join('')}</ul><p class="muted">表示回数が多く、クリック率が低い語句を抽出しています。検索意図と公開済みの根拠を確かめ、変更後に同じ語句とページを比較します。</p>`;
  }
  const section = block('search-queries', '検索語と訪問先', `${period(scope)}${queryImpressions(overall, scope)}${next}<h4>Google検索で使われた語句</h4>
    ${table(rows.slice(0, 50))}${rows.length > 50 ? fold(`ほかの検索語と訪問先 ${number(rows.length - 50)}件`, table(rows.slice(50))) : ''}
    <p class="muted">Search Consoleで取得した検索語とページの組み合わせ ${number(rows.length)}件。匿名化された語句と取得上限外の行を含みません。前期比は両期間に共通する語句のみ。相談語と完全に一致した検索語で、想定と実際の訪問先を比べます。サイト内の質問検索の入力内容は収集しません。</p>`);
  section.guide = scope.missing.length >= 7 ? 'Search Consoleの検索語は取得待ちです'
    : `Search Consoleの検索語と訪問先　${number(rows.length)}件（${dayCount(scope.missing)}/7日取得）`;
  return section;
}

function trafficMetric(label, value, unit, empty = '未取得') {
  const available = finite(value) && value >= 0;
  return `<div><dt>${escape(label)}</dt><dd class="traffic-metric-value${available ? '' : ' unavailable'}"><strong>${escape(available ? number(value) : empty)}</strong>${available ? `<small>${escape(unit)}</small>` : ''}</dd></div>`;
}

// 前期比は、差の大きさと件数から良し悪しを判定して色を付ける。符号だけでは赤や緑にしない。
function trafficChange(views, diff) {
  const cell = changeCell(views, diff);
  const text = !finite(diff) ? '比較待ち' : cell.html ?? escape(cell);
  return `<div><dt>前期比</dt><dd class="traffic-metric-value${finite(diff) ? '' : ' unavailable'}"><strong>${text}</strong>${finite(diff) ? '<small>回</small>' : ''}</dd></div>`;
}

function trafficGroups(page) {
  const usualReading = averageRate(list(page.sections).map(item => [item.actions, item.views]));
  return [
    ['流入元', ['経路', '閲覧', '前期比'], list(page.sources).map(item => [item.source, number(item.views), changeCell(item.views, item.change)])],
    ['検索語', ['検索語', '表示', 'クリック', '前期比クリック'], list(page.queries).map(item => [item.query, number(item.impressions), number(item.clicks), changeCell(item.clicks, item.change)])],
    ['注目された内容', ['本文の内容', '表示', '20秒以上', '割合', '前期比20秒以上'], list(page.sections).map(item => [item.label, number(item.views), number(item.actions), rateCell(item.actions, item.views, usualReading), changeCell(item.actions, item.change)])],
    ['期間中の編集記録（公開日は別途確認）', ['内容', '日付'], list(page.changes).map(item => [`${item.kind}・${item.label}`, item.date])],
  ];
}

function trafficPageCard(page, groups, hasRelatedRecords, catalog, scope) {
  const name = pageName(page.path, catalog);
  const recordedCount = groups.filter(([, , rows]) => rows.length).length;
  const details = recordedCount
    ? `<details class="traffic-records"><summary>関連情報を見る <span>${recordedCount}項目</span></summary><div class="traffic-records-content">${groupedTables(groups, 5, '取得・記録済みの行がない項目', name ?? page.path)}</div></details>`
    : hasRelatedRecords ? '<p class="traffic-records-empty">取得・記録済みの関連情報なし</p>' : '';
  return `<article class="traffic-page">
    <div class="traffic-page-row"><div class="traffic-page-label"><h4>${escape(name ?? page.path)}</h4>${name ? `<p class="traffic-path">${escape(page.path)}</p>` : ''}</div>
    <dl class="traffic-metrics">${trafficMetric('閲覧', page.views, '回', catalog.has(pageKey(page.path)) ? pendingViews(scope) : '未取得')}${trafficChange(page.views, page.change)}${trafficMetric('平均アクティブ時間', page.seconds_per_view, '秒')}</dl></div>
    ${details}</article>`;
}

function traffic(pages, publicRows, catalog, scope) {
  // 公開ページは全件。過去に観測されたページも従来の上位15件を残す。
  const remaining = new Map(publicRows.map(row => [row.path, row]));
  const observed = new Map();
  for (const [index, item] of list(pages).entries()) {
    const path = pageKey(item.path);
    if (!catalog.has(path)) {
      if (index < 15) observed.set(item.path, item);
      continue;
    }
    // GA4の期間値は一覧と同じ集計を使い、元のURLごとに記録した関連情報も保持する。
    const previous = observed.get(path);
    if (!previous) {
      observed.set(path, { ...item, ...remaining.get(path) });
      remaining.delete(path);
    } else {
      for (const key of ['sources', 'queries', 'sections', 'changes']) {
        previous[key] = [...list(previous[key]), ...list(item[key])];
      }
    }
  }
  const cards = [...observed.values(), ...remaining.values()].map(page => ({ page, groups: trafficGroups(page) }));
  const hasRelatedRecords = cards.some(({ groups }) => groups.some(([, , rows]) => rows.length));
  const unavailable = cards.length && !hasRelatedRecords
    ? '<p class="data-empty data-empty-group"><strong>各ページの関連記録</strong><span>流入元・検索語・本文の反応・期間中の編集記録の取得・記録済みの行がありません。</span></p>' : '';
  return `<section id="traffic" class="analytics-detail-panel"><h3>閲覧の増減と関連する情報</h3>
    <p class="muted">流入元・検索語・本文の反応をページごとに比較します。各集計の対象日と計測条件は異なります。因果関係は追加検証が必要です。</p>
    ${cards.length ? `<div class="traffic-list">${cards.map(({ page, groups }) => trafficPageCard(page, groups, hasRelatedRecords, catalog, scope)).join('')}</div>${unavailable}`
      : '<p class="data-empty">集計を待っています。</p>'}</section>`;
}

// 出典・単位・期間を並べ、ほかの集計と取り違えないようにする。
function sourceFacts(rows) {
  return `<dl class="source-facts">${rows.map(([label, value]) => `<div><dt>${label}</dt><dd>${escape(value)}</dd></div>`).join('')}</dl>`;
}

function search(scope, title, id, description) {
  const range = period(scope);
  const usualClick = averageRate(Object.values(scope.current ?? {}).map(counts => [counts[1], counts[0]]));
  const facts = sourceFacts([
    ['出典', 'Google Search Console（検索結果のうち生成AI面の区分）'],
    ['単位', '回（表示回数・クリック数。取得したページ行の合計）'],
    ['期間', `直近7日（${scope.end}まで）と前の7日`],
  ]);
  return block(id, title, `<p class="muted">${description}</p>${facts}${range}<div class="metrics">${metric('表示回数（取得行合計）', searchTotal(scope.current, 0), searchTotal(scope.previous, 0), scope)}${metric('クリック数（取得行合計）', searchTotal(scope.current, 1), searchTotal(scope.previous, 1), scope)}</div>
    <section class="analytics-table-group"><h4>ページ別の検索結果</h4>${dataTable(['ページ', '表示回数', 'クリック数', 'クリック率'], sorted(scope.current, item => item[0]).map(([path, counts]) => [path, number(counts[0]), number(counts[1]), rateCell(counts[1], counts[0], usualClick)]), { caption:'ページ別の検索結果', stacked:true })}</section>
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
  return provider ? `${providerName(String(provider).toLowerCase())}で再観測` : '再観測（媒体は記録なし）';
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
  if (effect?.reference) return effect.reference;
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

function actionCard(rec, note, rankNumber, records = [], review = '', operations = []) {
  const id = anchor(rec.id);
  const progress = ['partial', 'waiting'].includes(operations[0]?.status) ? badge('warning', '対応中') : '';
  return `<article class="action"${id ? ` id="${id}"` : ''}>
    <div class="action-head"><span class="priority"><strong>${number(rankNumber)}</strong><small>優先順</small></span><div><h3>${escape(rec.title)}</h3>
    <p class="chips">${progress}<span class="chip">${escape(rec.area_label)}</span>${badge(AUTOMATION[rec.automation] ?? 'neutral', rec.automation_label ?? '対応方法 不明')}<span class="chip">${escape(EFFORT[rec.effort] ?? '工数 不明')}</span></p></div></div>
    ${object(rec.waiting) ? `<p class="notice"><strong>効果測定待ち・次の判断 ${date(rec.waiting.until) ? `${rec.waiting.until}以降` : '時期未定'}</strong>${rec.waiting.reason && rec.waiting.reason !== rec.how ? `<br>${escape(rec.waiting.reason)}` : ''}</p>` : ''}
    <dl class="facts action-facts"><div><dt>理由</dt><dd>${prose(rec.why)}</dd></div><div><dt>進め方</dt><dd>${prose(rec.how)}</dd></div><div><dt>確認する指標</dt><dd>${prose(rec.metric)}</dd></div></dl>
    ${operatorComments(operations)}
    ${records.length ? recordTrail(records) : ''}
    ${review}
    <details class="action-details"><summary>根拠・判断の記録を見る${records.length ? `（${records.length}件）` : ''}</summary>
      <dl class="facts action-facts"><div><dt>優先度の理由</dt><dd>${prose(rec.priority_reason ?? '観測された課題から順に確認')}</dd></div><div><dt>根拠（観測データ）</dt><dd>${list(rec.evidence).length ? `<ul class="fact-points">${list(rec.evidence).map(item => `<li>${evidenceItem(item)}</li>`).join('')}</ul>` : '—'}</dd></div></dl>
      ${note ? aiNote(note) : ''}${records.length ? '' : recordTrail(records)}</details></article>`;
}

// 効果測定待ちは順位を保ったまま除き、いま行動できる先頭の施策を示す。
function hero(recs, notes, drop) {
  const index = recs.findIndex(row => !object(row.waiting));
  const rec = recs[index];
  if (!rec && drop) return '';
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

function confirmedActions(recs, operations) {
  const active = new Set(recs.map(rec => rec.id));
  const done = [];
  for (const [id, [row]] of operations) {
    if (active.has(id) || row.status !== 'completed' || !String(row.detail ?? '').trim() || !String(row.verification ?? '').trim()) continue;
    done.push(`<li><strong>${escape(row.title)}</strong> <small>${escape(observedAt(row.recorded_at))}</small><p>${prose(row.verification)}</p></li>`);
  }
  return done.length ? fold(`確認済みの施策 ${done.length}件`, `<ul>${done.join('')}</ul>`) : '';
}

function weeklySummary(ai) {
  if (ai.reference_only) return '';
  const analysisLabel = ai.generated_at ? `分析日時 ${escape(ai.generated_at.slice(0,16).replace('T',' '))}` : (ai.end ? `集計末日 ${escape(ai.end)}` : '');
  return ai.status === 'generated'
    ? `<aside class="ai-note ai-summary"><p class="ai-label"><span class="ai-mark" aria-hidden="true">AI</span>AIの見立て（推論・未検証）・週次補足${analysisLabel ? `<small>${analysisLabel}</small>` : ''}</p><p>${escape(ai.summary)}</p><p class="next-step"><strong>今週の重点</strong>${escape(ai.focus)}</p></aside>`
    : `<p class="ai-pending">${badge('neutral', '週次の補足分析')}${escape(ai.detail || '週次のAI分析待ち')}</p>`;
}

function actions(recs, ai, notes, records = new Map(), review = () => '', operatorRecords = new Map(), drops) {
  const drop = rankDropAction(drops, recs);
  let active = 0;
  const cards = recs.map((rec, index) => {
    const followup = drop?.match === rec ? drop.html() : '';
    const control = review(rec) + followup;
    const waiting = object(rec.waiting) && !followup;
    return { waiting, control: Boolean(control), visible: !waiting && (active++ < 3 || Boolean(control)), html: actionCard(rec, notes[rec.id], index + 1, records.get(rec.id) ?? [], control,
      operatorRecords.get(rec.id) ?? []) };
  });
  if (drop && !drop.match) cards.unshift({visible:true, html:`<article class="action">${drop.html()}</article>`});
  const visible = cards.filter(card => card.visible), waiting = cards.filter(card => card.waiting);
  const waitingReviews = waiting.filter(card => card.control).length;
  const rest = cards.filter(card => !card.visible && !card.waiting);
  return `<section id="actions"><h2>次の施策</h2><p class="muted">観測データに基づく優先順。検索とAI引用の改善案を毎日見直します。</p>
    ${confirmedActions(recs, operatorRecords)}
    ${visible.length ? `<div class="actions">${visible.map(card => card.html).join('')}</div>` : '<p>現在のデータから優先すべき施策はありません。</p>'}
    ${rest.length ? fold(`ほかの施策 ${rest.length}件`, `<div class="actions">${rest.map(card => card.html).join('')}</div>`) : ''}
    ${waiting.length ? `<details class="more"><summary>効果測定待ち ${waiting.length}件${reviewBadge(waitingReviews)}</summary><p class="muted">直近の更新の効果を測定している施策です。いま必要な対応はありません。優先順は全体の順位のまま表示します。</p><div class="actions">${waiting.map(card => card.html).join('')}</div></details>` : ''}${weeklySummary(ai)}</section>`;
}

function audienceActions(recs, notes, records, review, operatorRecords) {
  const candidates = recs.filter(rec => actionReviewKind(rec) === 'audience');
  if (!candidates.length) return '';
  return `<section><h2>訪問者の分析と施策</h2><div class="actions">${candidates.map(rec => actionCard(rec, notes[rec.id], recs.indexOf(rec) + 1,
    records.get(rec.id) ?? [], review(rec), operatorRecords.get(rec.id) ?? [])).join('')}</div></section>`;
}

function interviewSection(interviews, review = () => '') {
  const pending = list(interviews).filter(row => row.status === 'pending');
  if (!pending.length) return '<section><h2>本人ヒアリング</h2><p>いま、お答えいただく質問はありません。</p></section>';
  return `<section id="owner-interviews"><h2>本人ヒアリング ${number(pending.length)}件</h2><p class="muted">項目を開いて、いつものAIとの会話でお答えください。「確認済み」にすると、一覧から片づけられます。記事の公開は別に決められます。</p>${pending.map(row => `<details class="more"><summary>${escape(row.target)} ${badge('warning', '本人確認待ち')}</summary><p>${escape(row.kind === 'weekly-article' ? '今回の記事について、次の点を教えてください。' : row.purpose)}</p><ul>${Object.values(object(row.questions) ? row.questions : {}).map(question => `<li>${escape(question)}</li>`).join('')}</ul><small>受付 ${escape(row.created_at)}・識別子 ${escape(row.id)}</small>${review('actions', 'interview-' + row.id, 'owner-interviews')}</details>`).join('')}</section>`;
}

function brandServiceSection(review) {
  const title = '自社サービスの説明は正しいか';
  const { kind, rows, label } = brandReview(review);
  const lead = `<p class="muted">会社・3サービス・追加説明について、${STOPPED}までに集めたAIの回答を、公式情報と照合した記録です。</p>`;
  const statuses = {correct: '適切', missing: '説明不足', incorrect: '誤り', unconfirmed: '未確認'};
  const actions = {information: '対象ページの説明を改善検討', source_check: '出典を確認', reobserve: '公式原文を確認済み', cited_source: '回答が示した出典と照合済み', none: '確認済み'};
  const checksOf = values => values.flatMap(row => list(row.checks).map(check => ({ row, check })));
  const checks = checksOf(rows);
  const render = (values, caption) => dataTable(['媒体', '観測日時', '全体判定', '確認項目', '公開情報の確認先', '次の対応'], values.map(({ row, check }) => [providerName(row.provider), observedAt(row.observed_at) ?? '未記録', statuses[row.status] ?? '未確認', `${check.field}（${statuses[check.status] ?? '未確認'}）`, check.path, actions[check.action] ?? '確認待ち']), {caption, text:[1,3,4,5]});
  const late = lateBrandReviews(review).map(row => {
    const found = checksOf(row.rows).filter(({ check }) => check.status !== 'correct');
    return fold(`${row.date} の回答を後から評価した結果（適切でない項目 ${found.length}件）`, found.length ? render(found, `${row.date} の指名回答の説明確認`) : '<p>すべて適切と確認しました。</p>');
  }).join('');
  if (['none', 'stale'].includes(kind)) return late ? block('brand-service', title, lead + late) : null;
  const rest = checks.filter(({ check }) => check.status === 'correct'), open = checks.filter(({ check }) => check.status !== 'correct');
  const count = status => checks.filter(({ check }) => check.status === status).length;
  return block('brand-service', title, `${lead}${kind === 'previous' ? `<p class="notice">最新の再評価は未確定です。${escape(review.detail ?? '')} 以下は${escape(label)}です。</p>` : `<p class="muted">${escape(label)}</p>`}
    ${conclusion(`確認項目 ${checks.length}件：適切 ${count('correct')}・説明不足 ${count('missing')}・誤り ${count('incorrect')}・未確認 ${checks.length - count('correct') - count('missing') - count('incorrect')}`)}
    ${open.length ? render(open, '指名回答の説明確認') : ''}${rest.length ? fold(`適切と確認した項目 ${rest.length}件`, render(rest, '指名回答で適切と確認した項目')) : ''}${late}`);
}

const PAGE_KINDS = { business: '事業者のサービスページ', public: '公的機関・支援機関', listing: '比較・一覧の記事', article: '記事・報道', document: 'PDFなどの資料' };
const FIT_STATES = { fit: '両AIとも自社に合うと判断。次の改善で反映', unfit: '両AIとも合わないと判断。反映しない', disputed: '両AIの判断が分かれたため反映しない' };
const TRAIT_STATES = { uncommon: 'よく表示されるページでも少ない', no_difference: '表示が少ないページとの差が10ポイント未満', insufficient: '比べるページが足りない' };

const POINT_FIELDS = { description: '検索用の説明文', intro: '冒頭の補足文', body: '本文・途中の見出し', site: '構成・構造化データ', owner: '題名・料金・実績など' };
const POINT_STATES = { waiting: '反映待ち', asking: '本人の確認・編集での反映待ち', publishing: '公開の確認待ち', applied: 'HPに反映', settled: 'HPに載っていることを確認', declined: '改善で検討し見送り', obsolete: '自社に合わなくなり終了', unfit: '両AIとも合わないと判断', disputed: '両AIの判断が分かれた' };

function topPagesSection(report) {
  const title = '参考にした他社ページと、HPへの反映';
  if (!report?.date) return block('top-pages', title, '<p class="notice">まだ読んだページはありません。本人が選んだURLを渡すと、次の確認で読みます。兵庫県・明石市の定点は毎朝照合します。</p>');
  const sites = list(report.sites), open = list(report.open), closed = list(report.closed), dropped = list(report.dropped);
  const applied = closed.filter(row => ['applied', 'settled'].includes(row.state));
  const reasons = row => Object.entries(row.reviewers ?? {}).map(([name, value]) => `${name}：${value}`).join('／') || '記録なし';
  const place = row => `${row.path}（${POINT_FIELDS[row.field] ?? row.field}）`;
  const next = row => ['asking', 'publishing'].includes(row.state) ? POINT_STATES[row.state] : ({ site: '改修が必要', owner: '本人の確認が必要' })[row.field] ?? '次の改善で反映';
  const counts = object(report.counts) ? report.counts : null, short = Boolean(report.shortage) && sites.length > 0;
  return block('top-pages', title, `${conclusion(`${escape(report.date)}に${number(sites.length)}件を読みました。${short ? '取得できた分で分析済み（10件に届かず）。' : ''}HPに反映 ${number(applied.length)}件・反映待ち ${number(open.length)}件`)}
    ${report.shortage ? `<p class="notice">${escape(report.shortage)}。</p>` : ''}
    ${report.unjudged ? `<p class="notice">${escape(report.unjudged)}。</p>` : ''}
    ${counts ? `<p class="muted">取得できた ${number(counts.read)}件・サイト側が拒否 ${number(counts.refused)}件・ほかの理由で読めない ${number(counts.failed)}件${finite(counts.judged) ? `・両AIの判断がそろった ${number(counts.judged)}件` : ''}</p>` : ''}
    ${report.regional ? '<p class="muted">地域ごとに相談条件・事例・見出し・よくある質問を照合します。公開HTMLの構造はChrome DevToolsで調べます。これらは検索順位を示す数値ではありません。</p>' : ''}
    <p class="muted">兵庫県と明石市の比較先を毎朝読みます。追加したURLも順に確認します。反映するのは、CodexとClaude Codeの両方が自社に合うと判断し、自社の公開文に裏付けがある点だけです。</p>
    ${open.length ? `<h4>これから反映する点</h4>${dataTable(['場所', '反映すること', '自社に合う理由', 'いまの状態'], open.map(row => [place(row), row.change, row.reason, next(row)]), { caption: 'これから反映する点', text: [0, 1, 2, 3], stacked: true })}` : '<p class="notice">いま反映を待っている点はありません。</p>'}
    ${applied.length ? `<h4>HPに反映した点</h4>${dataTable(['場所', '反映したこと', '結果'], applied.map(row => [place(row), row.change, POINT_STATES[row.state]]), { caption: 'HPに反映した点', text: [0, 1, 2], stacked: true })}` : ''}
    ${open.length ? fold('反映する点の判断理由と、参考にしたページ', dataTable(['反映すること', '両AIの判断理由', '参考にしたページ'], open.map(row => [row.change, reasons(row), list(row.sites).join('、') || '記録なし']), { caption: '反映する点の判断理由', text: [0, 1, 2], stacked: true })) : ''}
    ${fold(`読んだページのよい点 ${sites.length}件`, `<ul>${sites.map(row => `<li>${externalLink(row.url)}<p class="muted">${row.area ? escape(row.area) + 'の比較先' + (row.devtools ? '・H1 ' + number(row.devtools.h1) + '件・質問欄 ' + number(row.devtools.questions) + '件・表 ' + number(row.devtools.tables) + '件' : '') : row.reference ? '本人が選んだページ' : `表示 ${number(row.observations)}回`}</p>${Object.entries(row.strengths ?? {}).map(([name, value]) => `<p>${escape(name)}：${escape(value)}</p>`).join('') || '<p>原文で確かめられた説明はありません。</p>'}</li>`).join('')}</ul>${list(report.unread).length ? `<p class="muted">読めなかったページ ${number(report.unread.length)}件：${escape(report.unread.map(row => row.url).join('、'))}</p>` : ''}`)}
    ${dropped.length || closed.length > applied.length ? fold('反映しないと決めた点', dataTable(['場所', '提案', '結果', '理由'], [...dropped, ...closed.filter(row => !applied.includes(row))].map(row => [row.path, row.change, POINT_STATES[row.state] ?? row.state, reasons(row)]), { caption: '反映しないと決めた点', text: [0, 1, 2, 3], stacked: true })) : ''}`);
}

function rankingPagesSection(report) {
  const title = 'よく表示されるページの共通点と、自社に合う差';
  const traits = list(report?.traits);
  if (!traits.length) return null;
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
    <p class="muted">${STOPPED}までの自動検索で、自社が載らなかったときに出たページの記録です。他社のページは読み直さず、自社ページだけを毎日読み直して差を更新します（確認済み ${number(report.inspected_total)}件・内容を読めなかったもの ${number(report.unavailable)}件・${escape(report.date)}時点）。「よく表示される」は集計した30日に${number(report.frequent_from)}回以上です。多い特徴が順位の原因とは限らないため、自社の公開文に裏付けがあり、両AIが自社に合うと判断したものだけを反映します。</p>
    ${candidates.length ? `<h4>反映の候補</h4>${table(candidates, { label: '対象ページと判断', value: fits }, '自社に合う可能性がある差')}` : '<p class="notice">いま反映の候補はありません。</p>'}
    ${owner.length ? `<h4>本人の確認が必要</h4>${table(owner, { label: '確認すること', value: row => row.reason }, '本人の確認が必要な差')}` : ''}
    ${excluded.length ? `<h4>自社に合わないので反映しない</h4>${table(excluded, { label: '理由', value: row => row.reason }, '反映しない差')}` : ''}
    ${closed.length ? `<h4>前回から自社ページで直った点</h4><ul>${closed.map(row => `<li>${escape(row.label)}（${escape(row.pages.join('、'))}）</li>`).join('')}</ul>` : ''}
    ${evidence.length ? fold('反映の候補の裏付けと、両AIの判断理由', dataTable(['特徴', '対象ページ', '自社の公開文にある裏付け', '判断理由'], evidence, { caption: '反映の候補の裏付け', text: [1, 2, 3], stacked: true })) : ''}
    ${of('present').length ? fold(`自社にもある特徴 ${of('present').length}件`, table(of('present'), { label: '自社', value: () => '対象のページすべてにあり' }, '自社にもある特徴')) : ''}
    ${others.length ? fold(`差として扱わない特徴 ${others.length}件`, table(others, { label: '理由', value: row => TRAIT_STATES[row.state] }, '差として扱わない特徴')) : ''}
    ${pages ? fold(`よく表示されるページのタグと構成 ${list(report.pages).length}件`, pages) : ''}`);
}

const BING_LABELS = {verified:'認証済み',unverified:'認証待ち',not_registered:'未登録',not_connected:'未接続',observed:'取得済み',unavailable:'未取得',error:'取得失敗',submitted:'送信済み',processed:'処理済み'};
const bingState = value => BING_LABELS[value] ?? '未確認';
const bingValue = (report, key) => report.status === 'observed' ? number(report[key]) : '—';
const bingPeriod = report => report.start && report.end ? `${report.start} ～ ${report.end}` : '期間未確認';
const bingLink = '<p><a href="https://www.bing.com/webmasters/">Bing Webmaster Toolsを開く →</a></p>';

function bingSearchSection({data, failed}) {
  const registration = data.registration ?? {}, connection = data.api_connection ?? {}, sitemap = data.sitemap ?? {}, report = data.search ?? {};
  const status = connection.status === 'error' ? '公式データへの接続に失敗しています。'
    : connection.status !== 'observed' ? `公式データへの接続は「${bingState(connection.status)}」です。`
      : failed.length === 1 ? `接続は確認済みです。${failed[0]}の取得だけが失敗しています。`
        : failed.length ? `接続は確認済みです。${failed.join('と')}の取得に失敗しています。`
          : report.status === 'observed' ? '接続と検索実績の取得を確認済みです。' : '接続は確認済みです。検索実績は未取得です。';
  return block('bing-webmaster', 'Bing検索（Bing Webmaster Toolsの公式集計）', `${bingPages(data.url_info)}${conclusion(status)}
    ${dataTable(['公式報告','数値','期間'],[['検索表示回数',bingValue(report,'impressions'),bingPeriod(report)],['検索クリック数',bingValue(report,'clicks'),bingPeriod(report)]],{caption:'Bing検索の公式実測',text:[2]})}
    ${dataTable(['確認項目','状態','確認内容'],[['サイト所有登録',bingState(registration.status),registration.detail ?? '登録確認待ち'],['公式API接続',bingState(connection.status),connection.detail ?? '未接続'],['サイトマップ',bingState(sitemap.status),sitemap.detail ?? '登録確認待ち'],['Search Performance',bingState(report.status),`${bingPeriod(report)}・${report.scope==='all_verticals'?'検索面合算':report.scope ?? '対象面未確認'}・${report.detail ?? ''}`]],{caption:'Bingの認証・検索計測',text:[1,2]})}${bingLink}`);
}

function bingAiSection(bing) {
  const report = bing?.ai_performance ?? {};
  const check = aiCheck(report);
  const details = [['grounding_queries','AI回答の根拠となる検索語'],['topics','検索テーマ'],['pages','AI回答で引用されたページ'],['time_series','日別引用実績']].filter(([key])=>list(report[key]).length).map(([key,label])=>fold(`${label} ${number(report[`${key}_total`] ?? report[key].length)}件`, `<p class="muted">${escape(bingPeriod(report))}・公式レポートの取得行</p>${dataTable([label,'引用数'],list(report[key]).map(row=>[row.label,number(row.citations)]),{caption:label})}`)).join('');
  return block('bing-ai', 'BingなどのAI回答での引用（公式集計）', `<p>AI Performance・${check.dates}</p>${check.task ? conclusion('本人の作業　' + check.task) : ''}
    ${report.status === 'observed' ? '' : conclusion(`AI Performanceは「${bingState(report.status)}」です。`)}
    ${dataTable(['公式報告','数値','期間'],[['AI引用数',bingValue(report,'citations'),bingPeriod(report)],['1日あたり引用ページ平均',bingValue(report,'average_cited_pages'),bingPeriod(report)]],{caption:'BingのAI回答の公式実測',text:[2]})}
    ${fold('引用数の見方', `<p class="muted">Microsoft Copilot等のAI回答での引用を示します。引用数は検索回答での推薦やサイト訪問数とは別の値です。相談フォームの自己申告とは集計元が異なります。未取得は「—」です。</p><p>AI Performance ${escape(bingState(report.status))}${report.detail ? `・${escape(report.detail.replace(/。$/, ''))}` : ''}。</p>`)}${groundingAreas(report)}${details}${bingLink}`);
}

function searchAvailability(index) {
  const publicChecks = list(index.public_checks);
  const home = publicChecks.find(row => row.path === '/');
  const displayChecks = [...publicChecks, ...(home?.favicon ? [{ path: '検索結果ロゴ（公開画像）', ...home.favicon }] : []), ...list(home?.response_checks)];
  const urls = list(index.checks);
  const published = publicChecks.find(row => row.path === '/sitemap.xml')?.published_urls;
  const failed = displayChecks.filter(row => row.status === 'fail').length;
  const unregistered = !index.registration_waiting && finite(index.indexed_count) && index.judged_count > index.indexed_count;
  const unjudged = Math.max(urls.filter(row => !['PASS','FAIL','NEUTRAL'].includes(row.verdict)).length,
    finite(index.total) && finite(index.judged_count) ? index.total - index.judged_count : 0);
  return { index, displayChecks, urls, published, failed, unregistered, unjudged };
}

function searchVisibilitySection({index, displayChecks, urls, published, failed, unregistered, unjudged}) {
  const title = '検索に掲載されるための公開・登録状態';
  if (!index.date) return block('search-availability', title, '<p class="notice">公開・登録状態の初回検査待ち</p>');
  const registration = index.sitemap_registered === true ? '登録済み' : index.sitemap_registered === false ? '未登録' : '未確認';
  const stateLabel = failed ? badge('critical', '公開に要対応')
    : index.status === 'ok' ? badge('good', '確認済み') : index.registration_waiting === true ? badge('neutral', '登録待ち') : unregistered || index.sitemap_registered === false ? badge('critical', '要対応') : badge('neutral', '未確認');

  // 未登録理由別に集計
  const reasonCounts = new Map();
  const unindexedReasons = new Map();
  for (const row of urls) {
    if (row.verdict === 'PASS') continue;
    const reason = row.coverage || 'Googleの理由未取得';
    if (row.verdict === 'FAIL') {
      reasonCounts.set(reason, (reasonCounts.get(reason) ?? 0) + 1);
    } else if (row.verdict === 'NEUTRAL') {
      unindexedReasons.set(reason, (unindexedReasons.get(reason) ?? 0) + 1);
    }
  }
  const failReasons = [...reasonCounts.entries()].sort((a,b) => b[1] - a[1]);
  const neutralReasons = [...unindexedReasons.entries()].sort((a,b) => b[1] - a[1]);
  const hasUnregisteredBreakdown = failReasons.length || neutralReasons.length || unjudged;
  const inspectionState = value => !value || String(value).endsWith('_UNSPECIFIED') ? '未確認' : ({
    INDEXING_ALLOWED: '許可', ALLOWED: '許可', SUCCESSFUL: '取得成功', DISALLOWED: '拒否',
    BLOCKED_BY_META_TAG: 'metaタグで拒否', BLOCKED_BY_HTTP_HEADER: 'HTTPヘッダーで拒否',
  }[value] ?? `要確認（${value}）`);

  const unregisteredSummary = !hasUnregisteredBreakdown ? '' : `
    <div class="tiles compact-tiles">
      ${failReasons.map(([reason, count]) => `<div class="tile"><span class="tile-label">${escape(reason)}</span><strong class="tile-value">${number(count)}</strong></div>`).join('')}
      ${neutralReasons.map(([reason, count]) => `<div class="tile"><span class="tile-label">${escape(reason)}</span><strong class="tile-value">${number(count)}</strong></div>`).join('')}
      ${unjudged ? `<div class="tile"><span class="tile-label">判定未取得</span><strong class="tile-value">${number(unjudged)}</strong></div>` : ''}
    </div>`;

  return block('search-availability', title, `<p>${stateLabel} ${escape(index.detail)}</p><p class="muted">観測 ${escape(observedAt(index.checked_at) ?? index.date)}・Search Console URL検査の対象範囲${Array.isArray(published) ? `・公開サイトマップ ${published.length}ページ／公開予定 ${number(index.total)}ページ` : ''}</p>
    <div class="tiles">${statTile({label:'Google登録済みURL',value:index.indexed_count,note:`判定 ${number(index.judged_count)} / 対象 ${number(index.total)}ページ`})}<div class="tile"><span class="tile-label">サイトマップ登録</span><strong class="tile-value">${registration}</strong><span class="delta muted">Search Consoleで確認</span></div></div>
    ${displayChecks.length ? dataTable(['公開検査','状態','詳細'], displayChecks.map(row => [row.path, row.status === 'ok' ? '確認済み' : row.status === 'fail' ? '要対応' : '未確認', row.detail]), {text:[1,2]}) : '<p class="muted">公開HTTPの個別検査は未取得です。</p>'}
    ${hasUnregisteredBreakdown ? `<h4>未登録・判定待ちの理由</h4>${unregisteredSummary}` : ''}
    ${urls.length ? fold(`URLごとの検索登録状態（${urls.length}件）`, dataTable(['URL','登録状態','Googleの判定','インデックス可否','robots.txt','ページ取得'],urls.map(row=>[row.url,row.verdict === 'PASS' ? '登録済み' : ['FAIL','NEUTRAL'].includes(row.verdict) ? '未登録' : '未確認',row.coverage,inspectionState(row.indexing_state),inspectionState(row.robots_txt_state),inspectionState(row.page_fetch_state)]),{text:[1,2,3,4,5]})) : ''}
    ${index.status === 'warning' ? '<p><a href="/admin/analytics/?view=actions#action-search-availability">公開・登録の改善施策を確認する →</a></p>' : ''}`);
}

function regionalSection(cycle) {
  const rows = list(cycle.regional_gsc);
  if (!rows.length) return null;
  const known = rows.some(row => Number.isFinite(row.average_position));
  return block('regional-goals', '地域名を含む検索語の平均掲載順位', `${known ? '' : '<p class="notice">取得行がないため、平均掲載順位は未確認です。</p>'}<p class="muted">確定したページと検索語の組み合わせを表示回数で加重します。検索語に含まれる地名で分類し、検索者の所在地は確認できません。ページ別集計であり、全員共通の順位ではありません。取得行がないときは未確認。複数の地域名を含む検索語は、明石、神戸、兵庫県の順で1地域に集計します。</p>${dataTable(['地域','期間','取得日数','表示回数','平均掲載順位'],rows.map(row=>[row.region,`${row.start}〜${row.end}`,`${row.days}/7日`,number(row.impressions),Number.isFinite(row.average_position) ? row.average_position.toFixed(2) : '未確認']),{text:[0,1,2],caption:'地域別の平均掲載順位'})}`);
}

function openItemsSection(cycle) {
  const ledger = cycle?.open_items;
  if (!object(ledger) || !ledger.updated_at) return null;
  const items = list(ledger.open), owned = owner => items.filter(row => row.owner === owner);
  const when = value => typeof value === 'string' ? observedAt(value) : '—';
  const table = (rows, caption) => dataTable(['作業','いまの状態','次にすること','再開・確認の時期','最初に見つけた日時','確かめた回数'],
    rows.map(row => [row.title,row.detail || '—',row.next_action,when(row.resume_when),when(row.first_seen),number(row.attempts)]),{text:[0,1,2,3,4],caption});
  const groups = [['auto','自動で続ける作業'],['wait','時期・記録がそろうのを待つ作業']];
  const actionable = [...owned('owner'), ...owned('manual')];
  const nextSteps = actionable.map(row => {
    const who = row.owner === 'owner' ? '本人の操作' : '手動で確認';
    return `<li><strong>${escape(row.title)}</strong>
      <p>${escape(row.detail || '状態の記録待ち')}</p>
      <p class="next-step"><strong>${who}</strong>${escape(row.next_action || '次の操作は未確認')}</p>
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
  const editorialStates = { published: '公開済み', ready: '公開前の候補あり', skipped: '追加なし', rejected: '検収で不合格', failed: '照合できず', pending: '照合待ち' };
  const reports = list(cycle.round_evaluations).map(row => ({ ...row, date: row.date ?? cycle.date }));
  const result = row => {
    const name = providerName(row.group), size = unit(row.group);
    if (!row.observed) return `${name}：取得できず（予定${number(row.planned)}${size}）`;
    const changes = [['新たに掲載', row.gained], ['掲載されなくなった', row.lost], ['順位が上昇', row.up], ['順位が下降', row.down]].filter(([, count]) => count > 0).map(([label, count]) => `${label} ${number(count)}`);
    return `${name}：${number(row.observed)}/${number(row.planned)}${size}を確認し、公式サイトの掲載は${number(row.hits)}${size}${row.first ? `（1位 ${number(row.first)}${size}）` : ''}。${row.compared ? `前回と比べられた${number(row.compared)}${size}のうち、${changes.join('・') || '変化なし'}` : '前回と比べられる記録なし'}`;
  };
  const items = rows => rows.length ? `<ul class="fact-points">${rows.map(text => `<li>${escape(text)}</li>`).join('')}</ul>` : '—';
  const card = row => {
    const state = decision(row) ?? ['neutral', row.run_status === 'running' ? '確認中' : row.run_status ? '評価待ち' : '実行待ち'];
    const fact = (label, html) => html ? `<div><dt>${label}</dt><dd>${html}</dd></div>` : '';
    return `<article class="action"><div><h4>${row.slot == null ? `${escape(row.date)}の評価` : `${escape(row.date)} ${reviewTime(row.slot, row.minute)}の回`}</h4><p class="chips">${badge(...state)}</p></div><dl class="facts action-facts">
      ${fact('掲載結果', list(row.results).length ? `${items(row.results.map(result))}${row.results_after_decision ? '<p class="muted">判断の後に取り直した結果を含みます。取り直した分は、この回の判断には使っていません。</p>' : ''}` : '')}
      ${fact('判断と理由', row.detail ? prose(row.detail) : '')}
      ${fact('今後の方針', list(row.policy).length ? items(row.policy) : '')}
      ${fact('公開', row.release?.detail ? prose(row.release.detail) : '')}
      ${fact('note・YouTubeとの照合', row.editorial ? `${escape(editorialStates[row.editorial.status] ?? '確認中')}${row.editorial.detail ? `：${escape(row.editorial.detail)}` : ''}` : '')}</dl></article>`;
  };
  const cards = rows => `<div class="actions">${rows.map(card).join('')}</div>`;
  const today = reports.filter(row => row.date === cycle.date);
  const waiting = list(cycle.review_hours).filter(hour => !today.some(row => row.slot === hour));
  const past = [...new Set(reports.filter(row => row.date !== cycle.date).map(row => row.date))].sort().reverse();
  return `<p class="muted">毎日1回、Search ConsoleとGA4の実績からサイトを変更するかを判断した記録です。公開は週に1件までです。終わらなかった判断と公開は、同じ日の予備の時刻に続けます。${STOPPED}までの回には、自動検索の掲載結果も残しています。</p>
    ${today.length ? cards([...today].sort((a, b) => (b.slot ?? 0) - (a.slot ?? 0))) : ''}
    ${waiting.length ? `<p class="notice">${waiting.map(hour => reviewTime(hour, cycle.review_minute)).join('・')}の回は実行待ちです。</p>` : ''}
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

// 比較用の記録を対応する一覧の末尾にまとめる。照合先がない旧形式でも同じ区画で参照できる。
function withReference(section, reference, id, title) {
  if (!reference) return section;
  return section ? { ...section, body: section.body + reference } : block(id, title, reference);
}

function searchPage(snapshot, aio, recs, cases, catalog, params) {
  const { scopes } = snapshot, visibility = aio.visibility ?? {}, cycle = aio.cycle ?? {};
  const report = scopes.queries?.organic_check;
  const availability = searchAvailability(visibility.index ?? {});
  const bing = bingStatus(aio.bing_webmaster ?? {});
  const observations = searchObservations(report);
  const keywords = scopes.queries ? keywordReport(scopes.queries, catalog, snapshot.insights?.regional_routes) : null;
  const shortcuts = [
    scopes.queries?.hyogo?.examples?.list?.length && ['hyogo-companies', '企業別の人数・業種と収録案'],
    scopes.queries?.hyogo && ['hyogo-market', '兵庫県の営業候補地域（全41市町）'],
    scopes.queries?.organic_check && ['organic-check', '無料枠での他社順位調査'],
    list(scopes.queries?.watch).some(term => term.topic) && ['regional-keywords', '明石・兵庫・神戸ほか地域別に比較'],
    scopes.queries && ['search-queries', '実際の検索語とページ'],
    cycle.top_pages?.date && ['top-pages', '他社比較と反映履歴'],
    list(cycle.ranking_pages?.traits).length && ['ranking-pages', '自社に足りない情報'],
  ].filter(Boolean).map(([id, text]) => `<a href="#${id}">${text} →</a>`);
  return discoveryPage({
    id: 'search',
    summary: areaPanel(report, params, null, observations.groups) + `<nav class="keyword-links" aria-label="検索の実績と収録管理">${shortcuts.join('')}<a href="/admin/analytics/?view=youtube">YouTubeの台本と収録記録 →</a></nav>`
      + officialBoard(cycle) + resultFacts(cycle) + searchSummary({ availability, bing, scope: scopes.overall, drop: rankDropAction(report?.drops, recs), connected: snapshot.configured.includes('Search Console'), aio, recs }),
    groups: [
      { id: 'search-terms', title: 'どの検索語で自社が表示されたか', lead: '重点語別の表示・クリックと掲載ページ',
        blocks: [withReference(keywords, searchReference(cycle, scopes.queries?.watch), 'search-keywords', '検索語ごとの順位'),
          hyogoMarket(scopes.queries?.hyogo), rankProgress(scopes.queries, observations)] },
      { id: 'search-improvement', title: '評価結果と今後の方針', lead: '毎日の確認で何を選び、どう判断したかの記録です。', blocks: [verificationBlock(snapshot, true, catalog), improvementCycleSection(cycle)] },
      { id: 'search-visits', title: '検索からの訪問', lead: '検索結果に表示された回数と、そこからサイトへ来た回数です。', blocks: [
        block('search-traffic', '検索結果からどれだけ訪問されたか', searchOverview(scopes.overall, { showTotals: false, catalog })), scopes.queries ? querySearch(scopes.queries, catalog, snapshot.insights, scopes.overall) : null, regionalSection(cycle), bingSearchSection(bing)] },
      { id: 'search-status', title: '登録・公開状態', lead: '各ページが公開され、Googleに登録されているかを確かめます。', blocks: [searchVisibilitySection(availability), externalProfiles(visibility.profile_checks)] },
      { id: 'search-competitors', title: '他社情報と自社の不足点', lead: '参考にしたページと自社のページを比べ、足りない情報を見つけます。', blocks: [topPagesSection(cycle.top_pages), rankingPagesSection(cycle.ranking_pages)] },
      { id: 'search-conditions', title: '終わっていない作業', lead: '次の確認へ引き継ぐ作業と、本人の操作が必要な作業です。', blocks: [openItemsSection(cycle)] },
    ],
    related: relatedPages('search', { aio, cases }),
  });
}

// 同じ質問を続けていた、Web版のAI。
function aioPage(snapshot, aio, recs, cases, catalog, params, checks) {
  const { scopes } = snapshot, visibility = aio.visibility ?? {}, cycle = aio.cycle ?? {};
  const review = regionalReview(snapshot.regional_ai, checks);
  const connected = snapshot.configured.includes('Search Console');
  return discoveryPage({
    id: 'aio',
    summary: areaPanel(scopes.queries?.organic_check, params, review) + (review.prompts.length ? '<nav class="keyword-links" aria-label="AI引用の地域比較"><a href="#ai-regions">明石・兵庫・神戸ほか地域別の質問と引用を見る →</a><a href="#ai-same">同じ質問でAI別に比べる →</a></nav>' : '')
      + officialBoard(cycle) + resultFacts(cycle) + aioSummary({ scope: connected ? scopes.generativeAi : null, connected, aio, recs }),
    groups: [
      { id: 'aio-official', title: '公式集計', lead: '検索事業者が集計した、実際の利用者への表示と引用です。', blocks: [
        connected && scopes.generativeAi ? search(scopes.generativeAi, 'Google生成AI面（Search Console）', 'search-ai', 'Search Consoleから取得した、生成AI面での表示回数とクリック数です。') : null, bingAiSection(aio.bing_webmaster)] },
      { id: 'aio-local', title: '地域別の質問と回答', lead: '質問の地域名をそろえ、各AIが自社をどこで取り上げたか確認します。', blocks: [
        withReference(regionalAnswers(snapshot.regional_ai, params, review),
          aiReference(cycle, snapshot.regional_ai), 'ai-regions', '質問ごとの回答')] },
      { id: 'aio-reasons', title: '出る・出ない理由と次の改善', lead: '確かめた事実から考えられる要因と、改善の取り組みです。', blocks: [verificationBlock(snapshot, false, catalog), searchFindingsSection(visibility.findings), brandServiceSection(cycle.brand_service_review)] },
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
    ${row.revisionRequired && row.title ? `<p class="notice"><strong>原稿の修正と再承認が必要です</strong><br>${escape(row.detail)}</p>` : ''}
    ${row.reviewDisagreement && row.status === 'pending' ? `<p class="notice"><strong>独立評価が分かれたため公開保留</strong><br>${escape(row.detail)}</p>` : ''}
    ${row.coreMessage ? `<blockquote class="core"><small>この記事で伝えたいこと</small>${escape(row.coreMessage)}</blockquote>` : ''}
    <p class="muted">${row.candidates != null ? `記事の候補 ${number(row.candidates)}件` : `記事に使った資料 ${number(row.sources)}件`}・${passed(row.checks)}・Xの投稿で見つけた話題 ${number(list(row.signals).length)}件</p></li>`).join('')}</ol>`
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
  if (effect.reference) return `<p class="effect">${escape(effect.reference)}<small>${effect.status === 'unmeasurable' ? '測定不能' : `クリック率 ${rate(effect.baseline_rate)} → ${rate(effect.observed_rate)}`}</small></p>`;
  const overlap = list(effect.overlapping_updates).length;
  if (finite(effect.difference)) return `<p class="effect">${publicDate ? '' : '参考（公開確認待ち）・'}クリック率 ${rate(effect.baseline_rate)} → ${rate(effect.observed_rate)} ${publicDate ? `<strong>${points(effect.difference)}</strong>` : points(effect.difference)}<small>表示 ${number(effect.views)}回・${escape(effect.observation_end ?? '—')}まで。${overlap ? `期間中に後続の更新が${number(overlap)}件重なっているため、この変更だけの効果とは分けられません。` : ''}因果関係は追加検証が必要です。</small></p>`;
  if (effect.status === 'unmeasurable') return `<p class="effect">効果測定 <strong>測定不能</strong><small>${escape(effect.reason ?? '比べられる記録が足りません')}。成功にも、変化なしにも数えません。</small></p>`;
  if (effect.scope === 'aio') return `<p class="effect">${escape(reobserved(effect))} <strong>${escape(citation(effect.observation))}</strong><small>${escape(effect.observation_end ?? '日付不明')}の観測。1回の結果は、時刻や場所でも変わります。${overlap ? `後続の更新が${number(overlap)}件重なっています。` : ''}</small></p>`;
  return '<p class="effect">効果測定 <strong>記録なし</strong><small>測定値が記録されていません。</small></p>';
}

function changedText(entries) {
  return `<dl class="facts">${entries.map(([key, value]) => `<div><dt>${escape(FIELDS[key] ?? key)}</dt><dd>${escape(value)}</dd></div>`).join('')}</dl>`;
}

function practiceUpdatesSection(report) {
  const section = body => `<section id="practice-updates"><h2>検索技術の新しい情報と、HPへの反映</h2>${body}</section>`;
  if (!report?.checked_at) return section('<p class="notice">検索技術の情報源の確認は、次の回の終了後に表示します。</p>');
  const open = list(report.open), closed = list(report.closed), changes = list(report.changes), failed = list(report.failed);
  const access = report.agent_access;
  const retrieval = access?.status === 'ok'
    ? `サイトマップとAI向け案内の${Number(access.routes)}ページが一致。HTMLは${list(access.samples).length}ページを抜き取り確認`
    : access?.status === 'fail' ? '要対応' : '取得状況を確認できません';
  const reasons = row => Object.entries(row.reasons ?? {}).map(([name, value]) => `${name}：${value}`).join('／') || '記録なし';
  return section(`${conclusion(`採用してこれから反映 ${number(open.length)}件・両AIの判断待ち ${number(report.waiting)}件・情報源 ${number(report.sources)}件のうち ${number(report.read)}件を確認`)}
    ${access?.checked_at ? `<p><strong>AI検索の公開設定</strong>　${escape(retrieval)}（${escape(observedAt(access.checked_at))}時点）</p>
      <p class="muted">${escape(list(access.issues).slice(0,3).join('・') || '公開の許可と取得条件を確認します。実際の巡回・引用は別に計測します。')}</p>` : ''}
    <p class="muted">毎日、指定の公式資料を確認し、残りの資料も3日ごとに読みます。追加文とクローラー名の変化をCodexとClaude Codeが照合し、両方が採用した案を改善候補にします（${escape(observedAt(report.checked_at))}時点）。</p>
    ${open.length ? dataTable(['番号', '新しい情報', '反映すること', '反映する場所', '状態'], open.map(row => [row.id, row.topic, row.change, row.field, row.result]), { caption: 'これから反映する点', text: [0, 1, 2, 3, 4], stacked: true }) : '<p class="notice">いま反映を待っている点はありません。</p>'}
    ${changes.length ? fold(`最近の変化 ${changes.length}件`, `<ul>${changes.map(row => `<li>${escape(row.topic)}：${escape(row.summary)}${row.truncated ? '（先頭だけを確認）' : row.parts > 1 ? `（長い更新を${number(row.parts)}件に分けて全部を確認）` : ''}<p>${externalLink(row.url)}</p></li>`).join('')}</ul>`) : ''}
    ${open.length || closed.length ? fold('両AIの判断と理由', dataTable(['番号', '提案', '状態', '両AIの理由', '対応結果の根拠'], [...open, ...closed].map(row => [row.id, row.change, row.result, reasons(row), row.evidence || '記録なし']), { caption: '両AIの判断と理由', text: [0, 1, 2, 3, 4], stacked: true })) : ''}
    ${failed.length ? fold(`読めなかった情報源 ${failed.length}件`, dataTable(['情報源', '理由', '最後に読めた日時'], failed.map(row => [`${row.topic} ${row.url}`, row.reason, row.last_read_at ? observedAt(row.last_read_at) : '未取得']), { caption: '読めなかった情報源', text: [0, 1, 2], stacked: true })) : ''}`);
}

function searchTechnologySection() {
  const entries = [...technologyReviews].sort((a, b) => b.reviewedOn.localeCompare(a.reviewedOn));
  const rows = entries.map(row => fold(`${row.reviewedOn}　${row.topic}　${row.decision}`, `<p>${escape(row.implementation)}</p><p class="muted">確認方法 ${escape(row.verification)}</p><p><a href="${escape(row.source)}" target="_blank" rel="noopener noreferrer">原典を開く</a>${Number.isInteger(row.pullRequest) ? ` ・ <a href="https://github.com/daishiman/senpai-lab/pull/${row.pullRequest}">変更PRを確認</a>` : ''}</p>`)).join('');
  return `<section id="search-technology"><h2>SEO・AI検索の技術情報と適用記録</h2><p class="muted">公式情報・論文・実務研究、採用した技術、判断理由と実施した確認を時系列で確認できます。</p>${rows}</section>`;
}

function operatorActionSection(items) {
  const states = {completed: ['good','対応済み'], partial: ['warning','一部対応'], waiting: ['neutral','観測・確認待ち'], failed: ['critical','失敗'], withdrawn: ['neutral','取り下げ']};
  const cards = list(items).filter(row => object(row) && Object.hasOwn(states, row.status)).map(row => `<article class="improvement"><p class="when">${badge(...states[row.status])} <small>${escape(row.recorded_at)}</small></p><h3>${escape(row.title)}</h3><dl class="facts action-facts">${[['対応内容','detail'],['理由','reason'],['検証結果','verification'],['次の対応','next_step']].filter(([,key]) => typeof row[key] === 'string' && row[key].trim()).map(([label,key]) => `<div><dt>${label}</dt><dd>${escape(row[key])}</dd></div>`).join('')}</dl></article>`);
  return cards.length ? `<section><h2>実施した運用施策</h2><p class="muted">各作業の記録時点の状態を新しい順に表示しています。</p>${cards.join('')}</section>` : '';
}

function operatorComments(items) {
  const latest = list(items).slice(0, 3);
  if (!latest.length) return '';
  const states = {completed: ['good','対応済み'], partial: ['warning','一部対応'], waiting: ['neutral','観測・確認待ち'], failed: ['critical','失敗'], withdrawn: ['neutral','取り下げ']};
  const comment = row => `<div class="operator-comment"><p class="when">${badge(...(states[row.status] ?? ['neutral','記録あり']))}<small>${escape(observedAt(row.recorded_at))}</small></p><strong>${escape(row.title)}</strong><dl class="facts action-facts">${[['対応内容','detail'],['判断理由','reason'],['検証結果','verification'],['次の対応','next_step']].filter(([, key]) => row[key]).map(([label, key]) => `<div><dt>${label}</dt><dd>${prose(row[key])}</dd></div>`).join('')}</dl></div>`;
  const [current, ...prior] = latest;
  const previous = prior.length ? fold('以前の対応記録（記録時点の状態）', prior.map(comment).join('')) : '';
  return `<div class="action-records"><h4>対応記録</h4>${comment(current)}${previous}</div>`;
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
    const measured = effect && !effect.reference && finite(effect.difference) ? (effect.difference > 0 ? 'good' : effect.difference < 0 ? 'critical' : 'neutral') : cited;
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
      ${after.length ? `<details class="table-view"><summary>具体的な変更内容（変更後・変更前）</summary>${row.place ? `<p class="muted">変えた箇所 <code>${escape(row.place)}</code>（この1文だけ）</p>` : ''}<h4>変更後</h4>${changedText(after)}<h4>変更前</h4>${before.length ? changedText(before) : '<p class="muted">記録なし</p>'}</details>` : ''}${reviewControl('improvements', improvementKey(row), target)}</article>`;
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
    ['管理画面への同期', badge('good', '成功'), syncedAt(snapshot.updated_at) ?? snapshot.updated_at ?? ''],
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
  // 両方の集計期間が基準日以降になれば、除外の注記は不要。除外日が不明な旧集計には残す。
  function relevantStart(scope) {
    const hasExclusion = period => !period || list(period.excluded_days).length > 0;
    return hasExclusion(scope?.collection) || hasExclusion(scope?.previous_collection) ? scope?.comparison_start : null;
  }
  const gaStart = relevantStart(snapshot?.scopes?.ga4);
  const searchStart = relevantStart(snapshot?.scopes?.overall);
  const searchNote = date(searchStart) ? `<details class="admin-comparison"><summary>検索の表示・クリックの比較基準日 ${escape(searchStart)}</summary><p>それより前の表示回数には、自分の自動検索による表示が混ざっています。日別の推移には残し、7日間の合計と改善の判断からは外しています。</p></details>` : '';
  return searchNote + (date(gaStart) ? `<details class="admin-comparison"><summary>GA4の訪問・クリックの比較基準日 ${escape(gaStart)}（今期${list(snapshot.scopes.ga4.collection?.excluded_days).length}日・前期${list(snapshot.scopes.ga4.previous_collection?.excluded_days).length}日を除外）</summary><p>それ以前の本人検証を含む集計は成果に含めていません。検索クリックはSearch Consoleの集計で、検索者単位の除外はできません。</p></details>` : '');
}

function dashboardHeader(snapshot, view, message) {
  const currentPage = ADMIN_PAGES.find(page => page.id === view) ?? ADMIN_PAGES[0];
  const update = snapshot?.updated_at ? new Date(snapshot.updated_at) : null;
  const contactView = ['contacts', 'people', 'estimates'].includes(view);
  const updatedLabel = contactView ? '' : syncedAt(snapshot?.updated_at) ?? '同期待ち';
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
    tile('検索表示', searchScope, rows => searchTotal(rows, 0), recent('impressions')),
    tile('検索クリック', searchScope, rows => searchTotal(rows, 1), recent('clicks')),
  ];
  const waiting = list(snapshot.insights?.owner_interviews).filter(row => row.status === 'pending').length;
  const cycle = snapshot.insights?.aio?.cycle ?? {};
  // 本人ヒアリングは台帳にも載るため、検索・AIの操作だけを別に数える。
  const operations = list(cycle.open_items?.open).filter(row => row.owner === 'owner' && !String(row.key).startsWith('interview:')).length;
  const manual = list(cycle.open_items?.open).filter(row => row.owner === 'manual').length;
  const { task } = aiCheck(snapshot.insights?.aio?.bing_webmaster?.ai_performance);
  const owner = [waiting ? `<a href="/admin/analytics/?view=actions#owner-interviews">本人ヒアリング ${number(waiting)}件が確認待ちです →</a>` : '',
    task ? `<a href="/admin/analytics/?view=aio#bing-ai">${escape(task)} →</a>` : '',
    operations ? `<a href="/admin/analytics/?view=search#open-items">検索・改善を進めるための操作 ${number(operations)}件 →</a>` : '',
    manual ? `<a href="/admin/analytics/?view=search#open-items">手動で確認できる改善候補 ${number(manual)}件 →</a>` : ''].filter(Boolean).join('<br>') || (cycle.open_items ? '必要な操作はありません' : '');
  const results = `<section id="latest-results" class="page-summary"><div class="panel-top"><h2>改善の候補と、次にすること</h2><a href="/admin/analytics/?view=search#search-improvement">判断の記録を見る →</a></div>${officialBoard(cycle)}${resultFacts(cycle, owner)}</section>`;
  const drop = rankDropAction(snapshot.scopes.queries?.organic_check?.drops, recs);
  const priority = `<section class="overview-priority"><div class="panel-top"><h2>優先して取り組むこと</h2><a href="${drop?.href ?? '/admin/analytics/?view=actions'}">${drop?.title ?? '施策をすべて見る'} →</a></div>${hero(recs, notes, drop)}</section>`;
  const focus = `<section class="overview-focus"><div class="panel-top"><h2>直近7日の成果</h2><a href="/admin/analytics/?view=trend">過去の推移を見る →</a></div><p class="muted overview-period">前の7日と比較・小さな線は28日の推移${gaScope ? `・訪問 ${shortDate(gaScope.end)}まで（GA4）` : ''}${searchScope ? `・検索 ${shortDate(searchScope.end)}まで（Search Console）` : ''}</p><div class="tiles">${tiles.join('')}</div>${comparisonNotice(snapshot)}</section>`;
  const regions = searchObservations(snapshot.scopes.queries?.organic_check).groups.length
    ? '<a href="/admin/analytics/?view=search#area-focus">地域別の検索順位を見る →</a>' : '';
  const shortcuts = `<nav class="admin-quicklinks" aria-label="管理画面のショートカット">${regions}<a href="/admin/analytics/?view=youtube">YouTube収録管理　業種・職種から台本を探す →</a></nav>`;
  return `${shortcuts}${focus}${results}${compactContactSummary(contacts)}${priority}${visitorSummary(snapshot.insights?.audience, catalog)}${publishedPagesSummary(publicRows, gaScope)}`;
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
  return `<section class="contact-action"><h2>受信した連絡への対応</h2><p>記録された新規連絡 ${number(count)}件・対応中 ${number(inProgress)}件${pending.length ? `・判定保留案件 ${number(pending.length)}件` : ''}</p><p class="muted">問い合わせDBの現在の対応状況（全期間）です。</p>${links ? `<ul>${links}</ul>` : ''}${pendingList ? fold(`判定保留案件を確認する（${number(pending.length)}件）`, `<ul>${pendingList}</ul>`) : ''}</section>`;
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
    const date = addDays(end,index+1-length);
    return byDay.get(date)??{date,failed_runs:null};
  });
  const latest = monitoring.latest;
  const states = {ok:'正常',fail:'失敗',warning:'注意',pending:'設定・確認待ち',running:'実行中'};
  return `<section><h2>監視の履歴</h2><p class="muted">記録された各日の点検回数と、失敗が含まれた点検回数です。</p>${lineChart({title:'1日に失敗が含まれた点検回数',days:recent.map(row=>row.date),values:recent.map(row=>finite(row.failed_runs)?row.failed_runs:null),note:'直近28日・未点検日は空欄',showReference:false,better:'lower'})}${latest ? `<h3 id="latest-monitor">直近の点検 ${escape(latest.checked_at?.slice(0,16).replace('T',' '))}</h3>${dataTable(['点検対象','状態','結果'],list(latest.checks).map(item=>[item.label,states[item.status]??item.status,item.detail]), {text:[1,2],caption:'直近の点検の結果'})}${operatorComments(operations)}${review}` : ''}<details class="more history-records"><summary>過去の監視記録（${days.length}日）</summary>${dataTable(['日付','点検回数','失敗あり','注意あり','確認待ち'],days.slice().reverse().map(row=>[row.date,number(row.runs),number(row.failed_runs),number(row.warning_runs),number(row.pending_runs)]),{caption:'過去の監視記録（日別）'})}</details></section>`;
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
  if (view === 'estimates') {
    return renderAdminShell({
      ...dashboardHeader(input, view, message), emailLogin, reviews,
      body: renderEstimates(additional.estimates, params),
    });
  }
  const insights = object(snapshot.insights) ? snapshot.insights : {};
  const trend = object(snapshot.trend) ? snapshot.trend : {};
  const recs = list(insights.recommendations).filter(object);
  // 週次分析の入力と今の集計が異なる場合は、個々の提案も含めて現在の施策から外す。
  const ai = object(insights.ai) ? insights.ai : {};
  const notes = !ai.reference_only && ai.status === 'generated' && object(ai.actions) ? ai.actions : {};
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
  const actionReview = rec => {
    if (!['manual', 'semi'].includes(rec.automation) || rec.waiting ||
        typeof rec.review_revision !== 'string' || !rec.review_revision.trim()) return '';
    const kind = actionReviewKind(rec);
    const matches = (reviews?.groups?.[kind] ?? []).filter(item => item.key === rec.id);
    // 一覧からの除外は種類とID単位。複数版があれば全件を元の確認待ちに残す。
    if (matches.length !== 1) return '';
    const [item] = matches;
    if (item.kind !== kind || item.active !== true || item.resolution || item.revision !== rec.review_revision) return '';
    return review(kind, rec.id, anchor(rec.id));
  };
  const records = recordsByRecommendation(list(insights.improvements).filter(object));
  const operatorRecords = recordsByRecommendation(list(insights.operator_actions).filter(object));
  let body;
  switch (view) {
    case 'trend': body = trendPage({ ...trend, search_comparison_start: scopes.overall?.comparison_start }, params); break;
    case 'traffic':
      body = `<nav class="admin-quicklinks" aria-label="閲覧分析の内容"><a href="#traffic-overview">直近7日の増減</a>${additional.hourlyTraffic ? '<a href="#hourly-traffic">ページ閲覧速報（暫定）</a>' : ''}${gaScope || publicRows.length ? '<a href="#traffic-details">ページ・流入の詳しい記録</a>' : ''}</nav>` + trafficOverview(gaScope, catalog) + (additional.hourlyTraffic ? renderHourlyTraffic(additional.hourlyTraffic, catalog) : '') + (gaScope || publicRows.length ? `<section id="traffic-details" class="traffic-details"><h2>ページ・流入の詳しい記録</h2>
        <details class="more analytics-disclosure"><summary>ページ別の変化と関連情報を見る</summary>${traffic(gaScope ? snapshot.traffic ?? [] : [], publicRows, catalog, gaScope)}</details>
        ${gaScope ? `<details class="more analytics-disclosure"><summary>Google Analyticsの集計表を見る</summary>${ga(gaScope)}</details>` : ''}</section>` : '');
      break;
    case 'reach': body = renderReachSummary(cases, snapshot); break;
    case 'destinations': body = destinationsPage(scopes.ga4, catalog); break;
    case 'search': body = searchPage(snapshot, object(insights.aio) ? insights.aio : {}, recs, cases, catalog, params); break;
    case 'aio': body = aioPage(snapshot, object(insights.aio) ? insights.aio : {}, recs, cases, catalog, params, additional.aiChecks); break;
    case 'audience': body = visitorDetails(insights.audience, catalog, params) + snsReaction(gaScope) + audienceBreakdown(gaScope) + trendPage(trend, params, 'audience', review) + audienceActions(recs, notes, records, actionReview, operatorRecords); break;
    case 'contacts': body = renderContactPage(contacts, review, cases) + (contacts?.view==='contacts' && contacts.connected && !contacts.error ? renderCaseSummary(cases, { compact: true }) : '') + (contacts?.view==='contact_detail'?renderCasePanel(cases):''); break;
    case 'people': body = renderPeoplePage(contacts, review); break;
    case 'actions': {
      const interviews = interviewSection(insights.owner_interviews, review);
      const waitingForOwner = list(insights.owner_interviews).some(row => row.status === 'pending');
      body = contactAction(contacts, cases) + actionEvidence(snapshot, contacts, cases) + actions(recs, ai, notes, records, actionReview, operatorRecords, scopes.queries?.organic_check?.drops);
      body = waitingForOwner ? interviews + body : body + interviews;
      break;
    }
    case 'essence': body = essenceSection(object(insights.essence) ? insights.essence : {}, list(insights.readings).filter(object)); break;
    case 'journey': body = renderContentJourney(journey, scopes.ga4); break;
    case 'improvements': {
      const history = additional.improvementRecords
        ? renderImprovementRecords(additional.improvementRecords, params.get('page'), params.get('head'))
        : '';
      body = renderPageChanges(insights.page_changes) + operatorActionSection(insights.operator_actions) + history
        + improvementSection(list(insights.improvements).filter(object), recs, review)
        + practiceUpdatesSection(insights.aio?.cycle?.search_practices)
        + searchTechnologySection();
      break;
    }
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
  return `<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex,nofollow"><link rel="icon" href="/favicon.ico"><link rel="icon" type="image/svg+xml" href="${brandMark}"><title>${escape(title)} | ${escape(site.brand)}</title><style>
:root{color-scheme:light;--page:${theme.page};--surface:${theme.surface};--alt:${theme.surfaceAlt};--ink:${theme.text};--muted:${theme.muted};--accent:${theme.accent};--accent-hover:${theme.accentHover};--on-accent:${theme.accentText};--border:${theme.border};--warning:${theme.warning};--danger:${theme.danger};--block-line:color-mix(in srgb,var(--accent) 16%,var(--border));--head-face:color-mix(in srgb,${theme.wash} 44%,var(--surface));--shadow-rest:0 1px 2px #12302c1a,0 .6rem 1.6rem -.5rem #12302c33}.admin-brand{display:flex;align-items:center;gap:8px}.admin-logo-text{width:auto;height:1.25rem;translate:0 5.5%}.admin-brand span{font-size:.875rem;font-weight:500;color:var(--muted)}*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:64px}body{margin:0;font-family:system-ui,-apple-system,"Hiragino Sans",Meiryo,sans-serif;background:var(--page);color:var(--ink);line-height:1.6}header{background:var(--surface);border-bottom:1px solid var(--border)}header nav{max-width:1120px;margin:auto;padding:14px clamp(16px,4vw,32px);display:flex;align-items:center;justify-content:space-between;gap:16px}a{color:var(--accent);text-underline-offset:.2em}a:focus-visible{outline:3px solid var(--accent);outline-offset:3px}main{max-width:1120px;margin:auto;padding:clamp(16px,4vw,32px)}h1,h2,h3,h4{line-height:1.35;margin:0 0 12px;word-break:auto-phrase}h1{font-size:clamp(28px,5vw,38px)}h2{font-size:23px}h3{font-size:17px}h4{font-size:15px;margin-top:16px}${workspace ? '' : signedOutStyles}section section{margin:24px 0}.muted,small{color:var(--muted)}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(210px,100%),1fr));gap:12px;margin:16px 0}.metric{padding:16px;display:grid;gap:3px}.metric strong{font-size:32px;line-height:1.2;font-variant-numeric:tabular-nums}.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;min-width:300px}th,td{text-align:left;border-bottom:1px solid var(--border);padding:10px;overflow-wrap:anywhere}thead th{background:var(--alt)}tbody th{font-weight:normal}.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}footer{padding:12px 0;font-size:14px}
.hero{margin-top:16px;padding:18px;border-radius:14px;border:2px solid var(--accent);background:var(--surface)}.hero-label{margin:0 0 8px;font-size:.875rem;font-weight:700;color:var(--accent);letter-spacing:.04em}.hero-body{display:grid;grid-template-columns:auto 1fr;gap:16px;align-items:start}.hero h3{font-size:20px}.hero p{margin:6px 0}
.priority{display:grid;justify-items:center;min-width:64px;padding:8px;border-radius:12px;background:var(--alt)}.priority strong{font-size:30px;line-height:1;font-variant-numeric:tabular-nums}
.next-step{display:grid;gap:2px;padding:10px 12px}.open-actions{list-style:none;margin:0;padding:0}.open-actions li{border-top:1px solid var(--border);padding-block:14px;overflow-wrap:anywhere}.open-actions p{margin:6px 0 0}.open-actions .next-step{margin-top:10px}
.next-step strong{font-size:.875rem}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 8px;padding:0;list-style:none}.chip{display:inline-block;padding:2px 10px;border:1px solid var(--border);border-radius:999px;font-size:.875rem;background:var(--surface)}
.journey-pages{display:grid;gap:8px}.journey-page{border:1px solid var(--border);border-radius:8px;padding:8px 12px}.journey-page summary{cursor:pointer;line-height:1.6;padding-block:6px}.journey-edges{list-style:none;padding:0;margin:8px 0}.journey-edges li{border-top:1px solid var(--border);padding:9px 0;overflow-wrap:anywhere}.journey-edges small{display:block}.journey-edges .muted{font-size:.875rem}.actions{display:grid;grid-template-columns:minmax(0,1fr);gap:16px;margin-top:16px}.action{min-width:0;padding:clamp(14px,2vw,24px);border:1px solid var(--border);border-radius:12px;background:var(--surface);display:grid;gap:12px;align-content:start}.action-head{display:grid;grid-template-columns:auto minmax(0,1fr);gap:12px;align-items:start}.action-head h3{font-size:clamp(17px,2vw,21px);margin:0 0 8px}.action-head .priority{padding:7px;min-width:46px;border-radius:8px}.action-head .priority strong{font-size:24px}.action-head .chips{margin:0}.fact-points{margin:0;padding-inline-start:1.25em}.fact-points li+li{margin-top:4px}.action-details{border-top:1px solid var(--border);padding-top:8px}.action-details>summary{cursor:pointer;color:var(--accent);font-weight:650;min-height:36px;line-height:1.6;padding-block:5px}.action-details[open]>summary{margin-bottom:8px}.action-details .action-records{margin-top:12px}@media(max-width:620px){.action-head{gap:8px}}
.ai-note{margin-top:4px;padding:12px 14px;border:1.5px dashed var(--accent);border-radius:12px;background:color-mix(in srgb,var(--accent) 5%,var(--surface))}.ai-label{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:0 0 8px;font-size:.875rem;font-weight:700}.ai-label small{font-weight:normal}.ai-mark{display:inline-grid;place-items:center;padding:0 6px;height:20px;border-radius:6px;background:var(--accent);color:var(--on-accent);font-size:.875rem;letter-spacing:.05em}.ai-summary{margin:12px 0}.ai-pending{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.more{margin-top:14px}.more>summary{cursor:pointer;color:var(--accent);font-weight:700}
.split{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(380px,100%),1fr));gap:24px}.split>div{min-width:0}main>section>h3,.split h3{margin-top:20px}
.timeline{list-style:none;margin:0;padding:0 0 0 16px;border-left:2px solid var(--border);display:grid;gap:16px}.timeline li{position:relative}.timeline li::before{content:"";position:absolute;left:-23px;top:8px;width:12px;height:12px;border-radius:50%;background:var(--surface);border:2px solid var(--accent)}.when{margin:0 0 4px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.core{margin:8px 0;padding:10px 14px;font-weight:700}.core small{display:block;font-weight:normal}
.essence ul:not(.chips){padding-left:1.2em;margin:0}
.improvement{padding:14px 0;border-bottom:1px solid var(--border)}.improvement code{font-size:.875rem;overflow-wrap:anywhere}.steps{list-style:none;margin:8px 0;padding:0;display:grid;gap:6px}.steps li{display:grid;grid-template-columns:minmax(0,8.5em) minmax(0,1fr);gap:8px;justify-items:start;align-items:start;padding:8px 0;border-bottom:1px solid var(--border)}.steps small{overflow-wrap:anywhere}
.effect{display:flex;flex-wrap:wrap;gap:8px;align-items:baseline;font-variant-numeric:tabular-nums}.effect strong{font-size:20px}.effect small{flex-basis:100%}
.source-facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(220px,100%),1fr));gap:8px;margin:12px 0}.source-facts div{padding:8px 12px}.source-facts dt{font-size:.875rem;font-weight:700;color:var(--muted)}.source-facts dd{margin:0;font-size:14px;overflow-wrap:anywhere}
.action-records{border-top:1px solid var(--border);padding-top:10px}.action-records h4{margin:0 0 6px;font-size:14px}.action-records ol{list-style:none;margin:0;padding:0;display:grid;gap:8px}.action-records li{padding:8px 10px;border:1px solid var(--border);border-radius:10px}.action-records p{margin:0}.record-facts dd{word-break:auto-phrase}
.improvement .table-view h4{margin:12px 0 4px;font-size:14px;color:var(--muted)}
.action:target,.improvement:has(>.when:target){outline:3px solid var(--accent);outline-offset:4px;border-radius:12px}
.status-list dd{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.status-list small{flex-basis:100%}
.coverage{list-style:none;margin:0;padding:0;display:grid;gap:8px}.coverage li{display:grid;grid-template-columns:8em 1fr 4em;gap:10px;align-items:center}
@media (max-width:520px){.hero-body{grid-template-columns:1fr}}
${chartStyles}
${workspace ? tableSortStyles + regionalStyles : ''}
${workspace ? `${adminLayoutStyles}\n${reviewStyles}\n${historyStyles}\n${analyticsPageStyles}\n${visitorStyles}\n${contactStyles}\n${caseStyles}\n${discoveryStyles}\n${areaStyles}\n${resultStyles}\n\n${estimateStyles}\n${adminReadingStyles}\n${readingStyles}` : ''}
</style></head><body>${workspace ? body : `<header><nav><strong class="admin-brand">${brandLogo}<span>管理者画面</span></strong><a href="/">HPへ戻る</a></nav></header><main>${body}</main>`}${workspace ? `<script>${tableSortScript}</script>` : ''}</body></html>`;
}
