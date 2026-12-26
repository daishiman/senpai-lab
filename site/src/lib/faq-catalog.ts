import { faqHash, questionId } from './faq-anchor'
import { articles, articlePath } from '../data/articles'
import { faqGroups } from '../data/faq'
import { servicePath, site, policyPages } from './site-data'
import { relatedFaqIds } from './faq-related'

// 公開データを静的生成時に一度だけ結び付ける。読みものと質問の掲載判断は独立。
const readings = articles.map(article => ({
  path: articlePath(article.slug),
  title: article.title,
  hints: article.topic,
  description: [article.description, ...article.sections.map(section => section.title)].join(' '),
}))

// 新しい定型ページも、通常の公開元に追加すると検索に入る。
export const relatedPages = [
  ...readings,
  ...site.services.map(service => ({
    path: servicePath(service.slug), title: service.title, hints: service.searchName,
    description: service.guideDescription,
  })),
  ...policyPages.map(page => ({ ...page, hints: '' })),
]

const pageAt = new Map(relatedPages.map(item => [item.path, item]))
for (const path of Object.keys(faqGroups)) {
  if (path.startsWith('/articles/') && path !== '/articles/' && !pageAt.has(path)) {
    throw new Error(`FAQの参照先の記事を確認してください: ${path}`)
  }
}

const items = Object.entries(faqGroups).flatMap(([path, group]) => {
  const page = pageAt.get(path)
  return group.questions.map(entry => {
    if (questionId(faqHash(entry.id)) !== entry.id) throw new Error(`FAQの質問IDを確認してください: ${entry.id}`)
    return {
      id: entry.id,
      entry,
      nextIds: entry.nextIds,
      question: entry.question,
      path,
      hints: [...(entry.searchTerms ?? []), page?.title, page?.hints].filter(Boolean).join(' '),
      references: [...entry.references, ...(entry.sources ?? []).map(source => source.id)],
    }
  })
})

export const faqCatalog = new Map(items.map(item => [item.id, item]))
export const nextQuestions = relatedFaqIds(items)
