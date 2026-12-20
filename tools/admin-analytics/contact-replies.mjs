// 管理者専用。受信記録から返信先を取得し、確認済みのメールだけを送信する。
import { enqueueAiDraft, getAiDraftContext, draftInput, workerConfigured, isUuid, validSubject, validBody } from './contact-ai-drafts.mjs';
import site from '../../site/src/data/site.json' with { type: 'json' };
import { parsedMetadata } from './contact-http.mjs';
import { answerRecord, answerValue } from './intake-form.mjs';
export const SENDER = 'manjumoto.daishi@senpai-lab.com';
const EMAIL = /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$/;
// 通信の各上限は25秒。処理を開始できる時間と、人が照合できる時間に余裕を持たせる。
const SEND_START_LIMIT_MS = 3 * 60 * 1000;
const RECONCILE_WAIT_MS = 5 * 60 * 1000;
const reconcileCutoff = () => new Date(Date.now() - RECONCILE_WAIT_MS).toISOString();

function recipient(contact) {
  const address = contact?.email || contact?.person_email || '';
  return address.length <= 254 && EMAIL.test(address) ? address : '';
}

function replyBcc(mode, to) {
  return mode === 'both' && to.toLowerCase() !== SENDER ? SENDER : null;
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
  const result = { sender: SENDER, recipient: to, draft: defaultDraft(contact), sendMode: to?'both':'self', gmailReady: false, aiReady: false, history: [], total: 0, unresolved: [] };
  let retry = null;
  try {
    const page = Math.max(1, Math.min(10000, parseInt(params.get('reply_page'), 10) || 1));
    result.page = page;
    result.total = (await d1.prepare('SELECT COUNT(*) AS n FROM contact_replies WHERE contact_id=?').bind(contact.id).first()).n;
    result.history = (await d1.prepare('SELECT r.*,d.mode,d.bcc,d.thread_id FROM contact_replies r LEFT JOIN contact_reply_delivery d ON d.reply_id=r.id WHERE r.contact_id=? ORDER BY r.created_at DESC,r.id DESC LIMIT 50 OFFSET ?')
      .bind(contact.id, (page - 1) * 50).all()).results ?? [];
    result.lastSent = await d1.prepare(`SELECT r.id,r.subject,r.updated_at,r.created_at FROM contact_replies r LEFT JOIN contact_reply_delivery d ON d.reply_id=r.id
      WHERE r.contact_id=? AND r.id<>r.contact_id AND r.status='sent' AND (d.mode='both' OR (d.mode IS NULL AND r.recipient<>?)) ORDER BY r.created_at DESC,r.id DESC LIMIT 1`).bind(contact.id,SENDER).first();
    const unresolved = await d1.prepare(`SELECT r.id,r.subject,r.body,r.recipient,r.status,r.updated_at,d.mode,d.bcc FROM contact_replies r LEFT JOIN contact_reply_delivery d ON d.reply_id=r.id
      WHERE r.contact_id=? AND r.status IN ('sending','uncertain') ORDER BY r.created_at DESC,r.id DESC`).bind(contact.id).all();
    const cutoff = reconcileCutoff();
    result.unresolved = (unresolved.results ?? []).map(row => ({...row, canReconcile: row.status === 'uncertain' || row.updated_at <= cutoff}));
    result.gmailReady = gmailConfigured(env);
    const retryId = params.get('retry');
    if (retryId) {
      retry = await d1.prepare("SELECT r.subject,r.body,d.mode FROM contact_replies r LEFT JOIN contact_reply_delivery d ON d.reply_id=r.id WHERE r.id=? AND r.contact_id=? AND r.status='failed'").bind(retryId, contact.id).first();
    }
  } catch {
    result.error = '返信履歴の保存先が未設定です。管理者が設定を完了すると返信機能を利用できます。';
    result.gmailReady = false;
  }
  // 下書きキューの障害を返信履歴・Gmail送信に伝播させない。
  try {
    result.ai = await getAiDraftContext(d1,contact.id,params);
    result.aiReady = workerConfigured(env);
    if (result.aiReady) result.aiInput = draftInput(contact);
    const job = result.ai.job;
    if (job?.status === 'completed') {
      result.aiDraftSuppressed = Boolean(result.lastSent && result.lastSent.created_at >= job.created_at);
      if (!result.error && !result.aiDraftSuppressed) result.draft = {...result.draft,subject:job.draft_subject,body:job.draft_body};
    }
  } catch {
    result.aiError = 'AI下書きの履歴または保存先を読み込めません。本文を手入力できます。';
  }
  if (retry) { result.draft = { ...result.draft,subject:retry.subject,body:retry.body }; result.sendMode = retry.mode ?? result.sendMode; }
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
  // 本番の互換日付でも転送を追わず、呼び出し元の response.ok 判定で3xxを拒否する。
  return fetch(url, { ...options, redirect: 'manual', signal: AbortSignal.timeout(25000) });
}

