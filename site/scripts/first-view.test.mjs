import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { test } from 'node:test'
import { firstQuestions, firstViewLimits, splitFirst, splitQuestions } from '../src/data/first-view.ts'
import { numberMotions, phraseMotions, priceStart } from '../src/data/emphasis-motion.ts'
import { countAt } from '../src/lib/count-number.ts'

const source = new URL('../src/', import.meta.url)
const astroFiles = readdirSync(source, { recursive: true }).filter(name => name.endsWith('.astro'))
  .map(name => [name, readFileSync(new URL(name, source), 'utf8')])

test('上限までを先に見せ、残りが1件だけのボタンを作らない', () => {
  const sizes = count => splitFirst(Array.from({ length: count }, (_, index) => index), 3).map(part => part.length)
  assert.deepEqual([0, 2, 3, 4, 5, 9].map(sizes), [[0, 0], [2, 0], [3, 0], [2, 2], [3, 2], [3, 6]])
})

test('質問は5件までを先に見せ、残りも1件も落とさない', () => {
  assert.equal(firstViewLimits.questions, 5)
  for (const [group, ids] of Object.entries(firstQuestions)) {
    const questions = ['extra-1', 'extra-2', ...ids.toReversed(), 'extra-3'].map(id => ({ id }))
    const [first, rest] = splitQuestions(group, questions)
    assert.deepEqual(first.map(item => item.id), ids, group)
    assert.deepEqual(rest.map(item => item.id), ['extra-1', 'extra-2', 'extra-3'], group)
  }
})

test('先に見せる質問の指定は、重複がなく上限を超えない', () => {
  for (const [group, ids] of Object.entries(firstQuestions)) {
    assert.ok(ids.length <= firstViewLimits.questions, group)
    assert.equal(new Set(ids).size, ids.length, group)
  }
  assert.throws(() => splitQuestions('building-workflows', []), /先に見せる質問が見つかりません/)
})

test('続きのボタンは、何が出るかを言葉で示す', () => {
  const labels = astroFiles.flatMap(([name, text]) => [...text.matchAll(/<MoreFold label=(?:"([^"]+)"|\{`([^`]+)`\})/g)].map(match => [name, match[1] ?? match[2]]))
  assert.ok(labels.length > 0)
  for (const [name, label] of labels) assert.match(label, /.+も見る(?:（\$\{[\w.]+\}件）)?$/, `${name}: ${label}`)
})

test('数字は一方向にだけ動き、正しい値を通り過ぎない', () => {
  // 635分・63分のように刻みで割り切れない値は、丸めると終わりの直前に通り過ぎて戻って見える。
  const counts = [{ from: 0, to: 635, step: 60 }, { from: 0, to: 63, step: 5 }, { from: 0, to: 120, step: 5 },
    ...[598_000, 498_000, 148_000, 88_000].map(to => ({ from: priceStart(to), to, step: 1_000 }))]
  for (const count of counts) {
    const values = Array.from({ length: 101 }, (_, index) => countAt(count, index / 100))
    const down = count.from > count.to
    assert.equal(values[0], count.from)
    values.forEach((value, index) => {
      assert.ok(down ? value >= count.to : value <= count.to, `${count.to}: ${value}`)
      if (index) assert.ok(down ? value <= values[index - 1] : value >= values[index - 1], `${count.to}: ${value}`)
    })
  }
})

test('強調の動きは理由を書いた種類から選び、料金は必ず上から下げる', () => {
  assert.equal(numberMotions.price.motion, 'count-down')
  for (const [kind, { place, feeling, reason }] of Object.entries({ ...numberMotions, ...phraseMotions })) assert.ok(place && feeling && reason, kind)
  assert.deepEqual([598_000, 498_000, 148_000, 88_000, 100_000].map(priceStart), [1_000_000, 1_000_000, 200_000, 100_000, 200_000])
  for (const amount of [1, 99_999, 200_000, 200_001, 999_000]) assert.ok(priceStart(amount) > amount, String(amount))
  // 数える部品とその印は KeyNumber だけ、一文の印は PhraseText だけが使う。ページへ直接置くと、理由のない動きが増える。
  const uses = pattern => astroFiles.filter(([, text]) => pattern.test(text)).map(([name]) => name)
  assert.deepEqual(uses(/<SectionCount/), ['components/KeyNumber.astro'])
  assert.deepEqual(uses(/data-count-to=/), ['components/SectionCount.astro'])
  assert.deepEqual(uses(/data-key-phrase=/), ['components/PhraseText.astro'])
})
