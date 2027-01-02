import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import fs from 'node:fs';
import { mockEnv, request, fetchKeys, snapshotV2 } from './fixture.mjs';
import { onRequest } from '../../functions/admin/analytics.js';
import { readChecks, recordCheck, todayInJapan } from './regional-checks.mjs';
import { adminDashboard } from './dashboard.mjs';

const regions = ['明石','兵庫','神戸'];
const sample = structuredClone(snapshotV2);
const prompts = regions.map((region,index) => ({
  region, question: region+'で会社の業務を自動化したいです。', topic: 'AI 業務自動化',
  id: 'sample'+index, results: index ? {} : {
    'grok-web': { state: 'cited', slot: 13, date: '2026-12-26', cited_path: '/services/' },
    'chatgpt-web': {state:'absent',slot:13,date:'2026-12-26'},
    'claude-web': { state: 'linked', mentioned: true, slot: 13, date: '2026-12-26' },
  },
}));
sample.regional_ai = { prompts, archive_end:'2026-12-26', other:[{region:'神戸',question:'神戸<旧質問>',results:{}}],
  comparison:{date:'2026-12-26',slot:13,questions:2,providers:{'grok-web':['cited','absent'],'google-ai-mode':['unclear','unclear']}} };
const path = '/admin/analytics/?view=aio';

test('同一のテーマの5地域の検索実績を並べ、県名付きも表示回数で加重する', () => {
  const terms = sample.scopes.queries;
  terms.watch = ['明石','兵庫','兵庫県','神戸'].map(prefix => ({
    term: prefix + ' AI 業務自動化', area: prefix.slice(0,2), topic:'AI 業務自動化', path:'/',
    ranking: {impressions:prefix==='兵庫県'?3:1,position:prefix==='兵庫県'?2:6},
  }));
  terms.current = {'/':{'兵庫 AI 業務自動化':[1,0],'兵庫県 AI 業務自動化':[3,2],'神戸 AI 業務自動化':[4,0]}};
  terms.missing = [];
  const page = () => adminDashboard(sample,new URLSearchParams({view:'search'}));
  const output = page().split('id="regional-keywords"')[1].split('重点語の一覧')[0];
  assert.match(output,/明石[^]*兵庫[^]*神戸[^]*表示未確認[^]*3.0位・4回表示・2クリック[^]*順位未取得・4回表示・0クリック/);
  terms.missing = Array(7).fill('2026-12-26');
  assert.match(page(), /id="regional-keywords"[^]*集計待ち/);
});

test('APIで取得した空白なしの地域語は1回だけ集計し、平均順位を一覧にも出す', () => {
  const fixture = structuredClone(sample);
  const scope = fixture.scopes.queries;
  scope.missing = [];
  scope.watch = [{ term:'加古川 AI 業務自動化', area:'加古川', topic:'AI 業務自動化', path:'/',
    ranking:{ impressions:4, position:3.5 }, aliases:['加古川市ai業務自動化'] }];
  scope.current = {'/':{'加古川市ＡＩ業務自動化':[4,1]}};
  const page = adminDashboard(fixture,new URLSearchParams({view:'search'}));
  assert.match(page,/id="regional-keywords"[^]*加古川[^]*姫路[^]*3.5位・4回表示・1クリック/);
  assert.match(page,/id="keyword-list"[^]*加古川 AI 業務自動化[^]*クリックあり[^]*3.5位/);
});

