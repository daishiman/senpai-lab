import site from '../../site/src/data/site.json' with { type: 'json' };
import interest from '../../site/src/data/interest.json' with { type: 'json' };
import policies from '../../site/src/data/policies.json' with { type: 'json' };
import { averageRate, changeCell, dataTable, escape, finite, fold, number, rankedBars, rateCell, statTile } from './charts.mjs';
import { addDays, caseWindows } from './case-store.mjs';
import { judge } from './signals.mjs';

const list = value => Array.isArray(value) ? value : [];
const total = (rows, field) => rows.every(row => finite(row[field]) && row[field] >= 0)
  ? rows.reduce((value,row) => value + row[field], 0) : null;

// 取得済みの空の集計は0。値が欠けた合計は比較しない。
export const searchTotal = (rows, field) => rows ? total(Object.values(rows), field) : null;
export const complete = scope => scope && !scope.missing?.length && !scope.previous_missing?.length;
export const received = scope => scope && Array.isArray(scope.missing) && scope.missing.length < 7;
const n = value => finite(value) ? number(value) : '未取得';
const titleFor = (path, name) => `${interest.links[name] ?? name ?? 'リンク'}（${path}）`;
// 公開版カタログを取得できない場合や過去ページの表示名だけを補う。
const fallbackPageNames = new Map([
  ['/', 'トップページ'],
  ['/services/', 'サービス一覧'],
  ...site.services.map(service => [`/services/${service.slug}/`, service.title]),
  ['/about/', '事業概要'],
  ['/about/approach/', '支援方針'],
  ['/about/profile/', '代表紹介'],
  ['/works/', '活動・発信'],
  ['/works/publishing/', 'YouTube・noteの発信'],
  ['/works/hyogo-ai/', '兵庫AI（Hyogo AI）'],
  ['/works/akashi-ai-lab/', '明石AIラボ'],
  ['/works/practice/', '仕事に関する取り組み'],
  ['/articles/', '読みもの'],
  ['/news/', 'お知らせ'],
  ['/faq/', 'よくある質問'],
  ['/contact/', 'ご相談'],
  ...policies.map(policy => [policy.path, policy.title]),
]);

