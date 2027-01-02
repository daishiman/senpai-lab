import test from 'node:test';
import assert from 'node:assert/strict';
import { actionEvidence } from './action-evidence.mjs';
import { adminDashboard } from './dashboard.mjs';
import { snapshot } from './fixture.mjs';
import { createContactFixtureDb } from './contact-fixture.mjs';
import { getContactContext } from './contact-store.mjs';

const cases = { connected:true, ready:true, windows:{current:{start:'2026-12-01',end:'2026-12-27'}},
  current:{registered:0,valid:0,pending:0} };
const contacts = {connected:true,received:0,receivedEnd:'2026-12-27',totalPeople:0,byStatus:{}};
const scope = current => ({end:'2026-12-27',missing:[],current});
const data = () => ({
  ...snapshot, configured:['GA4','Search Console'],
  scopes:{
    ga4:scope({sessions:30,click_destination_days:5,click_destinations:[{source:'/',destination:'/contact/',clicks:1}],
      form_referral_days:5, form_clicks:0}),
    overall:{end:'2026-12-25',missing:Array(7).fill('-'),comparison_start:'2026-12-26'},
    generativeAi:scope({'/':[0,0]}),
  },
  insights:{ audience:{periods:{'7':{ga_end:'2026-12-27',ga:{
    channels:{days:{ok:4},row_count:1,rows:[{keys:['Organic Search'],sessions:20}]},
    landings:{days:{ok:5},row_count:1,rows:[{keys:['/'],sessions:17}]},
  }}}},aio:{visibility:{index:{status:'ok',indexed_count:34,total:34}}} },
});

test('施策で訪問、クリック、受信、顧客台帳、SEO、AIの引用を分けて判断できる', () => {
  const panel = actionEvidence(data(), contacts, cases);
  for (const expected of ['20訪問','17件','1クリック','0クリック','受信 0件','0人','34/34','2026-12-26','2026-12-25','スマホ','未取得']) {
    assert.ok(panel.includes(expected),expected);
  }
  const page = view => adminDashboard(data(),new URLSearchParams({view}),contacts,'',cases);
  assert.ok(page('actions').includes('action-evidence'));
  assert.ok(!adminDashboard(snapshot,new URLSearchParams({view:'audience'})).includes('action-evidence'));
});

test('未接続の指標と期間違いは0件にせず、未計測なら計測確認を優先する', () => {
  const empty = actionEvidence({configured:[],scopes:{}},null,null);
  assert.doesNotMatch(empty, /0件|0人|0クリック|0訪問/);
  const s = data();
  s.insights.audience.periods[7].ga_end = '2026-12-25';
  s.scopes.ga4.current.form_referral_days = 0;
  s.scopes.ga4.current.click_destinations = null;
  const panel = actionEvidence(s,{connected:true,error:true},null);
  assert.doesNotMatch(panel, /20訪問|0クリック|受信 0件/);
  assert.match(panel,/計測設定/);
  assert.match(panel,/受信 未確認/);
});

test('相談とフォームへのクリックを同じ7日間の受信と並べ、別の期間の受信は使わない', () => {
  const s = data();
  s.scopes.ga4.current.events = {'/ / contact_guide_click': 3, '/services/ / contact_guide_click': 2, '/ / other': 8};
  const panel = actionEvidence(s, {...contacts, received: 4}, cases);
  assert.match(panel,/2026-12-21〜2026-12-27（日本時間）[\s\S]*相談ページへ 5クリック（計測7日） → Googleフォームへ 0クリック（計測5日） → 受信 4件/);
  assert.doesNotMatch(panel,/昨日までの7日間に受信|成約率/);
  for (const inbox of [null, {...contacts, receivedEnd:'2026-12-26'}, {...contacts, received:null}]) {
    assert.match(actionEvidence(s,inbox,cases), /受信 未確認/);
  }
  s.scopes.ga4.missing = Array(7).fill('-');
  assert.doesNotMatch(actionEvidence(s,contacts,cases), /\dクリック/);
});

test('日本時間の両端を含め、経路を問わずテスト案件以外の連絡を数える', async t => {
  const {env, sqliteDb} = createContactFixtureDb();
  t.after(() => sqliteDb.close());
  const read = end => getContactContext(env, new URLSearchParams(), 'actions', end);
  const end = '2026-12-27';
  assert.equal((await read(end)).received, 0);
  sqliteDb.exec(`
    UPDATE contacts SET received_at='2026-12-20T14:59:59.999Z' WHERE id='c-001';
    UPDATE contacts SET received_at='2026-12-20T15:00:00.000Z' WHERE id='c-002';
    UPDATE contacts SET received_at='2026-12-27T14:59:59.999Z' WHERE id='c-003';
    UPDATE contacts SET received_at='2026-12-27T15:00:00.000Z' WHERE id='c-004';
    UPDATE contacts SET received_at='2026-12-24T00:00:00.000Z' WHERE id IN ('c-005','c-006');
    INSERT INTO consultation_cases (id,channel,service_class,countable,created_at,updated_at)
      VALUES ('check','google_form','other',0,'2026-12-24','2026-12-24');
    INSERT INTO case_links VALUES ('link','check','c-005','2026-12-24');
  `);
  const inbox = await read(end);
  assert.equal(inbox.received, 3);
  assert.equal(inbox.receivedEnd, end);
  assert.equal(inbox.recent, undefined);
  const panel = actionEvidence(data(), inbox, cases);
  assert.match(panel, /受信 3件/);
  assert.doesNotMatch(panel, /example\.invalid|山田|佐藤/);
  assert.equal((await read('2026-02-30')).received, null);
  assert.equal((await read()).received, null);
  sqliteDb.exec('DROP TABLE case_links');
  assert.match(actionEvidence(data(), await read(end), cases), /受信 未確認/);
});

