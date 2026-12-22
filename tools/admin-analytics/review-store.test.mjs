import test from 'node:test';
import assert from 'node:assert/strict';
import { createContactFixtureDb } from './contact-fixture.mjs';
import { loadReviews, acknowledgeReview } from './review-store.mjs';
import { renderReviews, reviewBadge } from './review-panel.mjs';

const event = (kind, key, revision) => ({kind,key,revision,title:'確認 <対象>',description:'測定結果',observed_on:'2026-12-22'});
const form = item => new URLSearchParams({kind:item.kind,item_key:item.key,revision:item.revision});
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
