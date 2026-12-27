import { createHash } from 'node:crypto';
import { renderAdminShell } from './layout.mjs';
import { document as adminDocument, response } from './dashboard.mjs';
import { recordingData } from './youtube-store.mjs';
import { studioScript as script, studioCss } from './youtube-studio.mjs';

const digest = createHash('sha256').update(script).digest('base64');
const headers = { 'Content-Type': 'application/json; charset=utf-8' };
export async function youtubePage(request, db, emailLogin) {
  const url = new URL(request.url);
  const post = request.method === 'POST';
  if (post && request.headers.get('Origin') !== url.origin) return response('この管理画面から操作してください。', 403);
  if (!post && url.searchParams.get('format') !== 'json') {
    const shell = renderAdminShell({view:'youtube',heading:'YouTube収録管理',
      description:'業種と職種から台本を探し、収録状況と短縮できた時間を記録します。',
      body:'<style>'+studioCss+'</style><div id="studioYt">台本を読み込んでいます…</div>', emailLogin});
    const html = adminDocument('YouTube収録',shell,true).replace('</body>', () => '<script>'+script+'</script></body>');
    const page = response(request.method === 'HEAD' ? null : html);
    // Only this view needs authenticated same-origin requests.
    page.headers.set('Content-Security-Policy',page.headers.get('Content-Security-Policy')
      .replace('script-src ', "connect-src 'self'; script-src 'sha256-"+digest+"' "));
    return page;
  }
  let payload;
  if (post) {
    if (request.headers.get('Content-Type')?.split(';')[0] !== 'application/json') return response(null,415);
    if (Number(request.headers.get('Content-Length')) > 3000000) return response(null,413);
    try { payload = await request.json(); } catch { return response(null,400); }
    if (!payload || typeof payload !== 'object') return response(null,400);
  }
  try {
    const result=await recordingData(db, payload);
    if (typeof result === 'number') return response(null,result);
    return response(request.method === 'HEAD' ? null : JSON.stringify(result),200,headers);
  } catch {
    return response('収録記録を取得・保存できません。DBの接続をお確かめください。',503);
  }
}
