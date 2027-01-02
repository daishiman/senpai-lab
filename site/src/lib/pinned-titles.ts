// 読んでいるカードの題名を、ヘッダーの下に残す。見た目と固定の仕組みは styles/pinned-titles.css。
// ここで行うのは「レールを1本ずつ足すこと」と「元の見出しが隠れたら題名を見せること」だけで、スクロールごとの計算はしない。

const titles = [
  'main section:not(section section, .contact-panel) > h2:first-child',
  'main section:not(section section, .contact-panel) > .group-head h2',
  'main .group-card > .group-head h2',
  'main section > details.faq-fold > summary h2',
  'main form > fieldset > legend',
].join()

/** 見出しの文字だけを返す。読みがな・件数・矢印・手順の番号は除く。 */
function headingText(heading: Element) {
  const copy = heading.cloneNode(true) as Element
  copy.querySelectorAll('rt, rp, [aria-hidden="true"], .visually-hidden, .category-count, legend > span').forEach(part => part.remove())
  return copy.textContent?.replace(/\s+/g, ' ').trim() ?? ''
}

export function setupPinnedTitles() {
  const pins = new Map<Element, { card: HTMLElement; pin: HTMLElement }>()
  for (const title of document.querySelectorAll<HTMLElement>(titles)) {
    const card = title.closest<HTMLElement>('section, fieldset, .group-card')
    const text = headingText(title)
    if (!card || !text || card.querySelector(':scope > .pin-track')) continue
    // 見出し自体が淡い緑の行になっている章では、文字だけを動かせるように中で1枚包む（動きは styles/scroll-motion.css）。
    if (title.parentElement === card && title.matches('h2')) {
      const words = document.createElement('span')
      words.className = 'title-text'
      words.append(...title.childNodes)
      title.append(words)
    }
    const track = document.createElement('div')
    track.className = 'pin-track'
    // 同じ題名が本文にあるため、読み上げには重ねて伝えない。
    track.setAttribute('aria-hidden', 'true')
    const pin = document.createElement('div')
    pin.className = 'pinned-title'
    const label = document.createElement('span')
    label.textContent = text
    pin.append(label)
    track.append(pin)
    card.dataset.pinCard = card.parentElement?.closest('section, .group-card, .section-band') ? 'inner' : card.querySelector('section') ? 'outer' : ''
    card.append(track)
    pins.set(title, { card, pin })
  }
  if (!pins.size) return

  const header = document.querySelector<HTMLElement>('.site-header')
  let observer: IntersectionObserver | undefined
  let line = -1
  // 固定する線はCSSのtopだけが決める。幅・文字の大きさ・ヘッダーの高さが変わったら読み直す。
  const watch = () => {
    const [{ pin }] = pins.values()
    const next = Math.round((Number.parseFloat(getComputedStyle(pin).top) || header?.offsetHeight || 0) + pin.offsetHeight / 2)
    if (next === line) return
    line = next
    observer?.disconnect()
    observer = new IntersectionObserver(entries => {
      for (const { target, boundingClientRect: box } of entries) {
        const { card, pin } = pins.get(target)!
        // 残りが題名1本分ほどしかない短いカードでは、出してすぐ消えるだけなので見せない。
        const remains = card.getBoundingClientRect().bottom - box.bottom > pin.offsetHeight * 2
        pin.toggleAttribute('data-stuck', box.height > 0 && box.bottom <= line && remains)
      }
      // 下側は十分に広げる。画面の下から上まで一気に飛んだときも、「線より上に移った」と伝わるようにするため。
    }, { rootMargin: `-${line}px 0px 999999px` })
    for (const title of pins.keys()) observer.observe(title)
  }
  watch()
  window.addEventListener('resize', watch)
  if (header) new ResizeObserver(watch).observe(header)
}
