// 問い合わせ・連絡者のデータストア。D1 ADMIN_CONTACTS バインディングを使用する。
// 親の認証済みハンドラから呼ばれる。分析用 KV（ADMIN_ANALYTICS）とは完全に分離。
// 参照: https://developers.cloudflare.com/d1/best-practices/use-d1-from-pages/
import { getReplyContext, getPersonReplies } from './contact-replies.mjs';
import { sourceExpression } from './contact-source.mjs';
import { parsedMetadata } from './contact-http.mjs';
import { receivedForPeriod } from './contact-journey.mjs';

const object = value => value && typeof value === 'object' && !Array.isArray(value);
const STATUSES = ['new', 'in_progress', 'resolved', 'archived'];
const SOURCES = ['google_form', 'line', 'manual'];
const DISPLAY_SOURCES = [...SOURCES,'gmail'];
const PAGE_SIZE = 50;

function db(env) {
  if (!env?.ADMIN_CONTACTS?.prepare) return null;
  return env.ADMIN_CONTACTS;
}

function uuid() {
  return crypto.randomUUID();
}

// ---- 問い合わせ一覧・検索・状態絞り込み ----

async function listContacts(d1, params) {
  const status = params.get('status');
  const source = params.get('source');
  const q = params.get('q')?.trim().slice(0, 200);
  const page = Math.min(10000, Math.max(1, parseInt(params.get('page'), 10) || 1));
  const offset = (page - 1) * PAGE_SIZE;

  const conditions = [];
  const bindings = [];

  if (status && STATUSES.includes(status)) {
    conditions.push('c.status = ?');
    bindings.push(status);
  }
  if (source && DISPLAY_SOURCES.includes(source)) {
    conditions.push(`${sourceExpression('c')} = ?`);
    bindings.push(source);
  }
  if (q) {
    conditions.push("(c.name LIKE ? OR c.email LIKE ? OR c.subject LIKE ? OR c.body LIKE ? OR c.metadata LIKE ?)");
    const like = `%${q}%`;
    bindings.push(like, like, like, like, like);
  }

  const where = conditions.length ? `WHERE ${conditions.join(' AND ')}` : '';

  const countResult = await d1.prepare(`SELECT COUNT(*) as total FROM contacts c ${where}`).bind(...bindings).first();
  const total = countResult?.total ?? 0;

  const rows = await d1.prepare(
    `SELECT c.id, ${sourceExpression('c')} AS source, c.source_id, c.person_id, c.name, c.email, c.subject, c.body, c.status, c.received_at, c.created_at, c.updated_at, c.metadata,
            p.name AS person_name, p.line_display_name
     FROM contacts c LEFT JOIN people p ON c.person_id = p.id
     ${where} ORDER BY c.received_at DESC LIMIT ? OFFSET ?`
  ).bind(...bindings, PAGE_SIZE, offset).all();

  return { contacts: rows.results ?? [], total, page, pageSize: PAGE_SIZE, totalPages: Math.ceil(total / PAGE_SIZE) };
}

// ---- 問い合わせ詳細 ----

async function getContact(d1, id) {
  const row = await d1.prepare(
    `SELECT c.*, ${sourceExpression('c')} AS display_source, p.name AS person_name, p.email AS person_email, p.line_display_name, p.line_user_id, p.note AS person_note
     FROM contacts c LEFT JOIN people p ON c.person_id = p.id WHERE c.id = ?`
  ).bind(id).first();
  return row ? {...row,source:row.display_source} : null;
}

// ---- 連絡者一覧 ----

