import { claimAiDraft, completeAiDraft, failAiDraft, workerConfigured } from '../../../tools/admin-analytics/contact-ai-drafts.mjs';
import { jsonResponder, matchesSharedSecret, isJsonObject, readJson } from '../../../tools/admin-analytics/contact-http.mjs';

const json = jsonResponder('application/json; charset=utf-8');

export async function onRequest({request,env}) {
  if (request.method !== 'POST') return json({error:'Method not allowed'},405);
  if (!workerConfigured(env) || !env.ADMIN_CONTACTS?.prepare) return json({error:'Worker not configured'},503);
  if (!matchesSharedSecret(env.CONTACT_AI_WORKER_SECRET, request.headers.get('X-Contact-AI-Worker-Secret'))) return json({error:'Unauthorized'},401);
  try {
    const { body, error, status } = await readJson(request,100000);
    if (error) return json({error},status);
    if (!isJsonObject(body)) return json({error:'Invalid request'},400);
    let result;
    if (body.action==='claim') result=await claimAiDraft(env.ADMIN_CONTACTS);
    else if (body.action==='complete') result=await completeAiDraft(env.ADMIN_CONTACTS,body);
    else if (body.action==='fail') result=await failAiDraft(env.ADMIN_CONTACTS,body);
    else return json({error:'Invalid action'},400);
    return result.statusCode ? json({error:result.error},result.statusCode) : json(result);
  } catch { return json({error:'Worker request failed'},500); }
}