test('質問カードは地域ごとに結果を掲載し、引用品質と未判定・手入力・過去を分ける', () => {
  const show = (params, items) => adminDashboard(sample,new URLSearchParams(params),null,'',null,null,false,null,null,{aiChecks:items});
  const page = show('view=aio&ask=sample0&saved=yes',[
    {prompt_id:'sample0',provider:'chatgpt-web',outcome:'cited',checked_on:'2026-12-27',cited_path:'/<script>'},
    {prompt_id:'sample1',provider:'grok-web',outcome:'unclear',checked_on:'2026-12-27'},
    {prompt_id:'sample2',provider:'claude-web',outcome:'named',checked_on:'2026-12-27'},
  ]);
  assert.match(page,/ai-regions[^]*明石の質問[^]*兵庫の質問[^]*神戸の質問/);
  assert.match(page,/Grok　公式サイトを引用[^]*Claude|Claude　公式リンクのみ・社名あり/);
  assert.match(page,/確認結果を保存しました/);
  assert.match(page,/対象質問[^]*手動記録済み[^]*判定不能/);
  assert.ok(page.includes('神戸&lt;旧質問&gt;') && !page.includes('神戸<旧質問>'));
  assert.match(page,/id="ai-check"/);
  assert.match(page,/テーマ別に8地域の引用を比較する[^]*手動 1 \/ 1媒体[^]*引用未判定[^]*手動 0 \/ 1媒体/);
  assert.match(page,/手動で調べたAIごとの引用/);
  assert.match(page,/Grokで引用があり、ほかのAIで差があった質問/);
  assert.match(show('view=aio',[]),/過去 1 \/ 3媒体/);
  assert.match(show('view=aio',null),/手動記録を読み込めません/);
  assert.doesNotMatch(show('view=search',[]),/id="ai-check"/);
  assert.match(show('view=search',[]),/href="\/admin\/analytics\/\?view=youtube">YouTubeの台本と収録記録/);
});

test('公式ドメイン・実在の質問ID・日時と集計状態を検査し、不正な入力を保存しない',async()=>{
  const origin = sample.origin;
  const db = new DatabaseSync(':memory:');
  db.exec(fs.readFileSync(new URL('../../migrations/analytics/0004_regional_ai_checks.sql',import.meta.url),'utf8'));
  const adapter = { prepare(sql) {
    const stmt = db.prepare(sql);
    return {bind: (...args) => ({run: () => stmt.run(...args)}),all: () => ({results:stmt.all()})};
  }};
  const good = {prompt:'sample0',provider:'grok-web',checked_on:'2026-12-27',outcome:'cited',page:origin+'/services/?x=1#news'};
  const check = values => recordCheck(new URLSearchParams({...good,...values}),adapter,prompts,origin,'2026-12-28');
  for (const bad of [{provider:'invalid'}, {prompt:'other'},{checked_on:'2026-02-30'}, {checked_on:'2027-01-01'}, {outcome:'other'}, {outcome:'absent'}, {page:''}, {page:origin+'.test/'}, {page:origin+'/admin/private/'}]) assert.equal(await check(bad),400);
  assert.deepEqual(await readChecks(adapter),[]);
  assert.equal(await check({}),303);
  assert.equal((await readChecks(adapter))[0].cited_path,'/services/');
  assert.equal(await check({outcome:'named',page:''}),303);
  assert.equal(await check({outcome:'absent',page:'',checked_on:'2026-12-28'}),303);
  assert.deepEqual((await readChecks(adapter)).map(row=>row.outcome),['absent']);
  assert.equal(await readChecks(null),null);
  assert.equal(await readChecks({}),null);
  db.close();
});