async function listPeople(d1, params) {
  const q = params.get('q')?.trim().slice(0, 200);
  const page = Math.min(10000, Math.max(1, parseInt(params.get('page'), 10) || 1));
  const offset = (page - 1) * PAGE_SIZE;

  const conditions = [];
  const bindings = [];
  if (q) {
    conditions.push("(p.name LIKE ? OR p.email LIKE ? OR p.line_display_name LIKE ?)");
    const like = `%${q}%`;
    bindings.push(like, like, like);
  }
  const where = conditions.length ? `WHERE ${conditions.join(' AND ')}` : '';

  const countResult = await d1.prepare(`SELECT COUNT(*) as total FROM people p ${where}`).bind(...bindings).first();
  const total = countResult?.total ?? 0;

  const rows = await d1.prepare(
    `SELECT p.*, (SELECT COUNT(*) FROM contacts c WHERE c.person_id = p.id) AS contact_count
     FROM people p ${where} ORDER BY p.last_contact_at DESC LIMIT ? OFFSET ?`
  ).bind(...bindings, PAGE_SIZE, offset).all();

  return { people: rows.results ?? [], total, page, pageSize: PAGE_SIZE, totalPages: Math.ceil(total / PAGE_SIZE) };
}

// ---- 連絡者詳細と受信履歴 ----

async function getPerson(d1, id, params) {
  const person = await d1.prepare('SELECT * FROM people WHERE id = ?').bind(id).first();
  if (!person) return null;
  const page = Math.min(10000, Math.max(1, parseInt(params.get('page'), 10) || 1));
  const total = (await d1.prepare('SELECT COUNT(*) AS total FROM contacts WHERE person_id=?').bind(id).first())?.total ?? 0;
  const history = await d1.prepare(`SELECT c.id,${sourceExpression('c')} AS source,c.subject,c.body,c.email,c.metadata,c.status,c.received_at FROM contacts c WHERE c.person_id=? ORDER BY c.received_at DESC LIMIT ? OFFSET ?`)
    .bind(id, PAGE_SIZE, (page - 1) * PAGE_SIZE).all();
  return { person, contacts: history.results ?? [], historyPage: page, historyTotalPages: Math.ceil(total/PAGE_SIZE), historyTotal: total };
}

// ---- サマリ（概要ページ用） ----

async function contactSummary(d1, view, end) {
  const statusCounts = await d1.prepare(
    `SELECT status, COUNT(*) as count FROM contacts GROUP BY status`
  ).all();
  const byStatus = Object.fromEntries((statusCounts.results ?? []).map(row => [row.status, row.count]));
  const totalPeople = await d1.prepare('SELECT COUNT(*) as total FROM people').first();
  if (view === 'actions') {
    return { byStatus, totalPeople: totalPeople?.total, received: await receivedForPeriod(d1, end), receivedEnd: end };
  }
  const sourceCounts = await d1.prepare(
    `SELECT ${sourceExpression('c')} AS source, COUNT(*) as count FROM contacts c GROUP BY ${sourceExpression('c')}`
  ).all();
  const recentContacts = await d1.prepare(
    `SELECT c.id, ${sourceExpression('c')} AS source, c.name, c.subject, c.status, c.received_at FROM contacts c ORDER BY c.received_at DESC LIMIT 5`
  ).all();

  const bySource = Object.fromEntries((sourceCounts.results ?? []).map(row => [row.source, row.count]));
  const totalContacts = Object.values(byStatus).reduce((sum, count) => sum + count, 0);
  const localToday = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Tokyo' }).format(new Date());
  const midnight = Date.parse(`${localToday}T00:00:00+09:00`);
  const iso = offset => new Date(midnight - offset * 86400000).toISOString();
  const receivedIn = async (start, end) => (await d1.prepare('SELECT COUNT(*) AS count FROM contacts WHERE received_at>=? AND received_at<?').bind(start, end).first())?.count ?? 0;
  const received = await receivedIn(iso(7), iso(0));
  const receivedPrevious = await receivedIn(iso(14), iso(7));


  return {
    totalContacts, received, receivedPrevious,
    totalPeople: totalPeople?.total ?? 0,
    byStatus,
    bySource,
    recent: recentContacts.results ?? [],
  };
}

// ---- 受信の書き込み（Google Form / LINE Webhook から呼ばれる） ----

async function stableId(value) {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(value));
  return [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
}

