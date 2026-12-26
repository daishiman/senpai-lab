import assert from 'node:assert/strict'
import { test } from 'node:test'
import { faqSearchTerms, faqSearchText } from '../src/lib/faq-search.ts'

const matches = (text, input) => faqSearchTerms(input).every(term => faqSearchText(text).includes(term))

test('質問と回答を言い換え、全半角やかなの違いでも探せる', () => {
  const price = '社員向けAI研修の料金は2時間148,000円（税抜）からです。'
  for (const word of ['費用', '金額', '値段', 'ねだん', 'いくら', 'りょうきん', '１４８０００円']) {
    assert.ok(matches(price, word), word)
  }
  assert.ok(matches(price, 'ＡＩ　講習　費用'))
  assert.ok(matches('オンラインでの相談', 'ﾘﾓｰﾄ相談'))
  assert.ok(matches('チャットGPT', 'ChatGPT'))
  assert.ok(matches('最低契約期間', '契約の期間'))
  assert.ok(matches('お見積もりします', '見積り'))
})

test('連続した言葉や質問文を絞り込み、無関係な言葉は残す', () => {
  assert.deepEqual(faqSearchTerms('研修の費用はいくらですか？'), ['研修', '料金'])
  assert.deepEqual(faqSearchTerms('料金・料金'), ['料金'])
  assert.deepEqual(faqSearchTerms('　'), [])
  assert.equal(matches('導入の費用', '研修 料金'), false)
  assert.equal(matches('研修の料金', '研修の料金と助成金'), false)
  assert.ok(matches('初回相談は無料です', '最初の相談は無料ですか？'))
})

test('助詞と丁寧な語尾が連続しても必要な名詞と条件を残す', () => {
  assert.deepEqual(faqSearchTerms('研修の費用を教えてください'), ['研修', '料金'])
  assert.deepEqual(faqSearchTerms('オンラインでも受けられますか？'), ['オンライン'])
  assert.deepEqual(faqSearchTerms('研修の費用を教えて'), ['研修', '料金'])
  assert.deepEqual(faqSearchTerms('オンラインで受講できますか'), ['オンライン'])
  assert.deepEqual(faqSearchTerms('料金はかかりますか'), ['料金'])
  assert.ok(faqSearchTerms('研修の助成金を教えてください').some(term => term.includes('助成金')))
})

test('質問ごとの言い換えにも共通の表記ゆれを適用し、未対応の条件で絞り込める', () => {
  for (const [terms, query] of [
    ['AI担当者がいない', 'ＡＩ 担当者がいない'],
    ['ハンズオン', 'ﾊﾝｽﾞｵﾝ'],
    ['会議後の送信', '会議後の 送信'],
    ['研修で学べること', '講習で学べること'],
    ['社内のノウハウ', '社内ののうはう'],
  ]) {
    assert.ok(matches(terms, query), query)
    assert.equal(matches(terms, query + ' 助成金'), false)
  }
})
