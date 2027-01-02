import { readFile } from 'node:fs/promises'
import { parseDocument, DomUtils } from 'htmlparser2'
import site from '../src/data/site.json' with { type: 'json' }
import outlinePolicy from '../src/data/outline-policy.json' with { type: 'json' }
import { resolveSiteOrigin } from './site-origin.mjs'

const origin = resolveSiteOrigin() ?? 'https://senpai-lab.com'
const stageOf = path => {
  if (path === '/') return '入口'
  if (path === '/contact/') return '無料相談'
  if (path.startsWith('/articles/')) return '知る・学ぶ'
  if (path.startsWith('/services/')) return '支援を検討する'
  if (path.startsWith('/works/') || path.startsWith('/about/')) return '活動・信頼を確認する'
  return '疑問・条件を確認する'
}
const find = (element, tag) => DomUtils.findAll(node => node.name === tag, element.children)
const clean = value => value.replace(/\s+/g, ' ').trim()
const hasClass = (node, name) => node.attribs?.class?.split(/\s+/).includes(name)
const labelOf = element => clean(DomUtils.textContent(element).replace(/[→↗↓]/g, ''))
const normalize = pathname => pathname === '/' ? '/' : pathname.replace(/\/$/, '') + '/'
const relationOf = (path, target, link, location) => {
  if (target === '/contact/') return '無料相談'
  if (link.attribs['data-journey'] === 'related-reading') return '次に読む'
  if (location === '共通ナビ') return '共通ナビ'
  if (target.startsWith('/articles/')) return path.startsWith('/articles/') ? '理解を深める' : '具体的な情報を読む'
  if (target.startsWith('/services/')) return '支援内容・料金を検討する'
  if (target.startsWith('/works/') || target.startsWith('/about/')) return '活動・信頼を確認する'
  return '関連情報を確認する'
}

