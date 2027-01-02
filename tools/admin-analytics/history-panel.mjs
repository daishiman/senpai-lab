import { addDays, validDay } from './case-store.mjs';
import { change, dataTable, escape, finite, lineChart, number, rate, signalIcon, tableFrame } from './charts.mjs';
import { describe, judge } from './signals.mjs';
import { reviewBadge } from './review-panel.mjs';

const METRICS = {
  sessions: { label: 'セッション', source: 'ga', unit: '回' },
  views: { label: 'ページ閲覧', source: 'ga', unit: '回' },
  active_users: { label: 'アクティブユーザー', source: 'ga', unit: '人', average: true },
  new_users: { label: '新規ユーザー', source: 'ga', unit: '人' },
  impressions: { label: '検索表示', source: 'search', unit: '回' },
  clicks: { label: '検索クリック', source: 'search', unit: '回' },
  ctr: { label: '検索クリック率', source: 'search', ratio: true },
  ai_impressions: { label: '生成AI面の表示', source: 'search', unit: '回' },
  ai_clicks: { label: '生成AI面のクリック', source: 'search', unit: '回' },
};
const RANGES = [['7', '7日'], ['28', '28日'], ['90', '90日'], ['365', '1年'], ['all', '全期間']];
const numberDays = (start, end) => Math.round((Date.parse(end) - Date.parse(start)) / 86400000) + 1;
const sum = values => values.reduce((result, value) => result + value, 0);
const formatValue = (value, metric) => metric.ratio ? rate(value) : finite(value) ? `${number(value)}${metric.unit}` : '未取得';

function link(view, range, metric, audienceRange) {
  const query = new URLSearchParams({ view, range, metric });
  if (view === 'audience' && ['7', '28'].includes(audienceRange)) query.set('audience_range', audienceRange);
  return `/admin/analytics/?${query}`;
}

function options(items, active, view, range, metric, name, audienceRange) {
  return `<div class="segment-control" role="group" aria-label="${name === 'range' ? '表示期間' : '表示指標'}">${items.map(([key, label]) => `<a href="${escape(link(view, name === 'range' ? key : range, name === 'metric' ? key : metric, audienceRange))}"${key === active ? ' aria-current="true"' : ''}>${escape(label)}</a>`).join('')}</div>`;
}

function read(trend, indices, key, day) {
  const index = indices.get(day);
  if (index === undefined) return null;
  const value = trend[key]?.[index];
  return finite(value) && value >= 0 ? value : null;
}

function collect(trend, indices, start, end, metricKey, metric) {
  const days = Array.from({ length: Math.max(0, numberDays(start, end)) }, (_, index) => addDays(start, index));
  return days.map(day => {
    if (metric.ratio) {
      const impressions = read(trend, indices, 'impressions', day);
      const clicks = read(trend, indices, 'clicks', day);
      return { day, value: finite(impressions) && finite(clicks) && impressions > 0 && clicks <= impressions ? clicks / impressions : null, impressions, clicks };
    }
    return { day, value: read(trend, indices, metricKey, day) };
  });
}

function summary(rows, metric) {
  const known = rows.filter(row => metric.ratio ? finite(row.impressions) && finite(row.clicks) && row.clicks <= row.impressions : finite(row.value));
  const total = sum(known.map(row => row.value ?? 0));
  let value = null;
  // 率の分母。良し悪しの判定とグラフの平均でも、この値を重みに使う。
  const impressions = metric.ratio ? sum(known.map(row => row.impressions)) : null;
  if (known.length) {
    if (metric.ratio) value = impressions > 0 ? sum(known.map(row => row.clicks)) / impressions : null;
    else value = metric.average ? total / known.length : total;
  }
  return { value, count: known.length, total: rows.length, impressions };
}

function bucketRows(rows, metric) {
  // 90日以上は日付が読める間隔へまとめる。欠測を完全な期間の値に見せない。
  const size = rows.length <= 90 ? 1 : rows.length <= 370 ? 7 : Math.max(28, Math.ceil(rows.length / 80));
  if (size === 1) return { rows, size };
  const buckets = [];
  for (let end = rows.length; end > 0; end -= size) {
    const group = rows.slice(Math.max(0, end - size), end);
    const result = summary(group, metric);
    buckets.unshift({ day: group.at(-1).day, from: group[0].day, coverage: result.count, expected: group.length, impressions: result.impressions, value: group.length === size && result.count === size ? result.value : null });
  }
  return { rows: buckets, size };
}

