import { defineConfig } from 'astro/config'
import { writeFile } from 'node:fs/promises'
import { publicContentSignal, resolveSiteOrigin } from './scripts/site-origin.mjs'
import { buildContentJourney } from './scripts/content-journey.mjs'
import { sourceFingerprint } from './scripts/build-fingerprint.mjs'

const publicOrigin = resolveSiteOrigin()
let fingerprint

function makeSitemap(pages) {
  const locations = publicOrigin ? pages
    .map(({ pathname }) => `/${pathname.split('/').filter(Boolean).join('/')}`)
    .filter(pathname => pathname !== '/404')
    .map(pathname => new URL(pathname === '/' ? pathname : `${pathname}/`, publicOrigin).href)
    .sort() : []
  const entries = locations.map(location => `  <url><loc>${location.replaceAll('&', '&amp;')}</loc></url>`)
  return ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ...entries, '</urlset>', ''].join('\n')
}

export default defineConfig({
  output: 'static',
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
        await Promise.all([
          writeFile(new URL('content-journey.json', dir), JSON.stringify(journey) + '\n'),
          writeFile(new URL('sitemap.xml', dir), makeSitemap(pages)),
          writeFile(new URL('build-info.json', dir), JSON.stringify({ sourceFingerprint: fingerprint, builtAt, origin: publicOrigin ?? null }) + '\n'),
          ...(publicOrigin ? [writeFile(new URL('_headers', dir), `/*\n  Content-Signal: ${publicContentSignal}\n/content-journey.json\n  X-Robots-Tag: noindex\n/build-info.json\n  X-Robots-Tag: noindex\n`)] : []),
        ])
      },
    },
  }],
})