export function pageKey(path) {
  if (typeof path !== 'string' || !path.startsWith('/') || path.startsWith('//') || /[?#\\\s]/.test(path)) return null;
  return path === '/' ? path : path.replace(/\/$/, '') + '/';
}

export function publishedPageCatalog(graph) {
  if (graph?.version !== 1 || !Array.isArray(graph.nodes)) return new Map();
  const pages = new Map();
  for (const node of graph.nodes) {
    const path = pageKey(node?.path);
    if (!path || path === '/404/' || typeof node.title !== 'string' || !node.title.trim()) continue;
    pages.set(path, node.title.trim());
  }
  return pages;
}

export const pageName = (path, catalog) => catalog?.get(pageKey(path)) ?? fallbackPageNames.get(pageKey(path));
export function pageLabel(path, catalog) {
  const name = pageName(path, catalog);
  return name ? `${name}（${path}）` : path;
}

// 公開ページを現在のGA集計に照合する。ページ行がなければ、取得済みの0と区別する。
function pageMetrics(pages) {
  const metrics = new Map();
  for (const [path, row] of Object.entries(pages ?? {})) {
    const key = pageKey(path);
    if (!key || !finite(row?.views) || row.views < 0) continue;
    const previous = metrics.get(key);
    const seconds = finite(row.seconds_per_view) && row.seconds_per_view >= 0 ? row.seconds_per_view : null;
    if (!previous) {
      metrics.set(key, { path, views: row.views, seconds_per_view: seconds });
      continue;
    }
    const views = previous.views + row.views;
    const time = previous.seconds_per_view !== null && seconds !== null && views > 0
      ? (previous.seconds_per_view * previous.views + seconds * row.views) / views : null;
    metrics.set(key, { path: key, views, seconds_per_view: time });
  }
  return metrics;
}

// GA4に当該URLの行がなくても、公開ページと計測対象には含める。
export function pendingViews(scope, previous = false) {
  const gaps = previous ? scope?.previous_missing : scope?.missing;
  if (!Array.isArray(gaps) || gaps.length >= 7) return '集計待ち';
  return gaps.length ? '一部未取得' : '閲覧記録なし';
}

export function publishedPageRows(catalog, scope) {
  if (!catalog.size) return [];
  const current = pageMetrics(received(scope) ? scope.current?.pages : null);
  const previous = pageMetrics(scope?.previous_missing?.length < 7 ? scope.previous?.pages : null);
  return [...catalog].map(([path, title]) => {
    const views = current.get(path)?.views ?? null;
    const previousViews = previous.get(path)?.views ?? null;
    return { path, title, views, previous_views: previousViews,
      seconds_per_view: current.get(path)?.seconds_per_view ?? null,
      change: complete(scope) && finite(views) && finite(previousViews) ? views - previousViews : null };
  });
}

export function publishedPagesSummary(rows, scope) {
  if (!rows.length) return '<section><h2>公開ページの閲覧状況</h2><p class="notice">公開版のページ一覧を取得できません。</p></section>';
  const measured = rows.filter(row => finite(row.views)).length;
  const empty = rows.length - measured;
  const period = received(scope) ? `終了日 ${escape(scope.end)}・直近7日（${7-scope.missing.length}/7日取得）` : '直近7日の計測待ち';
  const previousPeriod = scope?.previous_missing?.length < 7
    ? `・前の7日（${7-scope.previous_missing.length}/7日取得）` : '・前の7日の計測待ち';
  return `<section><div class="panel-top"><h2>公開ページの閲覧状況</h2><a href="/admin/analytics/?view=traffic">閲覧の増減を見る →</a></div><p class="muted">現在の公開ページ ${number(rows.length)}件・閲覧データあり ${number(measured)}件。 ${period}${previousPeriod}。${empty ? `${pendingViews(scope)} ${number(empty)}件。` : ''}新しいURLも公開時から掲載します。0回はGA4の集計値です。閲覧記録なしは、そのURLの行が届いていない状態です。</p>${fold(`公開ページ一覧（${number(rows.length)}件）`, dataTable(['ページ名','URLパス','閲覧回数','前の7日'],rows.map(row=>[row.title,row.path,finite(row.views) ? n(row.views) : pendingViews(scope),finite(row.previous_views) ? n(row.previous_views) : pendingViews(scope, true)]),{text:[0,1],caption:'現在の公開ページと取得済みの閲覧記録'}))}</section>`;
}

function comparisonRows(current = {}, previous = {}, comparable, read = value => value, absent = 0) {
  return [...new Set([...Object.keys(current), ...Object.keys(previous)])].map(label => {
    const value = Object.hasOwn(current, label) ? read(current[label]) : comparable ? absent : null;
    const before = comparable ? Object.hasOwn(previous, label) ? read(previous[label]) : absent : null;
    return { label, value, previous: before, delta: finite(value) && finite(before) ? value - before : null };
  }).sort((a, b) => (b.value ?? 0) - (a.value ?? 0) || (b.previous ?? 0) - (a.previous ?? 0));
}

function comparisonBlock(title, rows, unit = '回', catalog = null, level = 3) {
  const ranked = rows.slice(0, 8).map(row => {
    const name = catalog ? pageName(row.label, catalog) : null;
    return name ? { ...row, label: name, detail: row.label } : row;
  });
  return `<section class="comparison"><h${level}>${escape(title)}</h${level}>${rankedBars(ranked, { unit })}${rows.length ? fold(`全${rows.length}件の比較表`, dataTable(['項目', '直近7日', '前の7日', '増減'], rows.map(row => [row.label, n(row.value), n(row.previous), changeCell(row.value, row.delta)]), { caption: `${title}（直近7日と前の7日の比較）` })) : ''}</section>`;
}

export function trafficOverview(scope, catalog = new Map()) {
  if (!received(scope)) return '<section id="traffic-overview"><h2>ページと流入元</h2><p class="notice">Google Analyticsの集計を待っています。</p></section>';
  const current = scope.current, previous = scope.previous;
  // 公開一覧と同じ単位で前後を比較。表示には観測したURLを使う。
  const currentPages = Object.fromEntries(pageMetrics(current.pages));
  const previousPages = Object.fromEntries(pageMetrics(previous.pages));
  const pages = comparisonRows(currentPages, previousPages, complete(scope), page => page.views, null)
    .map(row => ({ ...row, label: (currentPages[row.label] ?? previousPages[row.label]).path }));
  const sources = comparisonRows(current.sources, previous.sources, complete(scope));
  const losses = pages.filter(row => finite(row.delta) && row.delta < 0).sort((a,b) => a.delta - b.delta).slice(0, 5);
  // 囲みの線は、表の中でいちばん悪い色に合わせる。ほぼ同じ差しかないのに赤で急がせない。
  const lossTones = losses.map(row => judge(row.value, row.value - row.delta));
  const lossTone = ['down', 'watch'].find(tone => lossTones.includes(tone)) ?? 'flat';
  return `<section id="traffic-overview"><h2>どのページに人が集まっているか</h2><p class="muted">${escape(scope.end)}までの直近7日 ${7-scope.missing.length}/7日取得・前の7日 ${7-(scope.previous_missing?.length ?? 0)}/7日取得${complete(scope) ? '' : '（比較待ち）'}</p><div class="split">${comparisonBlock('閲覧されたページ', pages, '回', catalog)}${comparisonBlock('訪問につながった流入元', sources)}</div>${losses.length ? `<div class="attention signal-${lossTone}"><h3>閲覧が減ったページ</h3>${dataTable(['ページ','閲覧','前の7日','減少'], losses.map(row => [row.label,n(row.value),n(row.previous),changeCell(row.value,row.delta)]),{caption:'閲覧が減ったページ（直近7日と前の7日）'})}<p class="muted">流入の減少や編集記録をページの詳細で照合できます。</p></div>` : ''}</section>`;
}

// 「検索」画面の区画の中身。見出しは区画側が付ける。
export function searchMetrics(scope) {
  const values = rows => {
    const views = searchTotal(rows, 0), clicks = searchTotal(rows, 1);
    return [views, clicks, views > 0 && clicks !== null ? clicks / views : null];
  };
  const current = values(received(scope) ? scope.current : null);
  const previous = values(complete(scope) ? scope.previous : null);
  return ['表示回数','クリック数','クリック率'].map((label,i) => ({
    label, value: current[i], previous: previous[i], comparable: finite(current[i]) && finite(previous[i]), kind: i === 2 ? 'rate' : 'count',
  }));
}

export function searchOverview(scope, { showTotals = true, catalog } = {}) {
  if (!received(scope)) return '<p class="notice">Search Consoleの確定データを待っています。</p>';
  const current = scope.current, previous = scope.previous;
  const compare = complete(scope);
  const impressionRows = comparisonRows(current, previous, compare, row => row?.[0]);
  const clickRows = comparisonRows(current, previous, compare, row => row?.[1]);
  const clicksByPage = new Map(clickRows.map(row => [row.label,row]));
  const usualClick = averageRate(Object.values(current).map(row => [row[1], row[0]]));
  const pageRows = impressionRows.map(row => {
    const click = clicksByPage.get(row.label);
    return [pageLabel(row.label, catalog), n(row.value), n(click?.value), rateCell(click?.value, row.value, usualClick), changeCell(row.value, row.delta), changeCell(click?.value, click?.delta)];
  });
  return `<p class="muted">${escape(scope.end)}までの7日間・${7-scope.missing.length}/7日取得（取得行の合計）</p>${showTotals ? `<div class="tiles">${searchMetrics(scope).map(statTile).join('')}</div>` : ''}<h4>ページごとの検索結果</h4>${dataTable(['ページ','表示','クリック','クリック率','前期比表示','前期比クリック'],pageRows,{caption:'ページごとの検索表示・クリック・増減'})}${fold('表示回数・クリック数の比較グラフ', `<div class="split">${comparisonBlock('ページ別の検索表示', impressionRows, '回', catalog, 4)}${comparisonBlock('ページ別の検索クリック', clickRows, '回', catalog, 4)}</div>`)}`;
}

// 現行の各リンク定義を説明する参照表。過去の実際の遷移先とは区別する。
const destinationCatalog = {
  header_contact: '/contact/', footer_contact: '/contact/', dock_contact: '/contact/', home_contact: '/contact/', home_form: site.contact.formUrl,
  home_harness_detail: `/services/${site.mainService}/`, home_harness_price: `/services/${site.mainService}/#agreement`,
  home_services: '/#services', home_outline_services: '/#services', home_approach: '/about/approach/', home_challenge: '/works/hyogo-ai/#current-challenge',
  home_reading: '/articles/', contact_line: site.contact.lineUrl, contact_form: site.contact.formUrl, contact_form_intro: site.contact.formUrl, contact_form_final: site.contact.formUrl,
  article_toc: '記事内の各見出し（番号可変）',
  ...Object.fromEntries(site.services.map(service => [`service_${service.slug.replaceAll('-', '_')}`, `/services/${service.slug}/`])),
};

function measuredDestinations(scope) {
  // 同期形式を受け入れる。新旧のスナップショットでも、計測されていない行は推定しない。
  const current = list(scope?.current?.click_destinations);
  const previous = list(scope?.previous?.click_destinations);
  const group = rows => {
    const map = new Map();
    for (const row of rows) {
      const source = row.source ?? row.path ?? row.page ?? row.page_path;
      const destination = row.destination ?? row.destination_path ?? row.target;
      const label = row.link ?? row.event ?? row.event_name ?? row.label ?? '';
      const count = row.clicks ?? row.count ?? row.events ?? row.event_count;
      if (typeof source !== 'string' || typeof destination !== 'string' || !finite(count)) continue;
      const key = JSON.stringify([source, label, destination]);
      const old = map.get(key);
      map.set(key, { source, destination, label: label.replace(/^interest_click_/, ''), count: (old?.count ?? 0) + count });
    }
    return map;
  };
  const currentMap = group(current), previousMap = group(previous);
  const comparable = complete(scope) && Array.isArray(scope?.current?.click_destinations) && Array.isArray(scope?.previous?.click_destinations) && (scope.current.click_destination_days ?? 7) === 7 && (scope.previous.click_destination_days ?? 7) === 7;
  return [...new Set([...currentMap.keys(), ...previousMap.keys()])].map(key => {
    const row = currentMap.get(key) ?? previousMap.get(key);
    const count = currentMap.get(key)?.count ?? (comparable ? 0 : null);
    const prior = comparable ? previousMap.get(key)?.count ?? 0 : null;
    return { ...row, count, prior, delta: finite(count) && finite(prior) ? count - prior : null };
  }).sort((a,b) => (b.count ?? 0) - (a.count ?? 0));
}

// 取得日数が足りない理由。「除外」「訪問記録なし」「未完了」を分け、足りない日を0回とは扱わない。
function destinationStatus(scope) {
  const heading = '<section id="destination-status"><h2>いま見られる期間と、数値がない理由</h2>';
  if (!scope || !Array.isArray(scope.missing)) return `${heading}<p class="notice">Google Analyticsの集計を待っています。</p></section>`;
  const start = scope.comparison_start;
  const windows = caseWindows(scope.end);
  const line = (label, missing, collection, current, period) => {
    const excluded = list(collection?.excluded_days).length, empty = list(collection?.empty_days).length;
    const measured = current?.click_destination_days ?? 0;
    const reasons = [
      [`比較基準日（${start ?? '日付未記録'}）より前のため除外`, excluded],
      ['訪問記録がない日', empty],
      ['取得が完了していない日', Math.max(0, list(missing).length - excluded - empty)],
      ['訪問は取得済みでクリック先が未取得の日', Math.max(0, 7 - list(missing).length - measured)],
    ].filter(([, days]) => days);
    return `<li><strong>${label}（${escape(period.start)} ～ ${escape(period.end)}）</strong>：クリック先 ${number(measured)}/7日取得。${reasons.map(([reason, days]) => `${escape(reason)} ${number(days)}日`).join('・')}</li>`;
  };
  const upcoming = (start ? [[1, '最初の1日分'], [7, '直近7日がそろった集計'], [14, '前の7日との比較']] : [])
    .map(([days, label]) => [addDays(start, days), label]).filter(([day]) => day > addDays(scope.end, 1));
  return `${heading}<ul class="fact-points">${line('直近7日', scope.missing, scope.collection, scope.current, windows.current)}${line('前の7日', scope.previous_missing, scope.previous_collection, scope.previous, windows.previous)}</ul>
    ${upcoming.length ? `<p>次に見られる時期：${upcoming.map(([day, label]) => `早ければ ${day} に${label}`).join('、')}。取得できない日があると後ろにずれます。</p>` : ''}</section>`;
}

const linkName = label => interest.links[label] ?? (label === 'site_link_click' ? 'その他のリンク' : label);

// 比較基準日より前の実測。成果の集計とは別の区画にだけ表示する。
function destinationReference(reference) {
  if (!reference) return '';
  const rows = measuredDestinations({ current: { click_destinations: reference.click_destinations } });
  return `<section id="destination-reference"><h2>比較対象外の参考実測</h2><p class="notice">比較基準日より前の記録です。本人の動作確認を含む可能性があるため、成果には含めていません。</p>
    <p class="muted">${escape(reference.start)} ～ ${escape(reference.end)}のうち、取得できた${number(list(reference.days).length)}日分・クリック先 ${number(reference.click_destination_days)}日分・フォーム誘導 ${number(reference.form_referral_days)}日分。</p>
    <div class="tiles compact-tiles">${statTile({ label: 'フォームへのクリック', value: reference.form_clicks, note: '参考値' })}${statTile({ label: '相談ページへのクリック', value: reference.contact_guide_clicks, note: '参考値' })}</div>
    ${rows.length ? fold(`クリック先の参考記録（${number(rows.length)}件）`, dataTable(['クリック元', 'リンク', '実測の遷移先', 'クリック'], rows.map(row => [row.source, linkName(row.label), row.destination, n(row.count)]), { text: [1, 2], caption: '比較対象外のクリック先の参考記録' })) : '<p class="muted">この期間のクリック先の記録はありません。</p>'}</section>`;
}

// 相談フォームを開く実測イベントの母数・取得日数・比較条件を全画面でそろえる。
export function formClickMetric(scope) {
  const current = scope?.current;
  const prior = scope?.previous;
  const days = current?.form_referral_days ?? 0;
  const fullDays = current?.form_referral_full_days ?? 0;
  const comparable = Boolean(complete(scope) && fullDays === 7 && prior?.form_referral_full_days === 7);
  return { value: days > 0 ? current.form_clicks : null,
    previous: (prior?.form_referral_days ?? 0) > 0 ? prior.form_clicks : null,
    comparable, note: comparable ? '' : `取得 ${number(days)}/7日（全日 ${number(fullDays)}日）` };
}

export function guideClickMetric(scope) {
  const current = received(scope) ? scope.current : null;
  const suffix = ' / contact_guide_click';
  if (current?.events) {
    const rows = Object.entries(current.events).filter(([key]) => key.endsWith(suffix))
      .map(([key,count]) => [key.slice(0,-suffix.length),count]).sort((a,b) => b[1]-a[1]);
    return { value: total(rows, 1), days: 7 - scope.missing.length, rows };
  }
  // イベント内訳がない旧記録だけ、実測した遷移先で補う。
  const links = current?.click_destinations, days = current?.click_destination_days;
  const value = days > 0 && Array.isArray(links) && links.every(row => typeof row?.destination === 'string' && typeof row?.source === 'string')
    ? total(links.filter(row => row.destination === '/contact/' && row.source !== '/contact/'), 'clicks') : null;
  return { value, days, rows: [] };
}

export function formJourneyPanel(scope, catalog) {
  const current = scope?.current;
  const attribution = Object.entries(current?.form_referrals ?? {}).sort((a,b) => b[1] - a[1]);
  const { value: guideTotal, rows: guideClicks } = guideClickMetric(scope);
  const metric = formClickMetric(scope);
  const { comparable } = metric;
  const previous = scope?.previous;
  const priorMeasured = (previous?.form_referral_days ?? 0) > 0;
  const status = comparable ? '比較できます' : priorMeasured ? '比較待ち' : '前期未取得';
  const previousCount = path => comparable
    ? number(previous.form_referrals?.[path] ?? 0)
    : priorMeasured ? '比較待ち' : '未取得';
  const fullDays = period => number(period?.form_referral_full_days ?? 0);
  const pageLabel = path => path === '(不明)' ? '相談ページへの直前経路が不明' : pageName(path, catalog) ?? path;
  return `<section id="form-journey"><h2>Googleフォームへの誘導</h2>
    <p>フォームへのクリック数を集計します。相談受付件数は含みません。</p>
    <p class="muted"><strong>${status}</strong>｜丸一日取得：今期 ${fullDays(current)}/7日・前期 ${fullDays(previous)}/7日</p>
    <div class="tiles compact-tiles">${statTile({label:'フォームへのクリック',...metric})}${statTile({label:'相談ページへのクリック',value:guideTotal,note:'相談ページまでの誘導'})}</div>
    ${metric.value == null ? '<p class="notice">フォームへの誘導元の集計を待っています。</p>'
      : attribution.length ? dataTable(['誘導元のページ','パス','直接クリック','相談ページ経由','合計','前の7日'],attribution.map(([path,count])=>[pageLabel(path),path==='(不明)'?'—':path,number(count-(current.form_via_contact?.[path]??0)),number(current.form_via_contact?.[path]??0),number(count),previousCount(path)]))
      : `<p class="muted">${metric.value === 0 ? '取得済み期間のフォームクリック記録は0回です。' : '誘導元の内訳は未取得です。'}</p>`}
    ${guideClicks.length ? `<h3>相談ページへのクリック元</h3>${dataTable(['ページ','相談ページへのクリック'],guideClicks.map(([path,count])=>[pageLabel(path)+' ('+path+')',number(count)]))}` : ''}
    ${fold('集計方法と比較の条件', `
      <p class="muted">同じ利用者の複数回のクリックを含みます。相談ページ経由は直前の自社ページを記録します。</p>
      <p class="muted">計測開始日は公開時点からの部分計測です。部分取得は集計のみ、欠測は除外。両期とも全日取得が7日そろうと比較します。</p>
    `)}</section>`;
}

export function destinationsPage(scope, catalog) {
  const destinations = measuredDestinations(scope);
  const measuredDays = scope?.current?.click_destination_days ?? 0;
  const previousDays = scope?.previous?.click_destination_days ?? 0;
  const observed = scope?.current?.link_rates ?? {};
  const prior = scope?.previous?.link_rates ?? {};
  const legacy = Object.entries(observed).map(([name, row]) => {
    const split = name.lastIndexOf(' / interest_view_');
    const path = split >= 0 ? name.slice(0, split) : name;
    const key = split >= 0 ? name.slice(split + ' / interest_view_'.length) : '';
    return { path, key, label: titleFor(path,key), destination: destinationCatalog[key] ?? '設定確認が必要', clicks: row.actions, views: row.views, rate: row.rate, prev: complete(scope) ? prior[name]?.actions ?? null : null };
  }).sort((a,b) => (b.clicks ?? 0) - (a.clicks ?? 0));
  const usualClick = averageRate(legacy.map(row => [row.clicks, row.views]));
  return `<nav class="admin-quicklinks" aria-label="リンク分析の内容"><a href="#destination-status">計測状況</a><a href="#form-journey">フォームへの誘導</a><a href="#destination-measured">実測の遷移先</a><a href="#destination-settings">現在のリンク設定</a></nav>${destinationStatus(scope)}${formJourneyPanel(scope, catalog)}<section id="destination-measured"><h2>実際にクリックされた遷移先</h2><p class="muted">直近7日 ${number(measuredDays)}/7日取得・前の7日 ${number(previousDays)}/7日取得。登録リンクはページごとに1回、その他のリンクはクリック操作ごとに記録します。</p>
    ${destinations.length ? `${rankedBars(destinations.slice(0,8).map(row => ({label: row.destination, value: row.count, previous:row.prior})), {unit:'回'})}${dataTable(['クリック元','リンク','実測の遷移先','クリック','前期比'],destinations.map(row=>[row.source,linkName(row.label),row.destination,n(row.count),changeCell(row.count,row.delta)]),{text:[1,2],caption:'リンクのクリック元と実測の遷移先'})}`:measuredDays>0?'<p class="notice">取得済みの日にクリック先の記録はありません。</p>':'<p class="notice">遷移先の計測結果はまだ取得できていません。<a href="#destination-status">理由と次に見られる時期を見る</a></p>'}</section>${destinationReference(scope?.excluded_reference)}
    <section id="destination-settings"><h2>リンクへの反応と現在の遷移先設定</h2><p class="muted">過去のリンク別クリック集計と、現在のサイトで設定されている遷移先を照合しています。実際に遷移したURLの記録とは別の情報です。</p>${legacy.length ? dataTable(['クリック元','リンク','現在の設定','クリック','表示','クリック率','前期比'],legacy.map(row=>[row.path,interest.links[row.key]??row.key,row.destination,n(row.clicks),n(row.views),rateCell(row.clicks,row.views,usualClick),finite(row.prev)&&finite(row.clicks)?changeCell(row.clicks,row.clicks-row.prev):'—']),{text:[1,2],caption:'リンクへの反応と現在の遷移先設定'}) : '<p>リンク集計を待っています。</p>'}
    ${fold('現在の全リンク設定', dataTable(['リンク','遷移先'],Object.entries(destinationCatalog).map(([key,destination])=>[interest.links[key]??key,destination]),{text:[1],caption:'現在の全リンク設定'}))}</section>`;
}

export function audienceBreakdown(scope) {
  const current = scope?.current ?? {}, previous = scope?.previous ?? {};
  const device = current.devices ?? current.audience?.devices;
  const returning = current.new_returning ?? current.audience?.new_returning;
  const mappedDevices = { mobile:'スマートフォン', desktop:'パソコン', tablet:'タブレット' };
  const mappedReturning = { new:'初回', returning:'再訪', '(not set)':'不明' };
  const labels = (values, dictionary) => Object.fromEntries(Object.entries(values ?? {}).map(([key,value])=>[dictionary[key]??key,value]));
  const previousDevice = previous.devices ?? previous.audience?.devices;
  const previousReturning = previous.new_returning ?? previous.audience?.new_returning;
  const compareDevices = complete(scope) && device && previousDevice && (current.audience_days ?? 0) === 7 && (previous.audience_days ?? 0) === 7;
  const compareReturning = complete(scope) && returning && previousReturning && (current.audience_days ?? 0) === 7 && (previous.audience_days ?? 0) === 7;
  return `<section><h2>訪問者の利用状況</h2><p class="muted">直近7日 ${number(current.audience_days ?? 0)}/7日取得・前の7日 ${number(previous.audience_days ?? 0)}/7日取得。同意済みの訪問セッションを端末と初回・再訪で集計します。</p>${current.audience_days > 0 ? `<div class="split">${comparisonBlock('使用端末別の訪問（セッション）',comparisonRows(labels(device,mappedDevices),labels(previousDevice,mappedDevices),compareDevices),'')}${comparisonBlock('初回・再訪（セッション）',comparisonRows(labels(returning,mappedReturning),labels(previousReturning,mappedReturning),compareReturning),'')}</div>` : '<p class="notice">訪問者属性の集計を待っています。</p>'}<p><a href="/admin/analytics/?view=people">連絡者の登録・相談履歴を見る →</a></p></section>`;
}

export const analyticsPageStyles = `
.comparison{min-width:0}.attention{margin-top:20px;padding:14px 16px;border:1px solid var(--border);border-inline-start:4px solid var(--mark);border-radius:10px;background:var(--surface)}
.comparison h3,.comparison h4{margin:0 0 12px}.split>section{min-width:0}
.comparison .bar-label{overflow-wrap:anywhere}.comparison .bar-value{min-width:50px}.comparison>.more{margin-top:12px}
.bar-label{font-weight:600;line-height:1.45}
.bar-label small{display:block;font-weight:400;color:var(--muted);overflow-wrap:anywhere}
.bar-value strong{font-size:1.06rem;font-weight:750}
.bar-value small{font-weight:500}
.bar-unavailable{font-size:.875rem;color:var(--muted)}
.analytics-disclosure{border:1px solid var(--border);border-radius:10px;background:var(--page)}
.admin-workspace .analytics-disclosure>summary{min-height:44px;padding:11px 14px;font-weight:700}
.analytics-disclosure[open]>summary{border-bottom:1px solid var(--border)}
.admin-workspace .analytics-detail-panel{margin:0;padding:clamp(12px,2vw,18px)}
.analytics-detail-panel>h3{margin:0 0 .5rem}.analytics-detail-panel>p{margin:.4rem 0 1rem}
.traffic-list{display:grid;gap:10px}
.traffic-page{min-width:0;padding:12px 14px;border:1px solid var(--border);border-radius:9px;background:var(--surface)}
.traffic-page-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.55fr);align-items:center;gap:16px}
.traffic-page-label{min-width:0}.admin-workspace .traffic-page-label h4{font-size:1.125rem;margin:0 0 3px;overflow-wrap:anywhere}
.traffic-path{font-size:.875rem;color:var(--muted);margin:0;overflow-wrap:anywhere}
.traffic-metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));margin:0;gap:8px;font-variant-numeric:tabular-nums lining-nums}
.traffic-metrics>div{min-width:0;display:flex;flex-direction:column;justify-content:space-between;padding-inline-start:10px;border-inline-start:1px solid var(--border)}
.traffic-metrics dt{font-size:.875rem;font-weight:600;color:var(--muted);line-height:1.5}
.traffic-metric-value{margin:4px 0 0;display:flex;align-items:baseline;gap:3px;flex-wrap:wrap}
.traffic-metric-value strong{font-size:1.3rem;line-height:1.15;font-weight:750;overflow-wrap:anywhere}
.traffic-metrics>div:first-child strong{font-size:1.5rem}
.traffic-metric-value small{font-weight:500;color:var(--muted)}
.traffic-metrics .traffic-metric-value.unavailable strong{font-size:.875rem;color:var(--muted);font-weight:500}
.traffic-records{margin-top:10px;border-top:1px solid var(--border)}
.traffic-records>summary{min-height:44px;padding:9px 0;color:var(--accent);font-size:.875rem;cursor:pointer;font-weight:650}
.traffic-records>summary>span{font-size:.875rem;color:var(--muted);margin-inline-start:.4rem;font-weight:400}
.traffic-records-content{padding-bottom:4px}
.traffic-records-empty{font-size:.875rem;color:var(--muted);margin:6px 0 0}
.analytics-table-stack{display:grid;gap:14px}
.admin-workspace .analytics-table-stack>section{min-width:0;margin:0;padding:12px;border:1px solid var(--border);border-radius:8px;background:var(--surface)}
.analytics-table-stack h4,.analytics-table-stack h5{margin:0 0 .6rem}
.admin-workspace .data-empty-group{display:grid;gap:3px;margin:12px 0 0;padding:10px 12px;border:1px dashed var(--border);border-radius:8px;background:var(--page);font-size:.875rem}
.data-empty-group strong{font-size:.875rem;font-weight:650;color:var(--muted)}
@media(max-width:780px){
  .traffic-page-row{grid-template-columns:minmax(0,1fr);gap:10px}
  .traffic-metrics>div:first-child{border:0;padding-inline-start:0}
}
@media(max-width:520px){
  .traffic-page{padding:11px}
  .traffic-metrics{gap:5px}
  .traffic-metrics>div{padding-inline-start:6px}
  .traffic-metric-value strong{font-size:1.15rem}
  .traffic-metrics>div:first-child strong{font-size:1.3rem}
}
`;
