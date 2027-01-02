import assert from 'node:assert/strict'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'
import { pathToFileURL } from 'node:url'
import { buildSource, firstSentence, priceText, toChoices, toIndex, writeSearchFiles } from './site-search-source.mjs'
import terms from '../src/data/site-search-terms.json' with { type: 'json' }
import site from '../src/data/site.json' with { type: 'json' }
import { createSiteSearch, excerpt, markTerms, pageKind } from '../src/lib/site-search.ts'

const html = (title, description, body, head = '') => `<!doctype html><html><head><title>${title}</title><meta name="description" content="${description}">${head}</head><body><header><nav>メニュー</nav></header><main><h1>${title}</h1>${body}</main></body></html>`
const pages = {
  'index.html': html('トップ', '先輩と進めるAI活用のラボです。', '<p>はじめての方へ。</p>'),
  'services/index.html': html('サービス・料金', '支援の一覧です。', '<h2 id="plans">支援の料金</h2><p>内容ごとの料金です。</p>'),
  'articles/fax/index.html': html('FAXの注文をAIで読み取る', 'FAXの注文書を読み取る例です。続きの説明。', '<h2 id="read">注文書を読み取る</h2><p>受注の手入力を減らします。</p>'),
  'articles/report/index.html': html('日報をまとめる', '日報から要点を取り出す例です。', '<h2 id="sum">要点を集める</h2><p>毎日の記録をまとめます。</p>'),
  'faq/index.html': html('よくある質問', '質問と回答です。', '<h2 id="q">相談は何を準備すればよいですか</h2><p>困っている仕事をお聞かせください。</p>'),
}
function makeSite(t, changes = {}) {
  const dir = mkdtempSync(join(tmpdir(), 'site-search-'))
  t.after(() => rmSync(dir, { recursive: true, force: true }))
  for (const [file, text] of Object.entries({ ...pages, ...changes })) {
    if (text === null) continue
    mkdirSync(join(dir, file, '..'), { recursive: true })
    writeFileSync(join(dir, file), text)
  }
  return dir
}
const pathsOf = files => Object.keys(files).filter(file => files[file] !== null).map(file => `/${file.replace('index.html', '')}`)
const pins = [{ words: ['料金', '費用'], path: '/services/', id: 'plans', label: '支援の料金', prices: true }]
const sourceOf = (t, changes = {}, options = {}) => buildSource(makeSite(t, changes), { pins, paths: pathsOf({ ...pages, ...changes }), ...options })
const engineOf = (source, extra = {}) => createSiteSearch(toIndex(source, { services: site.services, ...extra }))

test('ページを足すと、検索にもAIの選択肢にも載る', t => {
  const source = sourceOf(t, { 'articles/stock/index.html': html('棚卸しをAIで数える', '写真から在庫を数える例です。', '<h2 id="count">写真で数える</h2><p>倉庫の作業を減らします。</p>') })
  assert.equal(engineOf(source).search('棚卸し').results[0].path, '/articles/stock/')
  assert.ok(toChoices(source).pages.some(page => page.path === '/articles/stock/' && page.summary === '写真から在庫を数える例です。'))
})

test('見出しが変わると、確認済みの概要を使わずに知らせる。本文だけなら使い続ける', t => {
  const faqOf = source => source.pages.find(page => page.path === '/faq/')
  const summaries = { '/faq/': { text: '確認した概要', hash: faqOf(sourceOf(t)).hash } }
  const change = added => sourceOf(t, { 'faq/index.html': pages['faq/index.html'].replace('</h1>', `</h1>${added}`) }, { summaries })
  const text = change('<p>量子暗号も説明します。</p>')
  assert.equal(faqOf(text).summary, '確認した概要')
  assert.equal(engineOf(text).search('量子暗号').results[0].path, '/faq/')
  const heading = change('<h2 id="quantum">量子暗号</h2><p>説明します。</p>')
  assert.equal(faqOf(heading).summary, '質問と回答です。')
  assert.ok(heading.notes.some(note => note.startsWith('概要を確認し直す: /faq/')))
})

