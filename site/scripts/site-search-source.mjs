// 公開するHTMLだけを元に、サイト内検索の索引とAIの選択肢を毎回つくる。ページの一覧は手で持たない。
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { brotliCompressSync } from 'node:zlib'
import { DomUtils, parseDocument } from 'htmlparser2'
import { callsPerDay, inputTokens } from '../src/lib/site-search-request.mjs'

const blocks = new Set('p li ul ol div section article dt dd dl td th tr table figure figcaption summary details aside blockquote br h1 h2 h3 h4 label'.split(' '))
// 操作の部品と、どのページにも同じ内容で出る案内は本文として扱わない。
const droppedTags = new Set(['script', 'style', 'template', 'svg', 'nav', 'button'])
const droppedClasses = new Set(['source-mark', 'visually-hidden', 'page-outline', 'side-news', 'video-link-card', 'bottom-actions'])
const sharedHeadings = /^(ご相談|自分の場合を相談してみる|次に読む|サービス・活動の関連情報|よくある質問|目次)$/
// ページ名そのものは、共通の見出しと同じ言葉でも外さない。
const isShared = section => Boolean(section.card) || (section.level > 1 && sharedHeadings.test(section.heading))
const maxChoices = 255
const maxRepeated = 8

const classes = node => (node.attribs?.class ?? '').split(' ')
const isDropped = node => droppedTags.has(node.name) || 'hidden' in (node.attribs ?? {})
  || node.attribs?.['aria-hidden'] === 'true' || classes(node).some(name => droppedClasses.has(name))
const clean = text => text.replace(/\u200b/g, '').replace(/\s+/g, ' ').trim()
const findOne = (test, nodes) => DomUtils.findOne(test, nodes)
const hashOf = text => createHash('sha256').update(text).digest('hex').slice(0, 16)

function rawText(node) {
  if (node.type === 'text') return node.data
  if (isDropped(node)) return ''
  const gap = blocks.has(node.name) ? ' ' : ''
  return gap + (node.children ?? []).map(rawText).join('') + gap
}
const textOf = node => clean(rawText(node))

// 確認済みの概要がないページは、説明文の1文目を使う。長いときは読点で切る。
export function firstSentence(text, max = 60) {
  const sentence = text.match(/^.*?[。？！]/)?.[0] ?? text
  if (sentence.length <= max) return sentence
  const cut = sentence.slice(0, max)
  const comma = cut.lastIndexOf('、')
  return `${comma > 15 ? cut.slice(0, comma) : cut}…`
}

function readSections(main, title, path) {
  const sections = [{ id: '', level: 1, heading: title, text: '' }]
  const used = new Set()
  let current = sections[0]

  const nearestId = node => {
    for (let parent = node; parent && parent !== main; parent = parent.parent) if (parent.attribs?.id) return parent.attribs.id
    return ''
  }
  const linkOf = node => {
    for (let parent = node; parent && parent !== main; parent = parent.parent) if (parent.name === 'a') return parent.attribs.href ?? ''
    return findOne(child => child.name === 'a', node.children ?? [])?.attribs.href ?? ''
  }
  const walk = node => {
    if (node.type === 'text') { current.text += node.data; return }
    if (isDropped(node) || node.name === 'h1') return
    const faq = node.name === 'summary' && node.parent?.attribs?.['data-faq-id']
    if (faq || /^h[234]$/.test(node.name ?? '')) {
      const heading = textOf(node)
      const id = faq ? node.parent.attribs.id : nearestId(node)
      const href = linkOf(node)
      // ほかのページへ案内するカードは、行き先のページ側で探せる。
      const card = !node.attribs?.id && !node.parent?.attribs?.id && href.startsWith('/') && href.split('#')[0] !== path
      if ((!id || used.has(id)) && !card && !sharedHeadings.test(heading)) {
        // 直接開けない小見出しは、手前の見出しの一部として探せるようにする。
        if (isShared(current)) current = sections.findLast(item => !isShared(item))
        ;(current.sub ??= []).push(heading)
        current.text += ` ${heading} `
        return
      }
      used.add(id)
      current = { id, level: faq ? 5 : Number(node.name[1]), heading, text: '', ...(faq && { faq }), ...(card && { card }) }
      sections.push(current)
      return
    }
    const gap = blocks.has(node.name) ? ' ' : ''
    current.text += gap
    node.children?.forEach(walk)
    current.text += gap
  }
  main.children.forEach(walk)

  for (const section of sections) section.text = clean(section.text)
  sections.forEach((section, index) => {
    if (isShared(section)) section.skip = true
    if (section.level === 1 || section.text) return
    // 見出しだけの区切りは、すぐ下の小見出しの本文を概要に使う。
    const next = sections[index + 1]
    if (next?.text && next.level > section.level) section.fill = next.text
    else section.skip = true
  })
  return sections
}

