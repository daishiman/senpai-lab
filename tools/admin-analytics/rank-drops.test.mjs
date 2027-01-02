import test from 'node:test';
import assert from 'node:assert/strict';
import { rankProgress } from './rank-progress.mjs';
import { adminDashboard } from './dashboard.mjs';
import { snapshotV2 } from './fixture.mjs';

const last = { day:'2027-02-01', position:3, depth:8 };
const previous = { day:'2027-02-03', position:null, depth:7 };
const latest = { day:'2027-02-06', position:null, depth:5 };
const lost = { term:'星の<砂時計>', city:'北町', device:'mobile', kind:'lost', last_listed:last,
  previous, latest, investigate:true, path:'/clock/', check:'公開を確認する。' };
const down = { ...lost, term:'月の歯車', kind:'down', median:2.5, previous:{...previous,position:6},
  latest:{...latest,position:6,depth:8}, path:'/gear/' };
const once = { ...down, term:'風のねじ', kind:'watch', investigate:false };
const back = { ...lost, term:'雪の振り子', kind:'returned', latest:down.latest, investigate:false };
const report = (items, checked=4) => ({ rows:[], message:'調査の状況', drops:{ items, checked, total:6,
  checked_by_kind:{lost:checked,down:checked,watch:checked,returned:checked,new:checked} } });
const body = data => rankProgress({organic_check:data}).body;

test('変化の語数を最初に出し、地点・端末と前の掲載日は閉じた一覧に残す', () => {
  const html = body(report([lost,{...lost,city:'南町',device:'PC'},down,once,back,
    {...back,kind:'new',city:'西町',last_listed:null}]));
  assert.match(html, /^<p class="conclusion">載らなくなった 1語・下がった 1語・戻った 1語（比較できた語 4／全 6）　様子を見る 1語<\/p><details class="more"><summary>/);
  assert.match(html, /星の&lt;砂時計&gt;[^]*北町・スマホ[^]*載らなくなった・調べる[^]*2027-02-01 3位[^]*2027-02-03 7件に掲載なし[^]*2027-02-06 5件に掲載なし[^]*\/clock\/[^]*公開を確認する/);
  assert.match(html, /南町・PC[^]*下がった・調べる（中央値 2.5位）[^]*1回下がった・様子を見る[^]*新しく載った[^]*記録なし[^]*<\/details>[^]*調査の状況/);
  assert.doesNotMatch(html, /<砂時計>|undefined|NaN/);
});

test('変化のない日と比較できない日にも確認できた数を添える', () => {
  assert.match(body(report([])), /調べる基準に当たる変化はまだ見つかっていません（比較できた語 4／全 6）/);
  const unknown = body(report([],0));
  assert.match(unknown, /順位の変化は未確認です（比較できた語 0／全 6）/);
  assert.doesNotMatch(unknown, /下がった語はありません|載らなくなった 0語/);
  assert.match(body(report([{...lost,investigate:false}])), /様子を見る 1語[^]*載らなくなった・様子を見る/);
});

test('判定できた語がない変化は0語にせず、まだ判定できないと示す', () => {
  const data = report([{...back,kind:'new',last_listed:null}],2);
  assert.match(body(data), /載らなくなった 0語・下がった 0語・戻った 1語（/);
  data.drops.checked_by_kind.down = 1;
  assert.match(body(data), /下がった 0語（1語を判定）・戻った 1語　2日以上確認した語 2／全 6/);
  data.drops.checked_by_kind = {lost:0,down:0,watch:2,returned:0,new:1};
  assert.match(body(data), /">戻った 1語（[^]*載らなくなった語・下がった語はまだ判定できません/);
  data.drops.items = [];
  assert.match(body(data), /まだ見つかっていません[^]*載らなくなった語・下がった語はまだ判定できません/);
  // 種類ごとの数がない旧集計も、0語とは読まない。
  delete data.drops.checked_by_kind;
  assert.doesNotMatch(body(data), /0語/);
});

test('次の施策には調べる語だけを1枚にまとめ、同じページの順位点検があればそこに添える', () => {
  const data = structuredClone(snapshotV2);
  const rec = {...data.insights.recommendations[0], path:lost.path, title:'架空のページを点検する'};
  const render = () => adminDashboard(data,new URLSearchParams('view=actions'));
  data.insights.recommendations = [];
  data.scopes.queries.organic_check = report([once,back,{...lost,investigate:false}]);
  assert.doesNotMatch(render(), /順位の変化を調べる/);
  data.scopes.queries.organic_check = report([lost,{...lost,city:'南町'},down,once,back]);
  const checkLinks = () => {
    const target = render().match(/id="([^"]+)"[^>]*>順位の変化を調べる/)[1];
    for (const view of ['overview','search']) {
      const page = adminDashboard(data,new URLSearchParams({view}));
      assert.ok(page.includes('href="/admin/analytics/?view=actions#'+target+'"'));
      assert.doesNotMatch(page,/優先すべき施策はありません|対応が必要と判断できる項目はありません/);
    }
  };
  checkLinks();
  const html = render();
  assert.equal(html.match(/<article class="action"/g).length, 1);
  assert.match(html, /順位の変化を調べる（2語）[^]*公開の不具合[^]*内容の不足[^]*ページの重なり[^]*星の&lt;砂時計&gt;[^]*月の歯車/);
  assert.doesNotMatch(html, /風のねじ|雪の振り子|優先すべき施策はありません/);
  data.insights.recommendations = [rec];
  assert.equal(render().match(/<article class="action"/g).length, 2);
  rec.waiting = {};
  rec.rank_review = true;
  checkLinks();
  const merged = render();
  assert.equal(merged.match(/<article class="action"/g).length, 1);
  assert.match(merged, /架空のページを点検する[^]*順位の変化を調べる（2語）[^]*月の歯車/);
});
