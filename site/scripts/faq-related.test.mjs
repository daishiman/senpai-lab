import assert from 'node:assert/strict'
import { test } from 'node:test'
import { relatedFaqIds } from '../src/lib/faq-related.ts'

const training = '/services/training/'
const faq = (id, { question = 'AIについて相談できますか？', path = `/articles/${id}/`, topic = path, references = [] } = {}) =>
  Object.freeze({ id, question, topic, path, references: Object.freeze(references) })

test('重複したIDは拒否し、空の一覧は空のまま返す', () => {
  assert.throws(() => relatedFaqIds([faq('same'), faq('same')]), /重複.*same/)
  assert.equal(relatedFaqIds([]).size, 0)
})

test('同じサービスは掲載順で次の質問から全件を返し、自分を含めない', () => {
  const items = Array.from({ length: 8 }, (_, index) => faq(`t${index}`, { path: training }))
  const related = relatedFaqIds(items)
  assert.deepEqual([...related.keys()], items.map(item => item.id))
  assert.deepEqual(related.get('t0'), ['t1', 't2', 't3', 't4', 't5', 't6', 't7'])
  assert.deepEqual(related.get('t6'), ['t7', 't0', 't1', 't2', 't3', 't4', 't5'])
})

test('特徴的な語が共通する別ページの質問は、ページが同じだけの質問より先にする', () => {
  const related = relatedFaqIds([
    faq('current', { path: training, question: '議事録をAIで作れますか？' }),
    faq('same-page', { path: training }),
    faq('same-subject', { question: '議事録はどこへ送りますか？' }),
  ])
  assert.deepEqual(related.get('current'), ['same-subject', 'same-page'])
})

test('全体の2割以下の質問に出る主題語は、6件以上で使っても根拠に残す', () => {
  const items = Array.from({ length: 40 }, (_, index) =>
    faq(`s${index}`, index < 6 ? { question: 'カレンダーは使えますか？' } : {}))
  const related = relatedFaqIds(items)
  assert.deepEqual(related.get('s0'), ['s1', 's2', 's3', 's4', 's5'])
  assert.deepEqual(related.get('s6'), [])
})

test('明示した次の質問は根拠がなくても指定順で冒頭に置き、重複させない', () => {
  const related = relatedFaqIds([
    { ...faq('price', { path: training }), nextIds: ['terms', 'content'] },
    faq('format', { path: training }),
    faq('content', { path: training }),
    faq('terms'),
  ])
  assert.deepEqual(related.get('price'), ['terms', 'content', 'format'])
  assert.deepEqual(related.get('terms'), [])
})

test('明示した次の質問の誤りは拒否する', () => {
  const build = nextIds => () => relatedFaqIds([{ ...faq('a'), nextIds }, faq('b')])
  assert.throws(build(['missing']), /見つかりません.*a → missing/)
  assert.throws(build(['a']), /自分自身.*a/)
  assert.throws(build(['b', 'b']), /重複.*a/)
})

test('同じサービスの中では根拠の多い質問を先にし、別ページはその後に置く', () => {
  const related = relatedFaqIds([
    faq('current', { path: training, references: ['video'] }),
    faq('outside', { references: ['video'] }),
    faq('next', { path: training }),
    faq('same-source', { path: training, references: ['video'] }),
    faq('article', { topic: training, references: ['video'] }),
    faq('other-service', { path: '/services/workflows/' }),
  ])
  assert.deepEqual(related.get('current'), ['same-source', 'next', 'outside', 'article'])
  assert.deepEqual(related.get('other-service'), [])
})

test('異なるページは、関連支援が同じだけではつなげない', () => {
  const related = relatedFaqIds([
    faq('service', { path: training }),
    faq('parent-child', { topic: training, question: '親子でゲームを作れますか？' }),
    faq('curriculum', { topic: training, question: 'カリキュラムはありますか？' }),
  ])
  for (const [id, candidates] of related) assert.deepEqual(candidates, [], id)
})

test('単一主題の同じページでは、共通の出典や語がなくても続く質問を出す', () => {
  for (const path of ['/contact/', training, '/articles/sample/', '/works/hyogo-ai/', '/privacy/']) {
    const related = relatedFaqIds([faq('a', { path }), faq('b', { path }), faq('other')])
    assert.deepEqual(Object.fromEntries(related), { a: ['b'], b: ['a'], other: [] }, path)
  }
})

test('広範なページや孤立した記事は、助詞・AI・一般的な語だけではつなげない', () => {
  const broad = ['/', '/services/', '/faq/', '/works/', '/works/practice/', '/about/', '/articles/', '/news/']
  const related = relatedFaqIds([
    ...broad.flatMap(path => [faq(`${path}a`, { path }), faq(`${path}b`, { path })]),
    faq('article'),
  ])
  for (const [id, candidates] of related) assert.deepEqual(candidates, [], id)
})

test('別分野でも、共通の出典や特徴的な語があればつなげる', () => {
  const related = relatedFaqIds([
    faq('source-a', { references: ['note', 'note'] }),
    faq('source-b', { references: ['note'] }),
    faq('minutes-a', { question: '議事録をAIで作れますか？' }),
    faq('minutes-b', { question: '議事録はどこへ送りますか？' }),
    faq('width-a', { question: 'ＰＥＡＴＩＸで申し込めますか？' }),
    faq('width-b', { question: 'Peatixはどこで見られますか？' }),
    faq('alone', { question: '親子で楽しめますか？' }),
  ])
  assert.deepEqual(Object.fromEntries(related), {
    'source-a': ['source-b'], 'source-b': ['source-a'],
    'minutes-a': ['minutes-b'], 'minutes-b': ['minutes-a'],
    'width-a': ['width-b'], 'width-b': ['width-a'],
    alone: [],
  })
})

test('使う質問が少ない出典ほど優先する', () => {
  const related = relatedFaqIds([
    faq('current', { references: ['common', 'rare'] }),
    faq('common-a', { references: ['common'] }),
    faq('common-b', { references: ['common'] }),
    faq('rare', { references: ['rare'] }),
  ])
  assert.deepEqual(related.get('current'), ['rare', 'common-a', 'common-b'])
})

test('質問が増えて広く使われるようになった語は、根拠から外れる', () => {
  const items = Array.from({ length: 6 }, (_, index) => faq(`c${index}`, { question: 'カレンダーは使えますか？' }))
  assert.equal(relatedFaqIds(items.slice(0, 5)).get('c0').length, 4)
  assert.deepEqual(relatedFaqIds(items).get('c0'), [])
})

test('長いサービスページでも同じ出典を扱う記事へ進める', () => {
  const local = Array.from({ length: 9 }, (_, i) =>
    faq('q' + i, { path: '/services/example/', references: i === 0 ? ['source'] : [] }))
  const result = relatedFaqIds([...local, faq('article', { references: ['source'] })])
  assert.deepEqual(result.get('q0').slice(0, 3), ['q1', 'q2', 'article'])
})
