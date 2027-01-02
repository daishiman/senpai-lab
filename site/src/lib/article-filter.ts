import { createArticleIndex } from './article-directory'
import { showChoice, showResults } from './find-bar'
import { isPlainClick } from './navigation'

const allHash = '#reading-list'

export function setupArticleFilter() {
  const directory = document.querySelector<HTMLElement>(allHash)!
  const search = directory.querySelector<HTMLElement>('[data-reading-search]')!
  const input = search.querySelector<HTMLInputElement>('input')!
  const result = directory.querySelector<HTMLElement>('[data-reading-result]')!
  const empty = directory.querySelector<HTMLElement>('[data-reading-empty]')!
  const tabs = [...directory.querySelectorAll<HTMLAnchorElement>('[data-find-tab]')]
  const items = [...directory.querySelectorAll<HTMLElement>('[data-article-text]')].map(element => ({
    element,
    details: element.querySelector<HTMLDetailsElement>('[data-article-chapters]'),
    chapters: [...element.querySelectorAll<HTMLElement>('[data-chapter-text]')],
  }))
  const groups = [...directory.querySelectorAll<HTMLElement>('[data-reading-group]')].map(element => ({
    element,
    hash: '#' + element.id,
    older: element.querySelector<HTMLDetailsElement>('[data-reading-older]'),
    items: items.filter(item => element.contains(item.element)),
  }))
  const find = createArticleIndex(items.map(({ element, chapters }) => ({
    body: element.dataset.articleText!,
    chapters: chapters.map(chapter => chapter.dataset.chapterText!),
  })))

  let selected = allHash
  let applied = ''
  // 読む人が自分で開いた章の一覧は、検索を消しても閉じない。
  const openedBySearch = new Set<HTMLDetailsElement>()

  function leaveCategory() {
    selected = allHash
    if (groups.some(group => group.hash === location.hash)) history.replaceState(history.state, '', allHash)
  }

  function render() {
    applied = input.value
    const hits = find(applied)
    // 検索は全分類が対象。タブとURLの分類も「すべて」にそろえる（検索語はURLに入れない）。
    if (hits) leaveCategory()
    const visible = new Set(items.filter((_, position) => !hits || hits.has(position)))
    let shown = 0
    for (const group of groups) {
      const matching = selected === allHash || selected === group.hash ? group.items.filter(item => visible.has(item)) : []
      shown += matching.length
      group.element.hidden = matching.length === 0
      if (group.older) {
        const expanded = !!hits || selected !== allHash
        group.older.toggleAttribute('data-expanded', expanded)
        group.older.open = expanded
        group.older.hidden = !matching.some(item => group.older!.contains(item.element))
      }
    }
    items.forEach((item, position) => {
      const hitChapters = hits?.get(position) ?? []
      item.element.hidden = !visible.has(item)
      item.chapters.forEach((chapter, i) => chapter.toggleAttribute('data-hit', hitChapters.includes(i)))
      if (!item.details) return
      if (hitChapters.length) {
        if (!item.details.open) {
          item.details.open = true
          openedBySearch.add(item.details)
        }
      } else if (openedBySearch.delete(item.details)) {
        item.details.open = false
      }
    })
    for (const tab of tabs) {
      if (tab.hash === selected) tab.setAttribute('aria-current', 'true')
      else tab.removeAttribute('aria-current')
    }
    showChoice(selected)
    empty.hidden = shown > 0
    result.textContent = hits || selected !== allHash ? `${shown}件／全${items.length}件` : `全${items.length}件の読みもの`
  }

  function select(hash: string) {
    if (!tabs.some(tab => tab.hash === hash)) return false
    input.value = ''
    selected = hash
    render()
    return true
  }

  document.addEventListener('click', event => {
    if (!isPlainClick(event) || !(event.target instanceof Element)) return
    const link = event.target.closest<HTMLAnchorElement>('a[href^="#"]')
    if (!link || !select(link.hash)) return
    const isTab = tabs.includes(link)
    // 続けて別のタブを選べるよう、タブでは結果の先頭が隠れているときだけ画面を送る。目次などのリンクは通常どおり移動する。
    if (isTab) event.preventDefault()
    const current = isTab ? location.hash || allHash : location.hash
    // 同じURLのままなら履歴が増えないため、消した検索語が戻る操作で復活しないよう今の履歴を直す。
    if (current === link.hash) saveQuery()
    else if (isTab) history.pushState(null, '', link.hash)
    // 戻ったときに元の位置へ戻れるよう、履歴を足したあとで送る。
    if (isTab) showResults()
  })
  // 記事を読んで戻ったときに検索結果へ戻れるよう、検索語を履歴の1件ごとに残す（URLには出さない）。
  const savedQuery = (): string => history.state?.readingQuery ?? ''
  const saveQuery = () => history.replaceState({ ...history.state, readingQuery: input.value }, '')
  const applySearch = () => {
    render()
    saveQuery()
    showResults()
  }
  const followUrl = () => {
    const query = savedQuery()
    if (query) {
      if (query === input.value) return
      input.value = query
      render()
      return
    }
    // 検索する前の一覧へ戻ったら、検索結果も残さない。ページ内のほかの章への移動では、検索結果を消さない。
    const hash = location.hash || allHash
    if ((hash !== selected || input.value) && select(hash)) return
    if (input.value && typeof history.state?.readingQuery === 'string') {
      input.value = ''
      render()
    }
  }
  window.addEventListener('popstate', followUrl)
  window.addEventListener('hashchange', followUrl)

  input.addEventListener('input', event => {
    if (!(event instanceof InputEvent && event.isComposing)) applySearch()
  })
  input.addEventListener('compositionend', applySearch)
  search.querySelector('[data-reading-clear]')!.addEventListener('click', () => {
    input.value = ''
    leaveCategory()
    applySearch()
    input.focus()
  })
  // 戻ったときにブラウザーが入力欄だけを復元した場合も、一覧をそろえる。
  window.addEventListener('pageshow', () => {
    if (input.value !== applied) render()
  })

  input.value ||= savedQuery()
  if (input.value) render()
  else if (location.hash !== allHash && select(location.hash)) document.querySelector(location.hash)?.scrollIntoView()
}
