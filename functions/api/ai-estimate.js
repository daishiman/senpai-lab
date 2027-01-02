import { publicResponse, readLimitedJson, refusePublicPost } from '../../tools/admin-analytics/contact-http.mjs';
import { saveEstimate } from '../../tools/admin-analytics/estimate-store.mjs';

const maxBytes = 8 * 1024;

export async function onRequest({ request, env }) {
  const refused = refusePublicPost(request, '/api/ai-estimate');
  if (refused) return publicResponse(refused);

  try {
    const { body, status } = await readLimitedJson(request, maxBytes);
    if (status) return publicResponse(status);
    return publicResponse(await saveEstimate(env?.ADMIN_CONTACTS, body));
  } catch {
    return publicResponse(500);
  }
}
