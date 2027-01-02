import assert from 'node:assert/strict'
import { test } from 'node:test'
import { pickSideNews } from '../src/lib/side-news.ts'

const articles = Array.from({ length: 7 }, (_, index) => ({ slug: `a${index}`, path: `/articles/a${index}/` }))
const ids = ['9KYwHtlAGa0', '9KYwHtlAGa1', '9KYwHtlAGa2']
const videos = ids.map(id => ({ url: `https://www.youtube.com/watch?v=${id}` }))
const pick = (body = '', currentPath = '/about/') => {
  const news = pickSideNews({ body, currentPath, articles, videos })
  return { articles: news.articles.map(item => item.slug), videos: news.videos.map(item => item.url) }
}

test('新しい順に記事3本と動画1本を選ぶ', () => {
  assert.deepEqual(pick(), { articles: ['a0', 'a1', 'a2'], videos: [videos[0].url] })
})

test('本文で紹介済みの記事・動画と、いま見ている記事を除く', () => {
  const body = `<a href="/articles/a1/#point">記事</a><a href="https://youtu.be/${ids[0]}?openExternalBrowser=1&amp;t=30s">動画</a>`
  assert.deepEqual(pick(body, '/articles/a0/'), { articles: ['a2', 'a3', 'a4'], videos: [videos[1].url] })
})

test('新しい記事・動画を本文がすべて紹介していれば、古いもので埋めない', () => {
  const links = [...articles.slice(0, 5).map(item => item.path), ...videos.slice(0, 2).map(item => item.url)]
  assert.deepEqual(pick(links.map(href => `<a href="${href}">紹介</a>`).join('')), { articles: [], videos: [] })
})

test('本文に動画が3本以上あるページでは、動画を足さない', () => {
  const body = ['abcdefghij0', 'abcdefghij1', 'abcdefghij2'].map(id => `<a href="https://youtu.be/${id}">動画</a>`).join('')
  assert.deepEqual(pick(body), { articles: ['a0', 'a1', 'a2'], videos: [] })
})
