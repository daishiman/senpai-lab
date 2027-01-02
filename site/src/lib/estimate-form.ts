import { workCalendar } from './working-days.mjs'
import { formatDifference, duration as time, taskName, inputReview, formatRuns,
  format as fmt, wholeYen as yen, yen as unitYen, stepTime as seconds, assumption, timeChange, changeLabel } from './estimate-review.mjs'
import { handoff } from './estimate-contact.mjs'
import { playCount } from './count-number'
import { activeMonths, trialMonths, setupMonths, projectedMinutes, exampleFrequency, volumeFor, frequencyFromTotal, workloadIssue, estimate, tasksInGroup, tasks, version, sampleMethod, flows, quoteExamples, quoteRoles, maxSteps } from './ai-estimate.mjs'

const panel = document.querySelector<HTMLElement>('#estimator')!
const get = <T extends HTMLElement = HTMLElement>(selector: string) => panel.querySelector<T>(selector)!
const input = (name: string, scope: ParentNode = panel) => scope.querySelector<HTMLInputElement>('[name="' + name + '"]')!
const number = (name: string, scope?: ParentNode) => Number(input(name, scope).value)
const choose = (selection: string, other: string) => input(selection).value === 'custom' ? number(other) : number(selection)
const form = get<HTMLFormElement>('#work-input')
const more = get<HTMLDetailsElement>('#extended')
const calc = get<HTMLButtonElement>('#calculate')
const add = get<HTMLButtonElement>('#add-job')
const jobs = get('#jobs')
const template = get<HTMLTemplateElement>('#job-template')
const warning = get('#issue')
const status = get('#status')
const answer = get('#result')
const jobsList = () => Array.from(jobs.querySelectorAll<HTMLElement>('.job'))
const subscribers = input('seats')
let customSeats: string | null = null
const save = input('save')
// 管理画面へのリンクは、このパソコンで動かす専用ローカル版だけに出す。
const localMode = location.hostname === '127.0.0.1' || location.hostname === 'localhost'
let generation = 0

let touched = false
let dirty = false
let submitted = false
let monthlyExample = 0
const checkedFields = new WeakSet<HTMLInputElement>()
let quoteEdited = false
let lastQuote = 'normal'
const priority = get<HTMLSelectElement>('select[name=target]')
const focus = get<HTMLSelectElement>('select[name=focus]')
const method = input('method')
const planField = get<HTMLSelectElement>('select[name=plan]')
const templates = Array.from(form.querySelectorAll<HTMLButtonElement>('[data-preset]'))
function toggleDetail(field: HTMLInputElement, visible: boolean) {
  field.disabled = !visible
  field.closest('label')!.hidden = !visible
}

function detailValue(field: HTMLInputElement) {
  const detail = field.disabled ? '' : field.value.replace(/[\p{Cc}\p{Zl}\p{Zp}]/gu,' ').trim()
  return detail ? {detail} : {}
}

function jobSelection(card: HTMLElement) {
  const choice = input('task',card).value
  return {
    task: (choice === 'custom' ? input('group',card).value : choice) as keyof typeof tasks,
    ...detailValue(input('task-detail',card)),
  }
}

const taskLabel = (card: HTMLElement) => taskName(jobSelection(card))
let countBasis = 'day'
const monthlyCount = () => volumeFor(countBasis, number('count'), number('people'), number('days'))
const countLabel = () => countBasis === 'day' ? '1人1日の回数' :
  countBasis === 'interval' ? '1回あたりの稼働日数' : '全員の月合計'

function setCountBasis(basis: string) {
  countBasis = basis
  const daily = basis === 'day'
  const interval = basis === 'interval'
  const field = input('count')
  field.inputMode = daily ? 'decimal' : 'numeric'
  field.step = daily ? '0.0001' : '1'
  field.min = field.step
  field.max = interval ? '365' : '10000000'
  get('.count-label').textContent = countLabel()
  get('#count-unit').textContent = interval ? '日' : '回'
  get('#count-guide').innerText = daily
    ? '2日に1回なら0.5、週5日勤務で週1回なら0.2。'
    : interval ? '3日に1回なら3、週5日勤務で週1回なら5。'
    : '全員の月合計を入力。人数・日数は掛けません。'
}

function updateChoices(card: HTMLElement, selected = '') {
  const group = input('group',card).value
  const select = card.querySelector<HTMLSelectElement>('select[name=task]')!
  const choices = tasksInGroup(group).map(({id, label}) => new Option(label, id))
  select.replaceChildren(new Option(choices.length ? 'この分類だけで試算する' : tasks.other, group), ...choices)
  if (choices.length) select.add(new Option('その他（作業名を入力）','custom'))
  select.closest('label')!.hidden = !choices.length
  if (selected) select.value = selected
  const field = input('task-detail',card)
  const draft = field.dataset
  if (draft.group) draft['saved'+draft.group.toUpperCase()] = field.value
  draft.group = group
  field.value = draft['saved'+group.toUpperCase()] ?? ''
  toggleDetail(field,group==='other')
}

function setExpanded(card: HTMLElement, expanded: boolean) {
  card.querySelector<HTMLElement>('.job-options')!.hidden = !expanded
  card.querySelector('.task-title')!.setAttribute('aria-expanded', String(expanded))
}

function exampleStep([task,before,after]: (string|number)[]) {
  return createStep(String(task),Number(before),Number(after))
}

function createStep(task: string, before?: number, after?: number) {
  const card = template.content.firstElementChild!.cloneNode(true) as HTMLElement
  if (before === undefined) card.dataset.new = 'true'
  input('group', card).value = task === 'other' ? task : task[0]
  updateChoices(card, task)
  input('before',card).value = before === undefined ? '' : String(before)
  input('after',card).value = after === undefined ? '' : String(after)
  setExpanded(card, task === 'other')
  return card
}

