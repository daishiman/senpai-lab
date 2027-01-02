import { collectQuestions, faqHash, questionId } from './faq-anchor'
import { isPlainClick } from './navigation'
import { openedQuestions, markOpened } from './faq-history'
import { suggestFaqIds } from './faq-suggestions'
import { openFolds } from './more-fold'

type Question = HTMLDetailsElement
type Journey = { lastMatch: number; trail: string[]; depth: number; key: number }

type Directory = {
  byId: Map<string, Question>
  reveal: (target: Question, restore: boolean) => void
}

export function setupFaqJourney(directory?: Directory) {
  const questions = directory?.byId ?? collectQuestions(document)
  const previews = new Map([...document.querySelectorAll<HTMLTemplateElement>('template[data-preview]')]
    .map(template => [template.dataset.preview!, template] as const))
  const neighbors = new Map<string, string[]>()
  for (const [id, question] of questions) {
    neighbors.set(id, JSON.parse(question.querySelector<HTMLElement>('[data-next]')?.dataset.next ?? '[]'))
  }
  const labelOf = (id: string) => questions.get(id)?.querySelector('.question-text')?.textContent
    ?? previews.get(id)?.dataset.title
  let active: Journey | undefined
  let serial = Date.now()

  function showLinks(root: Question) {
    const box = root.querySelector<HTMLElement>('[data-next]')
    if (!box) return
    const id = root.dataset.faqId!
    const trail = active && active.trail[active.depth] === id ? active.trail.slice(0, active.depth + 1) : [id]
    const candidates = (neighbors.get(id) ?? []).filter(id => questions.has(id) || previews.has(id))
    const hits = new Set(candidates.filter(id => questions.get(id)?.closest('[data-faq-matches]')))
    const ids = suggestFaqIds(candidates, openedQuestions(), trail, neighbors, hits)
    const group = box.querySelector<HTMLElement>('[data-suggestions]')!
    const list = group.querySelector('ul')!
    // 関連候補をすべて読んだ掲載元では、同じ質問を繰り返さず一覧へ案内する。
    const directoryLink = box.querySelector<HTMLElement>('[data-faq-directory-link]')
    if (directoryLink) directoryLink.hidden = ids.length > 0
    box.hidden = !ids.length && !directoryLink
    group.hidden = !ids.length
    const links = [...list.querySelectorAll('a')]
    if (links.length === ids.length && ids.every((id, i) => links[i].dataset.suggest === id)) return

    list.replaceChildren()
    for (const id of ids) {
      const link = document.createElement('a')
      link.href = (questions.has(id) ? '' : '/faq/') + faqHash(id)
      link.dataset.suggest = id
      link.className = 'text-link'
      const label = document.createElement('span')
      label.textContent = labelOf(id) ?? ''
      link.append(label)
      const row = document.createElement('li')
      row.append(link)
      list.append(row)
    }
  }

  function refresh() {
    for (const question of document.querySelectorAll<Question>('details[data-faq-id][open]')) showLinks(question)
  }

  // 一つの質問には一つの回答。関連リンクも共有URLも本来の見出しを開く。
  function show(question: Question, restore = false) {
    directory?.reveal(question, restore)
    openFolds(question)
    question.open = true
    const summary = question.querySelector('summary')!
    summary.focus({ preventScroll: true })
    const reveal = () => {
      if (question.open && document.activeElement === summary) {
        question.scrollIntoView({ block: 'start', behavior: 'instant' })
      }
    }
    // 戻る・進むでブラウザーが以前の読書位置を復元した後にも見出しを表示する。
    // 離れた質問は、面が上がりきる前の位置を目指して手前で止まるため、上がりきった次の描画でもう一度合わせる。
    // 回答が開いて伸びた分のずれが1枚も映らないよう、描画の前にも合わせる。
    reveal()
    requestAnimationFrame(() => {
      reveal()
      requestAnimationFrame(reveal)
    })
  }

  function clearCurrent(question: Question) {
    question.removeAttribute('data-current')
    question.querySelector<HTMLElement>('[data-question-history]')!.hidden = true
  }

  function reset() {
    if (!active) return
    clearCurrent(questions.get(active.trail[active.depth])!)
    active = undefined
  }
  document.addEventListener('faq:reset', () => {
    reset()
    if (questions.has(questionId(location.hash) ?? '')) {
      history.replaceState(history.state, '', location.pathname + location.search)
    }
  })

  function move(journey: Journey, depth: number) {
    const previous = questions.get(journey.trail[journey.depth])!
    const target = questions.get(journey.trail[depth])!
    previous.open = false
    clearCurrent(previous)
    journey.depth = depth
    target.toggleAttribute('data-current', depth > 0)
    target.querySelector<HTMLElement>('[data-question-history]')!.hidden = !depth
    target.querySelector<HTMLElement>('[data-origin]')!.hidden = depth < 2
    show(target, depth <= journey.lastMatch)
    refresh()
  }

  function follow(root: Question, target: Question) {
    if (!active || active.trail[active.depth] !== root.dataset.faqId) {
      reset()
      active = { key: ++serial, depth: 0, trail: [root.dataset.faqId!], lastMatch: -1 }
      // 手で別の質問を開き直した場合、直前の質問のURLを起点に残さない。
      const origin = location.hash ? faqHash(root.dataset.faqId!) : location.href
      history.replaceState({ ...history.state, faqJourney: active.key, depth: 0 }, '', origin)
    }
    const depth = active.depth + 1
    active.trail.length = depth
    if (root.closest('[data-faq-matches]')) active.lastMatch = depth - 1
    active.trail.push(target.dataset.faqId!)
    history.pushState({ ...history.state, faqJourney: active.key, depth }, '', faqHash(target.dataset.faqId!))
    move(active, depth)
  }

  window.addEventListener('popstate', event => {
    if (!active) return
    const { faqJourney, depth } = event.state ?? {}
    if (faqJourney !== active.key || !active.trail[depth]) {
      reset()
      return
    }
    move(active, depth)
  })

  document.addEventListener('click', event => {
    if (!isPlainClick(event) || !(event.target instanceof Element)) return
    const link = event.target.closest<HTMLAnchorElement>('a[data-suggest]')
    if (link) {
      // 別のページにある質問はリンク本来の遷移に任せる。
      const target = questions.get(link.dataset.suggest!)
      if (!target) return
      follow(link.closest<Question>('[data-faq-id]')!, target)
      event.preventDefault()
    } else if (active && event.target.closest('[data-back], [data-origin]')) {
      history.go(event.target.closest('[data-origin]') ? -active.depth : -1)
    }
  })

  for (const [id, question] of questions) {
    question.addEventListener('toggle', () => {
      if (!question.open) return
      markOpened(id)
      refresh()
    })
  }

  function openLinkedAnswer() {
    const target = questions.get(questionId(location.hash) ?? '')
    if (!target) return
    for (const question of questions.values()) {
      if (question !== target) question.open = false
    }
    show(target)
  }
  // 初回はブラウザー自身のアンカー移動が完了してからフォーカスを合わせる。
  if (document.readyState === 'complete') openLinkedAnswer()
  else window.addEventListener('load', () => requestAnimationFrame(openLinkedAnswer), { once: true })
  window.addEventListener('hashchange', () => {
    // 履歴移動後にブラウザーがフォーカスを外す場合も、戻り先の質問を優先する。
    if (active && history.state?.faqJourney === active.key) {
      show(questions.get(active.trail[active.depth])!)
    } else {
      openLinkedAnswer()
    }
  })
}
