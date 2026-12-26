import assert from 'node:assert/strict'
import test from 'node:test'
import { suggestFaqIds } from '../src/lib/faq-suggestions.ts'

test('現在・開封済み・経路上の質問と重複を除き、7位以降からも補う', () => {
  const candidates = ['C', 'B', 'A', 'D', 'E', 'E', 'F', 'G', 'H']
  const result = suggestFaqIds(candidates, ['C', 'B', 'D'], ['A', 'B', 'C'], new Map(), new Set())
  assert.deepEqual(result, ['E', 'F', 'G'])
})

test('検索一致を優先しても未読の先頭を守り、候補外の一致は追加しない', () => {
  const hits = new Set(['候補外', 'D', 'C'])
  const result = suggestFaqIds(['A', 'B', 'C', 'D', 'E'], ['現在'], ['現在'], new Map(), hits)
  assert.deepEqual(result, ['A', 'C', 'D'])
})

test('直前の質問と共通する候補を優先し、さらに前の質問との共通性も加味する', () => {
  const neighbors = new Map([
    ['直前', ['D']],
    ['その前', ['D']],
    ['古い', ['B']],
  ])
  const opened = ['現在', '直前', 'その前', '古い']
  const candidates = ['A', 'B', 'C', 'D']
  assert.deepEqual(suggestFaqIds(candidates, opened, ['現在'], neighbors, new Set()), ['A', 'D', 'B'])
  assert.deepEqual(suggestFaqIds(candidates, opened.slice(0, 2), ['現在'], neighbors, new Set()), ['A', 'B', 'D'])
})

test('話題が変わったら古い質問だけに共通する候補を引き上げない', () => {
  const neighbors = new Map([['直前', ['現在', '別件']], ['その前', ['E']]])
  const candidates = ['A', 'B', 'C', 'D', 'E']
  const result = suggestFaqIds(candidates, ['現在', '直前', 'その前'], ['現在'], neighbors, new Set())
  assert.deepEqual(result, ['A', 'B', 'C'])
})

test('候補が少ないときは未読の件数だけ返す', () => {
  for (const candidates of [[], ['A'], ['A', 'B']]) {
    assert.deepEqual(suggestFaqIds(candidates, [], [], new Map(), new Set()), candidates)
  }
  assert.deepEqual(suggestFaqIds(['A'], ['A'], ['A'], new Map(), new Set()), [])
})

test('同点なら元の関連順を保ち、入力を変えずに同じ結果を返す', () => {
  const candidates = Object.freeze(['A', 'B', 'C', 'D', 'E', 'F'])
  const opened = Object.freeze(['現在', '直前'])
  const trail = Object.freeze(['直前', '現在'])
  const neighbors = new Map([['直前', Object.freeze(['D', 'D'])]])
  const hits = new Set(['F'])
  for (let i = 0; i < 2; i++) {
    assert.deepEqual(suggestFaqIds(candidates, opened, trail, neighbors, hits), ['A', 'B', 'D'])
  }
  assert.deepEqual([...neighbors], [['直前', ['D', 'D']]])
  assert.deepEqual([...hits], ['F'])
})
