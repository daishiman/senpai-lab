// Cron専用の監視Worker。公開サイトマップのページを巡回して、非公開D1に集計を記録する。
import { ADMIN_ROUTES, headRequestOptions, isPublicOrigin, probeAdminAccess } from './access-probe.mjs';

const PUBLIC_ROUTES = ['/', '/services/', '/contact/', '/robots.txt', '/sitemap.xml', '/release-check.txt'];
const SITEMAP_PATH = '/sitemap.xml';
const MAX_ROUTES = 200;
const MAX_SITEMAP_BYTES = 64 * 1024;
const PAGES_PER_RUN = 12;
const CONCURRENCY = 3;
const INTERVAL_MS = 30 * 60 * 1000;

async function sitemapText(response) {
  if (!response.body) throw Error('サイトマップ本文なし');
  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8', {fatal:true});
  let size = 0;
  let text = '';
  try {
    while (true) {
      const {done, value} = await reader.read();
      if (done) return text + decoder.decode();
      size += value.byteLength;
      if (size > MAX_SITEMAP_BYTES) throw Error('サイトマップのサイズ上限');
      text += decoder.decode(value, {stream:true});
    }
  } catch (error) {
    await reader.cancel().catch(() => {});
    throw error;
  } finally {
    reader.releaseLock();
  }
}

