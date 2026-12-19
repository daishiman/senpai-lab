import site from '../../site/src/data/site.json' with { type: 'json' };
import interest from '../../site/src/data/interest.json' with { type: 'json' };
import { badge, change, dataTable, escape, finite, number, rankedBars, rate, statTile } from './charts.mjs';

const list = value => Array.isArray(value) ? value : [];
export function searchTotal(rows, index) {
  const values = Object.values(rows ?? {}).map(row => row?.[index]).filter(finite);
  return values.length ? values.reduce((result, value) => result + value, 0) : null;
}
export const searchComparable = scope => Boolean(scope && !scope.missing?.length && !scope.previous_missing?.length &&
  !scope.no_data?.length && !scope.previous_no_data?.length && finite(searchTotal(scope.current, 0)) && finite(searchTotal(scope.previous, 0)));
const complete = scope => scope && !scope.missing?.length && !scope.previous_missing?.length;
const received = scope => scope && Array.isArray(scope.missing) && scope.missing.length < 7;
const n = value => finite(value) ? number(value) : '未取得';
const titleFor = (path, name) => `${interest.links[name] ?? name ?? 'リンク'}（${path}）`;
const pageNames = new Map([
  ['/', 'トップページ'],
  ['/services/', 'サービス一覧'],
  ...site.services.map(service => [`/services/${service.slug}/`, service.title]),
  ['/about/', '事業概要'],
  ['/about/approach/', '支援方針'],
  ['/about/profile/', '代表紹介'],
  ['/works/', '活動・発信'],
  ['/works/hyogo-ai/', '兵庫AI（Hyogo AI）'],
  ['/works/akashi-ai-lab/', '明石AIラボ'],
  ['/works/practice/', '仕事に関する取り組み'],
  ['/articles/', '読みもの'],
  ['/news/', 'お知らせ'],
  ['/faq/', 'よくある質問'],
  ['/contact/', 'ご相談'],
  ['/privacy/', 'プライバシーポリシー'],
  ['/ai-policy/', 'AI活用方針'],
  ['/customer-harassment-policy/', 'カスタマーハラスメントに対する基本方針'],
]);

export const pageName = path => pageNames.get(path);

function comparisonRows(current = {}, previous = {}, comparable, read = value => value) {
  return [...new Set([...Object.keys(current), ...Object.keys(previous)])].map(label => {
    const value = Object.hasOwn(current, label) ? read(current[label]) : comparable ? 0 : null;
    const before = comparable ? Object.hasOwn(previous, label) ? read(previous[label]) : 0 : null;
    return { label, value, previous: before, delta: finite(value) && finite(before) ? value - before : null };
  }).sort((a, b) => (b.value ?? 0) - (a.value ?? 0) || (b.previous ?? 0) - (a.previous ?? 0));
}

function comparisonBlock(title, rows, unit = '回', showPageNames = false) {
  const ranked = rows.slice(0, 8).map(row => {
    const name = showPageNames ? pageName(row.label) : null;
    return name ? { ...row, label: name, detail: row.label } : row;
  });
  return `<section class="comparison"><h3>${escape(title)}</h3>${rankedBars(ranked, { unit })}${rows.length ? `<details class="more"><summary>全${rows.length}件の比較表</summary>${dataTable(['項目', '直近7日', '前の7日', '増減'], rows.map(row => [row.label, n(row.value), n(row.previous), change(row.delta)]))}</details>` : ''}</section>`;
}

export function trafficOverview(scope) {
  if (!received(scope)) return '<section><h2>ページと流入元</h2><p class="notice">Google Analyticsの集計を待っています。</p></section>';
  const current = scope.current, previous = scope.previous;
  const pages = comparisonRows(current.pages, previous.pages, complete(scope), page => page?.views);
  const sources = comparisonRows(current.sources, previous.sources, complete(scope));
  const losses = pages.filter(row => finite(row.delta) && row.delta < 0).sort((a,b) => a.delta - b.delta).slice(0, 5);
  return `<section><h2>どのページに人が集まっているか</h2><p class="muted">${escape(scope.end)}までの直近7日 ${7-scope.missing.length}/7日取得・前の7日 ${7-(scope.previous_missing?.length ?? 0)}/7日取得${complete(scope) ? '' : '（比較待ち）'}</p><div class="split">${comparisonBlock('閲覧されたページ', pages, '回', true)}${comparisonBlock('訪問につながった流入元', sources)}</div>${losses.length ? `<div class="attention"><h3>閲覧が減ったページ</h3>${dataTable(['ページ','閲覧','前の7日','減少'], losses.map(row => [row.label,n(row.value),n(row.previous),change(row.delta)]))}<p class="muted">流入の減少や編集記録をページの詳細で照合できます。</p></div>` : ''}</section>`;
}

