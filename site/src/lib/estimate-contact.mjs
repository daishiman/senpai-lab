import { formatDifference, formatRuns, yen, timeChange, assumption, taskName, concernName } from './estimate-review.mjs'
import { setupMonths } from './ai-estimate.mjs'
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
  const included = [
    '改善したい流れ：' + labels.join(' → '),
    flow.focus ? '特に手間がかかる工程：' + flow.focus + '．' + labels[flow.focus-1] : '',
    flow.concern ? '困っていること：' + concernName(flow) : '',
    '月' + formatRuns(flow.count) + '回',
    assumption(flow.method) + '：月' + timeChange(sum.minutes),
    includeCost ? '月額（AI利用料＋支援料）' + yen(sum.threshold.cost) + '。月の差額（' + (setupMonths + 1) + 'か月目から・時給換算）' + formatDifference(sum.threshold.balance) + '。' : '',
    includeCost && sum.effect ? '初期費用' + yen(data.options.setup) + '。半年の差額（準備' + setupMonths + 'か月込み）' + formatDifference(sum.effect.diff) + '。' : '',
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
