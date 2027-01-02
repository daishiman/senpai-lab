import { armCount, countTime, playCount, settleCount } from './count-number'

/** 動きの時間（styles/motion-primitives.css）をミリ秒で読む。ビルドは600msを.6sへ縮めるので、単位を見て直す。 */
export function motionTime(name: string) {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return parseFloat(value) * (value.endsWith('ms') ? 1 : 1000)
}

interface MotionOptions {
  scope?: ParentNode
  getInsets?: () => { top: number, bottom: number }
  resizeElements?: HTMLElement[]
}

/** 明示した要素だけを、一度だけ読み取り可能な位置で演出する。 */
export function initMotion({
  scope = document,
  getInsets = () => ({ top: 0, bottom: 0 }),
  resizeElements = [],
}: MotionOptions = {}) {
  const preference = matchMedia('(prefers-reduced-motion: reduce)')
  const listeners = new AbortController()
  const { signal } = listeners
  let observer: IntersectionObserver | undefined
  let emphasisObserver: IntersectionObserver | undefined
  let headerHeight = 0
  let inset = 0
  let bottomBar = 0
  let generation = 0
  let emphasisFreeAt = 0
  // 端に少しだけ見えている強調と、動かすまでに待つ時間。スクロールの途中で動き出さない程度に短くする。
  const glimpses = new Map<HTMLElement, number>()
  const glimpseTime = 200
  const pending = new Map<HTMLElement, HTMLElement>()
  // 強調する数字と一文。種類と理由はdata/emphasis-motion.ts。
  const emphasis = new Set([...scope.querySelectorAll<HTMLElement>('[data-count-to], [data-key-phrase]')].filter(target => !target.closest('dialog')))

  // 軽減設定の解除だけでページ冒頭の演出が再生されないようにする。
  if (preference.matches) document.documentElement.setAttribute('data-text-entry-settled', '')

  function barSizes() {
    const { top, bottom } = getInsets()
    const edge = Math.max(bottom, Math.min(112, Math.floor(Math.max(0, innerHeight - top) / 5)))
    return { top, edge, bottom }
  }

  /** 画面の外にある強調を、動き出す前の形で待たせる。見えてから値や位置が飛ぶのを防ぐ。 */
  function armEmphasis() {
    if (preference.matches || !('IntersectionObserver' in window)) return
    for (const target of emphasis) {
      const box = target.getBoundingClientRect()
      if (!target.getClientRects().length) continue
      if (target.hasAttribute('data-count-to')) {
        if (box.top >= innerHeight || box.bottom <= 0) armCount(target)
      } else if (box.top >= innerHeight) {
        target.setAttribute('data-key-wait', '')
      } else {
        // 既に見えている一文は途中から動かさない。冒頭の一文はCSSが読み込み直後に動かす。
        emphasis.delete(target)
        if (target.dataset.keyPhrase === 'entry') emphasisFreeAt = performance.now() + motionTime('--motion-open') + motionTime('--motion-emphasis')
      }
    }
  }

  /** 目が散らからないよう、強調は見えた順に1つずつ動かす。 */
  function playEmphasis(target: HTMLElement) {
    const currentGeneration = generation
    const now = performance.now()
    const wait = Math.max(0, emphasisFreeAt - now)
    const counts = target.hasAttribute('data-count-to')
    emphasisFreeAt = now + wait + (counts ? countTime(target) : motionTime('--motion-emphasis'))
    setTimeout(() => {
      if (signal.aborted || currentGeneration !== generation) return
      if (counts) return playCount(target)
      target.removeAttribute('data-key-wait')
      target.setAttribute('data-revealed', '')
    }, wait)
  }

  function startEmphasis(target: HTMLElement) {
    // ダイアログが閉じると監視し直すので、開いている間は見送る。
    if (signal.aborted || document.querySelector('dialog[open]') || !emphasis.delete(target)) return
    clearTimeout(glimpses.get(target))
    emphasisObserver?.unobserve(target)
    if (!preference.matches) playEmphasis(target)
  }

  // 軽減中も既に読んだ箇所を記録し、解除後に再演出しない。
  // 固定ヘッダーの実測値は本文のスクロール位置と観測範囲で共有する。
  function observe() {
    const { top, edge, bottom } = barSizes()
    if (!('IntersectionObserver' in window) || document.querySelector('dialog[open]')) return
    if (observer && top === headerHeight && edge === inset && bottom === bottomBar) return
    observer?.disconnect()
    emphasisObserver?.disconnect()
    headerHeight = top
    inset = edge
    bottomBar = bottom
    // 半分見えたらすぐ動かす。端に少しだけ見えたまま止まったときも、開始の額を残さず動かす。
    emphasisObserver = new IntersectionObserver((entries, current) => {
      if (current !== emphasisObserver || document.querySelector('dialog[open]')) return
      for (const { target, isIntersecting, intersectionRatio } of entries) {
        if (!(target instanceof HTMLElement)) continue
        clearTimeout(glimpses.get(target))
        if (!isIntersecting) continue
        if (intersectionRatio >= .5) startEmphasis(target)
        else glimpses.set(target, window.setTimeout(startEmphasis, glimpseTime, target))
      }
    }, { rootMargin: `-${top}px 0px -${bottom}px 0px`, threshold: [0, .5] })
    for (const target of emphasis) emphasisObserver.observe(target)
    observer = new IntersectionObserver((entries, current) => {
      if (current !== observer || document.querySelector('dialog[open]')) return
      for (const entry of entries) {
        if (!entry.isIntersecting || !(entry.target instanceof HTMLElement)) continue
        const target = pending.get(entry.target)
        if (!target) continue
        observer?.unobserve(entry.target)
        pending.delete(entry.target)
        if (!preference.matches) target.setAttribute('data-revealed', '')
      }
    }, { rootMargin: `-${top}px 0px -${edge}px 0px` })
    for (const element of pending.keys()) observer.observe(element)
  }

  // 明示的に選択した演出だけ。通常の本文、一覧、操作とは独立させる。
  const { edge } = barSizes()
  for (const target of scope.querySelectorAll<HTMLElement>('[data-motion-band], [data-motion-flow-step]')) {
    if (target.closest('dialog')) continue
    const element = target.querySelector<HTMLElement>(':scope > [data-motion-anchor]') ?? target
    if (target.hasAttribute('data-motion-flow-step') ||element.getBoundingClientRect().top >= innerHeight - edge) pending.set(element, target)
  }
  armEmphasis()
  observe()
  window.addEventListener('resize', observe, { signal })
  const resizeObserver = 'ResizeObserver' in window ? new ResizeObserver(observe) : undefined
  for (const element of resizeElements) resizeObserver?.observe(element)
  for (const dialog of document.querySelectorAll('dialog')) {
    dialog.addEventListener('close', () => {
      observer?.disconnect()
      observer = undefined
      observe()
    }, { signal })
  }
  for (const details of scope.querySelectorAll<HTMLDetailsElement>('details[data-motion-disclosure]')) {
    details.addEventListener('toggle', () => {
      details.toggleAttribute('data-motion-disclose', details.open && !preference.matches)
    }, { signal })
  }

  function settle() {
    generation += 1
    document.documentElement.setAttribute('data-text-entry-settled', '')
    for (const target of scope.querySelectorAll<HTMLElement>('[data-revealed]')) {
      target.removeAttribute('data-revealed')
    }
    scope.querySelectorAll<HTMLElement>('[data-counting]').forEach(settleCount)
    scope.querySelectorAll('[data-landed]').forEach(number => number.removeAttribute('data-landed'))
    scope.querySelectorAll('[data-key-wait]').forEach(phrase => phrase.removeAttribute('data-key-wait'))
    scope.querySelectorAll('[data-motion-disclose]').forEach(details => details.removeAttribute('data-motion-disclose'))
  }
  preference.addEventListener('change', event => {
    if (event.matches) settle()
    else armEmphasis()
  }, { signal })

  return () => {
    listeners.abort()
    observer?.disconnect()
    emphasisObserver?.disconnect()
    resizeObserver?.disconnect()
    pending.clear()
    settle()
  }
}
