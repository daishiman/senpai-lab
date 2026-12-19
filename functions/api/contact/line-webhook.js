// LINE Messaging API Webhook 受信エンドポイント。
// 署名検証（HMAC-SHA256）で正当性を確認し、メッセージを D1 に蓄積する。
// 返信は送らない。プロフィール名は取得可能であれば更新する。
// 参照:
//   https://developers.line.biz/en/docs/messaging-api/verify-webhook-signature/
//   https://developers.line.biz/en/docs/messaging-api/receiving-messages/

import { upsertContact, upsertLineEvent, markLineUnsent, updateLineProfile } from '../../../tools/admin-analytics/contact-store.mjs';

const HEADERS = {
  'Content-Type': 'application/json',
  'Cache-Control': 'no-store',
  'X-Content-Type-Options': 'nosniff',
};

function json(body, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: HEADERS });
}

// LINE Webhook の署名検証（HMAC-SHA256）
async function verifySignature(body, signature, channelSecret) {
  if (!signature || !channelSecret) return false;
  try {
    const key = await crypto.subtle.importKey('raw', new TextEncoder().encode(channelSecret), { name: 'HMAC', hash: 'SHA-256' }, false, ['verify']);
    const mac = Uint8Array.from(atob(signature), char => char.charCodeAt(0));
    return mac.length === 32 && await crypto.subtle.verify('HMAC', key, mac, body);
  } catch { return false; }
}

// LINE プロフィール名の取得（取得不能な場合は null）
async function fetchDisplayName(userId, channelAccessToken) {
  if (!channelAccessToken || !userId) return null;
  try {
    const response = await fetch(`https://api.line.me/v2/bot/profile/${encodeURIComponent(userId)}`, {
      headers: { Authorization: `Bearer ${channelAccessToken}` },
      signal: AbortSignal.timeout(5000),
    });
    if (!response.ok) return null;
    const profile = await response.json();
    return profile.displayName ?? null;
  } catch {
    // プロフィール取得不能（ブロック、未フォロー等）
    return null;
  }
}

function extractTextFromMessage(message) {
  if (!message) return '';
  if (message.type === 'text') return message.text ?? '';
  if (message.type === 'image') return '（画像）';
  if (message.type === 'video') return '（動画）';
  if (message.type === 'audio') return '（音声）';
  if (message.type === 'file') return `（ファイル: ${message.fileName ?? '不明'}）`;
  if (message.type === 'sticker') return '（スタンプ）';
  if (message.type === 'location') return `（位置情報: ${message.title ?? ''} ${message.address ?? ''}）`.trim();
  return `（${message.type ?? '不明な形式'}）`;
}

export async function onRequest({ request, env }) {
  if (request.method !== 'POST') {
    return json({ error: 'Method not allowed' }, 405);
  }

  const channelSecret = env.LINE_CHANNEL_SECRET;
  if (!channelSecret || typeof channelSecret !== 'string') {
    return json({ error: 'Server configuration error' }, 503);
  }

  if (!env.ADMIN_CONTACTS?.prepare) {
    return json({ error: 'Database not configured' }, 503);
  }

  // LINEから受け取ったバイト列そのもので署名を照合する。
  const rawBody = await request.arrayBuffer();
  if (rawBody.byteLength > 1_000_000) return json({ error: 'Request too large' }, 413);
  if (!await verifySignature(rawBody, request.headers.get('x-line-signature'), channelSecret)) return json({ error: 'Invalid signature' }, 401);
  let parsed;
  try { parsed = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(rawBody)); }
  catch { return json({ error: 'Invalid JSON' }, 400); }
  if (!Array.isArray(parsed?.events)) return json({ error: 'Invalid events' }, 400);
  const d1 = env.ADMIN_CONTACTS;
  let failed = false;
  for (const event of parsed.events) {
    // 公式アカウント宛の個別トークだけを問い合わせとして扱う。
    if (event.source?.type !== 'user') continue;
    try {
      const userId = event.source?.userId;
      if (event.type === 'message' && event.message?.id) {
        const recorded = await upsertLineEvent(d1, event);
        if (recorded.unsent) continue;
        // イベント保存だけ成功した場合も再送によって連絡を復旧できる。
        const displayName = await fetchDisplayName(userId, env.LINE_CHANNEL_ACCESS_TOKEN);
        await upsertContact(d1, {
          source: 'line', source_id: event.message.id, name: displayName ?? '', email: null, subject: '',
          body: extractTextFromMessage(event.message).slice(0, 10000),
          received_at: Number.isFinite(event.timestamp) ? new Date(event.timestamp).toISOString() : new Date().toISOString(),
          metadata: { lineUserId: userId, lineMessageType: event.message.type },
        });
        if (userId && displayName) await updateLineProfile(d1, userId, displayName);
        const latest = await d1.prepare('SELECT unsent FROM line_events WHERE message_id=?').bind(event.message.id).first();
        if (latest?.unsent === 1) await markLineUnsent(d1, event.message.id);
      } else if (event.type === 'unsend' && event.unsend?.messageId) {
        await markLineUnsent(d1, event.unsend.messageId);
      } else if (['follow','unfollow'].includes(event.type)) await upsertLineEvent(d1,event);
    } catch { failed = true; }
  }
  // 保存失敗を成功として返さず、正規の再送に備える。既存記録は冪等に処理する。
  return failed ? json({ error: 'Temporary storage failure' }, 503) : json({ ok: true });
}
