import assert from 'node:assert/strict'
import { test } from 'node:test'
import { youtubeExternalLink, youtubeVideo } from '../src/lib/youtube.ts'

const video = '9KYwHtlAGac'

test('YouTubeの動画リンクを指定の形式に揃え、再生位置を維持する', () => {
  const expected = `https://youtu.be/${video}?openExternalBrowser=1&t=198s`
  for (const url of [
    `https://www.youtube.com/watch?v=${video}&t=198s`,
    `https://m.youtube.com/watch?v=${video}&t=198s`,
    `https://youtu.be/${video}?t=198s&openExternalBrowser=0&openExternalBrowser=1`,
    `https://www.youtube.com/shorts/${video}?t=198s`,
    expected,
  ]) {
    assert.equal(youtubeExternalLink(url), expected)
    assert.deepEqual(youtubeVideo(url), { id: video, timestamp: '3:18' })
  }
  assert.equal(youtubeExternalLink(`https://www.youtube.com/watch?v=${video}`), `https://youtu.be/${video}?openExternalBrowser=1`)
  assert.equal(youtubeExternalLink(`https://youtu.be/${video}?list=PL123&index=2#t=15`), `https://youtu.be/${video}?openExternalBrowser=1&list=PL123&index=2#t=15`)
})

test('動画以外のYouTubeリンクはパスを保持し、他サイトや内部リンクは変換しない', () => {
  assert.equal(youtubeExternalLink('https://www.youtube.com/@senpai'), 'https://www.youtube.com/@senpai?openExternalBrowser=1')
  assert.equal(youtubeExternalLink('https://www.youtube.com/playlist?list=PL123'), 'https://www.youtube.com/playlist?openExternalBrowser=1&list=PL123')
  for (const href of ['/contact/', '#faq', 'https://note.com/example', 'https://www.youtube.com.example.com/watch?v=9KYwHtlAGac', 'mailto:test@example.com']) {
    assert.equal(youtubeExternalLink(href), href)
    assert.equal(youtubeVideo(href), undefined)
  }
})
