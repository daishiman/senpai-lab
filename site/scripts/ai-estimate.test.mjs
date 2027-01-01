import { handoff } from '../src/lib/estimate-contact.mjs'
import site from '../src/data/site.json' with {type:'json'}
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { workCalendar } from '../src/lib/working-days.mjs'
import { historyPage } from './estimate-history.mjs'
import { formatDifference, timeChange, stepTime, assumption, duration, isSample, inputReview, stepDescription } from '../src/lib/estimate-review.mjs'
import { estimate, reductionRates, projectedMinutes, exampleFrequency, workloadIssue, monthlyRuns, volumeFor, frequencyFromTotal, groups, tasksInGroup, flows, recovery, quoteExamples } from '../src/lib/ai-estimate.mjs'

const example = {
  people: 5, days: 20, wage: 3000, seats: 5, price: 5000,
  jobs: [{task: 'D06', count: 100, before: 20, after: 5}], options: null,
}

test('15分類・172の作業例と、分類だけの試算、その他の試算', () => {
  assert.equal(Object.keys(groups).length, 15)
  const ids = new Set()
  for (const id of Object.keys(groups)) {
    const tasks = tasksInGroup(id)
    assert.equal(tasks.length, ['M','N'].includes(id) ? 8 : 12)
    assert.equal(new Set(tasks.map(t=>t.label)).size,tasks.length)
    for (const task of tasks) {
      assert.equal(task.id[0], id)
      assert.ok(task.label && task.unit)
      ids.add(task.id)
    }
  }
  assert.equal(ids.size, 172)
  for (const task of [...ids, ...Object.keys(groups), 'other']) {
    const result = estimate({...example, jobs:[{...example.jobs[0], task}]})
    assert.deepEqual([result.hours, result.labor, result.monthlyAI, result.net, result.unitChange, result.breakEven],
      [25, 75000, 25000, 50000, 500, 34])
  }
})

test('複数業務でもAI契約は一度だけ加算し、短縮分だけの入力では単価差だけを示す', () => {
  const result = estimate({...example, seats:2, price:30000, jobs:[
    {task:'H', count:100, before:null, after:15}, {task:'other', count:10, before:10, after:4},
  ], options:{fee:0,tools:0,setup:0,months:6,percent:80}})
  assert.deepEqual([result.hours, result.net, result.oldUnit, result.newUnit, result.effect.diff], [26,18000,null,null,14400])
})

test('時間の増加・変化なし・未知の分類・過大件数・余分な項目を区別する', () => {
  const run = patch => estimate({...example, jobs:[{...example.jobs[0], ...patch}]})
  assert.equal(run({after:30}).hours, -1000/60)
  assert.equal(run({after:20}).breakEven,null)
  assert.equal(run({task:'未登録'}),null)
  assert.equal(run({count:1000000}),null)
  assert.equal(estimate({...example, company:'自由記述'}),null)
})


function daily(people) {
  const count = people*20
  // 旧版の保存済み条件（60分から30分）を固定し、初期例の変更と独立して検証する。
  return {...example, people, seats:people, jobs:flows.daily.steps.map(([task,before],i)=>({task,count,before,after:[15,8,4,3][i]})),
    flow:{fee:498000,count,method:'manual',focus:0,concern:''}}
}

test('40人・30人の日報は手順を一度ずつ足し、1回60分から30分の例で負担額を比較する', () => {
  for (const [people,cost,balance,limit] of [[40,698000,502000,18],[30,648000,252000,22]]) {
    const result = estimate(daily(people))
    assert.equal(result.volume, people*20)
    assert.equal(result.hours,people*10)
    assert.equal(result.oldMinutes,people*20*60)
    assert.equal(result.newMinutes,people*20*30)
    assert.equal(result.threshold.cost,cost)
    assert.equal(result.threshold.balance,balance)
    assert.equal(result.threshold.positiveMinutes,limit)
  }
})

test('境目、1分余分な短縮、1円高い時給、赤字、短縮ゼロを別々に判定する', () => {
  const x = recovery(800*30,800,3000,1200000)
  assert.deepEqual([x.balance,x.equalMinutes,x.positiveMinutes,x.equalWage,x.positiveWage],[0,30,31,3000,3001])
  assert.equal(recovery(800*31,800,3000,1200000).balance,40000)
  assert.equal(recovery(800*30,800,3001,1200000).balance,400)
  assert.equal(recovery(800*29,800,3000,1200000).balance,-40000)
  assert.equal(recovery(0,800,3000,1200000).equalWage,null)
})

