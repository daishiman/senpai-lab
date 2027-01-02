import assert from 'node:assert/strict'
import { after, before, test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'
import {
  articleSearchEntry, createArticleIndex, foldOlder, groupLimit, groupReadings, readingCategories, readingCategoryOf,
} from '../src/lib/article-directory.ts'

// 記事データはAstroの環境変数と拡張子なしの読み込みを使うため、Viteで実物を読む。
let server
let articles
before(async () => {
  server = await createServer({
    root: fileURLToPath(new URL('../', import.meta.url)),
    configFile: false, appType: 'custom', logLevel: 'error',
    server: { middlewareMode: true, hmr: false, ws: false, watch: null },
    optimizeDeps: { noDiscovery: true },
  })
  ;({ articles } = await server.ssrLoadModule('/src/data/articles.ts'))
})
after(() => server?.close())

const sample = (slug, extra = {}) => ({
  slug, draftedOn: '2026-12-01', topic: '話題', title: slug, description: '説明です。', sections: [], ...extra,
})
const slugsFor = (items, query) => [...(createArticleIndex(items.map(articleSearchEntry))(query)?.keys() ?? [])].map(i => items[i].slug)

test('全記事がちょうど1つの分類に入り、件数の合計が一致する', () => {
  const groups = groupReadings(articles)
  const slugs = groups.flatMap(group => [...group.recent, ...group.older].map(item => item.slug))
  assert.deepEqual([...slugs].sort(), articles.map(item => item.slug).sort())
  assert.equal(groups.reduce((sum, group) => sum + group.count, 0), articles.length)
  assert.deepEqual(readingCategories.map(({ id }) => id), ['start', 'examples', 'quality', 'learn'], '直リンクのidを保つ')
})

test('公開済みの記事の分類を変えない', () => {
  // 週次で増える記事では失敗しないよう、件数ではなく公開済みの14件の分類を固定する。
  const expected = {
    start: ['find-the-first-task', 'set-a-finish-line', 'weekly-ai-adoption-2026-12-27'],
    examples: ['fax-order-ai-workflow', 'ai-business-efficiency-examples', 'ai-harness-design', 'weekly-workflows-2026-12-21'],
    quality: ['compare-ai-research-results', 'review-an-ai-workflow'],
    learn: ['parent-child-ai-game-workshop', 'akashi-ai-consultation', 'training-by-individual-questions', 'hyogo-ai-community', 'weekly-training-2026-12-30'],
  }
  for (const [category, slugs] of Object.entries(expected)) {
    for (const slug of slugs) {
      const article = articles.find(item => item.slug === slug)
      assert.ok(article, slug)
      assert.equal(readingCategoryOf(article), category, slug)
    }
  }
})

test('未知の話題やサービスの記事も受け皿に入り、記事の指定は規則より優先する', () => {
  assert.equal(readingCategoryOf(sample('unknown')), 'learn')
  assert.equal(readingCategoryOf(sample('new-service', { service: 'future-service' })), 'learn')
  assert.equal(readingCategoryOf(sample('checked', { service: 'ai-adoption', topic: 'AIの精度' })), 'quality')
  assert.equal(readingCategoryOf(sample('chosen', { service: 'workflows', topic: 'AIの精度', readingCategory: 'start' })), 'start')
})

test('しきい値を超えた分類だけ、新しい記事を見せて残りを分ける', () => {
  const make = count => Array.from({ length: count }, (_, i) => sample(`a${i}`, { publishedOn: `2026-12-${String(i + 1).padStart(2, '0')}` }))
  assert.deepEqual(foldOlder([]), { recent: [], older: [] })
  const [full] = groupReadings(make(groupLimit))
  assert.equal(full.recent.length, groupLimit)
  assert.equal(full.older.length, 0)
  const [folded] = groupReadings(make(groupLimit + 1))
  assert.equal(folded.count, groupLimit + 1)
  assert.equal(folded.recent.length, groupLimit - 1)
  assert.deepEqual(folded.older.map(item => item.slug), ['a1', 'a0'], '古い記事を後ろに残す')
})

test('実際の記事を、全角半角や言い換えの違いによらず探せる', () => {
  const fax = slugsFor(articles, 'FAX')
  assert.ok(fax.includes('fax-order-ai-workflow'))
  assert.ok(fax.length < articles.length)
  assert.deepEqual(slugsFor(articles, 'ＦＡＸ'), fax)
  assert.deepEqual(slugsFor(articles, 'fax'), fax)
  const minutes = slugsFor(articles, '議事録')
  assert.ok(minutes.includes('ai-harness-design'))
  assert.deepEqual(slugsFor(articles, '会議録'), minutes)
  assert.deepEqual(slugsFor(articles, '存在しない検索語の確認'), [])
})

test('複数の語はすべて含む記事だけを返し、語がなければ絞り込まない', () => {
  const items = [sample('both', { title: '倉庫の在庫' }), sample('one', { title: '倉庫の見取り図' })]
  assert.deepEqual(slugsFor(items, '倉庫 在庫'), ['both'])
  assert.deepEqual(slugsFor(items, '倉庫　在庫'), ['both'])
  const find = createArticleIndex(items.map(articleSearchEntry))
  for (const query of ['', '　 ']) assert.equal(find(query), null)
})

test('章名だけに当たる語は、その章の番号を返す', () => {
  const items = [sample('chapters', {
    title: '倉庫の仕事',
    sections: [{ outlineTitle: '概要', title: '最初に' }, { outlineTitle: '棚卸し', title: '毎月の数を合わせる' }],
  })]
  const find = createArticleIndex(items.map(articleSearchEntry))
  assert.deepEqual(find('倉庫').get(0), [], '題名に当たるときは章を開かない')
  assert.deepEqual(find('棚卸し').get(0), [1])
  assert.deepEqual(find('毎月').get(0), [1], '長い章題も対象にする')
  assert.deepEqual(find('倉庫 棚卸し').get(0), [1])
  assert.equal(find('棚卸し 存在しない').size, 0)
})
