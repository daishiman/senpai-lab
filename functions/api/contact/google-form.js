// Google フォーム回答の受信エンドポイント。
// Apps Script (google-forms-bridge.gs) から POST で呼ばれる。
// 認証: 共有シークレット（CONTACT_FORM_SECRET）をヘッダーで検証する。
// 参照: https://developers.google.com/apps-script/reference/forms/form-response
import { sendFormReceipt } from '../../../tools/admin-analytics/contact-replies.mjs';
import { upsertContact } from '../../../tools/admin-analytics/contact-store.mjs';
import { jsonResponder, sharedSecretConfigured, matchesSharedSecret, isJsonObject, readJson } from '../../../tools/admin-analytics/contact-http.mjs';

const json = jsonResponder();

export async function onRequest({ request, env }) {
  if (request.method !== 'POST') {
    return json({ error: 'Method not allowed' }, 405);
  }

  // 共有シークレットによる認証
  const secret = env.CONTACT_FORM_SECRET;
  if (!sharedSecretConfigured(secret)) {
    return json({ error: 'Server configuration error' }, 503);
  }

  if (!matchesSharedSecret(secret, request.headers.get('X-Form-Secret'))) {
    return json({ error: 'Unauthorized' }, 401);
  }

  if (!env.ADMIN_CONTACTS?.prepare) {
    return json({ error: 'Database not configured' }, 503);
  }

  try {
    const { body, error, status } = await readJson(request, 200_000);
    if (error) return json({ error }, status);
    if (!body || typeof body !== 'object') {
      return json({ error: 'Invalid request body' }, 400);
    }

    // Apps Script から送られるフィールド:
    // responseId, timestamp, name, email, subject, body, metadata (追加フィールド)
    const { responseId, timestamp, name, email, subject, body: messageBody, metadata } = body;

    if (typeof responseId !== 'string' || !responseId || responseId.length > 300 || typeof timestamp !== 'string' || Number.isNaN(Date.parse(timestamp))) {
      return json({ error: 'responseId and timestamp are required' }, 400);
    }

    const fields = isJsonObject(metadata) ? metadata : {};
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

    // 新しい受付控えの対象は、フォーム側で有効化後の回答に指定されたものに限る。
    // 保存と配送の状態は別々に保持し、同じ回答IDの再送で控えが重複しない。
    if (body.sendReceipt === true) {
      const receipt = await sendFormReceipt(env, result.id);
      if (!receipt.ok) return json({ error: 'Receipt pending' }, 503);
    }
    return json({ ok: true, ...result });
  } catch (error) {
    return json({ error: 'Internal error' }, 500);
  }
}
