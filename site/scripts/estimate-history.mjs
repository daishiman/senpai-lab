import { escape } from '../../tools/admin-analytics/charts.mjs';
import { estimateKinds, estimateKind, pageSize, targetFilter, estimatePeriod } from '../../tools/admin-analytics/estimate-store.mjs';
import { setupMonths, flows, quoteExamples, tasks } from '../src/lib/ai-estimate.mjs';
import { concernName, timeChange, formatDifference, formatRuns, inputReview, stepTime, stepDuration, taskName } from '../src/lib/estimate-review.mjs';

const format = new Intl.NumberFormat('ja-JP');
const date = new Intl.DateTimeFormat('ja-JP', {timeZone:'Asia/Tokyo', dateStyle:'medium', timeStyle:'short'});
const yen = amount => format.format(Math.round(amount)) + '円';
const templates = [...Object.values(flows), ...Object.values(quoteExamples).map(example => ({...example, name: '見積もり'}))];

function link(params = {}, fragment = '') {
  const query = new URLSearchParams({view:'estimates', ...params});
  return escape('/admin/analytics/?' + query + fragment);
}

function record(row) {
  if (!row) return null;
  try {
    const data = JSON.parse(row.conditions);
    const result = JSON.parse(row.result);
    if (!data?.jobs?.length || !Number.isFinite(result?.minutes) || !Number.isFinite(result.volume)) return null;
    if (data.flow?.target && !data.jobs[data.flow.target - 1]) return null;
    const steps = data.jobs.map(taskName);
    const template = templates.find(({steps}) => steps.length === data.jobs.length &&
      steps.every(([task], i) => task === data.jobs[i].task));
    const title = template?.name || steps[0] + (steps.length > 1 ? ' ほか' + (steps.length - 1) + '工程' : '');
    const fee = data.options?.fee ?? data.flow?.fee ?? 0;
    const monthly = result.threshold?.balance ?? result.net - fee;
    const cost = result.threshold?.cost ?? result.monthlyAI + fee;
    // 旧版の保存記録では増えた時間を0としていた版も、以前の履歴と同じ表示式を使う。
    const effect = result.effect && data.options ? result.effect : null;
    const half = !effect ? null : effect.diff === undefined || (result.labor < 0 && effect.value === 0)
      ? result.labor * data.options.months - effect.cost : effect.diff;
    const time = timeChange(result.minutes);
    return {
      id: row.id, retention: row.retention, when: date.format(row.created), title, data, result, time,
      kind: estimateKinds.includes(row.kind) ? row.kind : estimateKind(data), monthly, cost, effect, half,
    };
  } catch {
    return null;
  }
}

const difference = amount => amount === null ? '—' : formatDifference(amount);
const facts = rows => '<dl class="estimate-facts">' + rows.map(([label, value]) =>
  '<div><dt>' + escape(label) + '</dt><dd>' + escape(value) + '</dd></div>').join('') + '</dl>';

function renderDetail(item, listUrl) {
  const {data, result, effect} = item;
  const summary = [
    ['月の時間差', item.time],
    ['月の時給換算額', yen(result.labor)],
    ['月額費用', yen(item.cost)],
    ['月の差額（' + (setupMonths + 1) + 'か月目から）', difference(item.monthly)],
  ];
  if (effect) summary.push(['半年の総費用', yen(effect.cost)], ['半年の差額', difference(item.half)]);
  const period = effect ? '<p class="muted">半年の差額 ＝ ' + escape(data.options.months) +
    'か月分の時給換算額 − 半年の総費用（初期費用込み）</p>' : '';
  const comparable = data.flow?.basis && data.jobs.every(job => job.before != null);
  const perRun = comparable ? '<p>1回の作業時間　<strong>' +
    stepTime(result.oldMinutes / result.volume) + ' → ' +
    stepTime(result.newMinutes / result.volume) + '</strong></p>' : '';
  return '<section class="estimate-detail" id="selected"><div class="panel-top"><h2>' + escape(item.title) +
    'の試算</h2><a href="' + listUrl + '">一覧へ戻る</a></div><p class="muted">' +
    escape(item.when + ' ・ ' + item.kind + (item.retention === 'indefinite' ? ' ・ 保存期限なし' : ' ・ 旧版の90日保存')) + '</p>' + perRun + facts(summary) + period +
    '<p class="muted">月の差額 ＝ 時給換算額 − 月額費用。実際の節約額は残業代などで確認します。</p>' +
    '<details class="more" open><summary>入力条件と工程</summary>' +
    facts(inputReview(data)) +
    '<ol class="estimate-steps">' + data.jobs.map(job => '<li>' + escape(taskName(job)) + ' <span>' + escape(stepDuration(job)) + '（月' + formatRuns(job.count) + '回）</span></li>').join('') + '</ol>' +
    '</details></section>';
}