async function deliverGmail(env, reply, sendDeadline, diagnose = () => {}) {
  let token;
  try {
    const auth = await boundedFetch('https://oauth2.googleapis.com/token', {
      method: 'POST', body: new URLSearchParams({ client_id: env.CONTACT_GMAIL_CLIENT_ID,
        client_secret: env.CONTACT_GMAIL_CLIENT_SECRET, refresh_token: env.CONTACT_GMAIL_REFRESH_TOKEN, grant_type: 'refresh_token' }),
    });
    if (!auth.ok) { diagnose(`token-http-${auth.status}`); return { status: 'failed' }; }
    token = (await auth.json()).access_token;
    if (!token) { diagnose('token-missing'); return { status: 'failed' }; }
    // 実際の認証先アカウントも照合し、別の Gmail から誤送信しない。
    const identity = await boundedFetch('https://openidconnect.googleapis.com/v1/userinfo', { headers: { Authorization: `Bearer ${token}` } });
    if (!identity.ok) { diagnose(`identity-http-${identity.status}`); return { status: 'failed' }; }
    const account = await identity.json();
    if (account.email !== SENDER || account.email_verified !== true) { diagnose('identity-mismatch'); return { status: 'failed' }; }
  } catch { diagnose('token-or-identity-network'); return { status: 'failed' }; }
  // 中断から復帰した古い処理が、管理者の照合後に遅れて送信を開始することを防ぐ。
  if (Date.now() >= sendDeadline) { diagnose('send-deadline'); return { status: 'failed' }; }
  try {
    const result = await boundedFetch('https://gmail.googleapis.com/gmail/v1/users/me/messages/send', {
      method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
      body: JSON.stringify({ raw: gmailRaw(reply), ...(reply.threadId ? {threadId:reply.threadId} : {}) }),
    });
    if (!result.ok) { diagnose(`gmail-http-${result.status}`); return { status: result.status >= 500 || result.status === 408 ? 'uncertain' : 'failed' }; }
    const sent = await result.json();
    return typeof sent.id === 'string' && sent.id ? { status: 'sent', providerId: sent.id,threadId:typeof sent.threadId==='string'?sent.threadId:null } : { status: 'uncertain' };
  } catch { diagnose('gmail-network'); return { status: 'uncertain' }; }
}

// 管理者本人への確認コードだけを既存の送信専用Gmailから送る。問い合わせ情報には保存しない。
export async function sendAdministratorLoginCode(env, code, diagnose = () => {}) {
  if (!gmailConfigured(env) || !/^[0-9]{8}$/.test(code)) { diagnose('configuration'); return false; }
  const result = await deliverGmail(env, { id: crypto.randomUUID(), recipient: SENDER,
    subject: `${site.brand} 管理画面の確認コード`, body: `確認コード: ${code}\n有効期限は5分です。心当たりがなければ、このメールを無視してください。` }, Date.now()+60000, diagnose);
  return result.status === 'sent';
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
  if (operation === 'reply_reconcile') {
    const replyId = form.get('reply_id');
    const status = form.get('reconcile_result');
    if (!isUuid(replyId) || !['sent','failed'].includes(status) || form.get('reconcile_confirm') !== 'yes') return {ok:false,error:'Gmailの送信済みメールを照合し、確認結果を選択してください。'};
    const saved = await d1.prepare(`UPDATE contact_replies SET status=?,updated_at=? WHERE id=? AND contact_id=?
      AND (status='uncertain' OR (status='sending' AND updated_at<=?)) RETURNING id`).bind(status,new Date().toISOString(),replyId,id,reconcileCutoff()).first();
    return saved ? {ok:true,id} : {ok:false,error:'送信処理中、または照合済みの操作です。返信履歴を更新して確認してください。'};
  }
  if (operation !== 'reply_send' || !gmailConfigured(env)) return { ok: false, error: 'Gmailの送信設定が必要です。' };
  const nonce = form.get('nonce');
  const subject = form.get('subject');
  const body = form.get('body');
  const mode = form.get('send_mode') ?? 'both';
  const to = mode === 'self' ? SENDER : recipient(contact);
  if (!['both','self'].includes(mode) || !to) return {ok:false,error:'有効な返信先と送信方法を確認してください。'};
  if (!isUuid(nonce) || nonce === id || !validSubject(subject) || !validBody(body) || form.get('send_confirm') !== 'yes') return { ok: false, error: '件名・本文・送信の確認を入力してください。' };
  const bcc = replyBcc(mode, to);
  const reply = { id: nonce, recipient: to, subject: subject.trim(), body, bcc };
  if (mode === 'both' && contact.source_id?.startsWith('gmail:')) {
    const meta = parsedMetadata(contact);
    if (typeof meta?.gmailThreadId === 'string' && /^[A-Za-z0-9_-]{1,300}$/.test(meta.gmailThreadId) && typeof meta.rfcMessageId === 'string' && /^<[^<>\s\x00-\x1f\x7f]{1,500}>$/.test(meta.rfcMessageId)) {
      reply.threadId=meta.gmailThreadId;reply.reference=meta.rfcMessageId;
    }
  }
  return reserveAndDeliver(env, id, reply, mode);
}

