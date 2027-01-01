import { isSample } from '../../site/src/lib/estimate-review.mjs';
import { tasks, activeMonths, estimate, version } from '../../site/src/lib/ai-estimate.mjs';
import { isJsonObject } from './contact-http.mjs';

const legacyLifetime = 90 * 86400000;
const indefinite = 'indefinite';
// ローカルの月次レポートも旧版の表示期限を守る。
export function visibleEstimates(db) {
  return db.prepare(`SELECT created, conditions, result FROM estimates
    WHERE retention = 'indefinite' OR created >= ? ORDER BY created`).all(Date.now() - legacyLifetime);
}

export const pageSize = 20;
// 集計が短時間の連続投稿で埋まるのを抑える。個人の識別子は収集しない。
const maxPerMinute = 60;
const uuid = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/;
const columns = 'id, created, version, conditions, result, retention';

export const estimateKinds = ['試算', '実測入力', '参考例'];
export function estimateKind(data) {
  if (isSample(data)) return '参考例';
  return data.flow?.method === 'measured' ? '実測入力' : '試算';
}

function calculate(body) {
  if (!isJsonObject(body) || body.save !== true) return null;
  // 以前の画面は保存期間を送らない。期限なしは新画面が明示した場合のみ。
  const explicit = Object.hasOwn(body, 'retention');
  if (explicit && body.retention !== indefinite) return null;
  if (Object.keys(body).length !== (explicit ? 5 : 4) ||
      body.version !== version || typeof body.id !== 'string' || !uuid.test(body.id)) return null;
  const input = body.input;
  const options = input?.options;
  // 現行画面は工程間の回数が共通で、準備期間を除いた4か月を比較する。
  if (!input?.flow?.basis || typeof input.flow.concern !== 'string' ||
      !Number.isInteger(input.days) || options?.months !== activeMonths ||
      options.percent !== 100 || options.tools !== 0) return null;
  // 工程、補足欄、金額、時間の上限と各階層の許可キーは画面と共通。
  return estimate(input);
}

async function batch(db, now, statements) {
  const replies = await db.batch([
    db.prepare("DELETE FROM estimates WHERE retention = '90d' AND created < ?").bind(now - legacyLifetime),
    ...statements,
  ]);
  if (replies.length !== statements.length + 1 || replies.some(reply => reply?.success !== true)) {
    throw new Error('試算のデータベース処理に失敗しました。');
  }
  return replies.slice(1);
}

export async function saveEstimate(db, body) {
  const result = calculate(body);
  if (!result) return 400;
  if (!db?.prepare || !db.batch) return 503;
  const now = Date.now();
  const retention = Object.hasOwn(body, 'retention') ? indefinite : '90d';
  const conditions = JSON.stringify(body.input);
  // 同一バッチ内で確定した内容を照合する。再送で保存日時を延長しない。
  const [, check] = await batch(db, now, [
    db.prepare(`INSERT INTO estimates (${columns}, kind) SELECT ?, ?, ?, ?, ?, ?, ?
                WHERE (SELECT COUNT(*) FROM estimates WHERE created > ?) < ?
                ON CONFLICT(id) DO NOTHING`)
      .bind(body.id, now, version, conditions, JSON.stringify(result), retention, estimateKind(body.input), now - 60000, maxPerMinute),
    db.prepare('SELECT version, conditions, retention FROM estimates WHERE id = ?').bind(body.id),
  ]);
  // 上限に達しても既存の再送は照合できる。
  if (check.results.length === 0) return 429;
  const stored = check.results[0];
  if (!Number.isInteger(stored?.version) || typeof stored.conditions !== 'string') {
    throw new Error('試算の保存を確認できません。');
  }
  return stored.version === version && stored.retention === retention && stored.conditions === conditions ? 204 : 409;
}

// 作業コードだけを使い、自由記入をURLや集計キーに含めない。未回答は旧版も含めて別に数える。
const targetTask = `CASE WHEN json_extract(conditions, '$.flow.target') > 0
  THEN json_extract(conditions, '$.jobs[' || (json_extract(conditions, '$.flow.target') - 1) || '].task') END`;

export function targetFilter(params) {
  const task = params.get('target');
  return task && Object.hasOwn(tasks, task) ? task : null;
}

// 画面と同じ日本時間の月初から翌月初の直前までを対象にする。
export function estimatePeriod(params) {
  const month = params.get('month');
  if (!/^[1-9][0-9]{3}-(0[1-9]|1[0-2])$/.test(month)) return { month:null, range:[] };
  const [year, number] = month.split('-').map(Number);
  return { month, range:[Date.UTC(year, number - 1, 1, -9), Date.UTC(year, number, 1, -9)] };
}

// 月と作業による絞り込みは、一覧と個別表示に共通。
export async function readEstimates(db, params) {
  const {month, range} = estimatePeriod(params);
  const requested = Number(params.get('page'));
  const page = Number.isSafeInteger(requested) && requested > 0 && requested <= Number.MAX_SAFE_INTEGER / pageSize
    ? requested : 1;
  const id = params.get('id');
  const kind = estimateKinds.find(key => params.get('kind') === key);
  const target = targetFilter(params);
  const criteria = [];
  if (month) criteria.push('created >= ? AND created < ?');
  if (target) criteria.push(`${targetTask} = ?`);
  const base = criteria.join(' AND ') || '1=1';
  const where = base + (kind ? ' AND kind = ?' : '');
  const args = target ? [...range, target] : range;
  const statements = [
    db.prepare(`SELECT kind, COUNT(*) AS total FROM estimates WHERE ${base} GROUP BY kind`).bind(...args),
    db.prepare(`SELECT ${columns} FROM estimates WHERE ${where}
                ORDER BY created DESC, id DESC LIMIT ? OFFSET ?`).bind(...args, ...(kind ? [kind] : []), pageSize, (page - 1) * pageSize),
  ];
  if (id && uuid.test(id)) {
    statements.push(db.prepare(`SELECT ${columns} FROM estimates WHERE id = ? AND ${base}`).bind(id, ...args));
  }
  const [counts, list, detail] = await batch(db, Date.now(), statements);
  const totals = Object.fromEntries(counts.results.map(row => [row.kind, row.total]));
  const total = counts.results.reduce((n, row) => n + row.total, 0);
  return { rows: list.results, total, totals, target, month, kind, page, selected: detail?.results[0] ?? null };
}

// 集計を開いたときだけ入力条件を取得し、結果や個別の識別子は対象外にする。
export async function readEstimateInsights(db, params = new URLSearchParams()) {
  const {month, range} = estimatePeriod(params);
  const where = "kind <> '参考例'" + (month ? ' AND created >= ? AND created < ?' : '');
  // 短縮希望は対象期間の全件。自由記入を含む工程分析だけ読み込み件数を制限する。
  const [counts, list] = await batch(db, Date.now(), [
    db.prepare(`SELECT ${targetTask} AS task, kind, COUNT(*) AS total FROM estimates
                WHERE ${where} GROUP BY task, kind`).bind(...range),
    db.prepare(`SELECT conditions FROM estimates WHERE ${where}
                ORDER BY created DESC, id DESC LIMIT 1001`).bind(...range),
  ]);
  const inputs = list.results.slice(0, 1000).map(row => JSON.parse(row.conditions));
  return { inputs, month, demand: counts.results, truncated: list.results.length > inputs.length };
}