const stepToggle = get<HTMLButtonElement>('#expand-steps')
const inputs = get('#step-inputs')
function expandSteps(open:boolean) {
  inputs.hidden = !open
  stepToggle.setAttribute('aria-expanded', String(open))
  stepToggle.textContent = open ? '工程の入力欄を閉じる' : '工程と時間を調整（' + jobsList().length + '工程）'
}
stepToggle.addEventListener('click',()=>expandSteps(Boolean(inputs.hidden)))
form.addEventListener('invalid',event=>{
  const target = event.target as HTMLElement
  if (target.closest('#step-inputs')) expandSteps(true)
  if (target === input('setup')) more.open = true
}, true)

function preset(id: string) {
  submitted = false
  const flow = flows[id as keyof typeof flows]
  get('#quote-settings').hidden = id !== 'quote'
  input('quote-type').value = 'normal'
  quoteEdited = false
  lastQuote = 'normal'
  for (const btn of templates) btn.setAttribute('aria-pressed', String(btn.dataset.preset === id))
  jobs.replaceChildren(...(flow ? flow.steps.map(exampleStep) : [createStep('other')]))
  stepToggle.hidden = id!=='quote'
  expandSteps(id!=='quote')
  const scope = get('#scope-note')
  const examples:Record<string,string> = {
    meeting:'1時間の会議後、文字起こしから議事録の確認、期限・担当の整理まで。会議時間は除きます。',
    request:'履歴・商品条件の確認から返信、引き継ぎまで。不要な工程は外せます。',
    quote:'時間は1件あたりの全員の合計です。',
  }
  scope.hidden = !examples[id]
  scope.innerText = examples[id] || ''
  const frequency = exampleFrequency[id as keyof typeof exampleFrequency] ?? {basis:'day',count:1}
  const monthly = frequency.basis === 'month'
  input('basis').value = frequency.basis
  setCountBasis(frequency.basis)
  input('count').value = String(frequency.count)
  monthlyExample = monthly ? frequency.count : 0
  input('concern').value = ''
  input('concern-detail').value = ''
  toggleDetail(input('concern-detail'), false)
  focus.replaceChildren()
  method.value = flow ? sampleMethod : 'manual'
  get('#example-note').innerText = flow
    ? flow.name + 'の例。\n作業名を押すと変更できます。'
    : '作業を順に追加してください。\n現場作業は記録・確認など短縮できる部分だけを入力。'
}

function updateExample() {
  const quote = get('#quote-settings')
  if (quote.hidden) return
  const cards = jobsList()
  const example = quoteExamples[input('quote-type').value as keyof typeof quoteExamples]
  get('#quote-assumptions').textContent = '想定した案件：' + example.note
  const report = get('#role-totals')
  report.replaceChildren()
  if (cards.some(card=>card.querySelector('.step-time input:invalid'))) {
    get('#example-note').innerText = '全工程の時間を入れると合計が出ます。'
    return
  }
  const totals = new Map<string,number[]>()
  cards.forEach(card => {
    const task = input('task',card).value
    const role = task.startsWith('Q') ? quoteRoles[Number(task.slice(1))-1] : ''
    const label = role || '追加作業'
    const work = totals.get(label) ?? [0,0]
    work[0] += number('before',card)
    work[1] += number('after',card)
    totals.set(label,work)
  })
  const perEstimate = (m:number) => m < 60 ? seconds(m) : Math.floor(m/60)+'時間'+(m%60 ? seconds(m%60) : '')
  const comparable = !cards.some(card=>input('direct',card).checked && method.value==='manual')
  const total = [0,0]
  for (const [role,[before,after]] of totals) {
    const next = projectedMinutes(before,method.value) ?? after
    total[0] += before
    total[1] += next
    const el = document.createElement('p')
    el.textContent = role + '　' + seconds(before) + ' → ' + seconds(next)
    if (comparable) report.append(el)
  }
  get('#example-note').innerText = comparable ?
    '1件の延べ時間　' + perEstimate(total[0]) + ' → ' + perEstimate(total[1]) :
    '短縮分のみの工程があります。月の変化をご確認ください。'
}

function updateJob(card: HTMLElement, index: number, length: number) {
  const label = taskLabel(card)
  const task = input('task',card).value
  const role = task.startsWith('Q') ? quoteRoles[Number(task.slice(1))-1] : ''
  card.querySelector('.job-number')!.textContent = String(index + 1)
  card.querySelector('.task-title')!.textContent = role ? role+'｜'+label : label
  const action = (selector: string, title: string, disable: boolean) => {
    const btn = card.querySelector<HTMLButtonElement>(selector)!
    btn.setAttribute('aria-label', (index + 1) + '番目の「' + label + '」を' + title)
    btn.disabled = disable
  }
  action('[data-move="-1"]','前へ',index === 0)
  action('[data-move="1"]','後ろへ',index === length - 1)
  action('.remove','外す',length === 1)
  const direct = input('direct',card)
  const before = input('before',card)
  direct.closest('label')!.hidden = method.value !== 'manual'
  const short = direct.checked && method.value === 'manual'
  const after = input('after',card)
  // 導入後の時間・短縮分・実測値は別の入力。切り替えた時に別の意味で使い回さない。
  const previousMode = card.dataset.timeMode || 'manual'
  const nextMode = method.value==='measured' ? 'measured' : short ? 'direct' : 'manual'
  if (previousMode !== nextMode) {
    card.dataset[previousMode+'After'] = after.value
    after.value = card.dataset[nextMode+'After'] ?? ''
    if (previousMode==='measured' || nextMode==='measured') {
      const prior = previousMode==='measured' ? 'measuredBefore' : 'manualBefore'
      const next = nextMode==='measured' ? 'measuredBefore' : 'manualBefore'
      card.dataset[prior] = before.value
      before.value = card.dataset[next] ?? ''
    }
    card.dataset.timeMode = nextMode
    if (after.value==='') card.dataset.new = 'true'
  }
  before.disabled = short
  before.closest('label')!.hidden = short
  const projected = projectedMinutes(Number(before.value),method.value)
  const ratio = projected !== null
  after.disabled = ratio
  after.closest('label')!.hidden = ratio
  after.min = short ? '1' : '0'
  after.step = '0.25'
  card.querySelector('.before-label')!.textContent = '導入前'
  card.querySelector('.after-label')!.textContent = short ? '短縮分' : 'AI導入後'
  const preview = card.querySelector<HTMLElement>('.time-preview')!
  preview.hidden = !ratio
  preview.textContent = before.value && projected !== null ? '導入後：' + seconds(projected) : ''
}

