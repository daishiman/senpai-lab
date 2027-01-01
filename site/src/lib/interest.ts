import catalog from '../data/interest.json'

// 日報と共通の許可条件。外部記事の形式から外れたら、ドメインだけを渡す。
const article = new RegExp(catalog.referrerPaths.article)
const excluded = new RegExp(catalog.referrerPaths.exclude)
const note = new RegExp(catalog.referrerPaths.note)

export function safeReferrer(value: string, origin: string, publicPaths: ReadonlySet<string>) {
  if (!value) return ''
  try {
    const url = new URL(value)
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) return ''
    if (url.origin === origin) return publicPaths.has(url.pathname) ? origin + url.pathname : ''
    const keep = (article.test(url.pathname) && !excluded.test(url.pathname))
      || (url.hostname === 'note.com' && note.test(url.pathname))
    return keep ? url.origin + url.pathname : url.origin
  } catch {
    return ''
  }
}

// publicPaths はビルド時に確定した自サイトの公開ページ。完全一致する場合だけ、長いページ名を識別子と見なさない。
export function safeInterestDestination(href: string, base: string, publicPaths: ReadonlySet<string> = new Set()) {
  let target: URL
  try {
    target = new URL(href, base)
  } catch {
    return undefined
  }
  if (target.protocol === 'mailto:') return 'mailto:'
  if (target.protocol === 'tel:') return 'tel:'
  if (target.protocol !== 'http:' && target.protocol !== 'https:') return undefined

  const internal = target.origin === new URL(base).origin
  if (internal && publicPaths.has(target.pathname)) return target.pathname

  const path = target.pathname.split('/').map(segment => {
    let decoded = segment
    try { decoded = decodeURIComponent(segment) } catch { /* malformed escapes are retained as opaque */ }
    const containsPersonalValue = /[\w.+-]+@[\w.-]+\.[a-z]{2,}/i.test(decoded)
      || /(?<!\w)\+?\d[\d ()-]{7,}\d(?!\w)/.test(decoded)
      || /^\d{5,}$/.test(decoded)
      || /^[0-9a-f]{8}-[0-9a-f-]{27,}$/i.test(decoded)
      || /^[A-Za-z0-9_-]{24,}$/.test(decoded)
    return containsPersonalValue ? ':redacted' : segment.slice(0, 100)
  }).join('/').slice(0, 240)

  return internal ? path : `${target.origin}${path}`
}

export function createInterestRecorder(record: (event: string, parameters?: Record<string, string>) => void, allowed: () => boolean, publicPaths: ReadonlySet<string> = new Set()) {
  const shownLinks = new Set<string>()
  const clickedLinks = new Set<string>()
  const shownSections = new Set<string>()
  const readSections = new Set<string>()
  const timers = new Map<Element, number>()
  let barLinks: IntersectionObserver | undefined
  let bodyLinks: IntersectionObserver | undefined
  let sections: IntersectionObserver | undefined

  function knownSection(key: string) {
    return Object.hasOwn(catalog.sections, key) || (
      key.startsWith(catalog.articleSectionPrefix)
      && /^[1-9][0-9]*$/.test(key.slice(catalog.articleSectionPrefix.length))
    )
  }

  function linkView(link: HTMLAnchorElement) {
    const key = link.dataset.interestLink
    if (!key || !Object.hasOwn(catalog.links, key) || !allowed()) return
    if (!shownLinks.has(key)) {
      shownLinks.add(key)
      record(`interest_view_${key}`)
    }
    return key
  }

  function click(link: HTMLAnchorElement) {
    // キーボード操作でも、クリックしたリンクは表示を一度記録する。
    const key = linkView(link)
    if (!key) return false
    if (clickedLinks.has(key)) return true
    clickedLinks.add(key)
    const destination = safeInterestDestination(link.href, location.href, publicPaths)
    record(`interest_click_${key}`, destination ? { link_destination: destination } : undefined)
    return true
  }

  function observe(top: number, bottom: number) {
    barLinks?.disconnect()
    bodyLinks?.disconnect()
    sections?.disconnect()
    barLinks = bodyLinks = sections = undefined
    for (const timer of timers.values()) window.clearTimeout(timer)
    timers.clear()
    if (!allowed() || typeof IntersectionObserver === 'undefined') return

    function watchLinks(rootMargin: string) {
      return new IntersectionObserver((entries, observer) => {
        if (observer !== barLinks && observer !== bodyLinks) return
        for (const entry of entries) {
          if (!entry.isIntersecting || entry.intersectionRatio < 0.5 || !(entry.target instanceof HTMLAnchorElement)) continue
          if (linkView(entry.target)) observer.unobserve(entry.target)
        }
      }, { threshold: 0.5, rootMargin })
    }
    // 固定ヘッダーとSNS欄のリンクは画面全体で、その他はヘッダーとSNS欄に覆われない範囲で判定する。
    barLinks = watchLinks('0px')
    bodyLinks = watchLinks(`-${top}px 0px -${bottom}px 0px`)
    for (const link of document.querySelectorAll('a[data-interest-link][href]')) {
      const observer = link.closest('.site-header, .social-dock') ? barLinks : bodyLinks
      observer.observe(link)
    }

    const inset = Math.floor(Math.max(0, innerHeight - top - bottom) / 4)
    sections = new IntersectionObserver((entries, observer) => {
      if (observer !== sections) return
      for (const { target, isIntersecting } of entries) {
        window.clearTimeout(timers.get(target))
        timers.delete(target)
        if (!isIntersecting || !(target instanceof HTMLElement) || !allowed()) continue
        const key = target.dataset.interestSection
        if (!key || !knownSection(key) || readSections.has(key)) continue
        if (!shownSections.has(key)) {
          shownSections.add(key)
          record(`interest_section_view_${key}`)
        }
        timers.set(target, window.setTimeout(() => {
          timers.delete(target)
          if (observer !== sections || !allowed() || readSections.has(key)) return
          readSections.add(key)
          record(`interest_20s_${key}`)
          observer.unobserve(target)
        }, 20_000))
      }
    }, { rootMargin: `-${top + inset}px 0px -${bottom + inset}px 0px` })
    for (const section of document.querySelectorAll('[data-interest-section]')) sections.observe(section)
  }

  return { click, observe }
}