function readPage(html, path) {
  const document = parseDocument(html)
  const main = findOne(node => node.name === 'main', document.children)
  const h1 = main && findOne(node => node.name === 'h1', main.children)
  if (!h1) throw new Error(`検索に載せるページの見出しを読めません: ${path}`)
  const meta = name => findOne(node => node.name === 'meta' && node.attribs.name === name, document.children)?.attribs.content ?? ''
  const phrases = DomUtils.findAll(node => classes(node).includes('motion-phrase'), h1.children).map(textOf)
  const subtitleNode = findOne(node => classes(node).includes('reading-subtitle'), h1.children)
  const subtitle = subtitleNode ? textOf(subtitleNode) : ''
  const title = textOf(h1)
  // トップページの見出しは会社の紹介文なので、ページを選ぶ名前には使わない。
  let name = title
  if (path === '/') name = 'トップページ'
  else if (phrases.length > 1) name = phrases[0]
  else if (subtitle && title.endsWith(subtitle)) name = `${title.slice(0, -subtitle.length).trim()} ${subtitle}`
  const sections = readSections(main, title, path)
  const description = clean(meta('description'))
  return {
    path, title, name, description, sections,
    // 本文は含めない。公開用だけに出る公開日や計測の文で値が変わり、確認済みの概要が使われなくなる。
    hash: hashOf(JSON.stringify([title, description, sections.map(section => section.heading)])),
  }
}

// 部品の変更で、全ページ共通の案内が検索に混ざり始めたら気づけるようにする。
function rejectSharedText(pages) {
  const seen = new Map()
  for (const page of pages) {
    const texts = new Set(page.sections.filter(section => !section.skip && !section.faq).flatMap(section => section.text.split(/(?<=。)/)).map(clean))
    for (const text of texts) if (text.length >= 20) seen.set(text, (seen.get(text) ?? 0) + 1)
  }
  const shared = [...seen].filter(([, count]) => count >= maxRepeated)
  if (shared.length) throw new Error(`同じ文が${maxRepeated}ページ以上の検索に入っています: ${shared.map(([text]) => text.slice(0, 40)).join(' / ')}`)
}

// 同じ行き先の言葉をまとめた設定を、言葉から行き先を引ける形にする。
function readPins(groups) {
  const entries = groups.flatMap(({ words, ...pin }) => words.map(word => [word, pin]))
  const pins = Object.fromEntries(entries)
  if (Object.keys(pins).length !== entries.length) throw new Error('定番の言葉が2回設定されています。')
  return pins
}

/**
 * paths: 公開ページのpath、summaries: 確認済みの概要 { path: { hash, text } }、alias: 言い換え語 { path: 言葉 }、
 * pins: 定番の言葉の行き先 [{ words, path, id? }]。
 */
