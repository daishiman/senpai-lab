import { readFile } from 'node:fs/promises'
import { parseDocument, DomUtils } from 'htmlparser2'
import site from '../src/data/site.json' with { type: 'json' }

const articlePath = /^\/articles\/[^/]+\/$/
const escapeXml = value => value.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&apos;')

function validDate(value) {
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) &&
    !value.startsWith('0000-') && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value
}

// 配信対象のHTMLを読み、原稿の日付やビルド日時ではなく公開記事に明示された日付のみを採用する。
export async function readArticleEntries(dir, nodes, origin) {
  return Promise.all(nodes.filter(node => articlePath.test(node.path)).map(async ({ path }) => {
    const html = await readFile(new URL(path.slice(1) + 'index.html', dir), 'utf8')
    const document = parseDocument(html)
    const entities = DomUtils.findAll(node => node.name === 'script' && node.attribs.type === 'application/ld+json', document.children)
      .map(node => JSON.parse(DomUtils.textContent(node)))
      .filter(entity => entity['@type'] === 'Article')
    const url = new URL(path, origin).href
    const [article] = entities
    if (entities.length !== 1 || typeof article.headline !== 'string' || !article.headline.trim() ||
        typeof article.description !== 'string' || !article.description.trim() || article.mainEntityOfPage !== url) {
      throw new Error(`記事の公開情報を確認してください: ${path}`)
    }
    const { datePublished, dateModified } = article
    if ((datePublished !== undefined && !validDate(datePublished)) ||
        (dateModified !== undefined && (!validDate(dateModified) || !datePublished || dateModified < datePublished))) {
      throw new Error(`記事の公開日・更新日を確認してください: ${path}`)
    }
    return { path, url, title: article.headline, description: article.description, lastmod: dateModified ?? datePublished }
  }))
}

// 公開ページに明示された説明だけを使い、本文からの要約や補足は生成しない。
export async function readPageDescription(dir, path) {
  const document = parseDocument(await readFile(new URL(path.slice(1) + 'index.html', dir), 'utf8'))
  const descriptions = DomUtils.findAll(node => node.name === 'meta' && node.attribs.name === 'description', document.children)
    .map(node => (node.attribs.content ?? '').replace(/\s+/g, ' ').trim())
  if (descriptions.length !== 1 || !descriptions[0]) throw new Error(`公開ページの説明を確認してください: ${path}`)
  return descriptions[0]
}

export function makeSitemap(nodes, origin, articles, manualUpdates = []) {
  const articleDates = new Map(articles.map(article => [article.path, article.lastmod]))
  // 本文の変更を確認して記録した日付だけを使用する。ビルド日時は更新日にしない。
  const manualDates = new Map()
  for (const { path, date, reason } of manualUpdates) {
    if (typeof path !== 'string' || !path.startsWith('/') || !path.endsWith('/') ||
        !validDate(date) || typeof reason !== 'string' || !reason.trim()) {
      throw new Error(`公開ページの変更記録を確認してください: ${path}`)
    }
    if (!manualDates.has(path) || manualDates.get(path) < date) manualDates.set(path, date)
  }
  const entries = origin ? [...nodes].sort((a, b) => a.path.localeCompare(b.path)).map(({ path }) => {
    const articleDate = articleDates.get(path)
    const manualDate = manualDates.get(path)
    if (articleDate && manualDate && manualDate > articleDate) {
      throw new Error(`記事の更新日と変更記録を照合してください: ${path}`)
    }
    const lastmod = articleDate ?? manualDate
    return `  <url><loc>${escapeXml(new URL(path, origin).href)}</loc>${lastmod ? `<lastmod>${lastmod}</lastmod>` : ''}</url>`
  }) : []
  return ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ...entries, '</urlset>', ''].join('\n')
}

export function makeRss(articles, origin) {
  const title = escapeXml(`${site.brand} 読みもの`)
  const link = escapeXml(new URL('/articles/', origin).href)
  // RSSのpubDateは時刻まで要求されるため、日付だけの正本から架空の時刻を生成しない。
  const items = [...articles].sort((a, b) => (b.lastmod ?? '').localeCompare(a.lastmod ?? '') || a.path.localeCompare(b.path))
    .map(article => [
      '    <item>',
      `      <title>${escapeXml(article.title)}</title>`,
      `      <link>${escapeXml(article.url)}</link>`,
      `      <guid isPermaLink="true">${escapeXml(article.url)}</guid>`,
      `      <description>${escapeXml(article.description)}</description>`,
      '    </item>',
    ].join('\n'))
  return ['<?xml version="1.0" encoding="UTF-8"?>', '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">', '  <channel>',
    `    <title>${title}</title>`, `    <link>${link}</link>`, `    <description>${title}</description>`, '    <language>ja</language>',
    `    <atom:link href="${escapeXml(new URL('/rss.xml', origin).href)}" rel="self" type="application/rss+xml"/>`,
    ...items, '  </channel>', '</rss>', ''].join('\n')
}
