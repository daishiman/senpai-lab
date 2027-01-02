import { faqSearchTerms, faqSearchText } from './faq-search.ts'

// idは #readings-<id> の直リンクに使うため変えない。
export const readingCategories = [
  { id: 'start', label: '始め方', title: 'AI導入・業務改善を始める', guide: 'どの仕事からAIを試すか迷ったときに。' },
  { id: 'examples', label: '具体例', title: '業務自動化の具体例・仕組み', guide: '見積書やメールの例を知りたいときに。' },
  { id: 'quality', label: '確かめる', title: 'AIの精度・調査結果を確かめる', guide: 'AIの回答や調査の結果が合っているか、確かめたいときに。' },
  { id: 'learn', label: '学ぶ・相談', title: 'AIを学ぶ・相談する', guide: '研修や勉強会について知りたい、AIのことを相談したいときに。' },
] as const

export type ReadingCategoryId = (typeof readingCategories)[number]['id']

interface DatedArticle { draftedOn: string; publishedOn?: string }
interface CategorizedArticle { topic: string; service?: string; readingCategory?: ReadingCategoryId }
interface SearchableArticle extends CategorizedArticle {
  title: string
  description: string
  sections: { title: string; outlineTitle: string }[]
}

/** 記事の指定を優先し、なければ話題と関連サービスから決める。どれにも当たらない記事は learn に入れる。 */
export function readingCategoryOf(article: CategorizedArticle): ReadingCategoryId {
  if (article.readingCategory) return article.readingCategory
  if (/精度|検証/.test(article.topic)) return 'quality'
  if (article.service === 'ai-adoption') return 'start'
  if (article.service === 'workflows') return 'examples'
  return 'learn'
}

/** 同日公開の記事は編集部の掲載順を保つ。 */
export function newestFirst<T extends DatedArticle>(articles: readonly T[]): T[] {
  const dateOf = (item: T) => item.publishedOn ?? item.draftedOn
  return [...articles].sort((a, b) => dateOf(b).localeCompare(dateOf(a)))
}

/** 1分類がこの件数を超えたら、最後の1枠を「ほかの記事」に使う。 */
export const groupLimit = 6

export function foldOlder<T>(items: readonly T[]) {
  const shown = items.length > groupLimit ? groupLimit - 1 : items.length
  return { recent: items.slice(0, shown), older: items.slice(shown) }
}

export function groupReadings<T extends DatedArticle & CategorizedArticle>(articles: readonly T[]) {
  const sorted = newestFirst(articles)
  return readingCategories.map(category => {
    const items = sorted.filter(item => readingCategoryOf(item) === category.id)
    return { ...category, count: items.length, ...foldOlder(items) }
  }).filter(group => group.count > 0)
}

interface ArticleSearchEntry { body: string; chapters: string[] }

// 別の項目の末尾と先頭がつながって一致しないよう、改行で区切る。
export function articleSearchEntry(article: SearchableArticle): ArticleSearchEntry {
  const category = readingCategories.find(({ id }) => id === readingCategoryOf(article))!
  return {
    body: [article.title, article.description, article.topic, category.label, category.title].join('\n'),
    chapters: article.sections.map(section => [...new Set([section.outlineTitle, section.title])].join('\n')),
  }
}

/**
 * すべての語を含む記事の番号と、章名だけに当たった語がある章の番号を返す。
 * 検索する語がないときは null（絞り込まない）。
 */
export function createArticleIndex(entries: readonly ArticleSearchEntry[]) {
  const index = entries.map(entry => ({
    body: faqSearchText(entry.body),
    chapters: entry.chapters.map(chapter => faqSearchText(chapter)),
  }))
  return (query: string): Map<number, number[]> | null => {
    const terms = faqSearchTerms(query)
    if (!terms.length) return null
    const hits = new Map<number, number[]>()
    index.forEach(({ body, chapters }, position) => {
      const onlyInChapters = terms.filter(term => !body.includes(term))
      if (!onlyInChapters.every(term => chapters.some(chapter => chapter.includes(term)))) return
      hits.set(position, chapters.flatMap((chapter, i) => onlyInChapters.some(term => chapter.includes(term)) ? [i] : []))
    })
    return hits
  }
}
