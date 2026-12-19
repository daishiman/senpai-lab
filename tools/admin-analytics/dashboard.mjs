import theme from '../../site/src/data/theme.json' with { type: 'json' };
import interest from '../../site/src/data/interest.json' with { type: 'json' };
import { badge, change, chartStyles, dataTable, escape, finite, lineChart, meter, number, rankedBars, rate, shortDate, statTile, tableView } from './charts.mjs';
import { ADMIN_PAGES, renderAdminShell, adminLayoutStyles } from './layout.mjs';
import { trendPage, historyStyles } from './history-panel.mjs';
import { trafficOverview, searchOverview, searchTotal, destinationsPage, audienceBreakdown, analyticsPageStyles } from './analytics-pages.mjs';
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

function table(title, columns, rows) {
  return `<section><h3>${escape(title)}</h3>${dataTable(columns, rows)}</section>`;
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
  return `<section id="ga4"><h2>Google Analytics</h2>${period(scope)}<div class="metrics">${metric('セッション数', recent.sessions, earlier.sessions, scope)}${metric('ページ閲覧数', views(recent.pages), views(earlier.pages), scope)}</div>
    ${table('閲覧されたページ', ['ページ', '閲覧回数', '平均アクティブ時間（秒）'], sorted(recent.pages, item => item.views).map(([path, item]) => [path, number(item.views), number(item.seconds_per_view)]))}
    ${table('流入元', ['経路', 'セッション'], sorted(recent.sources, item => item).map(([key, count]) => [key, number(count)]))}
    ${table('入口ページ', ['ページ', 'セッション'], sorted(recent.entries, item => item).map(([key, count]) => [key, number(count)]))}
    <p class="muted">ページ別流入元の取得状況 ${number(recent.attribution_days)}/7日。セッションの開始経路で集計しています。</p>
    ${table('入口ページ別の流入元', ['ページ・経路', 'セッション'], attributionRows(recent.landing_sources))}
    ${table('閲覧ページ別の流入元', ['ページ・経路', '閲覧回数'], attributionRows(recent.page_sources))}
    ${table('リンクへの反応', ['リンク', '表示', 'クリック', 'クリック率'], sorted(recent.link_rates, item => item.views).map(([key, item]) => [interestLabel(key, 'interest_view_', interest.links), number(item.views), number(item.actions), rate(item.rate)]))}
    ${table('本文の閲覧', ['セクション', '表示', '20秒以上閲覧', '割合'], sorted(recent.section_rates, item => item.views).map(([key, item]) => [interestLabel(key, 'interest_section_view_', interest.sections), number(item.views), number(item.actions), rate(item.rate)]))}</section>`;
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

function traffic(pages) {
  return `<section id="traffic"><h2>閲覧の増減と関連する情報</h2><p class="muted">流入元・検索語・本文の反応をページごとに比較します。因果関係は追加検証が必要です。各集計の対象日と計測条件は異なります。</p>${pages.length ? pages.slice(0, 15).map(page => `<section><h3>${escape(page.path)}</h3><p>閲覧 ${number(page.views)}回・前期比 ${change(page.change)}回・平均アクティブ時間 ${number(page.seconds_per_view)}秒</p>${table('流入元', ['経路', '閲覧', '前期比'], page.sources.map(item => [item.source, number(item.views), change(item.change)]))}${table('検索語', ['検索語', '表示', 'クリック', '前期比クリック'], page.queries.map(item => [item.query, number(item.impressions), number(item.clicks), change(item.change)]))}${table('注目された内容', ['本文の内容', '表示', '20秒以上', '割合', '前期比20秒以上'], page.sections.map(item => [item.label, number(item.views), number(item.actions), rate(item.rate), change(item.change)]))}${table('期間中の編集記録（公開日は別途確認）', ['内容', '日付'], (page.changes ?? []).map(item => [`${item.kind}・${item.label}`, item.date]))}</section>`).join('') : '<p>集計を待っています。</p>'}</section>`;
}

function search(scope, title, id) {
  return `<section id="${id}"><h2>${title}</h2>${period(scope)}${dayCount(scope.missing) && !finite(total(scope.current,0)) ? '<p class="notice">取得済み・データ行なし。表示回数やクリック数は未確定です。</p>' : ''}<div class="metrics">${metric('表示回数（取得行合計）', total(scope.current, 0), total(scope.previous, 0), scope)}${metric('クリック数（取得行合計）', total(scope.current, 1), total(scope.previous, 1), scope)}</div>
    ${table('ページ別の検索結果', ['ページ', '表示回数', 'クリック数', 'クリック率'], sorted(scope.current, item => item[0]).map(([path, counts]) => [path, number(counts[0]), number(counts[1]), rate(counts[0] ? counts[1] / counts[0] : null)]))}
    <p class="muted">検索全体と生成AI面には重複があります。取得行の合計です。</p></section>`;
}

// ---- v2: 今日の要点・次の施策・日々の推移・流入・AIO・本質メッセージ・改善・稼働状況 ----

function tile(label, scope, read, spark, kind = 'count') {
  if (!scope) return statTile({ label, value: null, note: '未接続' });
  checkScope(scope);
  const value = dayCount(scope.missing) ? read(scope.current) : null;
  const previous = dayCount(scope.previous_missing) ? read(scope.previous) : null;
  const comparable = !scope.missing.length && !scope.previous_missing.length && !scope.no_data?.length && !scope.previous_no_data?.length && finite(value) && finite(previous);
  const note = comparable ? '' : dayCount(scope.missing) && !finite(value) ? '取得済み・データ行なし' : `${dayCount(scope.missing)}/7日取得・比較待ち`;
  return statTile({ label, value, previous, comparable, spark, kind, note });
}

function series(trend, key) {
  const values = list(trend[key]);
  return list(trend.days).map((_, index) => finite(values[index]) ? values[index] : null);
}

function ctrSeries(trend) {
  const clicks = series(trend, 'clicks');
  return series(trend, 'impressions').map((impressions, index) => ratio(clicks[index], impressions));
}

const level = value => !finite(value) ? '—' : value >= 0.7 ? '高' : value >= 0.4 ? '中' : '低';
const anchor = id => typeof id === 'string' && /^[a-z0-9-]+$/i.test(id) ? `action-${id}` : null;

function aiNote(note) {
  return `<aside class="ai-note"><p class="ai-label"><span class="ai-mark" aria-hidden="true">AI</span>AIの見立て（推論・未検証）</p><dl class="facts">${
    [['見立て', note.analysis], ['検証したい仮説', note.hypothesis], ['最初の一歩', note.first_step], ['注意点', note.risk]]
      .filter(([, value]) => value).map(([label, value]) => `<div><dt>${label}</dt><dd>${escape(value)}</dd></div>`).join('')}</dl></aside>`;
}

function actionCard(rec, note, rankNumber = null) {
  const id = anchor(rec.id);
  const scores = [['効果', rec.impact], ['確かさ', rec.confidence], ['急ぎ度', rec.urgency]]
    .map(([label, value]) => `<div><dt>${label}</dt><dd>${meter(value, 1, `${label} ${level(value)}`)}<span>${level(value)}</span></dd></div>`).join('');
  return `<article class="action"${id ? ` id="${id}"` : ''}>
    <div class="action-head">${rankNumber !== null ? `<span class="priority"><strong>${number(rankNumber)}</strong><small>優先順</small></span><span class="muted">${escape(rec.priority_reason ?? '観測された課題から順に確認')}</span>` : `<span class="priority"><strong>${number(rec.priority)}</strong><small>優先度</small></span>${meter(rec.priority, 100, `優先度 ${number(rec.priority)}／100`)}`}</div>
    <p class="chips"><span class="chip">${escape(rec.area_label)}</span>${badge(AUTOMATION[rec.automation] ?? 'neutral', rec.automation_label ?? '対応方法 不明')}<span class="chip">${escape(EFFORT[rec.effort] ?? '工数 不明')}</span></p>
    <h3>${escape(rec.title)}</h3>
    <dl class="facts"><div><dt>なぜ</dt><dd>${escape(rec.why)}</dd></div><div><dt>どう進める</dt><dd>${escape(rec.how)}</dd></div><div><dt>成果の見方</dt><dd>${escape(rec.metric)}</dd></div><div><dt>根拠（観測データ）</dt><dd>${list(rec.evidence).map(escape).join('<br>') || '—'}</dd></div></dl>
    ${rankNumber === null ? `<dl class="scores">${scores}</dl>` : ''}
    ${note ? aiNote(note) : ''}</article>`;
}

function hero(rec, notes, showRank = false) {
  if (!rec) return '<div class="hero"><p class="hero-label">いま最優先の施策</p><p>現在のデータから優先すべき施策はありません。</p></div>';
  const note = notes[rec.id];
  const id = anchor(rec.id);
  return `<div class="hero"><p class="hero-label">いま最優先の施策</p><div class="hero-body"><span class="priority"><strong>${showRank ? '1' : number(rec.priority)}</strong><small>${showRank ? '優先順' : '優先度'}</small></span><div>
    <p class="chips"><span class="chip">${escape(rec.area_label)}</span>${badge(AUTOMATION[rec.automation] ?? 'neutral', rec.automation_label ?? '対応方法 不明')}</p>
    <h3>${escape(rec.title)}</h3><p>${escape(rec.why)}</p>
    <p class="next-step"><strong>${note?.first_step ? '最初の一歩（AIの見立て）' : '進め方'}</strong>${escape(note?.first_step || rec.how)}</p>
    ${id ? `<a href="/admin/analytics/?view=actions#${id}">施策の詳細を見る</a>` : ''}</div></div></div>`;
}

function upcoming(recs) {
  if (!recs.length) return '';
  return `<h3>続く施策</h3><ol class="queue">${recs.map(rec => {
    const id = anchor(rec.id);
    const title = id ? `<a href="/admin/analytics/?view=actions#${id}">${escape(rec.title)}</a>` : escape(rec.title);
    return `<li><span class="queue-score">${number(rec.priority)}</span>${meter(rec.priority, 100, `優先度 ${number(rec.priority)}／100`)}<span class="queue-title">${title}</span><span class="chip">${escape(rec.area_label)}</span></li>`;
  }).join('')}</ol>`;
}

function today(snapshot, trend, recs, notes) {
  const { scopes, configured } = snapshot;
  const gaScope = configured.includes('GA4') ? scopes.ga4 : null;
  const overall = configured.includes('Search Console') ? scopes.overall : null;
  const generative = configured.includes('Search Console') ? scopes.generativeAi : null;
  const tiles = [
    tile('セッション数', gaScope, rows => rows.sessions, series(trend, 'sessions')),
    tile('ページ閲覧数', gaScope, rows => views(rows.pages), series(trend, 'views')),
    tile('検索の表示回数', overall, rows => total(rows, 0), series(trend, 'impressions')),
    tile('検索のクリック数', overall, rows => total(rows, 1), series(trend, 'clicks')),
    tile('検索のクリック率', overall, rows => ratio(total(rows, 1), total(rows, 0)), ctrSeries(trend), 'rate'),
    tile('生成AI面の表示回数', generative, rows => total(rows, 0), series(trend, 'ai_impressions')),
  ];
  return `<section id="today"><h2>今日の要点</h2><p class="muted">数値は直近7日の合計、矢印は前の7日との比較、小さな線は28日の推移です。検索は確定済みの${escape(shortDate(trend.search_end) || '—')}までを集計します。</p>
    <div class="tiles">${tiles.join('')}</div>${hero(recs[0], notes)}${upcoming(recs.slice(1, 5))}</section>`;
}

function actions(recs, ai, notes, showRank = false) {
  const summary = ai.status === 'generated'
    ? `<aside class="ai-note ai-summary"><p class="ai-label"><span class="ai-mark" aria-hidden="true">AI</span>AIの見立て（推論・未検証）${ai.end ? `<small>分析日 ${escape(ai.end)}</small>` : ''}</p><p>${escape(ai.summary)}</p><p class="next-step"><strong>今週の重点</strong>${escape(ai.focus)}</p></aside>`
    : `<p class="ai-pending">${badge('neutral', 'AIの見立て')}${escape(ai.detail || '週次のAI分析待ち')}</p>`;
  const cards = (items, offset = 0) => items.map((rec, index) => actionCard(rec, notes[rec.id], showRank ? index + 1 + offset : null)).join('');
  const rest = recs.slice(3);
  return `<section id="actions"><h2>次の施策</h2><p class="muted">観測データだけから優先度を算出しています。AIの見立ては週1回の推論で、根拠には使いません。料金・サービス内容・成果の表現は自動で変更しません。</p>${summary}
    ${recs.length ? `<div class="actions">${cards(recs.slice(0, 3))}</div>` : '<p>現在のデータから優先すべき施策はありません。</p>'}
    ${rest.length ? `<details class="more"><summary>ほかの施策 ${rest.length}件</summary><div class="actions">${cards(rest, 3)}</div></details>` : ''}</section>`;
}

function weeks(trend) {
  const days = list(trend.days);
  const keys = [['sessions', 'セッション'], ['views', '閲覧'], ['impressions', '検索表示'], ['clicks', '検索クリック']];
  const rows = [];
  for (let end = days.length; end > 0; end -= 7) {
    const start = Math.max(0, end - 7);
    rows.push([`${shortDate(days[start])}〜${shortDate(days[end - 1])}`, ...keys.map(([key]) => {
      const values = series(trend, key).slice(start, end).filter(finite);
      return values.length ? `${number(values.reduce((sum, value) => sum + value, 0))}${values.length < end - start ? `（${values.length}/${end - start}日）` : ''}` : '未取得';
    })]);
  }
  return dataTable(['期間', ...keys.map(([, label]) => label)], rows);
}

function trendSection(trend) {
  const days = list(trend.days);
  if (!days.length) return '<section id="trend"><h2>日々の推移</h2><p>推移の記録を待っています。</p></section>';
  const search = { pendingFrom: date(trend.search_end) ? trend.search_end : null, note: `検索・${shortDate(trend.search_end) || '—'}まで確定` };
  const gaNote = { note: `GA4・${shortDate(trend.ga_end) || '—'}まで` };
  return `<section id="trend"><h2>日々の推移</h2><p class="muted">直近28日の日ごとの値です。線が途切れた日は未取得またはデータ行がない日です。破線は直近7日の平均、網掛けは検索データの確定待ち（約3日）です。グラフに触れると日ごとの値を表示します。</p>
    <div class="charts">
      ${lineChart({ title: 'セッション数', days, values: series(trend, 'sessions'), ...gaNote })}
      ${lineChart({ title: 'ページ閲覧数', days, values: series(trend, 'views'), ...gaNote })}
      ${lineChart({ title: '検索の表示回数', days, values: series(trend, 'impressions'), ...search })}
      ${lineChart({ title: '検索のクリック数', days, values: series(trend, 'clicks'), ...search })}
      ${lineChart({ title: '検索のクリック率', days, values: ctrSeries(trend), format: rate, ...search })}
      ${lineChart({ title: '生成AI面の表示回数', days, values: series(trend, 'ai_impressions'), ...search })}
    </div><h3>週ごとの合計</h3><div class="weeks">${weeks(trend)}</div></section>`;
}

function acquisitionSection(acquisition) {
  const channels = list(acquisition.channels);
  const queries = list(acquisition.queries);
  return `<section id="acquisition"><h2>流入と検索</h2><div class="split split-wide">
    <div><h3>どこから来たか</h3><p class="muted">流入元別のセッション（直近7日）</p>${rankedBars(channels.map(row => ({ label: row.source, value: row.sessions, previous: row.previous })))}
      ${tableView(['流入元', 'セッション', '前の7日', '増減'], channels.map(row => [row.source, number(row.sessions), number(row.previous), change(row.change)]))}</div>
    <div><h3>どんな言葉で見つかったか</h3><p class="muted">検索語別（表示回数の多い順・直近7日）</p>${dataTable(['検索語', 'ページ', '表示', 'クリック', 'クリック率', '前期比'], queries.map(row => [row.query, row.path, number(row.impressions), number(row.clicks), rate(row.ctr), change(row.change)]), { text: [1] })}</div>
  </div></section>`;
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
    row.official_link_observed === true ? '公式URLを確認' : row.official_link_observed === false && row.coverage === 'visible_portion' ? '表示範囲で未確認' : row.official_link_observed === false ? '引用なし' : '判定待ち',
    list(row.references).join('、') || '—']);
  const googleSection = google ? `<section><h3>GoogleのAIによる概要（手動観測）</h3><p class="muted">観測日 ${escape(google.observed_at)}。検索画面の確認範囲を記録します。</p>${dataTable(['検索語','AI概要','当サイトのURL','表示された出典'],googleRows,{text:[1,2,3]})}</section>` : '<p class="muted">GoogleのAI概要は手動観測待ちです。</p>';
  return `<section id="aio"><h2>AI検索での引用（AIO）</h2>${visibilitySection}${googleSection}<section><h3>生成AIへの定点質問</h3><p class="muted">同一質問と条件で観測し、対象ページへの直接引用を確認します。</p>${body}${past}</section></section>`;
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

