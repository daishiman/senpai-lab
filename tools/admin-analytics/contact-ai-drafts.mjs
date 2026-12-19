// Cloudflareで受け付け、専用MacランナーのCodexで作成する下書きキュー。
const DAILY_LIMIT = 30;
const MAX_ATTEMPTS = 3;
const LEASE_MS = 10 * 60 * 1000;
const JOB_LIFETIME_MS = 24 * 60 * 60 * 1000;
const ERROR_CODES = ['timeout', 'auth', 'rate_limit', 'invalid_output', 'runner_error'];

export const isUuid = value => typeof value === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value);
export const validSubject = subject => typeof subject === 'string' && subject.trim() && subject.length <= 200 && !/[\x00-\x1f\x7f]/.test(subject);
export const validBody = body => typeof body === 'string' && Boolean(body.trim()) && body.length <= 10000;
export const workerConfigured = env => typeof env.CONTACT_AI_WORKER_SECRET === 'string' && env.CONTACT_AI_WORKER_SECRET.length >= 32;

const iso = timestamp => new Date(timestamp).toISOString();

function redact(text, contact) {
  let value = String(text || '');
  for (const personal of [contact.email, contact.person_email, contact.name, contact.person_name]) {
    if (personal) value = value.replaceAll(personal, '（連絡者）');
  }
  return value.replace(/[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}/g, '（メールアドレス）').replace(/\b(?:\+?\d[\d -]{8,}\d)\b/g, '（電話番号）').slice(0, 6000);
}

async function expireJobs(d1, now) {
  // 最終試行のリース切れ、または丸一日処理されなかった要求は終了する。
  await d1.prepare(`UPDATE contact_ai_requests SET status='failed',error_code='timeout',input_json='{}',lease_token=NULL,lease_expires_at=NULL,updated_at=?
    WHERE status IN ('queued','running') AND (expires_at<=? OR (status='running' AND lease_expires_at<=? AND attempt>=?))`)
    .bind(now,now,now,MAX_ATTEMPTS).run();
}

export async function enqueueAiDraft(d1, contact, form) {
  const id = form.get('ai_nonce');
  if (!isUuid(id)) return { ok:false,error:'AI下書きの受付画面を開き直してください。' };
  const timestamp = Date.now();
  const now = iso(timestamp);
  await expireJobs(d1, now);
  const existing = await d1.prepare('SELECT id,contact_id,status FROM contact_ai_requests WHERE id=?').bind(id).first();
  if (existing) return existing.contact_id === contact.id ? { ok:true, jobId:existing.id } : { ok:false,error:'AI下書きの受付画面を開き直してください。' };
  const instruction = form.get('guidance');
  const input = { subject:redact(contact.subject,contact), inquiry:redact(contact.body,contact), guidance:redact(typeof instruction === 'string' ? instruction.slice(0,1000) : '',contact) };
  // 受付キーと連絡先ごとの同時作成制約、日次回数の予約を単一SQLにする。
  const reservation = await d1.prepare(`INSERT OR IGNORE INTO contact_ai_requests(id,contact_id,status,input_json,available_at,expires_at,created_at,updated_at)
    SELECT ?,?,'queued',?,?,?,?,? WHERE (SELECT COUNT(*) FROM contact_ai_requests WHERE created_at>=?)<? RETURNING id`)
    .bind(id,contact.id,JSON.stringify(input),now,iso(timestamp+JOB_LIFETIME_MS),now,now,now.slice(0,10),DAILY_LIMIT).first();
  if (reservation) return { ok:true,jobId:id };
  const active = await d1.prepare("SELECT id FROM contact_ai_requests WHERE contact_id=? AND status IN ('queued','running')").bind(contact.id).first();
  if (active) return { ok:true,jobId:active.id };
  return { ok:false,error:'本日のAI利用上限に達しました。本文は手入力で作成できます。' };
}

export async function getAiDraftContext(d1, contactId, params) {
  const selectedId = params.get('ai_job');
  const fields = 'id,status,attempt,available_at,expires_at,lease_expires_at,error_code,draft_subject,draft_body,created_at,updated_at';
  const selected = selectedId && isUuid(selectedId) ? await d1.prepare(`SELECT ${fields} FROM contact_ai_requests WHERE id=? AND contact_id=?`).bind(selectedId,contactId).first() : null;
  const job = selected ?? await d1.prepare(`SELECT ${fields} FROM contact_ai_requests WHERE contact_id=? ORDER BY created_at DESC,id DESC LIMIT 1`).bind(contactId).first();
  const usage = await d1.prepare(`SELECT COUNT(*) AS requests,COALESCE(SUM(attempt),0) AS attempts,COALESCE(SUM(status='completed'),0) AS completed
    FROM contact_ai_requests WHERE created_at>=?`).bind(iso(Date.now()).slice(0,7)).first();
  if (job && ['queued','running'].includes(job.status) && job.expires_at <= iso(Date.now())) {
    job.status = 'failed';job.error_code = 'timeout';
  }
  return { job,usage,nonce:crypto.randomUUID() };
}

