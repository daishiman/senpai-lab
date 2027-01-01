import catalog from '../data/estimate-jobs.json' with { type: 'json' }

// 管理画面の実働差と期間比較は、人数や対象業務を集計する前後に同じ順で適用する。
// 管理画面では関数単体をオフライン原稿にも埋め込むため、外側の変数に依存させない。
export function taskMinutes(count, before, after, extra) {
  return (before - after) * count - extra
}

export function comparePeriod(hours, hourly, percent, months, fee, tools, setup) {
  const cost = (fee + tools) * trialMonths + setup
  const timeGain = hours * months
  // 活用率は空いた時間だけに適用し、増えた作業は全額を負担に含める。
  const value = timeGain * hourly * (timeGain < 0 ? 1 : percent / 100)
  const monthlyHoursGoal = months && hourly && percent ? cost / (hourly * percent / 100 * months) : null
  return { cost, timeGain, value, diff: value - cost, monthlyHoursGoal }
}

export const groups = Object.fromEntries(catalog.map(([id, group]) => [id[0], group]))
export const tasks = {
  ...groups,
  ...Object.fromEntries(catalog.map(([id, , label]) => [id, label])),
  other: 'その他',
}

export function tasksInGroup(group) {
  return catalog.filter(([id]) => id[0] === group)
    .map(([id, , label, unit]) => ({id, label, unit}))
}

export const subscriptions = [3000, 5000, 15000, 30000]
export const version = 5

// 各工程は全員分の延べ人分。返答を待つ時間は除外し、人の確認を導入後にも含める。
export const quoteRoles = ['営業','営業','営業','調達','調達','積算','積算','営業','承認','営業']
export const sampleMethod = '75'
export const reductionLabels = { '25':'4分の3', '50':'半分', '75':'4分の1' }
export const reductionRates = Object.keys(reductionLabels)
export const trialMonths = 6
export const setupMonths = 2
export const activeMonths = trialMonths - setupMonths

// 入力欄の見込み、見積もりの内訳、保存時の再検算は同じ分数を使う。
export function projectedMinutes(before, method) {
  if (!reductionRates.includes(method) || typeof before !== 'number') return null
  return before * (100 - Number(method)) / 100
}

// サンプルは全工程で人の手がかかる時間を導入前の1/4とする。
/** @param {(string|number)[][]} steps */
function sampleSteps(steps) {
  return steps.map(([id,before]) => {
    const minutes = Number(before)
    const after = projectedMinutes(minutes,sampleMethod)
    if (after === null) throw new TypeError('見本の短縮率を確認してください')
    return [String(id), minutes, after]
  })
}
/** @param {number[]} before */
function quoteSteps(before) {
  return sampleSteps(quoteRoles.map((_,i)=>['Q'+String(i+1).padStart(2,'0'),before[i]])
    .filter(([,minutes])=>Number(minutes)>0))
}
export const quoteExamples = {
  reuse: {
    note:'前回と同じ仕様で、数量や納期だけを変更。単価表と前回の見積もりを使い、仕入先への再照会は省きます。',
    steps:quoteSteps([5,5,5,5,0,5,5,5,5,5]),
  },
  normal: {
    note:'新規案件で、仕様書と過去の類似案件を調べ、仕入先1社に照会。提出前に1回の差し戻しを見込みます。',
    steps:quoteSteps([15,25,20,15,25,30,10,15,10,15]),
  },
  complex: {
    note:'個別仕様で、複数の図面や仕入先の回答を比較。外注費の積算と、仕様変更による再計算を含みます。',
    steps:quoteSteps([30,45,45,30,60,60,20,25,20,25]),
  },
}
// 頻度は実績と区別するための入力例。月単位の例は担当者ごとに別の案件を数える。
export const exampleFrequency = {
  daily: { basis: 'day', count: 1 },
  meeting: { basis: 'month', count: 12 },
  request: { basis: 'day', count: 2 },
  quote: { basis: 'month', count: 12 },
}

export const flows = {
  daily: { name: '日報', steps: sampleSteps([['D06',30],['G07',10],['B11',15],['K05',5]]) },
  meeting: { name: '会議', steps: sampleSteps([['D12',45],['D01',45],['G12',25],['D10',10],['K03',10]]) },
  request: { name: '問い合わせ', steps: sampleSteps([['C02',5],['A03',10],['A04',10],['F01',10],['G10',5],['K10',5]]) },
  quote: { name: '見積もり', steps: quoteExamples.normal.steps },
}
export const concerns = {
  copy: '同じ内容を何度も入力する',
  find: '資料を探すのに時間がかかる',
  draft: '文章や資料を作るのに時間がかかる',
  check: '確認や手直しが多い',
  miss: '間違いや対応漏れが起きる',
  delay: '連絡や引き継ぎで仕事が止まる',
  other: 'その他',
}
export const maxSteps = 10
export const detailLimits = { task: 60, concern: 160 }

