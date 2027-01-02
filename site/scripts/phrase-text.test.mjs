import assert from 'node:assert/strict'
import test from 'node:test'
import { phraseSegments, sentenceSegments, splitTitle } from '../src/lib/phrase-text.ts'

test('題名を主題と副題に分け、副題の中の「｜」は残す', () => {
  assert.deepEqual(splitTitle('主題'), { title: '主題', subtitle: '' })
  assert.deepEqual(splitTitle('主題｜副題'), { title: '主題', subtitle: '副題' })
  assert.deepEqual(splitTitle('主題｜副題｜補足'), { title: '主題', subtitle: '副題｜補足' })
})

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


test('本文の連続する文を句点で分け、原文の文字を保持する', () => {
  const text = '会議が終了したら処理を開始します。文字起こしを取得します。 取得できない場合は担当者に通知します。'
  const sentences = sentenceSegments(text)
  assert.deepEqual(sentences, ['会議が終了したら処理を開始します。', '文字起こしを取得します。', ' 取得できない場合は担当者に通知します。'])
  assert.equal(sentences.join(''), text)
  assert.equal(sentences.map(sentence => phraseSegments(sentence).join('')).join(''), text)
})

test('閉じ記号や英数字を途中で分割しない', () => {
  const text = '「完了しました。」と通知します。バージョン2.0を確認します。'
  assert.deepEqual(sentenceSegments(text), ['「完了しました。」と通知します。', 'バージョン2.0を確認します。'])
  for (const value of ['', 'AI業務自動化支援', '単文です。']) {
    assert.deepEqual(sentenceSegments(value), [value])
  }
})

test('期間や場所の数え方、「その場で」を途中で折り返さない', () => {
  for (const [text, count] of [['AI導入は、使えるまでなぜ3か月以上かかるのか', '3か月'], ['短期間ではなく12ヶ月で考えます', '12ヶ月'], ['自分の仕事で困ったことを、その場で質問したい', 'その場で']]) {
    const segments = phraseSegments(text)
    assert.equal(segments.join(''), text)
    assert.ok(segments.some(segment => segment.includes(count)), segments.join('|'))
  }
})
