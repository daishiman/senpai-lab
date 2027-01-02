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

const publicOrigins = ['https://senpai-lab.com', 'https://senpai-lab.pages.dev'];

// 公開サイトの画面から届いたJSONだけを受け付ける。断るときは番号、受け付けるときは0を返す。
export function refusePublicPost(request, path) {
  const url = new URL(request.url);
  if (url.pathname !== path || url.search) return 404;
  if (request.method !== 'POST') return 405;
  if (!publicOrigins.includes(url.origin) || request.headers.get('Origin') !== url.origin) return 403;
  if (!/^application\/json(?:\s*;\s*charset\s*=\s*(?:utf-8|"utf-8"))?$/i.test(request.headers.get('Content-Type') || '')) return 415;
  return 0;
}

export function publicResponse(status, body) {
  const headers = { 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' };
  if (body) headers['Content-Type'] = 'application/json; charset=utf-8';
  if (status === 405) headers.Allow = 'POST';
  return new Response(body ? JSON.stringify(body) : null, { status, headers });
}

// 本文の長さを確かめながら読み、上限を超えたらすぐに止める。
export async function readLimitedJson(request, maxBytes) {
  const length = request.headers.get('Content-Length');
  if (length !== null && !/^\d+$/.test(length)) return { status: 400 };
  if (Number(length) > maxBytes) return { status: 413 };
  if (!request.body) return { status: 400 };

  const reader = request.body.getReader();
  const bytes = new Uint8Array(maxBytes);
  let size = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (size + value.byteLength > maxBytes) {
        await reader.cancel();
        return { status: 413 };
      }
      bytes.set(value, size);
      size += value.byteLength;
    }
    if (length !== null && size !== Number(length)) return { status: 400 };
    return parseJson(bytes.subarray(0, size));
  } catch {
    return { status: 400 };
  } finally {
    reader.releaseLock();
  }
}

// 保存済みメタデータの旧形式・欠損は共通の読み取り処理で扱う。
export function parsedMetadata(contact) {
  try {
    const value = JSON.parse(contact.metadata || '{}');
    return isJsonObject(value) ? value : {};
  } catch { return {}; }
}