async function sitemapRoutes(response, origin) {
  // Astroが生成するurlsetの形式だけを受け付ける。外部URL・認証経路・クエリは実行しない。
  const mime = response.headers.get('Content-Type')?.split(';')[0].trim().toLowerCase();
  if (!['application/xml', 'text/xml'].includes(mime)) {
    await response.body?.cancel();
    throw Error('サイトマップの形式');
  }
  const xml = await sitemapText(response);
  const root = /^\s*(?:<\?xml\s+[^<>]*\?>\s*)?<urlset(?:\s+xmlns=(["'])http:\/\/www\.sitemaps\.org\/schemas\/sitemap\/0\.9\1)?\s*>([\s\S]*)<\/urlset>\s*$/.exec(xml);
  if (!root) throw Error('サイトマップの形式');
  const entries = root[2].trim();
  // 更新日（lastmod）は生成側が日付だけで出力する。巡回には使わず、形式だけを確認する。
  const entry = /<url>\s*<loc>\s*([^<>\s]+)\s*<\/loc>\s*(?:<lastmod>\s*\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])\s*<\/lastmod>\s*)?<\/url>\s*/gy;
  const routes = new Set();
  while (entry.lastIndex < entries.length) {
    const match = entry.exec(entries);
    if (!match || routes.size >= MAX_ROUTES) throw Error('サイトマップの件数または形式');
    const url = match[1];
    const path = url.slice(origin.length);
    if (!url.startsWith(origin + '/') || !/^\/(?:[a-z0-9-]+\/)*$/.test(path) ||
        /^\/(?:admin|api|404)\//.test(path) || routes.has(path)) throw Error('サイトマップのURL');
    routes.add(path);
  }
  if (!PUBLIC_ROUTES.filter(path=>path.endsWith('/')).every(path=>routes.has(path))) throw Error('必須ページなし');
  return [...routes].sort();
}

async function probe(origin, path, fetcher, canonicalOrigin) {
  const started = Date.now();
  const sitemap = path === SITEMAP_PATH;
  const result = (status,http_status,detail,routes=null) => ({check:{label:path,status,http_status,elapsed_ms:Date.now()-started,detail},routes});
  try {
    const response = await fetcher(origin + path, {...headRequestOptions(), ...(sitemap ? {method:'GET'} : {})});
    const robotsTag = response.headers.get('X-Robots-Tag')??'';
    // 配信元のpages.devだけは、正規ドメインとの重複掲載を防ぐnoindexを許す。
    const directives = origin.endsWith('.pages.dev') ? robotsTag.replace(/\bnoindex\b/gi,'') : robotsTag;
    const blocked = /\b(?:noindex|none|nosnippet)\b|\bmax-snippet\s*:\s*0\b/i.test(directives);
    if (response.status !== 200 || blocked) {
      if (sitemap) await response.body?.cancel();
      return result('fail',response.status,blocked?'検索掲載制限を検出':'想定外のHTTP応答');
    }
    if (sitemap) {
      try {
        const routes = await sitemapRoutes(response,canonicalOrigin);
        return result('ok',response.status,`公開ページ ${routes.length}件の一覧を確認済み`,routes);
      } catch {
        return result('fail',response.status,'公開ページ一覧の形式・URL・件数を確認できません');
      }
    }
    return result('ok',response.status,'確認済み');
  } catch {
    return result('fail',null,'HTTP応答を取得できません');
  }
}

async function probePages(origin, paths, fetcher, canonicalOrigin=origin) {
  const results = [];
  for (let start=0;start<paths.length;start+=CONCURRENCY) {
    results.push(...await Promise.all(paths.slice(start,start+CONCURRENCY).map(path=>probe(origin,path,fetcher,canonicalOrigin))));
  }
  return results;
}

export async function runHealth(controller,env,fetcher=fetch) {
  // 日時から一意なキーを作るため、Cronの再実行でも同じ記録を更新する。
  const checkedAt = new Date(controller.scheduledTime).toISOString();
  const runId = `cf-${controller.scheduledTime}`;
  const origin = env.PUBLIC_ORIGIN;
  const canonicalOrigin = env.CANONICAL_ORIGIN ?? origin;
  // Pagesの先行配信でも、サイトマップは独自ドメインで生成される。
  const pagesFallback = origin === 'https://senpai-lab.pages.dev' && canonicalOrigin === 'https://senpai-lab.com';
  if (!isPublicOrigin(origin) || (canonicalOrigin !== origin && !pagesFallback)) throw Error('公開先と正規URLの設定を確認してください');
  // 固定の公開点検は毎回行い、サイトマップの新規ページを重複なく巡回する。
  const core = await probePages(origin,PUBLIC_ROUTES,fetcher,canonicalOrigin);
  const checks = core.map(result=>result.check);
  const routes = core.find(result=>result.check.label===SITEMAP_PATH).routes;
  let coverage = {status:'unavailable'};
  if (routes) {
    const additional = routes.filter(path=>!PUBLIC_ROUTES.includes(path));
    const batchCount = Math.ceil(additional.length/PAGES_PER_RUN);
    const batchIndex = batchCount ? Math.floor(controller.scheduledTime/INTERVAL_MS)%batchCount : 0;
    const paths = additional.slice(batchIndex*PAGES_PER_RUN,(batchIndex+1)*PAGES_PER_RUN);
    checks.push(...(await probePages(origin,paths,fetcher)).map(result=>result.check));
    coverage = {status:'ready',sitemap_pages:routes.length,rotating_pages:additional.length,checked_pages:routes.length-additional.length+paths.length,
      batch:batchCount?batchIndex+1:0,batch_count:batchCount};
  }
  checks.push(...await Promise.all(ADMIN_ROUTES.map(path=>probeAdminAccess(origin,path,{issuer:env.ACCESS_ISSUER??'',emailAuth:env.ADMIN_EMAIL_AUTH===true,fetcher}))));
  const status = checks.every(check=>check.status==='ok')?'success':'failure';
  const payload = JSON.stringify({date:checkedAt,origin,checks,status,coverage});
  const db=env.ANALYTICS_HISTORY_DB;
  await db.batch([
    db.prepare(`INSERT INTO operation_runs(run_id,attempt,kind,commit_sha,status,stage,run_url,checked_at)
      VALUES(?,1,'health',?,?,'public-check','',?) ON CONFLICT(run_id,attempt,kind) DO UPDATE SET
      status=excluded.status,checked_at=excluded.checked_at`).bind(runId,env.RELEASE_SHA,status,checkedAt),
    db.prepare(`INSERT INTO monitor_snapshots(kind,record_key,payload_json,updated_at) VALUES('cloudflare_health',?,?,?)
      ON CONFLICT(kind,record_key) DO UPDATE SET payload_json=excluded.payload_json,updated_at=excluded.updated_at`).bind(runId,payload,checkedAt),
  ]);
  console.log(JSON.stringify({kind:'cloudflare_health',status,checked_at:checkedAt,checks:checks.length,failed:checks.filter(check=>check.status==='fail').length,coverage}));
  return {status,checks,coverage};
}

export default {
  async scheduled(controller,env) {
    const result=await runHealth(controller,env);
    if(result.status==='failure') throw Error('本番サイトの監視で異常を検出しました');
  },
};