export function buildSource(dir, { paths = [], summaries = {}, alias = {}, pins: groups = [] }) {
  if (!paths.length) throw new Error('検索に載せるページが1件もありません。')
  const pins = readPins(groups)
  const pages = paths.map(path => `${path.slice(1)}index.html`).sort()
    .map(file => readPage(readFileSync(join(dir, file), 'utf8'), `/${file.replace(/index\.html$/, '')}`))
  const live = new Map(pages.map(page => [page.path, page]))
  // 定番の言葉の行き先がなくなったら公開を止める。黙って外すと、料金などの入口が消える。
  const broken = Object.entries(pins).filter(([, { path, id }]) => !live.has(path) || (id && !live.get(path).sections.some(section => section.id === id)))
  if (broken.length) throw new Error(`定番の言葉の行き先がありません: ${broken.map(([word, { path, id }]) => `${word}→${path}${id ? `#${id}` : ''}`).join('、')}`)
  rejectSharedText(pages)

  const notes = []
  for (const page of pages) {
    const saved = summaries[page.path]
    const confirmed = saved?.hash === page.hash
    page.summary = confirmed ? saved.text : firstSentence(page.description || page.sections[0].text || page.title)
    page.alias = alias[page.path] ?? ''
    if (!confirmed) notes.push(`${saved ? '概要を確認し直す' : '概要を確認していない'}: ${page.path}（指紋 ${page.hash}）`)
  }
  for (const path of new Set([...Object.keys(summaries), ...Object.keys(alias)])) if (!live.has(path)) notes.push(`なくなったページの設定が残っている: ${path}`)
  return { pages, pins, notes }
}

/** 定番の言葉「料金」などで見せる1文。金額は料金の元データから毎回つくる。 */
export function priceText(services) {
  const priceOf = (slug, unit) => {
    const price = services.find(service => service.slug === slug)?.prices?.[0]
    if (!price?.amount || price.unit !== unit) throw new Error(`検索に出す料金を作れません: ${slug}`)
    return `${price.amount.toLocaleString('ja-JP')}円〜`
  }
  return `開発あり 月${priceOf('workflows', 'month')}、開発なし 月${priceOf('ai-adoption', 'month')}、研修2時間 ${priceOf('training', 'two-hours')}`
}

/** 画面が読む索引。 */
export function toIndex(source, { weakPaths = [], services = [] } = {}) {
  return {
    weakPaths,
    pins: Object.fromEntries(Object.entries(source.pins).map(([word, { prices, ...pin }]) => [word, prices ? { ...pin, text: priceText(services) } : pin])),
    pages: source.pages.map(({ path, title, name, description, alias, sections }) => ({
      path, title, name, description, alias,
      sections: sections.filter(section => !section.skip).map(({ id, level, heading, text, sub, fill, faq }) => ({ id, level, heading, text: text || fill || '', sub, faq })),
    })),
  }
}

/** AIに渡す選択肢。同じ名前のページは、道順を足して区別する。 */
export function toChoices(source) {
  if (source.pages.length > maxChoices) throw new Error(`AIの選択肢は${maxChoices}個までです。`)
  const count = new Map()
  for (const { name } of source.pages) count.set(name, (count.get(name) ?? 0) + 1)
  return { pages: source.pages.map(({ path, name, summary }) => ({ path, name: count.get(name) > 1 ? `${name} ${path}` : name, summary })) }
}

/** 公開フォルダーへ書き出し、確認が必要な点を返す。 */
export async function writeSearchFiles(dir, options) {
  const source = buildSource(fileURLToPath(dir), options)
  const index = JSON.stringify(toIndex(source, options))
  const choices = toChoices(source)
  const notes = [...source.notes]
  const size = brotliCompressSync(index).length
  if (size > 100_000) notes.push(`検索の索引が圧縮後${Math.round(size / 1000)}KBあります。`)
  if (inputTokens(choices.pages) > 10_000) notes.push(`AIへ渡す選択肢が長くなり、1日に使える回数が${callsPerDay(choices.pages)}回に減っています。`)
  await Promise.all([
    writeFile(new URL('search-index.json', dir), `${index}\n`),
    writeFile(new URL('search-choices.json', dir), `${JSON.stringify(choices)}\n`),
  ])
  return notes
}
