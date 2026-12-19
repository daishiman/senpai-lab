// Google フォーム回答の受信エンドポイント。
// Apps Script (google-forms-bridge.gs) から POST で呼ばれる。
// 認証: 共有シークレット（CONTACT_FORM_SECRET）をヘッダーで検証する。
// 参照: https://developers.google.com/apps-script/reference/forms/form-response
import { upsertContact } from '../../../tools/admin-analytics/contact-store.mjs';

const HEADERS = {
  'Content-Type': 'application/json',
  'Cache-Control': 'no-store',
  'X-Content-Type-Options': 'nosniff',
};

function json(body, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: HEADERS });
}

export async function onRequest({ request, env }) {
  if (request.method !== 'POST') {
    return json({ error: 'Method not allowed' }, 405);
  }

  // 共有シークレットによる認証
  const secret = env.CONTACT_FORM_SECRET;
  if (!secret || typeof secret !== 'string' || secret.length < 32) {
    return json({ error: 'Server configuration error' }, 503);
  }

  const provided = request.headers.get('X-Form-Secret');
  let mismatch = !provided || provided.length !== secret.length;
  if (!mismatch) {
    let difference = 0;
    for (let index = 0; index < secret.length; index++) difference |= provided.charCodeAt(index) ^ secret.charCodeAt(index);
    mismatch = difference !== 0;
  }
  if (mismatch) {
    return json({ error: 'Unauthorized' }, 401);
  }

  if (!env.ADMIN_CONTACTS?.prepare) {
    return json({ error: 'Database not configured' }, 503);
  }

  try {
    const content = await request.arrayBuffer();
    if (content.byteLength > 200_000) return json({ error: 'Request too large' }, 413);
    let body;
    try { body = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(content)); } catch { return json({ error: 'Invalid JSON' }, 400); }
    if (!body || typeof body !== 'object') {
      return json({ error: 'Invalid request body' }, 400);
    }

    // Apps Script から送られるフィールド:
    // responseId, timestamp, name, email, subject, body, metadata (追加フィールド)
    const { responseId, timestamp, name, email, subject, body: messageBody, metadata } = body;

    if (typeof responseId !== 'string' || !responseId || responseId.length > 300 || typeof timestamp !== 'string' || Number.isNaN(Date.parse(timestamp))) {
      return json({ error: 'responseId and timestamp are required' }, 400);
    }

    const fields = metadata && typeof metadata === 'object' && !Array.isArray(metadata) ? metadata : {};
    if ('answers' in fields && (!Array.isArray(fields.answers) || fields.answers.some(answer =>
      !answer || typeof answer.id !== 'string' || typeof answer.title !== 'string' || !Object.hasOwn(answer, 'value')))) {
      return json({ error: 'Invalid form answers' }, 400);
    }
    const result = await upsertContact(env.ADMIN_CONTACTS, {
      source: 'google_form',
      source_id: responseId,
      name: typeof name === 'string' ? name.slice(0, 500) : '',
      email: typeof email === 'string' ? email.slice(0, 500) : null,
      subject: typeof subject === 'string' ? subject.slice(0, 500) : '',
      body: typeof messageBody === 'string' ? messageBody.slice(0, 10000) : '',
      received_at: new Date(timestamp).toISOString(),
      metadata: fields,
    });

    return json({ ok: true, ...result });
  } catch (error) {
    return json({ error: 'Internal error' }, 500);
  }
}
