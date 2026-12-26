import { mkdtemp, mkdir, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { makeRss, makeSitemap, readArticleEntries, readPageDescription } from './search-feeds.mjs'

test('公開ページの説明を1行で読み取り、欠落・空・重複を検出する', async t => {
  const root = await mkdtemp(join(tmpdir(), 'senpai-page-description-'))
  t.after(() => rm(root, { recursive: true, force: true }))
  const dir = pathToFileURL(`${root}/`)
  await mkdir(join(root, 'new'))
  const meta = content => `<meta name="description" content="${content}">`
  const write = head => writeFile(join(root, 'new/index.html'), `<head>${head}</head><main><p>本文</p></main>`)
  await write(meta('相談 &amp; 研修の\n  ご案内'))
  assert.equal(await readPageDescription(dir, '/new/'), '相談 & 研修の ご案内')
  for (const head of ['', meta(' '), meta('一つ目') + meta('二つ目')]) {
    await write(head)
    await assert.rejects(readPageDescription(dir, '/new/'), /公開ページの説明/)
  }
})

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


test('確認済みの変更記録を公開ページだけに反映し、古い記事日付との不整合を検出する', () => {
  const origin = 'https://example.invalid'
  const nodes = [{ path: '/' }, { path: '/services/' }, { path: '/articles/one/' }, { path: '/articles/two/' }]
  const articles = [{ path: '/articles/one/', lastmod: '2026-12-20' }, { path: '/articles/two/' }]
  const updates = [
    { path: '/', date: '2026-12-19', reason: '本文を更新' },
    { path: '/', date: '2026-12-22', reason: '本文を更新' },
    { path: '/articles/one/', date: '2026-12-19', reason: '本文を更新' },
    { path: '/articles/two/', date: '2026-12-22', reason: '本文を更新' },
    { path: '/unpublished/', date: '2026-12-22', reason: '過去の公開変更記録' },
  ]
  const sitemap = makeSitemap(nodes, origin, articles, updates)
  assert.match(sitemap, /<loc>https:\/\/example\.invalid\/<\/loc><lastmod>2026-12-22<\/lastmod>/)
  assert.match(sitemap, /<loc>https:\/\/example\.invalid\/articles\/one\/<\/loc><lastmod>2026-12-20<\/lastmod>/)
  assert.match(sitemap, /<loc>https:\/\/example\.invalid\/articles\/two\/<\/loc><lastmod>2026-12-22<\/lastmod>/)
  assert.match(sitemap, /<loc>https:\/\/example\.invalid\/services\/<\/loc><\/url>/)
  assert.doesNotMatch(sitemap, /unpublished/)
  assert.throws(() => makeSitemap(nodes, origin, articles, [{ path: '/', date: '2026-02-30', reason: '本文更新' }]), /変更記録/)
  assert.throws(() => makeSitemap(nodes, origin, articles, [{ path: '/articles/one/', date: '2026-12-22', reason: '本文更新' }]), /更新日と変更記録/)
})
