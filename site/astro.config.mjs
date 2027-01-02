import { defineConfig } from 'astro/config'
import { readFile, writeFile } from 'node:fs/promises'
import { publicContentSignal, resolveSiteOrigin } from './scripts/site-origin.mjs'
import { buildContentJourney } from './scripts/content-journey.mjs'
import { sourceFingerprint } from './scripts/build-fingerprint.mjs'
import { makeRss, makeSitemap, readArticleEntries, readPageDescription } from './scripts/search-feeds.mjs'
import { writeSearchFiles } from './scripts/site-search-source.mjs'
import { shortenScopes } from './scripts/short-scopes.mjs'
import searchIntents from './src/data/search-intents.json' with { type: 'json' }
import searchSummaries from './src/data/site-search-summaries.json' with { type: 'json' }
import searchTerms from './src/data/site-search-terms.json' with { type: 'json' }
import siteData from './src/data/site.json' with { type: 'json' }

const publicOrigin = resolveSiteOrigin()
let fingerprint

// 個別の案内は llms.txt.ts に保持し、未掲載の公開ページは実際のHTMLの見出しと説明から補う。
async function completeLlms(dir, nodes) {
  const file = new URL('llms.txt', dir)
  const original = await readFile(file, 'utf8')
  const known = new Set([...original.matchAll(/^- \[[^\]]+\]\(([^)\s]+)\)/gm)].map(match => match[1]))
  const missing = nodes.filter(({ path }) => !known.has(new URL(path, publicOrigin).href))
  const additions = await Promise.all(missing.map(async ({ path, title }) => {
    const label = title.replace(/[\[\]]/g, '')
    return `- [${label || path}](${new URL(path, publicOrigin).href}): ${await readPageDescription(dir, path)}`
  }))
  if (additions.length) {
    await writeFile(file, [original.trimEnd(), '', '## その他の公開ページ', ...additions, ''].join('\n'))
  }
}

// FAQのない新規固定ページも、静的生成した公開ページの見出しから探せるようにする。
// 記事・サービスなどはすでにFAQ側で説明や見出し付きで登録している。
async function completeFaqLinks(dir, nodes) {
  const file = new URL('faq/index.html', dir)
  const html = await readFile(file, 'utf8')
  const marker = /<template data-extra-pages[^>]*><\/template>/
  if (!marker.test(html)) throw new Error('FAQの関連ページ欄を確認してください。')
  const listed = new Set(Array.from(html.matchAll(/data-page-topic="([^"]+)"/g), match => match[1]))
  const additions = nodes.flatMap(({ path, title }) => {
    if (path === '/faq/' || listed.has(path)) return []
    if (!/^\/(?:[\p{L}\p{N}_%-]+\/)*$/u.test(path)) throw new Error(`公開ページのURLを確認してください: ${path}`)
    listed.add(path)
    const label = title.replaceAll('&', '&amp;').replaceAll('<', '&lt;')
    return [`<li data-page-topic="${path}"><a class="text-link" href="${path}">${label}</a></li>`]
  })
  await writeFile(file, html.replace(marker, () => additions.join('')))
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
      'astro:build:done': async ({ dir, pages, logger }) => {
        if (!fingerprint || fingerprint !== await sourceFingerprint()) {
          throw new Error('ビルド中にソースが変更されました。最新の内容で再生成してください。')
        }
        const builtAt = new Date().toISOString()
        const journey = await buildContentJourney(dir, pages, fingerprint, builtAt)
        const nodes = journey.nodes.filter(node => node.path.startsWith('/'))
        const articleEntries = publicOrigin ? await readArticleEntries(dir, nodes, publicOrigin) : []
        await Promise.all([
          completeFaqLinks(dir, nodes),
          writeFile(new URL('content-journey.json', dir), JSON.stringify(journey) + '\n'),
          writeFile(new URL('sitemap.xml', dir), makeSitemap(nodes, publicOrigin, articleEntries, searchIntents.manualPageUpdates)),
          writeFile(new URL('build-info.json', dir), JSON.stringify({ sourceFingerprint: fingerprint, builtAt, origin: publicOrigin ?? null }) + '\n'),
          ...(publicOrigin ? [completeLlms(dir, nodes)] : []),
          ...(publicOrigin ? [writeFile(new URL('rss.xml', dir), makeRss(articleEntries, publicOrigin)),
            writeFile(new URL('_headers', dir), `/*\n  Content-Signal: ${publicContentSignal}\n/_astro/*\n  Cache-Control: public, max-age=31536000, immutable\n/rss.xml\n  Content-Type: application/rss+xml; charset=utf-8\n/content-journey.json\n  X-Robots-Tag: noindex\n/build-info.json\n  X-Robots-Tag: noindex\n/search-index.json\n  X-Robots-Tag: noindex\n/search-choices.json\n  X-Robots-Tag: noindex\nhttps://:project.pages.dev/*\n  X-Robots-Tag: noindex\nhttps://:version.:project.pages.dev/*\n  X-Robots-Tag: noindex\n`)] : []),
        ])
        // FAQのページも書き終えてから、公開するHTMLだけを元に検索の索引をつくる。
        const searchNotes = await writeSearchFiles(dir, { ...searchTerms, summaries: searchSummaries, services: siteData.services, paths: nodes.map(node => node.path) })
        for (const note of searchNotes) logger.warn(note)
        // 最後に、全ページの目印をまとめて短くする。
        await shortenScopes(dir)
      },
    },
  }],
})