function paidSeats() {
  return input('subscription').value==='0' ? 0 : number('seats')
}

function values() {
  const total = monthlyCount()
  const mode = method.value
  const fee = choose('plan','fee')
  return {
    people: number('people'), days: number('days'), wage: number('wage'),
    seats: paidSeats(), price: choose('subscription','price'),
    flow: { basis: input('basis').value, fee, count: total, target: Number(priority.value), focus: Number(focus.value), concern: input('concern').value, ...detailValue(input('concern-detail')), method: mode },
    jobs: jobsList().map(card => ({
      ...jobSelection(card),
      before: input('direct',card).checked && mode==='manual' ? null : number('before',card),
      after: projectedMinutes(number('before',card),mode) ?? number('after',card),
      count: total,
    })),
    options: {
      fee, tools: 0, setup: number('setup'),
      percent: 100, months: activeMonths,
    },
  }
}

function monthlyTimeLabel(minutes: number) {
  return minutes === 0 ? '月の作業時間は変化なし' : '月の' + changeLabel(minutes)
}

function refresh() {
  generation++
  get('#save-next').textContent = ''
  // 表示中の結果に付けた保存の同意を、条件を変えた次の試算へ持ち越さない。
  if (!answer.hidden) save.checked = false
  answer.hidden = true
  get('#hint').hidden = false
  get('#result').parentElement!.scrollTop = 0
  get('#consult-link').removeAttribute('href')
  get('#contact-preview').textContent = ''
  const prior = panel.querySelector<HTMLTextAreaElement>('#brief textarea')
  if (prior) prior.value = ''
  const guide = get('#team-count-guide')
  guide.hidden = countBasis !== 'month' || !monthlyExample
  if (!guide.hidden) {
    guide.innerText = '1人あたり月' + monthlyExample + '件で自動計算。\n全員の月合計を直接入力できます。'
    if (input('people').validity.valid) input('count').value = String(number('people')*monthlyExample)
  }
  const count = monthlyCount()
  const volume = get('[data-volume]')
  volume.hidden = countBasis === 'month' || !['count','days','people'].every(key => input(key).validity.valid)
  const team = fmt(number('people'))+'人 × '+fmt(number('days'))+'日'
  const formula = countBasis === 'interval' ? team+' ÷ '+fmt(number('count'))+'日' :
    formatRuns(number('count'))+'回 × '+team
  volume.textContent = volume.hidden ? '' : formula+' ＝ 月平均'+formatRuns(count)+'回'
  const manual = input('subscription').value === 'custom'
  get('#manual-price').hidden = !manual
  input('price').disabled = !manual
  const free = input('subscription').value === '0'
  const same = input('same')
  get('#same-seats').hidden = free
  get('#seat-label').textContent = '全員（' + number('people') + '人）が有料で使う'
  // 手入力した有料人数は「全員」を一時的に選んでも復元する。
  subscribers.value = same.checked || customSeats === null ? input('people').value : customSeats
  subscribers.disabled = free || same.checked
  subscribers.max = input('people').value
  get('#manual-seats').hidden = subscribers.disabled
  get('#seat-help').innerText = 'AI利用料は月' + yen(choose('subscription','price') * paidSeats()) + '。\n同じ契約は全工程で1回だけ計上します。'
  const customFee = input('plan').value === 'custom'
  get('#manual-fee').hidden = !customFee
  input('fee').disabled = !customFee
  const cards = jobsList()
  const names = cards.map(taskLabel)
  if (!stepToggle.hidden && inputs.hidden) expandSteps(false)
  cards.forEach((card, i) => updateJob(card,i,cards.length))
  // 工程の順番が変わっても、選んだカードを基準に番号を付け直す。
  const labels = JSON.stringify(names)
  for (const field of [priority, focus]) {
    if (!field.options.length || field.dataset.labels !== labels) {
      field.dataset.labels = labels
      field.replaceChildren(new Option('まだ決まっていない','0'),
        ...names.map((title,i) => new Option((i+1)+'．'+title,String(i+1))))
    }
    const selected = cards.findIndex(card => card.hasAttribute('data-'+field.name))
    field.value = String(selected+1)
  }
  add.hidden = cards.length >= maxSteps
  get('#flow-label').textContent = names.join(' → ')
  updateExample()
  const data = values()
  const firstIssue = showIssues(data,cards)
  const seen = new Map<string,number>()
  const repeated = new Set<number>()
  cards.forEach((card,i)=>{
    const {task,detail} = jobSelection(card)
    if (task==='other' && !detail) return
    const key = taskName({task,detail}).normalize('NFKC').replace(/\s/g,'').toLowerCase()
    const earlier = seen.get(key)
    if (earlier) {
      repeated.add(earlier)
      repeated.add(i+1)
    } else seen.set(key,i+1)
  })
  const duplicate = get('#repeat-note')
  duplicate.hidden = !repeated.size
  duplicate.innerText = repeated.size ? '工程' + Array.from(repeated).sort((a,b)=>a-b).join('・') +
    'は同じ作業名です。重複分は除いてください。' : ''
  const result = !firstIssue && !form.querySelector('input:invalid') ? estimate(data) : null
  get('#half-note').innerText = result?.effect ?
    '半年の費用（初期費用込み）　' + yen(result.effect.cost) : ''
  const known = data.jobs.every(job=>job.before!==null)
  if (get('#quote-settings').hidden) {
    const press = templates.find(btn=>btn.getAttribute('aria-pressed')==='true')?.dataset.preset
    if (press==='meeting' || press==='request') {
      get('#example-note').innerText = (press==='meeting'?'会議後の実働':'問い合わせ1件の合計') +
        (result && known ? '　'+seconds(result.oldMinutes/count)+' → '+seconds(result.newMinutes/count) : 'の例')
    }
  }
  get('#sample-caption').innerText = data.people+'人・月'+formatRuns(count)+'回・'+cards.length+'工程・時給'+yen(data.wage)
  get('#flow-time').textContent = result && known ?
    '月合計　'+time(result.oldMinutes)+' → '+ time(result.newMinutes) : ''
  get('#live-title').closest('p')!.hidden = !result
  get('#sample-caption').hidden = !result
  get('#hint h2').textContent = result ? '時間と費用の試算' : firstIssue ? '入力内容の確認' : '作業時間を入力してください'
  get('#live-title').textContent = monthlyTimeLabel(result?.minutes ?? 0)
  get('#live-time').textContent = result ? time(result.minutes) : '—'
  get('#live-cost').textContent = result && known ? '1回あたり　' + seconds(result.oldMinutes/count) + ' → ' + seconds(result.newMinutes/count) : ''
  const preview = get('#live-threshold')
  if (result) explainThreshold(data,result,preview)
  else preview.replaceChildren()
}
// 項目単体のエラーと、複数の値の組み合わせで生じる矛盾を同じ表示に集める。
type Mark = { field: HTMLInputElement, title: string, detail: string }
const liveAlert = get('#input-alert')
const marks = new Map<HTMLInputElement, Mark>()
const fields: Record<string, string> = {
  people:'作業する人数', days:'月の稼働日数', wage:'時給の目安',
  price:'AI利用料（1人あたりの月額）', seats:'有料で使う人数',
  fee:'毎月の支援料', setup:'初期費用',
}

