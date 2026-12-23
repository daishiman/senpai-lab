import monitoring from '../../knowledge/monitoring/catalog.json' with { type: 'json' };
import { escape, number, tableFrame } from './charts.mjs';
import { pageKey } from './analytics-pages.mjs';

const ORIGIN = 'https://senpai-lab.com';
const HOUR = 3_600_000;
const MAX_BODY = 2_000_000;
const MAX_ENCODED = 250_000;
const MAX_ROWS = 5000;
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const count = value => Number.isSafeInteger(value) && value >= 0;
const requireValid = value => { if (!value) throw new Error('速報の形式を確認できません'); };

// Date.parseだけでは存在しない日が翌月へ繰り上がるため、JSTの表記を往復検証する。
function instant(value, hourly = false) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+09:00$/.test(value)) return null;
  const time = Date.parse(value);
  if (!Number.isFinite(time) || new Date(time + 9 * HOUR).toISOString().slice(0, 19) !== value.slice(0, 19) ||
      (hourly && !value.endsWith(':00:00+09:00'))) return null;
  return time;
}

function day(value) {
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)
    ? instant(`${value}T00:00:00+09:00`, true) : null;
}

function policy() {
  const value = monitoring.ga4_hourly_policy;
  const comparison = monitoring.ga4_comparison_policy;
  requireValid(value?.origin === ORIGIN && value.timezone === 'Asia/Tokyo' && comparison?.origin === ORIGIN);
  const from = instant(value.from, true), verified = instant(value.self_exclusion_verified_at);
  requireValid(from !== null && verified !== null && verified < from && day(comparison.from) !== null);
  return {from: value.from, comparison_from: comparison.from};
}

function safePath(value) {
  if (typeof value !== 'string' || value.length > 2048 || !value.startsWith('/') || value.includes('//')) return null;
  let decoded;
  try { decoded = decodeURIComponent(value); } catch { return null; }
  if (/[?#\\\s<>"'`\u0000-\u001f\u007f%:]/.test(decoded) || /%2f/i.test(value) ||
      decoded.split('/').some(part => part === '.' || part === '..') || /^\/(admin|api)(\/|$)/i.test(decoded)) return null;
  return pageKey(value);
}

// 収集時に対象外とした行と、個人情報の可能性がある部分を伏せた行。どのページかを特定できない。
function unattributed(value) {
  return value === '(対象外)' || (typeof value === 'string' && value.split('/').includes(':redacted') &&
    safePath(value.split('/').map(part => part === ':redacted' ? 'redacted' : part).join('/')) !== null);
}

async function decode(payload) {
  requireValid(typeof payload === 'string' && payload.length <= MAX_ENCODED + 100);
  const packet = JSON.parse(payload);
  requireValid(object(packet) && packet.encoding === 'gzip+base64' && typeof packet.body === 'string' &&
    packet.body.length > 0 && packet.body.length <= MAX_ENCODED &&
    /^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/.test(packet.body));
  const binary = atob(packet.body);
  requireValid(btoa(binary) === packet.body);
  const bytes = Uint8Array.from(binary, character => character.charCodeAt(0));
  // NodeとCloudflare共通のWeb Streamsで展開し、展開後の巨大化も途中で打ち切る。
  const reader = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip')).getReader();
  const chunks = [];
  let size = 0;
  try {
    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_BODY) {
        await reader.cancel();
        throw new Error('速報の展開上限を超えました');
      }
      chunks.push(value);
    }
  } finally { reader.releaseLock(); }
  const result = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) { result.set(chunk, offset); offset += chunk.byteLength; }
  return JSON.parse(new TextDecoder('utf-8', {fatal: true}).decode(result));
}

function empty(status, rules, reason = status) {
  return {status, reason, origin: ORIGIN, ...rules, provisional: true, separate_from_daily: true,
    checked_at: null, reached_at: null, pages: [], views: null};
}

