import { faqSearchTerms, faqSearchText, toHiragana } from './faq-search.ts'

export interface SearchSection { id: string; level: number; heading: string; text: string; sub?: string[]; faq?: string }
export interface SearchPage { path: string; title: string; name: string; description: string; alias: string; sections: SearchSection[] }
export interface SearchPin { path: string; id?: string; label?: string; text?: string }
export interface SearchIndex { pages: SearchPage[]; pins: Record<string, SearchPin>; weakPaths?: string[] }
export interface SearchAnswer { fits: number; pages: { path: string; probability: number }[] }
export interface SearchResult { path: string; id: string; title: string; heading: string; summary: string; score: number; full: boolean; pinned?: boolean; whole?: boolean; faq?: string }

// ページ名・言い換え語・見出し・説明・本文の順に、当たったときの点を高くする。
const points = { title: 6, alias: 5, heading: 4, description: 2, text: 1 }
// 並べ直すときは、AIの確率を言葉の点の2倍の重さで足す。
const aiWeight = 2
// これより低ければ「このサイトで扱っていない話題」とみなす。
export const minFits = 0.1
const separators = /[\s、。・,!?？！「」]+/u
const segmenter = new Intl.Segmenter('ja', { granularity: 'word' })
// どのページにも出る語は、ページを選ぶ手がかりにしない。
const common = new Set('する したい して した ある いる なる こと もの ため よう とき どう どこ なに ください です ます ない なく できる 方法 仕事 知り たい とか ほしい 欲しい'.split(' ').map(faqSearchText))

export const searchKey = (query: string) => query.normalize('NFKC').trim().replace(/\s+/g, ' ')

