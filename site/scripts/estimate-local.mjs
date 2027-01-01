import { visibleEstimates } from '../../tools/admin-analytics/estimate-store.mjs'
import { taskName, concernName, isSample } from '../src/lib/estimate-review.mjs'
import { estimateFile as file, openEstimates as database, previewAdmin, submitEstimate } from '../../tools/admin-analytics/local-estimates.mjs'
import { createServer } from 'node:http'
import { realpathSync, readFileSync, statSync, existsSync } from 'node:fs'
import { join, sep, extname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { groups } from '../src/lib/ai-estimate.mjs'

process.umask(0o077)
const root = realpathSync(fileURLToPath(new URL('../dist', import.meta.url)))
const port = Number(process.env.ESTIMATE_PORT || 4388)
const host = '127.0.0.1'
const origin = 'http://' + host + ':' + port
// ローカルの集計を月次記録の列順で表示する。1回の試算を重複して数えない。
function summary() {
  if (!existsSync(file)) return console.log('保存した試算はまだありません。')
  const rows = visibleEstimates(database())
  const summary = new Map()
  const issues = new Map()
  const paths = new Map()
  const steps = new Map()
  const handoffs = new Map()
  const month = new Intl.DateTimeFormat('ja-JP', {timeZone:'Asia/Tokyo',year:'numeric',month:'2-digit'})
  const add = (table, key) => table.set(key,(table.get(key) || 0) + 1)
  let samples = 0
  for (const row of rows) {
    const data = JSON.parse(row.conditions)
    const {jobs, flow} = data
    const result = JSON.parse(row.result)
    const first = jobs[0]
    if (isSample(data)) { samples++; continue }
    const kind = flow?.method === 'measured' ? '自己申告の実測' : '仮の試算'
    const labels = jobs.map(taskName)
    const text = labels.join(' → ')
    const group = groups[first.task[0]] || 'その他'
    const key = month.format(row.created) + '  ' + kind + '  ' + (jobs.length > 1 ? '複数業務' : group)
    const item = summary.get(key) || {hours:[],noTime:0,noPrice:0}
    item.hours.push(result.hours)
    if (result.hours <= 0) item.noTime++
    if ((result.threshold?.balance ?? result.net) <= 0) item.noPrice++
    summary.set(key,item)
    add(paths,text)
    for (const label of new Set(labels)) add(steps,label)
    for (const pair of new Set(labels.slice(1).map((name,i)=>labels[i]+' → '+name))) add(handoffs,pair)
    if (flow?.focus || flow?.concern) add(issues,
      (flow.focus ? labels[flow.focus-1] : '工程未指定') + ' ／ ' + (concernName(flow) || '理由未指定'))
  }
  console.log('全期間の保存試算 ' + rows.length + '件。うち例と同じ手順・時間の参考値 ' + samples + '件を除外。件数は試算の回数です。')
  console.log('時間は月換算です。時給換算の差額は、実際の利益や導入成果とは区別します。')
  const report = [...summary].map(([key,{hours,noTime,noPrice}]) => {
    hours.sort((a,b)=>a-b)
    const n = hours.length
    const median = (hours[Math.floor(n/2)] + hours[Math.floor((n-1)/2)]) / 2
    return {月と分類:key, 試算数:n, 短縮なし:noTime, 単価低下なし:noPrice,
      単価低下なしの率:(100*noPrice/n).toFixed(1)+'%', 短縮時間の中央値:median.toFixed(2)}
  })
  if (report.length) console.table(report)
  for (const [label,table] of [['手間がかかる工程と理由',issues],['相談したい一連の流れ',paths],['連続する作業の組み合わせ',handoffs],['選ばれた作業',steps]]) {
    console.log('\n'+label)
    if (!table.size) console.log('該当する入力なし')
    for (const [key,count] of [...table].sort((a,b)=>b[1]-a[1]).slice(0,10)) console.log(count+'件  '+key)
  }
}

const mime = {'.html':'text/html; charset=utf-8','.css':'text/css','.js':'text/javascript','.svg':'image/svg+xml',
  '.webp':'image/webp','.avif':'image/avif','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg',
  '.woff2':'font/woff2','.woff':'font/woff','.ico':'image/x-icon','.json':'application/json','.txt':'text/plain','.xml':'application/xml'}

async function handle(req,res) {
  const end = (code, data) => { res.statusCode = code; res.end(data) }
  res.setHeader('Cache-Control','no-store')
  res.setHeader('X-Content-Type-Options','nosniff')
  res.setHeader('Content-Security-Policy',"connect-src 'self'; frame-ancestors 'none'; form-action 'self'")
  if (req.headers.host !== host + ':' + port) return end(403)
  const url = new URL(req.url, origin)
  if (url.origin !== origin) return end(403)
  if (req.url === '/api/ai-estimate') {
    if (req.headers.origin !== origin) return end(403)
    return end(await submitEstimate(req))
  }
  if (!['GET','HEAD'].includes(req.method)) return end(405)
  if (['/admin','/admin/','/admin/analytics','/admin/analytics/'].includes(url.pathname)) {
    if (req.headers.origin && req.headers.origin !== origin) return end(403)
    if (!url.searchParams.has('view')) url.searchParams.set('view','overview')
    if (url.searchParams.get('view') === 'insights') {
      url.searchParams.set('view','estimates')
      url.searchParams.set('tab','insights')
    }
    const response = await previewAdmin(url)
    res.writeHead(response.status, Object.fromEntries(response.headers))
    return res.end(req.method === 'HEAD' ? null : await response.text())
  }
  if (req.url === '/local-health') return end(200,'estimate-local')
  let path
  try {
    path = join(root, decodeURIComponent(new URL(req.url,origin).pathname))
    if (statSync(path).isDirectory()) path = join(path,'index.html')
    path = realpathSync(path)
  } catch { return end(404) }
  const type = mime[extname(path)]
  if (!type || !path.startsWith(root + sep) || !statSync(path).isFile()) return end(404)
  res.setHeader('Content-Type',type)
  end(200, req.method === 'GET' ? readFileSync(path) : undefined)
}

if (process.argv.includes('--summary')) summary()
else createServer((req,res) => {
  handle(req,res).catch(() => { res.writeHead(500); res.end() })
}).listen(port, host, () => console.log('AI業務試算を起動しました。' + origin + '/ai-cost/'))