function reviewValues(data: Params, cards: HTMLElement[]) {
  const countField = input('count')
  const daily = data.flow.basis==='day'
  const countName = countLabel()
  const clear = () => {
    for (const field of marks.keys()) {
      field.removeAttribute('aria-invalid')
      if (field.name==='days') field.setAttribute('aria-describedby','days-guide')
      else if (field.name==='count') field.setAttribute('aria-describedby','count-guide')
      else field.removeAttribute('aria-describedby')
      field.closest('label')?.classList.remove('has-issue')
    }
    marks.clear()
    form.querySelectorAll('.field-message').forEach(node=>node.remove())
    get('#frequency').classList.remove('check-count')
  }
  clear()
  const mark = (field: HTMLInputElement, title: string, detail: string) => {
    if (!marks.has(field)) marks.set(field, {field,title,detail})
  }
  for (const field of form.querySelectorAll<HTMLInputElement>('input[type=number]')) {
    if (!field.willValidate || field.validity.valid) continue
    if (!submitted && field.validity.valueMissing && !field.validity.badInput &&
        !checkedFields.has(field) && field.closest('.job[data-new]')) continue
    const job = field.closest<HTMLElement>('.job')
    const order = job ? '手順' + (cards.indexOf(job)+1) + '「'+taskLabel(job)+'」' : ''
    const taskTime = job && (field.name === 'before' ? '導入前' : job.querySelector('.after-label')!.textContent)
    const name = job ? order + 'の' + taskTime : field.name==='count' ? countName : fields[field.name] ?? '数値'
    const min = Number(field.min), max = Number(field.max)
    const reason = field.validity.badInput ? '数字を入力してください。' :
      field.validity.valueMissing && field.name==='count' ? countName+'を入力してください。' :
      field.name==='count' && daily ? '0.0001〜1,000万回（小数第4位まで）で入力してください。' :
      field.validity.valueMissing ? '入力してください。' :
      field.validity.rangeOverflow && field.name==='seats' ? '作業する人数（'+fmt(max)+'人）以下にしてください。' :
      field.name==='after' ? fmt(min)+'〜'+fmt(max)+'分、15秒（0.25分）刻みで入力してください。' :
      field.name==='days' ? '1〜31の整数で稼働日数を入力してください。' :
      fmt(min)+'〜'+fmt(max)+'の整数を入力してください。'
    mark(field,name,reason)
  }
  if (marks.size) return [...marks.values()].some(({field})=>field.validity.valueMissing || field.validity.badInput)
    ? '入力が必要な欄があります' : '数字の範囲を確認してください'

  if (form.querySelector('input:invalid')) return ''
  const limit = workloadIssue(data)
  if (!limit) return ''
  if (!('each' in limit)) {
    mark(countField,countName,'月の合計が1,000万回以内になるように、数え方と回数を確認してください。')
    return '月の合計が1,000万回を超えています'
  }
  const {each,requested,capacity,max} = limit
  const role = limit.field==='before' ? '導入前' : 'AI導入後'
  const per = daily ? '1人1日'+formatRuns(number('count'))+'回 × '+fmt(each)+'分 ＝ '+time(number('count')*each) : 'チーム全体で月'+formatRuns(data.flow.count)+'回 × '+fmt(each)+'分'
  const over = max > 0 ? 'この作業時間での上限は'+(daily ? '1人1日' : '全員で月')+formatRuns(max)+'回です。' : '1回の合計時間と、同じ作業を二度数えていないかを確認してください。'
  if (countBasis !== 'interval') mark(countField,countName,over)
  if (daily) {
    mark(input('basis'),'数え方','全員分の月間回数を入れた場合は「全員の月合計」を選んでください。')
  }
  if (countBasis === 'month') {
    mark(input('people'),'作業する人数','実際にこの作業を担当する人数を確認してください。')
    mark(input('days'),'月の稼働日数','この業務を行う日数を確認してください。')
  }
  if (countBasis === 'interval') mark(countField,countName,'1回あたりの作業時間と、何日ごとに行うかを確認してください。')
  const total = daily ? '1人あたりの作業が1日24時間を超えています' : '月の作業時間が人数と稼働日数の上限を超えています'
  const message = role+'の作業は'+per+'。' + (daily ? '' :
    '月'+time(requested)+'で、'+fmt(data.people)+'人・月'+fmt(data.days)+'日で使える上限の'+time(capacity)+'を超えます。')
  const current = cards.map(card => {
    const direct = input('before',card).disabled
    const field = input(direct ? 'after' : limit.field,card)
    return {field, value: direct && limit.field==='after' ? 0 : Number(field.value)}
  })
  const longest = current.reduce((left, right)=>left.value>=right.value ? left : right)
  const i = current.indexOf(longest)
  const stage = cards[i]
  const part = longest.field.name==='before' ? '導入前' : stage.querySelector('.after-label')!.textContent
  // 複数の分数の合計に原因があり得るので、特定の工程が誤りとは決めつけない。
  const target = longest.field
  if (max===0) mark(longest.field,'手順'+(i+1)+'の'+part,'時間単位と分単位を確認してください。')
  return {total, message, target}
}