test('フォームクリック、受信、保留、有効相談と引用観測で次の確認を切り替える', () => {
  const s = data();
  s.scopes.ga4.current.form_clicks=2;
  s.scopes.overall=scope({'/':[90,5],'/services/':[10,1]});
  s.insights.aio.bing_webmaster={ai_performance:{status:'observed',citations:2}};
  const panel = actionEvidence(s,contacts,cases);
  assert.match(panel,/受信台帳/);
  assert.match(panel,/クリック率6%/);
  assert.match(panel,/引用されたページ/);
  assert.match(panel,/2件/);
  const received = {connected:true,received:1,totalPeople:1,byStatus:{new:1}};
  const valid = {...cases,current:{registered:1,valid:1,pending:0}};
  const active = actionEvidence(s,received,valid);
  assert.match(active,/判定保留/);
  assert.match(active,/有効相談の/);
  s.scopes.ga4.current.click_destinations=[];
  s.scopes.ga4.current.form_clicks=0;
  assert.match(actionEvidence(s,contacts,cases),/入口ページ/);
});

test('相談ページ内の移動は流入に数えず、内訳の観測日と欠測を分ける', () => {
  const s = data();
  const profile = s.insights.audience.periods[7].ga;
  s.scopes.ga4.current.click_destinations.push({source:'/contact/',destination:'/contact/',clicks:9});
  const panel = actionEvidence(s,contacts,cases);
  assert.ok(panel.includes('1クリック（計測5日）'));
  assert.ok(panel.includes('20訪問（実測4日）'));
  profile.channels = {days:{ok:3},row_count:0,rows:[]};
  profile.landings = {days:{ok:0},row_count:0,rows:[]};
  assert.match(actionEvidence(s,contacts,cases),/自然検索から0訪問（実測3日）.*未取得/);
  profile.channels.row_count=9;
  assert.match(actionEvidence(s,contacts,cases),/自然検索から未取得/);
});


test('日次の比較対象と本人確認、不合格、本番照合を分ける', () => {
  const item = data();
  item.updated_at = '2026-12-29T07:34:00+09:00';
  const run = {date:'2026-12-29',cycle_id:'09',status:'rejected',path:'/a/<invalid>'};
  const site = area => ({area,devtools:{h1:1},strengths:{Codex:'確認', 'Claude Code':'確認'}});
  item.insights.aio.cycle = {improvement:run,top_pages:{date:run.date,regional:true,
    sites:[site('明石市'),site('兵庫県'),{area:'明石市',devtools:{h1:1},strengths:{Codex:'確認'}}]}};
  item.insights.system = {collection:{date:run.date,exit_code:0}};
  item.insights.improvements = [
    {period_end:run.date,cycle_id:'09',status:'rejected',ai:{checks:{search_intent:false}}},
    {period_end:run.date,status:'pending',owner_wait:true},{period_end:'2026-12-28',status:'updated'},
    {period_end:'2026-12-23',status:'updated',publication:{state:'verified'}},
    {period_end:'2026-12-22',status:'updated',publication:{state:'verified'}}];
  const html = actionEvidence(item,contacts,cases);
  assert.match(html,/兵庫県 1件、明石市 1件/);
  assert.match(html,/3日分[\s\S]+判断 4件[\s\S]+本人確認待ち1件[\s\S]+本番反映を確認[\s\S]+1件/);
  assert.match(html,/&lt;invalid&gt;[\s\S]+検索意図/);
  assert.doesNotMatch(html,/<invalid>/);
  item.insights.improvements[2].publication_verified_at = '2026-12-28T10:00:00+09:00';
  assert.match(actionEvidence(item,contacts,cases),/本番反映を確認<\/dt><dd>2件/);
  item.insights.aio.cycle.top_pages.date = '2026-12-28';
  assert.match(actionEvidence(item,contacts,cases),/当日の比較記録待ち/);
  item.updated_at='2026-12-28T22:34:00Z';
  assert.match(actionEvidence(item,contacts,cases),/2026-12-23 〜 2026-12-29/);
  item.updated_at='2026-13-34';
  assert.doesNotMatch(actionEvidence(item,contacts,cases),/daily-progress/);
});
