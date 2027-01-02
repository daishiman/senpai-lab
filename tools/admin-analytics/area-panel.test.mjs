import { rankProgress } from './rank-progress.mjs';
import test from 'node:test';
import assert from 'node:assert/strict';
import { searchObservations } from './rank-observations.mjs';
import { areaPanel } from './area-panel.mjs';
import { regionalReview } from './regional-discovery.mjs';
import { places } from './hyogo-areas.mjs';
import { previewSnapshot } from './preview-snapshot.mjs';
import { snapshotV2 } from './fixture.mjs';
import { adminDashboard, document as renderPage } from './dashboard.mjs';

const day='2026-12-31';
const themes=['AI 業務改善','AI 業務自動化','競合AI','生成AI 研修 企業','AI 相談','AI 自動化','AI 業務効率化','AI 事務 自動化','AI 業務効率化 支援','AI 導入支援'];
const daily=places.flatMap(region=>themes.map(topic=>region+' '+topic));
const cities=['明石','東京'];
const report={day,daily,cities,issues:[],rows:[]};
const prompts=places.flatMap(region=>themes.map((topic,i)=>({
  id:region+'-'+i,region,topic,path:'/',question:'どう進める？',results:{'grok-web':{state:'cited',date:'2026-12-24',slot:7}}
})));
const check=(n,outcome,checked_on=day,provider='gemini-web')=>({prompt_id:'兵庫-'+n,outcome,provider,checked_on});
const params=new URLSearchParams({area:'兵庫'});
const ai = (checks, rows=prompts) => regionalReview({prompts: rows, focus_topics: themes}, checks);
const words=s=>s.replace(/<[^>]+>/g,' ').replace(/\s+/g,' ');

test('検索とAI引用の同じ8地域・80テーマを表示し、閲覧地域を引き継ぐ',()=>{
  assert.equal(areaPanel(undefined,params),'');
  assert.equal(areaPanel(report,params,ai([] ,[])),'');
  assert.equal(searchObservations(report).groups.length,8);
  for (const area of places) {
    const input=new URLSearchParams({area});
    const search=areaPanel(report,input);
    const answers=areaPanel(report,input,ai([]));
    for (const page of [search,answers]){
      assert.equal(page.match(/<tr><th scope="row">/g).length,10);
      assert.equal(page.match(/aria-current="true"/g).length,1);
      assert.match(page,/class="area-topics"><summary>/);
      assert.ok(page.includes('area='+encodeURIComponent(area)+'#area-focus" aria-current="true"'));
      assert.ok(themes.every(word=>page.includes('>'+word+'<')));
    }
    assert.ok(search.includes('?view=aio&amp;area='+encodeURIComponent(area)));
    assert.ok(answers.includes('?view=search&amp;area='+encodeURIComponent(area)));
    assert.ok(answers.includes('ask='+encodeURIComponent(area+'-0')+'#ai-check'));
    assert.match(answers,/手動の判定はまだ|未判定です/);
  }
});

test('応答保留、過去の順位、実際の取得深度、未確認を混同しない',()=>{
  const term=daily[0];
  const row={term,day,city:'明石',position:2};
  const issues=[{term,day,city:'東京'},{term,day,city:'明石'},{term:daily[5],day:'2026-12-11',city:'明石'}];
  const live={...report,rows:[row,{...row,city:'東京',day:'2026-12-30',position:1},
    {...row,term:daily[1],position:null,depth:7},{...row,term:daily[2],position:null,depth:0}],issues};
  const html=areaPanel(live,new URLSearchParams());
  assert.match(html,/明石市<\/strong><span>掲載 1語 <small>一部未判定/);
  assert.match(words(html),/AI 業務改善 2位 判定保留/);
  assert.match(words(html),/7件に掲載なし/);
  assert.match(words(html),/自然検索の結果なし/);
  assert.doesNotMatch(html,/1位|\bundefined\b/);
  // 取得0件も、送信済みで順位を決められない地点に含める。
  assert.match(html,/検索地点別　判定保留 2件[^]*未確認 16件/);
  assert.match(html,/class="area-topics"><summary>/);
  assert.match(html,/明石市<\/strong><span>[^<]*<small>一部未判定<\/small><\/span><small>保留 2件<\/small>/);
  assert.match(html,/地域別のGoogle検索順位/);
});

