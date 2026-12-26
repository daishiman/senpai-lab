interface RelatedFaqItem {
  id: string
  question: string
  path: string
  references: readonly string[]
  // 編集者が「次に読む質問」を明示するときだけ指定する。この順で冒頭に置く。
  nextIds?: readonly string[]
}

// 出典と語の重みは、使う質問の数で割る。
// 少数の質問だけに出る語や複数の共通出典は、ページが同じだけの候補より優先する。
const pageWeight = 2
const referenceWeight = 3
const wordWeight = 8

// 複数の主題を扱うページ。同じページにあるだけでは関連の根拠にしない。
const broadPages = new Set([
  '/', '/services/', '/faq/', '/works/', '/works/practice/', '/about/', '/articles/', '/news/',
])

// 件数が少なくても、これだけでは関連の根拠にならない語。
const genericWords = new Set([
  'ai', '仕事', '業務', '作業', '会社', '企業', '自社', '社内', '自分', '個人', '担当', '経験',
  '相談', '支援', '質問', '参加', '開催', '導入', '活用', '利用', '改善', '契約',
  '場合', '方法', '内容', '情報', '結果', '必要', '確認', '普段', '現在', '最初', '実際',
  '明石', '兵庫', '神戸',
])
const segmenter = new Intl.Segmenter('ja', { granularity: 'word' })

// ひらがなを含む助詞や動詞は除き、漢字・カタカナ・英字だけの2文字以上の語を使う。
function distinctiveWords(question: string) {
  return [...segmenter.segment(question.normalize('NFKC').toLowerCase())]
    .map(({ segment }) => segment)
    .filter(word => /^[\p{Script=Han}ァ-ヶーa-z]{2,}$/u.test(word) && !genericWords.has(word))
}

function evidenceKeys({ question, path, references }: RelatedFaqItem) {
  return new Set([
    ...(broadPages.has(path) ? [] : [`page:${path}`]),
    ...references.map(reference => `reference:${reference}`),
    ...distinctiveWords(question).map(word => `word:${word}`),
  ])
}

function checkNextIds({ id, nextIds = [] }: RelatedFaqItem, ids: ReadonlySet<string>) {
  if (nextIds.includes(id)) throw new Error(`次の質問に自分自身が指定されています: ${id}`)
  if (new Set(nextIds).size !== nextIds.length) throw new Error(`次の質問の指定が重複しています: ${id}`)
  const missing = nextIds.find(next => !ids.has(next))
  if (missing !== undefined) throw new Error(`次の質問が見つかりません: ${id} → ${missing}`)
}

/** 全FAQの「次の質問」を、編集者の指定、関連度の高い順に全件返す。どちらもなければ空配列にする。 */
export function relatedFaqIds(items: readonly RelatedFaqItem[]): Map<string, string[]> {
  const ids = new Set<string>()
  const keysByItem = items.map(evidenceKeys)
  // 根拠から質問を逆引きし、共通点のある質問同士だけを比べる。
  const itemsByKey = new Map<string, number[]>()
  items.forEach(({ id }, index) => {
    if (ids.has(id)) throw new Error(`FAQのIDが重複しています: ${id}`)
    ids.add(id)
    for (const key of keysByItem[index]) {
      const indexes = itemsByKey.get(key)
      if (indexes) indexes.push(index)
      else itemsByKey.set(key, [index])
    }
  })

  items.forEach(item => checkNextIds(item, ids))

  // 全体の2割を超える質問に出る語は特徴的ではない。それ以下の主題語は、広く使うほど軽くして残す。
  const wordLimit = Math.max(5, Math.floor(items.length * 0.2))
  const weightOf = (key: string, uses: number) => {
    if (key.startsWith('page:')) return pageWeight
    if (key.startsWith('reference:')) return referenceWeight / uses
    return uses > wordLimit ? 0 : wordWeight / uses
  }

  return new Map(items.map(({ id, nextIds = [] }, index) => {
    const scores = new Map<number, number>()
    for (const key of keysByItem[index]) {
      const indexes = itemsByKey.get(key)!
      const weight = weightOf(key, indexes.length)
      if (!weight) continue
      for (const other of indexes) {
        if (other !== index) scores.set(other, (scores.get(other) ?? 0) + weight)
      }
    }
    // 同点なら、掲載順で今の質問の次に来るものから並べる。末尾の次は先頭へ戻る。
    const distance = (other: number) => (other - index + items.length) % items.length
    const ranked = [...scores]
      .sort(([a, scoreA], [b, scoreB]) => scoreB - scoreA || distance(a) - distance(b))
      .map(([other]) => items[other])
    // 同じページの質問が多い場合も、出典を共有する別ページの質問を3件目に残す。
    if (ranked.length > 3 && ranked.slice(0, 3).every(candidate => candidate.path === items[index].path)) {
      const cross = ranked.findIndex(candidate =>
        candidate.path !== items[index].path && candidate.references.some(ref => items[index].references.includes(ref)))
      if (cross >= 3) ranked.splice(2, 0, ...ranked.splice(cross, 1))
    }
    return [id, [...new Set([...nextIds, ...ranked.map(candidate => candidate.id)])]] as const
  }))
}