// 公開されたHTMLから実際に存在するリンクを抽出するため、
// ページ追加・記事追記・導線変更のたびに情報のつながりが更新される。
export async function buildContentJourney(dir, pages, fingerprint, builtAt) {
  const paths = pages.map(({ pathname }) => normalize('/' + pathname.split('/').filter(Boolean).join('/')))
    .filter(path => path !== '/404/').sort()
  const pathSet = new Set(paths)
  const nodes = []
  const edges = []
  const articlesWithCore = new Set()
  for (const path of paths) {
    const html = await readFile(new URL(path.slice(1) + 'index.html', dir), 'utf8')
    const document = parseDocument(html)
    const main = find(document, 'main')[0]
    const heading = find(main ?? document, 'h1')[0]
    const core = DomUtils.findAll(node => hasClass(node, 'reading-core'), main?.children ?? [])
    if (core.length === 1 && core[0].children.some(node => hasClass(node, 'phrase-text') && clean(DomUtils.textContent(node)).length >= 12)) {
      articlesWithCore.add(path)
    }
    nodes.push({ path, title: heading ? labelOf(heading) : path, stage: stageOf(path) })
    // 右の列の新着は全ページへ自動で出すため、本文の導線には数えず共通ナビに入れる。
    const inSideNews = link => {
      for (let node = link; node; node = node.parent) if (node.attribs && 'data-side-news' in node.attribs) return true
      return false
    }
    const mainLinks = main ? find(main, 'a').filter(link => !inSideNews(link)) : []
    const commonLinks = find(document, 'a').filter(link => !mainLinks.includes(link))
    const outgoing = new Map()
    for (const [location, links] of [['本文', mainLinks], ['共通ナビ', commonLinks]]) {
      for (const link of links) {
        const href = link.attribs.href
        if (!href || href.startsWith('#')) continue
        const target = new URL(href, origin + path)
        const form = href === site.contact.formUrl
        if (target.origin !== origin && !form) continue
        const to = form ? 'google-form' : normalize(target.pathname)
        if (to === path || (!form && !pathSet.has(to))) continue
        const destination = form ? href : target.pathname + target.search + target.hash
        const relation = form ? 'Googleフォームへ進む' : relationOf(path, to, link, location)
        const key = to + (location === '本文' ? target.hash : '')
        // 同じリンク先が本文と関連記事にある場合、具体的な導線の意味を残す。
        if (outgoing.has(key) && link.attribs['data-journey'] !== 'related-reading') continue
        outgoing.set(key, { from: path, to, href: destination, label: labelOf(link), relation, location })
      }
    }
    // FAQ一覧は質問を表示する。その他のページは読者に必要な形式で情報を届ける。
    if (path === '/faq/' && !DomUtils.findAll(node => Object.hasOwn(node.attribs ?? {}, 'data-faq-id'), main?.children ?? []).length) {
      throw new Error(`よくある質問の一覧に質問がありません: ${path}`)
    }
    const outlines = DomUtils.findAll(node => Object.hasOwn(node.attribs ?? {}, 'data-page-outline'), main?.children ?? [])
    const expectedOutlines = outlinePolicy.exemptPaths.includes(path) ? 0 : 1
    if (outlines.length !== expectedOutlines) {
      throw new Error(`共通目次の設置数が想定と異なります (${outlines.length}/${expectedOutlines}): ${path}`)
    }
    for (const outline of outlines) {
      const layout = outline.parent
      const intro = layout?.children.find(node => Object.hasOwn(node.attribs ?? {}, 'data-outline-intro'))
      const body = layout?.children.find(node => hasClass(node, 'content-column'))
      if (!Object.hasOwn(layout?.attribs ?? {}, 'data-outline-layout') || !intro || !body || !find(intro, 'h1').length) {
        throw new Error(`目次はページ冒頭を含む共通レイアウトに配置してください: ${path}`)
      }
      const navigation = find(outline, 'nav')[0]
      const anchors = navigation ? find(navigation, 'a').map(link => link.attribs.href) : []
      if (navigation?.parent?.name !== 'details' || navigation.parent.parent !== outline) {
        throw new Error(`目次のリンクを開閉する要素がありません: ${path}`)
      }
      if (!anchors.length || new Set(anchors).size !== anchors.length) {
        throw new Error(`目次の項目が空または重複しています: ${path}`)
      }
      for (const anchor of anchors) {
        const matches = DomUtils.findAll(node => node.attribs?.id === anchor?.slice(1), body.children)
        if (!anchor?.startsWith('#') || matches.length !== 1) {
          throw new Error(`目次の移動先が本文内の一意なIDを参照していません: ${path} ${anchor}`)
        }
      }
      const faqSections = find(body, 'section').filter(section => hasClass(section, 'faq-section'))
      if (faqSections.some(section => !anchors.includes(`#${section.attribs['aria-labelledby']}`))) {
        throw new Error(`目次からよくある質問へ移動できません: ${path}`)
      }
      const consultation = find(outline, 'a').filter(link => link.attribs['data-interest-link'] === 'outline_contact')
      if (path === '/contact/') {
        if (consultation.length) throw new Error(`無料相談ページの目次に自身への案内があります: ${path}`)
      } else if (consultation.length !== 1 || consultation[0].attribs.href !== '/contact/' ||
          !consultation[0].parent || consultation[0].parent.parent !== outline ||
          outline.children.indexOf(consultation[0].parent) <= outline.children.indexOf(navigation.parent)) {
        throw new Error(`目次のナビゲーションより後に無料相談の案内を配置してください: ${path}`)
      }
    }
    if (path !== '/contact/' && ![...mainLinks, ...commonLinks].some(link => link.attribs.href === '/contact/' && labelOf(link).includes(site.contact.label))) {
      throw new Error(`無料相談への導線がないページ: ${path}`)
    }
    if (/^\/articles\/[^/]+\/$/.test(path)) {
      const values = [...outgoing.values()]
      if (!mainLinks.some(link => link.attribs.href === '/contact/' && labelOf(link).includes(site.contact.label)))
        throw new Error(`読みもの本文に無料相談への導線がありません: ${path}`)
      if (!values.some(edge => edge.relation === '次に読む'))
        throw new Error(`読みものに関連する次の記事がありません: ${path}`)
    }
    edges.push(...outgoing.values())
  }
  if (!edges.some(edge => edge.from === '/contact/' && edge.to === 'google-form')) {
    throw new Error('無料相談からGoogleフォームへ進む導線がありません。')
  }
  nodes.push({ path: 'google-form', title: '初回無料相談のGoogleフォーム', stage: '無料相談' })
  // 検索意図データは運用で更新される。公開ページとの対応をビルドで検証する。
  const searchIntents = JSON.parse(await readFile(new URL('../src/data/search-intents.json', import.meta.url), 'utf8'))
  if (searchIntents.version !== 1 || !Array.isArray(searchIntents.clusters) || searchIntents.clusters.length === 0) {
    throw new Error('検索意図データの形式を確認してください。')
  }
  for (const cluster of searchIntents.clusters) {
    const paths = [cluster.primaryPath, ...cluster.relatedPaths]
    for (const path of paths) {
      if (!pathSet.has(path)) throw new Error(`検索意図の対象ページが見つかりません: ${path}`)
    }
    if (!cluster.focus) continue
    const services = paths.filter(path => /^\/services\/[^/]+\/$/.test(path))
    if (!services.length) throw new Error(`重点検索意図に支援先を設定してください: ${cluster.id}`)
    const hasMainLink = (from, targets) => edges.some(edge => edge.from === from && targets.includes(edge.to) && edge.location === '本文')
    for (const path of paths.filter(path => /^\/(articles|works)\/[^/]+\/$/.test(path))) {
      if (path.startsWith('/articles/') && !articlesWithCore.has(path)) throw new Error(`重点記事に本質メッセージがありません: ${path}`)
      if (!hasMainLink(path, services)) throw new Error(`重点ページの本文から関連サービスへ進めません: ${path}`)
    }
    for (const path of services) {
      if (!hasMainLink(path, ['/contact/'])) throw new Error(`重点サービスの本文から無料相談へ進めません: ${path}`)
    }
  }
  return { version: 1, sourceFingerprint: fingerprint, builtAt, nodes, edges, searchIntents }
}
