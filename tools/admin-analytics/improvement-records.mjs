// 本番に配信した版に含まれるmainの変更を、非公開D1の記録だけから表示する。
// 呼出元で管理者を認可した後に使う。記録は tools/deployment/change_history.py が配信の成功後に保存する。
import { badge, escape, tableFrame } from './charts.mjs';

const REPOSITORY = 'https://github.com/daishiman/senpai-lab';
const PAGE_SIZE = 10;
const SHA = /^[0-9a-f]{40}$/;
const RUN_URL = /^https:\/\/github\.com\/daishiman\/senpai-lab\/actions\/runs\/\d+$/;
const PAGE = /^\/(?:[\w.-]+(?:\/[\w.-]+)*\/?)?$/;
const SECTIONS = [
  ['purpose', '目的・要望'], ['changes', '対応した内容'], ['before', '変更前'], ['after', '変更後'],
  ['note', '記載の説明'], ['verification', '確認・検証'],
];
const FILE_STATUS = { A: '追加', M: '変更', D: '削除', T: '種類の変更' };
const STAGES = { verification: '検査・配信先の確認', migration: 'DB更新', upload: 'アップロード', smoke: '公開後の点検', monitor: '監視Workerの更新', complete: '完了' };

const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const list = value => Array.isArray(value) ? value : [];
const text = value => typeof value === 'string' ? value : '';
const count = value => Number.isSafeInteger(value) && value >= 0;
const time = value => Date.parse(text(value));
// 100件の変更で2,000回以上使うため、書式は一度だけ作る（Workersの処理時間を抑える）。
const number = new Intl.NumberFormat('ja-JP').format;
const tokyo = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Tokyo', dateStyle: 'short', timeStyle: 'short' });
const complete = run => run.status === 'success' && run.stage === 'complete';

function dateTime(value) {
  return Number.isFinite(time(value)) ? `${tokyo.format(time(value))}（日本時間）` : '日時の記録なし';
}

function readHistory(row) {
  if (!row) return { status: 'pending', changes: [] };
  const payload = JSON.parse(row.payload_json);
  if (!object(payload) || payload.version !== 1 || !SHA.test(payload.release?.sha) ||
      !Number.isFinite(time(payload.release.recorded_at)) || !Array.isArray(payload.changes)) {
    throw new Error('変更履歴の形式が不正です');
  }
  const changes = payload.changes.filter(row => object(row) && SHA.test(row.sha) && text(row.title));
  return { status: 'ready', release: payload.release, truncated: payload.truncated === true, changes, invalid: payload.changes.length - changes.length };
}

/** 主キーの1行と索引のある配信履歴だけを読む。片方の障害でも、取得できた記録は表示に使う。 */
export async function loadImprovementRecords(env) {
  const db = env?.ANALYTICS_HISTORY_DB;
  if (!db?.prepare) return { status: 'not_configured' };
  const [history, deployments] = await Promise.all([
    (async () => readHistory(await db.prepare("SELECT payload_json FROM monitor_snapshots WHERE kind='change_history' AND record_key='main'").first()))()
      .catch(() => ({ status: 'unavailable', changes: [] })),
    (async () => {
      const result = await db.prepare("SELECT run_id,attempt,commit_sha,status,stage,run_url,checked_at FROM operation_runs WHERE kind='deployment' ORDER BY checked_at DESC LIMIT 100").all();
      return { status: 'ready', runs: (result.results ?? []).filter(run => SHA.test(run.commit_sha)) };
    })().catch(() => ({ status: 'unavailable', runs: [] })),
  ]);
  return { status: history.status, history, deployments };
}

/** 同じコミットの再実行は成功を優先し、なければ最も新しい結果を使う。runsは新しい順。 */
function runsByCommit(runs) {
  const result = new Map();
  for (const run of runs) {
    const saved = result.get(run.commit_sha);
    if (!saved || (!complete(saved) && complete(run))) result.set(run.commit_sha, run);
  }
  return result;
}

function runResult(run) {
  if (complete(run)) return { tone: 'good', label: '配信成功', detail: '公開後の点検まで完了' };
  if (run.status === 'skipped') return { tone: 'neutral', label: '配信見送り', detail: '配信の途中でmainが更新されたため、この版は配信していません' };
  const stage = STAGES[run.stage] ?? '段階の記録なし';
  const label = run.status === 'failure' ? '配信失敗' : run.status === 'cancelled' ? '配信中止' : '結果不明';
  // アップロード以降で止まった版は、公開側へ反映済みの可能性がある。未公開と断定しない。
  const detail = run.stage === 'monitor' ? '公開後の点検は完了。監視Workerの更新で停止'
    : ['upload', 'smoke'].includes(run.stage) ? `${stage}で停止。公開側への反映は要確認` : `${stage}で停止`;
  return { tone: run.status === 'failure' ? 'critical' : 'neutral', label, detail };
}