// 受付確認と管理者の返信で、同じ配送予約・履歴・不確定時の扱いを共用する。
async function reserveAndDeliver(env, id, reply, mode) {
  const d1 = env.ADMIN_CONTACTS;
  const timestamp = Date.now();
  const now = new Date(timestamp).toISOString();
  const { id: nonce, body, bcc } = reply;
  // 未確定の送信がある連絡は、別nonceでも予約させない。判定と登録を単一SQLにする。
  const claim = await d1.prepare(`INSERT OR IGNORE INTO contact_replies(id,contact_id,recipient,subject,body,status,created_at,updated_at)
    SELECT ?,?,?,?,?,'sending',?,? WHERE NOT EXISTS (SELECT 1 FROM contact_replies WHERE contact_id=? AND status IN ('sending','uncertain'))
    RETURNING id`).bind(nonce,id,reply.recipient,reply.subject,body,now,now,id).first();
  if (!claim) {
    const existing = await d1.prepare('SELECT contact_id FROM contact_replies WHERE id=?').bind(nonce).first();
    if (existing?.contact_id === id) return { ok:true,id };
    return { ok:false,error:existing?'送信操作をやり直してください。':'送信結果が未確定の返信があります。Gmailの送信済みメールを照合してから新しい返信を行ってください。' };
  }
  // 配送詳細を先に保存できた場合にだけ外部送信する。途中で止まっても再送しない。
  try { await d1.prepare('INSERT INTO contact_reply_delivery(reply_id,mode,bcc) VALUES (?,?,?)').bind(nonce,mode,bcc).run(); }
  catch {
    await d1.prepare("UPDATE contact_replies SET status='failed',updated_at=? WHERE id=?").bind(new Date().toISOString(),nonce).run();
    return {ok:true,id};
  }
  const delivered = gmailConfigured(env) ? await deliverGmail(env, reply, timestamp + SEND_START_LIMIT_MS) : { status: 'failed' };
  await d1.batch([
    d1.prepare('UPDATE contact_replies SET status=?,provider_id=?,updated_at=? WHERE id=? AND status=\'sending\'')
      .bind(delivered.status, delivered.providerId ?? null, new Date().toISOString(), nonce),
    d1.prepare('UPDATE contact_reply_delivery SET thread_id=? WHERE reply_id=?').bind(delivered.threadId ?? null,nonce),
  ]);
  return { ok:true, id };
}

// フォームに保存された原本から受付控えを組み立てる。再送で回答・宛先を書き換えない。
function formReceiptBody(contact, hasRecipient) {
  const metadata = parsedMetadata(contact);
  const details = (Array.isArray(metadata.answers) ? metadata.answers : []).map(answerRecord).map(answer => {
    const value = answerValue(answer.value, '、');
    return value.trim() ? `${answer.title}\n${value}` : '';
  }).filter(Boolean).join('\n\n');
  const opening = hasRecipient
    ? `このたびは${site.brand}へお問い合わせいただき、誠にありがとうございます。\nご相談を受け付けました。内容を確認のうえ、順次メールでご連絡いたします。\n入力内容の修正や追加がございましたら、このメールにご返信ください。`
    : '新しいフォームのお問い合わせを受け付けました。返信用メールアドレスが有効でないため、申込者への控えは送信できません。';
  return `${opening}\n\n【ご入力内容の控え】\n${details || contact.body || '（記入内容なし）'}\n\n${site.brand}\nhttps://senpai-lab.com/`;
}

export async function sendFormReceipt(env, id) {
  const contact = await env.ADMIN_CONTACTS.prepare("SELECT id,email,body,metadata FROM contacts WHERE id=? AND source='google_form'").bind(id).first();
  if (!contact) throw new Error('フォームの受信記録が見つかりません。');
  const to = recipient(contact);
  const mode = to ? 'both' : 'self';
  const bcc = replyBcc(mode, to);
  // 受付記録IDを固定の送信操作IDとして使い、トリガーの再実行や同時受信を冪等にする。
  return reserveAndDeliver(env, id, { id, recipient: to || SENDER, bcc,
    subject: `【${site.brand}】お問い合わせを受け付けました（回答内容の控え）`, body: formReceiptBody(contact, Boolean(to)) }, mode);
}