export function trendPage(trend, params = new URLSearchParams(), view = 'trend', review = () => '') {
  const available = Array.isArray(trend?.days) ? trend.days.filter(validDay).sort() : [];
  if (!available.length) return '<section><h2>推移の記録</h2><p class="notice">日次集計の初回保存を待っています。</p></section>';
  const requestedRange = params.get('range');
  const range = RANGES.some(([name]) => name === requestedRange) ? requestedRange : '28';
  const metricKeys = view === 'audience' ? ['active_users', 'new_users'] : ['sessions', 'views', 'impressions', 'clicks', 'ctr', 'ai_impressions', 'ai_clicks'];
  const requestedMetric = params.get('metric');
  const metricKey = metricKeys.includes(requestedMetric) ? requestedMetric : metricKeys[0];
  const metric = METRICS[metricKey];
  const end = validDay(trend[metric.source === 'ga' ? 'ga_end' : 'search_end']) ? trend[metric.source === 'ga' ? 'ga_end' : 'search_end'] : available.at(-1);
  const first = available[0];
  if (end < first) return '<section><p class="notice">この指標の取得期間がありません。</p></section>';
  const length = range === 'all' ? numberDays(first, end) : Number(range);
  const start = addDays(end, 1 - length);
  const indices = new Map(trend.days.map((day, index) => [day, index]));
  const current = collect(trend, indices, start, end, metricKey, metric);
  const previous = range === 'all' ? [] : collect(trend, indices, addDays(start, -length), addDays(start, -1), metricKey, metric);
  const now = summary(current, metric), before = summary(previous, metric);
  const baseline = trend.search_comparison_start;
  const excluded = metric.source === 'search' && validDay(baseline) && (previous[0]?.day ?? start) < baseline;
  const comparable = !excluded && now.count === now.total && before.total > 0 && before.count === before.total && finite(now.value) && finite(before.value);
  const difference = comparable ? now.value - before.value : null;
  const deltaText = !comparable ? (excluded ? '保留' : range === 'all' ? '全期間表示' : '前期の取得完了待ち') : metric.ratio ? `${change(Math.round(difference * 1000) / 10)}ポイント` : `${change(difference)}${metric.unit}${before.value > 0 ? `（${change(Math.round(difference / before.value * 1000) / 10)}%）` : ''}`;
  const note = excluded ? `${baseline}より前は自動検索が混ざるため、比較を保留します。` : range === 'all' ? '最初の記録から表示' : '同じ日数が取得済みの場合に比較';
  const tone = comparable ? judge(now.value, before.value, metric.ratio ? { kind: 'rate', trials: [now.impressions, before.impressions] } : {}) : null;
  const shown = tone && tone !== 'info' ? describe(tone, difference) : null;
  const deltaClass = shown ? ` class="signal-${tone}"` : '';
  const deltaMark = shown ? `${signalIcon(shown.icon)}<span class="visually-hidden">${shown.word}、</span>` : '';
  const buckets = bucketRows(current, metric);
  const periodLabel = metric.average ? '1日平均' : metric.ratio ? '期間クリック率' : '期間合計';
  const chartTitle = `${metric.label}${buckets.size > 1 ? `・${buckets.size}日ごとの${metric.average ? '平均' : metric.ratio ? '率' : '合計'}` : 'の推移'}`;
  const chart = lineChart({ title: chartTitle, days: buckets.rows.map(row => row.day), values: buckets.rows.map(row => row.value), format: metric.ratio ? rate : number,
    weights: metric.ratio ? buckets.rows.map(row => row.impressions) : null,
    note: `${start} 〜 ${end}`, compare: !excluded, showReference: !excluded && buckets.size === 1, dateLabel: buckets.size === 1 ? '日付' : '期間終了日' });
  const caption = `${metric.label}の日別の記録（${start} 〜 ${end}）`;
  const dailyRows = current.slice().reverse();
  const controls = view === 'audience' ? dailyRows.map(row => review('audience', row.day, `visitors-${row.day}`)) : [];
  const reviewCount = controls.filter(Boolean).length;
  const records = reviewCount ? tableFrame(caption, ['日付', metric.label, '確認'], dailyRows.map((row, index) =>
    `<tr id="visitors-${row.day}"><th scope="row">${escape(row.day)}</th><td class="num">${escape(formatValue(row.value, metric))}</td><td>${controls[index]}</td></tr>`).join(''), { numeric: [1] }) :
    dataTable(['日付', metric.label], dailyRows.map(row => [row.day, formatValue(row.value, metric)]), { caption });
  return `<section class="history-panel"><div class="panel-top"><div><h2>${escape(metric.label)}の推移</h2><p class="muted">保存済み ${escape(first)} 〜 ${escape(end)}</p></div>${options(RANGES, range, view, range, metricKey, 'range', params.get('audience_range'))}</div>
    ${options(metricKeys.map(key => [key, METRICS[key].label]), metricKey, view, range, metricKey, 'metric', params.get('audience_range'))}
    <div class="history-main"><div class="history-kpis"><div><span>${periodLabel}（取得分）</span><strong>${formatValue(now.value, metric)}</strong><small>${now.count}/${now.total}日取得</small></div><div><span>前の同期間</span><strong>${formatValue(before.value, metric)}</strong><small>${before.total ? `${before.count}/${before.total}日取得` : '比較期間なし'}</small></div><div><span>増減</span><strong${deltaClass}>${deltaMark}${escape(deltaText)}</strong><small>${escape(note)}</small></div></div>
    ${chart}</div><p class="muted">${buckets.size > 1 ? `グラフは${buckets.size}日単位。欠測のある区間と端の短い区間は空欄です。` : '値のない日は未取得です。'}${metric.average ? ' 日ごとの人数の平均で、期間内の重複のない人数ではありません。' : ''}</p>${buckets.size > 1 || reviewCount ? `<details class="more history-records"><summary>日別の記録をすべて表示（${current.length}日）${reviewBadge(reviewCount)}</summary>${records}</details>` : ''}</section>`;
}

