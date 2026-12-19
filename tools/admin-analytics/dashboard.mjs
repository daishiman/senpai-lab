import theme from '../../site/src/data/theme.json' with { type: 'json' };
import interest from '../../site/src/data/interest.json' with { type: 'json' };
import { badge, change, chartStyles, dataTable, escape, finite, lineChart, meter, number, rankedBars, rate, shortDate, statTile } from './charts.mjs';
import { ADMIN_PAGES, renderAdminShell, adminLayoutStyles } from './layout.mjs';
import { trendPage, historyStyles } from './history-panel.mjs';
import { trafficOverview, searchOverview, searchTotal, destinationsPage, audienceBreakdown, analyticsPageStyles, pageName } from './analytics-pages.mjs';
import { renderCaseSummary, renderCasePanel, caseStyles, renderReachSummary } from './case-pages.mjs';
import { renderContactPage, renderPeoplePage, contactStyles } from './contact-pages.mjs';
import { renderOperationHistory } from './operation-history.mjs';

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
  'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
};

export function response(body, status = 200, extra = {}) {
  return new Response(body, { status, headers: { ...headers, ...extra } });
}

const object = value => value && typeof value === 'object' && !Array.isArray(value);
const date = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value);
const list = value => Array.isArray(value) ? value : [];
const dayCount = list => 7 - list.length;
const views = pages => Object.values(pages ?? {}).reduce((sum, page) => sum + page.views, 0);
const total = searchTotal;
const ratio = (part, whole) => finite(part) && finite(whole) && whole > 0 ? part / whole : null;
const points = value => finite(value) ? `${change(Math.round(value * 1000) / 10)}pt` : '—';

// 状態は記録ごとに文言だけ変え、色と記号は「良い・注意・問題」の段階でそろえる。
const TONE = { updated: 'good', submitted: 'good', pending: 'warning', awaiting_push: 'warning', skipped: 'neutral', rejected: 'serious', failed: 'critical' };
const READING = { updated: '公開済み', pending: '確認待ち', skipped: '見送り', rejected: '評価で差し戻し', failed: '停止' };
const IMPROVEMENT = { updated: '反映済み', pending: '確認待ち', skipped: '見送り', rejected: '評価で差し戻し', failed: '失敗' };
const RELEASE = { submitted: '公開処理済み', awaiting_push: '送信待ち', pending: '保留中', failed: '失敗' };
const AUTOMATION = { auto: 'good', semi: 'warning', manual: 'serious' };
const EFFORT = { small: '工数 小', medium: '工数 中', large: '工数 大' };
const state = (status, labels) => badge(TONE[status] ?? 'neutral', labels[status] ?? '記録なし');

function table(title, columns, rows, level = 3) {
  return `<section class="analytics-table-group"><h${level}>${escape(title)}</h${level}>${dataTable(columns, rows)}</section>`;
}

