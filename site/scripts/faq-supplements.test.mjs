import assert from 'node:assert/strict'
import { test } from 'node:test'
import { addFaqSupplements } from '../src/lib/faq-supplements.ts'

const groups = () => ({
  '/services/': { questions: [{ id: 'first', question: '最初の質問', answer: '元の回答です。' }, { id: 'second', question: '次の質問', answer: '別の回答です。' }] },
})

test('指定した既存の回答だけに、元の文を残して補足を足す', () => {
  const faq = groups()
  const added = addFaqSupplements(faq, { '/': { title: '題名' }, '/services/': { faq: { first: '補足の文です。' } } })
  assert.deepEqual(faq['/services/'].questions.map(entry => entry.answer), ['元の回答です。補足の文です。', '別の回答です。'])
  assert.deepEqual(added, [faq['/services/'].questions[0]])
  assert.deepEqual(addFaqSupplements(groups(), { '/': {} }), [])
})

test('存在しないページや質問への補足は公開を止める', () => {
  for (const pages of [{ '/services/': { faq: { unknown: '補足' } } }, { '/unknown/': { faq: { first: '補足' } } }]) {
    assert.throws(() => addFaqSupplements(groups(), pages), /既存のFAQがありません/)
  }
})
