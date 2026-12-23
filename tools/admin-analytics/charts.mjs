// 管理者画面のグラフ部品。CSPでスクリプトを禁止しているため、SVGとCSSだけで表示・ホバー・表の切替を行う。
// 色はデータの役割で決める。前期は文脈のグレー、状態色はアイコンとラベルを必ず伴う。
import theme from '../../site/src/data/theme.json' with { type: 'json' };

export const colors = {
  data: theme.accent, wash: theme.surfaceAlt, context: theme.chartContext,
  grid: theme.border, axis: theme.chartContext, ink: theme.text, muted: theme.muted, surface: theme.surface, lag: theme.surfaceAlt,
};

export const statuses = {
  good: { color: theme.accent, icon: '✓' },
  warning: { color: theme.warning, icon: '!' },
  serious: { color: theme.serious, icon: '▲' },
  critical: { color: theme.danger, icon: '✕' },
  neutral: { color: theme.muted, icon: '–' },
};

export function escape(value) {
  return String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
}

export function externalLink(value) {
  try {
    const url = new URL(value);
    if (['https:', 'http:'].includes(url.protocol) && !url.username && !url.password) {
      return `<a href="${escape(url.href)}" target="_blank" rel="noopener noreferrer">${escape(value)}</a>`;
    }
  } catch { /* URLではないセルは通常のテキストとして表示する。 */ }
  return escape(value);
}

export const finite = value => typeof value === 'number' && Number.isFinite(value);
export const number = value => finite(value) && value >= 0 ? value.toLocaleString('ja-JP', { maximumFractionDigits: 1 }) : '—';
export const change = value => finite(value) ? `${value > 0 ? '+' : ''}${value.toLocaleString('ja-JP', { maximumFractionDigits: 1 })}` : '—';
export const rate = value => finite(value) && value >= 0 && value <= 1 ? `${number(value * 100)}%` : '—';
export const shortDate = day => typeof day === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(day) ? `${Number(day.slice(5, 7))}/${Number(day.slice(8, 10))}` : '';

export function badge(kind, label) {
  const status = statuses[kind] ?? statuses.neutral;
  return `<span class="badge" style="--status:${status.color}"><span class="badge-icon" aria-hidden="true">${status.icon}</span>${escape(label)}</span>`;
}

export function meter(value, max, label) {
  const ratio = finite(value) && finite(max) && max > 0 ? Math.max(0, Math.min(1, value / max)) : 0;
  return `<span class="meter" role="img" aria-label="${escape(label)}"><span style="width:${(ratio * 100).toFixed(1)}%"></span></span>`;
}

// データが無いときは「データなし」と理由を文字で示し、空の表や図を描かない。
export function emptyData(reason = '取得済みのデータがありません。') {
  return `<p class="data-empty muted"><strong class="data-empty-label">データなし</strong>${escape(reason)}</p>`;
}

// 表には必ず caption を付ける。見出しと重なるため caption は画面上で隠し、読み上げに使う。
// 狭い画面で横にはみ出す表は、キーボードで横に動かせるよう容器にフォーカスを当てられるようにする。
// 行の中身（リンクやバッジを含む HTML）を呼出元が組む表も、外枠はこの関数で作る。body は呼出元がエスケープ済みの行。
export function tableFrame(name, columns, body, { numeric = [], className = '', stacked = false } = {}) {
  const head = columns.map((col, index) => `<th scope="col"${stacked ? ' role="columnheader"' : ''}${numeric.includes(index) ? ' class="num"' : ''}>${escape(col)}</th>`).join('');
  return `<div class="${['table-wrap', className, stacked && 'stacked-table'].filter(Boolean).join(' ')}" role="region" tabindex="0" aria-label="${escape(name)}"><table${stacked ? ' role="table"' : ''}><caption class="visually-hidden">${escape(name)}</caption><thead${stacked ? ' role="rowgroup"' : ''}><tr${stacked ? ' role="row"' : ''}>${head}</tr></thead><tbody${stacked ? ' role="rowgroup"' : ''}>${body}</tbody></table></div>`;
}

