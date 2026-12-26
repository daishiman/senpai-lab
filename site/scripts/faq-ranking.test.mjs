import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createFaqIndex } from '../src/lib/faq-ranking.ts'

const training = '/services/training/'
const contact = '/contact/'
const items = [
  { id: 'a', topic: contact, question: '初回相談に費用はかかりますか？', answer: '初回は無料です。', hints: '無料相談' },
  { id: 'b', topic: training, question: '研修の内容は？', answer: '料金や相談の例も紹介します。', hints: '初心者' },
  { id: 'c', topic: training, question: '社員向けAI研修の料金は？', answer: '148,000円です。', hints: '法人向け' },
  { id: 'd', topic: '/articles/1/', question: '開催報告', answer: '参加者の声', hints: '研修 費用' },
  { id: 'e', topic: '/articles/2/', question: '勉強会', answer: 'AI研修の価格を紹介します。', hints: '' },
]
const { search } = createFaqIndex(items)

test('質問への直接一致を先頭にし、ヒントや回答だけの一致も全件返す', () => {
  for (const query of ['研修の費用はいくらですか？', '講習 値段', 'トレーニング　ひよう', '研修 料金 費用']) {
    assert.deepEqual(search(query), ['c', 'd', 'b', 'e'], query)
  }
  assert.deepEqual(search('けんしゅう'), ['b', 'c', 'd', 'e'])
  assert.deepEqual(search('研修を受けたい'), search('研修'))
  assert.deepEqual(search('社員にＡＩを教えたい'), ['c'])
  assert.deepEqual(search('初回相談は無料？'), ['a'])
  assert.deepEqual(search('１４８０００円'), ['c'])
})

test('直近の有効な質問の話題を追質問に反映し、別件と次の検索に持ち越さない', () => {
  const history = Object.freeze(['不明', 'b', 'a'])
  assert.deepEqual(search('いくらかかるの？', history), ['c', 'a', 'b', 'd', 'e'])
  assert.equal(search('いくら', ['a', 'b'])[0], 'a')
  // 関心のある研修の本文に費用への言及しかない時も、直接の回答を上に置く。
  assert.deepEqual(createFaqIndex(items.slice(0, 2)).search('いくら', history), ['a', 'b'])
  assert.deepEqual(search('相談 料金', history), ['a', 'b'])
  assert.deepEqual(search('いくらかかるの？'), ['a', 'c', 'd', 'b', 'e'])
})

test('空、助詞だけ、未知語を含む不一致では履歴から補完しない', () => {
  for (const query of ['', '　？', 'の は に を が と も で', 'について', '研修 料金 助成金', '研修の費用と助成金']) {
    assert.deepEqual(search(query, ['c']), [], query)
  }
  assert.deepEqual(createFaqIndex([]).search('研修'), [])
})

test('記事の任意のIDやURLでも未知語を照合し、同点は入力順を保つ', () => {
  const articles = ['z', 'constructor', 'a'].map(id => ({
    id, question: '講習', answer: '費用', hints: '助成金', topic: '/blog/2026/',
  }))
  const index = createFaqIndex(articles)
  articles[0].question = '変更後'
  assert.deepEqual(index.search('研修 料金 助成金'), ['z', 'constructor', 'a'])
})

test('研修や相談の口語表現でも、質問とヒントの両方で扱う項目を優先する', () => {
  const index = createFaqIndex([
    { id: '比較', topic: '一覧', question: '自動化や研修を相談できますか？', hints: '', answer: '費用は個別に案内します。' },
    { id: '開催', topic: '講座', question: '企業が社員向けの研修を依頼するときの料金は？', hints: '社員研修 研修料金', answer: '' },
    { id: '初回', topic: '窓口', question: '初回相談に費用はかかりますか？', hints: '相談料', answer: '無料です。' },
    { id: '準備', topic: '窓口', question: '相談したいことが漠然としていても大丈夫？', hints: '事前準備', answer: '' },
  ])
  for (const query of [
    '研修', '研修を受けたい', '研修の値段ってどれぐらい？', '研修っていくらぐらいかかるの？',
    '会社で研修をしたい', '社員研修をお願いしたい',
  ]) {
    assert.equal(index.search(query)[0], '開催', query)
  }
  assert.deepEqual(index.search('研修'), ['開催', '比較'])
  assert.equal(index.search('相談料は？')[0], '初回')
  assert.deepEqual(index.search('相談するには何が必要？'), ['準備'])
  assert.deepEqual(index.search('研修って助成金は？'), [])
  assert.deepEqual(index.search('相談料と助成金'), [])
})

test('料金の対象が省略された場合だけ同じ話題の支援名を補う', () => {
  const index = createFaqIndex([
    { id: '比較', topic: '一覧', question: 'AI導入と自動化の違いは？', hints: '', answer: '費用は個別に案内します。' },
    { id: '導入', topic: '改善', question: 'AI導入・業務改善支援の費用は？', hints: '', answer: '' },
    { id: '期間', topic: '効率化', question: '業務自動化支援の契約期間は？', hints: '', answer: '' },
    { id: '月額', topic: '効率化', question: '月額料金には何が含まれますか？', hints: '', answer: '' },
    { id: '別件', topic: '別の話題', question: '月額料金は？', hints: '', answer: '' },
  ])
  assert.equal(index.search('AI導入いくら？')[0], '導入')
  assert.equal(index.search('AI導入の費用')[0], '導入')
  assert.deepEqual(index.search('自動化 費用'), ['月額', '比較'])
  assert.deepEqual(index.search('自動化 費用 助成金'), [])
  assert.deepEqual(index.search('自動化'), ['比較', '期間'])
})

test('作成や漏えいの意図を保ち、未登録の条件を残す', () => {
  const index = createFaqIndex([
    { id: '記録', topic: '効率化', question: '議事録を送付できますか？', hints: '', answer: '議事録の作成から送付まで。' },
    { id: '漏えい', topic: '安全', question: '情報の漏えいに気づいたら？', hints: '', answer: '' },
    { id: '他', topic: '効率化', question: '議事録の保管方法は？', hints: '', answer: '' },
  ])
  assert.deepEqual(index.search('会議メモを作りたい'), ['記録'])
  assert.deepEqual(index.search('情報が漏れないか心配'), ['漏えい'])
  assert.deepEqual(index.search('会議メモを英語で作りたい'), [])
})
