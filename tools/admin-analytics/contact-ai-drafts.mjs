// Cloudflareで受け付け、専用MacランナーのCodexで作成する下書きキュー。
import { sharedSecretConfigured } from './contact-http.mjs';
const DAILY_LIMIT = 30;
const MAX_ATTEMPTS = 3;
const ERROR_CODES = ['timeout', 'auth', 'rate_limit', 'invalid_output', 'runner_error'];

export const isUuid = value => typeof value === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value);
export const validSubject = subject => typeof subject === 'string' && subject.trim() && subject.length <= 200 && !/[\x00-\x1f\x7f]/.test(subject);
export const validBody = body => typeof body === 'string' && Boolean(body.trim()) && body.length <= 10000;
export const workerConfigured = env => sharedSecretConfigured(env.CONTACT_AI_WORKER_SECRET);

const iso = timestamp => new Date(timestamp).toISOString();

// 本番ではD1がSQLを実行する時刻で期限を判定する。明示時刻は合成テスト用。
const DB_CLOCK = "WITH clock(now) AS (SELECT COALESCE(?,strftime('%Y-%m-%dT%H:%M:%fZ','now')))";
const NOW = '(SELECT now FROM clock)';
const at = timestamp => timestamp === undefined ? null : iso(timestamp);

function redact(text, contact) {
  let value = String(text || '');
  for (const personal of [contact.email, contact.person_email, contact.name, contact.person_name]) {
    if (personal) value = value.replaceAll(personal, '（連絡者）');
  }
  return value.replace(/[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}/g, '（メールアドレス）').replace(/\b(?:\+?\d[\d -]{8,}\d)\b/g, '（電話番号）').slice(0, 6000);
}

// プレビューとキュー入力で同じ伏せ字・文字数の条件を使う。
export function draftInput(contact, guidance = '') {
  return {
    subject: redact(contact.subject,contact),
    inquiry: redact(contact.body,contact),
    guidance: redact(typeof guidance === 'string' ? guidance.slice(0,1000) : '',contact),
  };
}

async function expireJobs(d1, timestamp) {
  // 最終試行のリース切れ、または丸一日処理されなかった要求は終了する。
  await d1.prepare(`${DB_CLOCK} UPDATE contact_ai_requests
    SET status='failed',error_code='timeout',input_json='{}',lease_token=NULL,lease_expires_at=NULL,updated_at=${NOW}
    WHERE status IN ('queued','running') AND
      (expires_at<=${NOW} OR (status='running' AND lease_expires_at<=${NOW} AND attempt>=?))`)
    .bind(at(timestamp),MAX_ATTEMPTS).run();
}

export async function enqueueAiDraft(d1, contact, form) {
  const id = form.get('ai_nonce');
  if (!isUuid(id)) return { ok:false,error:'AI下書きの受付画面を開き直してください。' };
  await expireJobs(d1);
  const existing = await d1.prepare('SELECT id,contact_id,status FROM contact_ai_requests WHERE id=?').bind(id).first();
  if (existing) return existing.contact_id === contact.id ? { ok:true, jobId:existing.id } : { ok:false,error:'AI下書きの受付画面を開き直してください。' };
  const input = draftInput(contact, form.get('guidance'));
  // 受付キーと連絡先ごとの同時作成制約、日次回数の予約を単一SQLにする。
  const reservation = await d1.prepare(`${DB_CLOCK} INSERT OR IGNORE INTO contact_ai_requests(id,contact_id,status,input_json,available_at,expires_at,created_at,updated_at)
    SELECT ?,?,'queued',?,${NOW},strftime('%Y-%m-%dT%H:%M:%fZ',${NOW},'+1 day'),${NOW},${NOW}
    WHERE (SELECT COUNT(*) FROM contact_ai_requests WHERE created_at>=date(${NOW}))<? RETURNING id`)
    .bind(null,id,contact.id,JSON.stringify(input),DAILY_LIMIT).first();
  if (reservation) return { ok:true,jobId:id };
  const active = await d1.prepare("SELECT id FROM contact_ai_requests WHERE contact_id=? AND status IN ('queued','running')").bind(contact.id).first();
  if (active) return { ok:true,jobId:active.id };
  return { ok:false,error:'本日のAI利用上限に達しました。本文は手入力で作成できます。' };
}

export async function getAiDraftContext(d1, contactId, params) {
  // 画面更新でも失効状態を保存し、処理されない入力の残留を防ぐ。
  await expireJobs(d1);
  const selectedId = params.get('ai_job');
  const fields = 'id,status,attempt,available_at,expires_at,lease_expires_at,error_code,draft_subject,draft_body,created_at,updated_at';
  const selected = selectedId && isUuid(selectedId) ? await d1.prepare(`SELECT ${fields} FROM contact_ai_requests WHERE id=? AND contact_id=?`).bind(selectedId,contactId).first() : null;
  const job = selected ?? await d1.prepare(`SELECT ${fields} FROM contact_ai_requests WHERE contact_id=? ORDER BY created_at DESC,id DESC LIMIT 1`).bind(contactId).first();
  const usage = await d1.prepare(`SELECT COUNT(*) AS requests,COALESCE(SUM(attempt),0) AS attempts,COALESCE(SUM(status='completed'),0) AS completed
    FROM contact_ai_requests WHERE created_at>=?`).bind(iso(Date.now()).slice(0,7)).first();
  return { job,usage,nonce:crypto.randomUUID() };
}