test('AIの手動記録は管理者の同一オリジンだけに限定し、失敗時に成功と表示しない',async()=>{
  const original=globalThis.fetch;
  globalThis.fetch=fetchKeys;
  try {
    const url=sample.origin+path;
    const valid=await request({}, {},url);
    const writes=[];
    const db={prepare:()=>({all:async()=>({results:[]}),bind:(...args)=>({run:async()=>writes.push(args)})})};
    const env={...mockEnv,ADMIN_ANALYTICS:{get:async()=>sample},ANALYTICS_HISTORY_DB:db};
    const submit=async (origin,form,settings=env,auth=true)=>{
      const headers=new Headers(auth?valid.headers:undefined);
      headers.set('Origin',origin);
      return onRequest({request:new Request(url,{method:'POST',headers,body:form}),env:settings});
    };
    const body=new URLSearchParams({checked_on:todayInJapan(),provider:'gemini-web',outcome:'absent',prompt:'sample0'});
    assert.equal((await submit(sample.origin,body,env,false)).status,403);
    assert.equal((await submit('https://evil.invalid',body)).status,403);
    assert.equal((await submit(sample.origin,'not form data')).status,400);
    assert.equal((await submit(sample.origin,new URLSearchParams())).status,400);
    assert.equal((await submit(sample.origin,body,{...env,ADMIN_ANALYTICS:{get:async()=>null}})).status,503);
    assert.equal((await submit(sample.origin,body,{...env,ANALYTICS_HISTORY_DB:null})).status,503);
    const saved=await submit(sample.origin,body);
    assert.equal(saved.status,303);
    assert.match(saved.headers.get('Location'),/ask=sample0.*#ai-check/);
    assert.equal(writes.length,1);
    const html=await onRequest({request:valid,env});
    assert.match(await html.text(),/id="ai-regions"/);
  } finally {
    globalThis.fetch=original;
  }
});

test('Bing公式の根拠語は手動回答と分離して数え、地域の重複を避ける',()=>{
  const input = structuredClone(sample);
  input.insights.aio.bing_webmaster = {ai_performance:{status:'observed', grounding_queries:[
    {label:'兵庫県明石市 AI',citations:3}, {label:'兵庫県加古川市 AI',citations:2}, {label:'神戸と明石', citations:2},
    {label:'AI 神戸',citations:6},{label:'業務効率化',citations:2},
  ]}};
  const html=adminDashboard(input,new URLSearchParams({view:'aio'}));
  assert.match(html,/BingのAI引用に使われた検索語と引用数[^]*明石<[^]*?>3<[^]*兵庫<[^]*報告行なし[^]*神戸<[^]*?>6<[^]*加古川<[^]*?>2<[^]*複数地域/);
});

test('自動確認（CLI参考値）の列に Codex と Claude の結果を表示し、検索結果の有無を添える', () => {
  const input = structuredClone(sample);
  input.regional_ai.auto = {
    day: '2026-12-27', updated_at: '2026-12-27T18:41:00+09:00',
    providers: [{ key: 'codex-cli', name: 'Codex（ウェブ検索）' }, { key: 'claude-cli', name: 'Claude Code（ウェブ検索）' }],
    target: 6, done: 5,
    issues: [{ provider: 'codex-cli', reason: '時間内に回答が届かなかった', count: 1 }],
    results: [
      { prompt_id: 'sample0', provider: 'codex-cli', checked_on: '2026-12-27', outcome: 'cited', cited_path: '/services/', found: true },
      { prompt_id: 'sample0', provider: 'claude-cli', checked_on: '2026-12-27', outcome: 'absent', found: null },
      { prompt_id: 'sample1', provider: 'codex-cli', checked_on: '2026-12-27', outcome: 'named', found: false },
      { prompt_id: 'sample1', provider: 'claude-cli', checked_on: '2026-12-27', outcome: 'cited', cited_path: '/services/<workflows>/', found: null },
      { prompt_id: 'sample2', provider: 'claude-cli', checked_on: '2026-12-27', outcome: 'absent', found: true },
    ]
  };
  const html = adminDashboard(input, new URLSearchParams('view=aio'), null, '', null, null, false, null, null, { aiChecks:[] });
  assert.match(html, /自動確認（CLI参考値）/);
  assert.match(html, /2026-12-27に6回答中5回答を取得。未取得の理由　時間内に回答が届かなかった/);
  assert.match(html, /Codex（ウェブ検索）　公式サイトを引用　\/services\/　2026-12-27/);
  assert.match(html, /Claude Code（ウェブ検索）　掲載なし　　2026-12-27/);
  assert.match(html, /Codex（ウェブ検索）　社名のみ・検索結果にも掲載なし/);
  assert.match(html, /Claude Code（ウェブ検索）　公式サイトを引用　\/services\/&lt;workflows&gt;\//);
  assert.match(html, /Claude Code（ウェブ検索）　掲載なし・検索結果には掲載あり/);
  const malformed = structuredClone(input);
  malformed.regional_ai.auto.results[0].outcome = 'invalid';
  const html2 = adminDashboard(malformed, new URLSearchParams('view=aio'), null, '', null, null, false, null, null, { aiChecks:[] });
  assert.doesNotMatch(html2, /Codex（ウェブ検索）　公式サイトを引用/);
});