function renderList(history, params) {
  const {rows, total, totals, kind, page, selected, target} = history;
  const period = history.month ? {month:history.month} : {};
  const scope = target ? {...period, target} : period;
  const filterParams = kind ? {...scope, kind} : scope;
  const heading = target ? '<p><a href="' + link({...period, tab:'insights'}) + '">← 集計に戻る</a></p>' +
    '<h2>短縮したい作業　' + escape(tasks[target]) + '</h2>' : '';
  const pageParams = page > 1 ? {...filterParams, page} : filterParams;
  const back = link(pageParams, '#estimate-list');
  const detail = record(selected);
  const focused = params.get('id') ? (detail ? renderDetail(detail, back) :
    '<p class="notice" id="selected" role="status">記録が見つかりません。履歴一覧をご確認ください。</p>') : '';
  const activeTotal = kind ? totals[kind] ?? 0 : total;
  const range = activeTotal && rows.length
    ? ((page - 1) * pageSize + 1) + '–' + ((page - 1) * pageSize + rows.length) + '件を表示' : '';
  const keys = ['すべて', ...estimateKinds];
  const filters = keys.map(label => {
    const all = label === 'すべて';
    return '<a href="' + link(all ? scope : {...scope, kind:label}, '#estimate-list') + '"' +
      ((kind ?? 'すべて') === label ? ' aria-current="page"' : '') + '>' + label +
      ' <span>' + format.format(all ? total : totals[label] ?? 0) + '</span></a>';
  }).join('');
  const entries = rows.map(row => {
    const item = record(row);
    if (!item) return '<li class="estimate-row"><p>この記録の内容を表示できません。</p></li>';
    const {flow, jobs} = item.data;
    const needs = [
      flow?.target && '短縮したい作業　' + taskName(jobs[flow.target - 1]),
      target && flow?.concern && '困りごと　' + concernName(flow),
    ].filter(Boolean).map(text => '<p>' + escape(text) + '</p>').join('');
    const detailLink = link({...pageParams, id: item.id}, '#selected');
    const selectedAttr = detail?.id === item.id ? ' aria-current="true"' : '';
    return '<li class="estimate-row"><div class="estimate-entry">' +
      '<p class="estimate-meta"><time datetime="' + escape(new Date(row.created).toISOString()) + '">' + escape(item.when) +
      '</time><span class="estimate-kind">' + item.kind + '</span></p><h3><a href="' + detailLink + '"' + selectedAttr + '>' +
      escape(item.title) + ' <span>詳細を見る →</span></a></h3><p class="muted">' + escape(item.data.people + '人 ・ 月' +
      formatRuns(item.result.volume) + '回 ・ ' + item.data.jobs.length + '工程') + '</p>' + needs + '</div>' +
      facts([['月の時間差', item.time], ['月の差額', difference(item.monthly)], ['半年の差額', difference(item.half)]]) + '</li>';
  });
  const empty = target && !total ? '対象期間にこの作業を選んだ試算はありません。'
    : history.month && !total ? 'この月に保存された試算はありません。'
    : !total ? 'まだ記録がありません。試算ページで保存を選び、結果を表示するとここに残ります。'
    : activeTotal ? 'このページに表示する記録はありません。'
    : 'この種類の記録はありません。';
  const nav = [];
  if (page > 1) nav.push('<a href="' + link({...filterParams, page: page - 1}, '#estimate-list') + '">← 前へ</a>');
  if (page * pageSize < activeTotal) nav.push('<a href="' + link({...filterParams, page: page + 1}, '#estimate-list') + '">次へ →</a>');
  return focused + '<section id="estimate-list">' + heading + '<div class="panel-top"><h2>保存した試算</h2><span class="muted">' +
    range + '</span></div><nav class="estimate-filters" aria-label="記録の種類">' + filters + '</nav>' +
    (totals['参考例'] ? '<p class="muted">参考例は、短縮希望や困りごとを選ばず、例の工程・時間を使った記録などです。集計から除きます。</p>' : '') +
    (entries.length ? '<ul class="estimate-list">' + entries.join('') + '</ul>' : '<p class="estimate-empty">' + empty + '</p>') +
    (nav.length ? '<nav class="estimate-pagination" aria-label="履歴のページ">' + nav.join('') + '</nav>' : '') + '</section>';
}

