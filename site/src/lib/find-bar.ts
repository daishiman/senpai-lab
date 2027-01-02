// ヘッダーの下に残る検索・分類バー（FindBar.astro）の共通の動き。
// 何を探して何を隠すかは、ページごとの処理（article-filter / faq-directory）が受け持つ。
import { oncePerFrame } from './viewport'

const findBar = () => document.querySelector<HTMLElement>('[data-find-bar]')

export function setupFindBar() {
  const bar = findBar()
  if (!bar) return
  const select = bar.querySelector<HTMLSelectElement>('[data-find-select]')!
  const header = document.querySelector<HTMLElement>('.site-header')

  // 選択欄は、対応する分類のリンクを押したのと同じにする。履歴・検索の復元・計測を二重に作らない。
  select.addEventListener('change', () => {
    const links = document.querySelectorAll<HTMLAnchorElement>('[data-find-tab], [data-page-outline] a[href^="#"]')
    ;[...links].find(link => link.hash === select.value)?.click()
  })

  // 本文が下を通っている間だけ影を付け、手前に浮いていることを示す。
  const queue = oncePerFrame(() => {
    const stuck = getComputedStyle(bar).position === 'sticky' && scrollY > 0 &&
      bar.getBoundingClientRect().top <= (header?.getBoundingClientRect().bottom ?? 0) + 1
    bar.toggleAttribute('data-stuck', stuck)
  })
  window.addEventListener('scroll', queue, { passive: true })
  window.addEventListener('resize', queue)
  queue()
}

/** 選択欄の表示を、いまの分類に合わせる。一覧にない値のときは先頭の案内に戻す。 */
export function showChoice(href: string) {
  const select = findBar()?.querySelector<HTMLSelectElement>('[data-find-select]')
  if (!select) return
  select.value = [...select.options].some(option => option.value === href) ? href : ''
}

/** 一覧の途中で検索・分類を変えたとき、結果の先頭がバーのすぐ下に来るよう送る。先頭が見えていれば動かさない。 */
export function showResults() {
  const bar = findBar()
  const result = bar?.nextElementSibling
  if (!bar || !result) return
  if (result.getBoundingClientRect().top < bar.getBoundingClientRect().bottom - 1) {
    result.scrollIntoView({ block: 'start', behavior: 'instant' })
  }
}
