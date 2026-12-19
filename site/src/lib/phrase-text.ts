import { loadDefaultJapaneseParser } from 'budoux'

const parser = loadDefaultJapaneseParser()
const words = new Intl.Segmenter('ja', { granularity: 'word' })

/** 日本語の文節候補を使い、単語の内部にある候補は結合する。原文は変更しない。 */
export function phraseSegments(text: string): string[] {
  const wordBoundaries = new Set([...words.segment(text)].map(word => word.index))
  wordBoundaries.add(text.length)
  const phrases = parser.parse(text)
  if (phrases.join('') !== text) return [text]

  const segments: string[] = []
  let offset = 0
  let pending = ''
  for (const phrase of phrases) {
    pending += phrase
    offset += phrase.length
    if (wordBoundaries.has(offset)) {
      segments.push(pending)
      pending = ''
    }
  }
  return segments
}
