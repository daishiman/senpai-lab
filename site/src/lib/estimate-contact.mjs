import { formatRuns, duration, assumption, taskName, concernName } from './estimate-review.mjs'
import intake from '../data/estimate-contact.json' with {type:'json'}

// 事前入力は公開フォームの回答用IDを使う。編集用の質問IDは別なので混用しない。
const category = {A:2,B:1,C:2,D:0,E:0,F:4,G:2,H:1,I:3,J:3,K:6,L:0,N:7,Q:0}

export function handoff(base, data, sum, includeCost = false) {
  const {fields, path} = intake
  const url = new URL(base)
  if (url.origin !== 'https://docs.google.com' || url.pathname !== path) return null
  const { jobs, flow } = data
  const labels = jobs.map(taskName)
  const selected = new Set()
  for (const job of jobs) {
    const index = job.task==='G07' || job.task==='G12' ? 0 : category[job.task[0]]
    if (index !== undefined) selected.add(fields.tasks.choices[index])
  }
  if (jobs.some(job=>job.task.startsWith('Q'))) selected.add(fields.tasks.choices[4])
  if (jobs.length > 1) selected.add(fields.tasks.choices[3])
  if (!selected.size) selected.add(fields.tasks.choices[8])
  const items = [...selected]
  const format = n => n.toLocaleString('ja-JP',{maximumFractionDigits:2})
  const included = [
    '改善したい流れ：' + labels.join(' → '),
    flow.focus ? '特に手間がかかる工程：' + flow.focus + '．' + labels[flow.focus-1] : '',
    flow.concern ? '困っていること：' + concernName(flow) : '',
    '月' + formatRuns(flow.count) + '回',
    assumption(flow.method) + '：月' + duration(sum.minutes) + (sum.minutes>0 ? '短縮' : sum.minutes<0 ? '増加' : 'の差'),
    includeCost ? '月額（AI利用料＋支援料）' + format(sum.threshold.cost) + '円。時間の変化を時給換算した月の差額は' + format(Math.round(sum.threshold.balance)) + '円。' : '',
    includeCost && sum.effect ? '初期費用' + format(data.options.setup) + '円。準備2か月を含む半年の差額は' + format(Math.round(sum.effect.diff)) + '円。' : '',
  ].filter(Boolean).join('\n')
  const service = fields.services.choices[jobs.length > 1 ? 0 : 1]
  const intent = fields.intent.choices[3]
  url.searchParams.set('usp','pp_url')
  url.searchParams.set(fields.services.entry,service)
  url.searchParams.set(fields.intent.entry,intent)
  for (const label of items) url.searchParams.append(fields.tasks.entry,label)
  url.searchParams.set(fields.message.entry,included)
  const preview = included + '\n\n相談したい支援：' + service + '\n知りたいこと：' + intent + '\n対象の業務：' + items.join('、')
  return { url: url.href, preview, included }
}