function renderDemand(rows, month) {
  const totals = new Map();
  let answered = 0, skipped = 0;
  for (const {task, kind, total} of rows) {
    if (!task) { skipped += total; continue; }
    const item = totals.get(task) ?? {count:0, measured:0};
    item.count += total;
    if (kind === '実測入力') item.measured += total;
    totals.set(task, item);
    answered += total;
  }
  const ranked = [...totals].sort((a,b) => b[1].count - a[1].count);
  return '<section class="estimate-demand"><h2>一番時間を短縮したい作業</h2>' +
    '<p>' + (month ? month.replace('-', '年') + '月' : '全期間') + 'の集計対象 ' + format.format(answered + skipped) + '件のうち、回答 ' + format.format(answered) +
    '件、未回答 ' + format.format(skipped) + '件。参考例を除き、保存した試算ごとに1件と数えます。</p>' +
    (answered ? '<p class="muted">作業名を押すと、困りごとと入力条件を確認できます。自由記入の作業は選択した分類に含めます。</p>' +
      '<ol class="estimate-ranks">' + ranked.map(([task, item]) =>
        '<li><a href="' + link(month ? {month, target:task} : {target:task}, '#estimate-list') + '">' + escape(tasks[task]) + '</a>' +
        '<span>' + format.format(item.count) + '件' + (item.measured ? '（うち実測入力' + format.format(item.measured) + '件）' : '') +
        '</span></li>').join('') + '</ol>' : '<p class="muted">短縮したい作業が選ばれた試算はまだありません。</p>') + '</section>';
}

function renderInsights({inputs, truncated, demand, month}) {
  const groups = [
    ['手間がかかる手順と困りごと', new Map()],
    ['業務の流れ', new Map()],
    ['連続する手順', new Map()],
    ['試算に含まれる作業', new Map()],
  ];
  const count = (n, label) => groups[n][1].set(label, (groups[n][1].get(label) ?? 0) + 1);
  for (const input of inputs) {
    const labels = input.jobs.map(taskName);
    const issue = concernName(input.flow);
    const focus = input.flow?.focus ? labels[input.flow.focus - 1] : '';
    if (focus || issue) count(0, (focus || '手順未指定') + ' ／ ' + (issue || '困りごと未指定'));
    count(1, labels.join(' → '));
    for (const label of new Set(labels.slice(1).map((name,i) => labels[i] + ' → ' + name))) count(2, label);
    for (const label of new Set(labels)) count(3, label);
  }
  return renderDemand(demand, month) + '<p class="muted">' + (truncated ? '以下は対象期間の直近1,000件に限ります。' : '') +
    '参考例を除く試算' + format.format(inputs.length) + '件から各上位10件を表示します。</p>' +
    '<div class="estimate-insights">' + groups.map(([title, counts]) =>
      '<section><h2>' + title + '</h2>' +
      (counts.size ? '<ul class="estimate-ranks">' + [...counts].sort((a,b) => b[1] - a[1]).slice(0, 10)
        .map(([label,n]) => '<li><span>' + escape(label) + '</span><strong>' + format.format(n) + '件</strong></li>').join('') + '</ul>'
        : '<p class="muted">該当する試算はありません。</p>') + '</section>').join('') + '</div>';
}

