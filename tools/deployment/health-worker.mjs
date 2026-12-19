// Cron専用の監視Worker。公開ページの応答状態だけを確認し、非公開D1に集計を記録する。
const PUBLIC_ROUTES = ['/', '/services/', '/contact/', '/robots.txt', '/sitemap.xml', '/release-check.txt'];
const ADMIN_ROUTES = ['/admin/analytics', '/admin/analytics/'];

async function probe(origin, path, fetcher, admin = false) {
  const started = Date.now();
  try {
    const response = await fetcher(origin + path, {
      method:'HEAD', redirect:'manual', signal:AbortSignal.timeout(8000),
      headers:{'User-Agent':'senpai-lab-cloud-health/1.0','Cache-Control':'no-cache'},
    });
    const ok = admin ? [302,303,401,403].includes(response.status) : response.status===200;
    const blocked = /\b(?:noindex|none|nosnippet)\b|\bmax-snippet\s*:\s*0\b/i.test(response.headers.get('X-Robots-Tag')??'');
    const status = ok && (admin || !blocked) ? 'ok' : 'fail';
    return {label:path,status,http_status:response.status,elapsed_ms:Date.now()-started,detail:status==='ok'?'確認済み':blocked&&!admin?'検索掲載制限を検出':'想定外のHTTP応答'};
  } catch {
    return {label:path,status:'fail',http_status:null,elapsed_ms:Date.now()-started,detail:'HTTP応答を取得できません'};
  }
}

export async function runHealth(controller,env,fetcher=fetch) {
  // 日時から一意なキーを作るため、Cronの再実行でも同じ記録を更新する。
  const checkedAt = new Date(controller.scheduledTime).toISOString();
  const runId = `cf-${controller.scheduledTime}`;
  const origin = env.PUBLIC_ORIGIN;
  if (!/^https:\/\/(?:senpai-lab\.com|[a-z0-9-]+\.pages\.dev)$/.test(origin??'')) throw Error('公開先の設定を確認してください');
  const checks = [];
  // Freeプランの同時接続上限に余裕を残す。
  for (const group of [PUBLIC_ROUTES.slice(0,3),PUBLIC_ROUTES.slice(3)]) {
    checks.push(...await Promise.all(group.map(path=>probe(origin,path,fetcher))));
  }
  checks.push(...await Promise.all(ADMIN_ROUTES.map(path=>probe(origin,path,fetcher,true))));
  const status = checks.every(check=>check.status==='ok')?'success':'failure';
  const payload = JSON.stringify({date:checkedAt,origin,checks,status});
  const db=env.ANALYTICS_HISTORY_DB;
  await db.batch([
    db.prepare(`INSERT INTO operation_runs(run_id,attempt,kind,commit_sha,status,stage,run_url,checked_at)
      VALUES(?,1,'health',?,?,'public-check','',?) ON CONFLICT(run_id,attempt,kind) DO UPDATE SET
      status=excluded.status,checked_at=excluded.checked_at`).bind(runId,env.RELEASE_SHA,status,checkedAt),
    db.prepare(`INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at) VALUES('cloudflare_health',?,?,?)
      ON CONFLICT(kind,record_key) DO UPDATE SET payload_json=excluded.payload_json,updated_at=excluded.updated_at`).bind(runId,payload,checkedAt),
  ]);
  console.log(JSON.stringify({kind:'cloudflare_health',status,checked_at:checkedAt,checks:checks.length,failed:checks.filter(check=>check.status==='fail').length}));
  return {status,checks};
}

export default {
  async scheduled(controller,env) {
    const result=await runHealth(controller,env);
    if(result.status==='failure') throw Error('本番サイトの監視で異常を検出しました');
  },
};