// 「その他」を選んだ項目にだけ、任意の補足を1行保存できる。旧記録は補足なしで扱う。
function allowDetail(item, key, keys) {
  if (!Object.hasOwn(item,'detail')) return true
  const text = item.detail
  const custom = item[key] === 'other' || (key==='task' && Object.hasOwn(groups,item.task))
  if (!custom || typeof text !== 'string' || !text || text.trim() !== text ||
      text.length > detailLimits[key] || /[\p{Cc}\p{Zl}\p{Zp}]/u.test(text)) return false
  keys.push('detail')
  return true
}

// 同じ入力をブラウザーとローカル保存処理の両方で検証する。補足は金額や時間の計算には使わない。
const exact = (value, keys) => value !== null && typeof value === 'object' && !Array.isArray(value)
  && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key))
const integer = (n, min, max) => Number.isSafeInteger(n) && n >= min && n <= max
const amount = n => integer(n, 0, 100000000)

// 1人1日の平均は小数4桁、旧版の稼働日数は小数2桁まで。月平均を整数に丸めない。
export function monthlyRuns(perDay, people, days) {
  return Number((perDay * people * days).toFixed(6))
}

export function volumeFor(basis, count, people, days) {
  if (basis === 'day') return monthlyRuns(count, people, days)
  if (basis === 'interval') return people * days / count
  return count
}

// 保存するのは全員の月間回数。単位を戻せるときだけ入力値を復元する。
export function frequencyFromTotal(basis, total, people, days) {
  if (typeof total !== 'number' || !(total > 0 && total <= 10000000)) return null
  if (basis === 'month') return Number.isInteger(total) ? total : null
  if (basis !== 'day' && basis !== 'interval') return null
  const personDays = people * days
  const value = basis === 'interval' ? Math.round(personDays / total) : Number((total / personDays).toFixed(4))
  if (basis === 'interval' && !integer(value, 1, 365)) return null
  return value > 0 && volumeFor(basis, value, people, days) === total ? value : null
}

export function timeLimit(people, days, oldMinutes, newMinutes) {
  const capacity = monthlyRuns(1440, people, days)
  const requested = Math.max(oldMinutes, newMinutes)
  if (requested <= capacity + Number.EPSILON * capacity * 10) return null
  return { capacity, requested, field: oldMinutes >= newMinutes ? 'before' : 'after' }
}

// 画面で件数と時間のどちらを見直すとよいかを示す。入力の数値検査後にのみ呼ぶ。
export function workloadIssue(data) {
  const {people, days, flow, jobs} = data
  const cap = monthlyRuns(1440, people, days)
  if (flow.count > 10000000) return { limit: 'count', max: 10000000 }
  const perJob = jobs.reduce((acc, job) => {
    acc.before += job.before ?? job.after
    acc.after += job.before === null ? 0 : job.after
    return acc
  }, {before:0, after:0})
  const error = timeLimit(people, days, perJob.before*flow.count, perJob.after*flow.count)
  if (!error) return null
  const daily = flow.basis==='day'
  const each = perJob[error.field]
  const maximum = daily ? Math.floor(1440 * 10000 / each) / 10000 : Math.floor(cap / each)
  return { ...error, limit:'time', each, max:maximum, daily }
}