// 旧版のフォーム連携で省かれていた原本項目だけ補完。受信IDと対応履歴は維持する。
async function completeContactMetadata(d1, existing, source, metadata, now) {
  if (source !== 'google_form' || !Array.isArray(metadata?.answers)) return;
  const previous = parsedMetadata(existing);
  if (!Array.isArray(previous.answers)) {
    await d1.prepare('UPDATE contacts SET metadata=?,updated_at=? WHERE id=? AND metadata IS ?')
      .bind(JSON.stringify({ ...previous, ...metadata }), now, existing.id, existing.metadata).run();
  }
}

async function upsertContact(d1, { source, source_id, name, email, subject, body, received_at, metadata }) {
  if (!SOURCES.includes(source)) throw new Error('不正な source');
  const now = new Date().toISOString();
  const received = received_at ? new Date(received_at) : new Date(now);
  if (Number.isNaN(received.valueOf())) throw new Error('受付日時が不正です');
  const timestamp = received.toISOString();
  const normalizedEmail = typeof email === 'string' && email.trim() ? email.trim().toLowerCase() : null;
  const lineUserId = source === 'line' && typeof metadata?.lineUserId === 'string' && metadata.lineUserId ? metadata.lineUserId : null;
  const sourceId = source_id ?? null;
  const loadExisting = () => d1.prepare('SELECT id,metadata FROM contacts WHERE source=? AND source_id=?').bind(source, sourceId).first();
  if (sourceId !== null) {
    const existing = await loadExisting();
    if (existing) {
      await completeContactMetadata(d1, existing, source, metadata, now);
      return { id: existing.id, created: false };
    }
  }

  const id = uuid();
  const statements = [];
  // バッチ内でも受信IDを確認することで、同時再送で連絡者だけを追加しない。
  const newContact = 'NOT EXISTS (SELECT 1 FROM contacts WHERE source=? AND source_id=?) AND NOT EXISTS (SELECT 1 FROM line_events WHERE ?=\'line\' AND message_id=? AND unsent=1)';
  let personExpression = '?';
  let personBindings = [null];
  const hasPerson = Boolean(normalizedEmail || lineUserId || name);
  if (hasPerson) {
    const personId = sourceId ? await stableId(`person:${source}:${sourceId}`) : uuid();
    const column = lineUserId ? 'line_user_id' : normalizedEmail ? 'email' : null;
    statements.push(d1.prepare(
      `INSERT OR IGNORE INTO people (id,name,email,line_user_id,line_display_name,first_contact_at,last_contact_at,created_at,updated_at)
       SELECT ?,?,?,?,?,?,?,?,? WHERE ${newContact}`
    ).bind(personId, name ?? '', normalizedEmail, lineUserId, lineUserId ? name || null : null,
      timestamp, timestamp, timestamp, timestamp, source, sourceId, source, sourceId));
    // LINE IDがあればLINE ID、なければメールを照合。未一致時は候補のIDを使用する。
    // 候補が保存されていなければ外部キー制約でバッチ全体が失敗する。
    personExpression = column ? `COALESCE((SELECT id FROM people WHERE ${column}=?), ?)` : '?';
    personBindings = column ? [lineUserId ?? normalizedEmail, personId] : [personId];
  }
  statements.push(d1.prepare(
    `INSERT INTO contacts (id,source,source_id,person_id,name,email,subject,body,status,received_at,created_at,updated_at,metadata)
     SELECT ?,?,?,${personExpression},?,?,?,?,'new',?,?,?,? WHERE ${newContact}`
  ).bind(id, source, sourceId, ...personBindings, name ?? '', normalizedEmail, subject ?? '', body ?? '',
    timestamp, now, now, JSON.stringify(metadata ?? {}), source, sourceId, source, sourceId));
  if (hasPerson) {
    // このバッチで新規作成された問い合わせの連絡者だけを更新する。
    statements.push(d1.prepare(`UPDATE people SET first_contact_at=MIN(first_contact_at,?),last_contact_at=MAX(last_contact_at,?),
      name=CASE WHEN name='' AND ?<>'' THEN ? ELSE name END, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
      WHERE id=(SELECT person_id FROM contacts WHERE id=?)`)
      .bind(timestamp, timestamp, name ?? '', name ?? '', id));
  }
  await d1.batch(statements);

  const saved = sourceId !== null ? await loadExisting() : await d1.prepare('SELECT id,metadata FROM contacts WHERE id=?').bind(id).first();
  if (!saved) {
    if (source === 'line' && await d1.prepare('SELECT id FROM line_events WHERE message_id=? AND unsent=1').bind(sourceId).first()) {
      return { id: null, created: false, unsent: true };
    }
    throw new Error('問い合わせの保存に失敗しました');
  }
  const created = saved.id === id;
  if (!created) await completeContactMetadata(d1, saved, source, metadata, now);
  return { id: saved.id, created };
}

