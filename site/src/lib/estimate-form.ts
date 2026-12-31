import { workCalendar } from './working-days.mjs'
import { duration as time, taskName, inputReview, formatRuns } from './estimate-review.mjs'
import { handoff } from './estimate-contact.mjs'
import { exampleFrequency, volumeFor, frequencyFromTotal, workloadIssue, estimate, tasksInGroup, tasks, version, sampleMethod, flows, quoteExamples, quoteRoles, maxSteps } from './ai-estimate.mjs'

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
const save = input('save')
const localMode = location.hostname === '127.0.0.1' || location.hostname === 'localhost'
get('#local-only').hidden = !localMode
let previous = ''
let actionId = ''
let generation = 0

let touched = false
let dirty = false
let submitted = false
let monthlyExample = 0
const checkedFields = new WeakSet<HTMLInputElement>()
let quoteEdited = false
let lastQuote = 'normal'
const focus = get<HTMLSelectElement>('select[name=focus]')
const method = input('method')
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
const countLabel = () => countBasis === 'day' ? '1人の1日の回数' :
  countBasis === 'interval' ? '1回あたりの稼働日数' : '全員の月間回数'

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
    ? '2日に1回なら0.5、週5日勤務で週1回なら0.2と入力してください。'
    : interval ? '3稼働日に1回なら3、週5日勤務で週1回なら5と入力してください。'
    : 'チーム全体の件数を入力してください。\n人数と日数は掛けません。'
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
  stepToggle.textContent = open ? '工程の入力欄を閉じる' : '工程と分数を調整する（' + jobsList().length + '工程）'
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
    meeting:'1時間の会議後に、音声の文字起こし、議事録、原文照合、期限の抽出、担当割り当てまで行う例です。\n会議そのものの時間は除きます。',
    request:'履歴と商品条件を調べて返信し、別の担当者に引き継ぐ例です。\n簡単な質問は、不要な工程を外してください。',
    quote:'分数は案件1件にかかる全員の延べ時間です。\n月の件数はチーム全体で入力します。',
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
    ? flow.name + 'の例です。\n作業名を押して、いつもの手順に合わせてください。'
    : 'いつもの作業を順番に追加してください。\n現場作業では、記録や確認など実際に短くできる時間を入力してください。'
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
    get('#example-note').innerText = 'すべての工程に作業時間を入力すると合計が表示されます。'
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
    const next = ['25','50','75'].includes(method.value) ? before * (100-Number(method.value))/100 : after
    total[0] += before
    total[1] += next
    const el = document.createElement('p')
    el.textContent = role + '　' + seconds(before) + ' → ' + seconds(next)
    if (comparable) report.append(el)
  }
  get('#example-note').innerText = comparable ?
    '見積もり1件の合計　' + perEstimate(total[0]) + ' → ' + perEstimate(total[1]) + '（延べ作業時間）' :
    '短縮分だけを入力した工程があります。\n月の短縮時間をご確認ください。'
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
  const ratio = ['25','50','75'].includes(method.value)
  direct.closest('label')!.hidden = method.value !== 'manual'
  const short = direct.checked && method.value === 'manual'
  const before = input('before',card)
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
  after.disabled = ratio
  after.closest('label')!.hidden = ratio
  after.min = short ? '1' : '0'
  after.step = '0.25'
  card.querySelector('.before-label')!.textContent = method.value==='measured' ? '試す前' : '今の時間'
  card.querySelector('.after-label')!.textContent = short ? '短くなる時間' : method.value === 'measured' ? '試した後' : 'AIを使った後'
  const preview = card.querySelector<HTMLElement>('.time-preview')!
  preview.hidden = !ratio
  preview.textContent = before.value ? 'AIを使った後の仮定　' + seconds(Number(before.value)*(100-Number(method.value))/100) : ''
}

function paidSeats() {
  return input('subscription').value==='0' ? 0 : number('seats')
}

function values() {
  const total = monthlyCount()
  const mode = method.value
  return {
    people: number('people'), days: number('days'), wage: number('wage'),
    seats: paidSeats(), price: choose('subscription','price'),
    flow: { basis: input('basis').value, fee: choose('plan','fee'), count: total, focus: Number(focus.value), concern: input('concern').value, ...detailValue(input('concern-detail')), method: mode },
    jobs: jobsList().map(card => ({
      ...jobSelection(card),
      before: input('direct',card).checked && mode==='manual' ? null : number('before',card),
      after: ['25','50','75'].includes(mode) ? number('before',card)*(100-Number(mode))/100 : number('after',card),
      count: total,
    })),
    options: {
      fee: choose('plan','fee'), tools: 0, setup: number('setup'),
      percent: 100, months: 4,
    },
  }
}

