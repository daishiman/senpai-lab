// 管理者専用。受信記録から返信先を取得し、確認済みのメールだけを送信する。
import { enqueueAiDraft, getAiDraftContext, workerConfigured, isUuid, validSubject, validBody } from './contact-ai-drafts.mjs';
const SENDER = 'manjumoto.daishi@senpai-lab.com';
const EMAIL = /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$/;

function recipient(contact) {
  const address = contact?.email || contact?.person_email || '';
  return address.length <= 254 && EMAIL.test(address) ? address : '';
}

function gmailConfigured(env) {
  return Boolean(env.CONTACT_GMAIL_CLIENT_ID && env.CONTACT_GMAIL_CLIENT_SECRET && env.CONTACT_GMAIL_REFRESH_TOKEN);
}

function defaultDraft(contact) {
  const subject = String(contact.subject || 'AI活用のご相談について').replace(/[\x00-\x1f\x7f]/g, ' ').slice(0, 195);
  return { subject: `Re: ${subject}`, body: '', nonce: crypto.randomUUID() };
}

export async function getReplyContext(env, contact, params) {
  if (!contact) return null;
  const d1 = env.ADMIN_CONTACTS;
  const to = recipient(contact);
  const result = { sender: SENDER, recipient: to, draft: defaultDraft(contact), sendMode: to?'both':'self', gmailReady: false, aiReady: false, history: [], total: 0 };
  try {
    const page = Math.max(1, Math.min(10000, parseInt(params.get('reply_page'), 10) || 1));
    result.page = page;
    result.total = (await d1.prepare('SELECT COUNT(*) AS n FROM contact_replies WHERE contact_id=?').bind(contact.id).first()).n;
    result.history = (await d1.prepare('SELECT r.*,d.mode,d.bcc,d.thread_id FROM contact_replies r LEFT JOIN contact_reply_delivery d ON d.reply_id=r.id WHERE r.contact_id=? ORDER BY r.created_at DESC,r.id DESC LIMIT 50 OFFSET ?')
      .bind(contact.id, (page - 1) * 50).all()).results ?? [];
    const ai = await getAiDraftContext(d1,contact.id,params);
    result.ai = ai;
    if (ai.job?.status === 'completed') result.draft = {...result.draft,subject:ai.job.draft_subject,body:ai.job.draft_body};
    result.gmailReady = gmailConfigured(env);
    result.aiReady = workerConfigured(env);
    const retryId = params.get('retry');
    if (retryId) {
      const retry = await d1.prepare("SELECT r.subject,r.body,d.mode FROM contact_replies r LEFT JOIN contact_reply_delivery d ON d.reply_id=r.id WHERE r.id=? AND r.contact_id=? AND r.status='failed'").bind(retryId, contact.id).first();
      if (retry) { result.draft = { ...result.draft,subject:retry.subject,body:retry.body }; result.sendMode = retry.mode ?? result.sendMode; }
    }
  } catch {
    result.error = '返信履歴の保存先が未設定です。管理者が設定を完了すると返信機能を利用できます。';
  }
  return result;
}

export async function getPersonReplies(d1, personId, params) {
  try {
    const page = Math.max(1, Math.min(10000, parseInt(params.get('reply_page'), 10) || 1));
    const total = (await d1.prepare('SELECT COUNT(*) AS n FROM contact_replies r JOIN contacts c ON c.id=r.contact_id WHERE c.person_id=?').bind(personId).first()).n;
    const history = (await d1.prepare('SELECT r.*,d.mode,d.bcc,d.thread_id FROM contact_replies r JOIN contacts c ON c.id=r.contact_id LEFT JOIN contact_reply_delivery d ON d.reply_id=r.id WHERE c.person_id=? ORDER BY r.created_at DESC,r.id DESC LIMIT 50 OFFSET ?')
      .bind(personId, (page - 1) * 50).all()).results ?? [];
    return { history, total, page };
  } catch { return { history: [], error: '返信履歴の保存先が未設定です。' }; }
}

function base64(text) {
  const bytes = new TextEncoder().encode(text);
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}

function encodedSubject(subject) {
  // RFC 2047 encoded-word の75文字制限。UTF-8文字を途中で分割しない。
  const parts = [];
  let chunk = '';
  for (const character of subject) {
    if (new TextEncoder().encode(chunk + character).length > 42) {
      parts.push(`=?UTF-8?B?${base64(chunk)}?=`);
      chunk = '';
    }
    chunk += character;
  }
  if (chunk) parts.push(`=?UTF-8?B?${base64(chunk)}?=`);
  return parts.join('\r\n ');
}