function aggregate(record, stored, rules) {
  const checked = instant(record?.checked_at);
  requireValid(object(record) && record.origin === ORIGIN && checked !== null &&
    stored.record_key === record.checked_at && instant(stored.updated_at) !== null && object(record.reports));
  const base = {...empty('unreflected', rules), checked_at: record.checked_at};
  const report = record.reports.pages;
  requireValid(object(report));
  // エラー本文、割当量、他レポート、自己アクセスを含む原行を戻り値へ持ち出さない。
  if (['not_configured', 'unavailable', 'quota_wait'].includes(report.status)) {
    return {...base, status: report.status === 'quota_wait' ? 'limited' : report.status, reason: report.status};
  }
  requireValid(['ok', 'no_rows', 'limited'].includes(report.status) && report.timezone === 'Asia/Tokyo' &&
    report.state === 'provisional' && JSON.stringify(report.dimensions) === '["dateHour","pagePath"]' &&
    JSON.stringify(report.metrics) === '["screenPageViews","userEngagementDuration","scrolledUsers"]' &&
    Array.isArray(report.rows) && report.rows.length <= MAX_ROWS);
  const start = day(report.start), end = day(report.end);
  requireValid(start !== null && end !== null && start <= end && end <= day(record.checked_at.slice(0, 10)) &&
    (report.status !== 'no_rows' || report.rows.length === 0));
  const from = Math.max(instant(rules.from), start);
  const pages = new Map(), seen = new Set();
  let reached = null, views = 0;
  for (const row of report.rows) {
    requireValid(Array.isArray(row) && row.length === 2 && Array.isArray(row[0]) && row[0].length === 2 &&
      Array.isArray(row[1]) && row[1].length === 3);
    const [[at, rawPath], values] = row;
    const time = instant(at, true);
    requireValid(time !== null && time >= start && time < end + 24 * HOUR && time <= checked);
    if (reached === null || time > instant(reached)) reached = at;
    // 自己閲覧混在の可能性がある時間帯は、到達時刻の確認だけに使う。
    // 過去の対象外パスや指標が、有効期間の速報を止めることを防ぐ。
    if (time < from) continue;
    const path = safePath(rawPath);
    requireValid((path !== null || unattributed(rawPath)) && count(values[0]) &&
      typeof values[1] === 'number' && Number.isFinite(values[1]) && values[1] >= 0 && count(values[2]));
    // 別々のページが同じ表記にまとまるため、同じ時間帯に複数行あっても重複とは限らない。
    if (!path) continue;
    const key = JSON.stringify([at, rawPath]);
    requireValid(!seen.has(key));
    seen.add(key);
    const previous = pages.get(path) ?? {path, views: 0, first_hour: at, last_hour: at, hours: new Set()};
    previous.views += values[0];
    views += values[0];
    requireValid(count(previous.views) && count(views));
    if (time < instant(previous.first_hour)) previous.first_hour = at;
    if (time > instant(previous.last_hour)) previous.last_hour = at;
    previous.hours.add(at);
    pages.set(path, previous);
  }
  const limited = report.status === 'limited' || report.rows.length === MAX_ROWS;
  return {...base, from: new Date(from + 9 * HOUR).toISOString().slice(0, 19) + '+09:00',
    status: limited ? 'limited' : pages.size ? 'ok' : 'unreflected',
    reason: limited ? 'limited' : pages.size ? 'measured' : 'no_safe_rows', reached_at: reached,
    views: pages.size ? views : null,
    pages: [...pages.values()].map(({hours, ...page}) => ({...page, observed_hours: hours.size}))
      .sort((a, b) => b.views - a.views || a.path.localeCompare(b.path))};
}

// 認証は呼出元の管理ルートで実施する。DBへの書込みや外部APIの呼出しは行わない。
export async function loadHourlyTraffic(env) {
  let rules;
  try { rules = policy(); } catch { return empty('unavailable', {}, 'invalid_policy'); }
  if (typeof env?.ANALYTICS_HISTORY_DB?.prepare !== 'function') return empty('not_configured', rules);
  try {
    // 同期日時ではなく観測日時順。複数スナップショットの重複加算を防ぐ。
    const stored = await env.ANALYTICS_HISTORY_DB.prepare("SELECT record_key, payload_json, updated_at FROM monitor_snapshots WHERE kind='hourly_analytics' ORDER BY record_key DESC LIMIT 1").first();
    if (!stored) return empty('pending', rules);
    return aggregate(await decode(stored.payload_json), stored, rules);
  } catch { return empty('unavailable', rules, 'read_failed'); }
}

