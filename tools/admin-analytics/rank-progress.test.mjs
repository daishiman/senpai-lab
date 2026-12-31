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
  for (const expected of ['共有無料枠の残り（見込み）247 / 250回','2027-02-01','2位','/services/','取得した1件に掲載なし','自然検索の結果なし','&lt;img src=x&gt;', 'example.com/info/']) {
    assert.ok(body.includes(expected), expected);
  }
  assert.doesNotMatch(body, /<img src=x>/);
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
    rows:[], checked:16,quota:164,cap:5000,left:4984,message:'Bright Data'};
  const body = rankProgress({organic_check:report}).body;
  assert.match(body,/Bright Data[^]*16 \/ 164回[^]*4,984 \/ 5,000回[^]*毎朝優先[^]*追加枠/);
  assert.doesNotMatch(body, /次回更新日|undefined|原則隔日/);
});

test('表示できた条件、未判定、未送信を分け、ページごとに両地点の根拠と確認点を示す', () => {
  const base = {term:'明石 AI 業務改善',path:'/services/workflows/',count:2,sites:['<outside>'],
    evidence:'明石 取得7件に掲載なし、東京 7位',check:'確認する点の例'};
  const report = {rows:[], used:24,checked:21,quota:164,reviews:[base,{...base,path:'/',repeat:true,sites:[]}]};
  const html = rankProgress({organic_check:report}).body;
  for (const expected of ['送信済み 24回','判定保留 3回','未送信 140回','次に見直すページ','業務改善',
      base.path,base.evidence,base.check,'&lt;outside&gt;','トップページ','共通なし','観測中','2日連続']) {
    assert.ok(html.includes(expected),expected);
  }
  assert.doesNotMatch(html, /<outside>|undefined/);
});
