import { cities } from './hyogo-areas.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import { rankProgress } from './rank-progress.mjs';
import { adminDashboard } from './dashboard.mjs';
import { snapshotV2 } from './fixture.mjs';

test('接続前には、全重点語を実行済みと数えない', () => {
  assert.equal(rankProgress(), null);
  const model = structuredClone(snapshotV2);
  model.scopes.queries.watch = [{ term:'明石 AI' }];
  model.scopes.queries.organic_check = { status:'unset', message:'接続待ち', rows:[],
    daily:['明石 AI 業務効率化'], repeat:['兵庫 AI 業務改善'], extra:[], cities:['明石','東京'] };
  const html = adminDashboard(model,new URLSearchParams('view=search'));
  assert.match(html, /href="#organic-check"/);
  assert.match(html, /id="organic-check"[^]*接続待ち[^]*明石 AI 業務効率化[^]*未取得[^]*兵庫 AI 業務改善/);
  assert.doesNotMatch(html,/本日の取得/);
});

test('自社と上位サイトをAPI条件・費用枠つきで分け、外部の文字列をエスケープする', () => {
  const watch = [{term:'明石 AI'}, {term:'兵庫 AI'}, {term:'神戸 AI'}];
  const results = [{host:'example.com',page:'/info/',title:'<img src=x>'}];
  const base = {day:'2027-01-01',results,depth:1,position:null};
  const rows = [{...base,term:watch[0].term,depth:2,position:2,page:'/services/'},
    {...base,term:watch[1].term}, {...base,term:watch[2].term,results:[],depth:0}];
  const body = rankProgress({watch,organic_check:{rows,day:base.day,checked:3,quota:9,cap:250,left:247,renewal:'2027-02-01'}}).body;
  for (const expected of ['共有無料枠の残り（見込み）247 / 250回','2027-02-01','2位','/services/','取得1件のため順位は未確定','自然検索の結果なし','&lt;img src=x&gt;', 'example.com/info/']) {
    assert.ok(body.includes(expected), expected);
  }
  assert.doesNotMatch(body, /<img src=x>|1件に掲載なし/);
});

test('検索語と検索地点を分けて表示し、両地点の履歴が混ざらない', () => {
  const term='兵庫 AI 業務自動化';
  const latest={term,day:'2027-01-02',depth:10,position:3,results:[]};
  const rows=[{...latest,city:'東京', samples:[{day:'2027-01-01',position:7},latest]},
    {...latest,city:'明石',position:1}];
  const report={daily:[],repeat:[term],extra:[],cities:['明石','東京'],rows};
  const body=rankProgress({organic_check:report}).body;
  assert.match(body,/明石からの検索[^]*東京からの検索[^]*兵庫 AI 業務自動化[^]*1位（2027-01-02）[^]*3位（2027-01-02）/);
  assert.match(body,/東京・2027-01-02[^]*直近30回[^]*7位/);
  assert.doesNotMatch(body,/明石・2027-01-02[^]*7位/);
  assert.equal(rankProgress({organic_check:{}}), null);
  assert.doesNotMatch(rankProgress({organic_check:{rows:[]}}).body,/未取得/);
});

test('Bright Dataの未接続・接続後の表示で重点語と追加枠を分ける', () => {
  const report = {daily:['兵庫 AI 業務改善'], related:['明石 AI 自動化'], cities:['明石','東京'],
    rows:[], used:16,checked:16,quota:164,cap:5000,left:4984,message:'Bright Data'};
  const body = rankProgress({organic_check:report}).body;
  assert.match(body,/Bright Data[^]*本日の送信予定 164回[^]*4,984 \/ 5,000回[^]*毎朝優先[^]*追加枠/);
  assert.match(body,/spread-5[^]*未送信分を先に[^]*15秒以上[^]*最大2巡[^]*非課金の通知が届いた分だけ戻します[^]*1条件3回まで[^]*次の予備回[^]*毎月1日[^]*更新を確かめて[^]*再確認を含めて1日最大320回/);
  assert.doesNotMatch(body, /次回更新日|undefined|原則隔日/);
});