export async function claimAiDraft(d1, timestamp = Date.now()) {
  const now = iso(timestamp);
  await expireJobs(d1, now);
  const leaseToken = crypto.randomUUID();
  const row = await d1.prepare(`UPDATE contact_ai_requests SET status='running',attempt=attempt+1,lease_token=?,lease_expires_at=?,updated_at=?
    WHERE id=(SELECT id FROM contact_ai_requests WHERE attempt<? AND expires_at>? AND ((status='queued' AND available_at<=?) OR (status='running' AND lease_expires_at<=?))
    ORDER BY available_at,created_at,id LIMIT 1) RETURNING id,lease_expires_at,attempt,input_json`)
    .bind(leaseToken,iso(timestamp+LEASE_MS),now,MAX_ATTEMPTS,now,now,now).first();
  if (!row) return { ok:true,job:null };
  return { ok:true,job:{id:row.id,leaseToken,leaseExpiresAt:row.lease_expires_at,attempt:row.attempt,maxAttempts:MAX_ATTEMPTS,input:JSON.parse(row.input_json)} };
}

export async function completeAiDraft(d1, body, timestamp = Date.now()) {
  const { id,leaseToken,draft } = body;
  if (!isUuid(id) || !isUuid(leaseToken) || !validSubject(draft?.subject) || !validBody(draft?.body)) return { error:'Invalid completion',statusCode:400 };
  const now = iso(timestamp);
  const saved = await d1.prepare(`UPDATE contact_ai_requests SET status='completed',draft_subject=?,draft_body=?,input_json='{}',error_code=NULL,updated_at=?
    WHERE id=? AND lease_token=? AND status='running' AND lease_expires_at>? AND expires_at>? RETURNING id`)
    .bind(draft.subject.trim(),draft.body,now,id,leaseToken,now,now).first();
  if (saved) return { ok:true,status:'completed' };
  const existing = await d1.prepare('SELECT status,draft_subject,draft_body FROM contact_ai_requests WHERE id=? AND lease_token=?').bind(id,leaseToken).first();
  if (existing?.status === 'completed' && existing.draft_subject === draft.subject.trim() && existing.draft_body === draft.body) return { ok:true,status:'completed' };
  return { error:'Lease conflict',statusCode:409 };
}

export async function failAiDraft(d1, body, timestamp = Date.now()) {
  const { id,leaseToken,retryable,errorCode } = body;
  if (!isUuid(id) || !isUuid(leaseToken) || typeof retryable !== 'boolean' || !ERROR_CODES.includes(errorCode)) return { error:'Invalid failure',statusCode:400 };
  const now = iso(timestamp);
  const existing = await d1.prepare('SELECT status,attempt,lease_expires_at,expires_at,error_code FROM contact_ai_requests WHERE id=? AND lease_token=?').bind(id,leaseToken).first();
  if (!existing) return { error:'Lease conflict',statusCode:409 };
  if (['queued','failed'].includes(existing.status) && existing.error_code === errorCode) return {ok:true,status:existing.status};
  if (existing.status !== 'running' || existing.lease_expires_at<=now || existing.expires_at<=now) return { error:'Lease conflict',statusCode:409 };
  const willRetry = retryable && existing.attempt < MAX_ATTEMPTS;
  const status = willRetry ? 'queued' : 'failed';
  const saved = await d1.prepare(`UPDATE contact_ai_requests SET status=?,error_code=?,available_at=?,input_json=CASE WHEN ?='failed' THEN '{}' ELSE input_json END,updated_at=?
    WHERE id=? AND lease_token=? AND status='running' AND lease_expires_at>? AND expires_at>? RETURNING id`)
    .bind(status,errorCode,iso(timestamp+60000*existing.attempt),status,now,id,leaseToken,now,now).first();
  if (saved) return {ok:true,status};
  // 同時の再送は状態確認のみで再実行しない。
  const repeated = await d1.prepare('SELECT status,error_code FROM contact_ai_requests WHERE id=? AND lease_token=?').bind(id,leaseToken).first();
  if (repeated?.status === status && repeated.error_code === errorCode) return {ok:true,status};
  return {error:'Lease conflict',statusCode:409};
}