function focusIssue(field: HTMLInputElement | HTMLButtonElement) {
  const step = field.closest<HTMLElement>('.job')
  if (step) {
    expandSteps(true)
    if (field.closest('.job-options')) setExpanded(step,true)
  }
  if (field.closest('#extended')) more.open = true
  field.focus({preventScroll:true})
  field.scrollIntoView({block:'center',behavior:'instant'})
}

function showIssues(data: Params, cards: HTMLElement[]) {
  const issue = reviewValues(data,cards)
  const errors = Array.from(marks.values())
  const header = typeof issue === 'string' ? issue : issue.total
  const message = typeof issue === 'string' ? '' : issue.message
  const targets = errors.map(({field,title,detail})=>({title,field,detail}))
  if (typeof issue !== 'string' && !marks.has(issue.target)) {
    targets.push({title:'1回にかかる分数',field:issue.target,detail:'各工程の分数と重複を確認してください。'})
  }
  errors.forEach(({field,detail},i)=>{
    const label = field.closest('label')!
    const note = document.createElement('span')
    note.className = 'field-message'
    note.id = 'estimate-issue-' + i
    note.textContent = detail
    field.setAttribute('aria-invalid','true')
    field.setAttribute('aria-describedby',note.id + (field.name==='days' ? ' days-guide' : field.name==='count' ? ' count-guide' : ''))
    label.classList.add('has-issue')
    label.append(note)
  })
  get('#frequency').classList.toggle('check-count', typeof issue !== 'string')
  function fill(host: HTMLElement, full: boolean) {
    host.replaceChildren()
    if (!header) return
    const heading = document.createElement('strong')
    heading.textContent = header
    host.append(heading)
    if (message) {
      const content = document.createElement('p')
      content.textContent = message
      host.append(content)
    }
    for (const {field,title,detail} of targets) {
      const button = document.createElement('button')
      button.type='button'
      button.className='issue-link'
      button.textContent = title + (full ? '：'+detail : '')
      button.addEventListener('click',()=>focusIssue(field))
      host.append(button)
    }
  }
  fill(liveAlert, true)
  fill(warning, false)
  liveAlert.hidden = !header
  get('#hint').classList.toggle('review-required',!!header)
  if (header && inputs.hidden && errors.some(({field})=>field.closest('.job'))) expandSteps(true)
  return errors[0]?.field
}

const costDirection = (v: number) => v === 0 ? '変化なし' : unitYen(Math.abs(v)) + (v > 0 ? ' 低下' : ' 上昇')
type Params = ReturnType<typeof values>
type Totals = NonNullable<ReturnType<typeof estimate>>

// 目安を入力し直したときに同じ時間上限を超えるケースを除く。
function withinCapacity(data: Params, sum: Totals) {
  const minutes = Math.max(sum.oldMinutes,sum.newMinutes) / sum.volume
  return (count: number) => minutes * count <= data.people * data.days * 1440
}

function appendStat(parent: HTMLElement, label: string, value: string) {
  const row = document.createElement('div')
  row.className = 'stat'
  const amount = document.createElement('b')
  amount.textContent = value
  row.append(label, amount)
  parent.append(row)
}