export function searchOverview(scope) {
  if (!received(scope)) return '<section><h2>検索での発見</h2><p class="notice">Search Consoleの確定データを待っています。</p></section>';
  const current = scope.current, previous = scope.previous;
  const impressions = rows => searchTotal(rows, 0);
  const clicks = rows => searchTotal(rows, 1);
  const ratio = rows => impressions(rows) > 0 ? clicks(rows) / impressions(rows) : null;
  const compare = searchComparable(scope);
  const tiles = [['表示回数', impressions, 'count'], ['クリック数', clicks, 'count'], ['クリック率', ratio, 'rate']].map(([label, read, kind]) => statTile({ label, value: read(current), previous: read(previous), comparable: compare, kind }));
  return `<section><h2>検索結果からどれだけ訪問されたか</h2><p class="muted">${escape(scope.end)}までの7日間・${7-scope.missing.length}/7日取得（取得行の合計）</p>${!finite(impressions(current)) ? '<p class="notice">取得済み・データ行なし。表示回数やクリック数は未確定です。</p>' : scope.no_data?.length ? `<p class="notice">${number(scope.no_data.length)}日はデータ行がなく、期間比較を待っています。</p>` : ''}<div class="tiles">${tiles.join('')}</div><div class="split">${comparisonBlock('ページ別の検索表示', comparisonRows(current, previous, compare, row => row?.[0]))}${comparisonBlock('ページ別の検索クリック', comparisonRows(current, previous, compare, row => row?.[1]))}</div></section>`;
}