test('両地点と再取得で重複した掲載を1語と数え、未確認・保留と掲載0語を区別する',()=>{
  const terms = daily.slice(0, 10);
  const rows = terms.flatMap(term => cities.map(city => ({term, day, city, position:null, depth:9})));
  const render = (rows, issues=[]) => areaPanel({...report, rows, issues}, new URLSearchParams());
  const label = html => html.match(/明石市<\/strong><span>(.*?)<\/span>/)[1];
  assert.equal(label(render([])), '未確認');
  assert.equal(label(render([], [{day,term:terms[0],city:'明石'}])), '判定保留');
  assert.equal(label(render(rows)), '掲載 0語');
  assert.equal(label(render(rows.slice(0,14))), '判定中');
  assert.equal(label(render(rows.slice(0,-1), [{day,term:terms[9],city:cities[1]}])), '判定中');
  rows[0].position=3;
  rows[1].position=2;
  const html=render([...rows.slice(0,14), rows[0]]);
  assert.equal(label(html), '掲載 1語 <small>一部未判定</small>');
  assert.doesNotMatch(html,/14 \/ 20|判定済み|掲載あり/);
  // 画像と同じ14件判定、6件保留、片方の地点だけで掲載。
  const issues=rows.slice(14).map(({day,term,city})=>({day,term,city}));
  const partial=render(rows.slice(1,14).concat({...rows[0],position:null}),issues);
  assert.equal(label(partial), '掲載 1語 <small>一部未判定</small>');
  assert.match(partial,/検索地点別　判定保留 6件/);
  assert.doesNotMatch(partial,/未確認 0件/);
  const duplicate = {...report, daily:[...terms,terms[0]], rows};
  assert.equal(label(areaPanel(duplicate, params)), '掲載 1語');
  rows[3].position=6;
  assert.equal(label(render(rows)), '掲載 2語');
  assert.equal(label(render(rows.map(row=>({...row, position:1})))), '掲載 10語');
});

test('引用を未記録・判定保留・確認後の0問に分ける',()=>{
  const label = checks => areaPanel(report,params,ai(checks)).match(/兵庫県<\/strong><span>(.*?)<\/span>/)[1];
  assert.equal(label([]),'未記録');
  assert.equal(label([check(0,'unclear')]),'判定保留');
  assert.equal(label([check(0,'linked')]),'判定中');
  assert.equal(label([check(0,'named'),check(1,'unclear')]),'判定中');
  assert.equal(label(themes.map((_,i)=>check(i,'linked'))),'引用 0問');
  assert.equal(label(null),'読込不可');
});

test('手動の最新回答だけで引用を判定し、読込失敗と未記録と判定保留を分ける',()=>{
  const manual=[check(0,'cited'),check(0,'absent','2026-12-28'),check(0,'cited',day,'claude-web'),
    check(1,'linked'),check(2,'named'),check(3,'absent'),check(4,'unclear'),check(4,'<img>'),check(4,'cited',day,'unknown')];
  const html=areaPanel(report,params,ai(manual));
  assert.match(html,/兵庫県<\/strong><span>引用 1問 <small>一部未判定/);
  assert.match(html,/判定保留 1問/);
  assert.match(html,/Gemini、Claudeで引用/);
  assert.match(html,/公式リンクのみ[^]*社名のみ[^]*掲載なし[^]*判定保留[^]*未記録/);
  assert.doesNotMatch(html,/Grok|<img>/);
  const offline=areaPanel(report,params,ai(null));
  assert.match(offline,/手動記録を読み込めません/);
  assert.doesNotMatch(offline,/記録する|引用なし|0 \/ 10/);
  const picked=areaPanel(report,new URLSearchParams({ask:'兵庫-0',area:'明石'}),ai(manual));
  assert.match(picked,/兵庫県の検索順位/);
});

test('不正な地域名を反射せず、欠けたテーマと集計時の文字を安全に表示する',()=>{
  const html=areaPanel({...report,daily:['明石 AI <script>']},new URLSearchParams({area:'<img>'}),ai([]));
  assert.doesNotMatch(html,/<img>|<script>/);
  assert.match(html,/質問未登録/);
  assert.match(html,/この地域の質問は未登録です/);
  assert.doesNotMatch(html,/回答を記録してください/);
  assert.match(html,/AI &lt;script&gt;/);
  assert.equal(areaPanel({...report,cities:[]},params),'');
});