test('表示できた条件、未判定、未送信を分け、ページごとに両地点の根拠と確認点を示す', () => {
  const latest=rankProgress({organic_check:{day:'2026-12-31',used:82,quota:200,left:4918,cap:5000,
    checked:38,unconfirmed:41,rechecks:3,recovered:[{seq:4,term:'明石 AI',city:'東京',action:'再確認で取得済み'}],rows:[]}}).body;
  assert.match(latest,/本日の送信予定 200回[^]*送信済み 82回（うち再確認 3回、解消 1件）[^]*判定できた条件 38件[^]*判定保留 41件[^]*未送信 118回/);
  const base = {term:'明石 AI 業務改善',path:'/services/workflows/',count:2,sites:['<outside>'],
    evidence:'明石 取得7件に掲載なし、東京 7位',check:'確認する点の例'};
  const report = {rows:[], used:24,checked:21,quota:164,reviews:[base,{...base,path:'/',repeat:true,sites:[]}]};
  const html = rankProgress({organic_check:report}).body;
  for (const expected of ['送信済み 24回','判定できた条件 21件','判定保留 3件','未送信 140回','次に見直すページ','業務改善',
      base.path,base.evidence,base.check,'&lt;outside&gt;','トップページ','共通なし','観測中','2日連続']) {
    assert.ok(html.includes(expected),expected);
  }
  assert.doesNotMatch(html, /<outside>|undefined/);
});

test('未取得・判定保留・掲載なしを区別し、前回と今回、日をまたいだ理由を分ける',()=>{
  const term='明石 AI 導入支援';
  const note={day:'2026-12-31',term,city:'明石',reason:'応答本文が空',detail:'HTTP 200・0バイト',action:'間隔を空ける'};
  const report={day:note.day,daily:[term],related:['兵庫 AI 相談'],cities:['明石','東京'],message:'取得を停止',
    issues:[note,{...note,city:'東京'}],past_issues:[{...note,term:'<項目>',day:'2026-12-30',detail:''}],
    reasons:{'応答本文が空':2},rows:[{term,city:'明石',day:'2026-12-30',position:6,results:[]}]};
  const body=rankProgress({organic_check:report}).body;
  for(const part of ['応答本文が空 2件','HTTP 200・0バイト','判定保留（応答本文が空）','前回 6位','間隔を空ける','記録なし','&lt;項目&gt;','前日までの記録']) {
    assert.ok(body.includes(part),part);
  }
  assert.doesNotMatch(body, /<項目>|undefined/);
});