function groupedTables(groups, level, emptyLabel = '取得済みの行がない項目') {
  const tables = groups.filter(([, , rows]) => rows.length);
  const missing = groups.filter(([, , rows]) => !rows.length).map(([title]) => title);
  return `${tables.length ? `<div class="analytics-table-stack">${tables.map(([title, columns, rows]) => table(title, columns, rows, level)).join('')}</div>` : ''}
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
  return `<p class="muted">終了日 ${escape(scope.end)}・直近7日（${dayCount(scope.missing)}/7日取得）・前の7日（${dayCount(scope.previous_missing)}/7日取得）</p>${scope.missing.length || scope.previous_missing.length ? '<p role="status" class="notice">取得が完了していない日を含みます。欠けた日数は集計に含めていません。</p>' : ''}${scope.no_data?.length || scope.previous_no_data?.length ? `<p class="muted">データ行がない日：直近${number(scope.no_data?.length ?? 0)}日・前期${number(scope.previous_no_data?.length ?? 0)}日。期間比較待ちです。</p>` : ''}`;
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
  const label = labels[code] ?? (code.startsWith(interest.articleSectionPrefix) ? `記事の第${code.slice(interest.articleSectionPrefix.length)}節` : code);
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

function querySearch(scope) {
  const compare = !scope.missing.length && !scope.previous_missing.length;
  const rows = Object.entries(scope.current).flatMap(([path, terms]) => Object.entries(terms).map(([query, counts]) => {
    const old = scope.previous[path]?.[query];
    return [path, query, counts, compare && old ? counts[1] - old[1] : null];
  })).sort((a, b) => b[2][1] - a[2][1] || b[2][0] - a[2][0]).slice(0, 50);
  return `<section id="search-queries"><h2>検索語と訪問先</h2>${period(scope)}${table('Google検索で使われた語句', ['検索語・ページ', '表示', 'クリック', 'クリック率', '前期比クリック'], rows.map(([path, query, counts, delta]) => [`${query} / ${path}`, number(counts[0]), number(counts[1]), rate(counts[0] ? counts[1] / counts[0] : null), change(delta)]))}<p class="muted">匿名化された語句と取得上限外の行を含みません。前期比は両期間で取得された語句を対象とします。</p></section>`;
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

function trafficPageCard(page, groups, hasRelatedRecords) {
  const name = pageName(page.path);
  const recordedCount = groups.filter(([, , rows]) => rows.length).length;
  const details = recordedCount
    ? `<details class="traffic-records"><summary>関連情報を見る <span>${recordedCount}項目</span></summary><div class="traffic-records-content">${groupedTables(groups, 5, '取得・記録済みの行がない項目')}</div></details>`
    : hasRelatedRecords ? '<p class="traffic-records-empty">取得・記録済みの関連情報なし</p>' : '';
  return `<article class="traffic-page">
    <div class="traffic-page-row"><div class="traffic-page-label"><h4>${escape(name ?? page.path)}</h4>${name ? `<p class="traffic-path">${escape(page.path)}</p>` : ''}</div>
    <dl class="traffic-metrics">${trafficMetric('閲覧', page.views, '回')}${trafficMetric('前期比', page.change, '回', true)}${trafficMetric('平均アクティブ時間', page.seconds_per_view, '秒')}</dl></div>
    ${details}</article>`;
}

function traffic(pages) {
  const cards = list(pages).slice(0, 15).map(page => ({ page, groups: trafficGroups(page) }));
  const hasRelatedRecords = cards.some(({ groups }) => groups.some(([, , rows]) => rows.length));
  const unavailable = cards.length && !hasRelatedRecords
    ? '<p class="data-empty data-empty-group"><strong>各ページの関連記録</strong><span>流入元・検索語・本文の反応・期間中の編集記録の取得・記録済みの行がありません。</span></p>' : '';
  return `<section id="traffic" class="analytics-detail-panel"><h3>閲覧の増減と関連する情報</h3>
    <p class="muted">流入元・検索語・本文の反応をページごとに比較します。各集計の対象日と計測条件は異なります。因果関係は追加検証が必要です。</p>
    ${cards.length ? `<div class="traffic-list">${cards.map(({ page, groups }) => trafficPageCard(page, groups, hasRelatedRecords)).join('')}</div>${unavailable}`
      : '<p class="data-empty">集計を待っています。</p>'}</section>`;
}

function search(scope, title, id) {
  return `<section id="${id}"><h2>${title}</h2>${period(scope)}${dayCount(scope.missing) && !finite(total(scope.current,0)) ? '<p class="notice">取得済み・データ行なし。表示回数やクリック数は未確定です。</p>' : ''}<div class="metrics">${metric('表示回数（取得行合計）', total(scope.current, 0), total(scope.previous, 0), scope)}${metric('クリック数（取得行合計）', total(scope.current, 1), total(scope.previous, 1), scope)}</div>
    ${table('ページ別の検索結果', ['ページ', '表示回数', 'クリック数', 'クリック率'], sorted(scope.current, item => item[0]).map(([path, counts]) => [path, number(counts[0]), number(counts[1]), rate(counts[0] ? counts[1] / counts[0] : null)]))}
    <p class="muted">検索全体と生成AI面には重複があります。取得行の合計です。</p></section>`;
}

// ---- 用途別画面の共通描画 ----

function tile(label, scope, read, spark) {
  if (!scope) return statTile({ label, value: null, note: '未接続' });
  checkScope(scope);
  const value = dayCount(scope.missing) ? read(scope.current) : null;
  const previous = dayCount(scope.previous_missing) ? read(scope.previous) : null;
  const comparable = !scope.missing.length && !scope.previous_missing.length && !scope.no_data?.length && !scope.previous_no_data?.length && finite(value) && finite(previous);
  const note = comparable ? '' : dayCount(scope.missing) && !finite(value) ? '取得済み・データ行なし' : `${dayCount(scope.missing)}/7日取得・比較待ち`;
  return statTile({ label, value, previous, comparable, spark, note });
}

function series(trend, key) {
  const values = list(trend[key]);
  return list(trend.days).map((_, index) => finite(values[index]) ? values[index] : null);
}

const anchor = id => typeof id === 'string' && /^[a-z0-9-]+$/i.test(id) ? `action-${id}` : null;

function aiNote(note) {
  return `<aside class="ai-note"><p class="ai-label"><span class="ai-mark" aria-hidden="true">AI</span>AIの見立て（推論・未検証）</p><dl class="facts">${
    [['見立て', note.analysis], ['検証したい仮説', note.hypothesis], ['最初の一歩', note.first_step], ['注意点', note.risk]]
      .filter(([, value]) => value).map(([label, value]) => `<div><dt>${label}</dt><dd>${escape(value)}</dd></div>`).join('')}</dl></aside>`;
}

function actionCard(rec, note, rankNumber) {
  const id = anchor(rec.id);
  return `<article class="action"${id ? ` id="${id}"` : ''}>
    <div class="action-head"><span class="priority"><strong>${number(rankNumber)}</strong><small>優先順</small></span><span class="muted">${escape(rec.priority_reason ?? '観測された課題から順に確認')}</span></div>
    <p class="chips"><span class="chip">${escape(rec.area_label)}</span>${badge(AUTOMATION[rec.automation] ?? 'neutral', rec.automation_label ?? '対応方法 不明')}<span class="chip">${escape(EFFORT[rec.effort] ?? '工数 不明')}</span></p>
    <h3>${escape(rec.title)}</h3>
    <dl class="facts"><div><dt>なぜ</dt><dd>${escape(rec.why)}</dd></div><div><dt>どう進める</dt><dd>${escape(rec.how)}</dd></div><div><dt>成果の見方</dt><dd>${escape(rec.metric)}</dd></div><div><dt>根拠（観測データ）</dt><dd>${list(rec.evidence).map(escape).join('<br>') || '—'}</dd></div></dl>
    ${note ? aiNote(note) : ''}</article>`;
}

function hero(rec, notes) {
  if (!rec) return '<div class="hero"><p class="hero-label">いま最優先の施策</p><p>現在のデータから優先すべき施策はありません。</p></div>';
  const note = notes[rec.id];
  const id = anchor(rec.id);
  return `<div class="hero"><p class="hero-label">いま最優先の施策</p><div class="hero-body"><span class="priority"><strong>1</strong><small>優先順</small></span><div>
    <p class="chips"><span class="chip">${escape(rec.area_label)}</span>${badge(AUTOMATION[rec.automation] ?? 'neutral', rec.automation_label ?? '対応方法 不明')}</p>
    <h3>${escape(rec.title)}</h3><p>${escape(rec.why)}</p>
    <p class="next-step"><strong>${note?.first_step ? '最初の一歩（AIの見立て）' : '進め方'}</strong>${escape(note?.first_step || rec.how)}</p>
    ${id ? `<a href="/admin/analytics/?view=actions#${id}">施策の詳細を見る</a>` : ''}</div></div></div>`;
}

function actions(recs, ai, notes) {
  const summary = ai.status === 'generated'
    ? `<aside class="ai-note ai-summary"><p class="ai-label"><span class="ai-mark" aria-hidden="true">AI</span>AIの見立て（推論・未検証）${ai.end ? `<small>分析日 ${escape(ai.end)}</small>` : ''}</p><p>${escape(ai.summary)}</p><p class="next-step"><strong>今週の重点</strong>${escape(ai.focus)}</p></aside>`
    : `<p class="ai-pending">${badge('neutral', 'AIの見立て')}${escape(ai.detail || '週次のAI分析待ち')}</p>`;
  const cards = (items, offset = 0) => items.map((rec, index) => actionCard(rec, notes[rec.id], index + 1 + offset)).join('');
  const rest = recs.slice(3);
  return `<section id="actions"><h2>次の施策</h2><p class="muted">観測データだけから優先度を算出しています。AIの見立ては週1回の推論で、根拠には使いません。料金・サービス内容・成果の表現は自動で変更しません。</p>${summary}
    ${recs.length ? `<div class="actions">${cards(recs.slice(0, 3))}</div>` : '<p>現在のデータから優先すべき施策はありません。</p>'}
    ${rest.length ? `<details class="more"><summary>ほかの施策 ${rest.length}件</summary><div class="actions">${cards(rest, 3)}</div></details>` : ''}</section>`;
}

function aioSection(aio) {
  const questions = list(aio.questions);
  const judged = questions.filter(row => typeof row.cited === 'boolean');
  const cited = judged.filter(row => row.cited).length;
  const body = aio.end ? `${judged.length ? `<div class="aio-summary"><strong>${cited}<small>/${judged.length}問</small></strong><div><span>当サイトが引用された質問（判定できた質問のうち）</span>${meter(cited, judged.length, `引用 ${cited}/${judged.length}問`)}</div></div>` : '<p class="notice">引用の判定を待っています。</p>'}
    <p class="muted">観測日 ${escape(aio.end)}・${escape(aio.detail)}</p>
    ${questions.length ? `<ul class="aio">${questions.map(row => `<li>${row.cited === true ? badge('good', '引用あり') : row.cited === false ? badge('critical', '引用なし') : badge('neutral', '判定できず')}<div><p>${escape(row.question)}</p><small>想定ページ ${escape(row.target)}・公式URL ${number(row.official_urls)}件・${escape(row.provider ?? '—')}</small></div></li>`).join('')}</ul>` : '<p class="muted">判定できた質問がありません。</p>'}`
    : `<p>${escape(aio.detail || '初回の観測待ち')}</p>`;
  const observations = list(aio.history);
  const past = observations.length ? `<details class="more"><summary>過去の引用観測（${observations.length}回）</summary>${rankedBars(observations.slice(-8).map(row=>({label:row.date,value:row.cited,previous:null})),{unit:'問'})}${dataTable(['観測日','判定できた質問','引用あり','引用割合'],observations.slice().reverse().map(row=>[row.date,number(row.judged),number(row.cited),rate(ratio(row.cited,row.judged))]))}<p class="muted">判定できた質問の数を併記しています。</p></details>` : '';
  const visibility = object(aio.search_visibility) ? aio.search_visibility : null;
  const visibilitySection = visibility ? `<section><h3>Googleの公開・インデックス状況</h3><p class="muted">点検日 ${escape(visibility.date)}・${escape(visibility.detail)}</p><dl class="status-list"><div><dt>Googleの登録確認</dt><dd>${finite(visibility.indexed_count) ? `${number(visibility.indexed_count)} / ${number(visibility.total)}ページ` : '確認待ち'}</dd></div><div><dt>サイトマップ</dt><dd>${visibility.sitemap_registered === true ? '登録済み' : visibility.sitemap_registered === false ? '未登録' : '確認待ち'}</dd></div></dl></section>` : '<p class="muted">Googleへの登録状況は初回点検待ちです。</p>';
  const google = object(aio.google_overviews) ? aio.google_overviews : null;
  const googleRows = list(google?.observations).map(row => [row.query, row.overview_seen === true ? '表示あり' : row.overview_seen === false ? '表示なし' : '未確認',
    [row.official_link_observed === true ? '公式URLを確認' : row.official_link_observed === false && row.coverage === 'visible_portion' ? '表示範囲で未確認' : row.official_link_observed === false ? '引用なし' : '判定待ち',
      ...(row.target_page ? [row.target_page_link_observed === true ? '対象ページの出典あり' : row.target_page_link_observed === false ? '対象ページの出典なし' : '対象ページは判定待ち', row.target_page] : [])].join('・'),
    [row.opening_recommended === true ? '冒頭候補あり' : row.opening_recommended === false ? '冒頭候補なし' : '冒頭の判定待ち',
      row.first_reference_is_expected_page === true ? '先頭出典が対象ページ' : row.first_reference_is_target === true ? '先頭出典が当サイト' : row.first_reference_is_target === false ? '先頭出典は他サイト' : '先頭出典は判定待ち'].join('・'),
    list(row.references).join('、') || '—']);
  const googleSection = google ? `<section><h3>GoogleのAIによる概要（手動観測）</h3><p class="muted">観測日 ${escape(google.observed_at)}。サービスを探す検索で、冒頭本文の候補紹介と画面上の先頭出典を確認します。</p>${dataTable(['検索語','AI概要','当サイトのURL','冒頭・先頭の掲載','表示された出典'],googleRows,{text:[1,2,3,4]})}</section>` : '<p class="muted">GoogleのAI概要は手動観測待ちです。</p>';
  const serviceSearch = object(aio.service_search) ? aio.service_search : null;
  const serviceSection = serviceSearch ? `<section><h3>サービス検索のAI比較（個別観測）</h3><p class="muted">観測日 ${escape(serviceSearch.date)}。屋号を含めずサービスの相談先を検索した回答を比較します。</p>${dataTable(['質問','AI','対象ページへの直接出典','最初の掲載例'],list(serviceSearch.observations).map(row=>[row.question,row.provider,row.cited === true ? '引用あり' : row.cited === false ? '引用なし' : '未観測',row.leading_example ?? '—']),{text:[0,1,2,3]})}</section>` : '';
  return `<section id="aio"><h2>AI検索での引用（AIO）</h2>${visibilitySection}${googleSection}${serviceSection}<section><h3>生成AIへの定点質問</h3><p class="muted">同一質問と条件で観測し、対象ページへの直接引用を確認します。</p>${body}${past}</section></section>`;
}

function searchVisibilitySection(visibility) {
  const index = visibility.index;
  if (!index?.date) return '<section><h2>検索に掲載されるための公開・登録状態</h2><p class="notice">公開・登録状態の初回検査待ち</p></section>';
  const publicChecks = list(index.public_checks);
  const urls = list(index.checks);
  const published = publicChecks.find(row => row.path === '/sitemap.xml')?.published_urls;
  const registration = index.sitemap_registered === true ? '登録済み' : index.sitemap_registered === false ? '未登録' : '未確認';
  const stateLabel = index.status === 'ok' ? badge('good', '確認済み') : index.status === 'warning' ? badge('critical', '要対応') : badge('neutral', '未確認');
  return `<section id="search-availability"><h2>検索に掲載されるための公開・登録状態</h2>
    <p>${stateLabel} ${escape(index.detail)}</p><p class="muted">観測 ${escape(index.checked_at ?? index.date)}・Search Console URL検査の対象範囲${Array.isArray(published) ? `・公開サイトマップ ${published.length}ページ／公開予定 ${number(index.total)}ページ` : ''}</p>
    <div class="tiles">${statTile({label:'Google登録済みURL',value:index.indexed_count,note:`判定 ${number(index.judged_count)} / 対象 ${number(index.total)}ページ`})}<div class="tile"><span class="tile-label">サイトマップ登録</span><strong class="tile-value">${registration}</strong><span class="delta muted">Search Consoleで確認</span></div></div>
    ${publicChecks.length ? dataTable(['公開検査','状態','詳細'], publicChecks.map(row => [row.path, row.status === 'ok' ? '確認済み' : row.status === 'fail' ? '要対応' : '未確認', row.detail]), {text:[1,2]}) : '<p class="muted">公開HTTPの個別検査は未取得です。</p>'}
    ${urls.length ? `<details class="more"><summary>URLごとの検索登録状態（${urls.length}件）</summary>${dataTable(['URL','登録状態','Googleの判定'],urls.map(row=>[row.url,row.verdict === 'PASS' ? '登録済み' : ['FAIL','NEUTRAL'].includes(row.verdict) ? '未登録' : '未確認',row.coverage]),{text:[1,2]})}</details>` : ''}
    ${index.status === 'warning' ? '<p><a href="/admin/analytics/?view=actions#action-search-availability">公開・登録の改善施策を確認する →</a></p>' : ''}</section>`;
}

function independentAioSection(visibility) {
  const rows = list(visibility.independent);
  if (!rows.length) return '<section><h2>Claude Code・Codex・Grokの独立検索比較</h2><p class="notice">3AIの独立検索観測を待っています。</p></section>';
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
  return `<section id="independent-aio"><h2>Claude Code・Codex・Grokの独立検索比較</h2>
    <div class="tiles">${statTile({label:'検索・回答確認済み',value:compared.length,note:`予定 ${rows.length*providers.length}観測`})}${statTile({label:'対象ページの出典あり',value:compared.length ? compared.filter(row=>row.cited).length : null,note:`判定 ${compared.length}観測`})}</div>
    <p class="muted">質問ごとに新規会話で公開Web検索を実行した最新記録です。名称の言及は候補として推奨されたかを意味しません。AIの回答順序とGoogle検索順位は別の指標です。</p>
    ${dataTable(['質問（対応ページ）','Claude Code','Codex','Grok'],rows.map(row=>[`${row.id} ${row.question}（${row.target}）`,...providers.map(provider=>cell(row,provider))]),{text:[1,2,3]})}</section>`;
}

function publicSearchObservations(record, surface) {
  const rows = list(record?.observations);
  const [title, kind] = {
    overview: ['Google AIによる概要（実画面）','AI概要'],
    aiMode: ['Google AIモード（実画面）','AI回答'],
    chatgpt: ['ChatGPT Web検索（実画面）','AI回答'],
    google: ['Google通常検索（実画面）','確認結果数'],
    web: ['通常のWeb検索ツール観測','確認結果数'],
  }[surface];
  if (!rows.length) return `<section><h2>${title}</h2><p class="notice">観測待ち</p></section>`;
  const seen = value => value === true ? '確認あり' : value === false ? '確認範囲に表示なし' : '未確認';
  const judged = rows.filter(row => typeof row.official_link_observed === 'boolean');
  const table = dataTable(['検索語',kind,'公式URL','観測範囲・出典の例'],rows.map(row=>[`${row.query_id} ${row.query}`,kind === 'AI概要' ? seen(row.overview_seen) : kind === 'AI回答' ? seen(row.answer_seen) : number(row.displayed_source_count),seen(row.official_link_observed),row.detail ?? '']),{text:[1,2,3]});
  return `<section><h2>${title}</h2><p>公式URL確認 ${number(judged.filter(row=>row.official_link_observed).length)} / ${number(judged.length)}検索語・観測 ${rows.length}件</p><p class="muted">観測 ${escape(record.observed_at)}・${escape(record.condition)}</p>${surface === 'web' ? `<details class="more"><summary>検索語ごとの結果（${rows.length}件）</summary>${table}</details>` : table}</section>`;
}

function searchCycleSection(cycle) {
  if (!cycle?.date) return '';
  const providerNames = {claude:'Claude Code',codex:'Codex',grok:'Grok',gemini:'Gemini CLI','claude-web':'Claude Web','gemini-web':'Gemini Web','chatgpt-web':'ChatGPT Web','google-ai-mode':'Google AIモード',web:'Web検索（検索ツール）',google:'Google通常検索'};
  const providerName = value => providerNames[value] || value;
  const runs = list(cycle.runs);
  const today = runs.filter(row => row.date === cycle.date);
  const slots = list(cycle.scheduled_hours).map(hour => {
    const run = today.find(row => row.slot === hour);
    if (!run) return [`${hour}:00`,'未実施','—','—'];
    const providers = list(run.providers);
    const ai = providers.filter(row => !['web','google'].includes(row.provider));
    const web = providers.filter(row => ['web','google'].includes(row.provider));
    const counts = values => `${values.reduce((sum,row)=>sum+row.observed,0)}/${values.reduce((sum,row)=>sum+row.planned,0)}`;
    const state = run.status === 'ok' ? '取得完了' : run.status === 'running' ? '実行中' : '一部未確認';
    return [`${hour}:00`,run.active === false ? `旧条件・${state}` : state,counts(ai),counts(web)];
  });
  const byRun = runs.slice().reverse().flatMap(run=>list(run.providers).map(row=>[
    `${run.date} ${run.slot}:00`,providerName(row.provider),`${row.observed}/${row.planned}`,typeof row.hits === 'number' ? number(row.hits) : '未確認',`${run.active === false ? '旧条件 ' : ''}${row.hits === null ? '判定待ち' : ''}`
  ]));
  const observationRows = values => list(values).map(row=>[
    `${row.id} ${row.query}`,providerName(row.provider),row.target_hit ? '対象ページあり' : row.hit ? '他の公式ページあり' : '確認範囲に表示なし',
    row.kind === 'web' ? `${row.position ? `${row.position}番（取得順）` : '—'}${row.provider === 'google' && row.overview_seen ? `／AI概要 ${row.overview_hit === true ? '公式URLあり' : row.overview_hit === false ? '確認範囲になし' : '出典未確認'}` : ''}` : (row.mentioned ? '名称の言及あり' : '—'),
    list(row.history).map(item=>`${item.date.slice(5)} ${item.slot}時 ${item.target_hit ? '○' : item.hit ? '△' : 'なし'}`).join(' / ')
  ]);
  const latest = observationRows(cycle.latest);
  const legacy = observationRows(cycle.legacy_latest);
  const catalog = cycle.plan || {};
  const questionRows = list(catalog.questions);
  const webRows = list(catalog.web_queries);
  const catalogTable = values => dataTable(['検索ID','質問・検索語','実行条件'], values.map(row=>[row.id,row.text,row.fixed ? '毎回' : '入れ替え']),{text:[1,2]});
  const verification = list(cycle.verification?.results);
  const improvement = cycle.improvement || {};
  const stateLabels = {pending:'比較・利用条件待ち',updated:'反映済み',skipped:'変更見送り',rejected:'評価不合格',failed:'実行失敗',running:'実行中'};
  const metrics = object(improvement.metrics) ? improvement.metrics : {};
  const ga = metrics.ga4 || {};
  const searchValue = period => Array.isArray(period) ? period.map(v => number(v)).join(' / ') : '未確認';
  const metricRows = [];
  for (const [key,label] of [['overall','Google検索（ページ集計の表示 / クリック）'],['generativeAi','生成AI面（ページ集計の表示 / クリック）']]) {
    const m = metrics[key];
    if (m) metricRows.push([m.previous_total || m.current_total ? label : label.replace('ページ集計','トップURL集計'),searchValue(m.previous_total ?? m.previous),searchValue(m.current_total ?? m.current),`前期欠測 ${list(m.previous_missing).length}日・今期 ${list(m.missing).length}日`]);
  }
  for (const [key,label] of [['sessions','閲覧セッション'],['active_users_daily_average','1日平均アクティブユーザー'],['new_users','新規利用者']]) {
    if (object(metrics.ga4)) metricRows.push([label,number(ga.previous?.[key]),number(ga.current?.[key]),`前期欠測 ${list(ga.previous_missing).length}日・今期 ${list(ga.missing).length}日`]);
  }
  const contact = period => period?.contact_link ? `${number(period.contact_link.actions)} / ${number(period.contact_link.views)}` : '未確認';
  if (object(metrics.ga4)) metricRows.push(['トップの相談リンク（クリック / 表示）',contact(ga.previous),contact(ga.current),'取得条件に合わせた比較']);
  const failures = today.flatMap(run=>Object.entries(object(run.failures)?run.failures:{}).map(([key,value])=>[`${run.slot}:00`,providerName(key),value]));
  return `<section id="search-cycle"><h2>1日3回の検索と日次改善</h2>
  <p>明石・神戸・兵庫県でAI導入や法人研修の依頼先を探す経営者・社員を想定し、媒体ごとにAI質問8問・Web検索12語を観測します。</p>
  ${dataTable(['時刻','検索の状態','AIの確認/予定','Webの確認/予定'],slots,{text:[1,2,3]})}
  ${questionRows.length ? `<details class="more"><summary>現在のAI質問（文章・${questionRows.length}問）</summary>${catalogTable(questionRows)}</details>` : ''}
  ${webRows.length ? `<details class="more"><summary>現在のWeb検索語（短語・${webRows.length}語）</summary>${catalogTable(webRows)}</details>` : ''}
  ${verification.length ? `<details class="more"><summary>改版後の別途確認（${verification.length}件）</summary><p class="muted">${escape(cycle.verification.date)}・定期観測の集計とは別の確認です。</p>${dataTable(['媒体','質問・検索ID','公式URL'],verification.map(row=>[providerName(row.provider),row.id,row.hit === true ? '掲載あり' : row.hit === false ? '確認範囲に表示なし' : '未確認']),{text:[1,2]})}</details>` : ''}
  <p class="muted">21:30の統合改善・${escape(stateLabels[improvement.status] || '実行待ち')} ${escape(improvement.detail || '')}</p>
  ${metricRows.length ? dataTable(['統合する実測','前期間','今期間','確認範囲'],metricRows,{text:[1,2,3]}) : ''}
  ${improvement.path ? `<p>改善対象 ${escape(improvement.path)}・次の評価 ${escape(improvement.next_evaluation || '待機')}</p>` : ''}
  ${improvement.selection?.reason?.explanation ? `<p>${escape(improvement.selection.reason.explanation)}</p>` : ''}
  ${failures.length ? `<details class="more"><summary>取得できなかった条件（${failures.length}件）</summary>${dataTable(['時間帯','媒体・質問','理由'],failures,{text:[1,2]})}</details>` : ''}
  ${byRun.length ? `<details class="more"><summary>直近7日間・媒体別の掲載推移</summary>${dataTable(['日時','媒体','確認/予定','公式URL掲載','備考'],byRun,{text:[1,2,3,4]})}</details>` : ''}
  ${latest.length ? `<details class="more"><summary>検索語・AI質問ごとの掲載推移（${latest.length}件）</summary><p class="muted">○は対象ページ、△はほかの公式ページ、「なし」は取得範囲で未掲載。</p>${dataTable(['検索語・質問','媒体','最新の掲載','補足','確認した推移'],latest,{text:[1,2,3,4]})}</details>` : ''}
  ${legacy.length ? `<details class="more"><summary>旧条件の検索観測（${legacy.length}件）</summary>${dataTable(['検索語・質問','媒体','最新の掲載','補足','確認した推移'],legacy,{text:[1,2,3,4]})}</details>` : ''}
  </section>`;
}

function searchFindingsSection(findings) {
  const rows = list(findings?.items);
  if (!rows.length) return '';
  return `<section id="search-findings"><h2>検索で表示される・されない要因と改善方針</h2><p class="muted">調査 ${escape(findings.date)}・参考サイト ${escape(findings.reference)}。実測と改善仮説、公開に必要な材料を確認できます。</p>
    <div class="actions">${rows.map(row=>`<article class="action"><p class="chips">${badge(row.status === '対応必要' ? 'warning' : 'neutral', row.status)}</p><h3>${escape(row.title)}</h3><dl class="facts">
      <div><dt>観測・参考サイトとの差分</dt><dd>${escape(row.observation)}</dd></div><div><dt>要因・不足情報</dt><dd>${escape(row.gap)}</dd></div>
      <div><dt>改善の取り組み</dt><dd>${escape(row.action)}</dd></div><div><dt>確かめ方</dt><dd>${escape(row.validation)}</dd></div>
      ${row.effect ? `<div><dt>効果の判定</dt><dd>${escape(row.effect)}</dd></div>` : ''}
      <div><dt>根拠</dt><dd>${list(row.sources).map(source => typeof source === 'string' && source.startsWith('https://') ? `<a href="${escape(source)}" rel="noreferrer">${escape(source)}</a>` : escape(source)).join('<br>')}</dd></div></dl></article>`).join('')}</div></section>`;
}

function essenceSection(essence, readings) {
  const slug = value => typeof value === 'string' && /^[a-z0-9-]+$/.test(value);
  const passed = checks => {
    const values = Object.values(object(checks) ? checks : {});
    return values.length ? `評価 ${values.filter(value => value === true).length}/${values.length}項目合格` : '評価 未実施';
  };
  const timeline = readings.length ? `<ol class="timeline">${readings.map(row => `<li><p class="when">${escape(row.weekEnd)}週 ${state(row.status, READING)}</p>
    <h4>${slug(row.slug) && row.title ? `<a href="/articles/${row.slug}/">${escape(row.title)}</a>` : escape(row.title || row.detail || '記事は未作成です')}</h4>
    ${row.coreMessage ? `<blockquote class="core"><small>この記事で伝えたいこと</small>${escape(row.coreMessage)}</blockquote>` : ''}
    <p class="muted">一次情報 ${number(row.sources)}件・${passed(row.checks)}・Xの主張 ${number(list(row.signals).length)}件</p></li>`).join('')}</ol>`
    : '<p class="muted">週次記事の記録はまだありません。</p>';
  const claims = list(essence.x_claims);
  return `<section id="essence"><h2>記事と本質メッセージ</h2><div class="split">
    <div class="essence"><h3>このサイトが伝えること</h3><p>主力サービス <strong>${escape(essence.main_service ?? '—')}</strong></p>
      <h4>運用原則</h4><ul>${list(essence.principles).map(item => `<li>${escape(item)}</li>`).join('')}</ul>
      <h4>Xで語られている論点</h4><p class="muted">次の記事テーマの候補です。根拠には使いません。</p>${claims.length ? `<ul class="chips">${claims.map(item => `<li class="chip">${escape(item)}</li>`).join('')}</ul>` : '<p class="muted">まだ記録がありません。</p>'}</div>
    <div><h3>週次記事の記録</h3>${timeline}</div></div></section>`;
}

function improvementSection(items) {
  const step = (label, kind, detail) => `<li>${badge(kind, label)}${detail ? `<small>${escape(detail)}</small>` : ''}</li>`;
  const cards = items.map(row => {
    const ai = object(row.ai) ? row.ai : {};
    const effect = object(row.effect) ? row.effect : null;
    const review = ai.review_passed === true ? 'good' : ai.review_passed === false ? 'critical' : 'neutral';
    const measured = effect && finite(effect.difference) ? (effect.difference > 0 ? 'good' : effect.difference < 0 ? 'critical' : 'neutral') : 'neutral';
    const after = object(row.after) ? Object.entries(row.after) : [];
    return `<article class="improvement"><p class="when"><strong>${escape(row.period_end)}</strong> ${state(row.status, IMPROVEMENT)} <code>${escape(row.path ?? 'ページ未選定')}</code></p>
      <ol class="steps">${step('AIの提案', ai.decision ? 'good' : 'neutral', ai.reason)}${step('独立評価', review, ai.review_reason)}${step('反映', row.status === 'updated' ? 'good' : 'neutral', row.status === 'updated' ? '' : row.detail)}${step('効果測定', measured, effect ? '' : row.next_evaluation ? `${row.next_evaluation}に測定予定` : '')}</ol>
      ${effect?.scope === 'aio' ? `<p class="effect">定点質問での直接出典 ${effect.target_cited === true ? '確認済み' : effect.target_cited === false ? '未確認' : '判定待ち'}<small>${escape(effect.question_id ?? '—')}・${escape(effect.provider ?? '—')}・観測日 ${escape(effect.observation_end ?? '—')}</small></p>` : effect ? `<p class="effect">クリック率 ${rate(effect.baseline_rate)} → ${rate(effect.observed_rate)} <strong>${points(effect.difference)}</strong><small>表示 ${number(effect.views)}回・${escape(effect.observation_end ?? '—')}まで。因果関係は追加検証が必要です。</small></p>` : ''}
      ${after.length ? `<details class="table-view"><summary>反映した内容</summary><dl class="facts">${after.map(([key, value]) => `<div><dt>${escape({ title: 'タイトル', description: '説明文', cta: '行動の呼びかけ' }[key] ?? key)}</dt><dd>${escape(value)}</dd></div>`).join('')}</dl></details>` : ''}</article>`;
  }).join('');
  return `<section id="improvements"><h2>改善の記録</h2><p class="muted">AIの提案 → 独立評価 → 反映 → 効果測定の順に進みます。検索や導線の効果はクリック率、AIOは同じ質問での直接出典を確認します。</p>${cards || '<p class="muted">改善の記録はまだありません。</p>'}</section>`;
}

function systemSection(system, snapshot) {
  const collection = object(system.collection) ? system.collection : {};
  const release = object(system.release) ? system.release : {};
  const collected = collection.exit_code === 0 ? badge('good', '正常') : finite(collection.exit_code) ? badge('critical', '失敗') : badge('neutral', '記録なし');
  const synced = { 成功: badge('good', '成功'), 失敗: badge('critical', '失敗') }[collection.admin_sync] ?? badge('neutral', collection.admin_sync ?? '記録なし');
  const ai = system.ai_enabled && system.auto_reload_off_confirmed ? badge('good', '有効（定額枠の確認後に実行）') : badge('neutral', '停止中（費用条件の確認待ち）');
  const labels = { ga4: 'GA4', overall: '検索全体', generativeAi: '生成AI面', queries: '検索語' };
  const days = Object.entries(object(system.days) ? system.days : {}).map(([key, value]) => `<li><span>${escape(labels[key] ?? key)}</span>${meter(value, 7, `${labels[key] ?? key} ${value}/7日`)}<span class="num">${number(value)}/7日</span></li>`).join('');
  const rows = [
    ['日次収集', collected, collection.date ? `${collection.date}・${collection.detail ?? ''}` : ''],
    ['管理画面への同期', synced, ''],
    ['サイトの公開', state(release.status, RELEASE), release.detail ?? ''],
    ['AIの自動実行', ai, '週次記事・改善提案・施策の見立てに使います'],
    ['接続済み', badge(snapshot.configured.length ? 'good' : 'warning', snapshot.configured.length ? snapshot.configured.join('・') : '未接続'), ''],
  ];
  return `<section id="system"><h2>稼働状況</h2><dl class="status-list">${rows.map(([label, value, detail]) => `<div><dt>${label}</dt><dd>${value}${detail ? `<small>${escape(detail)}</small>` : ''}</dd></div>`).join('')}</dl>
    ${days ? `<h3>直近7日の取得日数</h3><ul class="coverage">${days}</ul>` : ''}</section>`;
}

function dashboardHeader(snapshot, view, message) {
  const currentPage = ADMIN_PAGES.find(page => page.id === view) ?? ADMIN_PAGES[0];
  const update = snapshot?.updated_at ? new Date(snapshot.updated_at) : null;
  const contactView = ['contacts', 'people'].includes(view);
  const updatedLabel = contactView ? '' : update && !Number.isNaN(update.valueOf()) ? update.toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' }) : '同期待ち';
  const stale = !update || Number.isNaN(update.valueOf()) || Date.now() - update.valueOf() > 48 * 3600 * 1000 || snapshot?.collection_failed;
  const dataMode = snapshot?.demo ? '<p class="preview-mode" role="status">表示確認用のサンプルデータ</p>' : snapshot?.local ? '<p class="local-mode" role="status">このMacに保存済みの実績と監視記録</p>' : '';
  const statusHtml = dataMode + (!contactView && (message || stale) ? `<p role="status" class="notice">${escape(message || '最新の分析データは同期待ちです。')} <a href="/admin/analytics/?view=system">稼働状況を確認</a></p>` : '');
  return { view, heading: currentPage.title ?? currentPage.label, description: currentPage.description, updatedLabel, statusHtml };
}

function compactContactSummary(contacts) {
  if (!contacts?.connected || contacts.error) return `<section><div class="panel-top"><h2>問い合わせ</h2><a href="/admin/analytics/?view=contacts">接続状況を見る →</a></div><p class="notice">${escape(contacts?.message ?? '問い合わせの集計待ち')}</p></section>`;
  const tiles = [['新規の連絡', contacts.byStatus?.new ?? 0], ['対応中', contacts.byStatus?.in_progress ?? 0], ['登録済み連絡者', contacts.totalPeople ?? 0]];
  return `<section><div class="panel-top"><h2>受信した連絡</h2><a href="/admin/analytics/?view=contacts">受信一覧へ →</a></div><div class="tiles compact-tiles">${tiles.map(([label,value])=>statTile({label,value,note:'台帳登録済み'})).join('')}</div></section>`;
}

function summaryPage(snapshot, trend, recs, notes, contacts, cases) {
  const gaScope = snapshot.configured.includes('GA4') ? snapshot.scopes.ga4 : null;
  const searchScope = snapshot.configured.includes('Search Console') ? snapshot.scopes.overall : null;
  const recent = key => series(trend, key).slice(-28);
  const tiles = [
    statTile({label:'有効相談（登録済み）',value:cases?.ready?cases.current?.valid:null,previous:cases?.ready?cases.previous?.valid:null,comparable:cases?.ready===true,note:cases?.ready? '':'台帳未接続'}),
    tile('訪問セッション', gaScope, rows => rows.sessions, recent('sessions')),
    tile('検索表示', searchScope, rows => total(rows, 0), recent('impressions')),
    tile('検索クリック', searchScope, rows => total(rows, 1), recent('clicks')),
  ];
  return `<section class="overview-focus"><div class="panel-top"><div><h2>直近7日の成果</h2><p class="muted">前の7日と比較・小さな線は28日の推移${gaScope ? `・訪問 ${shortDate(gaScope.end)}まで` : ''}${searchScope ? `・検索 ${shortDate(searchScope.end)}まで` : ''}</p></div><a href="/admin/analytics/?view=trend">過去の推移を見る →</a></div><div class="tiles">${tiles.join('')}</div></section>
  <div class="overview-next">${compactContactSummary(contacts)}<section><div class="panel-top"><h2>優先して取り組むこと</h2><a href="/admin/analytics/?view=actions">施策をすべて見る →</a></div>${hero(recs[0], notes)}</section></div>`;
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
  return `<section><h2>受信した連絡への対応</h2><p>記録された新規連絡 ${number(count)}件・対応中 ${number(inProgress)}件${pending.length ? `・判定保留案件 ${number(pending.length)}件` : ''}</p><p class="muted">問い合わせDBの現在の対応状況（全期間）です。</p>${links ? `<ul>${links}</ul>` : ''}${pendingList ? `<details class="more"><summary>判定保留案件を確認する（${number(pending.length)}件）</summary><ul>${pendingList}</ul></details>` : ''}</section>`;
}

function monitorHistory(history) {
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
  return `<section><h2>監視の履歴</h2><p class="muted">記録された各日の点検回数と、失敗が含まれた点検回数です。</p>${lineChart({title:'1日に失敗が含まれた点検回数',days:recent.map(row=>row.date),values:recent.map(row=>finite(row.failed_runs)?row.failed_runs:null),note:'直近28日・未点検日は空欄',showReference:false})}${latest ? `<h3>直近の点検 ${escape(latest.checked_at?.slice(0,16).replace('T',' '))}</h3>${dataTable(['点検対象','状態','結果'],list(latest.checks).map(item=>[item.label,states[item.status]??item.status,item.detail]), {text:[1,2]})}` : ''}<details class="more history-records"><summary>過去の監視記録（${days.length}日）</summary>${dataTable(['日付','点検回数','失敗あり','注意あり','確認待ち'],days.slice().reverse().map(row=>[row.date,number(row.runs),number(row.failed_runs),number(row.warning_runs),number(row.pending_runs)]))}</details></section>`;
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

export function adminDashboard(input, params = new URLSearchParams(), contacts = null, message = '', cases = null, operations = null, emailLogin = false) {
  const snapshot = input ?? { version: 1, origin: 'https://senpai-lab.com', configured: [], scopes: {} };
  if (!validAnalyticsSnapshot(snapshot)) throw new Error('集計形式が不正');
  const requested = params.get('view');
  const view = ADMIN_PAGES.some(page => page.id === requested) ? requested : 'overview';
  const insights = object(snapshot.insights) ? snapshot.insights : {};
  const visibility = insights.aio?.visibility ?? {};
  const trend = object(snapshot.trend) ? snapshot.trend : {};
  const recs = list(insights.recommendations).filter(object);
  const ai = object(insights.ai) ? insights.ai : {};
  const notes = ai.status === 'generated' && object(ai.actions) ? ai.actions : {};
  const scopes = snapshot.scopes;
  let body;
  switch (view) {
    case 'trend': body = trendPage(trend, params); break;
    case 'traffic':
      body = trafficOverview(scopes.ga4) + (snapshot.configured.includes('GA4') && scopes.ga4 ? `<section class="traffic-details"><h2>ページ・流入の詳しい記録</h2>
        <details class="more analytics-disclosure" open><summary>ページ別の変化と関連情報を見る</summary>${traffic(snapshot.traffic ?? [])}</details>
        <details class="more analytics-disclosure"><summary>Google Analyticsの集計表を見る</summary>${ga(scopes.ga4)}</details></section>` : '');
      break;
    case 'reach': body = renderReachSummary(cases, snapshot); break;
    case 'destinations': body = destinationsPage(scopes.ga4); break;
    case 'search': body = searchCycleSection(insights.aio?.cycle) + searchVisibilitySection(visibility) + publicSearchObservations(visibility.google_results, 'google') + publicSearchObservations(visibility.web_search, 'web') + searchOverview(scopes.overall) + (scopes.queries ? querySearch(scopes.queries) : ''); break;
    case 'aio': body = searchCycleSection(insights.aio?.cycle) + searchVisibilitySection(visibility) + independentAioSection(visibility) + searchFindingsSection(visibility.findings) + publicSearchObservations(visibility.google_overviews, 'overview') + publicSearchObservations(visibility.google_ai_mode, 'aiMode') + publicSearchObservations(visibility.chatgpt_search, 'chatgpt') + aioSection(object(insights.aio) ? insights.aio : {}) + (snapshot.configured.includes('Search Console') && scopes.generativeAi ? search(scopes.generativeAi, 'Search Console（生成AI面）', 'search-ai') : ''); break;
    case 'audience': body = trendPage(trend, params, 'audience') + audienceBreakdown(scopes.ga4); break;
    case 'contacts': body = (contacts?.view==='contacts' && cases?.ready ? `<section><h2>相談案件の集計</h2><div class="tiles">${[['実受付（登録済み）', 'registered'],['有効相談','valid'],['判定保留','pending']].map(([label,key])=>statTile({label,value:cases.current?.[key],previous:cases.previous?.[key],comparable:true})).join('')}</div><details class="more"><summary>期間別の判定内訳を見る</summary>${renderCaseSummary(cases)}</details></section>` : '') + renderContactPage(contacts) + (contacts?.view==='contact_detail'?renderCasePanel(cases):''); break;
    case 'people': body = renderPeoplePage(contacts); break;
    case 'actions': body = contactAction(contacts, cases) + actions(recs, ai, notes); break;
    case 'essence': body = essenceSection(object(insights.essence) ? insights.essence : {}, list(insights.readings).filter(object)); break;
    case 'improvements': body = improvementSection(list(insights.improvements).filter(object)); break;
    case 'system': body = systemSection(object(insights.system) ? insights.system : {}, snapshot) + historyDatabaseSection(snapshot.history ?? insights.history) + renderOperationHistory(operations) + monitorHistory(snapshot.history ?? insights.history); break;
    default: body = summaryPage(snapshot, trend, recs, notes, contacts, cases);
  }
  return renderAdminShell({ ...dashboardHeader(input, view, message), body, emailLogin });
}

export function document(title, body, workspace = false) {
  return `<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>${escape(title)} | senpai-lab</title><style>
:root{color-scheme:light;--page:${theme.page};--surface:${theme.surface};--alt:${theme.surfaceAlt};--ink:${theme.text};--muted:${theme.muted};--accent:${theme.accent};--accent-hover:${theme.accentHover};--on-accent:${theme.accentText};--border:${theme.border};--warning:${theme.warning};--danger:${theme.danger}}*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:64px}body{margin:0;font-family:system-ui,-apple-system,"Hiragino Sans",Meiryo,sans-serif;background:var(--page);color:var(--ink);line-height:1.6}header{background:var(--surface);border-bottom:1px solid var(--border)}header nav{max-width:1120px;margin:auto;padding:14px clamp(16px,4vw,32px);display:flex;align-items:center;justify-content:space-between;gap:16px}a{color:var(--accent);text-underline-offset:.2em}a:focus-visible{outline:3px solid var(--accent);outline-offset:3px}main{max-width:1120px;margin:auto;padding:clamp(16px,4vw,32px)}h1,h2,h3,h4{line-height:1.35;margin:0 0 12px}h1{font-size:clamp(28px,5vw,38px)}h2{font-size:23px}h3{font-size:17px}h4{font-size:15px;margin-top:16px}main>section{background:var(--surface);padding:clamp(14px,3vw,28px);border:1px solid var(--border);border-radius:16px;margin:24px 0}section section{margin:24px 0}.muted,small{color:var(--muted)}.notice{background:var(--alt);border-left:4px solid var(--accent);padding:12px}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(210px,100%),1fr));gap:12px;margin:16px 0}.metric{border:1px solid var(--border);border-radius:12px;padding:16px;display:grid;gap:3px}.metric strong{font-size:32px;line-height:1.2;font-variant-numeric:tabular-nums}.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;min-width:300px}th,td{text-align:left;border-bottom:1px solid var(--border);padding:10px;overflow-wrap:anywhere}thead th{background:var(--alt)}tbody th{font-weight:normal}.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}footer{padding:12px 0;font-size:14px}
.hero{margin-top:16px;padding:18px;border-radius:14px;border:2px solid var(--accent);background:var(--surface)}.hero-label{margin:0 0 8px;font-size:13px;font-weight:700;color:var(--accent);letter-spacing:.04em}.hero-body{display:grid;grid-template-columns:auto 1fr;gap:16px;align-items:start}.hero h3{font-size:20px}.hero p{margin:6px 0}
.priority{display:grid;justify-items:center;min-width:64px;padding:8px;border-radius:12px;background:var(--alt)}.priority strong{font-size:30px;line-height:1;font-variant-numeric:tabular-nums}.priority small{font-size:11px}
.next-step{display:grid;gap:2px;padding:10px 12px;border-radius:10px;background:var(--alt)}.next-step strong{font-size:13px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 8px;padding:0;list-style:none}.chip{display:inline-block;padding:2px 10px;border:1px solid var(--border);border-radius:999px;font-size:13px;background:var(--surface)}
.actions{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:14px;margin-top:14px}.action{padding:16px;border:1px solid var(--border);border-radius:14px;background:var(--surface);display:grid;gap:8px;align-content:start}.action-head{display:grid;grid-template-columns:auto 1fr;gap:12px;align-items:center}
.facts{margin:0;display:grid;gap:8px}.facts div{display:grid;gap:2px}.facts dt{font-size:12px;font-weight:700;color:var(--muted)}.facts dd{margin:0;overflow-wrap:anywhere}
.ai-note{margin-top:4px;padding:12px 14px;border:1.5px dashed var(--accent);border-radius:12px;background:color-mix(in srgb,var(--accent) 5%,var(--surface))}.ai-label{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:0 0 8px;font-size:13px;font-weight:700}.ai-label small{font-weight:normal}.ai-mark{display:inline-grid;place-items:center;padding:0 6px;height:20px;border-radius:6px;background:var(--accent);color:var(--on-accent);font-size:11px;letter-spacing:.05em}.ai-summary{margin:12px 0}.ai-pending{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.more{margin-top:14px}.more>summary{cursor:pointer;color:var(--accent);font-weight:700}
.split{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(380px,100%),1fr));gap:24px}.split>div{min-width:0}main>section>h3,.split h3{margin-top:20px}
.aio-summary{display:grid;grid-template-columns:auto 1fr;gap:16px;align-items:center;padding:12px 0}.aio-summary strong{font-size:36px;line-height:1}.aio-summary strong small{font-size:15px}.aio-summary div{display:grid;gap:6px}
.aio{list-style:none;margin:0;padding:0;display:grid;gap:10px}.aio li{display:grid;justify-items:start;grid-template-columns:7.5em 1fr;gap:12px;align-items:start;padding:10px 0;border-bottom:1px solid var(--border)}.aio p{margin:0}
.timeline{list-style:none;margin:0;padding:0 0 0 16px;border-left:2px solid var(--border);display:grid;gap:16px}.timeline li{position:relative}.timeline li::before{content:"";position:absolute;left:-23px;top:8px;width:12px;height:12px;border-radius:50%;background:var(--surface);border:2px solid var(--accent)}.when{margin:0 0 4px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.core{margin:8px 0;padding:10px 14px;border-left:4px solid var(--accent);background:var(--alt);border-radius:0 10px 10px 0;font-weight:700}.core small{display:block;font-weight:normal;font-size:12px}
.essence ul:not(.chips){padding-left:1.2em;margin:0}
.improvement{padding:14px 0;border-bottom:1px solid var(--border)}.improvement code{font-size:13px;overflow-wrap:anywhere}.steps{list-style:none;margin:8px 0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(160px,100%),1fr));gap:8px}.steps li{display:grid;gap:4px;justify-items:start;align-content:start;padding:8px;border:1px solid var(--border);border-radius:10px}.steps small{font-size:12px;overflow-wrap:anywhere}
.effect{display:flex;flex-wrap:wrap;gap:8px;align-items:baseline;font-variant-numeric:tabular-nums}.effect strong{font-size:20px}.effect small{flex-basis:100%}
.status-list{margin:0;display:grid;gap:0}.status-list div{display:grid;grid-template-columns:10em 1fr;gap:12px;padding:10px 0;border-bottom:1px solid var(--border)}.status-list dt{font-weight:700}.status-list dd{margin:0;display:flex;flex-wrap:wrap;gap:8px;align-items:center}.status-list small{flex-basis:100%}
.coverage{list-style:none;margin:0;padding:0;display:grid;gap:8px}.coverage li{display:grid;grid-template-columns:8em 1fr 4em;gap:10px;align-items:center}
@media (max-width:520px){.hero-body{grid-template-columns:1fr}.aio li{grid-template-columns:1fr}.status-list div{grid-template-columns:1fr}}
${chartStyles}
${workspace ? `${adminLayoutStyles}\n${historyStyles}\n${analyticsPageStyles}\n${contactStyles}\n${caseStyles}\n.overview-next{display:grid;grid-template-columns:1fr 1.5fr;gap:16px;align-items:stretch}.overview-next>section{background:var(--surface);padding:20px;border:1px solid var(--border);border-radius:12px;min-width:0}.overview-next .tiles{grid-template-columns:repeat(auto-fit,minmax(105px,1fr));gap:8px}.overview-next .tile{padding:12px}.overview-next .tile-value{font-size:25px}.overview-next .hero{margin:8px 0 0;padding:12px;border-width:1px}.overview-next .hero-label{display:none}@media(max-width:1090px){.overview-next{grid-template-columns:1fr}.overview-next>section{padding:16px}}\n.local-mode{margin:8px 0 0;padding:6px 12px;background:var(--alt);border:1px solid var(--accent);border-radius:6px;color:var(--accent)}.preview-mode{margin:12px 0 0;padding:8px 12px;background:color-mix(in srgb,var(--warning) 8%,var(--surface));border:1px solid var(--warning);border-radius:6px;font-weight:600;color:var(--warning)}` : ''}
</style></head><body>${workspace ? body : `<header><nav><strong>senpai-lab 管理者画面</strong><a href="/">HPへ戻る</a></nav></header><main>${body}</main>`}</body></html>`;
}
