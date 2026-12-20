import { articlePath, articles } from './articles'
import searchIntents from './search-intents.json'

type Article = (typeof articles)[number]

// 記事の主題に直接つながる読みものを優先する。新しい記事は関連記事・
// 同じテーマ・同じ支援分野の順で候補を選ぶ。
const editorialNext: Record<string, string[]> = {
  'parent-child-ai-game-workshop': ['akashi-ai-consultation', 'hyogo-ai-community'],
  'akashi-ai-consultation': ['find-the-first-task', 'training-by-individual-questions'],
  'hyogo-ai-community': ['akashi-ai-consultation', 'parent-child-ai-game-workshop'],
  'training-by-individual-questions': ['akashi-ai-consultation', 'find-the-first-task'],
  'find-the-first-task': ['ai-business-efficiency-examples', 'set-a-finish-line'],
  'ai-business-efficiency-examples': ['find-the-first-task', 'ai-harness-design'],
  'ai-harness-design': ['set-a-finish-line', 'review-an-ai-workflow'],
  'set-a-finish-line': ['review-an-ai-workflow', 'ai-harness-design'],
  'compare-ai-research-results': ['review-an-ai-workflow', 'set-a-finish-line'],
  'review-an-ai-workflow': ['compare-ai-research-results', 'ai-harness-design'],
}

export function nextReadings(article: Article) {
  const explicit = [
    ...(editorialNext[article.slug] ?? []).map(articlePath),
    ...(article.relatedLinks ?? []).map(link => link.href),
    ...article.sections.flatMap(section => (section.relatedArticles ?? []).map(articlePath)),
  ]
  const path = articlePath(article.slug)
  const intentPaths = searchIntents.clusters.filter(cluster => cluster.primaryPath === path || cluster.relatedPaths.includes(path))
    .flatMap(cluster => [cluster.primaryPath, ...cluster.relatedPaths])
  const relevant = [
    ...explicit.map(path => articles.find(item => articlePath(item.slug) === path)),
    ...intentPaths.map(path => articles.find(item => articlePath(item.slug) === path)),
    ...articles.filter(item => item.topic === article.topic),
    ...articles.filter(item => article.service && item.service === article.service),
  ]
  const results = new Map<string, Article>()
  for (const item of relevant) {
    if (item && item.slug !== article.slug && !results.has(item.slug)) results.set(item.slug, item)
  }
  return [...results.values()].slice(0, 2)
}
