interface Answerable { id: string; question: string; answer: string }

/** 検収した補足文を既存の回答の末尾へ足し、足した質問を返す。対象の質問がなければ公開を止める。 */
export function addFaqSupplements<Entry extends Answerable>(
  groups: Record<string, { questions: Entry[] }>,
  pages: Record<string, { faq?: Record<string, string> }>,
) {
  return Object.entries(pages).flatMap(([path, { faq = {} }]) => Object.entries(faq).map(([id, supplement]) => {
    const entry = groups[path]?.questions.find(question => question.id === id)
    if (!entry) throw new Error(`補足する既存のFAQがありません: ${path} ${id}`)
    entry.answer += supplement
    return entry
  }))
}