test('両画面の初期要約から中身に進め、他の画面には出さない',()=>{
  const sample=structuredClone(snapshotV2);
  sample.scopes.queries.organic_check={...report,backend:'brightdata',status:'partial',related:[],message:'応答の一部を保留'};
  sample.regional_ai={prompts,archive_end:'2026-12-26',other:[]};
  for(const view of ['search','aio','overview']){
    const body=adminDashboard(sample,new URLSearchParams({view,area:'兵庫'}),null,'',null,null,false,null,null,{aiChecks:[]});
    if(view==='overview') {
      assert.ok(!body.includes('id="area-focus"'));
      assert.ok(body.includes('href="/admin/analytics/?view=search#area-focus"'));
    }
    else {
      assert.match(body,/id="area-focus"[^]*兵庫県[^]*重点10テーマ[^]*class="page-group"/);
      assert.match(renderPage('画面',body,true),/\.area-topics table/);
    }
  }
});
test('要約と順位表は同日の取得成功を優先し、前日の保留で現在の結果を隠さない', () => {
  const term = daily[0], city = cities[0];
  const today = { day, term, city, position: 2, results: [] };
  const previous = { ...today, day:'2026-12-30', position:1 };
  const issue = { day, term, city, reason:'取得元のエラー' };
  for (const [rows, issues] of [
    [[today,previous], [issue]], [[previous,today], [{...issue,day:previous.day}]],
  ]) {
    const data = { ...report, rows, issues, related:[] };
    const html = rankProgress({organic_check:data}).body;
    assert.match(words(areaPanel(data, new URLSearchParams())), /2位/);
    assert.match(words(html), /明石 AI 業務改善 毎朝優先 2位（2026-12-31） 未取得/);
    assert.doesNotMatch(html, /追加枠の検索語（0語）/);
  }
});

test('AIの要約と詳細は読込不能、記録なし、判定保留を別の状態で伝える', () => {
  const data = structuredClone(snapshotV2);
  data.regional_ai = { prompts:prompts.map(item => ({...item, results:{}})), archive_end:day };
  data.scopes.queries.organic_check = { ...report, related:[], message:'' };
  const show = checks => words(adminDashboard(data, new URLSearchParams('view=aio&area=兵庫'),
    null, '', null, null, false, null, null, { aiChecks:checks }));
  assert.match(show(null), /兵庫 10 読込不可 読込不可/);
  const empty = show([]);
  assert.match(empty, /兵庫 10 0 未確認/);
  assert.doesNotMatch(empty, /参考・引用あり|手動で調べたAIごとの引用/);
  const counts = show([check(0,'cited'), check(0,'linked',day,'claude-web'), check(1,'unclear')]);
  assert.match(counts, /兵庫 10 2 1 \/ 2/);
  assert.match(counts, /兵庫県 引用 1問 一部未判定[^]*判定保留 1問/);
  data.regional_ai.prompts[0].results = { 'chatgpt-web': { state:'unclear', slot:7, date:day } };
  assert.match(show([]), /参考・引用あり[^]*明石 10 0 未確認 引用未判定/);
  const uncertain = show([check(0,'unclear')]);
  assert.match(uncertain, /兵庫 10 1 引用未判定/);
  assert.match(uncertain, /判定保留 1問/);
  assert.doesNotMatch(uncertain, /引用なし 1テーマ/);
});

test('検索の欠測や別テーマの調査で、登録済みの質問と最新の引用を隠さない', () => {
  const extra = {...prompts[0], id:'兵庫-11', region:'兵庫', topic:'その他の質問'};
  const records = ai([check(0,'cited'), check(11,'cited')], [...prompts.filter(row => row.region === '兵庫'), extra]);
  for (const data of [undefined, {...report, rows:null}, {...report, daily:[daily[0]]}]) {
    const html = areaPanel(data, params, records);
    assert.match(html, /兵庫県<\/strong><span>引用 1問/);
    assert.match(html, /重点10テーマ/);
    assert.match(html, /Geminiで引用/);
    assert.doesNotMatch(html, /兵庫県の検索順位を見る|その他の質問/);
  }
  const changed = areaPanel({...report, daily:['兵庫 新テーマ']}, params, records);
  assert.match(changed, /新テーマ[^]*質問未登録/);
  assert.doesNotMatch(changed, /Geminiで引用/);
  assert.match(areaPanel(undefined, params, regionalReview({prompts:[extra]}, [])), /登録1テーマ/);
});

test('優先語が重複していても要約・地域内訳と順位表の件数が一致する', () => {
  const data = {...report, daily:[daily[0],daily[0]], related:[]};
  const html = words(rankProgress({organic_check:data}).body);
  assert.match(html, /優先1語/);
  assert.equal(html.split(daily[0]).length - 1, 1);
});

