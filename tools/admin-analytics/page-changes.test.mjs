import assert from 'node:assert/strict';
import test from 'node:test';
import { adminDashboard } from './dashboard.mjs';
import { snapshotV2 } from './fixture.mjs';
import { renderPageChanges } from './page-changes.mjs';

const page = (snapshot, view) => adminDashboard(snapshot, new URLSearchParams({ view }));
const change = { path: '/faq/', date: '2027-01-01', fields: ['title', 'description', 'body'], status: 'waiting', due: '2027-02-02' };

test('改善記録で件数と次の判定だけを先に示し、同じ語の結果と参考の理由を開いて読む', () => {
  const snapshot = structuredClone(snapshotV2);
  const reference = 'ほかの変更と重なるため参考。自社の検索を止める前を含むため参考';
  const effect = { ...change, date: '2026-12-29', status: 'compared', reference,
    baseline_days: 7, observed_days: 28, baseline_views: 100, views: 200, baseline_rate: .12, observed_rate: .08, query_days: [7, 26],
    queries: [{ query: '相談', before: [100, 10], after: [100, 5], status: 'compared', baseline_rate: .1, observed_rate: .05 },
      { query: '<img>', before: null, after: [1, 0], status: 'unmatched' },
      { query: '少数', before: [2, 0], after: [2, 1], status: 'unmeasurable' }] };
  snapshot.insights.page_changes = { rows: [change, effect, { ...effect, fields: [], status: 'unmeasurable', queries: [], baseline_days: 0 }],
    count: 3, next: change.due, unconfirmed: ['/未確認/', '<script>'] };
  snapshot.insights.improvements = [{ status: 'updated', period_end: '2026-12-29', path: '/', effect: { ...effect, difference: -.04 },
    publication: { state: 'verified', verified_at: '2026-12-29T10:00:00+09:00' } }];
  const html = page(snapshot, 'improvements');
  const section = html.split('id="page-changes"')[1].split('</section>')[0];
  assert.match(section, /<details class="more"><summary>変更 3件　次の判定 2027-02-02ごろ<\/summary>/);
  assert.match(section, /2027-01-01　\/faq\/　題名・説明文・本文　集計待ち/);
  assert.match(section, /未確認　\/未確認\/、&lt;script&gt;/);
  assert.match(section, /項目不明　測定不能/);
  assert.match(section, /表示 100回（7日） → 200回（28日）/);
  assert.match(section, /検索語の取得日数　7日 → 26日/);
  assert.match(section, /10% → 5%/);
  assert.match(section, /比べられない/);
  assert.ok(section.includes(reference));
  assert.doesNotMatch(section, /<img|<script|<details[^>]* open|0回（0日）/);
  const automatic = html.split('<article class="improvement">')[1].split('</article>')[0];
  assert.ok(automatic.includes(reference));
  assert.doesNotMatch(automatic, /-4ポイント|低下/);
});

test('取得できなかった日は変更なしと表示しない', () => {
  assert.equal(renderPageChanges(null), '');
  const empty = { rows: [], count: 0 };
  assert.match(renderPageChanges(empty), /件数未確認/);
  assert.match(renderPageChanges({ ...empty, unconfirmed: [] }), /変更 0件/);
  assert.doesNotMatch(renderPageChanges({ ...empty, unconfirmed: ['/'] }), /変更 0件/);
});

test('同じ7日間がそろったときだけ、全体と検索語の分かる表示を並べる', () => {
  const snapshot = structuredClone(snapshotV2);
  const html = page(snapshot, 'search');
  assert.match(html, /検索全体の表示 <strong>340回<\/strong>　検索語が分かる表示 <strong>125回<\/strong>/);
  assert.match(html, /Googleが検索語を伏せた分などで、表示の減少ではありません/);
  for (const partial of [{ missing: ['2026-12-10'] }, { end: '2026-12-01', missing: [] }]) {
    Object.assign(snapshot.scopes.queries, partial);
    const waiting = page(snapshot, 'search');
    assert.match(waiting, /同じ7日間の表示回数は集計待ち/);
    assert.doesNotMatch(waiting, /検索語が分かる表示 <strong>/);
  }
});
