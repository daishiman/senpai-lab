import { mkdtemp, mkdir, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { makeRss, makeSitemap, readArticleEntries } from './search-feeds.mjs'

test('公開記事だけをRSSに出し、公開日・更新日のある記事だけをサイトマップに記録する', async t => {
  const root = await mkdtemp(join(tmpdir(), 'senpai-search-feeds-'))
  t.after(() => rm(root, { recursive: true, force: true }))
  const dir = pathToFileURL(`${root}/`)
  const origin = 'https://example.invalid'
  const first = '/articles/one/'
  const second = '/articles/two/'
  const nodes = [{ path: '/' }, { path: '/articles/' }, { path: first }, { path: second }]
  async function article(path, dates = {}) {
    const file = join(root, path, 'index.html')
    await mkdir(join(root, path), { recursive: true })
    const entity = { '@type': 'Article', headline: '公開記事 & 記号', description: '説明 <例>', mainEntityOfPage: origin + path, ...dates }
    await writeFile(file, `<script type="application/ld+json">${JSON.stringify(entity)}</script>`)
  }
  await article(first, { datePublished: '2026-12-01', dateModified: '2026-12-20' })
  await article(second)
  const entries = await readArticleEntries(dir, nodes, origin)
  const sitemap = makeSitemap(nodes, origin, entries)
  assert.match(sitemap, /<loc>https:\/\/example\.invalid\/articles\/one\/<\/loc><lastmod>2026-12-20<\/lastmod>/)
  assert.match(sitemap, /<loc>https:\/\/example\.invalid\/articles\/two\/<\/loc><\/url>/)
  assert.equal([...sitemap.matchAll(/<lastmod>/g)].length, 1)
  assert.doesNotMatch(makeSitemap(nodes, undefined, []), /<loc>/)
  const rss = makeRss(entries, origin)
  assert.equal([...rss.matchAll(/<item>/g)].length, 2)
  assert.match(rss, /<title>公開記事 &amp; 記号<\/title>/)
  assert.match(rss, /<description>説明 &lt;例&gt;<\/description>/)
  assert.doesNotMatch(rss, /<pubDate>/)

  for (const dates of [
    { datePublished: '2026-12-01', dateModified: '2026-11-30' },
    { datePublished: '2026-02-30' },
    { dateModified: '2026-12-01' },
  ]) {
    await article(first, dates)
    await assert.rejects(readArticleEntries(dir, nodes, origin), /記事の公開日・更新日/)
  }
})
