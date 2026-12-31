// ローカル試算専用。公開側のページや配信用ディレクトリには記録を置かない。
import { renderAdminShell } from '../../tools/admin-analytics/layout.mjs'
import { document as adminDocument } from '../../tools/admin-analytics/dashboard.mjs'
import { escape as esc } from '../../tools/admin-analytics/charts.mjs'
import { flows, quoteExamples } from '../src/lib/ai-estimate.mjs'
import { formatRuns, duration, stepTime, assumption, taskName, concernName, inputReview, isSample, stepDescription } from '../src/lib/estimate-review.mjs'

const format = new Intl.NumberFormat('ja-JP',{maximumFractionDigits:2})
const num = n => format.format(n)
const money = n => num(Math.round(n))+'円'
const stamp = new Intl.DateTimeFormat('ja-JP',{timeZone:'Asia/Tokyo',month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',year:'numeric'})
const route = '/admin/analytics/?view=estimates'
const sections = [
  {id:'estimates',group:'閲覧と相談',label:'試算履歴',title:'試算履歴'},
  {id:'insights',group:'閲覧と相談',label:'困りごとの集計',title:'困りごとの集計'},
]
const pageSize = 20

function record(row) {
  const data = JSON.parse(row.conditions)
  const sum = JSON.parse(row.result)
  const {flow,jobs} = data
  const labels = jobs.map(taskName)
  const template = Object.values(flows).find(item => item.steps.length===jobs.length &&
    item.steps.every(([code],i)=>code===jobs[i].task))
  const sample = isSample(data)
  const kind = sample ? '参考例' : flow?.method==='measured' ? '実測入力' : '試算'
  const quote = Object.values(quoteExamples).find(ex=>ex.steps.length===jobs.length &&
    ex.steps.every(([id],i)=>id===jobs[i].task))
  const label = (quote ? '見積もり' : template?.name) ?? (labels.length===1 ? labels[0] : labels[0]+' ほか'+(labels.length-1)+'工程')
  const input = flow?.focus ? labels[flow.focus-1] : ''
  const issue = concernName(flow)
  return {version:row.version, id:row.id,when:stamp.format(row.created),data,sum,labels,label,kind,input,issue}
}

// 旧版の増加分は旧履歴と同じ式で表示。記録済みの試算結果は書き換えない。
function rowDifference(item) {
  const {data,sum} = item
  return sum.effect.diff === undefined || (sum.labor < 0 && sum.effect.value === 0)
    ? sum.labor * data.options.months - sum.effect.cost : sum.effect.diff
}

function workSummary(item) {
  const {data} = item
  if (!data.flow?.basis || data.jobs.some(job=>job.before===null)) return ''
  const perRun = data.jobs.reduce((t,job)=>[t[0]+job.before,t[1]+job.after],[0,0])
  const mode = data.flow.method
  const suffix = mode==='75' ? '導入後は4分の1と仮定' : assumption(mode)
  return '<p class="time-basis">1回の手作業　<strong>'+stepTime(perRun[0])+' → '+stepTime(perRun[1])+
    '</strong>　<span>'+esc(suffix)+'</span></p>'
}

function details(item) {
  const {data, sum} = item
  const cost = sum.threshold?.cost ?? sum.monthlyAI + (data.options?.fee ?? 0)
  const difference = sum.threshold?.balance ?? sum.net - (data.options?.fee ?? 0)
  const rows = [
    ...inputReview(data),
    ['月の作業時間の変化',duration(sum.minutes)+(sum.hours<0?'増加':sum.hours>0?'短縮':'の差')],
    ['月額合計',money(cost)],
    ['時間の変化を時給換算した額',money(sum.labor)],
    ['月額を引いた差',money(difference)],
  ]
  if (sum.effect && data.options) {
    rows.push(['効果を数えた期間',num(data.options.months)+'か月分'],
      ['半年の費用合計',money(sum.effect.cost)],
      ['半年の時給換算額と費用の差',money(rowDifference(item))])
  }
  return `<section class="record" id="selected">
    <p><a href="${route}">← 履歴に戻る</a></p>
    <h2>${esc(item.label)}の入力内容</h2>
    <p>${esc(item.when)}　${esc(item.kind)}　${data.jobs.length}工程</p>
    ${workSummary(item)}
    ${item.version>=5 ? '<p class="muted">入力・指示・確認・修正など、人の作業時間を合計。AIの処理中は別の仕事ができるとし、待ち時間を除いています。</p>' : ''}
    <ol class="work-steps">${data.jobs.map(job=>`<li>${esc(stepDescription(job))} <small>月${formatRuns(job.count)}回</small></li>`).join('')}</ol>
    <dl>${rows.map(([k,v])=>`<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('')}</dl>
    <p class="muted">短縮時間を人件費で換算した目安です。残業代など、実際に減った支出は別途確認してください。</p>
  </section>`
}

function insights(records) {
  const tables = ['一番手間がかかる工程と理由','業務の流れ','前後に組み合わされる工程','よく選ばれる作業'].map(title=>({title,counts:new Map()}))
  const add = (index,label) => {
    const map = tables[index].counts
    map.set(label, (map.get(label) || 0)+1)
  }
  for (const {labels,input,issue} of records) {
    if (input || issue) add(0, (input || '工程未指定') + ' ／ ' + (issue || '理由未指定'))
    add(1,labels.join(' → '))
    for (const pair of new Set(labels.slice(1).map((job,i)=>labels[i]+' → '+job))) add(2,pair)
    for (const task of new Set(labels)) add(3,task)
  }
  return tables.map(({title,counts})=>`<section class="record"><h2>${title}</h2>${
    counts.size ? [...counts].sort((a,b)=>b[1]-a[1]).slice(0,10).map(([label,count])=>
      `<p class="rank"><span>${esc(label)}</span><strong>${num(count)}件</strong></p>`).join('') :
    '<p class="muted">該当する試算はありません。</p>'}</section>`).join('')
}

export function historyPage(url, rows) {
  const view = url.searchParams.get('view')==='insights' ? 'insights' : 'estimates'
  const records = rows.map(record)
  const id = url.searchParams.get('id')
  const selected = records.find(item=>item.id===id)
  const kinds = ['すべて','試算','実測入力','参考例']
  const filter = kinds.find(label=>label===url.searchParams.get('kind')) || kinds[0]
  const count = kind => kind===kinds[0] ? records.length : records.filter(item=>item.kind===kind).length
  const page = Math.max(1,Math.floor(Number(url.searchParams.get('page'))||1))
  const body = []
  const sampleSize = count('参考例')
  body.push(`<p class="core">過去90日　保存 ${num(records.length)}件　／　試算 ${count('試算')}件　／　実測入力 ${count('実測入力')}件　／　参考例 ${sampleSize}件</p>`)
  if (view==='insights') {
    body.push('<p>参考例を除いて集計します。同じ試算で同じ工程を選んでも1件として数えます。試算の回数と相談者数は異なります。</p>')
    body.push(insights(records.filter(item=>item.kind!=='参考例')))
  } else {
    if (id) body.push(selected ? details(selected) : '<p role="status">この記録が見つかりません。保存した端末と保存日をご確認ください。</p>')
    body.push('<h2>保存した試算</h2>')
    const list = records.filter(item=>filter===kinds[0] || item.kind===filter)
    body.push(`<nav class="filters" aria-label="種類">${kinds.map(kind=>
      `<a href="${route}&amp;kind=${encodeURIComponent(kind)}"${kind===filter?' aria-current="page"':''}>${kind} ${count(kind)}</a>`).join('')}</nav>`)
    const offset = (page - 1)*pageSize
    for (const item of list.slice(offset,offset+pageSize)) {
      const hours = item.sum.hours
      body.push(`<article class="record entry"><div class="info"><span>${esc(item.when)}　${item.kind}</span>
        <h3><a href="${route}&amp;id=${encodeURIComponent(item.id)}#selected">${esc(item.label)}の入力条件を見る →</a></h3>
        ${workSummary(item)}
        <p>${item.data.people}人・月${formatRuns(item.sum.volume)}回・${item.labels.length}工程　月${duration(item.sum.minutes)}${hours<0?'増加':hours>0?'短縮':'の差'}</p>
        ${item.input || item.issue ? '<p>'+esc([item.input,item.issue].filter(Boolean).join(' ／ '))+'</p>' : ''}
        </div></article>`)
    }
    if (!list.length) body.push('<p>まだ保存した試算がありません。試算ページで保存を選び「試算結果を見る」を押すと、ここに記録されます。</p>')
    const link = n => route+'&amp;kind='+encodeURIComponent(filter)+'&amp;page='+n
    body.push(`<p>${page>1?'<a href="'+link(page-1)+'">← 前の20件</a>　':''}${offset+pageSize<list.length?'<a href="'+link(page+1)+'">次の20件 →</a>':''}</p>`)
  }
  body.push('<p class="muted">日時は日本時間。例と同じ工程・分数で困りごとの指定がない記録は参考例です。実測入力は利用者が実際に測ったと回答した試算です。</p>')
  const shell = renderAdminShell({view, sections, heading:sections.find(section=>section.id===view).title,
    description:'このパソコンに保存した試算のみを表示しています。公開サイトの相談履歴とは別管理です。',
    modeHtml:'<a href="/ai-cost/">試算ページを開く →</a>',body:'<div class="admin-history">'+body.join('')+'</div>'})
  return adminDocument('業務改善の試算履歴',shell,true).replace('</style>', `
.admin-history .filters {display:flex;flex-wrap:wrap;gap:.45rem;margin:1rem 0}
.admin-history .filters a {display:inline-flex;align-items:center;justify-content:center;padding:.42rem .92rem;border:1px solid var(--border);min-height:42px;border-radius:24px;text-decoration:none;font-weight:600}
.admin-history .filters a[aria-current=page] {background:var(--accent);border-color:var(--accent);color:var(--on-accent)}
.admin-history .record {display:block;margin:1.15rem 0;padding:clamp(1rem,2vw,1.5rem);border:1px solid var(--border);border-radius:14px;background:var(--surface);overflow-wrap:anywhere}
.admin-history .record h3 {margin:.65rem 0;font-size:1.1rem}
.admin-history .record ol {margin:1.25rem 0;padding-left:1.5rem}
.admin-history .record li {padding-block:.36rem}
.admin-history .record small {display:inline-block;color:var(--muted)}
.admin-history .record dl {margin:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,19rem),1fr));gap:.45rem 1.5rem}
.admin-history .record dl div {border-bottom:1px solid var(--border);padding:.3rem .25rem .55rem}
.admin-history .record dt,.admin-history .entry span,.admin-history .muted {font-size:.9rem;color:var(--muted)}
.admin-history .record dd {margin:.16rem 0;font-size:1.04rem;font-weight:600}
.admin-history .rank {display:flex;justify-content:space-between;align-items:baseline;gap:1rem;border-bottom:1px solid var(--border);padding:.64rem 0}
.admin-history .rank strong {flex:none;color:var(--accent)}
.admin-history .record p {margin-block:.4rem}
.admin-history #selected {border-top:3px solid var(--accent);scroll-margin-top:6rem}
.admin-history .time-basis {display:flex;flex-wrap:wrap;align-items:baseline;gap:.4rem;font-size:.95rem}
.admin-history .time-basis strong {color:var(--accent);font-size:1.1rem}
.admin-history .time-basis span {color:var(--muted);font-size:.86rem}
.admin-history .core {margin:1rem 0}
</style>`)
}