function refresh() {
  generation++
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
    guide.innerText = '例では1人につき月' + monthlyExample + '件。\n人数に合わせて件数を更新します。\n全員分が分かる場合は、合計を直接入力してください。'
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
  get('#seat-label').textContent = '作業する全員（' + number('people') + '人）が有料で使う'
  if (same.checked) subscribers.value = input('people').value
  subscribers.disabled = free || same.checked
  subscribers.max = input('people').value
  get('#manual-seats').hidden = subscribers.disabled
  get('#seat-help').innerText = '月のAI利用料は合計' + yen(choose('subscription','price') * paidSeats()) + '。\n同じ契約で複数の手順を進めても、利用料は一度だけ数えます。'
  const customFee = input('plan').value === 'custom'
  get('#manual-fee').hidden = !customFee
  input('fee').disabled = !customFee
  const cards = jobsList()
  const selected = cards.find(card => card.hasAttribute('data-focus'))
  const names = cards.map(taskLabel)
  if (!stepToggle.hidden && inputs.hidden) expandSteps(false)
  cards.forEach((card, i) => updateJob(card,i,cards.length))
  if (!focus.options.length || focus.dataset.labels !== JSON.stringify(names)) {
    focus.dataset.labels = JSON.stringify(names)
    focus.replaceChildren(new Option('まだ決まっていない','0'), ...names.map((title,i) => new Option((i+1)+'．'+title,String(i+1))))
  }
  focus.value = String(selected ? cards.indexOf(selected)+1 : 0)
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
    'の作業名が同じです。\n別々に行う分だけを数えてください。' : ''
  const result = !firstIssue && !form.querySelector('input:invalid') ? estimate(data) : null
  get('#half-note').innerText = result ?
    '3か月目から月' + time(result.minutes) + (result.minutes < 0 ? '増える' : '空く') + '想定です。\n半年の費用は初期費用込みで' + yen(result.effect!.cost) + 'です。' : ''
  const known = data.jobs.every(job=>job.before!==null)
  const note = method.value==='measured' ? '各工程の導入前後に計った時間を入力してください。' :
    method.value==='manual' ? '各工程で人が作業する時間を入力してください。' :
    method.value===sampleMethod ? '導入後の手作業は今の4分の1と仮定しています。' :
    '各工程の手作業が'+method.value+'%短くなると仮定しています。'
  get('#method-note').textContent = note
  if (get('#quote-settings').hidden) {
    const press = templates.find(btn=>btn.getAttribute('aria-pressed')==='true')?.dataset.preset
    if (press==='meeting' || press==='request') {
      get('#example-note').innerText = (press==='meeting'?'会議後の実働':'問い合わせ1件の合計') +
        (result && known ? '　'+seconds(result.oldMinutes/count)+' → '+seconds(result.newMinutes/count) : 'の例')
    }
  }
  get('#sample-note').textContent = method.value===sampleMethod ? '人が作業する時間が今の4分の1になる想定です。' : note
  get('#sample-caption').innerText = data.people+'人で'+cards.length+'工程を月'+formatRuns(count)+'回。\n時給'+yen(data.wage)+'の想定です。'
  get('#flow-time').textContent = result && known ?
    '月の作業時間　'+time(result.oldMinutes)+' → '+ time(result.newMinutes) : ''
  get('#live-title').closest('p')!.hidden = !result
  get('#sample-note').hidden = !result
  get('#sample-caption').hidden = !result
  get('#hint h2').textContent = result ? (result.minutes < 0 ? 'どれくらい時間が増える？' : 'どれくらい時間が空く？') : firstIssue ? '入力内容の確認' : '作業時間を入力してください'
  get('#live-title').textContent = result && result.minutes < 0 ? '月に増える時間' : '月の短縮時間'
  get('#live-time').textContent = result ? time(result.minutes) : '—'
  get('#live-cost').textContent = result && known ? '1回の手作業　' + seconds(result.oldMinutes/count) + ' → ' + seconds(result.newMinutes/count) : ''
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
    const taskTime = job && (field.name === 'before' ? '今の時間' : job.querySelector('.after-label')!.textContent)
    const name = job ? order + 'の' + taskTime : field.name==='count' ? countName : fields[field.name] ?? '数値'
    const min = Number(field.min), max = Number(field.max)
    const reason = field.validity.badInput ? '数字を入力してください。' :
      field.validity.valueMissing && field.name==='count' ? countName+'を入力してください。' :
      field.name==='count' && daily ? '0.0001〜1,000万回の範囲で、小数第4位まで入力できます。' :
      field.validity.valueMissing ? '入力してください。' :
      field.validity.rangeOverflow && field.name==='seats' ? '作業する人数（'+fmt(max)+'人）以下にしてください。' :
      field.name==='after' ? fmt(min)+'〜'+fmt(max)+'分の範囲で、15秒（0.25分）刻みで入力してください。' :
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
  const role = limit.field==='before' ? '現在' : 'AIを使った後'
  const per = daily ? '1人1日'+formatRuns(number('count'))+'回 × '+fmt(each)+'分 ＝ '+time(number('count')*each) : 'チーム全体で月'+formatRuns(data.flow.count)+'回 × '+fmt(each)+'分'
  const over = max > 0 ? 'この作業時間での上限は'+(daily ? '1人1日' : '全員で月')+formatRuns(max)+'回です。' : '1回の合計時間と、同じ作業を二度数えていないかを確認してください。'
  if (countBasis !== 'interval') mark(countField,countName,over)
  if (daily) {
    mark(input('basis'),'数え方','全員分の月間回数を入れた場合は「全員で月に」を選んでください。')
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
  const part = longest.field.name==='before' ? '今の時間' : stage.querySelector('.after-label')!.textContent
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

const decimal = new Intl.NumberFormat('ja-JP', { maximumFractionDigits: 2 })
const fmt = (x: number) => decimal.format(x)
const yen = (x: number) => Math.round(x).toLocaleString('ja-JP') + '円'
const dailyYen = (x: number) => fmt(x) + '円'
const costDirection = (v: number) => v === 0 ? '変化なし' : dailyYen(Math.abs(v)) + (v > 0 ? ' 低下' : ' 上昇')
const seconds = (minutes:number) => {
  const n = Math.round(Math.abs(minutes)*60)
  if (!n && minutes) return '1秒未満'
  return (n>=60 || !n ? Math.floor(n/60)+'分' : '') + (n%60 ? n%60+'秒' : '')
}
const difference = (n: number) => n !== 0 && Math.abs(n) < .5 ? (n>0 ? '1円未満のプラス' : '1円未満の不足') : n === 0 ? '差なし' : yen(Math.abs(n)) + (n > 0 ? 'のプラス' : 'の不足')
type Params = ReturnType<typeof values>
type Totals = NonNullable<ReturnType<typeof estimate>>

// 目安を入力し直したときに同じ時間上限を超えるケースを除く。
function withinCapacity(data: Params, sum: Totals) {
  const minutes = Math.max(sum.oldMinutes,sum.newMinutes) / sum.volume
  return (count: number) => minutes * count <= data.people * data.days * 1440
}

function explainThreshold(data: Params, sum: Totals, output: HTMLElement) {
  const info = sum.threshold
  const show = (label:string, value:string) => {
    const row = document.createElement('div')
    row.className = 'stat'
    const val = document.createElement('b')
    val.textContent = value
    row.append(label, val)
    output.append(row)
  }
  const perRun = sum.minutes / sum.volume
  const gross = sum.labor
  const heading = document.createElement('h3')
  heading.textContent = '3か月目からの月額と比較'
  output.replaceChildren(heading)
  show('月額と釣り合う短縮時間', '1回 約' + seconds(info.equalMinutes))
  const available = sum.oldUnit === null ? Infinity : sum.oldMinutes / sum.volume
  if (info.cost > 0 && info.positiveMinutes <= available) {
    show('月額を上回る短縮幅（1分刻み）', fmt(info.positiveMinutes)+'分以上')
  }

  const guide = document.createElement('p')
  guide.className = 'caption'
  if (perRun <= 0) {
    guide.textContent = perRun < 0 ? '1回に'+seconds(perRun)+'増える想定です。回数を増やすと負担も増えます。' :
      '今の想定では作業時間は変わりません。'
  } else {
    const gap = perRun - info.equalMinutes
    guide.textContent = '1回につき' + seconds(perRun) + '短縮。' +
      (info.balance === 0 ? '時間の価値と月額が釣り合います。' :
        info.balance > 0 ? '費用と釣り合う時間を約' + seconds(gap) + '上回ります。' :
        info.equalMinutes > available ? '全工程をゼロ分にしても、今の件数では月額をまかなえません。' :
        'あと平均' + seconds(gap) + 'の短縮で費用と釣り合います。')
  }
  const feasible = withinCapacity(data,sum)
  if (info.balance < 0 && info.minCount !== null) {
    guide.textContent += feasible(info.minCount)
      ? '今の短縮幅なら、全員で月' + fmt(info.minCount) + '回から時間の価値が月額を上回ります。'
      : 'この人数と稼働日数では、回数を増やすだけでは月額を上回れません。'
  }
  guide.innerText = (guide.textContent ?? '').replace(/。(?!$)/g, '。\n')
  output.append(guide)
  show('月の費用（AI利用料＋支援料）', yen(info.cost))
  show('時間の変化を時給換算した月の差額', difference(info.balance))
  if (sum.effect) show('準備期間と初期費用を含む半年の差額', difference(sum.effect.diff))

  const details = document.createElement('details')
  const summary = document.createElement('summary')
  summary.textContent = '時給・単価と費用の内訳を見る'
  details.append(summary)
  output.append(details)
  output = details
  show('AI利用料 ＋ 支援料', yen(sum.monthlyAI) + ' ＋ ' + yen(info.cost - sum.monthlyAI))
  show('全員の月間回数',formatRuns(data.flow.count)+'回')
  show('1回あたりの負担額',dailyYen(info.equalPrice))
  if (gross > 0 && info.cost > 0) show('費用回収に必要な短縮時間の活用率', (info.cost > gross ? '100%超' : fmt(Math.ceil(1000*info.cost/gross)/10)+'%'))
  show(gross<0 ? '増えた作業の人件費換算' : '短縮時間の人件費換算',yen(Math.abs(gross)))
  if (info.equalWage !== null && info.positiveWage !== null) {
    show('費用と釣り合う時給', '約'+dailyYen(info.equalWage))
    show('1円刻みで費用を上回る時給', yen(info.positiveWage)+'以上')
    if (info.minCount !== null && info.balance >= 0 && feasible(info.minCount)) show('今の短縮幅で費用を上回る回数', '月'+fmt(info.minCount)+'回以上')
  }
  output = details.parentElement!
  const disclaimer = document.createElement('p')
  disclaimer.className='caption'
  disclaimer.innerText='時間の変化を時給換算した概算です。\n実際の支出は、残業代や外注費がどれだけ変わったかで確認してください。'
  output.append(disclaimer)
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
  const stat = (title: string, value: string, parent: HTMLElement = output) => {
    const el = document.createElement('div')
    el.className = 'stat'
    const val = document.createElement('b')
    val.textContent = value
    el.append(title, val)
    parent.append(el)
  }
  get<HTMLDetailsElement>('#input-review').open = false
  const review = get('#input-summary')
  review.replaceChildren()
  for (const [label, value] of inputReview(data)) {
    const row = document.createElement('div')
    const val = document.createElement('b')
    row.className = 'stat'
    val.textContent = value
    row.append(label,val)
    review.append(row)
  }
  const { minutes, monthlyAI, volume, items, oldUnit, newUnit, effect } = sum
  const { options, people, days } = data
  const { flow } = data
  line('p', people + '人で月' + formatRuns(volume) + '回・' + data.jobs.length + '工程','caption')
  line('p', flow.method === 'measured' ? '実測した時間をもとにした月間換算' :
    flow.method === 'manual' ? '手作業の入力値で試算' :
    flow.method === sampleMethod ? '手作業が今の4分の1になると仮定' : '手作業を'+flow.method+'%短縮すると仮定', 'caption')
  line('p',minutes > 0 ? '月に空く時間' : minutes < 0 ? '月に増える時間' : '作業時間の変化','lead')
  line('strong', time(minutes), minutes < 0 ? 'huge loss' : 'huge')
  line('p', '1人1日あたり平均 ' + seconds(minutes / people / days) + (minutes > 0 ? '短縮' : minutes < 0 ? '増加' : 'の差'))
  if (oldUnit !== null) stat('月の合計時間',time(sum.oldMinutes) + ' → ' + time(sum.newMinutes))
  if (!get('#repeat-note').hidden) line('p',get('#repeat-note').textContent!, 'notice')
  const steps = document.createElement('details')
  const heading = document.createElement('summary')
  heading.textContent = '工程ごとの時間を見る（' + data.jobs.length + '工程）'
  const table = document.createElement('table')
  table.className = 'step-breakdown'
  const header = table.createTHead().insertRow()
  for (const title of ['工程と1回の作業時間', '月の変化']) {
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
    const duration = time(change)
    value.textContent = change === 0 ? '変化なし' : duration + (change < 0 ? '増加' : '短縮')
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
    title.textContent = '1回あたりの費用を比較する'
    unit.append(title)
    output.append(unit)
    const fee = sum.threshold.cost - monthlyAI
    stat('今の人件費', dailyYen(oldUnit), unit)
    stat('AI導入後の人件費と利用料・支援料', dailyYen(newUnit + fee/volume), unit)
    stat('1回あたりの差', costDirection(sum.threshold.balance / volume), unit)
  }
  if (minutes <= 0) line('p','この条件では時間は空きません。AIに渡す前の準備や、仕上げに人が確認している手順を見直してみましょう。','notice')
  if (options && effect) {
    line('h3','半年でどれくらい変わる？')
    line('p','最初の2か月は準備。時間の変化は3か月目から4か月分、月額費用は6か月分で計算します。','caption')
    stat('3〜6か月目に' + (minutes < 0 ? '増える時間' : '空く時間'),time(effect.timeGain))
    stat(minutes < 0 ? '増えた作業の時給換算額（4か月）' : '空いた時間の時給換算額（4か月）',yen(Math.abs(effect.value)))
    stat('6か月の利用料と支援料',yen(sum.threshold.cost*6))
    if (options.setup) stat('初期費用（1回分）',yen(options.setup))
    stat('半年間に支払う合計',yen(effect.cost))
    stat('半年の差額（時間を時給で換算）',difference(effect.diff))
    if (sum.breakEven !== null && effect.diff < 0) {
      const possible = withinCapacity(data,sum)(sum.breakEven)
      line('p',possible ? 'この短縮幅で半年の費用をまかなう目安は、全員で月'+fmt(sum.breakEven)+'回です。' :
        'この人数と稼働日数では、今の短縮幅で回数を増やしても半年の費用をまかなえません。','caption')
    }
  }
}

async function send(data: Params, current: number) {
  if (!localMode) return
  if (!save.checked) {
    status.textContent = '保存はオフです。管理画面に記録していません。'
    return
  }
  const timeout = new AbortController()
  const timer = window.setTimeout(() => timeout.abort(), 8000)
  status.textContent = '結果を表示しました。保存しています…'
  try {
    const fingerprint = JSON.stringify(data)
    if (previous !== fingerprint) {
      actionId = crypto.randomUUID()
      previous = fingerprint
    }
    const response = await fetch('/api/ai-estimate', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: actionId, version, input: data, save: true }),
      credentials: 'omit', referrerPolicy: 'same-origin', signal: timeout.signal,
    })
    if (response.status !== 204) throw new Error()
    if (current === generation) {
      const link = document.createElement('a')
      link.className = 'text-link'
      link.href = '/admin/analytics/?view=estimates&id=' + actionId
      link.textContent = '管理画面で保存内容を見る →'
      link.target = '_blank'
      link.rel = 'noopener noreferrer'
      status.replaceChildren('このパソコンに保存しました。',link)
    }
  } catch {
    if (current === generation) status.textContent = '結果はこのまま確認できます。保存の完了を確認できませんでした。ローカル版を起動してから、もう一度お試しください。'
  } finally {
    window.clearTimeout(timer)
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
  dirty = true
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
  if (target === focus) {
    jobsList().forEach((item,i)=>item.toggleAttribute('data-focus',Number(focus.value)===i+1))
  }
  if (card) {
    if (target === input('group',card)) updateChoices(card)
    if (target === input('task',card)) toggleDetail(input('task-detail',card),input('task',card).value==='custom')
    if (target === input('group',card) || target === input('task',card)) card.removeAttribute('data-focus')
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
  previous = ''
  more.open = false
  // ブラウザーが全項目を初期値に戻してから月の回数と表示を計算し直す。
  window.setTimeout(() => {
    save.checked = false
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
  refresh()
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
  void send(data, ++generation)
})
const year = Number(new Intl.DateTimeFormat('en', {year:'numeric',timeZone:'Asia/Tokyo'}).format(new Date()))
const calendar = workCalendar(year)
input('days').defaultValue = String(calendar.average)
get('#days-average').innerText = calendar.year + '年は土日と祝日・振替休日などを除いて年' + calendar.working +
  '日。\n月平均を四捨五入した' + calendar.average + '日を初期値にしています。'

form.noValidate = true
const startWithQuote = new URLSearchParams(location.search).get('example') === 'quote'
preset(startWithQuote ? 'quote' : 'daily')
refresh()
calc.disabled = false
form.hidden = false