export function dataTable(columns, rows, { caption = '', text = [], empty = '', links = [], stacked = columns.length >= 5 } = {}) {
  if (!rows.length) return emptyData(empty || undefined);
  const align = index => index && !text.includes(index) ? ' class="num"' : '';
  const numeric = columns.map((_, index) => index).filter(index => align(index));
  const body = rows.map(row => `<tr${stacked ? ' role="row"' : ''}>${row.map((cell, index) => {
    const content = links.includes(index) ? externalLink(cell) : escape(cell);
    return index ? `<td${stacked ? ` role="cell" data-column-label="${escape(columns[index])}"` : ''}${align(index)}>${content}</td>` : `<th scope="row"${stacked ? ' role="rowheader"' : ''}>${content}</th>`;
  }).join('')}</tr>`).join('');
  return tableFrame(caption || `${columns.join('・')}の表`, columns, body, { numeric, stacked });
}

export function tableView(columns, rows, { label = '表で見る', text = [], caption = '' } = {}) {
  return `<details class="table-view"><summary>${escape(label)}</summary>${dataTable(columns, rows, { text, caption })}</details>`;
}

function niceMax(value) {
  if (!(value > 0)) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  return [1, 2, 2.5, 5, 10].map(step => step * power).find(step => step >= value);
}

// null を途切れとして扱い、連続した区間ごとに線を引く。
function segments(values) {
  const result = [];
  let current = [];
  values.forEach((value, index) => {
    if (finite(value)) current.push([index, value]);
    else if (current.length) { result.push(current); current = []; }
  });
  if (current.length) result.push(current);
  return result;
}

export function average(values, count = 7) {
  const recent = values.filter(finite).slice(-count);
  return recent.length ? recent.reduce((sum, value) => sum + value, 0) / recent.length : null;
}

export function sparkline(values, label) {
  const width = 120, height = 32, pad = 3;
  const known = values.filter(finite);
  if (!known.length) return `<p class="spark-empty muted">${escape(label)}：データなし（未取得）</p>`;
  const max = Math.max(...known, 0) || 1;
  const x = index => pad + index * (width - pad * 2) / Math.max(values.length - 1, 1);
  const y = value => height - pad - value / max * (height - pad * 2);
  const paths = segments(values).map(part => part.length === 1
    ? `<circle cx="${x(part[0][0]).toFixed(1)}" cy="${y(part[0][1]).toFixed(1)}" r="1.5" fill="${colors.data}"/>`
    : `<path d="${part.map(([index, value], i) => `${i ? 'L' : 'M'}${x(index).toFixed(1)} ${y(value).toFixed(1)}`).join('')}" fill="none" stroke="${colors.data}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>`).join('');
  const missing = values.length - known.length;
  const description = `${label}。最小 ${number(Math.min(...known))}、最大 ${number(Math.max(...known))}、最新 ${number(known.at(-1))}${missing ? `、未取得 ${missing}日` : ''}。`;
  return `<svg class="spark" viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" role="img" aria-label="${escape(description)}"><title>${escape(description)}</title>${paths}</svg>`;
}

export function delta(current, previous, comparable, kind = 'count') {
  if (!comparable || !finite(current) || !finite(previous)) return '<span class="delta muted">比較待ち</span>';
  const diff = current - previous;
  const text = kind === 'rate' ? `${change(Math.round(diff * 1000) / 10)}pt`
    : `${change(diff)}${previous > 0 ? `（${diff > 0 ? '+' : ''}${(diff / previous * 100).toLocaleString('ja-JP', { maximumFractionDigits: 0 })}%）` : ''}`;
  const [tone, icon] = diff > 0 ? ['good', '▲'] : diff < 0 ? ['critical', '▼'] : ['neutral', '＝'];
  return `<span class="delta"><span class="delta-icon" style="color:${statuses[tone].color}" aria-hidden="true">${icon}</span>${text}<small>前の7日比</small></span>`;
}

export function statTile({ label, value, previous, comparable, spark, kind = 'count', note = '' }) {
  const format = kind === 'rate' ? rate : number;
  return `<div class="tile"><span class="tile-label">${escape(label)}</span><strong class="tile-value">${format(value)}</strong>${note ? `<span class="delta muted">${escape(note)}</span>` : delta(value, previous, comparable, kind)}${spark ? sparkline(spark, `${label}の28日推移`) : ''}</div>`;
}