function explainThreshold(data: Params, sum: Totals, output: HTMLElement) {
  const info = sum.threshold
  const show = (label: string, value: string) => appendStat(output, label, value)
  const perRun = sum.minutes / sum.volume
  const gross = sum.labor
  const heading = document.createElement('h3')
  heading.textContent = '費用と差額'
  output.replaceChildren(heading)
  show('月額費用', yen(info.cost))
  show('月の差額（' + (setupMonths + 1) + 'か月目から）', formatDifference(info.balance))
  if (sum.effect) {
    show('半年の総費用', yen(sum.effect.cost))
    show('半年の差額', formatDifference(sum.effect.diff))
  }
  const note = document.createElement('p')
  note.className = 'caption'
  note.innerText = '差額 ＝ 時間差 × 時給 − 費用' +
    (sum.effect ? `\n最初の${setupMonths}か月は準備期間です。\n半年の費用には月額${trialMonths}か月分と初期費用を含めます。` : '') +
    '\n実際の節約額は、残業代や外注費がどれだけ減ったかで確認します。'
  output.append(note)

  const details = document.createElement('details')
  const summary = document.createElement('summary')
  summary.textContent = '月額の内訳と必要な短縮時間'
  details.append(summary)
  output.append(details)
  output = details
  show('AI利用料', yen(sum.monthlyAI))
  // どのサービスの料金で計算したかを、結果だけを見ても分かるようにする。
  const planName = planField.selectedOptions[0]?.dataset.name
  show('支援料' + (planName ? `（${planName}）` : ''), yen(info.cost - sum.monthlyAI))
  show('時間差 × 時給', yen(gross))
  show('月額と釣り合う短縮時間', '1回 約' + seconds(info.equalMinutes))
  const available = sum.oldUnit === null ? Infinity : sum.oldMinutes / sum.volume
  if (info.cost > 0 && info.positiveMinutes <= available) {
    show('プラスに必要な短縮時間', '1回 '+fmt(info.positiveMinutes)+'分以上')
  }

  const guide = document.createElement('p')
  guide.className = 'caption'
  if (perRun <= 0) {
    guide.textContent = perRun < 0 ? '1回あたり'+seconds(perRun)+'増加。回数に応じて負担も増えます。' :
      '1回の作業時間は変わりません。'
  } else {
    const gap = perRun - info.equalMinutes
    guide.textContent = '1回あたり' + seconds(perRun) + '短縮。' +
      (info.balance === 0 ? '時間の価値と月額が釣り合います。' :
        info.balance > 0 ? '必要な短縮時間を約' + seconds(gap) + '上回ります。' :
        info.equalMinutes > available ? '今の回数では全工程を0分にしても月額に届きません。' :
        'あと平均' + seconds(gap) + 'の短縮で費用と釣り合います。')
  }
  const feasible = withinCapacity(data,sum)
  if (info.balance < 0 && info.minCount !== null) {
    guide.textContent += feasible(info.minCount)
      ? '全員で月' + fmt(info.minCount) + '回から月の差額がプラスです。'
      : '今の人数と稼働日数では、回数を増やしても月額に届きません。'
  }
  guide.innerText = (guide.textContent ?? '').replace(/。(?!$)/g, '。\n')
  output.append(guide)

  show('全員の月間回数',formatRuns(data.flow.count)+'回')
  show('1回あたりの費用',unitYen(info.equalPrice))
  if (gross > 0 && info.cost > 0) show('費用回収に必要な活用率', (info.cost > gross ? '100%超' : fmt(Math.ceil(1000*info.cost/gross)/10)+'%'))
  if (info.equalWage !== null && info.positiveWage !== null) {
    show('費用と釣り合う時給', '約'+unitYen(info.equalWage))
    show('差額がプラスになる時給', yen(info.positiveWage)+'以上')
    if (info.minCount !== null && info.balance >= 0 && feasible(info.minCount)) show('差額がプラスになる回数', '月'+fmt(info.minCount)+'回以上')
  }
}

function render(data: Params, sum: Totals) {
  const output = get('#figures')
  output.replaceChildren()
  function line(tag: string, content: string, style = '') {
    const el = document.createElement(tag)
    el.textContent = content
    el.className = style
    output.append(el)
  }
  const stat = (label: string, value: string, parent = output) => appendStat(parent, label, value)
  get<HTMLDetailsElement>('#input-review').open = false
  const review = get('#input-summary')
  review.replaceChildren()
  for (const [label, value] of inputReview(data)) appendStat(review, label, value)
  const { minutes, monthlyAI, volume, items, oldUnit, newUnit, effect } = sum
  const { options, people, days } = data
  const { flow } = data
  line('p', people + '人で月' + formatRuns(volume) + '回・' + data.jobs.length + '工程','caption')
  line('p', assumption(flow.method), 'caption')
  line('p', monthlyTimeLabel(minutes),'lead')
  line('strong', time(minutes), minutes < 0 ? 'huge loss' : 'huge')
  // 時間が短くなる結果だけ、0から積み上げて見せる（data/emphasis-motion.tsのresult）。増える結果は動かさない。
  if (minutes >= 1 && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
    const answer = output.lastElementChild!
    const answerNumber = document.createElement('span')
    const value = document.createElement('span')
    const display = document.createElement('span')
    answerNumber.dataset.countTo = String(minutes)
    value.dataset.countValue = ''
    value.textContent = answer.textContent
    display.dataset.countDisplay = ''
    display.ariaHidden = 'true'
    answerNumber.append(value, display)
    answer.replaceChildren(answerNumber)
    const about = Number.isInteger(minutes) ? '' : '約'
    playCount(answerNumber, { from: 0, to: Math.round(minutes), step: minutes < 60 ? 1 : minutes < 600 ? 5 : 60, format: value => about + time(value) })
  }
  line('p', '1人1日平均 ' + seconds(minutes / people / days) + (minutes > 0 ? '短縮' : minutes < 0 ? '増加' : 'の差'))
  if (oldUnit !== null) stat('月の合計時間',time(sum.oldMinutes) + ' → ' + time(sum.newMinutes))
  if (!get('#repeat-note').hidden) line('p',get('#repeat-note').textContent!, 'notice')
  const steps = document.createElement('details')
  const heading = document.createElement('summary')
  heading.textContent = '工程ごとの時間を見る（' + data.jobs.length + '工程）'
  const table = document.createElement('table')
  table.className = 'step-breakdown'
  const header = table.createTHead().insertRow()
  for (const title of ['工程（1回あたり）', '月の変化']) {
    const column = document.createElement('th')
    column.scope = 'col'
    column.textContent = title
    header.append(column)
  }
  const body = table.createTBody()
  for (const [i, job] of data.jobs.entries()) {
    const row = body.insertRow()
    const label = document.createElement('th')
    label.scope = 'row'
    label.textContent = (i+1) + '. ' + taskName(job)
    const perRun = document.createElement('span')
    perRun.textContent = job.before == null ? seconds(job.after)+'短縮' : seconds(job.before)+' → '+seconds(job.after)
    label.append(perRun)
    row.append(label)
    const change = items[i].minutes
    const value = row.insertCell()
    value.textContent = timeChange(change)
    if (change < 0) value.className = 'loss'
  }
  steps.append(heading,table)
  output.append(steps)
  const detail = document.createElement('section')
  explainThreshold(data, sum, detail)
  output.append(detail)
  if (oldUnit !== null && newUnit !== null) {
    const unit = document.createElement('details')
    const title = document.createElement('summary')
    title.textContent = '1回の費用を比較'
    unit.append(title)
    output.append(unit)
    const fee = sum.threshold.cost - monthlyAI
    stat('導入前の人件費', unitYen(oldUnit), unit)
    stat('導入後の費用（利用料・支援料込み）', unitYen(newUnit + fee/volume), unit)
    stat('1回の差額', costDirection(sum.threshold.balance / volume), unit)
  }
  if (minutes <= 0) line('p','AIへの指示や仕上げの確認にかかる時間を見直してみましょう。','notice')
  if (options && effect) {
    line('h3','半年の内訳')
    stat(options.months + 'か月の' + changeLabel(minutes),time(effect.timeGain))
    stat(options.months + 'か月分の時給換算額',yen(effect.value))
    stat(trialMonths + 'か月の利用料・支援料',yen(sum.threshold.cost * trialMonths))
    if (options.setup) stat('初期費用（1回分）',yen(options.setup))
    if (sum.breakEven !== null && effect.diff < 0) {
      const possible = withinCapacity(data,sum)(sum.breakEven)
      line('p',possible ? '半年の費用をまかなう目安は全員で月'+fmt(sum.breakEven)+'回です。' :
        '今の人数・稼働日数・短縮幅では、回数を増やしても半年の費用に届きません。','caption')
    }
  }
}