export function createSiteSearch({ pages, pins, weakPaths = [] }: SearchIndex) {
  const entries = pages.map(page => ({
    page,
    title: faqSearchText(page.title),
    description: faqSearchText(page.description),
    alias: faqSearchText(page.alias),
    sections: page.sections.map(section => ({
      section,
      heading: faqSearchText(section.level === 1 ? '' : [section.heading, ...section.sub ?? []].join('\n')),
      text: faqSearchText(section.text),
    })),
  }))
  type Entry = typeof entries[number]
  const byPath = new Map(entries.map(entry => [entry.page.path, entry]))
  const memo = new Map<string, { pages: Map<Entry, number>; weight: number }>()

  // 1語がどのページに何点で当たるか。多くのページに出る語ほど軽くする。
  function hitsOf(term: string) {
    const saved = memo.get(term)
    if (saved) return saved
    const hits = new Map<Entry, number>()
    for (const entry of entries) {
      const base = entry.title.includes(term) ? points.title : entry.alias.includes(term) ? points.alias : entry.description.includes(term) ? points.description : 0
      let section = 0
      for (const { heading, text } of entry.sections) section = Math.max(section, heading.includes(term) ? points.heading : text.includes(term) ? points.text : 0)
      const score = Math.max(base, section) + (base && section ? .5 : 0)
      if (score) hits.set(entry, score)
    }
    const result = { pages: hits, weight: Math.log(1 + entries.length / (1 + hits.size)) }
    memo.set(term, result)
    return result
  }
  const found = (term: string) => hitsOf(term).pages.size > 0

  // 空白で分けて同義語をそろえ、どこにも当たらない語だけを単語に区切り直す。
  function termsOf(query: string) {
    const terms: string[] = []
    for (const chunk of query.normalize('NFKC').split(separators).filter(Boolean)) {
      const words = faqSearchTerms(chunk)
      for (const word of words) {
        if (found(word)) { terms.push(word); continue }
        // ひらがなにそろえた後では単語の境目が分からないため、入力されたままの文字で区切る。
        const start = toHiragana(chunk).indexOf(word)
        const source = start < 0 ? word : chunk.slice(start, start + word.length)
        const before = terms.length
        let skipped = false
        for (const run of source.match(/[ァ-ヶー]+|[a-zA-Z0-9]+|[^ァ-ヶーa-zA-Z0-9]+/g) ?? []) {
          const segments = /^[ァ-ヶーa-zA-Z0-9]/.test(run) ? [{ segment: run, isWordLike: true }] : segmenter.segment(run)
          for (const { segment, isWordLike } of segments) {
            if (!isWordLike) continue
            const text = segment.trim()
            const term = faqSearchText(text)
            if (common.has(term)) { skipped = true; continue }
            if (/^[ぁ-ん]{1,2}$/.test(text) || (text.length < 2 && !/[一-龠]/.test(text))) continue
            terms.push(term)
          }
        }
        if (terms.length === before && !skipped && word.length > 1 && words.length === 1) terms.push(word)
      }
    }
    return [...new Set(terms)]
  }

  // 一番多くの語に当たる見出しへ案内する。ページ名だけで足りるときはページの先頭。
  function sectionOf(entry: Entry, terms: string[]) {
    let best: SearchSection | null = null
    let top = [0, 0, 0]
    for (const { section, heading, text } of entry.sections) {
      let count = 0
      let headings = 0
      let score = 0
      for (const term of terms) {
        const point = heading.includes(term) ? points.heading : text.includes(term) ? points.text : 0
        if (!point) continue
        count++
        if (point === points.heading) headings++
        score += point * hitsOf(term).weight
      }
      const rank = [count, headings, score]
      const differs = rank.findIndex((value, index) => Math.abs(value - top[index]) > 1e-9)
      if (differs >= 0 && rank[differs] > top[differs]) { top = rank; best = section }
    }
    if (!best || best.level === 1) return null
    return !top[1] && terms.every(term => entry.title.includes(term)) ? null : best
  }

  function resultOf(entry: Entry, section: SearchSection | null, score: number, full: boolean): SearchResult {
    const { page } = entry
    return {
      path: page.path, id: section?.id ?? '', title: page.name, heading: section?.heading ?? '',
      summary: section?.text || page.description, score, full, ...(section?.faq && { faq: section.faq }),
    }
  }

  // 同じよくある質問が複数のページにあるときは、上にある1件だけを見せる。
  function uniqueFaqs(results: SearchResult[]) {
    const seen = new Set<string>()
    return results.filter(({ faq }) => !faq || (!seen.has(faq) && Boolean(seen.add(faq))))
  }

  const pinOf = (query: string): SearchPin | undefined => Object.hasOwn(pins, searchKey(query)) ? pins[searchKey(query)] : undefined

  function search(query: string) {
    const terms = termsOf(query)
    const scores = new Map<Entry, { score: number; count: number }>()
    for (const term of terms) {
      const { pages: hits, weight } = hitsOf(term)
      for (const [entry, point] of hits) {
        const current = scores.get(entry) ?? { score: 0, count: 0 }
        scores.set(entry, { score: current.score + point * weight, count: current.count + 1 })
      }
    }
    let results = entries.flatMap(entry => {
      const hit = scores.get(entry)
      if (!hit) return []
      const full = hit.count === terms.length
      return !full && weakPaths.includes(entry.page.path) ? [] : [resultOf(entry, sectionOf(entry, terms), hit.score * hit.count / terms.length, full)]
    }).sort((a, b) => Number(b.full) - Number(a.full) || b.score - a.score)

    const pin = pinOf(query)
    const target = pin && byPath.get(pin.path)
    if (pin && target) {
      const current = results.find(result => result.path === pin.path)
      const section = target.page.sections.find(({ id }) => id && id === pin.id) ?? null
      const first: SearchResult = { ...resultOf(target, section, current?.score ?? 0, true), id: pin.id ?? '', pinned: true }
      if (pin.label) first.heading = pin.label
      if (pin.text) Object.assign(first, { summary: pin.text, whole: true })
      // 本文が見出しやページ名の言い直しだけなら、ページの説明を見せる。
      else if (section && `${section.heading}\n${target.page.name}`.includes(section.text)) first.summary = target.page.description
      results = [first, ...results.filter(result => result !== current)]
    }
    // 控えは1回の検索の中だけで使い、探した言葉を残さない。
    memo.clear()
    return { terms, results: uniqueFaqs(results) }
  }

  // 言葉の点とAIの確率を足して並べ直す。どちらか一方だけで見つけたページも残す。
  function rerank(results: SearchResult[], answer: SearchAnswer) {
    if (answer.fits < minFits) return results
    const highest = Math.max(...results.map(result => result.score), 0) || 1
    const chance = new Map(answer.pages.map(page => [page.path, page.probability]))
    const known = new Set(results.map(result => result.path))
    const added = answer.pages.flatMap(({ path }) => {
      const entry = byPath.get(path)
      return entry && !known.has(path) ? [resultOf(entry, null, 0, false)] : []
    })
    return [...results, ...added]
      .map(result => ({ result, rank: result.score / highest + aiWeight * (chance.get(result.path) ?? 0) }))
      .sort((a, b) => b.rank - a.rank)
      .map(({ result }) => result)
  }

  return { search, rerank, isPinned: (query: string) => Boolean(pinOf(query)) }
}