// 旧ローカル版からURLと保存行を直接渡す呼び出しにも、共通の表示を使う。
export function historyPage(url, rows) {
  const params = new URLSearchParams(url.searchParams);
  if (params.get('view') === 'insights') params.set('tab','insights');
  const {month, range} = estimatePeriod(params);
  if (month) rows = rows.filter(row => row.created >= range[0] && row.created < range[1]);
  const records = rows.map(record).filter(Boolean);
  if (params.get('tab') === 'insights') {
    const entries = records.filter(item => item.kind !== '参考例');
    const inputs = entries.map(item => item.data);
    const demand = entries.map(({data, kind}) => ({
      task: data.jobs[data.flow?.target - 1]?.task, kind, total: 1,
    }));
    return renderEstimates({inputs, month, demand, truncated:false}, params);
  }
  const target = targetFilter(params);
  const matches = item => !target || item?.data.jobs[item.data.flow?.target - 1]?.task === target;
  const scoped = records.filter(matches);
  const totals = Object.fromEntries(estimateKinds.map(label =>
    [label, scoped.filter(item => item.kind === label).length]));
  const kind = estimateKinds.find(value => value === params.get('kind'));
  const page = Math.max(1, Number.parseInt(params.get('page'), 10) || 1);
  const filtered = rows.filter(row => {
    const item = record(row);
    return matches(item) && (!kind || item?.kind === kind);
  });
  return renderEstimates({
    rows:filtered.slice((page - 1) * pageSize, page * pageSize),
    total:scoped.length, totals, target, month, kind, page, selected:rows.find(row => row.id === params.get('id') && matches(record(row))),
  }, params);
}

export function renderEstimates(history, params) {
  if (!history) return '<p class="notice" role="alert">試算履歴を読み込めません。保存先の接続を確認してください。</p>';
  const insights = params.get('tab') === 'insights';
  const {month} = estimatePeriod(params);
  const period = month ? {month} : {};
  const scope = insights ? {tab:'insights'} : {
    ...(history.target ? {target:history.target} : {}),
    ...(history.kind ? {kind:history.kind} : {}),
  };
  const filter = '<form class="estimate-month" method="get" action="/admin/analytics/">' +
    '<input type="hidden" name="view" value="estimates">' +
    Object.entries(scope).map(([name, value]) => '<input type="hidden" name="' + name + '" value="' + escape(value) + '">').join('') +
    '<label>保存月（日本時間）<input type="month" name="month" required placeholder="例 2027-01" value="' + (month ?? '') + '"></label>' +
    '<button type="submit">この月を表示</button><a href="' + link(scope) + '"' +
    (month ? '' : ' aria-current="true"') + '>全期間</a></form>';
  return '<div class="estimate-admin"><div class="estimate-toolbar">' +
    '<nav class="estimate-tabs" aria-label="試算履歴の表示"><a href="' + link(period) + '"' +
    (!insights ? ' aria-current="page"' : '') + '>記録一覧</a><a href="' + link({...period, tab:'insights'}) + '"' +
    (insights ? ' aria-current="page"' : '') + '>短縮したい作業・困りごとの集計</a></nav>' +
    '<a href="/ai-cost/">試算ページへ →</a></div>' +
    filter + (insights ? renderInsights(history) : renderList(history, params)) + '</div>';
}