test('Googleの概要は明石のAI引用だけに出し、手動記録や自動確認と分ける',()=>{
  const input=new URLSearchParams({area:'明石'});
  const manual={...check(0,'cited'),prompt_id:'明石-0'};
  const auto={day,results:[{...manual,provider:'codex-cli'}]};
  const review=regionalReview({prompts,auto},[manual]);
  const data={...report,ai_overview:{[daily[0]]:'cited',[daily[1]]:'shown',[daily[2]]:'absent','明石 <例>':'unknown'}};
  const html=areaPanel(data,input,review);
  assert.match(html,/<details class="area-topics"><summary>GoogleのAIによる概要: 確認 3語・表示 2・自社の引用 1（2026-12-31）<\/summary>/);
  assert.match(html,/概要に自社のリンクあり[^]*概要に自社のリンクなし[^]*概要の表示なし[^]*明石 &lt;例&gt;　判定できず/);
  assert.match(words(html),/明石市 引用 1問 一部未判定 自動確認は1問中1問で引用/);
  assert.doesNotMatch(areaPanel(data,params,review),/GoogleのAIによる概要/);
  assert.doesNotMatch(areaPanel(data,input),/GoogleのAIによる概要/);
  assert.match(areaPanel(report,input,review),/GoogleのAIによる概要: 次の取得で確認します/);
  const held=areaPanel({...report,ai_overview:{[daily[0]]:'unknown',[daily[1]]:'不明な値'}},input,ai([]));
  assert.match(held,/GoogleのAIによる概要: 判定できず/);
  assert.doesNotMatch(held,/確認 0語|表示 0|自社の引用 0|不明な値/);
});

test('自動確認は参考値と分かる言葉で出し、手動の引用数には足さない',()=>{
  const auto=rows=>({day,results:rows.map(row=>({prompt_id:'兵庫-0',provider:'codex-cli',checked_on:day,found:null,...row}))});
  const view=(rows,checks)=>words(areaPanel(report,params,regionalReview({prompts,focus_topics:themes,auto:auto(rows)},checks)));
  const only=view([{outcome:'cited'},{outcome:'absent',provider:'claude-cli'},{prompt_id:'兵庫-1',outcome:'absent'}],[]);
  assert.match(only,/兵庫県 自動確認は2問中1問で引用/);
  assert.match(only,/自動確認：Codex（ウェブ検索）で引用/);
  assert.match(only,/自動確認：掲載なし/);
  assert.match(only,new RegExp(`自動確認 2問（${day}まで）`));
  assert.doesNotMatch(only,/未判定です|undefined/);
  const mixed=view([{outcome:'cited',checked_on:'2026-12-10'},{outcome:'absent',provider:'claude-cli'}],[]);
  assert.match(mixed,/自動確認：Codex（ウェブ検索）で引用（2026-12-10）/);
  assert.doesNotMatch(mixed,/自動確認 1問（2026-12-31まで）/);
  const both=view([{outcome:'absent'}],[check(0,'cited')]);
  assert.match(both,/引用 1問 一部未判定 自動確認は1問中0問で引用/);
  assert.match(both,/Geminiで引用/);
  assert.match(view([{outcome:'cited'}],null),/兵庫県 自動確認は1問中1問で引用/);
  const broken=view([{outcome:'invalid'},{outcome:'cited',provider:'other'}],[]);
  assert.match(broken,/兵庫県 未記録/);
  assert.doesNotMatch(broken,/自動確認[はあ：]/);
});

test('少数取得の未確定を掲載0語や未送信にせず、実際の順位は数える',()=>{
  const data={...report,daily:[daily[0]],related:[],rows:cities.map(city=>({term:daily[0],city,day,position:null,depth:2,results:[]}))};
  assert.match(words(areaPanel(data,params)),/明石市 判定保留[^]*取得2件のため順位は未確定/);
  assert.match(words(rankProgress({organic_check:data}).body),/明石市 1 0 0 1 2 0/);
  data.rows[0].position=2;
  assert.match(words(areaPanel(data,params)),/明石市 掲載 1語 一部未判定/);
  assert.match(words(rankProgress({organic_check:data}).body),/明石市 1 0 1 0 1 0/);
});

test('見本も1日20問を2媒体で確認し、当日回答だけで取得数を数える',()=>{
  const {auto}=previewSnapshot().regional_ai;
  assert.equal(auto.target,40);
  assert.equal(auto.done,auto.results.filter(row=>row.checked_on===auto.day).length);
  assert.equal(auto.done+auto.issues.reduce((sum,row)=>sum+row.count,0),auto.target);
  assert.ok(auto.results.every(row=>row.provider!=='claude-cli'||row.found===null));
});