/**
 * 日ごとの推移（1指標・1軸）。欠測は線を途切れさせ、検索の確定待ち期間は網掛けで示す。
 * ホバーした日にガイド線と値（SVGの title）を出し、表で見る切替を添える。
 */
export function lineChart({ title, days, values, format = number, pendingFrom = null, note = '', showReference = true, dateLabel = '日付', empty = '' }) {
  const width = 320, height = 160, left = 38, right = 12, top = 14, bottom = 24;
  const plotWidth = width - left - right, plotHeight = height - top - bottom;
  const known = values.filter(finite);
  const caption = `<figcaption><strong>${escape(title)}</strong>${note ? `<small>${escape(note)}</small>` : ''}</figcaption>`;
  // 値が1つも無いときは軸だけの図を描かず、理由を文字で示す。
  if (!known.length) return `<figure class="chart chart-empty">${caption}${emptyData(empty || `${title}：この期間に取得済みのデータがありません。`)}</figure>`;
  const max = niceMax(Math.max(...known, 0));
  const step = plotWidth / Math.max(days.length - 1, 1);
  const x = index => left + index * step;
  const y = value => top + plotHeight - value / max * plotHeight;
  const ticks = [0, max / 2, max];
  const grid = ticks.map(tick => `<line x1="${left}" x2="${width - right}" y1="${y(tick).toFixed(1)}" y2="${y(tick).toFixed(1)}" stroke="${tick ? colors.grid : colors.axis}" vector-effect="non-scaling-stroke"/><text x="${left - 6}" y="${(y(tick) + 4).toFixed(1)}" text-anchor="end" class="axis">${escape(format(tick))}</text>`).join('');
  const labels = [0, Math.floor((days.length - 1) / 2), days.length - 1].filter((value, index, list) => list.indexOf(value) === index)
    .map(index => `<text x="${x(index).toFixed(1)}" y="${height - 8}" text-anchor="${index === 0 ? 'start' : index === days.length - 1 ? 'end' : 'middle'}" class="axis">${escape(shortDate(days[index]))}</text>`).join('');
  const pendingIndex = pendingFrom ? days.findIndex(day => day > pendingFrom) : -1;
  const pending = pendingIndex >= 0
    ? `<rect x="${(x(pendingIndex) - step / 2).toFixed(1)}" y="${top}" width="${(width - right - x(pendingIndex) + step / 2).toFixed(1)}" height="${plotHeight}" fill="${colors.lag}" opacity=".7"/><text x="${(width - right).toFixed(1)}" y="${top - 4}" text-anchor="end" class="axis">確定待ち</text>`
    : '';
  const parts = segments(values);
  const area = parts.filter(part => part.length > 1).map(part => `<path d="M${x(part[0][0]).toFixed(1)} ${y(0).toFixed(1)}${part.map(([index, value]) => `L${x(index).toFixed(1)} ${y(value).toFixed(1)}`).join('')}L${x(part.at(-1)[0]).toFixed(1)} ${y(0).toFixed(1)}Z" fill="${colors.wash}"/>`).join('');
  const lines = parts.map(part => part.length === 1
    ? `<circle cx="${x(part[0][0]).toFixed(1)}" cy="${y(part[0][1]).toFixed(1)}" r="2.5" fill="${colors.data}"/>`
    : `<path d="${part.map(([index, value], i) => `${i ? 'L' : 'M'}${x(index).toFixed(1)} ${y(value).toFixed(1)}`).join('')}" fill="none" stroke="${colors.data}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>`).join('');
  const mean = showReference ? average(values) : null;
  const reference = finite(mean) && known.length >= 2
    ? `<line x1="${left}" x2="${width - right}" y1="${y(mean).toFixed(1)}" y2="${y(mean).toFixed(1)}" stroke="${colors.muted}" stroke-width="1.5" stroke-dasharray="4 3" vector-effect="non-scaling-stroke"/><text x="${left + 4}" y="${(y(mean) - 5).toFixed(1)}" class="ref">直近7日平均 ${escape(format(mean))}</text>`
    : '';
  const lastIndex = values.findLastIndex(finite);
  const last = `<circle cx="${x(lastIndex).toFixed(1)}" cy="${y(values[lastIndex]).toFixed(1)}" r="4" fill="${colors.data}" stroke="${colors.surface}" stroke-width="2"/><text x="${(x(lastIndex) - 7).toFixed(1)}" y="${(y(values[lastIndex]) - 8).toFixed(1)}" text-anchor="end" class="value">${escape(format(values[lastIndex]))}</text>`;
  const hits = days.map((day, index) => {
    const value = values[index];
    const marker = finite(value) ? `<circle class="guide" cx="${x(index).toFixed(1)}" cy="${y(value).toFixed(1)}" r="4" fill="${colors.data}" stroke="${colors.surface}" stroke-width="2"/>` : '';
    return `<g class="hit"><title>${escape(`${shortDate(day)} ${title} ${finite(value) ? format(value) : '未取得'}`)}</title><rect x="${(x(index) - step / 2).toFixed(1)}" y="${top}" width="${step.toFixed(1)}" height="${plotHeight}" fill="transparent"/><line class="guide" x1="${x(index).toFixed(1)}" x2="${x(index).toFixed(1)}" y1="${top}" y2="${top + plotHeight}" stroke="${colors.muted}" vector-effect="non-scaling-stroke"/>${marker}</g>`;
  }).join('');
  const missing = values.filter(value => !finite(value)).length;
  const summary = `${title}。${shortDate(days[0])}から${shortDate(days.at(-1))}、最新 ${format(values[lastIndex])}${finite(mean) ? `、直近7日平均 ${format(mean)}` : ''}、未取得 ${missing}${dateLabel === '日付' ? '日' : '区間'}。`;
  return `<figure class="chart">${caption}
    <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${escape(summary)}"><title>${escape(summary)}</title>${pending}${grid}${labels}${area}${reference}${lines}${last}${hits}</svg>
    ${tableView([dateLabel, title], days.map((day, index) => [day, finite(values[index]) ? format(values[index]) : '未取得']).reverse(), { caption: `${title}（${dateLabel}ごとの値）` })}</figure>`;
}