// LINE イベントは受信確認に必要な識別子だけを保存する。返信用トークンや本文の複製は保存しない。
async function upsertLineEvent(d1, event) {
  const id = event.webhookEventId || uuid();
  const messageId = event.message?.id ?? null;
  const existing = messageId ? await d1.prepare('SELECT id,unsent FROM line_events WHERE message_id=?').bind(messageId).first() : await d1.prepare('SELECT id,unsent FROM line_events WHERE id=?').bind(id).first();
  if (existing) return { id: existing.id, created: false, unsent: existing.unsent === 1 };
  await d1.prepare(`INSERT OR IGNORE INTO line_events (id,message_id,event_type,user_id,reply_token,timestamp,payload,created_at)
    VALUES (?,?,?,?,NULL,?,'{}',?)`)
    .bind(id,messageId,event.type,event.source?.userId ?? '',event.timestamp,new Date().toISOString()).run();
  const saved = messageId ? await d1.prepare('SELECT id,unsent FROM line_events WHERE message_id=?').bind(messageId).first() : await d1.prepare('SELECT id,unsent FROM line_events WHERE id=?').bind(id).first();
  if (!saved) throw new Error('LINEイベントの保存に失敗しました');
  return { id: saved.id, created: saved.id === id, unsent: saved.unsent === 1 };
}

async function markLineUnsent(d1, messageId) {
  // 取消の記録と既存本文の消去を、途中の状態が残らない一つのトランザクションにする。
  const now = new Date().toISOString();
  await d1.batch([
    d1.prepare(`INSERT OR IGNORE INTO line_events (id,message_id,event_type,user_id,timestamp,payload,unsent,created_at)
      VALUES (?,?,'unsend','',?,'{}',1,?)`).bind(uuid(),messageId,Date.now(),now),
    d1.prepare("UPDATE line_events SET unsent=1,payload='{}',reply_token=NULL WHERE message_id=?").bind(messageId),
    d1.prepare("UPDATE contacts SET body='（送信取消されました）',subject='',metadata='{}',updated_at=? WHERE source='line' AND source_id=?")
      .bind(now,messageId),
  ]);
}

async function updateLineProfile(d1, userId, displayName) {
  if (!userId || !displayName) return;
  await d1.prepare(
    'UPDATE people SET line_display_name = ?, updated_at = ? WHERE line_user_id = ?'
  ).bind(displayName, new Date().toISOString(), userId).run();
}

// ---- ステータス変更（Admin Access 認証後にのみ呼ばれる） ----

async function updateContactStatus(d1, contactId, newStatus) {
  if (!STATUSES.includes(newStatus)) {
    return { ok: false, error: `不正なステータス: ${newStatus}` };
  }
  const existing = await d1.prepare('SELECT id, status FROM contacts WHERE id = ?').bind(contactId).first();
  if (!existing) {
    return { ok: false, error: '問い合わせが見つかりません' };
  }
  await d1.prepare(
    'UPDATE contacts SET status = ?, updated_at = ? WHERE id = ?'
  ).bind(newStatus, new Date().toISOString(), contactId).run();
  return { ok: true, id: contactId, previous: existing.status, current: newStatus };
}

// ---- 公開 API ----

