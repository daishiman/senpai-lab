import test from 'node:test';
import assert from 'node:assert/strict';
import { runHealth } from './health-worker.mjs';
import { makeSitemap } from '../../site/scripts/search-feeds.mjs';

const INTERVAL_MS=30*60*1000;
const CORE_PAGES=['/','/services/','/contact/'];
function sitemap(origin,paths=CORE_PAGES) {
  return new Response(`<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">${paths.map(path=>`<url><loc>${origin+path}</loc></url>`).join('')}</urlset>`,{headers:{'Content-Type':'application/xml; charset=utf-8'}});
}
function normalResponse(url,origin,paths=CORE_PAGES) {
  if(url.endsWith('/sitemap.xml'))return sitemap(origin,paths);
  return new Response(null,{status:url.includes('/admin/')?403:200});
}

function fixture() {
  const writes=[];
  return {writes,env:{PUBLIC_ORIGIN:'https://senpai-lab.pages.dev',RELEASE_SHA:'a'.repeat(40),ANALYTICS_HISTORY_DB:{
    prepare(sql){return {bind(...params){return {sql,params}}}},
    async batch(rows){writes.push(rows);return rows.map(()=>({success:true}))},
  }}};
}

test('CloudflareのCron監視は固定8件を点検し、同時刻の再実行で同じ実行IDを使う',async()=>{
  const {env,writes}=fixture();
  const calls=[];
  const source=async(url,options)=>{calls.push({url,options});return normalResponse(url,env.PUBLIC_ORIGIN)};
  const scheduledTime=Date.parse('2026-12-19T04:30:00Z');
  assert.equal((await runHealth({scheduledTime},env,source)).status,'success');
  assert.equal(calls.length,8);
  assert.ok(calls.every(call=>call.options.method===(call.url.endsWith('/sitemap.xml')?'GET':'HEAD')&&call.options.redirect==='manual'));
  assert.equal(writes[0].length,2);
  assert.equal(writes[0][0].params[0],`cf-${scheduledTime}`);
  assert.equal(JSON.parse(writes[0][1].params[1]).checks.length,8);
  assert.deepEqual(JSON.parse(writes[0][1].params[1]).coverage,{status:'ready',sitemap_pages:3,rotating_pages:0,checked_pages:3,batch:0,batch_count:0});
  await runHealth({scheduledTime},env,source);
  assert.equal(writes[1][0].params[0],writes[0][0].params[0]);
});

test('追加ページが公開サイトマップから取り込まれ、各回12件以下・同時3件以下で全ページを巡回する',async()=>{
  const {env,writes}=fixture();
  const paths=Array.from({length:25},(_,i)=>`/articles/new-${i}/`);
  let active=0,peak=0;
  const calls=[];
  const source=async(url,options)=>{
    active++;peak=Math.max(peak,active);
    calls.push(url);
    try {
      await Promise.resolve();
      assert.equal(options.redirect,'manual');
      return normalResponse(url,env.PUBLIC_ORIGIN,[...CORE_PAGES,...paths]);
    } finally {active--}
  };
  const seen=new Set();
  for(let i=0;i<3;i++) {
    calls.length=0;
    const result=await runHealth({scheduledTime:i*INTERVAL_MS},env,source);
    assert.equal(result.status,'success');
    assert.equal(result.coverage.sitemap_pages,28);
    assert.equal(result.coverage.batch_count,3);
    assert.equal(result.coverage.batch,i+1);
    assert.ok(calls.length<=20);
    assert.equal(new Set(calls).size,calls.length);
    for(const path of paths)if(calls.includes(env.PUBLIC_ORIGIN+path))seen.add(path);
    assert.deepEqual(JSON.parse(writes.at(-1)[1].params[1]).coverage,result.coverage);
  }
  assert.equal(peak,3);
  assert.deepEqual(seen,new Set(paths));
  paths.push('/new-policy/');
  const future=await runHealth({scheduledTime:2*INTERVAL_MS},env,source);
  assert.equal(future.coverage.sitemap_pages,29);
  assert.ok(future.checks.some(check=>check.label==='/new-policy/'));
  const failed=await runHealth({scheduledTime:2*INTERVAL_MS},env,async(url,options)=>url.endsWith('/new-policy/') ? new Response(null,{status:404}) : source(url,options));
  assert.equal(failed.status,'failure');
  assert.equal(failed.checks.find(check=>check.label==='/new-policy/').http_status,404);
});