test('毎月1回だけの工程、契約料、負担工程の選択、12工程の不正値', () => {
  const input = daily(40)
  input.jobs[0].count=1
  const sum = estimate(input)
  assert.equal(sum.volume,800)
  assert.equal(sum.minutes,12015)
  assert.equal(sum.monthlyAI,200000)
  assert.equal(estimate({...input,flow:{...input.flow,focus:5}}),null)
  assert.equal(estimate({...input,flow:{...input.flow,concern:'社名'}}),null)
  assert.equal(estimate({...input, jobs:[...input.jobs,...input.jobs,...input.jobs]}),null)
})

test('相談には順番と手間、困りごとを事前入力し、金額の共有は個別に選択する', () => {
  const data = daily(40)
  data.flow.focus = 3
  data.flow.concern = 'copy'
  const result = estimate(data)
  const base = site.contact.formUrl
  const draft = handoff(base, data, result)
  const target = new URL(draft.url)
  assert.equal(target.origin, 'https://docs.google.com')
  assert.ok(target.pathname.endsWith('/viewform'))
  assert.equal(new Set([...target.searchParams.keys()].filter(k=>k.startsWith('entry.'))).size,4)
  assert.ok([...target.searchParams.values()].includes(draft.included))
  assert.equal(draft.included.split(' → ').length,4)
  assert.match(draft.included,/月800回/)
  assert.match(draft.included,/月400時間/)
  assert.match(draft.included,/3．/)
  assert.doesNotMatch(draft.preview,/円|時給|@/)
  assert.match(handoff(base,data,result,true).included,/698,000円/)
  assert.equal(handoff("https://example.com/viewform",data,result),null)
})

test('確認に時間がかかるケースや成果率ゼロも赤字で表示し、実測値に仮の短縮率を混ぜない', () => {
  const data = daily(40)
  data.options = {fee:498000, tools:0, setup:0, percent:0, months:4.5}
  assert.equal(estimate(data).effect.diff,-4188000)
  data.options.percent = 80
  assert.equal(estimate(data).effect.diff,132000)
  data.flow.method = '50'
  assert.equal(estimate(data), null)
  data.flow.method = 'measured'
  data.jobs.forEach(job=>job.after=job.before+1)
  assert.equal(estimate(data).minutes,-3200)
  assert.equal(estimate(data).threshold.positiveWage,null)
})


test('見積もりは調査から修正・提出までを合算し、案件ごとの月間件数は1回だけ掛ける', () => {
  const {flow,...base} = daily(30)
  const jobs = flows.quote.steps.map(([task,before,after])=>({task,count:30,before,after}))
  const input = {...base,jobs, flow:{...flow,basis:'month',count:30},options:{
    fee:flow.fee,tools:0,setup:100000,percent:100,months:4}}
  const result = estimate(input)
  assert.deepEqual([result.oldMinutes,result.newMinutes,result.volume,result.hours],[5400,1350,30,67.5])
  assert.equal(result.effect.cost,648000*6+100000)
  assert.equal(result.effect.timeGain,270)
  jobs[0].count = 1
  assert.equal(estimate(input),null)
})

test('見積もりの3パターンは延べ実働分を足し、待ち時間は金額に含めない', () => {
  for (const [kind,example] of Object.entries(quoteExamples)) {
    const before = example.steps.reduce((total,step)=>total+step[1],0)
    const after = example.steps.reduce((total,step)=>total+step[2],0)
    const take = {reuse:[45,11.25], normal:[180,45], complex:[360,90]}
    assert.deepEqual([before,after],take[kind])
  }
})


test('土日と内閣府の休日を重複なく除いて月平均を求める', () => {
  assert.deepEqual(workCalendar(2026), {year:2026, weekdays:261, working:244, average:20})
  assert.deepEqual(workCalendar(2027), {year:2027, weekdays:261, working:245, average:20})
})

