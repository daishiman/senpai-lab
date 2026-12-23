import test from 'node:test';
import assert from 'node:assert/strict';
import { createContactFixtureDb } from './contact-fixture.mjs';
import { loadReviews, acknowledgeReview } from './review-store.mjs';
import { renderReviews, reviewBadge } from './review-panel.mjs';

const event = (kind, key, revision) => ({kind,key,revision,title:'確認 <対象>',description:'測定結果',observed_on:'2026-12-22'});
const form = item => new URLSearchParams({kind:item.kind,item_key:item.key,revision:item.revision});
test('根拠のある完了は確認待ちから外し、再発した版と未解決の過去記録を保持する', async () => {
  const fixture = createContactFixtureDb();
  const old = {...event('system','monitor-failure','old'),active:false,
    resolution:{verified_at:'2026-12-23T07:00:00+09:00',evidence:'独自ドメインを再点検し正常'}};
  const gap = {...event('actions','gap-overall','r1'),active:false,
    resolution:{verified_at:'2026-12-23T07:00:00+09:00',evidence:'集計原記録を照合'}};
  const unresolved = {...event('actions','aio-Q305','r1'),active:false};
  const source = [
    {...event('system','monitor-failure','new'),active:true,completed_revisions:[old]},
    gap, unresolved,
  ];
  const env = {...fixture.env,ANALYTICS_HISTORY_DB:{prepare:()=>({all:async()=>({results:source.map(detail=>({payload_json:JSON.stringify({detail})}))})})}};
  try {
    const reviews = await loadReviews(env);
    assert.equal(reviews.counts.system,1);
    assert.equal(reviews.counts.actions,1);
    assert.equal(reviews.completed.actions[0].key,'gap-overall');
    assert.equal(reviews.completed.system[0].revision,'old');
    assert.match(renderReviews(reviews,'actions'),/過去の確認待ち/);
    assert.match(renderReviews(reviews,'actions'),/完了した項目 1件の根拠を見る/);
    assert.match(renderReviews(reviews,'actions'),/集計原記録を照合/);
    assert.doesNotMatch(renderReviews(reviews,'actions'),/value="gap-overall"/);
    // 完了前の画面からの同版の操作は成功扱い。再発した新しい版は消えない。
    assert.equal((await acknowledgeReview(form(old),env)).status,303);
    assert.equal((await loadReviews(env)).counts.system,1);
    assert.equal((await acknowledgeReview(form(gap),env)).status,303);
    assert.equal((await loadReviews(env)).counts.actions,1);
    assert.equal(fixture.sqliteDb.prepare("SELECT COUNT(*) AS n FROM admin_review_ack WHERE kind IN ('actions','system')").get().n,0);
  } finally { fixture.sqliteDb.close(); }
});

test('分析の未確認項目は版ごとに保持し、古い操作は新しい根拠を消さない', async () => {
  const fixture = createContactFixtureDb();
  let source = [event('audience','2026-12-22','1'),event('actions','candidate','r1'),event('system','monitor-failure','r1'),
    {...event('actions','interview-withdrawn','r1'),active:false}];
  const env = {...fixture.env,ANALYTICS_HISTORY_DB:{prepare:()=>({all:async()=>({results:source.map(detail=>({payload_json:JSON.stringify({detail})}))})})}};
  try {
    const first = await loadReviews(env);
    assert.equal(first.counts.audience,1);
    assert.equal(first.counts.actions,1);
    assert.equal(first.counts.system,1);
    assert.ok(first.counts.contacts>0);
    assert.deepEqual(first.unavailable,[]);
    assert.match(renderReviews(first,'actions'),/確認 &lt;対象&gt;/);
    assert.match(renderReviews(first,'actions'),/測定結果/);
    assert.match(renderReviews(first,'people'),/view=people&amp;id=/);
    assert.equal(renderReviews(first,'contacts',new URLSearchParams({id:'not-on-list'})),'');
    assert.match(renderReviews(first,'contacts',new URLSearchParams({id:first.groups.contacts[0].key})),/確認済みにする/);
    assert.equal(reviewBadge(0),'');
    assert.equal((await acknowledgeReview(form(source[1]),env)).status,303);
    assert.equal((await loadReviews(env)).counts.actions,0);
    source[1] = event('actions','candidate','r2');
    assert.equal((await acknowledgeReview(form(event('actions','candidate','r1')),env)).status,303);
    assert.equal((await loadReviews(env)).counts.actions,1);
    assert.equal((await acknowledgeReview(form(event('actions','candidate','unknown')),env)).status,409);
    assert.equal((await acknowledgeReview(form(source[1]),env)).status,303);
    assert.equal((await loadReviews(env)).counts.actions,0);
    assert.equal(renderReviews(await loadReviews(env),'actions'),'');
    assert.equal(renderReviews(null,'actions'),'');
    source.push({...event('system','bad','1'),title:null});
    const failed = await loadReviews(env);
    assert.deepEqual(failed.unavailable,[]);
    assert.equal(failed.invalid,1);
    assert.equal(failed.counts.audience,1);
    assert.ok(failed.counts.contacts>0);
    assert.equal((await acknowledgeReview(form(source[0]),env)).status,303);
    assert.match(renderReviews(await loadReviews({ ...fixture.env }),'audience'),/確認状態を取得できません/);
    assert.equal((await acknowledgeReview(form(event('actions','悪いキー','1')),env)).status,400);
    const empty = await loadReviews({});
    assert.equal(empty.unavailable.length,6);
  } finally { fixture.sqliteDb.close(); }
});

// 確認待ちから受信詳細に移っても、日本時間・受信経路の手掛かりが一致する。
test('確認待ちの連絡を受信日時と経路で特定できる', () => {
  const reviews = { groups: { contacts: [{ kind: 'contacts', key: 'c-1', revision: '1', title: '（件名なし）', source_label: 'LINE', observed_on: '2026-12-15T16:45:00Z' }], actions: [{ kind: 'actions', key: 'day', revision: '1', title: '確認', observed_on: '2026-12-15' }] }, unavailable: [] };
  assert.match(renderReviews(reviews, 'contacts'), /（件名なし）.*12\/16 01:45・LINE/);
  assert.match(renderReviews(reviews, 'actions'), /2026-12-15/);
});