/** 今期の棒（緑）と前期の目印（グレー）を同じ軸で並べる。数値は常に文字で添える。 */
export function rankedBars(rows, { unit = '', previousLabel = '前の7日', format = number } = {}) {
  if (!rows.length) return emptyData();
  const max = niceMax(Math.max(...rows.flatMap(row => [row.value, row.previous]).filter(finite), 0));
  const hasPrevious = rows.some(row => finite(row.previous));
  const legend = hasPrevious ? `<p class="legend"><span><i class="swatch" style="background:${colors.data}"></i>直近7日</span><span><i class="swatch tick" style="background:${colors.context}"></i>${escape(previousLabel)}</span></p>` : '';
  return `${legend}<ol class="bars">${rows.map(row => {
    const width = finite(row.value) ? row.value / max * 100 : 0;
    const marker = finite(row.previous) ? `<i class="bar-previous" style="left:${(row.previous / max * 100).toFixed(1)}%;background:${colors.context}" title="${escape(`${previousLabel} ${format(row.previous)}${unit}`)}"></i>` : '';
    const diff = finite(row.previous) && finite(row.value) ? `<small>前期比 ${change(row.value - row.previous)}</small>` : '';
    const value = finite(row.value) ? `<strong>${format(row.value)}</strong>${escape(unit)}` : '<span class="bar-unavailable">未取得</span>';
    return `<li><span class="bar-label">${escape(row.label)}${row.detail ? `<small>${escape(row.detail)}</small>` : ''}</span><span class="bar-track"><span class="bar" style="width:${width.toFixed(1)}%;background:${colors.data}"></span>${marker}</span><span class="bar-value">${value}${diff}</span></li>`;
  }).join('')}</ol>`;
}

