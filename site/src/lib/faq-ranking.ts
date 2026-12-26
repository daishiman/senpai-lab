import { faqSearchTerms, faqSearchText } from './faq-search.ts'

type FaqItem = {
  id: string
  question: string
  answer: string
  hints: string
  topic: string
}

// 対象を省略した追質問だけ、直近の話題を手掛かりにする。
const followUps = new Set(['料金', '無料', '見積もり', '契約期間', 'オンライン', '対面'])

export function createFaqIndex(items: readonly FaqItem[]) {
  const topics = new Map<string, string>()
  const entries = items.map(({ id, question, answer, hints, topic }) => {
    topics.set(id, topic)
    return {
      id, topic,
      question: faqSearchText(question),
      answer: faqSearchText(answer),
      hints: faqSearchText(hints),
    }
  })

  function searchTerms(terms: readonly string[], history: readonly string[] = []): string[] {
    if (!terms.length) return []

    let recentTopic: string | undefined
    if (terms.length === 1 && followUps.has(terms[0])) {
      for (const id of history) {
        recentTopic = topics.get(id)
        if (recentTopic) break
      }
    }

    // 「月額料金」のように対象が省略された質問は、同じ話題の「○○支援」で補う。
    const subject = terms.length === 2 && terms.includes('料金')
      ? terms.find(term => term !== '料金')
      : undefined
    const priceTopics = new Set<string>()
    if (subject) {
      for (const entry of entries) {
        if (entry.topic && entry.question.includes(subject + '支援')) priceTopics.add(entry.topic)
      }
    }

    const matches: { id: string; score: number }[] = []
    nextEntry: for (const entry of entries) {
      let score = 0
      for (const term of terms) {
        // 質問を最優先にし、ヒントの全語一致も本文での部分的な言及より重くする。
        if (entry.question.includes(term)) score += entry.hints.includes(term) && !followUps.has(term) ? 5 : 4
        else if (entry.hints.includes(term)) score += 3
        else if (term === subject && priceTopics.has(entry.topic) && entry.question.includes('料金')) score += 2
        else if (entry.answer.includes(term)) score += 1
        else continue nextEntry
      }
      // 回答だけの一致（1点）が別分野の質問文の一致（4点）を追い越さない幅にする。
      if (recentTopic && entry.topic === recentTopic) score += 2
      matches.push({ id: entry.id, score })
    }

    // 同点なら掲載順を保つ。表示件数は呼び出し側で決める。
    return matches.sort((a, b) => b.score - a.score).map(match => match.id)
  }

  return {
    searchTerms,
    search: (query: string, history?: readonly string[]) => searchTerms(faqSearchTerms(query), history),
  }
}