export function gmailRaw({ id, recipient: to, subject, body, bcc, reference }) {
  if (!isUuid(id) || !EMAIL.test(to) || !validSubject(subject) || (bcc && bcc !== SENDER)) throw new Error('不正なメール情報');
  const content = base64(body.replace(/\r?\n/g, '\r\n')).match(/.{1,76}/g)?.join('\r\n') || '';
  const references = typeof reference==='string' && /^<[^<>\s\x00-\x1f\x7f]{1,500}>$/.test(reference) ? [`In-Reply-To: ${reference}`,`References: ${reference}`] : [];
  const mime = [`From: ${SENDER}`, `To: ${to}`, ...(bcc ? [`Bcc: ${bcc}`] : []), `Subject: ${encodedSubject(subject)}`, `Message-ID: <${id}@senpai-lab.com>`, ...references,
    'MIME-Version: 1.0', 'Content-Type: text/plain; charset=UTF-8', 'Content-Transfer-Encoding: base64', '', content].join('\r\n');
  return base64(mime).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

async function boundedFetch(url, options) {
  return fetch(url, { ...options, redirect: 'error', signal: AbortSignal.timeout(25000) });
}

async function deliverGmail(env, reply) {
  let token;
  try {
    const auth = await boundedFetch('https://oauth2.googleapis.com/token', {
      method: 'POST', body: new URLSearchParams({ client_id: env.CONTACT_GMAIL_CLIENT_ID,
        client_secret: env.CONTACT_GMAIL_CLIENT_SECRET, refresh_token: env.CONTACT_GMAIL_REFRESH_TOKEN, grant_type: 'refresh_token' }),
    });
    if (!auth.ok) return { status: 'failed' };
    token = (await auth.json()).access_token;
    if (!token) return { status: 'failed' };
    // 実際の認証先アカウントも照合し、別の Gmail から誤送信しない。
    const identity = await boundedFetch('https://openidconnect.googleapis.com/v1/userinfo', { headers: { Authorization: `Bearer ${token}` } });
    if (!identity.ok) return { status: 'failed' };
    const account = await identity.json();
    if (account.email !== SENDER || account.email_verified !== true) return { status: 'failed' };
  } catch { return { status: 'failed' }; }
  try {
    const result = await boundedFetch('https://gmail.googleapis.com/gmail/v1/users/me/messages/send', {
      method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ raw: gmailRaw(reply), ...(reply.threadId ? {threadId:reply.threadId} : {}) }),
    });
    if (!result.ok) return { status: result.status >= 500 || result.status === 408 ? 'uncertain' : 'failed' };
    const sent = await result.json();
    return typeof sent.id === 'string' && sent.id ? { status: 'sent', providerId: sent.id,threadId:typeof sent.threadId==='string'?sent.threadId:null } : { status: 'uncertain' };
  } catch { return { status: 'uncertain' }; }
}

export async function handleContactReply(form, env) {
  const d1 = env.ADMIN_CONTACTS;
  const id = form.get('id');
  if (!d1?.prepare || typeof id !== 'string' || id.length > 100) return { ok: false, error: '問い合わせが見つかりません。' };
  const contact = await d1.prepare('SELECT c.*,p.email AS person_email,p.name AS person_name FROM contacts c LEFT JOIN people p ON c.person_id=p.id WHERE c.id=?').bind(id).first();
  if (!contact) return { ok:false,error:'問い合わせが見つかりません。' };
  const operation = form.get('operation');
  if (operation === 'reply_ai') {
    if (!workerConfigured(env) || form.get('ai_confirm') !== 'yes') return { ok: false, error: 'Codex連携設定と作成内容の確認が必要です。' };
    const result = await enqueueAiDraft(d1, contact, form);
    return { ...result, id, ai: true };
  }
  if (operation !== 'reply_send' || !gmailConfigured(env)) return { ok: false, error: 'Gmailの送信設定が必要です。' };
  const nonce = form.get('nonce');
  const subject = form.get('subject');
  const body = form.get('body');
  const mode = form.get('send_mode') ?? 'both';
  const to = mode === 'self' ? SENDER : recipient(contact);
  if (!['both','self'].includes(mode) || !to) return {ok:false,error:'有効な返信先と送信方法を確認してください。'};
  if (!isUuid(nonce) || !validSubject(subject) || !validBody(body) || form.get('send_confirm') !== 'yes') return { ok: false, error: '件名・本文・送信の確認を入力してください。' };
  const now = new Date().toISOString();
  const bcc = mode === 'both' && to.toLowerCase() !== SENDER ? SENDER : null;
  const reply = { id: nonce, recipient: to, subject: subject.trim(), body, bcc };
  if (mode === 'both' && contact.source_id?.startsWith('gmail:')) {
    let meta;
    try { meta=JSON.parse(contact.metadata || '{}'); } catch {}
    if (typeof meta?.gmailThreadId === 'string' && /^[A-Za-z0-9_-]{1,300}$/.test(meta.gmailThreadId) && typeof meta.rfcMessageId === 'string' && /^<[^<>\s\x00-\x1f\x7f]{1,500}>$/.test(meta.rfcMessageId)) {
      reply.threadId=meta.gmailThreadId;reply.reference=meta.rfcMessageId;
    }
  }
  const claim = await d1.prepare(`INSERT OR IGNORE INTO contact_replies(id,contact_id,recipient,subject,body,status,created_at,updated_at)
    VALUES (?,?,?,?,?,'sending',?,?) RETURNING id`).bind(nonce,id,reply.recipient,reply.subject,body,now,now).first();
  if (!claim) {
    const existing = await d1.prepare('SELECT contact_id FROM contact_replies WHERE id=?').bind(nonce).first();
    return existing?.contact_id === id ? { ok:true,id } : { ok:false,error:'送信操作をやり直してください。' };
  }
  // 配送詳細を先に保存できた場合にだけ外部送信する。途中で止まっても再送しない。
  try { await d1.prepare('INSERT INTO contact_reply_delivery(reply_id,mode,bcc) VALUES (?,?,?)').bind(nonce,mode,bcc).run(); }
  catch {
    await d1.prepare("UPDATE contact_replies SET status='failed',updated_at=? WHERE id=?").bind(new Date().toISOString(),nonce).run();
    return {ok:true,id};
  }
  const delivered = await deliverGmail(env, reply);
  await d1.batch([
    d1.prepare('UPDATE contact_replies SET status=?,provider_id=?,updated_at=? WHERE id=? AND status=\'sending\'')
      .bind(delivered.status, delivered.providerId ?? null, new Date().toISOString(), nonce),
    d1.prepare('UPDATE contact_reply_delivery SET thread_id=? WHERE reply_id=?').bind(delivered.threadId ?? null,nonce),
  ]);
  return { ok:true, id };
}
