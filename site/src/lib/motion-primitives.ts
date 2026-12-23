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
  const numberFormat = new Intl.NumberFormat('ja-JP')
  let motion: Promise<typeof import('motion/mini')> | undefined
  let observer: IntersectionObserver | undefined
  let headerHeight = 0
  let inset = 0
  let generation = 0
  const pending = new Map<HTMLElement, HTMLElement>()

  // 軽減設定の解除だけでページ冒頭の演出が再生されないようにする。
  if (preference.matches) document.documentElement.setAttribute('data-text-entry-settled', '')

  function barSizes() {
    const { top, bottom } = getInsets()
    const edge = Math.max(bottom, Math.min(112, Math.floor(Math.max(0, innerHeight - top) / 5)))
    return { top, edge }
  }

  function countUp(number: HTMLElement) {
    const total = Number(number.dataset.countUp)
    const display = number.querySelector<HTMLElement>('[data-count-animation]')
    const duration = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--motion-count'))
    if (!display || !Number.isFinite(total) || total <= 0 || !Number.isFinite(duration) || duration <= 0) return

    const start = performance.now()
    display.textContent = '0'
    number.setAttribute('data-counting', '')
    const tick = (now: number) => {
      if (!number.hasAttribute('data-counting')) return
      const progress = Math.min(1, (now - start) / duration)
      if (preference.matches || progress >= 1) {
        display.textContent = ''
        number.removeAttribute('data-counting')
        return
      }
      const value = numberFormat.format(Math.round(total * (1 - (1 - progress) ** 2)))
      if (display.textContent !== value) display.textContent = value
      requestAnimationFrame(tick)
    }
    requestAnimationFrame(tick)
  }

  function reveal(target: HTMLElement) {
    target.setAttribute('data-revealed', '')

    // 初回の光が終わった後、ホバーやフォーカスで通常の反応を再利用できるようにする。
    if (target.hasAttribute('data-motion-cta')) {
      target.addEventListener('animationend', () => target.removeAttribute('data-revealed'), { once: true, signal })
    }

    // 意図を明示した見出しが読める位置に来た時だけMotionを取得する。
    if (target.dataset.textMotion !== 'reveal') return
    const currentGeneration = generation
    motion ??= import('motion/mini')
    void motion.then(({ animate }) => {
      const position = target.getBoundingClientRect()
      if (signal.aborted || currentGeneration !== generation || preference.matches || document.querySelector('dialog[open]')) return
      if (!target.getClientRects().length || position.bottom <= headerHeight || position.top >= innerHeight) return
      const duration = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--motion-reveal')) / 1000
      animate(target, { transform: ['translateY(6px)', 'none'] }, { duration, ease: 'easeOut' })
    }).catch(() => {
      // 読み込みに失敗しても、元のページをそのまま読める。
    })
  }

  // 軽減中も既に読んだ箇所を記録し、解除後に再演出しない。
  // 固定ヘッダーの実測値は本文のスクロール位置と観測範囲で共有する。
  function observe() {
    const { top, edge } = barSizes()
    if (!('IntersectionObserver' in window) || document.querySelector('dialog[open]')) return
    if (observer && top === headerHeight && edge === inset) return
    observer?.disconnect()
    headerHeight = top
    inset = edge
    observer = new IntersectionObserver((entries, current) => {
      if (current !== observer || document.querySelector('dialog[open]')) return
      for (const entry of entries) {
        if (!entry.isIntersecting || !(entry.target instanceof HTMLElement)) continue
        const target = pending.get(entry.target)
        if (!target) continue
        observer?.unobserve(entry.target)
        pending.delete(entry.target)
        if (preference.matches) continue
        if (target.hasAttribute('data-count-up')) countUp(target)
        else reveal(target)
      }
    }, { rootMargin: `-${top}px 0px -${edge}px 0px` })
    for (const element of pending.keys()) observer.observe(element)
  }

  // 明示的に選択した演出だけ。通常の本文、一覧、操作とは独立させる。
  const { edge } = barSizes()
  for (const target of scope.querySelectorAll<HTMLElement>('[data-motion-band], [data-count-up], [data-text-motion="reveal"], [data-motion-flow-step], [data-motion-cta]')) {
    if (target.closest('dialog')) continue
    const element = target.querySelector<HTMLElement>(':scope > [data-motion-anchor]') ?? target
    const observeVisible = target.matches('[data-count-up], [data-motion-flow-step], [data-motion-cta]')
    if (observeVisible || element.getBoundingClientRect().top >= innerHeight - edge) pending.set(element, target)
  }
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
    for (const heading of scope.querySelectorAll<HTMLElement>('[data-text-motion="reveal"][data-revealed]')) {
      for (const animation of heading.getAnimations()) animation.cancel()
    }
    for (const target of scope.querySelectorAll<HTMLElement>('[data-revealed]')) {
      target.removeAttribute('data-revealed')
    }
    for (const number of scope.querySelectorAll<HTMLElement>('[data-counting]')) {
      const display = number.querySelector('[data-count-animation]')
      if (display) display.textContent = ''
      number.removeAttribute('data-counting')
    }
    scope.querySelectorAll('[data-motion-disclose]').forEach(details => details.removeAttribute('data-motion-disclose'))
  }
  preference.addEventListener('change', event => {
    if (event.matches) settle()
  }, { signal })

  return () => {
    listeners.abort()
    observer?.disconnect()
    resizeObserver?.disconnect()
    pending.clear()
    settle()
  }
}