test('整数の稼働日数と旧版の小数日数で計算し、月間件数を二重に掛けない', () => {
  for (const days of [20, 20.33, 20.42, 22, 31]) {
    const data = daily(30)
    data.days = days
    data.flow.basis = 'day'
    const count = monthlyRuns(1, data.people, days)
    data.flow.count = count
    data.jobs.forEach(job => job.count = count)
    assert.equal(estimate(data).volume, count)
    assert.ok(Math.abs(estimate(data).hours - days*15) < 1e-8)
    data.flow.basis = 'month'
    data.flow.count = 15
    data.jobs.forEach(job => job.count = 15)
    assert.equal(estimate(data).hours, 7.5)
    data.flow.count = 15.5
    data.jobs.forEach(job => job.count = 15.5)
    assert.equal(estimate(data), null)
  }
  for (const days of [0, 20.333, 32, '20']) assert.equal(estimate({...daily(30), days}), null)
})

test('日次の平均回数と数日に1回の指定を月換算し、保存後も同じ頻度を復元する', () => {
  for (const [basis, frequency, total, hours] of [
    ['day', 0.5, 300, 150], ['day', 0.2, 120, 60], ['day', 0.025, 15, 7.5],
    ['day', 0.3333, 199.98, 99.99], ['interval', 3, 200, 100], ['interval', 5, 120, 60],
  ]) {
    const data = daily(30)
    data.flow.basis = basis
    const count = volumeFor(basis, frequency, data.people, data.days)
    data.flow.count = count
    data.jobs.forEach(job => job.count = count)
    assert.equal(count, total)
    const result = estimate(JSON.parse(JSON.stringify(data)))
    assert.equal(result.volume, total)
    assert.equal(result.hours, hours)
    assert.equal(frequencyFromTotal(basis, total, 30, 20), frequency)
    assert.equal(result.monthlyAI, 150000)
    const notes = inputReview(data).flat().join(' ')
    assert.ok(notes.includes(basis === 'day' ? '1人1日'+frequency+'回' : frequency+'稼働日に1回'))
  }
})

test('月平均が1件未満でも計算し、整数に直せない単位切替と不正な頻度を区別する', () => {
  const data = daily(1)
  data.days = 1
  const calculate = (basis, count) => {
    Object.assign(data.flow, {basis, count})
    data.jobs.forEach(job => job.count=count)
    return estimate(data)
  }
  assert.equal(calculate('day', 0.5).minutes,15)
  assert.equal(calculate('day', 0.0001).minutes,0.003)
  assert.equal(calculate('day', 0.0001).threshold.equalMinutes,calculate('day',1).threshold.equalMinutes*10000)
  assert.equal(calculate('interval', 1/3).minutes,10)
  assert.equal(frequencyFromTotal('day', 15,30,20),0.025)
  assert.equal(frequencyFromTotal('month', 0.5,1,1),null)
  for (const total of [0, -1, '1', NaN, Infinity, 0.00001, 0.12345, 10000001]) assert.equal(calculate('day', total),null)
  for (const total of [0, 1/366, 1/2.5, 2]) assert.equal(calculate('interval', total),null)
})

test('1件180分の業務を1人1日8回までとし、超過時は原因の時間と上限を返す', () => {
  const data = daily(30)
  data.flow.basis = 'day'
  for (const runs of [8, 9, 10]) {
    const count = monthlyRuns(runs, data.people, data.days)
    data.flow.count = count
    data.jobs = flows.quote.steps.map(([task,before,after])=>({task,count,before,after}))
    if (runs===8) {
      assert.equal(workloadIssue(data),null)
      assert.ok(estimate(data))
    } else {
      const problem = workloadIssue(data)
      assert.deepEqual([problem.field,problem.each,problem.max,problem.daily],['before',180,8,true])
      assert.equal(estimate(data),null)
    }
  }
  data.flow.count = 10000001
  assert.equal(workloadIssue(data).limit,'count')
})

test('日割りの平均回数と作業時間が小数でも、費用が釣り合う点を扱える', () => {
  const data = daily(30)
  data.days = 20.33
  data.flow.basis = 'day'
  const count = monthlyRuns(1,30,data.days)
  data.flow.count = count
  data.flow.fee = 764850
  data.jobs.forEach(job => job.count=count)
  const result = estimate(data)
  assert.equal(result.threshold.balance,0)
  assert.equal(result.threshold.positiveMinutes,31)
  assert.equal(result.threshold.positiveWage,3001)
  data.flow.count += 0.01
  data.jobs.forEach(job => job.count=data.flow.count)
  assert.equal(estimate(data),null)
})


test('月の時間は時間・分で示し、1時間への繰り上がりと1分未満を区別する', () => {
  assert.deepEqual([0,0.25,30,59.75,90,-4050].map(duration),
    ['0分','1分未満','30分','約1時間','1時間30分','67時間30分'])
})