const NAV = [['today', '今日の要点'], ['actions', '次の施策'], ['trend', '日々の推移'], ['acquisition', '流入と検索'], ['aio', 'AI検索'], ['essence', '記事と本質'], ['improvements', '改善の記録'], ['system', '稼働状況'], ['details', '詳細データ']];

function overview(snapshot) {
  const insights = snapshot.insights;
  const trend = snapshot.trend;
  if (!object(insights) || !object(trend) || !Array.isArray(insights.recommendations)) throw new Error('集計形式が不正');
  const recs = insights.recommendations.filter(object);
  const ai = object(insights.ai) ? insights.ai : {};
  const notes = ai.status === 'generated' && object(ai.actions) ? ai.actions : {};
  return `<nav class="jump" aria-label="ページ内の移動"><ul>${NAV.map(([id, label]) => `<li><a href="#${id}">${label}</a></li>`).join('')}</ul></nav>
    ${today(snapshot, trend, recs, notes)}${actions(recs, ai, notes)}${trendSection(trend)}
    ${acquisitionSection(object(insights.acquisition) ? insights.acquisition : {})}${aioSection(object(insights.aio) ? insights.aio : {})}
    ${essenceSection(object(insights.essence) ? insights.essence : {}, list(insights.readings).filter(object))}
    ${improvementSection(list(insights.improvements).filter(object))}${systemSection(object(insights.system) ? insights.system : {}, snapshot)}
    <h2 id="details" class="divider">詳細データ</h2>`;
}