// 現行の各リンク定義を説明する参照表。過去の実際の遷移先とは区別する。
const destinationCatalog = {
  header_contact: '/contact/', footer_contact: '/contact/', home_contact: '/contact/',
  home_harness_detail: `/services/${site.mainService}/`, home_harness_price: `/services/${site.mainService}/#agreement`,
  home_services: '/#services', home_approach: '/about/approach/', home_challenge: '/works/hyogo-ai/#current-challenge',
  home_reading: '/articles/', contact_line: site.contact.lineUrl, contact_form: site.contact.formUrl,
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

export function destinationsPage(scope) {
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
  return `<section><h2>実際にクリックされた遷移先</h2><p class="muted">直近7日 ${number(measuredDays)}/7日取得・前の7日 ${number(previousDays)}/7日取得。登録リンクはページごとに1回、その他のリンクはクリック操作ごとに記録します。</p>
    ${destinations.length ? `${rankedBars(destinations.slice(0,8).map(row => ({label: row.destination, value: row.count, previous:row.prior})), {unit:'回'})}${dataTable(['クリック元','リンク','実測の遷移先','クリック','前期比'],destinations.map(row=>[row.source,interest.links[row.label]??(row.label==='site_link_click'?'その他のリンク':row.label),row.destination,n(row.count),change(row.delta)]),{text:[1,2]})}`:measuredDays>0?'<p class="notice">取得済みの日にクリック先の記録はありません。</p>':'<p class="notice">遷移先の計測結果はまだ取得できていません。計測が接続された後に表示されます。</p>'}</section>
    <section><h2>リンクへの反応と現在の遷移先設定</h2><p class="muted">過去のリンク別クリック集計と、現在のサイトで設定されている遷移先を照合しています。実際に遷移したURLの記録とは別の情報です。</p>${legacy.length ? dataTable(['クリック元','リンク','現在の設定','クリック','表示','クリック率','前期比'],legacy.map(row=>[row.path,interest.links[row.key]??row.key,row.destination,n(row.clicks),n(row.views),rate(row.rate),finite(row.prev)&&finite(row.clicks)?change(row.clicks-row.prev):'—']),{text:[1,2]}) : '<p>リンク集計を待っています。</p>'}
    <details class="more"><summary>現在の全リンク設定</summary>${dataTable(['リンク','遷移先'],Object.entries(destinationCatalog).map(([key,destination])=>[interest.links[key]??key,destination]),{text:[1]})}</details></section>`;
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
.comparison{min-width:0}.attention{margin-top:20px;padding:16px;background:var(--alt);border-radius:8px}
.comparison h3{margin:0 0 12px}.split>section{min-width:0}
.comparison .bar-label{overflow-wrap:anywhere}.comparison .bar-value{min-width:50px}.comparison>.more{margin-top:12px}
.bar-label{font-weight:600;line-height:1.45}
.bar-label small{display:block;font-size:.75rem;font-weight:400;color:var(--muted);overflow-wrap:anywhere}
.bar-value strong{font-size:1.06rem;font-weight:750}
.bar-value small{font-weight:500;font-size:.75rem;color:var(--muted)}
.bar-unavailable{font-size:.8125rem;color:var(--muted)}
.analytics-disclosure{border:1px solid var(--border);border-radius:10px;background:var(--page)}
.admin-workspace .analytics-disclosure>summary{min-height:44px;padding:11px 14px;font-weight:700}
.analytics-disclosure[open]>summary{border-bottom:1px solid var(--border)}
.admin-workspace .analytics-detail-panel{margin:0;padding:clamp(12px,2vw,18px)}
.analytics-detail-panel>h3{margin:0 0 .5rem}.analytics-detail-panel>p{margin:.4rem 0 1rem}
.traffic-list{display:grid;gap:10px}
.traffic-page{min-width:0;padding:12px 14px;border:1px solid var(--border);border-radius:9px;background:var(--surface)}
.traffic-page-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.55fr);align-items:center;gap:16px}
.traffic-page-label{min-width:0}.admin-workspace .traffic-page-label h4{font-size:1.125rem;margin:0 0 3px;overflow-wrap:anywhere}
.traffic-path{font-size:.8125rem;color:var(--muted);margin:0;overflow-wrap:anywhere}
.traffic-metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));margin:0;gap:8px;font-variant-numeric:tabular-nums lining-nums}
.traffic-metrics>div{min-width:0;display:flex;flex-direction:column;justify-content:space-between;padding-inline-start:10px;border-inline-start:1px solid var(--border)}
.traffic-metrics dt{font-size:.75rem;font-weight:600;color:var(--muted);line-height:1.5}
.traffic-metric-value{margin:4px 0 0;display:flex;align-items:baseline;gap:3px;flex-wrap:wrap}
.traffic-metric-value strong{font-size:1.3rem;line-height:1.15;font-weight:750;overflow-wrap:anywhere}
.traffic-metrics>div:first-child strong{font-size:1.5rem}
.traffic-metric-value small{font-size:.75rem;font-weight:500;color:var(--muted)}
.traffic-metric-value.trend-up{color:var(--accent)}.traffic-metric-value.trend-down{color:var(--danger)}
.traffic-metrics .traffic-metric-value.unavailable strong{font-size:.875rem;color:var(--muted);font-weight:500}
.traffic-records{margin-top:10px;border-top:1px solid var(--border)}
.traffic-records>summary{min-height:44px;padding:9px 0;color:var(--accent);font-size:.875rem;cursor:pointer;font-weight:650}
.traffic-records>summary>span{font-size:.75rem;color:var(--muted);margin-inline-start:.4rem;font-weight:400}
.traffic-records-content{padding-bottom:4px}
.traffic-records-empty{font-size:.75rem;color:var(--muted);margin:6px 0 0}
.analytics-table-stack{display:grid;gap:14px}
.admin-workspace .analytics-table-stack>section{min-width:0;margin:0;padding:12px;border:1px solid var(--border);border-radius:8px;background:var(--surface)}
.analytics-table-stack h4,.analytics-table-stack h5{margin:0 0 .6rem}
.admin-workspace .data-empty-group{display:grid;gap:3px;margin:12px 0 0;padding:10px 12px;border:1px dashed var(--border);border-radius:8px;background:var(--page);font-size:.8125rem}
.data-empty-group strong{font-size:.8125rem;font-weight:650;color:var(--muted)}
@media(max-width:780px){
  .traffic-page-row{grid-template-columns:minmax(0,1fr);gap:10px}
  .traffic-metrics>div:first-child{border:0;padding-inline-start:0}
}
@media(max-width:520px){
  .traffic-page{padding:11px}
  .traffic-metrics{gap:5px}
  .traffic-metrics>div{padding-inline-start:6px}
  .traffic-metrics dt{font-size:.7rem}
  .traffic-metric-value strong{font-size:1.15rem}
  .traffic-metrics>div:first-child strong{font-size:1.3rem}
  .traffic-metric-value small{font-size:.7rem}
}
`;
