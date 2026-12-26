// このタブで開いた質問のIDのみを直近順に保持。入力文やURLは保存しない。
const key = 'faq.opened.v1'
const limit = 12
function loadIds(fallback: string[] = []): string[] {
  try {
    const ids: unknown = JSON.parse(sessionStorage.getItem(key) ?? '[]')
    if (Array.isArray(ids)) return ids.filter(id => typeof id === 'string').slice(0, limit)
  } catch { /* 保存が禁止された場合はページの中だけで使う。 */ }
  return fallback
}

let recent = loadIds()
// ページをまたいで戻ったときは、移動先で開いた質問も反映する。
window.addEventListener('pageshow', event => {
  if (event.persisted) recent = loadIds(recent)
})
export const openedQuestions = (): readonly string[] => recent

export function markOpened(id: string) {
  recent = [id, ...recent.filter(item => item !== id)].slice(0, limit)
  try {
    sessionStorage.setItem(key, JSON.stringify(recent))
  } catch { /* メモリ上の順序は利用できる。 */ }
}

export function clearFaqHistory() {
  recent = []
  try {
    sessionStorage.removeItem(key)
  } catch { /* 保存を禁止している場合も、ページ内では消去済み。 */ }
}
