import { collectQuestions, questionId } from './faq-anchor'
import { isPlainClick } from './navigation'
import { createFaqIndex } from './faq-ranking'
import { clearFaqHistory, openedQuestions } from './faq-history'
import { faqSearchTerms } from './faq-search'
import { showChoice, showResults } from './find-bar'
import { openFolds } from './more-fold'

export function setupFaqSearch() {
  const search = document.querySelector<HTMLElement>('[data-faq-search]')!
  const input = search.querySelector<HTMLInputElement>('input')!
  const directory = document.querySelector<HTMLElement>('.faq-directory')!
  const result = directory.querySelector<HTMLElement>('[data-faq-result]')!
  const empty = directory.querySelector<HTMLElement>('[data-faq-empty]')!
  const matches = directory.querySelector<HTMLElement>('[data-faq-matches]')!
  const top = matches.querySelector<HTMLElement>('[data-top]')!
  const more = matches.querySelector<HTMLDetailsElement>('[data-more]')!
  const rest = more.querySelector<HTMLElement>('[data-rest]')!
  const related = matches.querySelector<HTMLDetailsElement>('[data-pages]')!
  const categories = directory.querySelectorAll<HTMLElement>('.faq-category')

  // 一覧の質問自体を移動する。回答・動画・リンク先IDを複製しない。
  const byId = collectQuestions(directory)
  const questions = [...byId.values()]
  const index = createFaqIndex(questions.map(element => ({
    id: element.dataset.faqId!,
    question: element.querySelector('.question-text')!.textContent ?? '',
    answer: element.querySelector('.faq-body')!.textContent ?? '',
    hints: element.dataset.faqTerms ?? '',
    topic: element.dataset.faqTopic!,
  })))
  const pages = [...related.querySelectorAll<HTMLElement>('[data-page-topic]')]
  const pageIndex = createFaqIndex(pages.map((element, i) => ({
    id: String(i),
    question: element.textContent ?? '',
    answer: element.dataset.description ?? '',
    hints: element.dataset.hints ?? '',
    topic: element.dataset.pageTopic!,
  })))

  const original = new Map<HTMLDetailsElement, Comment>()
  const count = questions.length
  let previous = ''
  let lastTopic = ''
  let pendingTopic = ''

  // 検索語と順番をURL・履歴データ・ストレージに入れず、今の画面でだけ復元する。
  let savedSearch: { value: string; order: string[]; opened: string[]; more: boolean; related: boolean } | undefined
  function rememberSearch() {
    const ordered = [...matches.querySelectorAll<HTMLDetailsElement>('[data-faq-id]')]
    savedSearch = {
      value: input.value,
      order: ordered.map(q => q.dataset.faqId!),
      opened: ordered.filter(q => q.open).map(q => q.dataset.faqId!),
      more: more.open,
      related: related.open,
    }
  }
  function restoreSearch() {
    if (!savedSearch || input.value === savedSearch.value) return
    input.value = savedSearch.value
    apply(savedSearch.order)
    more.open = savedSearch.more
    related.open = savedSearch.related
    for (const id of savedSearch.opened) byId.get(id)!.open = true
  }

  function apply(order?: string[]) {
    if (!order) {
      savedSearch = undefined
      if (history.state?.faqSearchReturn) {
        history.replaceState({ ...history.state, faqSearchReturn: false }, '')
      }
      document.dispatchEvent(new Event('faq:reset'))
    }
    const query = input.value.trim()
    // 文字変換中・同じ文の追記を別の検索として数えない。入力文はこのページの中だけで使う。
    if (previous && pendingTopic && (!query || (!query.startsWith(previous) && !previous.startsWith(query)))) {
      lastTopic = pendingTopic
    }
    previous = query
    const terms = faqSearchTerms(query)
    const searching = terms.length > 0
    const recentTopics = lastTopic ? [lastTopic, ...openedQuestions()] : openedQuestions()
    const ids = order ?? index.searchTerms(terms, recentTopics)
    const paths = pageIndex.searchTerms(terms).slice(0, 3)
    pendingTopic = ids[0] ?? ''

    const hits = new Set(ids)
    for (const [element, slot] of original) {
      if (hits.has(element.dataset.faqId!)) continue
      element.open = false
      slot.replaceWith(element)
      original.delete(element)
    }
    more.open = related.open = false
    for (const category of categories) category.hidden = searching
    const found = ids.length > 0 || paths.length > 0
    matches.hidden = !searching || !found
    empty.hidden = !searching || found
    result.textContent = searching
      ? ids.length + '件／全' + count + '件' + (paths.length ? '　関連ページ' + paths.length + '件' : '')
      : '全' + count + '件の質問'

    for (const element of questions) {
      const hide = searching && !hits.has(element.dataset.faqId!)
      if (element.hidden !== hide) element.hidden = hide
    }
    ids.forEach((id, rank) => {
      const element = byId.get(id)!
      if (!original.has(element)) {
        const slot = document.createComment('faq')
        element.replaceWith(slot)
        original.set(element, slot)
      }
      element.open = false
      const container = rank < 3 ? top : rest
      const position = rank < 3 ? rank : rank - 3
      if (container.children[position] !== element) container.insertBefore(element, container.children.item(position))
    })
    more.hidden = ids.length <= 3
    more.querySelector('.more-label')!.textContent = 'ほかの質問も見る（' + Math.max(0, ids.length - 3) + '件）'
    related.hidden = !paths.length
    for (const item of pages) {
      if (!item.hidden) item.hidden = true
    }
    for (const path of paths) {
      const item = pages[Number(path)]
      item.hidden = false
      item.parentElement!.append(item)
    }
  }

  function clear() {
    input.value = ''
    apply()
  }
  const applySearch = () => {
    apply()
    showResults()
  }
  input.addEventListener('input', event => {
    if (!(event instanceof InputEvent && event.isComposing)) applySearch()
  })
  input.addEventListener('compositionend', applySearch)
  // 目次が「いま読んでいる分野」を見つけたら、選択欄にも同じ分野を表示する。
  document.addEventListener('outline:current', event => showChoice((event as CustomEvent<string>).detail))
  // 開いた質問があれば直前の絞り込みよりも優先する。
  directory.addEventListener('toggle', event => {
    if (event.target instanceof HTMLDetailsElement && event.target.open && event.target.dataset.faqId) {
      lastTopic = pendingTopic = ''
    }
  }, true)
  search.querySelector('[data-faq-clear]')?.addEventListener('click', () => {
    clear()
    clearFaqHistory()
    lastTopic = pendingTopic = ''
    for (const element of directory.querySelectorAll<HTMLDetailsElement>('details[open]')) element.open = false
    showResults()
    input.focus()
  })

  // 目次、候補、戻る操作のどれからでも本来の分野に移動できるようにする。
  function reveal(hash: string, fromOutline = false) {
    if (!hash) return null
    let id: string
    try {
      id = decodeURIComponent(hash.slice(1))
    } catch {
      return null
    }
    const target = document.getElementById(id)
    if (!target || !directory.contains(target)) return null
    if (input.value && target.closest('[hidden]')) {
      // 絞り込み対象外の質問は本来の分野に移動。元の並びはこの画面内だけに保持する。
      if (fromOutline) history.replaceState({ ...history.state, faqSearchReturn: true }, '')
      rememberSearch()
      input.value = ''
      apply([])
    }
    const fold = target.closest('.faq-category')?.querySelector<HTMLDetailsElement>('.faq-fold')
    if (fold) fold.open = true
    openFolds(target)
    if (target instanceof HTMLDetailsElement && target.dataset.faqId) target.open = true
    return target
  }
  document.addEventListener('click', event => {
    if (!isPlainClick(event) || !(event.target instanceof Element)) return
    const link = event.target.closest<HTMLAnchorElement>('a[href^="#"]:not([data-suggest])')
    if (link) reveal(link.hash, true)
  })
  // サイト内検索で選んだ質問は、目次と同じように、絞り込みを解いて見せる。
  directory.addEventListener('search:reveal', event => reveal('#' + (event.target as Element).id, true))
  window.addEventListener('popstate', event => {
    if (event.state?.faqSearchReturn) restoreSearch()
  })
  window.addEventListener('pageshow', event => {
    if (event.persisted) {
      lastTopic = pendingTopic = ''
      if (input.value !== previous) apply()
      if (!input.value) reveal(location.hash)
    }
  })
  function revealSection() {
    if (!byId.has(questionId(location.hash) ?? '')) reveal(location.hash)?.scrollIntoView()
  }
  window.addEventListener('hashchange', revealSection)
  if (input.value) apply()
  revealSection()
  return {
    byId,
    reveal(target: HTMLDetailsElement, restore: boolean) {
      if (restore) restoreSearch()
      reveal('#' + target.id)
    },
  }
}
