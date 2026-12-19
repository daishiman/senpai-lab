import assert from 'node:assert/strict'
import test from 'node:test'
import { phraseSegments } from '../src/lib/phrase-text.ts'

test('文章を変更せずに文節の候補を作る', () => {
  const text = 'Claude CodeというAIツールの勉強会で、AIに作業を分担させる方法を紹介しました。'
  const segments = phraseSegments(text)
  assert.equal(segments.join(''), text)
  assert.ok(segments.length > 1)
  assert.ok(segments.some(segment => segment.includes('方法')))
})

test('固有名詞や単語の途中を改行候補にしない', () => {
  const text = 'AIによる業務の仕組み化と、確認方法をチームで共有します。'
  const wordBoundaries = new Set([...new Intl.Segmenter('ja', { granularity: 'word' }).segment(text)].map(word => word.index))
  const segments = phraseSegments(text)
  let offset = 0
  for (const segment of segments.slice(0, -1)) {
    offset += segment.length
    assert.ok(wordBoundaries.has(offset))
  }
  assert.equal(segments.join(''), text)
})

test('英語・数値・記号を含む原文もそのまま維持する', () => {
  const text = '月額300,000円〜（税抜）、最低3か月 / YouTube・note'
  assert.equal(phraseSegments(text).join(''), text)
  assert.equal(phraseSegments('').join(''), '')
})