export async function claimAiDraft(d1, timestamp) {
  await expireJobs(d1, timestamp);
  const leaseToken = crypto.randomUUID();
  const row = await d1.prepare(`${DB_CLOCK} UPDATE contact_ai_requests
    SET status='running',attempt=attempt+1,lease_token=?,
      lease_expires_at=MIN(expires_at,strftime('%Y-%m-%dT%H:%M:%fZ',${NOW},'+10 minutes')),updated_at=${NOW}
    WHERE id=(SELECT id FROM contact_ai_requests
      WHERE attempt<? AND expires_at>${NOW} AND
        ((status='queued' AND available_at<=${NOW}) OR (status='running' AND lease_expires_at<=${NOW}))
      ORDER BY available_at,created_at,id LIMIT 1)
    RETURNING id,lease_expires_at,attempt,input_json`)
    .bind(at(timestamp),leaseToken,MAX_ATTEMPTS).first();
  if (!row) return { ok:true,job:null };
  return { ok:true,job:{id:row.id,leaseToken,leaseExpiresAt:row.lease_expires_at,attempt:row.attempt,maxAttempts:MAX_ATTEMPTS,input:JSON.parse(row.input_json)} };
}

export async function completeAiDraft(d1, body, timestamp) {
  const { id,leaseToken,draft } = body;
  if (!isUuid(id) || !isUuid(leaseToken) || !validSubject(draft?.subject) || !validBody(draft?.body)) return { error:'Invalid completion',statusCode:400 };
  const saved = await d1.prepare(`${DB_CLOCK} UPDATE contact_ai_requests
    SET status='completed',draft_subject=?,draft_body=?,input_json='{}',error_code=NULL,updated_at=${NOW}
    WHERE id=? AND lease_token=? AND status='running' AND lease_expires_at>${NOW} AND expires_at>${NOW} RETURNING id`)
    .bind(at(timestamp),draft.subject.trim(),draft.body,id,leaseToken).first();
  if (saved) return { ok:true,status:'completed' };
  await expireJobs(d1, timestamp);
  const existing = await d1.prepare('SELECT status,draft_subject,draft_body FROM contact_ai_requests WHERE id=? AND lease_token=?').bind(id,leaseToken).first();
  if (existing?.status === 'completed' && existing.draft_subject === draft.subject.trim() && existing.draft_body === draft.body) return { ok:true,status:'completed' };
  return { error:'Lease conflict',statusCode:409 };
}

export async function failAiDraft(d1, body, timestamp) {
  const { id,leaseToken,retryable,errorCode } = body;
  if (!isUuid(id) || !isUuid(leaseToken) || typeof retryable !== 'boolean' || !ERROR_CODES.includes(errorCode)) return { error:'Invalid failure',statusCode:400 };
  // 試行回数・期限・再試行の可否も同じSQLで判定し、別の所有者による更新を防ぐ。
  const retry = '(? AND attempt<?)';
  const saved = await d1.prepare(`${DB_CLOCK} UPDATE contact_ai_requests
    SET status=CASE WHEN ${retry} THEN 'queued' ELSE 'failed' END,
      error_code=?,available_at=strftime('%Y-%m-%dT%H:%M:%fZ',${NOW},printf('+%d seconds',60*attempt)),
      input_json=CASE WHEN ${retry} THEN input_json ELSE '{}' END,updated_at=${NOW}
    WHERE id=? AND lease_token=? AND status='running' AND lease_expires_at>${NOW} AND expires_at>${NOW}
    RETURNING status`)
    .bind(at(timestamp),Number(retryable),MAX_ATTEMPTS,errorCode,Number(retryable),MAX_ATTEMPTS,id,leaseToken).first();
  if (saved) return {ok:true,status:saved.status};
  await expireJobs(d1, timestamp);
  // 同一結果の再送は状態確認のみ。再試行判断も保存された結果と一致すること。
  const existing = await d1.prepare('SELECT status,attempt,error_code FROM contact_ai_requests WHERE id=? AND lease_token=?').bind(id,leaseToken).first();
  const expected = retryable && existing?.attempt < MAX_ATTEMPTS ? 'queued' : 'failed';
  if (existing?.status === expected && existing.error_code === errorCode) return {ok:true,status:existing.status};
  return {error:'Lease conflict',statusCode:409};
}
