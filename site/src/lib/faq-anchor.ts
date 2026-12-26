// 公開済みのアンカーを保つ。分野の目次と検索欄は質問IDに含めない。
const prefix = 'faq-'
export const questionAnchor = (id: string) => prefix + id
export const faqHash = (id: string) => '#' + questionAnchor(id)

export function collectQuestions(root: ParentNode) {
  return new Map([...root.querySelectorAll<HTMLDetailsElement>('details[data-faq-id]')]
    .map(question => [question.dataset.faqId!, question] as const))
}

export function questionId(hash: string) {
  if (!hash.startsWith('#' + prefix)) return null
  const id = hash.slice(prefix.length + 1)
  return /^[a-z0-9-]+$/.test(id) && id !== 'query' && !id.startsWith('category-') ? id : null
}