export const estimateStyles = `
.estimate-admin { display:grid; gap:16px; min-width:0; }
.estimate-month { display:flex; align-items:flex-end; flex-wrap:wrap; gap:10px; }
.estimate-month label { display:grid; gap:4px; font-size:.875rem; }
.estimate-month input,.estimate-month button,.estimate-month a {
  box-sizing:border-box; min-height:44px; padding:8px 12px; font:inherit; border-radius:8px;
}
.estimate-month input,.estimate-month button {
  max-width:100%; background:var(--surface); border:1px solid var(--border); color:var(--ink);
}
.estimate-month button { cursor:pointer; font-weight:700; color:var(--accent); }
.estimate-month a { display:inline-flex; align-items:center; }
.estimate-month [aria-current] { background:var(--alt); font-weight:700; text-decoration:none; }
.estimate-admin h2 { margin:0; }
.estimate-admin h3 { margin:3px 0; font-size:1.05rem; }
.estimate-entry h3 a,.estimate-detail .panel-top a { display:inline-flex; flex-wrap:wrap; align-items:center; gap:8px; min-height:44px; }
.estimate-entry h3 a span { font-size:.875rem; font-weight:500; }
.estimate-admin p { margin-block:4px; }
.estimate-admin #selected,.estimate-admin #estimate-list { scroll-margin-top:18px; }
.estimate-toolbar,.estimate-tabs,.estimate-filters,.estimate-pagination {
  display:flex; align-items:center; flex-wrap:wrap; gap:8px;
}
.estimate-toolbar { justify-content:space-between; }
.estimate-toolbar a,.estimate-filters a,.estimate-pagination a {
  display:inline-flex; align-items:center; gap:6px; min-height:44px; padding:7px 12px;
}
.estimate-tabs a,.estimate-filters a { border:1px solid var(--border); border-radius:8px; text-decoration:none; }
.estimate-tabs [aria-current],.estimate-filters [aria-current] {
  background:var(--accent); color:var(--on-accent); border-color:var(--accent);
}
.estimate-tabs [aria-current]:hover,.estimate-filters [aria-current]:hover { color:var(--on-accent); }
.estimate-filters { margin-block:12px; }
.estimate-filters span { font-variant-numeric:tabular-nums; }
.estimate-list,.estimate-ranks { list-style:none; margin:0; padding:0; }
.estimate-row,.estimate-detail,.estimate-insights section,.estimate-demand {
  min-width:0; overflow-wrap:anywhere; border:1px solid var(--border);
  background:var(--surface); border-radius:10px; padding:clamp(12px,2vw,20px);
}
.estimate-row { display:grid; align-items:center; grid-template-columns:minmax(0,1fr) minmax(0,1.6fr); gap:16px; margin-block:8px; }
.estimate-row:has([aria-current=true]) { outline:2px solid var(--accent); }
.estimate-meta { display:flex; gap:8px; flex-wrap:wrap; align-items:center; color:var(--muted); font-size:.875rem; }
.estimate-kind { padding:1px 8px; border-radius:6px; background:var(--alt); color:var(--ink); }
.estimate-facts { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,8.5rem),1fr)); gap:10px; margin:12px 0; }
.estimate-facts div { min-width:0; }
.estimate-facts dt { color:var(--muted); font-size:.875rem; }
.estimate-facts dd { margin:0; font-weight:700; font-variant-numeric:tabular-nums; }
.estimate-detail .estimate-facts { grid-template-columns:repeat(auto-fit,minmax(min(100%,10.25rem),1fr)); row-gap:16px; }
.estimate-detail > .estimate-facts { background:var(--alt); padding:12px; border-radius:8px; }
.estimate-steps { padding-inline-start:24px; }
.estimate-steps li { padding-block:5px; }
.estimate-steps li span { display:inline-block; font-variant-numeric:tabular-nums; }
.estimate-empty { padding:16px; border-radius:8px; background:var(--alt); }
.estimate-pagination { justify-content:flex-end; }
.estimate-insights { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,24rem),1fr)); gap:12px; }
.estimate-ranks li { display:flex; justify-content:space-between; gap:12px; padding-block:8px; border-bottom:1px solid var(--border); }
.estimate-demand li { flex-wrap:wrap; align-items:center; }
.estimate-demand li a { display:flex; align-items:center; min-height:44px; }
.estimate-demand li span { font-weight:700; font-variant-numeric:tabular-nums; }
.estimate-ranks strong { flex:none; font-variant-numeric:tabular-nums; }
@media (max-width:480px) {
  .estimate-admin .estimate-filters { display:grid; grid-template-columns:1fr 1fr; }
  .estimate-filters a { justify-content:space-between; }
}
@media (max-width:760px) {
  .estimate-admin .estimate-toolbar { gap:4px; }
  .estimate-admin .estimate-toolbar > a { padding-inline:0; }
  .estimate-detail .estimate-facts { grid-template-columns:1fr; gap:8px; }
  .estimate-detail .estimate-facts div { display:flex; justify-content:space-between; align-items:baseline; gap:8px; flex-wrap:wrap; }
  .estimate-detail .estimate-facts dd { max-width:100%; }
  .estimate-detail .estimate-facts dt { flex:none; max-width:100%; }
  .estimate-steps li { padding-block:4px; }
  .estimate-steps li span { display:block; }
  .estimate-row { grid-template-columns:1fr; gap:4px; }
  .estimate-row .estimate-facts { grid-template-columns:1fr; margin-block:4px; border-top:1px solid var(--border); padding-top:8px; }
  .estimate-row .estimate-facts div {display:flex; flex-wrap:wrap; justify-content:space-between; gap:4px;}
}
`;