test('ページを消すと検索から消え、残った設定を知らせる', t => {
  const source = sourceOf(t, { 'articles/report/index.html': null }, { alias: { '/articles/report/': '日誌' } })
  assert.ok(!engineOf(source).search('日報').results.some(result => result.path === '/articles/report/'))
  assert.ok(!toChoices(source).pages.some(page => page.path === '/articles/report/'))
  assert.ok(source.notes.some(note => note.includes('なくなったページ') && note.includes('/articles/report/')))
})

test('定番の行き先・公開ページ・本文が欠けたら公開を止める', t => {
  assert.throws(() => sourceOf(t, { 'services/index.html': pages['services/index.html'].replace('id="plans"', 'id="moved"') }), /定番の言葉の行き先がありません: 料金/)
  assert.throws(() => sourceOf(t, {}, { pins: [...pins, { words: ['費用'], path: '/faq/' }] }), /2回設定/)
  assert.throws(() => sourceOf(t, {}, { paths: ['/gone/'] }), /gone/)
  assert.throws(() => sourceOf(t, { 'faq/index.html': '<main><p>見出しなし</p></main>' }), /見出しを読めません: \/faq\//)
  assert.throws(() => sourceOf(t, {}, { paths: [] }), /1件もありません/)
  assert.throws(() => toChoices({ pages: Array.from({ length: 256 }, (_, i) => ({ path: `/${i}/`, name: String(i), summary: '' })) }), /255個まで/)
})

test('同じ名前のページは、AIの選択肢で道順を足して区別する', t => {
  const names = toChoices(sourceOf(t, { 'faq-2/index.html': html('よくある質問', '別の質問です。', '<p>本文</p>') })).pages.map(page => page.name)
  assert.ok(names.includes('よくある質問 /faq/') && names.includes('よくある質問 /faq-2/'))
})

test('2つのファイルを書き出す', async t => {
  const dir = makeSite(t)
  await writeSearchFiles(pathToFileURL(`${dir}/`), { pins, paths: pathsOf(pages), services: site.services })
  const index = JSON.parse(readFileSync(join(dir, 'search-index.json'), 'utf8'))
  const choices = JSON.parse(readFileSync(join(dir, 'search-choices.json'), 'utf8'))
  for (const { pages: written } of [index, choices]) assert.deepEqual(written.map(page => page.path).sort(), pathsOf(pages).sort())
})

test('「料金」では、元データと同じ金額が最初に出る', t => {
  const engine = engineOf(sourceOf(t))
  const [first] = engine.search('料金').results
  assert.deepEqual([first.path, first.id, first.pinned], ['/services/', 'plans', true])
  for (const { prices } of site.services) assert.ok(first.summary.includes(prices[0].amount.toLocaleString('ja-JP')))
  assert.ok(engine.isPinned(' 料金 ') && !engine.isPinned('constructor'))
  assert.throws(() => priceText([]), /料金を作れません/)
})

test('見出しだけ決めた定番の言葉は、見出しとその本文を出す', t => {
  const engine = engineOf(sourceOf(t, {
    'works/index.html': html('会社の実績', '導入した会社の例です。', '<h2 id="cases">導入した会社の一覧</h2><p>実績</p><h2 id="times">支援の回数と進め方</h2><p>全3回。</p>'),
  }, { pins: [...pins, { words: ['読み取り'], path: '/articles/fax/', id: 'read' }, { words: ['実績'], path: '/works/', id: 'cases' }, { words: ['回数'], path: '/works/', id: 'times' }, { words: ['質問'], path: '/faq/' }] }))
  const first = query => { const [{ id, heading, summary, whole }] = engine.search(query).results; return [id, heading, summary, whole] }
  assert.deepEqual(first('読み取り'), ['read', '注文書を読み取る', '受注の手入力を減らします。', undefined])
  assert.deepEqual(first('実績'), ['cases', '導入した会社の一覧', '導入した会社の例です。', undefined])
  assert.deepEqual(first('回数'), ['times', '支援の回数と進め方', '全3回。', undefined])
  assert.deepEqual(first('質問'), ['', '', '質問と回答です。', undefined])
  assert.equal(engine.search('料金').results[0].whole, true)
})

test('全角・半角・カタカナの違いをそろえ、見出しへ案内する', t => {
  const engine = engineOf(sourceOf(t))
  for (const query of ['FAX', 'ｆａｘ', 'fax 注文']) assert.equal(engine.search(query).results[0].path, '/articles/fax/')
  assert.equal(engine.search('要点を集める').results[0].id, 'sum')
  assert.deepEqual(engine.search('xyzxyz').results, [])
})

test('関係の薄いページは、全部の語に合うときだけ出す', t => {
  const source = sourceOf(t, { 'policy/index.html': html('方針', '方針です。', '<p>注文と要求に関する方針。</p>') })
  const engine = engineOf(source, { weakPaths: ['/policy/'] })
  assert.ok(!engine.search('FAX 注文').results.some(result => result.path === '/policy/'))
  assert.ok(engine.search('注文 要求').results.some(result => result.path === '/policy/'))
})

test('AIの答えで並べ直し、言葉で見つからないページも足す', t => {
  const engine = engineOf(sourceOf(t))
  const { results } = engine.search('注文')
  const answer = { fits: .9, pages: [{ path: '/articles/report/', probability: .9 }, { path: '/none/', probability: .9 }] }
  const ranked = engine.rerank(results, answer)
  assert.deepEqual([ranked[0].path, ranked[0].id], ['/articles/report/', ''])
  assert.ok(!ranked.some(result => result.path === '/none/'))
  assert.deepEqual(engine.rerank(results, { ...answer, fits: 0 }), results)
})

test('抜き出しは言葉の近くから始め、一致した所を分ける', () => {
  const text = `${'前置きの文です。'.repeat(12)}ここに議事録の話があります。${'続きの文です。'.repeat(12)}`
  assert.match(excerpt(text, ['議事録']), /^…ここに議事録/)
  assert.equal(excerpt('短い文', ['文']), '短い文')
  assert.match(excerpt(`${'あ'.repeat(85)}月額88,000円から${'い'.repeat(20)}`, []), /月額88,000円…$/)
  assert.match(excerpt(`${'あ'.repeat(48)}598,000円です。${'い'.repeat(90)}`, ['000円']), /^…598,000円/)
  assert.deepEqual(markTerms('FAXの注文', 'fax').filter(part => part.hit).map(part => part.text), ['FAX'])
  assert.deepEqual(markTerms('毎日の日報とFAX', '日報をまとめたい', ['日報']).filter(part => part.hit).map(part => part.text), ['日報'])
  assert.deepEqual(markTerms('…日報なら', '', ['日報']).map(part => part.hit), [false, true, false])
  assert.deepEqual(markTerms('a.b', 'a.').map(part => part.hit), [true, false])
  assert.equal(firstSentence('最初の文。次の文。'), '最初の文。')
})

test('すべての公開ページの種類が決まり、定番の言葉の行き先もある', () => {
  assert.deepEqual(['/', '/services/training/', '/articles/x/', '/news/', '/faq/', '/about/', '/contact/', '/ai-cost/', '/privacy/', '/ai-policy/'].map(pageKind),
    ['', 'サービス', '読みもの', '活動・発信', 'よくある質問', '事業紹介', '相談', '試算', '方針・規約', '方針・規約'])
  for (const path of Object.keys(terms.alias).filter(path => path !== '/')) assert.ok(pageKind(path), path)
})

test('画面に出す例の言葉は、行き先を決めた言葉だけにする', () => {
  const words = terms.pins.flatMap(pin => pin.words)
  for (const word of terms.examples) assert.ok(words.includes(word), word)
})