const messages = {
  not_configured: 'ページ閲覧速報の保存先が未設定です。',
  pending: 'ページ閲覧速報の初回取得を待っています。',
  unavailable: 'ページ閲覧速報の取得に失敗しました。有効な観測を確認できません。',
  unreflected: '安全な開始時刻以降のページ行は未反映です。ゼロアクセスとは断定できません。',
  limited: '取得制限があります。表示できる値は取得済みのページ行だけです。',
  ok: '取得済みのページ行を表示しています。',
};
const displayTime = value => instant(value) === null ? '未確認' : value.slice(0, 16).replace('T', ' ') + ' JST';

export function renderHourlyTraffic(value, catalog, { compact = false } = {}) {
  let rules;
  try { rules = policy(); } catch { return `<section id="hourly-traffic"><h2>ページ閲覧速報（暫定）</h2><p role="status">${messages.unavailable}</p></section>`; }
  const status = Object.hasOwn(messages, value?.status) ? value.status : 'pending';
  const available = ['ok', 'limited'].includes(status) && instant(value?.checked_at) !== null;
  const missing = {unavailable: '取得失敗', not_configured: '未設定', pending: '取得待ち'}[status] ?? '未反映';
  const rangeStart = instant(value?.from);
  const range = rangeStart !== null && rangeStart >= instant(rules.from)
    ? `<p class="muted">今回の取得範囲：${escape(displayTime(value.from))}以降の取得済みの時間帯。</p>` : '';
  const measured = new Map();
  for (const row of available && Array.isArray(value.pages) ? value.pages : []) {
    const path = safePath(row?.path), first = instant(row?.first_hour, true), last = instant(row?.last_hour, true);
    if (!path || !count(row.views) || first === null || last === null || first < instant(rules.from) ||
        first > last || last > instant(value.checked_at)) continue;
    measured.set(path, row);
  }
  const rows = [];
  for (const [rawPath, title] of catalog instanceof Map ? catalog : []) {
    const path = safePath(rawPath);
    if (!path || path === '/404/' || typeof title !== 'string' || !title.trim()) continue;
    const row = measured.get(path);
    rows.push(`<tr role="row"><th scope="row" role="rowheader"><a href="${escape(ORIGIN + path)}">${escape(title)}</a></th><td role="cell" data-column-label="URLパス">${escape(path)}</td><td role="cell" class="num" data-column-label="閲覧回数" data-sort-value="${row ? number(row.views) : ''}">${row ? row.views === 0 ? '実測0' : number(row.views) : missing}</td><td role="cell" class="num" data-column-label="最終観測の時間帯" data-sort-value="${row ? escape(row.last_hour) : ''}">${row ? escape(displayTime(row.last_hour)) : '未確認'}</td></tr>`);
  }
  const table = rows.length ? tableFrame('公開ページ別の閲覧速報（取得済みの時間帯のみ・暫定）',
    ['公開ページ', 'URLパス', '閲覧回数', '最終観測の時間帯'], rows.join(''), {numeric: [2], stacked: true})
    : '<p class="muted">公開版のページ一覧を取得できません。</p>';
  return `<section id="hourly-traffic"><div class="panel-top"><h2>ページ閲覧速報（暫定）</h2>${compact ? '<a href="/admin/analytics/?view=traffic#hourly-traffic">閲覧の増減で確認 →</a>' : ''}</div><p class="muted">自己計測除外の確認後、${escape(displayTime(rules.from))}以降の観測だけを表示します。日次確定比較（${escape(rules.comparison_from)}以降）には加算しません。</p><p role="status" class="notice">${messages[status]}${status === 'limited' && !measured.size ? ' 安全な時間帯のページ行は未反映です。ゼロアクセスとは断定できません。' : ''}</p>${range}<p class="muted">取得時刻：${escape(displayTime(value?.checked_at))}・ページ行の到達時刻（時間帯の開始）：${escape(displayTime(value?.reached_at))}。到達時刻はAPIが返した行の最終時刻で、全時間帯の反映完了を示しません。</p>${compact && rows.length ? `<details class="more"><summary>公開ページ別の閲覧速報（${rows.length}件）</summary>${table}</details>` : table}<p class="muted">取得に成功しても行のないページは未反映です。実測0は、0を記録した行がある場合だけ表示します。速報は遅れて更新されるため、確定値や全アクセスの合計ではありません。</p></section>`;
}
