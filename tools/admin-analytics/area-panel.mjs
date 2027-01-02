import { escape } from './charts.mjs';
import { searchObservations, searchThemes } from './rank-observations.mjs';
import { autoChecks, autoProviders, citationCounts, providers, outcomes } from './regional-checks.mjs';
import { focus, places, regions } from './hyogo-areas.mjs';
import { aiOverview } from './ai-overview.mjs';

function verdict(entries, names, day) {
  const { known, cited } = citationCounts(entries);
  const dates = entries.map(row => row.checked_on).sort();
  const label = dates[0] < day ? entries.map(row => names.get(row.provider) +
    (row.outcome === 'cited' ? 'で引用' : '：' + outcomes.get(row.outcome)) + '（' + row.checked_on + '）').join('、')
    : cited.length ? cited.map(r=>names.get(r.provider)).join('、') + 'で引用'
    : !known.length ? (entries.length ? '判定保留' : '未記録')
    : known.map(r=>outcomes.get(r.outcome)).filter((name,i,all)=>all.indexOf(name)===i).join('、');
  return { label, known:known.length, cited:cited.length, held:entries.length > 0 && !known.length, first:dates[0], last:dates.at(-1) };
}

function aiResult(item, ai) {
  if (!item) return { label:'質問未登録' };
  const auto = verdict(autoChecks(ai, item.id), autoProviders, ai.auto?.day);
  const manual = ai.ready ? verdict(Object.values(ai.saved.get(item.id) ?? {}), providers) : { label:'読込不可' };
  // 手動の記録を優先し、無いときだけ自動確認の結果を、そうと分かる言葉で出す。
  const label = manual.known || manual.held || !auto.known ? manual.label : '自動確認：' + auto.label;
  return { ...manual, label, auto };
}

function searchCell({text, listed, held}) {
  if (!text) return held ? '<span class="area-warn">判定保留</span>' : '未確認';
  return listed ? '<strong>' + text + '</strong>' : text;
}

// 質問の登録が先行した場合も、検索が欠測した場合も、手動記録を表示する。
function citationRegions(ai, report) {
  if (!ai.prompts.length) return [];
  const search = searchThemes(report);
  return places.map((area, index) => {
    const prompts = ai.groups.get(area);
    // 当日の検索計画を優先。旧形式で計画もなければ登録質問を表示する。
    const themes = search.get(area) ?? ai.focus ?? [...prompts.keys()];
    const topics = [...themes].map(topic => {
      const prompt = prompts.get(topic);
      return { topic, prompt, result: aiResult(prompt, ai) };
    });
    const count = pick => topics.filter(t => pick(t.result)).length;
    const dates = pick => topics.map(t => pick(t.result)).filter(Boolean).sort();
    return { name: regions[index], area, topics, known: count(r => r.known), cited: count(r => r.cited), pending: count(r => r.held),
      last: dates(r => r.last).at(-1), auto: { known: count(r => r.auto?.known), cited: count(r => r.auto?.cited), first: dates(r => r.auto?.first)[0], last: dates(r => r.auto?.last).at(-1) },
      registered: topics.some(t => t.prompt), hasSearch: search.has(area) };
  }).filter(group => group.topics.length);
}

function areaCount(group, ai) {
  const { topics, pending, known, missing } = group;
  const auto = group.auto?.known ? `自動確認は${group.auto.known}問中${group.auto.cited}問で引用` : '';
  const withAuto = text => auto ? `${text} <small>${auto}</small>` : text;
  if (ai && !ai.ready) return auto || '読込不可';
  if (!known) {
    if (pending) return withAuto('判定保留');
    if (ai && !group.registered) return '質問未登録';
    return ai ? auto || '未記録' : '未確認';
  }
  const hits = ai ? group.cited : group.listed;
  const partial = ai ? known < topics.length : pending + missing > 0;
  if (partial && !hits) return withAuto('判定中');
  const result = ai ? `引用 ${hits}問` : `掲載 ${hits}語`;
  return withAuto(partial ? result + ' <small>一部未判定</small>' : result);
}