// 同じ内容は同じ番号で1回だけ送る。失敗した時だけ、その番号で送り直せる。
const ids = new Map<string, string>()
const requests = new Map<string, Promise<number>>()

async function upload(id: string, data: Params) {
  const timeout = new AbortController()
  const timer = window.setTimeout(() => timeout.abort(), 8000)
  try {
    const response = await fetch('/api/ai-estimate', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id, version, input: data, save: true, retention: 'indefinite' }),
      credentials: 'omit', referrerPolicy: 'same-origin', signal: timeout.signal,
    })
    return response.status
  } finally {
    window.clearTimeout(timer)
  }
}

async function send(data: Params, current: number, agreed: boolean) {
  const key = JSON.stringify(data)
  if (!agreed) {
    status.textContent = ids.has(key)
      ? '今回は送信していません。同じ条件で前に行った保存には影響しません。'
      : 'この試算は送信していません。'
    return
  }
  status.textContent = '試算を保存しています…'
  let code = 0
  try {
    if (!ids.has(key)) ids.set(key, crypto.randomUUID())
    if (!requests.has(key)) requests.set(key, upload(ids.get(key)!, data))
    code = await requests.get(key)!
    if (code !== 204) throw new Error()
    if (current !== generation) return
    if (!localMode) {
      status.textContent = '当ラボに保存しました。ご協力ありがとうございます。'
      return
    }
    const link = document.createElement('a')
    link.className = 'text-link'
    link.href = '/admin/analytics/?view=estimates&id=' + ids.get(key) + '#selected'
    link.textContent = '管理画面で保存内容を見る →'
    link.target = '_blank'
    link.rel = 'noopener noreferrer'
    status.replaceChildren('このパソコンに保存しました。',link)
  } catch {
    requests.delete(key)
    if (current !== generation) return
    if (save.checked) {
      status.textContent = '前回の保存を確認できませんでした。'
      return
    }
    if (code === 400 || code === 409) {
      status.textContent = '入力を保存できませんでした。再入力する場合は、条件を控えてページを更新してください。'
      return
    }
    const retry = document.createElement('button')
    retry.type = 'button'
    retry.className = 'text-link'
    retry.textContent = 'もう一度保存する'
    retry.addEventListener('click', () => {
      if (current !== generation) return
      status.focus({preventScroll:true})
      void send(data, current, true)
    })
    const message = code === 429 ? '保存が集中しています。少し待ってからお試しください。' :
      '保存を確認できませんでした。結果はこのまま使えます。'
    status.replaceChildren(message, retry)
  }
}

function edit() {
  refresh()
  get<HTMLButtonElement>('[data-preset][aria-pressed=true]').focus({preventScroll:true})
  form.scrollIntoView({block:'start'})
}

const consult = get<HTMLAnchorElement>('#consult-link')
let last: { data: Params, sum: Totals } | null = null
function showConsultation() {
  if (!last || answer.hidden) return
  const base = get('#consult').dataset.formUrl
  const transfer = base && handoff(base, last.data, last.sum, input('costs').checked)
  get('#contact-preview').textContent = transfer ? transfer.preview : '相談ページで窓口を確認できます。'
  const draft = panel.querySelector<HTMLTextAreaElement>('#brief textarea')
  if (draft) draft.value = transfer ? transfer.included : ''
  consult.hidden = !transfer
  if (transfer) consult.href = transfer.url
}
input('costs').addEventListener('change', showConsultation)

