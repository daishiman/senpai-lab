// 最初に何を見せ、何をボタンの先に置くかを1か所で決める。ページ側に件数を直接書かない。
// 要点は必ず最初から見せる。見出しごと閉じたり、内容を減らしたりはしない。
export const firstViewLimits = {
  // よくある質問。契約の前に知りたい順で5件まで。
  questions: 5,
  // 説明文の付いた項目（できること・実践例・活動の一覧など）。
  items: 3,
  // 2列に並べる項目（困りごと・業種ごとの相談例など）。列がそろうように偶数にする。
  pairs: 4,
  // YouTube・noteそれぞれの新しい動画・記事。発信のページで先に見せる数と、ほかのページに載せる数。
  posts: 4,
  latestPosts: 2,
} as const

// 先に見せる質問。料金・期間・頼める範囲・準備・終わった後の順に選ぶ。書かれていない質問はボタンの先に並ぶ。
export const firstQuestions: Record<string, readonly string[]> = {
  'building-workflows': ['included-workflow-support', 'minimum-service-period', 'try-a-prototype', 'requirements-before-building', 'workflows-operation-fee'],
  'getting-started': ['adoption-price-and-duration', 'before-choosing', 'no-ai-specialist', 'choose-ai-plan', 'ai-adoption-operation-fee'],
  'practical-training': ['training-company-cost-and-format', 'training-with-own-work', 'interactive-training', 'different-training-levels', 'training-company-rules'],
  'akashi-lab-questions': ['akashi-lab-what', 'akashi-lab-frequency', 'akashi-lab-beginner', 'akashi-lab-own-task', 'akashi-lab-company'],
}

// 残りが1件だけのボタンは押す手間に見合わないので、先に見せる分を1件減らして2件にする。
export function splitFirst<T>(items: readonly T[], limit: number): [T[], T[]] {
  const count = items.length === limit + 1 ? limit - 1 : limit
  return [items.slice(0, count), items.slice(count)]
}

export function splitQuestions<T extends { id: string }>(groupId: string, questions: readonly T[]): [T[], T[]] {
  const ids = firstQuestions[groupId] ?? []
  const first = ids.map(id => {
    const question = questions.find(entry => entry.id === id)
    if (!question) throw new Error(`先に見せる質問が見つかりません: ${groupId} / ${id}`)
    return question
  })
  return splitFirst([...first, ...questions.filter(entry => !ids.includes(entry.id))], firstViewLimits.questions)
}