export function estimate(input) {
  const keys = ['people','days','wage','seats','price','jobs','options']
  // 手順ごとに件数を合算していた旧形式の記録も再計算できるようにする。
  const flow = input?.flow
  if (!exact(input, flow ? [...keys,'flow'] : keys)) return null
  const { people, days, wage, seats, price, jobs, options } = input
  if (!integer(people, 1, 10000) || !(typeof days === 'number' && days >= 1 && days <= 31 && Math.round(days*100)/100 === days) || !integer(wage, 1, 100000)
      || !integer(seats, 0, people) || !integer(price, 0, 1000000)
      || !Array.isArray(jobs) || jobs.length < 1 || jobs.length > maxSteps) return null
  const flowKeys = ['fee','count','focus','concern','method']
  if (flow && Object.hasOwn(flow,'target')) {
    flowKeys.push('target')
    if (!integer(flow.target, 0, jobs.length)) return null
  }
  if (flow && Object.hasOwn(flow,'basis')) {
    flowKeys.push('basis')
    if (typeof flow.basis !== 'string') return null
  }
  if (flow && (!allowDetail(flow, 'concern', flowKeys) || !exact(flow, flowKeys) ||
      !amount(flow.fee) || (options !== null && flow.fee !== options?.fee) ||
      frequencyFromTotal(flow.basis ?? 'month', flow.count, people, days) === null || !integer(flow.focus, 0, jobs.length) ||
      (flow.concern !== '' && !Object.hasOwn(concerns, flow.concern)) || typeof flow.concern !== 'string' ||
      ![...reductionRates,'manual','measured'].includes(flow.method))) return null
  if (options !== null && (!exact(options, ['percent','fee','tools','setup','months'])
      || !integer(options.percent, 0, 100) || ![options.fee, options.tools, options.setup].every(amount)
      || typeof options.months !== 'number' || !integer(options.months * 10, 0, trialMonths * 10))) return null

  let oldMinutes = 0, newMinutes = 0, volume = 0
  const preset = reductionRates.includes(flow?.method)
  const items = []
  for (const job of jobs) {
    const jobKeys = ['task','count','before','after']
    if (!job || !allowDetail(job,'task',jobKeys) || !exact(job, jobKeys) || typeof job.task !== 'string'
        || !Object.hasOwn(tasks, job.task) || !(flow?.basis ? job.count === flow.count : integer(job.count, 1, 10000000))
        || !(job.before === null || integer(job.before, 1, 1440)) || typeof job.after !== 'number' ||
        (preset
          ? job.after !== projectedMinutes(job.before, flow.method)
          : !integer(job.after*4, 0, 1440*4)) ||
        (flow?.method === 'measured' && job.before === null) ||
        (job.before === null && job.after < 1)) return null
    // 前後の差だけを知っている場合は、差分だけを加え、1件あたりの絶対額は出さない。
    const direct = job.before === null
    const before = direct ? job.after : job.before
    const after = direct ? 0 : job.after
    const minutes = taskMinutes(job.count, before, after, 0)
    items.push({ minutes, value: minutes * wage / 60 })
    oldMinutes += before * job.count
    newMinutes += after * job.count
    volume += job.count
  }
  // 日報100件を4段階で処理するときも、分母は日報100件。各段階の作業時間は各々の発生件数で計算。
  if (flow) volume = flow.count
  if (timeLimit(people,days,oldMinutes,newMinutes)) return null
  // 小数の月間件数と15秒刻みの時間を掛けた後で浮動小数の誤差を除く。
  const minutes = Number((oldMinutes - newMinutes).toFixed(8))
  const hours = minutes / 60
  const labor = hours * wage
  const monthlyAI = seats * price
  const net = labor - monthlyAI
  const monthly = monthlyAI + (options?.fee ?? flow?.fee ?? 0) + (options?.tools ?? 0)
  const unitChange = net / volume
  const threshold = recovery(minutes, volume, wage, monthly - (options?.tools ?? 0))
  const comparable = jobs.every(job => job.before !== null)
  const effect = options ? comparePeriod(hours, wage, options.percent, options.months, options.fee, monthlyAI + options.tools, options.setup) : null
  const totalCosts = effect?.cost ?? monthly * trialMonths
  const usable = options?.months ?? trialMonths
  const unitValue = labor / volume * (options?.percent ?? 100) / 100
  const breakEven = usable > 0 && unitValue > 0 ? Math.ceil(Math.round(totalCosts / (usable * unitValue) * 1e8) / 1e8) : null
  return {
    threshold, oldMinutes, newMinutes, minutes, hours, labor, monthlyAI, net, volume, items, unitChange,
    oldUnit: comparable ? oldMinutes * wage / 60 / volume : null,
    newUnit: comparable ? (newMinutes * wage / 60 + monthlyAI) / volume : null,
    effect, monthly, breakEven,
  }
}

// 単位を円・分・回にそろえ、ちょうど一致する場合と1分単位で費用を超える場合を分ける。
export function recovery(minutes, volume, wage, cost) {
  const timeValue = Number((minutes * wage).toFixed(8))
  const target = cost * 60
  const perMinute = Number((volume * wage).toFixed(8))
  const firstPositive = (value, rate) => Math.floor(value / rate) + 1
  return {
    cost,
    balance: (timeValue - target) / 60,
    equalMinutes: target / perMinute,
    positiveMinutes: firstPositive(target, perMinute),
    equalWage: minutes > 0 ? target / minutes : null,
    positiveWage: minutes > 0 ? firstPositive(target, minutes) : null,
    equalPrice: cost / volume,
    minCount: minutes > 0 ? firstPositive(target * volume, timeValue) : null,
  }
}
