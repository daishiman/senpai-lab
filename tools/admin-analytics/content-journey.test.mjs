import test from 'node:test';
import assert from 'node:assert/strict';
import { renderContentJourney } from './content-journey.mjs';
import { journeyFixture } from './fixture.mjs';

test('公開ページのつながりと検索意図を表示し、計測の欠測と取得済みのクリックを分ける', () => {
  const graph = structuredClone(journeyFixture);
  graph.nodes.push({path:'/unconnected/', title:'<script>未接続</script>',stage:'入口'}, {path:'javascript:alert(1)',title:'不正',stage:'入口'});
  graph.edges.push({from:'/',to:'javascript:alert(1)',location:'本文'}, {from:'/',to:'/contact/',location:'本文',relation:'重複'});
  graph.searchIntents.clusters.push({intent:'見直し',primaryPath:'/missing/',relatedPaths:['/missing/']});
  const scope = {current:{click_destination_days:7,click_destinations:[
    {source:'/articles/example/',destination:'https://senpai-lab.com/services/#fee',clicks:2},
    {path:'/articles/example/',destination_path:'/services/',count:3},
    {page:'/contact/',target:'https://docs.google.com/forms/d/e/example/viewform',events:1},
    {page_path:'/services/',target:'/contact/',event_count:6},
    {source:'/services/',destination:'https://other.example/',clicks:99},
    {source:'http://[',destination:'/contact/',clicks:2},
    {source:null,destination:'/contact/',clicks:2},
    {source:'/',destination:'/contact/',clicks:'不正'},
  ]}};
  const html = renderContentJourney(graph,scope);
  assert.match(html,/情報のつながりと無料相談/);
  assert.match(html,/4\/5/);
  assert.match(html,/明石 AI 業務効率化/);
  assert.match(html,/直近7日クリック 5件/);
  assert.match(html,/直近7日クリック 1件/);
  assert.match(html,/直近7日クリック 6件/);
  assert.match(html,/記録なし/);
  assert.match(html,/未設定/);
  assert.doesNotMatch(html,/<script>|javascript:alert/);
  assert.match(renderContentJourney(journeyFixture,{}),/直近7日クリック 未確認/);
  assert.match(renderContentJourney({...journeyFixture,searchIntents:null,builtAt:'不明'},null),/最終生成 不明/);
  for (const missing of [null,{version:2},{version:1,nodes:[]}]) assert.match(renderContentJourney(missing,{}),/取得できません/);
});
