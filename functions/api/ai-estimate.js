import { parseJson } from '../../tools/admin-analytics/contact-http.mjs';
import { saveEstimate } from '../../tools/admin-analytics/estimate-store.mjs';

const maxBytes = 8 * 1024;

function response(status) {
  const headers = { 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff' };
  if (status === 405) headers.Allow = 'POST';
  return new Response(null, { status, headers });
}

async function readBody(request) {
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

export async function onRequest({ request, env }) {
  const url = new URL(request.url);
  if (url.pathname !== '/api/ai-estimate' || url.search) return response(404);
  if (request.method !== 'POST') return response(405);
  if (!['https://senpai-lab.com', 'https://senpai-lab.pages.dev'].includes(url.origin)
      || request.headers.get('Origin') !== url.origin) return response(403);
  const type = request.headers.get('Content-Type') || '';
  if (!/^application\/json(?:\s*;\s*charset\s*=\s*(?:utf-8|"utf-8"))?$/i.test(type)) return response(415);

  try {
    const { body, status } = await readBody(request);
    if (status) return response(status);
    return response(await saveEstimate(env?.ADMIN_CONTACTS, body));
  } catch {
    return response(500);
  }
}
