import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import test from 'node:test';
import { adminDashboard } from './dashboard.mjs';
import { loadImprovementRecords, renderImprovementRecords } from './improvement-records.mjs';

const changeSha = index => index.toString(16).padStart(12, '0').padEnd(40, '0');
const sha = letter => letter.repeat(40);
const release = { sha: sha('a'), run_id: '100', attempt: 1, recorded_at: '2026-12-22T03:00:00Z' };
const change = (overrides = {}) => ({
  sha: sha('a'), committed_at: '2026-12-22T10:56:48+09:00', title: '費用の重複を整理', pr: 80,
  sections: { purpose: '反復を見直す。', changes: '- 案内を統一\n- 重複を削減\n補足の説明', verification: '型検査を実施。' },
  stats: { files: 2, additions: 1200, deletions: 25, binary: 1 },
  areas: [{ name: '公開サイト', files: 2 }], pages: [{ path: '/services/', current: true }, { path: '/old/', current: false }],
  files: [{ path: 'site/src/pages/services/index.astro', status: 'M', additions: 1200, deletions: 25 }, { path: 'site/public/a.png', status: 'A', additions: null, deletions: null }],
  ...overrides,
});
const payload = (overrides = {}) => ({ version: 1, repository: 'daishiman/senpai-lab', release, truncated: false, changes: [change()], ...overrides });
const run = (overrides = {}) => ({ run_id: '100', attempt: 1, commit_sha: sha('a'), status: 'success', stage: 'complete', run_url: 'https://github.com/daishiman/senpai-lab/actions/runs/100', checked_at: '2026-12-22T02:59:00Z', ...overrides });

async function show(t, { value = payload(), runs = [run()] } = {}) {
  const sqlite = new DatabaseSync(':memory:');
  t.after(() => sqlite.close());
  for (const name of ['0001_analytics_history.sql', '0002_operation_runs.sql', '0003_monitor_history_indexes.sql']) {
    sqlite.exec(readFileSync(new URL(`../../migrations/analytics/${name}`, import.meta.url), 'utf8'));
  }
  if (value !== null) sqlite.prepare('INSERT INTO monitor_snapshots VALUES(?,?,?,?)').run('change_history', 'main', typeof value === 'string' ? value : JSON.stringify(value), release.recorded_at);
  const insert = sqlite.prepare('INSERT INTO operation_runs(run_id,attempt,kind,commit_sha,status,stage,run_url,checked_at) VALUES(?,?,?,?,?,?,?,?)');
  for (const row of runs) insert.run(row.run_id, row.attempt, 'deployment', row.commit_sha, row.status, row.stage, row.run_url, row.checked_at);
  const env = { ANALYTICS_HISTORY_DB: { prepare(query) {
    const statement = sqlite.prepare(query);
    return { first: async () => statement.get() ?? null, all: async () => ({ results: statement.all() }) };
  } } };
  const data = await loadImprovementRecords(env);
  return { data, html: renderImprovementRecords(data) };
}

test('コミットの記載・差分・PR・配信結果を対応内容として表示する', async t => {
  const { data, html } = await show(t);
  assert.equal(data.status, 'ready');
  for (const expected of ['費用の重複を整理', '目的・要望', '反復を見直す。', '<li>案内を統一</li>', '補足の説明', '型検査を実施。',
    '2ファイル・追加 1,200行・削除 25行（ほかに行数を数えない画像など 1件）', '公開サイト 2件', '2026-12-22 10:56（日本時間）',
    '<a href="/services/">/services/</a>', '/old/（現在の版にはありません）', '配信に成功した版そのものです。', '配信成功',
    'href="https://github.com/daishiman/senpai-lab/pull/80"', `href="https://github.com/daishiman/senpai-lab/commit/${sha('a')}"`,
    'href="https://github.com/daishiman/senpai-lab/actions/runs/100"', '対象ファイルを見る（2件）']) {
    assert.ok(html.includes(expected), expected);
  }
  assert.doesNotMatch(html, /記載はコミットにありません/);
});