export function dashboard(snapshot) {
  if (!object(snapshot) || ![1, 2, 3].includes(snapshot.version) || snapshot.origin !== 'https://senpai-lab.com' ||
      !object(snapshot.scopes) || !Array.isArray(snapshot.configured) || typeof snapshot.updated_at !== 'string') throw new Error('集計形式が不正');
  const { scopes, configured } = snapshot;
  const updated = new Date(snapshot.updated_at);
  if (Number.isNaN(updated.valueOf())) throw new Error('更新日時が不正');
  const age = Date.now() - updated.valueOf();
  const updateLabel = updated.toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' });
  const status = age > 48 * 3600 * 1000 || snapshot.collection_failed;
  const details = `${configured.includes('GA4') ? ga(scopes.ga4) : '<section><h2>Google Analytics</h2><p>初回接続を待っています。</p></section>'}
    ${configured.includes('Search Console') ? search(scopes.overall, 'Search Console（検索全体）', 'search') + search(scopes.generativeAi, 'Search Console（生成AI面）', 'search-ai') + (scopes.queries ? querySearch(scopes.queries) : '') : '<section><h2>Search Console</h2><p>初回接続を待っています。</p></section>'}
    ${configured.includes('GA4') ? traffic(snapshot.traffic ?? []) : ''}`;
  const top = snapshot.version >= 2 ? overview(snapshot) : '<p role="status" class="notice">次の施策と日々の推移は、次回の日次集計から表示されます。</p>';
  return `<h1>アクセス分析</h1><p class="muted">最終同期 ${escape(updateLabel)}（日本時間）</p>${status ? '<p role="status" class="notice">最新の集計を確認できていません。日次集計の稼働状況をご確認ください。</p>' : ''}
    ${top}${details}
    <footer class="muted">アクセス分析は計測に同意した閲覧のみを対象としています。</footer>`;
}