test('非公開の検索画面で全41市町と神戸市9区の規模・業種・出典を照合できる',async()=>{
  const {readFileSync}=await import('node:fs');
  const queue=rankProgress({organic_check:{rows:[],reviews:[{
    term:'明石 AI',count:2,sites:[],path:'/',repeat:true,check:'確認',
    observations:[{term:'明石 AI',repeat:true,evidence:'4位'},{term:'伊丹 AI',repeat:false,evidence:'6位'}]
  }]}});
  assert.match(queue.body,/地域別に改善する検索語[^]*明石 AI[^]*伊丹 AI/);
  const {hyogoMarket}=await import('./hyogo-market.mjs');
  const stats=JSON.parse(readFileSync(new URL('../growth/hyogo-market-2024.json',import.meta.url),'utf8'));
  assert.equal(hyogoMarket(null),null);
  const {municipalities:towns,wards,prefecture:pref}=stats;
  assert.equal(new Set(towns.map(x=>x.name)).size,41);
  assert.equal(wards.length,9);
  for(const [parts,territory] of [[towns,pref],[wards,towns[0]]]) {
    for(const field of ['size','sectors']){
      const sums=territory[field].map((_,i)=>parts.reduce((n,part)=>n+part[field][i],0));
      assert.deepEqual(sums,territory[field]);
    }
    for(const field of ['hq','total'])assert.equal(territory[field],parts.reduce((v,x)=>v+x[field],0));
    assert.ok(parts.every((x,i)=>x.size[0]===x.sectors.reduce((a,b)=>a+b,0) && (!i||parts[i-1].size[0]>=x.size[0])));
  }
  assert.equal(cities[0],'明石市');
  assert.deepEqual(new Set(cities),new Set(towns.slice(0,7).map(row=>row.name)));
  const panel=hyogoMarket(stats);
  const withCompany=hyogoMarket({...stats,examples:{checked:'2026-12-31',
    list:[{place:'姫路市',name:'見本<会社>',industry:'機械',business:'検査',idea:'日報の突合',video:'HY04',size:58,asof:'2025年',ref:'https://example.org/reference'}]}});
  assert.ok(withCompany.body.includes('見本&lt;会社&gt;') && withCompany.body.includes('https://example.org/reference'));
  assert.doesNotMatch(panel.body,/見本|会社の例（/);
  assert.match(withCompany.body, /youtube#HY04[^]*機械[^]*検査[^]*日報の突合/);
  assert.match(panel.body, /重点7市の規模と業種[^]*明石市[^]*神戸市/);
  const m=structuredClone(snapshotV2);
  m.scopes.queries.hyogo=stats;
  const html=adminDashboard(m,new URLSearchParams('view=search'));
  for(const row of [...towns,...wards]) assert.ok(html.includes(row.name));
  for(const part of ['href="#hyogo-market"','id="hyogo-market"','神戸市9区','全41市町','常用雇用者','50〜99人','会社全体','製造業','e-stat.go.jp','2024-06-01','1,705','3,061','2,190','71.5％'])assert.ok(html.includes(part),part);
  assert.doesNotMatch(panel.body,/undefined|NaN|<script/);
});

test('県名と市名の当日の取得状況を分け、前日・追加枠を除外する', () => {
  const daily=['明石 AI 相談','明石 生成AI 研修','明石 AI 導入','伊丹 AI 相談','兵庫 AI 相談'];
  const day='2026-12-31';
  const sample={day,position:1,depth:8,results:[]};
  const rows=[
    {...sample,term:daily[0],city:'明石'}, {...sample,term:daily[0],city:'東京'},
    {...sample,term:daily[1],city:'明石'}, {...sample,term:daily[1],city:'東京',day:'2026-12-30'},
    {...sample,term:daily[4],city:'東京'}, {...sample,term:'明石 AI 追加',city:'東京'}
  ];
  const issues=[
    {term:daily[4],city:'明石',day,reason:'空応答'},
    {term:daily[4],city:'明石',day,reason:'空応答'},
    {term:daily[0],city:'東京',day,reason:'取得済み'},
    {term:daily[3],city:'明石',day:'2026-12-30',reason:'前日'}
  ];
  const report={day,daily,cities:['明石','東京'],related:['明石 AI 追加'],rows,issues};
  const text=rankProgress({organic_check:report}).body.replace(/<[^>]+>/g,' ').replace(/\s+/g,' ');
  assert.match(text,/「兵庫」は県名を入れた検索語/);
  // 伊丹は両地点とも未送信。判定済みで保留のない明石とは分ける。
  assert.match(text,/県名・市名ごとの確認状況[^]*明石市 3 1 1 1 0 3[^]*兵庫県 1 0 1 0 1 0[^]*伊丹市 1 0 0 1 未確認 2/);
});

test('保留の診断を同じ条件の分母で確認し、未取得や過去分を誤読しない',()=>{
  const health={
    days:[{day:'2027-01-01',decided:2,sent:3,held:1,goal:4,notices:1,elapsed_ms:350,adjacent:0,order:'2語ずつ・通知集中時に待機'}],
    next:'取得元の通知を確認 <script>',stop:'残枠',
    comparison:{day:'2026-12-31',count:2,before:1,after:2,recovered:1,new:0,both:0}
  };
  function html(data){return rankProgress({organic_check:{rows:[], day:'2027-01-01',health:data}}).body}
  for(const item of ['保留の原因と改善状況','2026-12-31','共通の2条件','解消 1件','新たな保留 0件','取得元の通知を確認 &lt;script&gt;','残枠','350ミリ秒','通知集中時に待機'])assert.ok(html(health).includes(item),item);
  assert.doesNotMatch(html(health),/<script>|undefined|NaN/);
  const baseline={...health.comparison,day:'2026-12-29'};
  assert.match(html({...health,baseline}), /観測方法の変更前（2026-12-29）/);
  assert.doesNotMatch(html({...health,baseline:health.comparison}), /変更前（2026-12-31）/);
  assert.doesNotMatch(html(health),/条件不明/);
  assert.match(html({...health,days:[{...health.days[0],held:0,unknown:2}]}),/0件（ほかに条件不明 2件）/);
  const lost=html({...health,days:[{day:'2026-12-30',goal:4,used:3,checked:2,unknown:1,order:'記録なし'}]});
  assert.match(lost,/条件不明（送信3回・判定2件）/);
  assert.match(lost,/条件不明 1件/);
  assert.doesNotMatch(lost,/undefined|NaN/);
  const older=html({days:[{...health.days[0],elapsed_ms:null,adjacent:null,order:'記録なし'}]});
  assert.match(older,/比較できる/);
  assert.doesNotMatch(older,/0ミリ秒|undefined|NaN/);
  assert.doesNotMatch(html({days:[]}),/保留の原因と改善状況/);
});

test('未接続の説明と、追加の対象語がない日の空の操作を区別する', () => {
  const input = {daily:['兵庫 AI 相談'],related:[],cities:['明石','東京'],rows:[],message:'調査待ち'};
  const report = rankProgress({organic_check:input});
  assert.doesNotMatch(report.body,/追加枠の検索語（0語）/);
  assert.match(report.body,/毎朝優先/);
});

test('読めない順位履歴を除き、深度のない旧順位と確認できた掲載なしは残す', () => {
  const row={term:'兵庫 AI',day:'2027-01-02',results:[],depth:8};
  const samples=[null,{day:'2026-02-30',position:4},row,{day:'2026-12-29',position:7},{day:'2026-12-31',position:null,depth:5}];
  const html=rankProgress({organic_check:{rows:[{...row,samples}]}}).body;
  assert.match(html,/順位は未確定[^]*5件に掲載なし[^]*7位/);
  assert.doesNotMatch(html,/8件に掲載なし|2026-02-30/);
});

test('取得中は応答待ちを送信数から保留に足さない', () => {
  const report={status:'running',used:1,checked:0,quota:5,rows:[],day:'2027-01-01',daily:['明石 AI'],related:[],cities:['明石','東京'],
    health:{days:[{day:'2027-01-01',decided:0,held:0,sent:0,goal:2,notices:0,adjacent:0,order:'2語ずつ'}]}};
  assert.match(rankProgress({organic_check:report}).body,/判定保留 未確認/);
  const held = data => rankProgress({organic_check:{...report,unconfirmed:0,...data}}).body;
  for (const data of [{status:'blocked',used:0},{}]) {
    const text=held(data).replace(/<[^>]+>/g,' ').replace(/\s+/g,' ');
    assert.match(text,/判定保留 未確認[^]*0 \/ 2 未確認[^]*明石市 1 0 0 1 未確認 2/);
  }
  assert.match(held({checked:1}),/判定保留 0件/);
  assert.match(rankProgress({organic_check:{...report,used:2,rechecks:1,unconfirmed:1}}).body,/判定保留 1件/);
});
