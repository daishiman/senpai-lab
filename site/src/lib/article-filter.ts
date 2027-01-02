import { showChoice, showResults } from './find-bar'
import { isPlainClick } from './navigation'

const allHash = '#reading-list'

/** 読みものを分類で絞る。言葉で探すのは、ヘッダーのサイト内検索が受け持つ。 */
export function setupArticleFilter() {
  const directory = document.querySelector<HTMLElement>(allHash)!
  const result = directory.querySelector<HTMLElement>('[data-reading-result]')!
  const tabs = [...directory.querySelectorAll<HTMLAnchorElement>('[data-find-tab]')]
  const groups = [...directory.querySelectorAll<HTMLElement>('[data-reading-group]')].map(element => ({
    element,
    hash: '#' + element.id,
    count: element.querySelectorAll('[data-article-chapters]').length,
    older: element.querySelector<HTMLDetailsElement>('[data-reading-older]'),
  }))
  const total = groups.reduce((sum, group) => sum + group.count, 0)
  let selected = allHash

  function select(hash: string) {
    if (!tabs.some(tab => tab.hash === hash)) return false
    selected = hash
    const all = hash === allHash
    for (const group of groups) {
      group.element.hidden = !all && group.hash !== hash
      // 1つの分類だけを見るときは、古い記事も最初から並べる。
      group.older?.toggleAttribute('data-expanded', !all)
      if (group.older) group.older.open = !all
    }
    for (const tab of tabs) {
      if (tab.hash === hash) tab.setAttribute('aria-current', 'true')
      else tab.removeAttribute('aria-current')
    }
    showChoice(hash)
    result.textContent = all ? `全${total}件の読みもの` : `${groups.find(group => group.hash === hash)!.count}件／全${total}件`
    return true
  }

  document.addEventListener('click', event => {
    if (!isPlainClick(event) || !(event.target instanceof Element)) return
    const link = event.target.closest<HTMLAnchorElement>('a[href^="#"]')
    if (!link || !select(link.hash) || !tabs.includes(link)) return
    // 続けて別のタブを選べるよう、タブでは結果の先頭が隠れているときだけ画面を送る。目次などのリンクは通常どおり移動する。
    event.preventDefault()
    // 戻ったときに元の位置へ戻れるよう、履歴を足したあとで送る。
    if ((location.hash || allHash) !== link.hash) history.pushState(null, '', link.hash)
    showResults()
  })
  const followUrl = () => {
    const hash = location.hash || allHash
    if (hash !== selected) select(hash)
  }
  window.addEventListener('popstate', followUrl)
  window.addEventListener('hashchange', followUrl)
  // サイト内検索で選んだ見出しが、絞り込みで隠れているときは、すべての分類を見せる。
  directory.addEventListener('search:reveal', event => {
    if ((event.target as Element).closest('[hidden]')) select(allHash)
  })

  if (location.hash !== allHash && select(location.hash)) document.querySelector(location.hash)?.scrollIntoView()
}
