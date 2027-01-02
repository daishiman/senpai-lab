// ボタンの先に置いた項目へリンクや共有URLで来たとき、外側の折りたたみも開く。
export function openFolds(target: Element) {
  for (let fold = target.parentElement?.closest('details'); fold; fold = fold.parentElement?.closest('details')) fold.open = true
}

function linkedTarget() {
  try {
    return document.getElementById(decodeURIComponent(location.hash.slice(1)))
  } catch {
    // 途中で切れた共有URLでも、ボタンは使えるようにする。
    return null
  }
}

export function setupMoreFolds() {
  const reveal = () => {
    const target = linkedTarget()
    // 質問の開閉はfaq-journey.tsが受け持つ。想定例のように見出しごと閉じる項目は、ここで本体も開く。
    const closed = target?.matches('details:not([open], [data-faq-id])')
    if (!target || !(closed || target.closest('.more-fold:not([open])'))) return
    openFolds(target)
    if (closed) (target as HTMLDetailsElement).open = true
    target.scrollIntoView({ block: 'start', behavior: 'instant' })
  }
  reveal()
  window.addEventListener('hashchange', reveal)

  // 続きの一番下で閉じると、中身が消えた分だけ画面が飛ぶ。ボタンを押した高さに保ち、すぐ上に前の項目が見えるようにする。
  for (const fold of document.querySelectorAll<HTMLDetailsElement>('details.more-fold')) {
    const button = fold.querySelector<HTMLElement>(':scope > summary')!
    const body = fold.querySelector<HTMLElement>(':scope > .more-body')!
    button.addEventListener('click', event => {
      if (!fold.open) {
        // キーボードで開いたときは続きの先頭へ移る。ボタンは下へ動くので、そのままでは今の位置が画面の外になる。
        if (event.detail) return
        event.preventDefault()
        fold.open = true
        body.focus({ preventScroll: true })
        return
      }
      event.preventDefault()
      // キーボードでは、ボタンが画面の下の外にあるまま閉じられる。下の固定ボタンにも隠れない高さに収める。
      const place = Math.max(Math.min(button.getBoundingClientRect().top, innerHeight - 130), innerHeight / 2)
      fold.open = false
      window.scrollBy({ top: button.getBoundingClientRect().top - place, behavior: 'instant' })
    })
  }
}
