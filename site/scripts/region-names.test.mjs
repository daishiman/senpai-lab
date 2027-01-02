import assert from 'node:assert/strict'
import { readdir, readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

const source = fileURLToPath(new URL('../src/', import.meta.url))
const read = path => readFile(source + path, 'utf8')
const visitRegion = (await read('lib/site-data.ts')).match(/export const visitRegion = '([^']+)'/)[1]
const titles = Object.entries(JSON.parse(await read('data/seo-overrides.json'))).map(([path, page]) => [path, page.title])

// 実際に行った場所を書く、活動・実績の記録。訪問・支援の案内とは書き方を分ける。
const activityPages = ['pages/articles/index.astro', 'pages/works.astro', 'pages/works/practice.astro', 'pages/works/publishing.astro']

test('トップと各サービスの題名は、訪問・支援の地域を同じ書き方にする', async () => {
  for (const [path, title] of titles) assert.ok(title.includes(visitRegion), `${path}: ${title}`)
  for (const page of ['about', 'contact']) {
    assert.match(await read(`pages/${page}.astro`), /searchTitle=\{`[^`]*\$\{visitRegion\}/, page)
  }
})

test('トップの大見出しは題名と同じ地域の書き方にし、対応エリアの見出しは目次と同じ名前にする', async () => {
  const home = await read('pages/index.astro')
  assert.match(home, /<MotionHeading[^>]*>.*\{visitRegion\}の/)
  assert.match(home, /href: '#service-area', label: '対応エリア'/)
  assert.match(home, /<h2 id="service-area">対応エリア<\/h2>/)
})

// 遠い地域は日程しだいなので、対面は選べる方法として案内する。話を聞く意味の「伺います」は対象にしない。
test('職場への訪問を約束せず、対面相談ができると案内する', async () => {
  const files = (await readdir(source, { recursive: true }))
    .filter(file => /\.(?:astro|ts|json)$/.test(file) && file !== 'data/search-intents.json')
  const promised = []
  for (const file of files) {
    for (const [found] of (await read(file)).matchAll(/(?:職場|地域|周辺|県内)(?:に|へ|にも|へも)伺|職場への訪問|職場を訪問|職場へ訪問|県内へ訪問|地域への訪問/g)) promised.push(`${file}: ${found}`)
  }
  assert.deepEqual(promised, [])
})

test('活動・実績の記録のほかに、地域の別の書き方を混ぜない', async () => {
  const files = (await readdir(source, { recursive: true }))
    .filter(file => /\.(?:astro|ts|json)$/.test(file) && !activityPages.includes(file) && file !== 'data/search-intents.json')
  const mixed = []
  for (const file of files) {
    for (const [found] of (await read(file)).matchAll(/明石・兵庫|明石・神戸・兵庫/g)) mixed.push(`${file}: ${found}`)
  }
  assert.deepEqual(mixed, [])
})