test('Pagesの先行配信は独自ドメインのサイトマップを照合し、点検先はPagesのまま維持する',async()=>{
  const {env}=fixture();
  env.CANONICAL_ORIGIN='https://senpai-lab.com';
  const paths=[...CORE_PAGES,'/articles/new/'];
  const calls=[];
  const source=async url=>{
    calls.push(url);
    return url.endsWith('/sitemap.xml')?sitemap(env.CANONICAL_ORIGIN,paths):normalResponse(url,env.PUBLIC_ORIGIN);
  };
  const result=await runHealth({scheduledTime:0},env,source);
  assert.equal(result.status,'success');
  assert.equal(result.coverage.sitemap_pages,paths.length);
  assert.ok(calls.includes(env.PUBLIC_ORIGIN+'/articles/new/'));
  assert.ok(calls.every(url=>url.startsWith(env.PUBLIC_ORIGIN+'/')));

  // 独自ドメインとPagesの混在・別ドメイン・クエリは受け付けない。
  const xml=await sitemap(env.CANONICAL_ORIGIN,paths).text();
  for(const invalid of [
    xml.replace(env.CANONICAL_ORIGIN+'/articles/',env.PUBLIC_ORIGIN+'/articles/'),
    xml.replaceAll(env.CANONICAL_ORIGIN,env.PUBLIC_ORIGIN),
    xml.replaceAll(env.CANONICAL_ORIGIN,'https://other.pages.dev'),
    xml.replace('/articles/new/','/articles/new/?q=private'),
  ]) {
    calls.length=0;
    const failed=await runHealth({scheduledTime:0},env,async url=>url.endsWith('/sitemap.xml')
      ? new Response(invalid,{headers:{'Content-Type':'application/xml'}}):source(url));
    assert.equal(failed.status,'failure');
    assert.equal(failed.coverage.status,'unavailable');
    assert.equal(calls.length,7);
    assert.ok(calls.every(url=>url.startsWith(env.PUBLIC_ORIGIN+'/')));
  }
  for(const canonical of ['https://other.pages.dev','https://senpai-lab.com.invalid','https://senpai-lab.com/']) {
    await assert.rejects(runHealth({scheduledTime:0},{...env,CANONICAL_ORIGIN:canonical},source),/公開先と正規URL/);
  }
  await assert.rejects(runHealth({scheduledTime:0},{...env,PUBLIC_ORIGIN:'https://other.pages.dev'},source),/公開先と正規URL/);
});

test('サイト側が生成する更新日付き・更新日なしの混在したサイトマップを巡回に使う',async()=>{
  const {env}=fixture();
  const paths=[...CORE_PAGES,'/articles/dated/','/articles/undated/'];
  // 監視用に書いた見本ではなく生成側の出力を通し、形式の変更で監視だけが止まることを防ぐ。
  const xml=makeSitemap(paths.map(path=>({path})),env.PUBLIC_ORIGIN,[{path:'/articles/dated/',lastmod:'2026-12-22'}],
    [{path:'/services/',date:'2026-12-21',reason:'本文の変更'}]);
  assert.equal(xml.match(/<lastmod>/g).length,2);
  const result=await runHealth({scheduledTime:0},env,async url=>url.endsWith('/sitemap.xml')
    ? new Response(xml,{headers:{'Content-Type':'application/xml'}}):normalResponse(url,env.PUBLIC_ORIGIN));
  assert.equal(result.status,'success');
  assert.equal(result.coverage.sitemap_pages,paths.length);
  assert.ok(result.checks.some(check=>check.label==='/articles/dated/'));
});

test('不正・過大なサイトマップや取得失敗は巡回を中止して固定点検と失敗記録を維持する',async()=>{
  const {env,writes}=fixture();
  const wrap=text=>new Response(text,{headers:{'Content-Type':'text/xml'}});
  const extra=tags=>()=>wrap(`<urlset>${CORE_PAGES.map(path=>`<url><loc>${env.PUBLIC_ORIGIN+path}</loc>${tags}</url>`).join('')}</urlset>`);
  const bad=[
    extra('<lastmod></lastmod>'),
    extra('<lastmod>2026-13-01</lastmod>'),
    extra('<lastmod>昨日</lastmod>'),
    extra('<lastmod>2026-12-22</lastmod><lastmod>2026-12-22</lastmod>'),
    extra('<image>private</image>'),
    ()=>sitemap(env.PUBLIC_ORIGIN,[...CORE_PAGES,'/ok/','/../admin/']),
    ()=>sitemap(env.PUBLIC_ORIGIN,[...CORE_PAGES,'/api/test/']),
    ()=>sitemap(env.PUBLIC_ORIGIN,[...CORE_PAGES,'/admin/analytics/']),
    ()=>sitemap(env.PUBLIC_ORIGIN,[...CORE_PAGES,'/ok/?token=private']),
    ()=>sitemap(env.PUBLIC_ORIGIN,[...CORE_PAGES,'/ok/','/ok/']),
    ()=>sitemap(env.PUBLIC_ORIGIN,['/','/contact/']),
    ()=>sitemap(env.PUBLIC_ORIGIN,[...CORE_PAGES,...Array.from({length:198},(_,i)=>`/articles/${i}/`)]),
    ()=>wrap(`<urlset><url><loc>https://outside.example/</loc></url></urlset>`),
    ()=>wrap('<urlset><url><loc>broken</loc></urlset>'),
    ()=>wrap('<sitemapindex></sitemapindex>'),
    ()=>wrap(' '.repeat(65*1024)),
    ()=>new Response(null,{headers:{'Content-Type':'text/xml'}}),
    ()=>new Response('not XML'),
    ()=>new Response(null,{status:302,headers:{Location:'https://outside.example/'}}),
    ()=>new Response(null,{status:200,headers:{'X-Robots-Tag':'noindex'}}),
    ()=>{throw Error('private connection detail')},
  ];
  for(const make of bad) {
    const calls=[];
    const result=await runHealth({scheduledTime:0},env,async url=>{
      calls.push(url);
      return url.endsWith('/sitemap.xml')?make():normalResponse(url,env.PUBLIC_ORIGIN);
    });
    assert.equal(result.status,'failure');
    assert.deepEqual(result.coverage,{status:'unavailable'});
    assert.equal(calls.length,8);
    assert.equal(result.checks.find(check=>check.label==='/sitemap.xml').status,'fail');
    assert.doesNotMatch(writes.at(-1)[1].params[1],/private|outside\.example/);
  }
});