test('30人の入力例を業務ごとの仮定で計算し、月の件数を下げた場合も差額をそのまま返す', () => {
  for (const [key,volume,hours] of [['daily',600,450],['meeting',360,607.5],['request',1200,675],['quote',360,810]]) {
    const data = daily(30)
    data.price=3000
    data.flow.method='75'
    const { basis, count } = exampleFrequency[key]
    data.flow.basis = basis
    data.flow.count = 30*count*(basis==='day'?data.days:1)
    data.jobs = flows[key].steps.map(([task,before,after])=>({task,count:data.flow.count,before,after}))
    data.options = {fee:data.flow.fee,tools:0,setup:0,percent:100,months:4}
    const result = estimate(data)
    assert.equal(result.volume,volume)
    assert.equal(result.hours,hours)
    assert.equal(result.threshold.cost,588000)
    assert.equal(result.threshold.balance,hours*3000-588000)
    assert.equal(result.effect.diff, hours*3000*4-588000*6)
    assert.ok(result.effect.diff>0)
    if (key==='daily') {
      data.price = 5000
      assert.equal(estimate(data).effect.diff,1512000)
    }
    if (key==='quote') {
      data.flow.count = 30
      data.jobs.forEach(job => job.count=30)
      assert.equal(estimate(data).threshold.balance,-385500)
    }
  }
})


test('自由入力は「その他」と分類内の任意の作業だけに許し、時間の計算には含めない', () => {
  const data = daily(30)
  data.jobs[0].task = 'other'
  data.jobs[1].task = 'N'
  data.flow.focus = 2
  data.flow.concern = 'other'
  const original = estimate(data)
  data.jobs[0].detail = '器具の確認'
  data.jobs[1].detail = '作業ごとの通知を設定する'
  data.flow.detail = '申し送りが重なる'
  assert.deepEqual(estimate(data),original)
  assert.match(stepDescription(data.jobs[0]),/器具の確認/)
  assert.match(JSON.stringify(inputReview(data)),/作業ごとの通知を設定する/)
  const draft = handoff(site.contact.formUrl,data,original)
  for (const value of ['器具の確認','作業ごとの通知を設定する','申し送りが重なる']) {
    assert.ok(draft.included.includes(value))
  }
  assert.ok(draft.preview.includes('アプリや今使っているシステムをつなぐ'))
  data.flow.concern = 'copy'
  assert.equal(estimate(data),null)
  data.flow.concern = 'other'
  data.flow.detail = '困'.repeat(161)
  assert.equal(estimate(data),null)
  data.flow.detail = '困'.repeat(160)
  data.jobs[0].detail = '作'.repeat(60)
  assert.ok(estimate(data))
  for (const value of ['作'.repeat(61), ' ', '入力\n改行', 1, null]) {
    data.jobs[0].detail=value
    assert.equal(estimate(data),null)
  }
  data.jobs[0].detail='点検'
  data.jobs[0].task='A01'
  assert.equal(estimate(data),null)
})


test('短縮が負・ゼロ・正のときに月額、準備を含む半年、任意の費用共有を同じ前提で比べる', () => {
  const input = daily(30)
  input.flow.basis = 'month'
  input.flow.count = 360
  input.flow.fee = 0
  input.flow.method = 'measured'
  input.price = 0
  input.options = {fee:0,tools:0,setup:0,months:4,percent:100}
  for (const [after,delta] of [[15,-90000],[10,0],[5,90000]]) {
    input.jobs = [{task:'D06',count:360,before:10,after}]
    const sum = estimate(input)
    assert.equal(sum.threshold.balance,delta)
    assert.equal(sum.effect.diff,4*delta)
    input.options.setup=100000
    const revised = estimate(input)
    assert.equal(revised.effect.diff,4*delta-100000)
    const base = site.contact.formUrl
    assert.ok(!handoff(base,input,revised).included.includes('初期費用'))
    const withCost = handoff(base,input,revised,true).included
    assert.ok(withCost.includes('初期費用100,000円'))
    assert.ok(withCost.includes((4*delta-100000).toLocaleString('ja-JP')+'円'))
    input.options.setup=0
  }
})

test('見積もり3種類の未編集例を履歴・集計で同じ参考例に分類する', () => {
  for (const item of Object.values(quoteExamples)) {
    const data = daily(30)
    data.jobs = item.steps.map(([task,before,after])=>({task,count:30,before,after}))
    assert.equal(isSample(data),true)
    data.flow.method='measured'
    assert.equal(isSample(data),false)
    data.flow.method='manual'
    data.jobs[0].before++
    assert.equal(isSample(data),false)
  }
})


