import { loadDefaultJapaneseParser } from 'budoux'

const parser = loadDefaultJapaneseParser()
/** 句点で文を分ける。引用・括弧の閉じ記号は前の文と離さない。 */
export function sentenceSegments(text: string): string[] {
  return text.split(/(?<=。)(?![」』）】。])/u)
}

/** 題名を「｜」の前（主題）と後ろ（副題）に分ける。「｜」がなければ副題は空になる。 */
export function splitTitle(text: string) {
  const [title, ...rest] = text.split('｜')
  return { title, subtitle: rest.join('｜') }
}

const words = new Intl.Segmenter('ja', { granularity: 'word' })

/** 日本語の文節候補を使い、単語の内部にある候補は結合する。原文は変更しない。 */
export function phraseSegments(text: string): string[] {
  const wordBoundaries = new Set([...words.segment(text)].map(word => word.index))
  // 「3か月」のような期間・場所の数え方は、辞書が途中で区切っても離さない。
  // 事例・比較・事業概要で「作る／前に」「指示の／出し方」「神戸を／はじめ」「その／場で」と分かれるのを防ぐ。
  for (const { index, 0: unit } of text.matchAll(/[0-9０-９]+[かカヶヵ][月所国年]|作る前に|指示の出し方|神戸をはじめ|その場で/gu)) {
    for (let inside = index + 1; inside < index + unit.length; inside++) wordBoundaries.delete(inside)
  }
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