export function areaPanel(report, params, ai=null, searchGroups) {
  const groups = ai ? citationRegions(ai, report) : searchGroups ?? searchObservations(report).groups;
  if (!groups.length) return '';
  const view=ai?'aio':'search';
  const selected=ai?.prompts.find(item=>item.id===params.get('ask'))?.region ?? params.get('area');
  const active=groups.find(g=>g.area===selected) ?? groups[0];
  const labels=groups.map(group=>{
    const count = areaCount(group, ai);
    const held = !ai && group.pending ? `<small>保留 ${group.pending}件</small>` : '';
    return `<a href="?view=${view}&amp;area=${encodeURIComponent(group.area)}#area-focus"${active===group?' aria-current="true"':''}><strong>${group.name}</strong><span>${count}</span>${held}</a>`;
  });
  const {name, area, topics, pending, missing, registered, known, last, auto} = active;
  const title = ai ? 'AI回答での公式サイトの引用' : '地域別のGoogle検索順位';
  const selection = ai && !active.hasSearch && !ai.focus ? '登録' : '重点';
  const note=ai ? selection+'質問での自社サイトの引用数（手動記録）。複数のAIが同じ質問で引用しても1問です。'
    : escape(report.day)+'　地域名を含む検索語を明石と東京から調べた結果です。両地点で自社サイトが表示されても、掲載は1語と数えます。保留は順位を確認できなかった件数です。';
  const statuses = ai ? [
    !ai.ready && '手動記録を読み込めません。',
    ai.ready && !registered && 'この地域の質問は未登録です。',
    ai.ready && registered && !known && !pending && !auto.known && '未判定です。テーマを開いて回答を記録してください。',
    pending && `判定保留 ${pending}問`,
    last && '最終記録 '+escape(last),
    auto.known && `自動確認 ${auto.known}問（${auto.first !== auto.last ? escape(auto.first) + '〜' : ''}${escape(auto.last)}まで）`,
  ] : [
    pending && `判定保留 ${pending}件`,
    missing && `未確認 ${missing}件`,
  ];
  const summary = statuses.filter(Boolean).join('　');
  const other=ai?'検索順位':'AI引用';
  const otherLink = !ai || active.hasSearch
    ? `<a href="?view=${ai?'search':'aio'}&amp;area=${encodeURIComponent(area)}#area-focus">${name}の${other}を見る →</a>` : '';
  const headings=ai?['判定結果','回答記録']:report.cities.map(city=>city+'から');
  const lines=topics.map(item=>{
    const ask=item.prompt && ai?.ready ? `<a href="?view=aio&amp;ask=${encodeURIComponent(item.prompt.id)}#ai-check" aria-label="${name} ${escape(item.topic)}の回答を記録する">記録する</a>` : '—';
    const cells=ai?[escape(item.result.label),ask]:item.observations.map(searchCell);
    return `<tr><th scope="row">${escape(item.topic)}</th><td>${cells[0]}</td><td>${cells[1]}</td></tr>`;
  });
  return `<div id="area-focus" class="area-focus">
    <h3>${title}</h3><p class="muted">${note}</p>
    <nav aria-label="重点地域を選択">${labels.join('')}</nav>
    <div class="area-spot"><strong>${name}</strong>${otherLink}</div>
    ${ai && name === focus ? aiOverview(report) : ''}
    ${summary ? `<p>${ai ? '' : '検索地点別　'}${summary}</p>` : ''}
    <details class="area-topics"><summary>${name}の${selection}${topics.length}テーマを確認</summary>
      <table aria-label="${name}の${ai ? title : '自社サイトのGoogle検索順位'}"><thead><tr><th scope="col">テーマ</th>${headings.map(t=>'<th scope="col">'+escape(t)+'</th>').join('')}</tr></thead>
      <tbody>${lines.join('')}</tbody></table>
      ${ai ? '<p class="muted">質問とAIごとの最新の手動記録を使います。リンクのみ・社名のみの回答は引用に数えません。「自動確認」は媒体ごとの最新の参考値で、手動記録の引用数には足しません。</p>' : ''}
    </details>
  </div>`;
}

export const areaStyles = `
.area-focus{scroll-margin-top:1rem;padding-top:.5rem;margin-bottom:1rem;border-bottom:1px solid var(--border);padding-bottom:1rem}
.area-focus nav{display:grid;grid-template-columns:repeat(8,minmax(0,1fr));gap:.45rem;padding-block:.65rem}
.area-focus nav a{display:flex;flex-direction:column;justify-content:center;align-items:center;gap:.18rem;font-size:.93rem;border:1px solid var(--border);border-radius:8px;text-decoration:none;color:var(--ink);background:var(--surface);padding:.6rem .12rem}
.area-focus nav a span{text-align:center;font-size:.875rem;color:var(--muted);font-variant-numeric:tabular-nums}
.area-focus nav a small{display:block}
.area-focus nav a:hover{background:var(--alt);border-color:var(--accent)}
.area-focus [aria-current=true],.area-focus [aria-current=true]:hover{background:var(--accent);color:var(--on-accent);border-color:var(--accent)}
.area-focus nav a[aria-current=true] :is(span,small){color:inherit}
.area-spot{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:.5rem}
.area-spot strong{font-size:1.125rem}
.area-focus .area-topics>summary,.area-spot a,.area-topics a{font-weight:650;min-height:44px;line-height:1.5;padding-block:10px;cursor:pointer;color:var(--accent)}
.area-focus .area-topics{background:var(--alt);padding:0 1rem;border-radius:8px;margin:.65rem 0 0}
.area-focus .area-topics table{background:var(--surface);table-layout:fixed;width:100%;min-width:0;border-collapse:collapse;margin-bottom:.65rem}
.area-topics :is(th,td){border-bottom:1px solid var(--border);font-size:.9375rem;padding:.6rem;text-align:left;line-height:1.55;overflow-wrap:anywhere;vertical-align:middle}
.area-topics th:first-child{width:40%}.area-topics a{display:inline-flex;align-items:center}
.area-topics strong{color:var(--accent);font-size:1rem}.area-warn{color:var(--warning);font-weight:650}
@media(max-width:1150px){.area-focus nav{grid-template-columns:repeat(4,minmax(0,1fr))}}
@media(max-width:360px){.area-focus nav{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:560px){.area-focus nav{gap:.28rem}.area-focus .area-topics{padding:0 .55rem}.area-topics :is(th,td){padding:.55rem .27rem;font-size:.875rem;word-break:auto-phrase}.area-topics th:first-child{width:31%}.area-spot a{font-size:.875rem}}
`;