test('全サンプルでAI導入後に人が手を動かす分数は今の4分の1。15秒刻みを保つ', () => {
  for (const sample of [...Object.values(flows), ...Object.values(quoteExamples)]) {
    for (const [,before,after] of sample.steps) assert.equal(before,after*4)
  }
  const input = daily(30)
  input.jobs = flows.daily.steps.map(([task,before,after])=>({task,before,after,count:600}))
  input.flow.method = '75'
  const sum = estimate(input)
  assert.deepEqual([sum.oldMinutes, sum.newMinutes, sum.minutes],[36000,9000,27000])
  assert.equal(isSample(input),true)
  assert.match(JSON.stringify(inputReview(input)),/4分の1/)
  input.flow.method = 'manual'
  assert.equal(estimate(input).hours,450)
  input.jobs[0].after=7.333
  assert.equal(estimate(input),null)
})

test('短縮率の選択・計算・履歴・相談に同じ条件と金額を表示する', () => {
  for (const [method,after] of [['25',15],['50',10],['75',5]]) {
    const data = {...example,flow:{method,basis:'month',fee:0,count:100,focus:0,concern:''}}
    assert.ok(reductionRates.includes(method))
    assert.equal(projectedMinutes(20, method), after)
    data.jobs = [{...example.jobs[0],after}]
    const sum = estimate(data)
    const form = handoff(site.contact.formUrl,data,sum,true).included
    const history = historyPage(new URL('https://example.org/?id=check'), [
      {id:'check',version:5,created:Date.UTC(2026,11,31),conditions:JSON.stringify(data),result:JSON.stringify(sum)}
    ])
    for (const field of [assumption(method),timeChange(sum.minutes),formatDifference(sum.threshold.balance)]) {
      assert.ok(form.includes(field),field)
      assert.ok(history.includes(field),field)
    }
    data.jobs[0].after += 0.25
    assert.equal(estimate(data),null)
  }
  for (const method of ['manual','measured', '99', 75, null]) assert.equal(projectedMinutes(20,method),null)
  assert.equal(projectedMinutes(null,'75'),null)
})

test('金額・作業時間の境界で符号と単位を保つ', () => {
  assert.deepEqual([-1.5,-0.5,-0.01,0,0.01,0.5,1.5].map(formatDifference),
    ['-2円','-1円','1円未満のマイナス','差なし','1円未満のプラス','＋1円','＋2円'])
  assert.deepEqual([0,0.001,1/60,0.25,0.5,1].map(stepTime), ['0分','1秒未満','1秒','15秒','30秒','1分'])
  assert.deepEqual([-1,0,1].map(timeChange),['1分増加','変化なし','1分短縮'])
})


test('同じ日報例でも、明示した短縮希望、変更した人数や頻度を参考例から外す', () => {
  const data = daily(30)
  data.flow.basis = 'day'
  data.flow.target = 0
  data.flow.method = '75'
  data.jobs = flows.daily.steps.map(([task,before,after]) => ({task,before,after,count:data.flow.count}))
  assert.equal(isSample(data), true)
  const sum = estimate(data)
  for (const n of [1,2,3,4]) {
    data.flow.target = n
    assert.equal(isSample(data), false)
    assert.deepEqual(estimate(data), sum)
    assert.match(JSON.stringify(inputReview(data)), /短縮したい作業/)
  }
  data.flow.target = 0
  data.people = 80
  assert.equal(isSample(data), false)
  data.people = 30
  data.flow.count = 1200
  data.jobs.forEach(job=>job.count=1200)
  assert.equal(isSample(data), false)
  data.flow.count = 600
  data.jobs.forEach(job=>job.count=600)
  data.flow.target = 3
  data.flow.focus = 1
  const row = {id:'check',created:Date.now(),conditions:JSON.stringify(data),result:JSON.stringify(estimate(data))}
  const insights = historyPage(new URL('https://example.org/?tab=insights'),[row])
  assert.match(insights,/target=B11/)
  assert.doesNotMatch(insights,/target=D06/)
  const html = historyPage(new URL('https://example.org/?target=B11&id=check'),[row])
  assert.match(html,/短縮したい作業/)
  assert.match(html,/target=B11&amp;id=check/)
})
