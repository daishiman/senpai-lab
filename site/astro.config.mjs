import { defineConfig } from 'astro/config'
import { readFile, writeFile } from 'node:fs/promises'
import { publicContentSignal, resolveSiteOrigin } from './scripts/site-origin.mjs'
import { buildContentJourney } from './scripts/content-journey.mjs'
import { sourceFingerprint } from './scripts/build-fingerprint.mjs'
import { makeRss, makeSitemap, readArticleEntries } from './scripts/search-feeds.mjs'
import searchIntents from './src/data/search-intents.json' with { type: 'json' }

const publicOrigin = resolveSiteOrigin()
let fingerprint

// 個別の案内は llms.txt.ts に保持し、新しい固定ページなどは実際のHTMLの見出しから補う。
async function completeLlms(dir, nodes) {
  const file = new URL('llms.txt', dir)
  const original = await readFile(file, 'utf8')
  const known = new Set([...original.matchAll(/^- \[[^\]]+\]\(([^)\s]+)\)/gm)].map(match => match[1]))
  const additions = nodes.flatMap(({ path, title }) => {
    const url = new URL(path, publicOrigin).href
    const label = title.replace(/[\[\]]/g, '')
    return known.has(url) ? [] : [`- [${label || path}](${url})`]
  })
  if (additions.length) {
    await writeFile(file, [original.trimEnd(), '', '## その他の公開ページ', ...additions, ''].join('\n'))
  }
}

export default defineConfig({
  output: 'static',
  // 初回訪問時のCSS取得待ちをなくし、本文と同じ応答で描画できるようにする。
  build: { inlineStylesheets: 'always' },
  trailingSlash: 'always',
  site: publicOrigin,
  integrations: [{
    name: 'senpai-lab-build-metadata',
    hooks: {
      'astro:build:start': async () => {
        fingerprint = await sourceFingerprint()
      },
      'astro:build:done': async ({ dir, pages }) => {
        if (!fingerprint || fingerprint !== await sourceFingerprint()) {
          throw new Error('ビルド中にソースが変更されました。最新の内容で再生成してください。')
        }
        const builtAt = new Date().toISOString()
        const journey = await buildContentJourney(dir, pages, fingerprint, builtAt)
        const nodes = journey.nodes.filter(node => node.path.startsWith('/'))
        const articleEntries = publicOrigin ? await readArticleEntries(dir, nodes, publicOrigin) : []
        await Promise.all([
          writeFile(new URL('content-journey.json', dir), JSON.stringify(journey) + '\n'),
          writeFile(new URL('sitemap.xml', dir), makeSitemap(nodes, publicOrigin, articleEntries, searchIntents.manualPageUpdates)),
          writeFile(new URL('build-info.json', dir), JSON.stringify({ sourceFingerprint: fingerprint, builtAt, origin: publicOrigin ?? null }) + '\n'),
          ...(publicOrigin ? [completeLlms(dir, nodes)] : []),
          ...(publicOrigin ? [writeFile(new URL('rss.xml', dir), makeRss(articleEntries, publicOrigin)),
            writeFile(new URL('_headers', dir), `/*\n  Content-Signal: ${publicContentSignal}\n/_astro/*\n  Cache-Control: public, max-age=31536000, immutable\n/rss.xml\n  Content-Type: application/rss+xml; charset=utf-8\n/content-journey.json\n  X-Robots-Tag: noindex\n/build-info.json\n  X-Robots-Tag: noindex\n`)] : []),
        ])
      },
    },
  }],
})
