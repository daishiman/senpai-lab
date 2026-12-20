// 問い合わせAPIで共有するHTTP処理。認証方式、設定不足時の応答、入力項目は各入口で定める。
export function jsonResponder(contentType = 'application/json') {
  const headers = {
    'Content-Type': contentType,
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
    'X-Robots-Tag': 'noindex, nofollow, noarchive',
  };
  return (body, status = 200) => new Response(JSON.stringify(body), { status, headers });
}

export function sharedSecretConfigured(secret) {
  return typeof secret === 'string' && secret.length >= 32;
}

export function matchesSharedSecret(secret, provided) {
  if (typeof provided !== 'string' || provided.length !== secret.length) return false;
  let difference = 0;
  for (let i = 0; i < secret.length; i++) difference |= secret.charCodeAt(i) ^ provided.charCodeAt(i);
  return difference === 0;
}

export function isJsonObject(value) {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value));
}

export function parseJson(bytes) {
  try {
    return { body: JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes)) };
  } catch {
    return { error: 'Invalid JSON', status: 400 };
  }
}

export async function readJson(request, maxBytes) {
  const bytes = await request.arrayBuffer();
  if (bytes.byteLength > maxBytes) return { error: 'Request too large', status: 413 };
  return parseJson(bytes);
}

// 保存済みメタデータの旧形式・欠損は共通の読み取り処理で扱う。
export function parsedMetadata(contact) {
  try {
    const value = JSON.parse(contact.metadata || '{}');
    return isJsonObject(value) ? value : {};
  } catch { return {}; }
}