/** 概要の中で、探した言葉が出てくる所から読めるように切り出す。 */
export function excerpt(text: string, terms: string[], length = 90) {
  if (text.length <= length) return text
  const normalized = toHiragana(text.normalize('NFKC'))
  const positions = normalized.length === text.length ? terms.map(term => normalized.indexOf(term)).filter(position => position >= 0) : []
  const hit = positions.length ? Math.min(...positions) : 0
  // 文の途中から始めないよう、直前の区切りまで戻す。
  let start = hit < length / 2 ? 0 : Math.max(text.lastIndexOf('。', hit), text.lastIndexOf('、', hit)) + 1 || hit
  // 「598,000円」を「000円」から始めると、別の金額に見える。
  if (/^[\d,.]/.test(text.slice(start))) start -= text.slice(0, start).match(/[\d,.]*$/)![0].length
  let end = start + length
  // 金額を途中で切らず、数字と直後の1文字（円など）まで見せる。
  if (/\d[\d,.]*$/.test(text.slice(start, end))) end += text.slice(end).match(/^[\d,.]*.?/u)![0].length
  return `${start ? '…' : ''}${text.slice(start, end).trim()}${end < text.length ? '…' : ''}`
}

/** 探した言葉と同じ文字を、画面で目立たせるために分ける。termsは検索で実際に使った語。 */
export function markTerms(text: string, query: string, terms: string[] = []) {
  // 「…」のように、そろえると長さが変わる文字は元のまま残し、位置を保つ。
  const normalized = [...text].map(letter => {
    const same = toHiragana(letter.normalize('NFKC'))
    return same.length === letter.length ? same : letter
  }).join('')
  const words = [...new Set([...query.normalize('NFKC').split(separators), ...terms].map(toHiragana))].filter(word => word.length > 1).sort((a, b) => b.length - a.length)
  if (!words.length) return [{ text, hit: false }]
  const pattern = new RegExp(words.map(word => word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|'), 'gu')
  const parts: { text: string; hit: boolean }[] = []
  let end = 0
  for (const { 0: word, index } of normalized.matchAll(pattern)) {
    parts.push({ text: text.slice(end, index), hit: false }, { text: text.slice(index, index + word.length), hit: true })
    end = index + word.length
  }
  return [...parts, { text: text.slice(end), hit: false }].filter(part => part.text)
}

const kinds: [RegExp, string][] = [
  [/^\/services\//, 'サービス'],
  [/^\/articles\//, '読みもの'],
  [/^\/(?:works|news)\//, '活動・発信'],
  [/^\/faq\//, 'よくある質問'],
  [/^\/about\//, '事業紹介'],
  [/^\/contact\//, '相談'],
  [/^\/ai-cost\//, '試算'],
  [/^\/(?:privacy|terms|[a-z-]+-policy)\//, '方針・規約'],
]

/** 検索結果に添えるページの種類。道順から決めるので、ページが増えても手を入れない。 */
export const pageKind = (path: string) => kinds.find(([pattern]) => pattern.test(path))?.[1] ?? ''
