import { escape } from './charts.mjs';
import { regions, places } from './hyogo-areas.mjs';
import { providers, outcomes } from './regional-checks.mjs';

// 地域は検索語の先頭。実際に検索した端末の地点・前日の順位・保留を分ける。
export function priorityRegions(report) {
  if (!report?.day || !report.daily?.length || !Array.isArray(report.rows) || report.cities?.length !== 2) return [];
  const current = new Map(report.rows.filter(row => row.day === report.day).map(row => [row.term+' '+row.city, row]));
  const held = new Set((report.issues ?? []).filter(row => row.day === report.day).map(row => row.term+' '+row.city));
  return regions.map((name,index) => {
    const area = places[index];
    const prefix = area+' ';
    const topics = report.daily.filter(term => term.startsWith(prefix)).map(term => {
      const observations = report.cities.map(city => {
        const key=term+' '+city;
        return {row:current.get(key), held: !current.has(key) && held.has(key)};
      });
      return {topic:term.slice(prefix.length), observations};
    });
    const points = topics.flatMap(t => t.observations);
    const complete = topics.filter(t => t.observations.every(x => x.row)).length;
    const known = points.filter(x => x.row).length;
    const pending = points.filter(x => x.held).length;
    const single = known - 2 * complete;
    return { name, area, topics, known, pending, complete, single, missing:points.length-known-pending };
  });
}

function aiResult(item, ai) {
  if (!item) return { label:'質問未登録' };
  if (!ai.ready) return { label:'読込待ち' };
  const entries = Object.values(ai.saved.get(item.id) ?? {});
  const certain = entries.filter(r => r.outcome !== 'unclear');
  const cites = certain.filter(r => r.outcome==='cited');
  const label = cites.length ? cites.map(r=>providers.get(r.provider)).join('、') + 'で引用'
    : !certain.length ? (entries.length ? '判定保留' : '未記録')
    : certain.map(r=>outcomes.get(r.outcome)).filter((name,i,all)=>all.indexOf(name)===i).join('、');
  return {label, certain:certain.length, cited:cites.length, last:entries.map(r=>r.checked_on).sort().at(-1)};
}

function searchCell({row, held}) {
  if (!row) return held ? '<span class="area-warn">判定保留</span>' : '未確認';
  if (row.position) return '<strong>'+ escape(row.position) +'位</strong>';
  return row.depth ? '上位'+escape(row.depth)+'件に掲載なし' : '自然検索の結果なし';
}

export function areaPanel(report, params, ai=null) {
  const groups=priorityRegions(report).filter(g=>g.topics.length);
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
    const total=group.topics.length;
    const count=ai ? (ai.ready ? group.topics.filter(t=>t.result.certain).length+' / '+total : '読込待ち') : group.known+' / '+total*2;
    return `<a href="?view=${view}&amp;area=${encodeURIComponent(group.area)}#area-focus"${active===group?' aria-current="true"':''}><strong>${group.name}</strong><span>${count}</span></a>`;
  });
  const {name,area,topics,pending,missing}=active;
  const cited=topics.filter(t=>t.result?.cited).length;
  const checked=topics.filter(t=>t.result?.certain).length;
  const last=topics.map(t=>t.result?.last).filter(Boolean).sort().at(-1);
  const visible=topics.filter(t=>t.observations.some(obs=>obs.row?.position)).length;
  const title=ai?'AI回答での公式サイトの引用':'自社サイトのGoogle検索順位';
  const note=ai ? '各地域の数字は、手動で判定したテーマ数 / 対象テーマ数です。'
    : escape(report.day)+'　判定済み / 予定件数。明石と東京から、地域名を含む語で調べます。';
  const summary=ai ? (!ai.ready ? '手動記録を読み込めません。' :
    (checked ? `引用あり ${cited}テーマ　引用なし ${checked-cited}テーマ` : '未判定です。テーマを開いてAIの回答を記録してください。') +
    (last ? '　最終記録 '+escape(last) : '')) :
    `掲載あり ${visible}語　判定保留 ${pending}件　未確認 ${missing}件`;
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
    <p>${summary}</p>
    <details class="area-topics"${params.has('area')?' open':''}><summary>${name}の重点${topics.length}テーマを確認</summary>
      <table aria-label="${name}の${title}"><thead><tr><th scope="col">テーマ</th>${headings.map(t=>'<th scope="col">'+escape(t)+'</th>').join('')}</tr></thead>
      <tbody>${lines.join('')}</tbody></table>
      <p class="muted">${ai?'質問とAIごとの最新の手動記録を使います。リンクのみ・社名のみの回答は引用に数えません。':'掲載は明石・東京のいずれかで自社が確認できた語です。保留は取得済みの結果に含めません。'}</p>
    </details>
  </div>`;
}

export const areaStyles = `
.area-focus{scroll-margin-top:1rem;padding-top:.5rem;margin-bottom:1rem;border-bottom:1px solid var(--border);padding-bottom:1rem}
.area-focus nav{display:grid;grid-template-columns:repeat(8,minmax(0,1fr));gap:.45rem;padding-block:.65rem}
.area-focus nav a{display:flex;flex-direction:column;justify-content:center;align-items:center;gap:.18rem;font-size:.93rem;border:1px solid var(--border);border-radius:8px;text-decoration:none;color:var(--ink);background:var(--surface);padding:.6rem .12rem}
.area-focus nav a span{font-size:.875rem;color:var(--muted);font-variant-numeric:tabular-nums}
.area-focus nav a:hover{background:var(--alt);border-color:var(--accent)}
.area-focus [aria-current=true],.area-focus [aria-current=true]:hover{background:var(--accent);color:var(--on-accent);border-color:var(--accent)}
.area-focus [aria-current=true] span{color:inherit}
.area-spot{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:.5rem}
.area-spot strong{font-size:1.125rem}
.area-focus .area-topics>summary,.area-spot a,.area-topics a{font-weight:650;min-height:44px;line-height:1.5;padding-block:10px;cursor:pointer;color:var(--accent)}
.area-focus .area-topics{background:var(--alt);padding:0 1rem;border-radius:8px;margin:.65rem 0 0}
.area-focus .area-topics table{background:var(--surface);table-layout:fixed;width:100%;min-width:0;border-collapse:collapse;margin-bottom:.65rem}
.area-topics :is(th,td){border-bottom:1px solid var(--border);font-size:.9375rem;padding:.6rem;text-align:left;line-height:1.55;overflow-wrap:anywhere;vertical-align:middle}
.area-topics th:first-child{width:40%}.area-topics a{display:inline-flex;align-items:center}
.area-topics strong{color:var(--accent);font-size:1rem}.area-warn{color:var(--warning);font-weight:650}
@media(max-width:1150px){.area-focus nav{grid-template-columns:repeat(4,minmax(0,1fr))}}
@media(max-width:560px){.area-focus nav{gap:.28rem}.area-focus .area-topics{padding:0 .55rem}.area-topics :is(th,td){padding:.55rem .27rem;font-size:.875rem}.area-topics th:first-child{width:37%}.area-spot a{font-size:.875rem}}
`;