export async function getContactContext(env, params, view, end) {
  const d1 = db(env);
  if (!d1) {
    return { connected: false, view, message: 'D1（ADMIN_CONTACTS）が未接続です。Pages本番環境のD1バインディングを確認してください。' };
  }
  try {
    if (view === 'overview' || view === 'actions') {
      const summary = await contactSummary(d1, view, end);
      return { connected: true, view, ...summary, sourceSettings: { google_form: Boolean(env.CONTACT_FORM_SECRET), line: Boolean(env.LINE_CHANNEL_SECRET),gmail:Boolean(env.CONTACT_GMAIL_INBOUND_SECRET && env.CONTACT_GMAIL_INBOUND_LABEL_ID) } };
    }
    if (view === 'contacts') {
      if (params.get('mode') === 'new') return { connected:true, view:'contact_new', nonce:uuid() };
      const id = params.get('id');
      if (id) {
        const contact = await getContact(d1, id);
        return { connected: true, view: 'contact_detail', contact, replies: await getReplyContext(env, contact, params) };
      }
      return { connected: true, view, params, summary: await contactSummary(d1), sourceSettings:{google_form:Boolean(env.CONTACT_FORM_SECRET),line:Boolean(env.LINE_CHANNEL_SECRET),gmail:Boolean(env.CONTACT_GMAIL_INBOUND_SECRET&&env.CONTACT_GMAIL_INBOUND_LABEL_ID)}, ...await listContacts(d1, params) };
    }
    if (view === 'people') {
      const id = params.get('id');
      if (id) {
        const data = await getPerson(d1, id, params);
        return { connected: true, view: 'person_detail', ...data, replies: data ? await getPersonReplies(d1, id, params) : null };
      }
      return { connected: true, view, params, ...await listPeople(d1, params) };
    }
    return { connected: true, view: 'unknown', message: '不明なビュー' };
  } catch (error) {
    return { connected: true, view, error: true, message: 'データの取得に失敗しました。時間をおいてもう一度お試しください。' };
  }
}

export async function handleContactStatus(request, env) {
  // Admin Access 認証後にのみ呼ばれる前提。同一オリジン検証を追加。
  const origin = new URL(request.url).origin;
  const submittedOrigin = request.headers.get('Origin');
  const referer = request.headers.get('Referer');
  let trustedReferer = false;
  try { trustedReferer = Boolean(referer && new URL(referer).origin === origin); } catch {}
  if (submittedOrigin ? submittedOrigin !== origin : !trustedReferer) {
    return { ok: false, error: 'オリジンが一致しません' };
  }

  const d1 = db(env);
  if (!d1) return { ok: false, error: 'D1（ADMIN_CONTACTS）が未接続です' };

  try {
    const contentType = request.headers.get('Content-Type') ?? '';
    let contactId, status;
    if (contentType.includes('application/x-www-form-urlencoded')) {
      const form = await request.formData();
      contactId = form.get('id');
      status = form.get('status');
    } else {
      return { ok: false, error: '対応していないContent-Type' };
    }

    if (!contactId || !status) {
      return { ok: false, error: 'id と status が必要です' };
    }

    return await updateContactStatus(d1, contactId, status);
  } catch {
    return { ok: false, error: 'ステータスの変更に失敗しました' };
  }
}

// 管理者が電話・メール・対面・以前のLINEなどで受け付けた記録を手動登録する。
export async function handleManualContact(form, env) {
  const d1 = db(env);
  if (!d1) return {ok:false};
  const text = key => typeof form.get(key) === 'string' ? form.get(key).trim() : '';
  const received = text('received_at');
  const source = text('channel');
  const nonce = text('nonce');
  const body = text('body');
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(received) || !Number.isFinite(Date.parse(received+'+09:00')) ||
    !['電話','メール','LINEの過去の連絡','対面','その他'].includes(source) || !/^[a-f0-9-]{36}$/i.test(nonce) || !body || body.length>10000) return {ok:false};
  try {
    const result = await upsertContact(d1,{source:'manual',source_id:nonce,name:text('name').slice(0,500),email:text('email').slice(0,500),subject:text('subject').slice(0,500),body,received_at:new Date(received+'+09:00').toISOString(),metadata:{受信経路:source}});
    return {ok:true,id:result.id};
  } catch { return {ok:false}; }
}

// ---- Webhook 受信用（functions/api/contact/ から呼ばれる内部関数） ----
export { upsertContact, upsertLineEvent, markLineUnsent, updateLineProfile };
