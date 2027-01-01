import { dataTable, escape } from './charts.mjs';
import { ADMIN_PAGES } from './layout.mjs';

const views = new Map(ADMIN_PAGES.map(page => [page.id, page.label]));
const outcomes = new Map([
  ['exceededResources', 'リソース上限超過（1102の調査対象）'],
  ['exceededCpu', 'CPU時間の上限超過'],
  ['exceededMemory', 'メモリの上限超過'],
  ['exception', '実行時の例外'],
  ['scriptThrewException', '実行時の例外'],
  ['internalError', 'Cloudflare内部エラー'],
]);
const rayPattern = /^[0-9a-f]{16}(?:-[A-Z]{3})?$/;
const minuteMs = 60_000;

// 管理者の画面名と代表Ray IDだけを1分単位で照合。同じ画面は最初の1回だけ。
// 6時間分の固定枠を上書きし、遅着した古い書き込みでは新しい枠を消さない。
export async function noteAdminScreen(db, view, ray, now = Date.now()) {
  if (!db?.prepare || !views.has(view)) return;
  const minute = Math.floor(now / minuteMs);
  const stamp = new Date(minute * minuteMs).toISOString().slice(0, 19) + 'Z';
  const sample = rayPattern.test(ray) ? ray : '';
  await db.prepare(`INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at)
    VALUES ('admin_screen',?1,?2,?3)
    ON CONFLICT(kind,record_key) DO UPDATE SET
      payload_json=CASE WHEN excluded.updated_at>updated_at THEN excluded.payload_json
                        ELSE json_patch(payload_json,excluded.payload_json) END,
      updated_at=excluded.updated_at
    WHERE excluded.updated_at>updated_at
       OR (excluded.updated_at=updated_at AND json_type(payload_json,?4) IS NULL)`)
    .bind(String(minute % 360), JSON.stringify({ [view]: sample }), stamp, '$.' + view).run();
}

const validCount = n => Number.isSafeInteger(n) && n >= 0;
const validMetrics = item => validCount(item?.requests) && validCount(item.errors) && item.errors <= item.requests &&
  (item.cpu_us === null || validCount(item.cpu_us));

export async function loadPagesHealth(db) {
  try {
    const row = await db.prepare("SELECT payload_json FROM monitor_snapshots WHERE kind='pages_health' AND record_key='production'").first();
    if (!row) return { status: 'pending' };
    const data = JSON.parse(row.payload_json);
    if (!validMetrics(data) || !Number.isFinite(Date.parse(data.end)) || !(Date.parse(data.start) < Date.parse(data.end))
        || !Array.isArray(data.incidents) || data.incidents.length > 40
        || data.incidents.some(item => !validMetrics(item) || !Number.isFinite(Date.parse(item.at)) || typeof item.status !== 'string')) {
      throw Error('集計が不正です');
    }
    return { status: 'ready', data };
  } catch {
    return { status: 'unavailable' };
  }
}

const jst = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Tokyo', dateStyle: 'short', timeStyle: 'short' });
const time = value => jst.format(Date.parse(value));
const cpu = value => value === null ? '未取得' : (value / 1000).toFixed(2);

function screenCandidates(item) {
  return Object.entries(item.screens ?? {}).filter(([id]) => views.has(id))
    .map(([id, ray]) => views.get(id) + (rayPattern.test(ray) ? '（' + ray + '）' : '')).join('、') || '不明';
}

export function renderPagesHealth(value, now = Date.now()) {
  const heading = '<h3>本番の処理負荷とエラー</h3>';
  if (value?.status !== 'ready') {
    return heading + (value?.status === 'unavailable'
      ? '<p class="notice">実行状況を読み込めません。</p>'
      : '<p class="muted">Cloudflareの初回集計を待っています。</p>');
  }
  const data = value.data;
  const age = now - Date.parse(data.end);
  if (age >= 30 * 86400000) return heading + '<p class="notice">30日以内の集計がありません。自動取得の状態を確認してください。</p>';
  const stale = age > 150 * minuteMs;
  const rows = data.incidents.filter(item => now - Date.parse(item.at) < 30 * 86400000).map(item =>
    [time(item.at), outcomes.get(item.status) ?? item.status, item.errors, cpu(item.cpu_us), screenCandidates(item)]);
  const details = rows.length ? dataTable(['発生分（日本時間）', '実行結果', 'エラー数', 'CPU時間 p99（ms）', '同じ分に開いた管理画面の候補と代表Ray ID'], rows,
    { caption: '本番Pagesのエラー履歴', text: [1, 4] }) : '<p class="muted">保存中のエラー記録はありません。</p>';
  return `${heading}
    ${stale ? '<p class="notice" role="status">集計が遅れています。最終取得後の状態は未確認です。</p>' : ''}
    <p>本番Pages全体・${escape(time(data.start))} から ${escape(time(data.end))} 未満（日本時間）</p>
    <p>リクエスト ${data.requests}件　エラー ${data.errors}件　CPU時間の99パーセンタイル ${cpu(data.cpu_us)}${data.cpu_us === null ? '' : ' ms'}</p>
    <details class="more"><summary>直近30日のエラー記録を見る（最大40行）</summary>
    <p class="muted">同じ分・同じ実行結果を1行に集計します。CPU時間は集計値です。リソース上限超過の内訳（CPU・メモリ）は判別できません。画面とRay IDは照合用の候補で、失敗したリクエストの特定には個別ログが必要です。</p>
    ${data.limited ? '<p class="notice">保存件数に上限があるため、一部の記録を省略しました。</p>' : ''}
    ${details}</details>`;
}
