import test from 'node:test';
import assert from 'node:assert/strict';
import { rankProgress } from './rank-progress.mjs';
import { adminDashboard } from './dashboard.mjs';
import { snapshotV2 } from './fixture.mjs';

test('接続前には、全重点語を実行済みと数えない', () => {
  assert.equal(rankProgress(), null);
  const model = structuredClone(snapshotV2);
  model.scopes.queries.watch = [{ term:'明石 AI' }];
  model.scopes.queries.organic_check = { status:'unset', message:'接続待ち', rows:[] };
  const html = adminDashboard(model,new URLSearchParams('view=search'));
  assert.match(html, /href="#organic-check"/);
  assert.match(html, /id="organic-check"[^]*接続待ち[^]*未調査は1語/);
  assert.doesNotMatch(html,/本日の取得/);
});

test('自社と上位サイトをAPI条件・費用枠つきで分け、外部の文字列をエスケープする', () => {
  const watch = [{term:'明石 AI'}, {term:'兵庫 AI'}, {term:'神戸 AI'}];
  const results = [{host:'example.com',page:'/info/',title:'<img src=x>'}];
  const base = {day:'2027-01-01',results,depth:1,position:null};
  const rows = [{...base,term:watch[0].term,depth:2,position:2,page:'/services/'},
    {...base,term:watch[1].term}, {...base,term:watch[2].term,results:[],depth:0}];
  const body = rankProgress({watch,organic_check:{rows,day:base.day,checked:3,quota:9,cap:250,left:247,renewal:'2027-02-01'}}).body;
  for (const expected of ['無料枠の残り（見込み）247 / 250回','2027-02-01','2位','/services/','取得した1件に掲載なし','自然検索の結果なし','&lt;img src=x&gt;', 'example.com/info/']) {
    assert.ok(body.includes(expected), expected);
  }
  assert.doesNotMatch(body, /<img src=x>/);
});
