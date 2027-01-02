import { isPlainClick } from './navigation'
import { openFolds } from './more-fold'
import { createSiteSearch, excerpt, markTerms, minFits, pageKind, searchKey, type SearchAnswer, type SearchIndex, type SearchResult } from './site-search'
import { maxPerScreen, searchQuery } from './site-search-request.mjs'

const wordsDelay = 150
const aiDelay = 700
const aiTimeout = 1500
const minute = 60_000

/** 計測は「開いた・結果が出た・選んだ」だけ。入力した言葉は渡さない。 */
const report = (name: 'open' | 'results' | 'select', detail: Record<string, string | number> = {}) =>
  document.dispatchEvent(new CustomEvent('site-search', { detail: { name, ...detail } }))

export function setupSiteSearch() {
  const opener = document.querySelector<HTMLButtonElement>('[data-search-open]')
  const panel = document.querySelector<HTMLDialogElement>('dialog[data-site-search]')
  if (!opener || !panel || typeof panel.showModal !== 'function') return
  const part = <T extends HTMLElement>(name: string) => panel.querySelector<T>(`[data-search-${name}]`)!
  const input = part<HTMLInputElement>('input')
  const status = part('status')
  const announcer = part('announce')
  const list = part('results')
  const more = part<HTMLButtonElement>('more')
  const retry = part<HTMLButtonElement>('retry')
  const examples = part('examples')
  const links = part('links')
  const servicesLink = part('services')
  const pageSize = () => matchMedia('(max-width: 530px)').matches ? 4 : 6

  let engine: ReturnType<typeof createSiteSearch> | undefined
  let loading: Promise<void> | undefined
  let current = { key: '', terms: [] as string[], results: [] as SearchResult[] }
  let shown = 0
  let settledKey = ''
  // 読んでいる人の並びは動かさない。言葉が変わるまで続く。
  let reading = false
  let composing = false
  let timers: number[] = []
  // 無料の回数を無駄にしないため、同じ言葉は使い回し、断られたら画面側でも送るのをやめる。
  let answers = new Map<string, SearchAnswer>()
  const waiting = new Map<string, Promise<SearchAnswer | undefined>>()
  let sent: number[] = []
  let pausedUntil = 0

  const say = (text: string) => {
    status.textContent = text
    status.hidden = !text
  }
  const showHelp = (kind: 'start' | 'none' | 'poor' | 'failed' | 'results') => {
    examples.hidden = kind !== 'start' && kind !== 'none'
    links.hidden = kind === 'start' || kind === 'results'
    servicesLink.hidden = kind === 'poor'
    retry.hidden = kind !== 'failed'
  }
  const countText = () => {
    const count = current.results.filter(result => result.full).length
    return count ? `${count}ページ見つかりました` : '近いページを表示しています'
  }

  const marked = (text: string) => markTerms(text, current.key, current.terms).map(({ text: part, hit }) => {
    if (!hit) return part
    const mark = document.createElement('span')
    mark.dataset.hit = ''
    mark.textContent = part
    return mark
  })

  /** 金額は1つのかたまりにし、行の端で桁の途中から「…」にならないようにする。 */
  function fill(element: Element, text: string) {
    element.replaceChildren(...text.split(/([\d,]+万?円)/u).flatMap((part, index) => {
      if (index % 2 === 0) return marked(part)
      const amount = document.createElement('span')
      amount.dataset.amount = ''
      amount.append(...marked(part))
      return [amount]
    }))
  }

  function rowOf(result: SearchResult, position: number) {
    const link = document.createElement('a')
    link.href = result.path + (result.id ? `#${result.id}` : '')
    link.dataset.searchResult = String(position)
    const add = (name: string, text: string) => {
      const element = document.createElement('span')
      element.className = `result-${name}`
      if (name === 'kind') element.textContent = text
      else fill(element, text)
      link.append(element, ' ')
      return element
    }
    const kind = pageKind(result.path)
    add('title', result.title)
    add('kind', kind === result.title ? '' : kind)
    add('heading', result.heading)
    const summary = add('summary', result.whole ? result.summary : excerpt(result.summary, result.pinned ? [] : current.terms))
    summary.toggleAttribute('data-whole', Boolean(result.whole))
    const item = document.createElement('li')
    item.append(link)
    return item
  }

  function render(count = pageSize()) {
    shown = Math.min(count, current.results.length)
    list.replaceChildren(...current.results.slice(0, shown).map((result, index) => rowOf(result, index + 1)))
    list.hidden = !shown
    more.hidden = shown >= current.results.length
  }

  function renderWords() {
    panel!.scrollTop = 0
    reading = false
    render()
    if (current.results.length) {
      say(countText())
      showHelp('results')
    } else {
      say('')
      showHelp('start')
    }
  }

  function showStart() {
    current = { key: '', terms: [], results: [] }
    settledKey = ''
    announcer.textContent = ''
    render()
    say('')
    showHelp('start')
  }

  /** 言葉だけの結果を出す。索引がない間は、準備中や失敗の案内を残す。 */
  function updateWords() {
    if (!engine) return
    const key = searchKey(input.value)
    if (!key) return showStart()
    if (key === current.key) return
    const { terms, results } = engine.search(key)
    current = { key, terms, results }
    settledKey = ''
    renderWords()
  }

  async function ask(query: string, key: string) {
    const now = Date.now()
    sent = sent.filter(time => now - time < minute)
    if (now < pausedUntil || sent.length >= maxPerScreen) return
    sent.push(now)
    // 待っている間に閉じたら控えは新しくなる。遅れて届いた答えは、捨てた控えに入れる。
    const saved = answers
    try {
      const response = await fetch('/api/site-search', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query }),
        credentials: 'omit',
        signal: AbortSignal.timeout(aiTimeout),
      })
      if (!response.ok) {
        // 混み合っているときは1分、AIが使えないときはこの画面の間、言葉の検索だけにする。
        if (response.status === 429) pausedUntil = now + minute
        else if (response.status !== 502) pausedUntil = Infinity
        return
      }
      const answer = await response.json() as SearchAnswer
      saved.set(key, answer)
      return answer
    } catch {
      return
    }
  }

  function announce(type: 'ai' | 'no_fit' | 'words' | 'none') {
    const key = current.key
    settledKey = key
    if (type === 'none') {
      say(`「${input.value.trim()}」に合うページは見つかりませんでした。短い言葉に変えるか、次のページからお探しください。`)
      showHelp('none')
    }
    announcer.textContent = status.textContent
    report('results', { result_type: type })
  }

  /** 入力が落ち着いたときに1回だけ、必要ならAIへ聞いて並べ直し、結果を読み上げる。 */
  async function settle() {
    updateWords()
    const key = current.key
    if (!engine || !key || settledKey === key) return
    const query = engine.isPinned(key) ? '' : searchQuery(key)
    let answer = answers.get(key)
    if (!answer && query && !reading) {
      if (!waiting.has(key)) waiting.set(key, ask(query, key).finally(() => waiting.delete(key)))
      answer = await waiting.get(key)
    }
    // 変換中に届いた答えは使わず、確定した後の予約で使う。
    if (composing || current.key !== key || searchKey(input.value) !== key || settledKey === key) return
    if (!answer || reading) return announce(current.results.length ? 'words' : 'none')
    const fits = answer.fits >= minFits
    const results = engine.rerank(current.results, answer)
    if (!results.length) return announce('none')
    current = { ...current, results }
    render()
    say(fits ? '合いそうな順に並べました' : 'ぴったり合うページは見つかりませんでした。近いページを表示しています。')
    showHelp(fits ? 'results' : 'poor')
    announce(fits ? 'ai' : 'no_fit')
  }

  function load() {
    if (engine) return Promise.resolve()
    loading ??= (async () => {
      const slow = window.setTimeout(() => say('検索の準備をしています'), 300)
      try {
        const response = await fetch('/search-index.json')
        if (!response.ok) throw new Error(String(response.status))
        engine = createSiteSearch(await response.json() as SearchIndex)
        showStart()
        if (input.value) schedule()
      } catch {
        say('検索を準備できませんでした。')
        announcer.textContent = status.textContent
        showHelp('failed')
      } finally {
        window.clearTimeout(slow)
        loading = undefined
      }
    })()
    return loading
  }

  function cancel() {
    for (const timer of timers) window.clearTimeout(timer)
  }

  function schedule() {
    cancel()
    if (composing) return
    timers = engine ? [window.setTimeout(updateWords, wordsDelay), window.setTimeout(settle, aiDelay)] : [window.setTimeout(load, wordsDelay)]
  }

  /** 予約を待たずに結果を出す。索引を待つ間に閉じたり打ち直したりしたら、何もしない。 */
  async function searchNow() {
    const { value } = input
    await load()
    if (input.value !== value || composing) return
    cancel()
    await settle()
  }

  function open() {
    if (panel!.open) return
    panel!.showModal()
    input.focus()
    report('open')
    void load()
  }

  const rows = () => [...list.querySelectorAll<HTMLAnchorElement>('a')]

  opener.addEventListener('click', open)
  opener.dataset.set = ''
  // 準備ができる前に押されていたら、ここで開く。
  if ('pressed' in opener.dataset) open()
  part('clear').addEventListener('click', () => {
    input.value = ''
    cancel()
    updateWords()
    input.focus()
  })
  part('close').addEventListener('click', () => panel.close())
  panel.addEventListener('click', event => { if (event.target === panel) panel.close() })
  // 閉じたら探した言葉を忘れる。送った回数と休む期限は、1分の上限を守るために残す。
  panel.addEventListener('close', () => {
    cancel()
    input.value = ''
    answers = new Map()
    showStart()
  })
  panel.addEventListener('scroll', () => { if (panel.scrollTop > 0) reading = true }, { passive: true })
  list.addEventListener('focusin', () => { reading = true })
  // 止めた指の下に結果が来ただけでは起きないので、mouseoverや:hoverではなくこれで見分ける。
  list.addEventListener('mousemove', () => { reading = true })
  retry.addEventListener('click', () => {
    input.focus()
    void load()
  })

  // 日本語の変換中の文字では検索しない。確定したときに1回だけ動かす。
  input.addEventListener('compositionstart', () => {
    composing = true
    cancel()
  })
  input.addEventListener('compositionend', () => {
    composing = false
    schedule()
  })
  input.addEventListener('input', schedule)
  input.addEventListener('keydown', async event => {
    if (event.isComposing || event.keyCode === 229) return
    if (event.key === 'Escape') {
      // 検索欄のEscは文字を消す操作に使われるため、1回で閉じるようにする。
      event.preventDefault()
      panel.close()
    } else if (event.key === 'ArrowDown') {
      updateWords()
      if (!shown) return
      event.preventDefault()
      rows()[0].focus()
    } else if (event.key === 'Enter') {
      event.preventDefault()
      const { value } = input
      await searchNow()
      // 待っている間に打ち直した人や、別の所へ移った人の位置は動かさない。
      if (!composing && input.value === value && document.activeElement === input) rows()[0]?.focus()
    }
  })

  examples.addEventListener('click', event => {
    const word = (event.target as Element).closest<HTMLElement>('[data-search-word]')?.dataset.searchWord
    if (!word) return
    input.value = word
    input.focus()
    void searchNow()
  })
  more.addEventListener('click', () => {
    const next = shown
    render(shown + pageSize())
    rows()[next]?.focus()
  })
  list.addEventListener('keydown', event => {
    const step = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : 0
    const index = rows().indexOf(document.activeElement as HTMLAnchorElement)
    if (!step || index < 0) return
    event.preventDefault()
    if (index + step < 0) input.focus()
    else rows()[index + step]?.focus()
  })
  list.addEventListener('click', event => {
    const link = (event.target as Element).closest<HTMLAnchorElement>('a')
    if (!link) return
    report('select', { position: Number(link.dataset.searchResult) })
    // 別のページへは通常のリンクとして移る。戻ったときに検索語と結果が残る。
    if (link.pathname !== location.pathname || !isPlainClick(event)) return
    event.preventDefault()
    panel.close()
    goTo(decodeURIComponent(link.hash.slice(1)))
  })
}

/** 今見ているページの中の見出しへ移り、キー操作と読み上げもそこから続ける。 */
function goTo(id: string) {
  const found = id ? document.getElementById(id) : null
  const target = found ?? document.querySelector<HTMLElement>('main')
  if (!target) return
  if (found) {
    // 一覧を絞り込んでいるページでは、隠れている行き先を先に見せてもらう。
    found.dispatchEvent(new Event('search:reveal', { bubbles: true }))
    openFolds(found)
    if (found instanceof HTMLDetailsElement) found.open = true
    if (location.hash.slice(1) !== encodeURIComponent(id)) location.hash = id
    found.scrollIntoView()
  } else {
    window.scrollTo({ top: 0 })
  }
  const focusable = target.matches('details') ? target.querySelector<HTMLElement>('summary')! : target
  if (focusable.tabIndex < 0) focusable.tabIndex = -1
  focusable.focus({ preventScroll: true })
}
