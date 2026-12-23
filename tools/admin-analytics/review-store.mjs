// 認証済み管理者の確認状態。既存の問い合わせ・分析DBを利用する。
import { contactTitle, SOURCE_LABELS } from './contact-display.mjs';
const ANALYTICS_KINDS = ['audience', 'actions', 'system', 'improvements'];
const KINDS = ['contacts', 'people', ...ANALYTICS_KINDS];
const keyPattern = /^[a-zA-Z0-9_.:-]{1,160}$/;
const validKey = value => typeof value === 'string' && keyPattern.test(value);
const identity = item => JSON.stringify([item.kind, item.key, item.revision]);

const CONTACT_QUERIES = {
  contacts: ["SELECT c.id AS key, c.subject AS title, c.source, c.received_at AS observed_on FROM contacts c WHERE c.status IN ('new','in_progress')", 'c'],
  people: ["SELECT p.id AS key, p.name AS title, p.created_at AS observed_on FROM people p WHERE 1=1", 'p'],
};
const contactSql = kind => {
  const [query, alias] = CONTACT_QUERIES[kind];
  return query + " AND NOT EXISTS (SELECT 1 FROM admin_review_ack a WHERE a.kind=? AND a.item_key=" + alias + ".id AND a.revision='1')";
};

async function contactItems(db, kind) {
  const result = await db.prepare(contactSql(kind) + ' ORDER BY observed_on DESC, key').bind(kind).all();
  return (result.results ?? []).map(row => ({
    kind, key: row.key, revision: '1', title: kind === 'contacts' ? contactTitle({ subject: row.title, source: row.source }) : row.title || '（名前なし）',
    ...(kind === 'contacts' ? { source_label: SOURCE_LABELS[row.source] ?? row.source ?? '不明' } : {}),
    observed_on: row.observed_on,
  }));
}

function validEvent(row) {
  return ANALYTICS_KINDS.includes(row?.kind) && validKey(row.key) && validKey(row.revision) &&
    typeof row.title === 'string' && typeof row.description === 'string' && typeof row.observed_on === 'string';
}

function resolvedEvent(row) {
  return validEvent(row) && row.active === false && typeof row.resolution?.verified_at === 'string'
    && typeof row.resolution?.evidence === 'string' && row.resolution.evidence.trim() !== '';
}

async function analyticsItems(db) {
  const result = await db.prepare("SELECT payload_json FROM monitor_snapshots WHERE kind='admin_review_event' ORDER BY updated_at DESC").all();
  const items = [];
  const completed = [];
  let invalid = 0;
  for (const row of result.results ?? []) {
    try {
      const event = JSON.parse(row.payload_json).detail;
      if (!validEvent(event)) throw new Error('確認対象の形式が不正です');
      for (const historical of Array.isArray(event.completed_revisions) ? event.completed_revisions : []) {
        if (resolvedEvent(historical)) completed.push(historical);
      }
      if (resolvedEvent(event)) {
        completed.push(event);
        continue;
      }
      // 本人が回答・取り下げたヒアリングは、確認対象ではなくなったため履歴だけ保持する。
      if (event.kind === 'actions' && event.key.startsWith('interview-') && event.active === false) continue;
      items.push(event);
    } catch {
      invalid++;
    }
  }
  return { items, completed, invalid };
}

export async function loadReviews(env) {
  const db = env.ADMIN_CONTACTS;
  const groups = Object.fromEntries(KINDS.map(kind => [kind, []]));
  const completed = Object.fromEntries(KINDS.map(kind => [kind, []]));
  const unavailable = [];
  let invalid = 0;
  // 一部の収集障害が発生しても、取得できた項目の確認には進める。
  const settled = await Promise.allSettled([
    ...['contacts', 'people'].map(kind => contactItems(db, kind)),
    (async () => {
      const [recorded, acknowledgements] = await Promise.all([
        analyticsItems(env.ANALYTICS_HISTORY_DB),
        (async () => db.prepare("SELECT kind,item_key AS key,revision FROM admin_review_ack WHERE kind IN ('audience','actions','system','improvements')").all())(),
      ]);
      const acknowledged = new Set((acknowledgements.results ?? []).map(identity));
      invalid = recorded.invalid;
      for (const item of recorded.completed) completed[item.kind].push(item);
      return recorded.items.filter(item => !acknowledged.has(identity(item)));
    })(),
  ]);
  for (let index = 0; index < settled.length; index++) {
    const result = settled[index];
    const target = index === 2 ? ANALYTICS_KINDS : [KINDS[index]];
    if (result.status === 'rejected') unavailable.push(...target);
    else for (const item of result.value) groups[item.kind].push(item);
  }
  return { groups, completed, counts: Object.fromEntries(KINDS.map(kind => [kind, groups[kind].length])), unavailable, invalid };
}

export async function acknowledgeReview(form, env) {
  const kind = form.get('kind'), key = form.get('item_key'), revision = form.get('revision');
  if (!KINDS.includes(kind) || !validKey(key) || !validKey(revision)) return { status: 400 };
  const reviews = await loadReviews(env);
  if (reviews.unavailable.includes(kind)) return { status: 503 };
  const db = env.ADMIN_CONTACTS;
  const item = { kind, key, revision };
  if (!reviews.groups[kind].some(candidate => identity(candidate) === identity(item))) {
    // 同じ操作の再送は成功として扱う。新しい版を古い版の操作で消さない。
    const already = await db.prepare('SELECT 1 FROM admin_review_ack WHERE kind=? AND item_key=? AND revision=?').bind(kind, key, revision).first();
    if (!already && !reviews.completed[kind].some(candidate => identity(candidate) === identity(item))) return { status: 409 };
  } else {
    await db.prepare('INSERT OR IGNORE INTO admin_review_ack(kind,item_key,revision,acknowledged_at) VALUES(?,?,?,?)')
      .bind(kind, key, revision, new Date().toISOString()).run();
  }
  const requestedView = form.get('return_view');
  const view = KINDS.includes(requestedView) ? requestedView : kind;
  const params = new URLSearchParams({ view });
  const returnId = form.get('return_id');
  if (['contacts', 'people'].includes(view) && view === kind && returnId === key) params.set('id', key);
  const returnAnchor = form.get('return_anchor');
  const fragment = validKey(returnAnchor) ? '#' + encodeURIComponent(returnAnchor) : '';
  return { status: 303, location: '/admin/analytics/?' + params + fragment };
}