function dashboardHeader(snapshot, view, message) {
  const currentPage = ADMIN_PAGES.find(page => page.id === view) ?? ADMIN_PAGES[0];
  const update = snapshot?.updated_at ? new Date(snapshot.updated_at) : null;
  const updatedLabel = update && !Number.isNaN(update.valueOf()) ? update.toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' }) : '同期待ち';
  const stale = !update || Number.isNaN(update.valueOf()) || Date.now() - update.valueOf() > 48 * 3600 * 1000 || snapshot?.collection_failed;
  const dataMode = snapshot?.demo ? '<p class="preview-mode" role="status">表示確認用のサンプルデータ</p>' : snapshot?.local ? '<p class="local-mode" role="status">このMacに保存済みの実績と監視記録</p>' : '';
  const statusHtml = dataMode + (!['contacts', 'people'].includes(view) && (message || stale) ? `<p role="status" class="notice">${escape(message || '最新の分析データは同期待ちです。')} <a href="/admin/analytics/?view=system">稼働状況を確認</a></p>` : '');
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
  <div class="overview-next">${compactContactSummary(contacts)}<section><div class="panel-top"><h2>優先して取り組むこと</h2><a href="/admin/analytics/?view=actions">施策をすべて見る →</a></div>${hero(recs[0], notes, true)}</section></div>`;
}

function contactAction(contacts, cases) {
  const count = contacts?.byStatus?.new;
  const inProgress = contacts?.byStatus?.in_progress;
  const pending = cases?.ready ? cases.current?.pending ?? 0 : null;
  if (!contacts?.connected || contacts.error || !(count > 0 || inProgress > 0 || pending > 0)) return '';
  return `<section><h2>受信した連絡への対応</h2><p>記録された新規連絡 ${number(count ?? 0)}件・対応中 ${number(inProgress ?? 0)}件${pending>0?`・直近7日の判定保留案件 ${number(pending)}件`: ''}</p><p class="muted">根拠は問い合わせDBの現在の対応状況です。</p><a href="/admin/analytics/?view=contacts&status=new">新規の受信内容を確認する →</a></section>`;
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
export function adminDashboard(input, params = new URLSearchParams(), contacts = null, message = '', cases = null, operations = null) {
  const snapshot = input ?? { version: 1, origin: 'https://senpai-lab.com', configured: [], scopes: {} };
  if (!object(snapshot) || ![1, 2, 3].includes(snapshot.version) || snapshot.origin !== 'https://senpai-lab.com' || !object(snapshot.scopes) || !Array.isArray(snapshot.configured)) throw new Error('集計形式が不正');
  const requested = params.get('view');
  const view = ADMIN_PAGES.some(page => page.id === requested) ? requested : 'overview';
  const insights = object(snapshot.insights) ? snapshot.insights : {};
  const trend = object(snapshot.trend) ? snapshot.trend : {};
  const recs = list(insights.recommendations).filter(object);
  const ai = object(insights.ai) ? insights.ai : {};
  const notes = ai.status === 'generated' && object(ai.actions) ? ai.actions : {};
  const scopes = snapshot.scopes;
  let body;
  switch (view) {
    case 'trend': body = trendPage(trend, params); break;
    case 'traffic': body = trafficOverview(scopes.ga4) + (snapshot.configured.includes('GA4') && scopes.ga4 ? `<section><h2>ページ・流入の詳しい記録</h2><details class="more"><summary>Google Analyticsの集計表を見る</summary>${ga(scopes.ga4)}</details><details class="more"><summary>ページ別の変化と関連情報を見る</summary>${traffic(snapshot.traffic ?? [])}</details></section>` : ''); break;
    case 'reach': body = renderReachSummary(cases, snapshot); break;
    case 'destinations': body = destinationsPage(scopes.ga4); break;
    case 'search': body = searchOverview(scopes.overall) + (scopes.queries ? querySearch(scopes.queries) : ''); break;
    case 'aio': body = aioSection(object(insights.aio) ? insights.aio : {}) + (snapshot.configured.includes('Search Console') && scopes.generativeAi ? search(scopes.generativeAi, 'Search Console（生成AI面）', 'search-ai') : ''); break;
    case 'audience': body = trendPage(trend, params, 'audience') + audienceBreakdown(scopes.ga4); break;
    case 'contacts': body = (contacts?.view==='contacts' && cases?.ready ? `<section><h2>相談案件の集計</h2><div class="tiles">${[['実受付（登録済み）', 'registered'],['有効相談','valid'],['判定保留','pending']].map(([label,key])=>statTile({label,value:cases.current?.[key],previous:cases.previous?.[key],comparable:true})).join('')}</div><details class="more"><summary>期間別の判定内訳を見る</summary>${renderCaseSummary(cases)}</details></section>` : '') + renderContactPage(contacts) + (contacts?.view==='contact_detail'?renderCasePanel(cases):''); break;
    case 'people': body = renderPeoplePage(contacts); break;
    case 'actions': body = contactAction(contacts, cases) + actions(recs, ai, notes, true); break;
    case 'essence': body = essenceSection(object(insights.essence) ? insights.essence : {}, list(insights.readings).filter(object)); break;
    case 'improvements': body = improvementSection(list(insights.improvements).filter(object)); break;
    case 'system': body = systemSection(object(insights.system) ? insights.system : {}, snapshot) + historyDatabaseSection(snapshot.history ?? insights.history) + renderOperationHistory(operations) + monitorHistory(snapshot.history ?? insights.history); break;
    default: body = summaryPage(snapshot, trend, recs, notes, contacts, cases);
  }
  return renderAdminShell({ ...dashboardHeader(input, view, message), body });
}

export function document(title, body, workspace = false) {
  return `<!doctype html><html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>${escape(title)} | senpai-lab</title><style>
:root{color-scheme:light;--page:${theme.page};--surface:${theme.surface};--alt:${theme.surfaceAlt};--ink:${theme.text};--muted:${theme.muted};--accent:${theme.accent};--border:${theme.border}}*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:64px}body{margin:0;font-family:system-ui,-apple-system,"Hiragino Sans",Meiryo,sans-serif;background:var(--page);color:var(--ink);line-height:1.6}header{background:var(--surface);border-bottom:1px solid var(--border)}header nav{max-width:1120px;margin:auto;padding:14px clamp(16px,4vw,32px);display:flex;align-items:center;justify-content:space-between;gap:16px}a{color:var(--accent);text-underline-offset:.2em}a:focus-visible{outline:3px solid var(--accent);outline-offset:3px}main{max-width:1120px;margin:auto;padding:clamp(16px,4vw,32px)}h1,h2,h3,h4{line-height:1.35;margin:0 0 12px}h1{font-size:clamp(28px,5vw,38px)}h2{font-size:23px}h3{font-size:17px}h4{font-size:15px;margin-top:16px}main>section{background:var(--surface);padding:clamp(14px,3vw,28px);border:1px solid var(--border);border-radius:16px;margin:24px 0}section section{margin:24px 0}.muted,small{color:var(--muted)}.notice{background:var(--alt);border-left:4px solid var(--accent);padding:12px}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(210px,100%),1fr));gap:12px;margin:16px 0}.metric{border:1px solid var(--border);border-radius:12px;padding:16px;display:grid;gap:3px}.metric strong{font-size:32px;line-height:1.2;font-variant-numeric:tabular-nums}.table-wrap{overflow:auto}table{width:100%;border-collapse:collapse;min-width:300px}th,td{text-align:left;border-bottom:1px solid var(--border);padding:10px;overflow-wrap:anywhere}thead th{background:var(--alt)}tbody th{font-weight:normal}.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}footer{padding:12px 0;font-size:14px}
.jump{position:sticky;top:0;z-index:2;margin:16px calc(-1*clamp(16px,4vw,32px)) 0;padding:8px clamp(16px,4vw,32px);background:color-mix(in srgb,var(--page) 92%,transparent);backdrop-filter:blur(6px);border-bottom:1px solid var(--border);overflow-x:auto}.jump ul{list-style:none;margin:0;padding:0;display:flex;gap:6px;white-space:nowrap}.jump a{display:inline-block;padding:6px 12px;border-radius:999px;text-decoration:none;font-size:14px;border:1px solid var(--border);background:var(--surface)}.jump a:hover{background:var(--alt)}
.divider{margin:40px 0 0;padding-top:16px;border-top:2px solid var(--border)}
.hero{margin-top:16px;padding:18px;border-radius:14px;border:2px solid var(--accent);background:var(--surface)}.hero-label{margin:0 0 8px;font-size:13px;font-weight:700;color:var(--accent);letter-spacing:.04em}.hero-body{display:grid;grid-template-columns:auto 1fr;gap:16px;align-items:start}.hero h3{font-size:20px}.hero p{margin:6px 0}
.priority{display:grid;justify-items:center;min-width:64px;padding:8px;border-radius:12px;background:var(--alt)}.priority strong{font-size:30px;line-height:1;font-variant-numeric:tabular-nums}.priority small{font-size:11px}
.next-step{display:grid;gap:2px;padding:10px 12px;border-radius:10px;background:var(--alt)}.next-step strong{font-size:13px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 8px;padding:0;list-style:none}.chip{display:inline-block;padding:2px 10px;border:1px solid var(--border);border-radius:999px;font-size:13px;background:var(--surface)}
.queue{list-style:none;margin:0;padding:0;display:grid;gap:8px}.queue li{display:grid;grid-template-columns:2.5em 80px 1fr auto;gap:10px;align-items:center;padding:8px 0;border-bottom:1px solid var(--border)}.queue-score{font-weight:700;font-variant-numeric:tabular-nums;text-align:right}
.actions{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:14px;margin-top:14px}.action{padding:16px;border:1px solid var(--border);border-radius:14px;background:var(--surface);display:grid;gap:8px;align-content:start}.action-head{display:grid;grid-template-columns:auto 1fr;gap:12px;align-items:center}
.facts{margin:0;display:grid;gap:8px}.facts div{display:grid;gap:2px}.facts dt{font-size:12px;font-weight:700;color:var(--muted)}.facts dd{margin:0;overflow-wrap:anywhere}
.scores{margin:0;display:grid;grid-template-columns:repeat(3,1fr);gap:8px;padding-top:8px;border-top:1px dashed var(--border)}.scores dt{font-size:12px;color:var(--muted)}.scores dd{margin:0;display:grid;grid-template-columns:1fr auto;gap:6px;align-items:center;font-size:13px}
.ai-note{margin-top:4px;padding:12px 14px;border:1.5px dashed var(--accent);border-radius:12px;background:color-mix(in srgb,var(--accent) 5%,var(--surface))}.ai-label{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:0 0 8px;font-size:13px;font-weight:700}.ai-label small{font-weight:normal}.ai-mark{display:inline-grid;place-items:center;padding:0 6px;height:20px;border-radius:6px;background:var(--accent);color:#fff;font-size:11px;letter-spacing:.05em}.ai-summary{margin:12px 0}.ai-pending{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.more{margin-top:14px}.more>summary{cursor:pointer;color:var(--accent);font-weight:700}
.split{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(380px,100%),1fr));gap:24px}.split>div{min-width:0}.split-wide{grid-template-columns:repeat(auto-fit,minmax(min(340px,100%),1fr))}@media (min-width:960px){.split-wide{grid-template-columns:2fr 3fr}}.split-wide td,.split-wide th{padding:8px;font-size:14px}main>section>h3,.split h3{margin-top:20px}
.aio-summary{display:grid;grid-template-columns:auto 1fr;gap:16px;align-items:center;padding:12px 0}.aio-summary strong{font-size:36px;line-height:1}.aio-summary strong small{font-size:15px}.aio-summary div{display:grid;gap:6px}
.aio{list-style:none;margin:0;padding:0;display:grid;gap:10px}.aio li{display:grid;justify-items:start;grid-template-columns:7.5em 1fr;gap:12px;align-items:start;padding:10px 0;border-bottom:1px solid var(--border)}.aio p{margin:0}
.timeline{list-style:none;margin:0;padding:0 0 0 16px;border-left:2px solid var(--border);display:grid;gap:16px}.timeline li{position:relative}.timeline li::before{content:"";position:absolute;left:-23px;top:8px;width:12px;height:12px;border-radius:50%;background:var(--surface);border:2px solid var(--accent)}.when{margin:0 0 4px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.core{margin:8px 0;padding:10px 14px;border-left:4px solid var(--accent);background:var(--alt);border-radius:0 10px 10px 0;font-weight:700}.core small{display:block;font-weight:normal;font-size:12px}
.essence ul:not(.chips){padding-left:1.2em;margin:0}
.improvement{padding:14px 0;border-bottom:1px solid var(--border)}.improvement code{font-size:13px;overflow-wrap:anywhere}.steps{list-style:none;margin:8px 0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(160px,100%),1fr));gap:8px}.steps li{display:grid;gap:4px;justify-items:start;align-content:start;padding:8px;border:1px solid var(--border);border-radius:10px}.steps small{font-size:12px;overflow-wrap:anywhere}
.effect{display:flex;flex-wrap:wrap;gap:8px;align-items:baseline;font-variant-numeric:tabular-nums}.effect strong{font-size:20px}.effect small{flex-basis:100%}
.status-list{margin:0;display:grid;gap:0}.status-list div{display:grid;grid-template-columns:10em 1fr;gap:12px;padding:10px 0;border-bottom:1px solid var(--border)}.status-list dt{font-weight:700}.status-list dd{margin:0;display:flex;flex-wrap:wrap;gap:8px;align-items:center}.status-list small{flex-basis:100%}
.weeks th,.weeks td{white-space:nowrap;overflow-wrap:normal}.coverage{list-style:none;margin:0;padding:0;display:grid;gap:8px}.coverage li{display:grid;grid-template-columns:8em 1fr 4em;gap:10px;align-items:center}
@media (max-width:520px){.hero-body{grid-template-columns:1fr}.queue li{grid-template-columns:2.5em 1fr}.queue li .meter,.queue li .chip{display:none}.aio li{grid-template-columns:1fr}.status-list div{grid-template-columns:1fr}.scores{grid-template-columns:1fr}}
${chartStyles}
${workspace ? `${adminLayoutStyles}\n${historyStyles}\n${analyticsPageStyles}\n${contactStyles}\n${caseStyles}\n.overview-next{display:grid;grid-template-columns:1fr 1.5fr;gap:16px;align-items:stretch}.overview-next>section{background:var(--surface);padding:20px;border:1px solid var(--border);border-radius:12px;min-width:0}.overview-next .tiles{grid-template-columns:repeat(auto-fit,minmax(105px,1fr));gap:8px}.overview-next .tile{padding:12px}.overview-next .tile-value{font-size:25px}.overview-next .hero{margin:8px 0 0;padding:12px;border-width:1px}.overview-next .hero-label{display:none}@media(max-width:1090px){.overview-next{grid-template-columns:1fr}.overview-next>section{padding:16px}}\n.local-mode{margin:8px 0 0;padding:6px 12px;background:#e7efe7;border:1px solid var(--border);border-radius:6px;color:var(--accent)}.preview-mode{margin:12px 0 0;padding:8px 12px;background:#f7eacb;border:1px solid #b4904d;border-radius:6px;font-weight:600;color:#664912}` : ''}
</style></head><body>${workspace ? body : `<header><nav><strong>senpai-lab 管理者画面</strong><a href="/">HPへ戻る</a></nav></header><main>${body}</main>`}</body></html>`;
}
