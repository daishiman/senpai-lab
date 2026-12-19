import { claimAiDraft, completeAiDraft, failAiDraft, workerConfigured } from '../../../tools/admin-analytics/contact-ai-drafts.mjs';

const headers = { 'Content-Type':'application/json; charset=utf-8', 'Cache-Control':'no-store', 'X-Content-Type-Options':'nosniff' };
const json = (body,status=200) => new Response(JSON.stringify(body),{status,headers});

export async function onRequest({request,env}) {
  if (request.method !== 'POST') return json({error:'Method not allowed'},405);
  if (!workerConfigured(env) || !env.ADMIN_CONTACTS?.prepare) return json({error:'Worker not configured'},503);
  const secret = env.CONTACT_AI_WORKER_SECRET;
  const provided = request.headers.get('X-Contact-AI-Worker-Secret');
  if (typeof provided !== 'string' || provided.length !== secret.length) return json({error:'Unauthorized'},401);
  let difference = 0;
  for (let i=0;i<secret.length;i++) difference |= secret.charCodeAt(i)^provided.charCodeAt(i);
  if (difference) return json({error:'Unauthorized'},401);
  try {
    const buffer=await request.arrayBuffer();
    if (buffer.byteLength>100000) return json({error:'Request too large'},413);
    let body;
    try { body=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(buffer)); }
    catch { return json({error:'Invalid JSON'},400); }
    if (!body || typeof body !== 'object' || Array.isArray(body)) return json({error:'Invalid request'},400);
    let result;
    if (body.action==='claim') result=await claimAiDraft(env.ADMIN_CONTACTS);
    else if (body.action==='complete') result=await completeAiDraft(env.ADMIN_CONTACTS,body);
    else if (body.action==='fail') result=await failAiDraft(env.ADMIN_CONTACTS,body);
    else return json({error:'Invalid action'},400);
    return result.statusCode ? json({error:result.error},result.statusCode) : json(result);
  } catch { return json({error:'Worker request failed'},500); }
}
