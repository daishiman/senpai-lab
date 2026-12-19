export function initSiteMotion() {
  const preference = matchMedia('(prefers-reduced-motion: reduce)')
  const header = document.querySelector<HTMLElement>('.site-header')
  const footer = document.querySelector<HTMLElement>('.fixed-footer')
  const numberFormat = new Intl.NumberFormat('ja-JP')
  let motion: Promise<typeof import('motion/mini')> | undefined
  let observer: IntersectionObserver | undefined
  let headerHeight = 0
  let footerHeight = 0
  let inset = 0
  let generation = 0
  const pending = new Set<HTMLElement>()

  function barSizes() {
    const top = header?.offsetHeight ?? 0
    const bottom = footer?.offsetHeight ?? 0
    if (header && footer) {
      document.documentElement.style.setProperty('--site-header-height', `${top}px`)
      document.documentElement.style.setProperty('--site-footer-height', `${bottom}px`)
    }
    const edge = Math.min(112, Math.floor(Math.max(0, innerHeight - top - bottom) / 5))
    return { top, bottom, edge }
  }

  function countUp(number: HTMLElement) {
    const total = Number(number.dataset.countUp)
    const display = number.querySelector<HTMLElement>('[data-count-animation]')
    const duration = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--motion-count'))
    if (!display || !Number.isFinite(total) || total <= 0 || duration <= 0) return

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

    // 一覧の項目はCSSでひとまとまりとして演出する。
    if (target.hasAttribute('data-motion-item')) return

    // 画面外のセクションに到達してから、軽量なアニメーション実装を取得する。
    const headings = [...target.querySelectorAll<HTMLElement>('h2')]
      .filter(heading => !heading.closest('dialog') && heading.getClientRects().length > 0)
      .slice(0, 2)
    if (!headings.length) return
    const currentGeneration = generation
    motion ??= import('motion/mini')
    void motion.then(({ animate }) => {
      const position = target.getBoundingClientRect()
      if (currentGeneration !== generation || preference.matches || document.querySelector('dialog[open]')) return
      if (position.bottom <= headerHeight || position.top >= innerHeight - footerHeight) return
      const duration = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--motion-reveal')) / 1000
      for (const heading of headings) {
        animate(heading, { opacity: [.8, 1], transform: ['translateY(8px)', 'none'] }, { duration, ease: 'easeOut' })
      }
    }).catch(() => {
      // 読み込みに失敗しても、元のページをそのまま読める。
    })
  }

  // 軽減中も既に読んだ箇所を記録し、解除後に再演出しない。
  // 固定バーの実測値は本文のスクロール位置と観測範囲で共有する。
  function observe() {
    const { top, bottom, edge } = barSizes()
    if (!('IntersectionObserver' in window) || document.querySelector('dialog[open]')) return
    if (observer && top === headerHeight && bottom === footerHeight && edge === inset) return
    observer?.disconnect()
    headerHeight = top
    footerHeight = bottom
    inset = edge
    observer = new IntersectionObserver((entries, current) => {
      if (current !== observer || document.querySelector('dialog[open]')) return
      for (const entry of entries) {
        if (!entry.isIntersecting || !(entry.target instanceof HTMLElement)) continue
        const target = entry.target
        observer?.unobserve(target)
        pending.delete(target)
        if (preference.matches) continue
        if (target.hasAttribute('data-count-up')) countUp(target)
        else reveal(target)
      }
    }, { rootMargin: `-${top}px 0px -${bottom + edge}px 0px` })
    for (const target of pending) observer.observe(target)
  }

  // ホームは背景帯、詳細はセクション、一覧は独立した項目を観測する。
  // 数字は表示されるタイミングで動かし、最初の見出しは共通CSSで一度だけ演出する。
  const { bottom, edge } = barSizes()
  for (const target of document.querySelectorAll<HTMLElement>('main [data-section-band], main section, main .work-list > article, main [data-motion-item], main [data-count-up]')) {
    const isNumber = target.hasAttribute('data-count-up')
    if (!isNumber && !target.hasAttribute('data-section-band') && target.closest('[data-section-band]')) continue
    if (isNumber || target.getBoundingClientRect().top >= innerHeight - bottom - edge) pending.add(target)
  }
  observe()
  window.addEventListener('resize', observe)
  if ('ResizeObserver' in window) {
    const observer = new ResizeObserver(observe)
    if (header) observer.observe(header)
    if (footer) observer.observe(footer)
  }
  for (const dialog of document.querySelectorAll('dialog')) {
    dialog.addEventListener('close', () => {
      observer?.disconnect()
      observer = undefined
      observe()
    })
  }
  for (const details of document.querySelectorAll<HTMLDetailsElement>('details:is(.question, .related-sources)')) {
    details.addEventListener('toggle', () => {
      details.toggleAttribute('data-motion-disclose', details.open && !preference.matches)
    })
  }

  preference.addEventListener('change', event => {
    if (!event.matches) return
    generation += 1
    for (const target of document.querySelectorAll<HTMLElement>('[data-revealed]')) {
      for (const heading of target.querySelectorAll('h2')) {
        for (const animation of heading.getAnimations()) animation.cancel()
      }
      target.removeAttribute('data-revealed')
    }
    for (const number of document.querySelectorAll<HTMLElement>('[data-counting]')) {
      const display = number.querySelector('[data-count-animation]')
      if (display) display.textContent = ''
      number.removeAttribute('data-counting')
    }
    document.querySelectorAll('[data-motion-disclose]').forEach(details => details.removeAttribute('data-motion-disclose'))
  })
}