const runLink = run => RUN_URL.test(run?.run_url) ? ` <a href="${escape(run.run_url)}" rel="noreferrer">実行ログ<span class="visually-hidden">（${escape(run.commit_sha.slice(0, 8))}）</span></a>` : '';
const commitLink = sha => `<a href="${REPOSITORY}/commit/${sha}" rel="noreferrer"><code>${sha.slice(0, 8)}</code></a>`;

function paragraphs(value) {
  let items = [];
  const output = [];
  const flush = () => {
    if (items.length) output.push(`<ul class="fact-points">${items.map(item => `<li>${escape(item)}</li>`).join('')}</ul>`);
    items = [];
  };
  for (const line of value.split('\n')) {
    const item = /^\s*[-*]\s+(.+)$/.exec(line);
    if (item) items.push(item[1]);
    else if (line.trim()) { flush(); output.push(`<div>${escape(line.trim())}</div>`); }
  }
  flush();
  return output.join('');
}

function publication(change, history, deployments, runs) {
  const release = commitLink(history.release.sha);
  const run = runs.get(change.sha);
  const included = change.sha === history.release.sha ? '配信に成功した版そのものです。' : `配信に成功した版 ${release} に含まれます。`;
  if (deployments.status !== 'ready') return `${included}個別の配信結果は読み込めません。`;
  if (!run) return `${included}この変更だけの配信記録はなく、個別の公開日時は不明です。`;
  const result = runResult(run);
  return `${included}この変更を先頭にした配信：${escape(result.label)}（${escape(result.detail)}・${escape(dateTime(run.checked_at))}）${runLink(run)}`;
}

function targets(change) {
  const areas = list(change.areas).filter(area => object(area) && text(area.name) && count(area.files));
  const pages = list(change.pages).filter(page => object(page) && PAGE.test(page.path));
  return [
    areas.length ? escape(areas.map(area => `${area.name} ${area.files}件`).join('・')) : '',
    pages.length ? `ソースを直接変更したページ：${pages.map(page => page.current === true ? `<a href="${escape(page.path)}">${escape(page.path)}</a>` : `${escape(page.path)}（現在の版にはありません）`).join('、')}` : '',
  ].filter(Boolean).join('<br>');
}

function difference(stats) {
  if (!object(stats) || ![stats.files, stats.additions, stats.deletions].every(count)) return '差分の記録なし';
  return `${number(stats.files)}ファイル・追加 ${number(stats.additions)}行・削除 ${number(stats.deletions)}行${count(stats.binary) && stats.binary ? `（ほかに行数を数えない画像など ${number(stats.binary)}件）` : ''}`;
}

function filesTable(change) {
  const files = list(change.files).filter(file => object(file) && text(file.path));
  if (!files.length) return '';
  const total = count(change.stats?.files) ? change.stats.files : files.length;
  const lines = value => count(value) ? number(value) : '—';
  const body = files.map(file => `<tr><th scope="row"><code>${escape(file.path)}</code></th><td>${FILE_STATUS[file.status] ?? '変更'}</td><td class="num">${lines(file.additions)}</td><td class="num">${lines(file.deletions)}</td></tr>`).join('');
  return `<details class="table-view"><summary>対象ファイルを見る（${number(total)}件）</summary>${tableFrame(`${change.title}の対象ファイル`, ['ファイル', '種別', '追加行', '削除行'], body, { numeric: [2, 3] })}${total > files.length ? `<p class="muted">変更行の多い ${number(files.length)}件を表示しています。</p>` : ''}</details>`;
}

function changeCard(change, history, deployments, runs) {
  const sections = object(change.sections) ? change.sections : {};
  const recorded = SECTIONS.filter(([key]) => text(sections[key]).trim());
  const absent = [['purpose', '目的'], ['verification', '検証']].filter(([key]) => !text(sections[key]).trim()).map(([, label]) => label);
  const pull = Number.isSafeInteger(change.pr) && change.pr > 0
    ? `<a href="${REPOSITORY}/pull/${change.pr}" rel="noreferrer">PR #${change.pr}</a>` : '<span class="muted">PR番号の記載なし</span>';
  const target = targets(change);
  const rows = [
    ...recorded.map(([key, label]) => [label, paragraphs(sections[key])]),
    ...(target ? [['対象', target]] : []),
    ['差分', escape(difference(change.stats))],
    ['公開状況', publication(change, history, deployments, runs)],
  ];
  return `<article class="improvement" id="change-${change.sha.slice(0, 12)}"><p class="when">${badge('good', '本番の版に含まれる')} <span>mainへの記録 ${escape(dateTime(change.committed_at))}</span> ${commitLink(change.sha)} ${pull}</p>
    <h3>${escape(change.title)}</h3><dl class="facts action-facts">${rows.map(([label, value]) => `<div><dt>${label}</dt><dd>${value}</dd></div>`).join('')}</dl>
    ${absent.length ? `<p class="muted"><small>${absent.join('・')}として区分された記載はコミットにありません。</small></p>` : ''}${filesTable(change)}</article>`;
}