test('記載のない目的・検証・PR・公開日時を補わない', async t => {
  const plain = change({ sha: sha('b'), title: '計測を改善', pr: null, sections: { note: '診断を改善。' } });
  const { html } = await show(t, { value: payload({ changes: [plain] }) });
  assert.match(html, /PR番号の記載なし/);
  assert.match(html, /目的・検証として区分された記載はコミットにありません/);
  assert.match(html, /記載の説明/);
  assert.match(html, /個別の公開日時は不明/);
  assert.match(html, /に含まれます。この変更だけの配信記録はなく/);
  assert.doesNotMatch(html, /\/pull\//);
});

test('失敗・見送り後に後続版で公開された変更を、個別の配信成功と区別する', async t => {
  const changes = ['a', 'b', 'c', 'd'].map(letter => change({ sha: sha(letter), title: `変更${letter}` }));
  const { html } = await show(t, { value: payload({ changes }), runs: [run(),
    run({ run_id: '99', commit_sha: sha('b'), status: 'failure', stage: 'migration', checked_at: '2026-12-22T02:00:00Z' }),
    run({ run_id: '98', commit_sha: sha('c'), status: 'skipped', stage: 'verification', checked_at: '2026-12-22T01:00:00Z' }),
    // 成功後の再実行が失敗しても、成功した事実は失われない。
    run({ run_id: '97', attempt: 2, commit_sha: sha('d'), status: 'failure', stage: 'upload', checked_at: '2026-12-22T00:30:00Z' }),
    run({ run_id: '97', attempt: 1, commit_sha: sha('d'), checked_at: '2026-12-22T00:00:00Z' })] });
  const card = letter => html.split('<article').find(part => part.includes(`<h3>変更${letter}</h3>`));
  assert.match(card('b'), /配信失敗（DB更新で停止/);
  assert.match(card('b'), /配信に成功した版 .*に含まれます/);
  assert.match(card('c'), /配信見送り（配信の途中でmainが更新された/);
  assert.match(card('d'), /配信成功/);
  assert.doesNotMatch(html, /変更内容をまだ記録していない配信/);
});

test('記録後の失敗・見送りは公開済みの一覧と分け、反映の可能性を断定しない', async t => {
  const later = (letter, status, stage, minute) => run({ run_id: `2${minute}`, commit_sha: sha(letter), status, stage, checked_at: `2026-12-22T04:${minute}:00Z` });
  const { html } = await show(t, { runs: [run(), later('b', 'failure', 'smoke', '10'), later('c', 'failure', 'monitor', '11'), later('d', 'skipped', 'verification', '12'),
    later('e', 'success', 'complete', '13'), later('f', 'cancelled', 'verification', '14'), later('1', 'failure', 'unknown', '15'),
    run({ run_id: '1', commit_sha: sha('9'), status: 'failure', stage: 'upload', checked_at: '2026-12-01T00:00:00Z' })] });
  const section = html.slice(html.indexOf('変更内容をまだ記録していない配信'), html.indexOf('<article'));
  for (const expected of [/公開後の点検で停止。公開側への反映は要確認/, /公開後の点検は完了。監視Workerの更新で停止/, /この版は配信していません/,
    /変更内容の保存を確認できません/, /配信中止/, /段階の記録なしで停止/]) assert.match(section, expected);
  assert.ok(!section.includes(sha('9')));
  assert.ok(!section.includes(sha('a')));
});

test('未接続・初回待ち・壊れた記録・旧形式を区別し、内部のエラーを見せない', async t => {
  assert.match(renderImprovementRecords(await loadImprovementRecords({})), /接続を待っています/);
  assert.match(renderImprovementRecords(null), /接続を待っています/);
  assert.match(renderImprovementRecords({ status: 'other' }), /接続を待っています/);
  const pending = await show(t, { value: null, runs: [run({ status: 'failure', stage: 'migration' })] });
  assert.equal(pending.data.status, 'pending');
  assert.match(pending.html, /次の本番配信が成功すると/);
  assert.match(pending.html, /配信失敗/);
  for (const value of ['private broken', 'null', '[]', JSON.stringify(payload({ version: 0 })), JSON.stringify(payload({ release: null })),
    JSON.stringify(payload({ release: { ...release, recorded_at: 'x' } })), JSON.stringify(payload({ changes: {} }))]) {
    const { data, html } = await show(t, { value });
    assert.equal(data.status, 'unavailable');
    assert.match(html, /変更履歴を読み込めません/);
    assert.doesNotMatch(html, /private/);
  }
  const broken = await loadImprovementRecords({ ANALYTICS_HISTORY_DB: { prepare() { throw new Error('private'); } } });
  assert.equal(broken.status, 'unavailable');
  assert.doesNotMatch(renderImprovementRecords(broken), /private/);
});

test('配信結果の取得だけに失敗しても変更内容を表示する', async () => {
  const data = await loadImprovementRecords({ ANALYTICS_HISTORY_DB: { prepare: query => query.includes('operation_runs')
    ? { all: async () => { throw new Error('private'); } } : { first: async () => ({ payload_json: JSON.stringify(payload()) }) } } });
  const html = renderImprovementRecords(data);
  assert.match(html, /配信の実行結果を読み込めません/);
  assert.match(html, /個別の配信結果は読み込めません/);
  assert.match(html, /費用の重複を整理/);
  assert.doesNotMatch(html, /private/);
  const empty = await loadImprovementRecords({ ANALYTICS_HISTORY_DB: { prepare: () => ({ all: async () => ({}), first: async () => null }) } });
  assert.equal(empty.status, 'pending');
});

test('不正な項目を除外して件数を示し、欠けた任意項目は記録なしとする', async t => {
  const minimal = { sha: sha('b'), title: '旧い記録' };
  const { html } = await show(t, { value: payload({ truncated: true, changes: [null, { sha: 'x', title: 'y' }, minimal] }) });
  assert.match(html, /形式を確認できない記録 2件/);
  assert.match(html, /差分の記録なし/);
  assert.match(html, /日時の記録なし/);
  assert.match(html, /これより古い変更はGitの履歴に/);
  assert.doesNotMatch(html, /対象ファイルを見る/);
  assert.match((await show(t, { value: payload({ changes: [] }) })).html, /表示できる変更の記録はありません/);
});

test('HTML・リンク先・ファイル名の値をそのまま実行させない', async t => {
  const attack = '<img src=x onerror=alert(1)>"\'';
  const { html } = await show(t, { value: payload({ changes: [change({
    title: attack, pr: '80/../../evil', sections: { purpose: attack, note: `- ${attack}`, verification: 1 }, areas: [{ name: attack, files: 1 }, null],
    pages: [{ path: 'javascript:alert(1)', current: true }, { path: '//evil.example/', current: true }, { path: '/ok/', current: 'yes' }],
    files: [{ path: attack, status: attack, additions: attack, deletions: -1 }, 1], stats: { files: 9, additions: 1, deletions: 1 } })] }),
  runs: [run({ run_url: 'https://github.com/other/repo/actions/runs/1' })] });
  assert.doesNotMatch(html, /<img|javascript:|evil|other\/repo/);
  assert.match(html, /&lt;img src=x/);
  assert.match(html, /変更行の多い 1件を表示/);
  for (const [, href] of html.matchAll(/href="([^"]*)"/g)) assert.match(href, /^(\/ok\/|https:\/\/github\.com\/daishiman\/senpai-lab\/)/);
});

test('長い不正なページパスでも処理時間が膨らまない', async t => {
  const pages = ['/', '/llms.txt', '/works/practice/', `/${'a'.repeat(5000)}!`, '/a//b/'].map(path => ({ path, current: true }));
  const started = performance.now();
  const { html } = await show(t, { value: payload({ changes: [change({ pages })] }) });
  assert.ok(performance.now() - started < 5000);
  assert.deepEqual([...html.matchAll(/<a href="(\/[^"]*)"/g)].map(match => match[1]), ['/', '/llms.txt', '/works/practice/']);
});

test('変更履歴は表示する10件だけを描画し、最後のページまで往復できる', async t => {
  const changes = Array.from({ length: 23 }, (_, index) => change({ sha: changeSha(index), title: `変更${index}` }));
  const { data, html } = await show(t, { value: payload({ changes }) });
  const titles = body => [...body.matchAll(/<h3>変更(\d+)<\/h3>/g)].map(match => Number(match[1]));
  assert.deepEqual(titles(html), [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]);
  assert.match(html, /変更 23件/);
  assert.match(html, /view=improvements&amp;head=0{40}&amp;page=2#change-history">以前の変更へ/);
  assert.doesNotMatch(html, /新しい変更へ/);

  const middle = renderImprovementRecords(data, '2');
  const dashboard = adminDashboard(null, new URLSearchParams('view=improvements&page=2'), null, '', null, null, false, null, null, { improvementRecords: data });
  assert.ok(dashboard.includes(middle));
  assert.deepEqual(titles(middle), [10, 11, 12, 13, 14, 15, 16, 17, 18, 19]);
  assert.match(middle, /page=1#change-history">新しい変更へ/);
  assert.match(middle, /page=3#change-history">以前の変更へ/);
  const last = renderImprovementRecords(data, '3');
  assert.deepEqual(titles(last), [20, 21, 22]);
  assert.doesNotMatch(last, /以前の変更へ/);
  for (const page of ['0', '-1', '2.5', '4', '<script>', '0x2', '2e0', ' 2', '02', '9'.repeat(999)]) assert.equal(renderImprovementRecords(data, page), html);
});

test('閲覧中に配信されてもリンクをたどると直前の続きから読める', async t => {
  const changes = Array.from({ length: 21 }, (_, i) => change({ sha: changeSha(i), title: `変更${i}` }));
  const { html } = await show(t, { value: payload({ changes }) });
  const next = new URL(html.match(/href="([^"]+page=2#change-history)"/)[1].replaceAll('&amp;', '&'), 'https://senpai-lab.com');
  const newer = change({ sha: sha('b'), title: '追加分' });
  const { data } = await show(t, { value: payload({ release: { ...release, sha: newer.sha }, changes: [newer, ...changes] }) });
  const middle = adminDashboard(null, next.searchParams, null, '', null, null, false, null, null, { improvementRecords: data });
  assert.match(middle, /最新の変更を見る/);
  assert.match(middle, /head=0{40}&amp;page=3#change-history/);
  assert.deepEqual([...middle.matchAll(/<h3>変更(\d+)<\/h3>/g)].map(m => Number(m[1])), [10, 11, 12, 13, 14, 15, 16, 17, 18, 19]);
  const back = renderImprovementRecords(data, '1', changes[0].sha);
  assert.match(back, /<h3>変更0<\/h3>/);
  assert.doesNotMatch(back, /<h3>追加分<\/h3>/);
  for (const head of [sha('e'), '<script>', changes.at(-1).sha]) {
    const reset = renderImprovementRecords(data, '2', head);
    assert.match(reset, /指定の範囲を参照できない/);
    assert.match(reset, /<h3>追加分<\/h3>/);
    assert.doesNotMatch(reset, /<script>/);
  }
});

test('保存上限100件の全ページで対象外の明細を描画せず、順序と件数を保つ', () => {
  const changes = Array.from({ length: 100 }, (_, i) => change({ sha: changeSha(i), title: `更新${i}` }));
  const seen = [];
  for (let page = 1; page <= 10; page++) {
    const entries = changes.map((entry, i) => ({
      ...entry,
      get files() {
        assert.equal(Math.floor(i / 10) + 1, page, '非表示の変更でファイル表を生成しています');
        return entry.files;
      },
    }));
    const html = renderImprovementRecords({ status: 'ready', history: payload({ changes: entries }) }, String(page));
    const ids = [...html.matchAll(/<h3>更新(\d+)<\/h3>/g)].map(m => Number(m[1]));
    assert.equal(ids.length, 10);
    seen.push(...ids);
  }
  assert.deepEqual(seen, changes.map((_, i) => i));
});
