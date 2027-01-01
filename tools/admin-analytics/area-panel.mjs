import { escape } from './charts.mjs';
import { priorityRegions, rank } from './rank-observations.mjs';
import { citationCounts, providers, outcomes } from './regional-checks.mjs';

function aiResult(item, ai) {
  if (!item) return { label:'質問未登録' };
  if (!ai.ready) return { label:'読込不可' };
  const entries = Object.values(ai.saved.get(item.id) ?? {});
  const { known: certain, cited: cites } = citationCounts(entries);
  const label = cites.length ? cites.map(r=>providers.get(r.provider)).join('、') + 'で引用'
    : !certain.length ? (entries.length ? '判定保留' : '未記録')
    : certain.map(r=>outcomes.get(r.outcome)).filter((name,i,all)=>all.indexOf(name)===i).join('、');
  return {label, certain:certain.length, cited:cites.length, held:entries.length > 0 && !certain.length, last:entries.map(r=>r.checked_on).sort().at(-1)};
}

function searchCell({row, held}) {
  if (!row) return held ? '<span class="area-warn">判定保留</span>' : '未確認';
  return row.position ? `<strong>${rank(row)}</strong>` : rank(row);
}

function areaCount(group, ai) {
  const {topics, pending, known, missing} = group;
  if (ai && !ai.ready) return '読込不可';
  // 同じ検索語が複数の地点、同じ質問が複数のAIで見つかっても1回だけ数える。
  const hits = topics.filter(t => ai ? t.result.cited : t.observations.some(o => o.row?.position)).length;
  const checked = ai ? topics.filter(t => t.result.certain).length : known;
  const held = ai ? topics.some(t => t.result.held) : pending > 0;
  if (!checked) {
    if (held) return '判定保留';
    if (ai && !topics.some(t => t.prompt)) return '質問未登録';
    return ai ? '未記録' : '未確認';
  }
  const result = ai ? `引用 ${hits}問` : `掲載 ${hits}語`;
  const partial = ai ? checked < topics.length : pending + missing > 0;
  return partial ? result + ' <small>一部未判定</small>' : result;
}

export function areaPanel(report, params, ai=null, lookup) {
  const groups = priorityRegions(report, lookup);
  if (!groups.length || (ai && !ai.prompts.length)) return '';
  const view=ai?'aio':'search';
  const prompts=new Map(ai?.prompts.map(item=>[item.region+' '+item.topic,item]));
  const selected=ai?.prompts.find(item=>item.id===params.get('ask'))?.region ?? params.get('area');
  const active=groups.find(g=>g.area===selected) ?? groups[0];
  const labels=groups.map(group=>{
    if (ai) for(const item of group.topics){
      item.prompt=prompts.get(group.area+' '+item.topic);
      item.result=aiResult(item.prompt,ai);
    }
    const count = areaCount(group, ai);
    return `<a href="?view=${view}&amp;area=${encodeURIComponent(group.area)}#area-focus"${active===group?' aria-current="true"':''}><strong>${group.name}</strong><span>${count}</span></a>`;
  });
  const {name,area,topics,pending,missing}=active;
  const checked = topics.some(t => t.result?.certain);
  const held = topics.filter(t => t.result?.held).length;
  const last=topics.map(t=>t.result?.last).filter(Boolean).sort().at(-1);
  const title=ai?'AI回答での公式サイトの引用':'自社サイトのGoogle検索順位';
  const note=ai ? '自社サイトが引用された質問数。複数のAIが引用しても1問です（手動記録）。'
    : escape(report.day)+'　明石・東京の検索結果に自社サイトが載った語数。両方に出ても1語です。';
  const registered = topics.some(t => t.prompt);
  const statuses = ai ? [
    !ai.ready && '手動記録を読み込めません。',
    ai.ready && !registered && 'この地域の質問は未登録です。',
    ai.ready && registered && !checked && !held && '未判定です。テーマを開いて回答を記録してください。',
    held && `判定保留 ${held}問`,
    last && '最終記録 '+escape(last),
  ] : [
    pending && `判定保留 ${pending}件`,
    missing && `未確認 ${missing}件`,
  ];
  const summary = statuses.filter(Boolean).join('　');
  const other=ai?'検索順位':'AI引用';
  const headings=ai?['判定結果','回答記録']:report.cities.map(city=>city+'から');
  const lines=topics.map(item=>{
    const ask=item.prompt && ai?.ready ? `<a href="?view=aio&amp;ask=${encodeURIComponent(item.prompt.id)}#ai-check" aria-label="${name} ${escape(item.topic)}の回答を記録する">記録する</a>` : '—';
    const cells=ai?[escape(item.result.label),ask]:item.observations.map(searchCell);
    return `<tr><th scope="row">${escape(item.topic)}</th><td>${cells[0]}</td><td>${cells[1]}</td></tr>`;
  });
  return `<div id="area-focus" class="area-focus">
    <h3>${title}</h3><p class="muted">${note}</p>
    <nav aria-label="重点地域を選択">${labels.join('')}</nav>
    <div class="area-spot"><strong>${name}</strong><a href="?view=${ai?'search':'aio'}&amp;area=${encodeURIComponent(area)}#area-focus">${name}の${other}を見る →</a></div>
    ${summary ? `<p>${ai ? '' : '検索地点別　'}${summary}</p>` : ''}
    <details class="area-topics"${params.has('area')?' open':''}><summary>${name}の重点${topics.length}テーマを確認</summary>
      <table aria-label="${name}の${title}"><thead><tr><th scope="col">テーマ</th>${headings.map(t=>'<th scope="col">'+escape(t)+'</th>').join('')}</tr></thead>
      <tbody>${lines.join('')}</tbody></table>
      ${ai ? '<p class="muted">質問とAIごとの最新の手動記録を使います。リンクのみ・社名のみの回答は引用に数えません。</p>' : ''}
    </details>
  </div>`;
}

export const areaStyles = `
.area-focus{scroll-margin-top:1rem;padding-top:.5rem;margin-bottom:1rem;border-bottom:1px solid var(--border);padding-bottom:1rem}
.area-focus nav{display:grid;grid-template-columns:repeat(8,minmax(0,1fr));gap:.45rem;padding-block:.65rem}
.area-focus nav a{display:flex;flex-direction:column;justify-content:center;align-items:center;gap:.18rem;font-size:.93rem;border:1px solid var(--border);border-radius:8px;text-decoration:none;color:var(--ink);background:var(--surface);padding:.6rem .12rem}
.area-focus nav a span{text-align:center;font-size:.875rem;color:var(--muted);font-variant-numeric:tabular-nums}
.area-focus nav a small{display:block;font-size:.8125rem}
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
@media(max-width:560px){.area-focus nav{gap:.28rem}.area-focus .area-topics{padding:0 .55rem}.area-topics :is(th,td){padding:.55rem .27rem;font-size:.875rem}.area-topics th:first-child{width:37%}.area-spot a{font-size:.875rem}}
`;