import { sampleMethod, reductionLabels, frequencyFromTotal, tasks, concerns, flows, quoteExamples, exampleFrequency, volumeFor } from './ai-estimate.mjs'

const decimals = new Intl.NumberFormat('ja-JP', {maximumFractionDigits:2})
export const format = n => decimals.format(n)
export const formatRuns = n => n.toLocaleString('ja-JP', {maximumFractionDigits:4})
export const yen = n => format(n) + '円'
export const wholeYen = n => yen(Math.round(n))

export function formatDifference(amount) {
  if (amount === 0) return '差なし'
  if (Math.abs(amount) < 0.5) return amount > 0 ? '1円未満のプラス' : '1円未満のマイナス'
  return (amount > 0 ? '＋' : '-') + wholeYen(Math.abs(amount))
}

// 表示だけ分単位に丸め、金額の計算は元の分数で行う。
export function duration(minutes) {
  const value = Math.abs(minutes)
  if (value > 0 && value < 1) return '1分未満'
  const rounded = Math.round(value)
  const hours = Math.floor(rounded / 60)
  const rest = rounded % 60
  return (rounded === value ? '' : '約') + (hours ? format(hours)+'時間' : '') +
    (rest || !hours ? rest+'分' : '')
}

export function taskName(job) {
  return job.detail || tasks[job.task] || '作業未指定'
}

export function concernName(flow) {
  return flow?.detail || concerns[flow?.concern] || ''
}

// 旧版の参考例は保存時の分数のまま履歴と集計から区別する。
const priorExamples = [
  [flows.daily,[15,8,4,3]], [flows.meeting,[12,20,20,6,7]], [flows.request,[3,4,7,4,4,3]],
  [quoteExamples.reuse,[4,4,2,4,4,3,2,4,3]], [quoteExamples.normal,[10,20,10,10,20,20,9,5,8,8]],
  [quoteExamples.complex,[20,35,20,20,45,45,15,10,15,15]],
]

function matchExample(jobs) {
  return priorExamples.some(([example,old]) => {
    const {steps} = example
    if (steps.length !== jobs.length) return false
    const matches = (job,i) => job.task===steps[i][0] && job.before===steps[i][1]
    return jobs.every(matches) && (jobs.every((job,i)=>job.after===steps[i][2]) ||
      jobs.every((job,i)=>job.after===old[i]))
  })
}

export function stepTime(m) {
  const total = Math.round(Math.abs(m)*60)
  if (!total && m) return '1秒未満'
  const seconds = total%60
  const minutes = Math.floor(total/60)
  return (minutes || !seconds ? format(minutes)+'分' : '') + (seconds ? seconds+'秒' : '')
}

export function assumption(method = 'manual') {
  if (method === 'measured') return '実測値（導入前後の1回あたりの時間）'
  if (method === 'manual') return '手入力（1回あたりの作業時間または短縮分）'
  if (Object.hasOwn(reductionLabels, method)) {
    return '手作業を導入前の' + reductionLabels[method] + 'と仮定（' + method + '％短縮）'
  }
  return '入力時の前提を確認してください'
}

export const changeLabel = minutes => minutes < 0 ? '増加時間' : minutes > 0 ? '短縮時間' : '時間差'

export function timeChange(minutes) {
  if (minutes === 0) return '変化なし'
  return duration(minutes) + (minutes < 0 ? '増加' : '短縮')
}

export function isSample({jobs,flow,people,days,wage,seats,price,options}) {
  const first = jobs[0]
  const original = jobs.length===1 && first.task==='D06' && first.count===100 && first.before===20 &&
    first.after===5 && people===5 && days===20 && wage===3000 && seats===5 && price===5000 && !options
  if (flow?.target || flow?.focus || flow?.concern || flow?.method==='measured') return false
  // 旧版の分類を保ち、新しい画面で人数や頻度を自社用に変えた試算を拾う。
  if (flow && Object.hasOwn(flow,'target')) {
    const key = Object.keys(flows).find(key => flows[key].steps[0][0] === first.task)
    const example = exampleFrequency[key]
    if (!example || flow.method !== sampleMethod || people !== 30 || flow.basis !== example.basis ||
        flow.count !== volumeFor(example.basis, example.count, people, days)) return false
  }
  return original || matchExample(jobs)
}

// 入力した条件のみを返す。保存時点の計算結果は再計算せず、そのまま別に表示する。
export function inputReview(input) {
  const { people,days,wage,price,seats,jobs,flow,options } = input
  const count = flow?.count ?? jobs.reduce((sum,item) => sum+item.count,0)
  const method = flow?.method ?? 'manual'
  const notes = [
    ['計算のもと', assumption(method)],
    ['作業する人数と稼働日数', format(people)+'人・月'+format(days)+'日'],
    ['チーム全体の月間件数', formatRuns(count)+'件'],
    ...(flow?.basis ? [['入力した回数',flow.basis==='interval'
      ? '1人が'+format(frequencyFromTotal('interval',count,people,days))+'稼働日に1回'
      : flow.basis==='day' ? '1人1日'+formatRuns(count/(people*days))+'回' : '全員で月'+format(count)+'回']] : []),
    ['時給の目安', yen(wage)],
    ['AI利用料', yen(price)+' × '+format(seats)+'人／月'],
    ['月の支援料', yen(flow?.fee ?? options?.fee ?? 0)],
    ['初期費用', yen(options?.setup ?? 0)],
  ]
  if (options?.tools) notes.push(['その他の月額',yen(options.tools)])
  if (flow?.target) notes.push(['短縮したい作業',flow.target+'．'+taskName(jobs[flow.target-1])])
  if (flow?.focus) notes.push(['一番手間がかかる工程',flow.focus+'．'+taskName(jobs[flow.focus-1])])
  if (flow?.concern) notes.push(['困りごと',concernName(flow)])
  return notes
}

export function stepDuration(job) {
  return job.before == null ? stepTime(job.after)+'短縮' : stepTime(job.before)+' → '+stepTime(job.after)
}

export function stepDescription(job) {
  return taskName(job)+'　'+stepDuration(job)
}