export const chartStyles = `
.badge{display:inline-flex;align-items:center;gap:6px;padding:2px 10px 2px 4px;border:1px solid var(--status);border-radius:999px;background:color-mix(in srgb,var(--status) 12%,var(--surface));font-size:13px;line-height:1.6;white-space:nowrap;color:var(--ink)}
.badge-icon{display:inline-grid;place-items:center;width:18px;height:18px;border-radius:50%;background:var(--status);color:var(--on-accent);font-size:11px;font-weight:700}
.meter{display:block;height:8px;border-radius:4px;background:${colors.grid};overflow:hidden;min-width:60px}.meter span{display:block;height:100%;border-radius:0 4px 4px 0;background:${colors.data}}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr));gap:12px}
.tile{display:grid;gap:4px;align-content:start;padding:16px;border:1px solid var(--border);border-radius:14px;background:var(--surface)}
.tile-label{font-size:14px;color:var(--muted)}.tile-value{font-size:30px;line-height:1.15;font-variant-numeric:tabular-nums}.tile-value small{font-size:14px;margin-left:2px}
.delta{font-size:14px;font-variant-numeric:tabular-nums;display:flex;gap:4px;align-items:baseline;flex-wrap:wrap}.delta small{color:var(--muted);font-size:12px}
.spark{width:100%;height:32px;margin-top:6px}
.charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(320px,100%),1fr));gap:16px}
.chart{margin:0;padding:14px;border:1px solid var(--border);border-radius:14px;background:var(--surface);min-width:0}
.chart figcaption{display:flex;justify-content:space-between;gap:8px;align-items:baseline;flex-wrap:wrap;margin-bottom:4px}.chart figcaption small{color:var(--muted);font-size:12px}
.chart svg{display:block;width:100%;height:auto;overflow:visible}
.chart .axis{font-size:10px;fill:var(--muted)}.chart .ref{font-size:10px;fill:var(--muted);paint-order:stroke;stroke:var(--surface);stroke-width:3px;stroke-linejoin:round}.chart .value{font-size:11px;font-weight:700;fill:var(--ink);paint-order:stroke;stroke:var(--surface);stroke-width:3px;stroke-linejoin:round}
.hit .guide{opacity:0}.hit:hover .guide{opacity:1}
.table-view{margin-top:6px}.table-view summary{cursor:pointer;color:var(--accent);font-size:13px;width:max-content}.table-view summary:focus-visible{outline:3px solid var(--accent);outline-offset:2px}.table-view table{margin-top:8px;font-size:13px}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:13px;color:var(--muted);margin:0 0 8px}.legend span{display:inline-flex;align-items:center;gap:6px}.swatch{display:inline-block;width:12px;height:12px;border-radius:3px}.swatch.tick{width:3px;height:14px;border-radius:1px}
.bars{list-style:none;margin:0;padding:0;display:grid;gap:8px}.bars li{display:grid;grid-template-columns:minmax(0,11rem) minmax(80px,1fr) auto;gap:10px;align-items:center}
.bar-label{font-size:14px;overflow-wrap:anywhere}.bar-track{position:relative;height:20px;border-radius:4px;background:color-mix(in srgb,${colors.grid} 50%,transparent)}
.bar{position:absolute;left:0;top:3px;height:14px;border-radius:0 4px 4px 0}.bar-previous{position:absolute;top:0;width:3px;height:20px;margin-left:-1px;border-radius:1px;box-shadow:0 0 0 2px var(--surface)}
.bar-value{font-size:14px;font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}.bar-value small{display:block;font-size:12px;color:var(--muted)}
.visually-hidden{position:absolute!important;width:1px;height:1px;margin:-1px;padding:0;border:0;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.table-wrap{position:relative}.table-wrap:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.data-empty-label{margin-right:.5em;color:var(--ink);font-weight:700}.spark-empty{margin:6px 0 0;font-size:12px}.chart-empty .data-empty{margin:8px 0 0}
@media (max-width:520px){.bars li{grid-template-columns:1fr auto}.bar-track{grid-column:1 / -1;grid-row:2}
  .table-wrap table{min-width:0}.table-wrap :is(th,td){padding:8px}.table-wrap :is(th,td):not(.num){min-width:7.5em}.table-wrap thead .num{white-space:normal;min-width:4.5em}
  .chart .axis,.chart .ref{font-size:12px}.chart .value{font-size:13px}}
`;