test('200ページの上限でも17回で全ページを監視し、旧形式のurlsetも読み込む',async()=>{
  const {env}=fixture();
  const paths=[...CORE_PAGES,...Array.from({length:197},(_,i)=>`/articles/page-${i}/`)];
  const seen=new Set();
  for(let i=0;i<17;i++) {
    const result=await runHealth({scheduledTime:i*INTERVAL_MS},env,async url=>url.endsWith('/sitemap.xml')
      ? new Response(`<urlset>${paths.map(path=>`<url><loc>${env.PUBLIC_ORIGIN+path}</loc></url>`).join('')}</urlset>`,{headers:{'Content-Type':'text/xml'}})
      : normalResponse(url,env.PUBLIC_ORIGIN));
    assert.equal(result.status,'success');
    assert.equal(result.coverage.batch_count,17);
    for(const check of result.checks)if(paths.includes(check.label))seen.add(check.label);
  }
  assert.deepEqual(seen,new Set(paths));
});

test('公開ページの異常・管理者ページの露出・通信障害を失敗として記録する',async()=>{
  const {env,writes}=fixture();
  const result=await runHealth({scheduledTime:0},env,async url=>{
    if(url.endsWith('/contact/'))throw Error('private error');
    if(url.endsWith('/robots.txt'))return new Response(null,{status:500});
    if(url.endsWith('/services/'))return new Response(null,{status:200,headers:{'X-Robots-Tag':'none'}});
    return url.endsWith('/sitemap.xml')?sitemap(env.PUBLIC_ORIGIN):new Response(null,{status:200});
  });
  assert.equal(result.status,'failure');
  assert.equal(result.checks.filter(check=>check.status==='fail').length,5);
  assert.doesNotMatch(writes[0][1].params[1],/private error/);
  await assert.rejects(runHealth({scheduledTime:0},{...env,PUBLIC_ORIGIN:'https://invalid.example'},fetch));
});

test('配信元のpages.devのnoindexは正常、正規ドメインのnoindexは異常として扱う',async()=>{
  for(const [origin,tag,status] of [
    ['https://senpai-lab.pages.dev','noindex, noindex','success'],
    ['https://senpai-lab.pages.dev','noindex, nosnippet','failure'],
    ['https://senpai-lab.com','noindex','failure'],
  ]) {
    const {env}=fixture();
    env.PUBLIC_ORIGIN=origin;
    const result=await runHealth({scheduledTime:0},env,async url=>{
      const response=normalResponse(url,origin);
      response.headers.set('X-Robots-Tag',tag);
      return response;
    });
    assert.equal(result.status,status,origin+' '+tag);
  }
});

test('共有Access点検の発行者をCron監視でも確認する',async()=>{
  const {env,writes}=fixture();
  env.PUBLIC_ORIGIN='https://senpai-lab.com';
  const issuer='https://senpai-test.cloudflareaccess.com';
  const source=async url=>url.includes('/admin/')?new Response(null,{status:302,headers:{Location:`${issuer}/cdn-cgi/access/login/senpai-lab.com?private=synthetic`}}):normalResponse(url,env.PUBLIC_ORIGIN);
  const safe=await runHealth({scheduledTime:0},{...env,ACCESS_ISSUER:issuer},source);
  assert.equal(safe.status,'success');
  assert.match(safe.checks.at(-1).detail,/Accessのログイン要求/);
  const unsafe=await runHealth({scheduledTime:1},{...env,ACCESS_ISSUER:'https://other.cloudflareaccess.com'},source);
  assert.equal(unsafe.status,'failure');
  const denied=await runHealth({scheduledTime:2},{...env,ACCESS_ISSUER:issuer},async url=>normalResponse(url,env.PUBLIC_ORIGIN));
  assert.equal(denied.status,'failure');
  assert.match(denied.checks.at(-1).detail,/Accessログイン要求の確認待ち/);
  assert.doesNotMatch(writes[0][1].params[1],/synthetic|private=/);
});