/** 履歴に含まれない、保存後の配信結果。失敗・見送りを公開済みの変更と混ぜない。 */
function laterRuns(history, runs) {
  const known = new Set(history.changes.map(change => change.sha));
  const recorded = history.release ? time(history.release.recorded_at) : -Infinity;
  const rows = [...runs.values()].filter(run => !known.has(run.commit_sha) && run.commit_sha !== history.release?.sha && !(time(run.checked_at) <= recorded)).slice(0, PAGE_SIZE);
  if (!rows.length) return '';
  return `<h3>変更内容をまだ記録していない配信</h3><ul class="timeline">${rows.map(run => {
    const result = runResult(run);
    return `<li><p class="when">${badge(result.tone, result.label)} <span>${escape(dateTime(run.checked_at))}</span> ${commitLink(run.commit_sha)}${runLink(run)}</p><p class="muted">${escape(result.detail)}。${complete(run) ? '変更内容の保存を確認できません。' : ''}</p></li>`;
  }).join('')}</ul>`;
}

const NOTICES = {
  not_configured: '変更履歴の保存先への接続を待っています。',
  unavailable: '変更履歴を読み込めません。時間をおいてもう一度お試しください。',
  pending: '次の本番配信が成功すると、対応した変更の内容を記録します。',
};

// 配信で先頭に変更が増えても、読み始めた変更を基準にページを区切る。
function historyPage(changes, requestedPage, head) {
  const requested = /^[1-9][0-9]*$/.test(requestedPage) ? Number(requestedPage) : 1;
  const offset = head === null ? 0 : changes.findIndex(change => change.sha === head);
  let entries = changes;
  let notice = '';
  if (offset < 0 || (offset > 0 && offset + (requested - 1) * PAGE_SIZE >= changes.length)) {
    notice = '指定の範囲を参照できないため、最新のページを表示しています。';
    return { entries, page: 1, pages: Math.ceil(entries.length / PAGE_SIZE), notice };
  }
  if (offset > 0) {
    entries = changes.slice(offset);
    notice = '新しい変更が追加されました。読み始めた位置から表示しています。<a href="/admin/analytics/?view=improvements#change-history">最新の変更を見る</a>';
  }
  const pages = Math.ceil(entries.length / PAGE_SIZE);
  return { entries, page: requested <= pages ? requested : 1, pages, notice };
}

function historyNavigation(page, pages, head) {
  if (pages <= 1) return '';
  const link = (target, label) => `<a href="/admin/analytics/?view=improvements&amp;head=${escape(head)}&amp;page=${target}#change-history">${label}</a>`;
  return `<nav class="contact-pagination" aria-label="変更履歴のページ送り">
    ${page > 1 ? link(page - 1, '新しい変更へ') : ''}
    <span>${page} / ${pages}</span>
    ${page < pages ? link(page + 1, '以前の変更へ') : ''}
  </nav>`;
}

export function renderImprovementRecords(data, requestedPage = null, requestedHead = null) {
  const history = object(data?.history) ? data.history : { changes: [] };
  const deployments = object(data?.deployments) ? data.deployments : { status: 'unavailable', runs: [] };
  const runs = runsByCommit(list(deployments.runs));
  const open = '<section id="change-history"><h2>実際に対応した変更</h2>';
  if (data?.status !== 'ready') {
    return `${open}<p class="notice" role="status">${NOTICES[data?.status] ?? NOTICES.not_configured}</p>${laterRuns(history, runs)}</section>`;
  }
  const { release, changes } = history;
  const { entries, page, pages, notice } = historyPage(changes, requestedPage, requestedHead);
  // 折りたたんだ記事もHTML生成時にCPUを使うため、描画する前に対象を絞る。
  const start = (page - 1) * PAGE_SIZE;
  const cards = entries.slice(start, start + PAGE_SIZE).map(change => changeCard(change, history, deployments, runs));
  const navigation = historyNavigation(page, pages, entries[0]?.sha);
  return `${open}<p class="muted">手動・AIで実装し、mainへ統合した変更です。内容はコミットの記載とGitの差分をそのまま使い、記載のない目的・検証・公開日時は補いません。mainへ未統合のPRは含みません。</p>
    <p>配信に成功した版 ${commitLink(release.sha)}・記録 ${escape(dateTime(release.recorded_at))}・変更 ${number(changes.length)}件${history.truncated ? '（これより古い変更はGitの履歴にあります）' : ''}</p>
    ${history.invalid ? `<p class="notice" role="status">形式を確認できない記録 ${number(history.invalid)}件は表示していません。</p>` : ''}
    ${deployments.status !== 'ready' ? '<p class="notice" role="status">配信の実行結果を読み込めません。変更内容だけを表示しています。</p>' : ''}
    ${laterRuns(history, runs)}
    ${notice ? `<p class="notice" role="status">${notice}</p>` : ''}
    ${navigation}
    ${cards.length ? cards.join('') : '<p class="muted">表示できる変更の記録はありません。</p>'}
    ${navigation}
    <p class="muted">「本番の版に含まれる」は、Gitの履歴で配信成功版の祖先と確認できたことを示します。後の変更で内容が更新されている場合があります。共通部品やデータの変更は、影響するページを推定せずファイル名で示します。</p></section>`;
}