export const historyStyles = `
.panel-top{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap}.panel-top h2{margin-bottom:4px}.panel-top p{margin:0}.segment-control{display:flex;flex-wrap:wrap;gap:5px;margin:0 0 16px}.segment-control a{display:inline-flex;align-items:center;min-height:40px;justify-content:center;border:1px solid var(--border);padding:6px 12px;text-decoration:none;font-size:14px;border-radius:6px;background:var(--surface);white-space:nowrap;color:var(--ink)}.segment-control a[aria-current=true]{background:var(--accent);border-color:var(--accent);color:var(--on-accent);font-weight:700}.segment-control a:hover:not([aria-current=true]){background:var(--alt)}.history-kpis{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin:16px 0}.history-kpis>div{display:grid;align-content:start;gap:5px;min-width:0;padding:16px}.history-kpis span{color:var(--muted);font-size:14px}.history-kpis strong{font-size:clamp(20px,2.5vw,28px);font-variant-numeric:tabular-nums;overflow-wrap:anywhere}.history-kpis strong[class*=signal-]{color:var(--tone)}.history-kpis .signal-icon{margin-inline-end:.25em;color:var(--mark)}.history-panel .chart{max-width:100%;min-width:0;padding:16px}@media(min-width:1100px){.history-main{display:grid;grid-template-columns:minmax(0,1fr) 17rem;gap:20px;align-items:start}.history-main>.chart{order:-1}.history-main .history-kpis{grid-template-columns:minmax(0,1fr);gap:10px}.history-panel .chart .axis{font-size:6px}.history-panel .chart .value{font-size:7.5px}}.history-records .table-wrap{max-height:520px;overflow:auto}.history-records thead{position:sticky;top:0}@media(max-width:650px){.history-kpis{grid-template-columns:1fr;gap:8px}.history-kpis>div{padding:12px;grid-template-columns:1fr auto;align-items:center}.history-kpis small{grid-column:1/-1}.history-panel .chart{padding:10px}}
`;