for (const button of templates) button.addEventListener('click', () => {
  const key = button.dataset.preset!
  if (button.getAttribute('aria-pressed') === 'true' && key !== 'empty') return
  if (touched && !confirm('手順と回数、困りごとを選び直しますか？')) return
  preset(key)
  touched = false
  refresh()
  dirty = true
  if (key === 'empty') input('group').focus()
})
add.addEventListener('click', () => {
  if (jobsList().length >= maxSteps) return
  const card = createStep('other')
  quoteEdited = true
  jobs.append(card)
  dirty = true
  touched = true
  refresh()
  input('group', card).focus()
})
jobs.addEventListener('click', event => {
  const btn = (event.target as Element).closest('button')
  const card = btn?.closest<HTMLElement>('.job')
  if (!btn || !card) return
  if (btn.matches('.task-title,.close-step')) {
    const open = btn.getAttribute('aria-expanded') === 'false'
    setExpanded(card, open)
    if (open) input('group',card).focus()
    else card.querySelector<HTMLButtonElement>('.task-title')!.focus()
    return
  }
  touched = true
  quoteEdited = true
  const next = card.nextElementSibling
  dirty = true
  if (btn.classList.contains('remove')) {
    if (jobsList().length <= 1) return
    card.remove()
    refresh()
    add.focus()
    return
  }
  if (btn.dataset.move === '-1' && card.previousElementSibling) jobs.insertBefore(card,card.previousElementSibling)
  if (btn.dataset.move === '1' && next) jobs.insertBefore(next,card)
  refresh()
  if (btn.disabled) card.querySelector<HTMLButtonElement>('.task-title')!.focus()
  else btn.focus()
})
form.addEventListener('input', event => {
  const target = event.target as HTMLElement
  // 保存の選択は試算の条件ではないので、表示中の結果を消さない。
  if (target === save) {
    get('#save-next').textContent = !answer.hidden && save.checked ? '「試算結果を見る」をもう一度押すと保存します。' : ''
    if (!answer.hidden && status.querySelector('button')) status.textContent = '前回の保存を確認できませんでした。'
    return
  }
  dirty = true
  if (target === subscribers) customSeats = subscribers.value
  if (target === input('basis')) {
    const field = input('count')
    const valid = field.validity.valid && input('people').validity.valid && input('days').validity.valid
    const total = monthlyCount()
    setCountBasis(input('basis').value)
    const converted = valid ? frequencyFromTotal(countBasis, total, number('people'), number('days')) : null
    field.value = converted === null ? '' : String(converted)
    checkedFields.add(field)
    monthlyExample = 0
  }
  if (target === input('count')) monthlyExample = 0
  if (target === method && method.value==='measured') expandSteps(true)
  if (target instanceof HTMLInputElement && target.type==='number') checkedFields.add(target)
  if (target === input('concern')) {
    toggleDetail(input('concern-detail'), input('concern').value === 'other')
  }
  if (target === input('quote-type')) {
    if (quoteEdited && !confirm('見積もりの分数と手順を、選んだ例に入れ替えますか？')) {
      input('quote-type').value = lastQuote
      return
    }
    lastQuote = input('quote-type').value
    quoteEdited = false
    const example = quoteExamples[input('quote-type').value as keyof typeof quoteExamples]
    jobs.replaceChildren(...example.steps.map(exampleStep))
    focus.replaceChildren()
    method.value = sampleMethod
    expandSteps(false)
  }
  const card = target.closest<HTMLElement>('.job')
  if (card || target === method) quoteEdited = true
  if (card || target.closest('#workflow,#frequency')) touched = true
  if (target instanceof HTMLSelectElement && (target === focus || target === priority)) {
    jobsList().forEach((item,i)=>item.toggleAttribute('data-'+target.name,Number(target.value)===i+1))
  }
  if (card) {
    if (target === input('group',card)) updateChoices(card)
    if (target === input('task',card)) toggleDetail(input('task-detail',card),input('task',card).value==='custom')
    if (target === input('group',card) || target === input('task',card)) {
      card.removeAttribute('data-focus')
      card.removeAttribute('data-target')
    }
  }
  refresh()
})
form.addEventListener('keydown',event=>{
  if (event.key==='Enter' && !event.isComposing && (event.target as HTMLElement).matches('.other-entry input')) {
    event.preventDefault()
  }
})
form.addEventListener('reset', event => {
  if (dirty && !confirm('入力した条件をすべて消して、日報の初期例に戻しますか？')) {
    event.preventDefault()
    return
  }
  dirty = false
  more.open = false
  // ブラウザーが全項目を初期値に戻してから月の回数と表示を計算し直す。
  window.setTimeout(() => {
    save.checked = false
    customSeats = null
    touched = false
    preset('daily')
    refresh()
    edit()
  })
})
get('#open-handoff').addEventListener('click', () => {
  get('#consult-title').focus({preventScroll:true})
  get('#consult').scrollIntoView({block:'start'})
})
get('#edit').addEventListener('click',edit)
get('#print').addEventListener('click',()=>window.print())
form.addEventListener('submit', event => {
  event.preventDefault()
  submitted = true
  const agreed = save.checked
  refresh()
  save.checked = agreed
  const first = marks.keys().next().value
  if (first) {
    focusIssue(first)
    return
  }
  const data = values()
  const sum = estimate(data)
  if (!sum) {
    warning.textContent = '作業の分類と各工程の分数を確認してください。'
    warning.tabIndex = -1
    warning.focus()
    return
  }
  answer.parentElement!.scrollTop = 0
  render(data,sum)
  get('#hint').hidden = true
  answer.hidden = false
  last = {data,sum}
  input('costs').checked = false
  showConsultation()
  get('#result-title').focus({preventScroll:true})
  answer.scrollIntoView({block:'start'})
  save.checked = false
  void send(data, ++generation, agreed)
})
const year = Number(new Intl.DateTimeFormat('en', {year:'numeric',timeZone:'Asia/Tokyo'}).format(new Date()))
const calendar = workCalendar(year)
input('days').defaultValue = String(calendar.average)
get('#days-average').innerText = calendar.year + '年の稼働日は' + calendar.working +
  '日（土日・祝日等を除く）。\n初期値は月平均' + calendar.average + '日（四捨五入）。'

if (localMode) {
  get('#save-label').textContent = 'このパソコンに保存（任意）'
  get('#save-purpose').innerText = '入力内容と結果をこのパソコンに期限を設けずに保存します。\nこのパソコンの管理画面で確認できます。'
}
form.noValidate = true
const startParams = new URLSearchParams(location.search)
// サービスのページから来たときは、そのサービスの料金で始める。「日報の例に戻す」を押しても同じ料金に戻る。
const startPlan = [...planField.options].find(option => option.dataset.service && option.dataset.service === startParams.get('plan'))
if (startPlan) {
  for (const option of planField.options) option.defaultSelected = option === startPlan
  startPlan.selected = true
}
const startWithQuote = startParams.get('example') === 'quote'
preset(startWithQuote ? 'quote' : 'daily')
refresh()
calc.disabled = false
form.hidden = false
