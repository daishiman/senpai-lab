import assert from 'node:assert/strict'
import { execFile } from 'node:child_process'
import { cp, mkdtemp, readFile, readdir, rm, symlink, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { DomUtils, parseDocument } from 'htmlparser2'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'
import { createFaqIndex } from '../src/lib/faq-ranking.ts'

test('新規記事のFAQは任意とし、個別登録のFAQと本人が指定した公開範囲を守る', async t => {
  const root = fileURLToPath(new URL('../', import.meta.url))
  const fixture = await mkdtemp(join(tmpdir(), 'senpai-faq-policy-'))
  t.after(() => rm(fixture, { recursive: true, force: true }))
  for (const name of ['src', 'public', 'scripts', 'astro.config.mjs', 'package.json', 'package-lock.json', 'tsconfig.json']) {
    await cp(join(root, name), join(fixture, name), { recursive: true })
  }
  await symlink(join(root, 'node_modules'), join(fixture, 'node_modules'), 'junction')
  const dataPath = join(fixture, 'src/data/weekly-readings.json')
  const readings = JSON.parse(await readFile(dataPath, 'utf8'))
  const published = readings.find(reading => reading.slug === 'weekly-workflows-2026-12-21')
  assert.ok(published, '既存の公開済み記事を保持する')
  const newSlug = 'weekly-faq-policy-fixture'
  // 同じ出典を複数の節に使う。動画だけは別の開始位置も付けて残す。
  const video = published.sources.find(source => source.url.includes('youtube.com/'))
  const note = published.sources.find(source => source.url.startsWith('https://note.com/'))
  const later = { ...video, id: 'test-later', url: video.url.replace(/&t=\d+s$/, '&t=260s') }
  const untimed = { ...video, id: 'test-start', url: video.url.split('&t=')[0] }
  const start = { ...video, id: 'test-zero', url: untimed.url + '&t=0s' }
  const sharedNote = { ...note, id: 'test-share', url: note.url + '?from=share#section' }
  const sections = published.sections.map((section, i) => ({
    ...section, paragraphs: [...section.paragraphs, `note「[[source:${sharedNote.id}]]」を参照。`],
    sourceIds: [note.id, video.id, untimed.id, start.id, ...(i ? [later.id] : [])],
  }))
  readings.push({ ...published, sections, sources: [...published.sources, later, untimed, start, sharedNote], slug: newSlug, target: null, title: '検証専用の新規記事' })
  await writeFile(dataPath, JSON.stringify(readings))
  // テスト用の新分野を一時ビルドだけに加え、一覧への二重登録を不要にする。
  const faqPath = join(fixture, 'src/data/faq.ts')
  const faqOnly = [
    { ...note, id: 'faq-only-note', url: 'https://note.com/author/n/n123456789abc' },
    { ...video, id: 'faq-only-untimed', url: 'https://www.youtube.com/watch?v=abc123def45' },
    { ...video, id: 'faq-only-zero', url: 'https://www.youtube.com/watch?v=abc123def46&t=0s' },
  ]
  const sameVideo = [untimed, start]
  const newPage = '/fixture-support/'
  await writeFile(faqPath, await readFile(faqPath, 'utf8') + `
    faqGroups['/articles/${published.slug}/'].questions[0].sources.push(...${JSON.stringify([...faqOnly, ...sameVideo])})
    faqGroups['${newPage}'] = {
      id: 'fixture-group', title: '新しい分野の質問',
      questions: [{ id: 'fixture-request', question: '追加機能の利用方法は？', answer: '設定から選びます。', references: [] }],
    }
  `)
  const template = await readFile(join(fixture, 'src/pages/news.astro'), 'utf8')
  await writeFile(join(fixture, 'src/pages/fixture-support.astro'), template
    .replace("const title = 'お知らせ'", "const title = '追加ページの検証'")
    .replace(/^const description = .*$/m, "const description = '追加した固定ページの利用方法を確認できます。'"))
  const eventsPath = join(fixture, 'src/data/akashi-events.json')
  const eventSnapshot = JSON.parse(await readFile(eventsPath, 'utf8'))
  const event = {
    id: 123456788, title: '検証用の次回AI勉強会', url: 'https://peatix.com/event/123456788',
    venue: '検証会場', address: '明石市', fee: '1,000円', intro: ['会話で試す'], topics: ['結果を確認する'],
  }
  const future = new Date(Date.now() + 7 * 86400000).toISOString()
  const futureEnd = new Date(Date.now() + 7 * 86400000 + 3600000).toISOString()
  eventSnapshot.events = [
    { ...event, id: 123456789, url: 'https://peatix.com/event/123456789', title: '検証用の開催済み勉強会', startAt: '2020-01-01T00:00:00Z', endAt: '2020-01-01T01:00:00Z' },
    { ...event, startAt: future, endAt: futureEnd },
  ]
  await writeFile(eventsPath, JSON.stringify(eventSnapshot))
  const supplement = '検証専用の補足として、進める順番を一緒に決めます。'
  const overridesPath = join(fixture, 'src/data/seo-overrides.json')
  const overrides = JSON.parse(await readFile(overridesPath, 'utf8'))
  overrides['/services/'] = { ...overrides['/services/'], faq: { 'combining-services': supplement } }
  await writeFile(overridesPath, JSON.stringify(overrides))
  await promisify(execFile)(process.execPath, [join(root, 'node_modules/astro/bin/astro.mjs'), 'build'], {
    cwd: fixture,
    env: { ...process.env, GA4_MEASUREMENT_ID: 'G-LOCALTEST', SENPAI_SITE_ORIGIN: 'https://senpai-lab.com' },
  })
  const article = slug => readFile(join(fixture, 'dist/articles', slug, 'index.html'), 'utf8')
  const existing = await article(published.slug)
  const added = await article(newSlug)
  const doc = parseDocument(added)
  const chapters = DomUtils.findAll(node => node.attribs?.['data-interest-section']?.startsWith('article_part_'), doc.children)
  const positions = section => DomUtils.findAll(node => node.name === 'a' && node.attribs['data-source-id'], section.children)
    .map(link => new URL(link.attribs.href).searchParams.get('t'))
  assert.deepEqual(positions(chapters[0]), ['140s'])
  assert.deepEqual(positions(chapters[1]), ['260s'])
  const originals = DomUtils.findOne(node => node.attribs?.['aria-labelledby'] === 'article-originals', doc.children)
  const originalUrls = DomUtils.findAll(node => node.name === 'a', originals.children).map(node => node.attribs.href)
  assert.ok(originalUrls.includes(note.url))
  assert.equal(DomUtils.findAll(node => node.name === 'a' && node.attribs.href.startsWith(note.url), doc.children).length, 1)
  assert.equal(originalUrls.length, 2)
  assert.ok(originalUrls.every(url => !new URL(url).searchParams.has('t')))
  const publishedDoc = parseDocument(existing)
  // 「次に読む」の日付を、記事本体の公開日・更新日に混ぜない。
  const dates = DomUtils.findAll(el => el.attribs?.['data-article-date'], publishedDoc.children)
  assert.equal(dates[0].attribs.datetime, '2026-12-19')
  assert.deepEqual(dates.map(el => el.attribs['data-article-date']), ['published', 'modified'])
  assert.ok(dates[1].attribs.datetime > dates[0].attribs.datetime)
  const related = DomUtils.findAll(el => el.attribs?.['data-journey'] === 'related-reading', publishedDoc.children)
  assert.ok(related.length && related.every(link => DomUtils.findOne(el => el.name === 'time', link.children)))
  assert.match(added, /作成日 <time datetime=/, '配信日の未登録時は作成日を表示する')
  assert.doesNotMatch(added, /datePublished|data-article-date=/)
  for (const file of ['index.html', 'articles/index.html']) {
    const page = parseDocument(await readFile(join(fixture, 'dist', file), 'utf8'))
    const lists = DomUtils.findAll(el => el.attribs?.class?.split(' ').includes('article-list'), page.children)
    assert.ok(lists.length)
    for (const list of lists) {
      // 各記事の「書いてあること」にある章へのリンクは、日付を持たないため除く。
      const links = DomUtils.findAll(el => el.name === 'a' && Object.hasOwn(el.attribs, 'data-article-link'), list.children)
      assert.ok(links.length)
      const days = links.map(link => DomUtils.findOne(el => el.name === 'time', link.children).attribs.datetime)
      assert.deepEqual(days, [...days].sort().reverse(), 'トップ・目的別の一覧は新しい順')
    }
  }
  const videoUrls = DomUtils.findAll(el => el.name === 'a' && el.attribs.href.includes(new URL(video.url).searchParams.get('v')), publishedDoc.children)
  assert.deepEqual(videoUrls.map(link => new URL(link.attribs.href).searchParams.get('t')), ['140s', null])
  for (const source of faqOnly) {
    const faqLink = DomUtils.findOne(el => el.attribs?.['data-source-id'] === source.id, publishedDoc.children)
    assert.ok(faqLink, `FAQだけが参照する出典を保持: ${source.id}`)
  }
  assert.match(existing, /data-faq-id=/)
  assert.match(existing, /"@type":"FAQPage"/)
  assert.match(existing, /#faq-skills-harness-plugins/)
  assert.doesNotMatch(added, /data-faq-id=|"@type":"FAQPage"|#faq-skills-harness-plugins/)
  assert.match(added, /この記事で伝えたいこと/)
  assert.match(added, /data-interest-link="article_contact"/)

  const adoptionPage = await readFile(join(fixture, 'dist/services/ai-adoption/index.html'), 'utf8')
  const feeFaq = await readFile(join(fixture, 'dist/faq/index.html'), 'utf8')
  // FAQを設けない新規記事も公開後の関連リンクに入る。質問の審査は従来どおり別途行う。
  assert.ok(feeFaq.includes(`href="/articles/${newSlug}/"`), '新規記事へのリンクがFAQ検索の対象になる')
  assert.ok(feeFaq.includes(readings.at(-1).title), '新しい記事名を表示する')
  assert.doesNotMatch(feeFaq, /faq-hint|「値段」「いくら」でも探せます/)
  const directory = parseDocument(feeFaq)
  const pagePaths = DomUtils.findAll(node => node.attribs?.['data-page-topic'], directory.children)
    .map(node => node.attribs['data-page-topic'])
  assert.equal(new Set(pagePaths).size, pagePaths.length, '記事と固定ページを重ねて表示しない')
  assert.ok(pagePaths.includes(newPage) && pagePaths.includes(`/articles/${newSlug}/`))
  const questions = DomUtils.findAll(node => node.attribs?.['data-faq-id'], directory.children)
  // 公開HTMLと同じ索引に、今後追加される質問や記事も含めて言い換えの順位を点検する。
  const faqIndex = createFaqIndex(questions.map(node => {
    const read = cls => DomUtils.textContent(DomUtils.findOne(child =>
      child.attribs?.class?.split(' ').includes(cls), node.children))
    return {
      id: node.attribs['data-faq-id'], topic: node.attribs['data-faq-topic'],
      question: read('question-text'), answer: read('faq-body'), hints: node.attribs['data-faq-terms'] ?? '',
    }
  }))
  for (const [query, id] of [
    ['有料版', 'choose-ai-plan'], ['社内のノウハウ', 'build-company-knowledge'],
    ['途中退出', 'group-training-rules'], ['ハンズオン', 'interactive-training'],
    ['子どもと参加', 'akashi-lab-parent'], ['追加機能の利用方法', 'fixture-request'],
    ['社員が使わない', 'ai-not-used'], ['定着しない', 'ai-not-used'],
    ['問い合わせ対応', 'inquiry-approval'], ['メール 自動返信', 'inquiry-approval'],
  ]) {
    assert.ok(faqIndex.search(query).slice(0, 3).includes(id), query)
  }
  assert.deepEqual(faqIndex.search('研修の費用と助成金'), [])
  const ids = new Set(questions.map(question => question.attribs['data-faq-id']))
  assert.ok(feeFaq.includes(`href="${newPage}"`), '公開済みの新規固定ページも見出しを自動登録する')
  assert.ok(ids.has('fixture-request') && feeFaq.includes('faq-category-other'))
  assert.ok(feeFaq.includes(`href="${newPage}#faq-fixture-request"`))
  const newPageHtml = await readFile(join(fixture, 'dist/fixture-support/index.html'), 'utf8')
  const sitemap = await readFile(join(fixture, 'dist/sitemap.xml'), 'utf8')
  const guide = await readFile(join(fixture, 'dist/llms.txt'), 'utf8')
  for (const [path, html] of [[newPage, newPageHtml], [`/articles/${newSlug}/`, added]]) {
    const url = 'https://senpai-lab.com' + path
    assert.ok(sitemap.includes(`<loc>${url}</loc>`))
    assert.ok(guide.includes(`(${url})`))
    assert.ok(html.includes(`rel="canonical" href="${url}"`))
    assert.equal(html.split('data-analytics="G-LOCALTEST"').length, 2)
  }
  assert.ok(guide.includes('追加した固定ページの利用方法を確認できます。'))
  assert.match(newPageHtml, /data-faq-id="fixture-request"/)
  assert.equal(ids.size, questions.length, '一覧内でIDを使い回さない')
  for (const question of questions) {
    const id = question.attribs['data-faq-id']
    assert.ok(question.attribs['data-faq-topic'] && !('open' in question.attribs), id)
    const box = DomUtils.findOne(node => node.attribs?.['data-next'], question.children)
    if (!box) continue
    const next = JSON.parse(box.attribs['data-next'])
    assert.ok(new Set(next).size === next.length, id)
    assert.ok(next.every(key => key !== id && ids.has(key)), id)
  }
  assert.match(adoptionPage.replace(/<[^>]*>/g, ''), /498,000円〜／月（税抜）標準支援期間\s*6か月/)
  assert.match(feeFaq.replace(/<[^>]*>/g, ''), /基本料金は月額498,000円（税抜）です。標準6か月分の支援料は2,988,000円（税抜）です。/)
  assert.match(adoptionPage, /"minPrice":498000,"priceCurrency":"JPY","valueAddedTaxIncluded":false,"unitText":"月"/)

  const practice = await readFile(join(fixture, 'dist/works/practice/index.html'), 'utf8')
  for (const [service, record, industries] of [
    ['ai-adoption', 'ai-adoption-industry-experience', ['コンサルティング事業者', '店舗', '福祉施設', '運送会社']],
    ['training', 'ai-training-industry-experience', ['建築業', 'エンターテインメント業', '不動産業', '福祉業', '製造業']],
  ]) {
    const servicePage = await readFile(join(fixture, 'dist/services', service, 'index.html'), 'utf8')
    assert.ok(practice.includes(`id="${record}"`))
    assert.ok(servicePage.includes(`/works/practice/#${record}`))
    for (const industry of industries) {
      assert.ok(practice.replace(/<[^>]*>/g, '').includes(industry), industry)
      assert.ok(servicePage.replace(/<[^>]*>/g, '').includes(industry), industry)
    }
  }

  const workflowsPage = await readFile(join(fixture, 'dist/services/workflows/index.html'), 'utf8')
  const trainingPage = await readFile(join(fixture, 'dist/services/training/index.html'), 'utf8')
  // 詳細の長い表と一覧の短い表は、同じ列で開発の有無を案内する。
  const serviceList = await readFile(join(fixture, 'dist/services/index.html'), 'utf8')
  for (const page of [serviceList, workflowsPage, adoptionPage]) {
    const table = DomUtils.findOne(el => el.name === 'table' && el.attribs.class === 'service-comparison', parseDocument(page).children)
    assert.ok(table, '支援の比較表がありません')
    const [header, firstRow] = DomUtils.findAll(el => el.name === 'tr', table.children)
    const titles = DomUtils.findAll(el => el.name === 'th', header.children).slice(1)
    const cells = DomUtils.findAll(el => el.name === 'td', firstRow.children)
    assert.equal(cells.length, 2)
    const choice = new Map(titles.map((title, index) => {
      const label = DomUtils.findOne(el => el.name === 'strong', cells[index].children)
      return [DomUtils.textContent(title).replace(/[\s→]/g, ''), label && DomUtils.textContent(label)]
    }))
    assert.equal(choice.get('AI業務自動化支援'), '開発あり')
    assert.equal(choice.get('AI導入・業務改善支援'), '開発なし')
  }
  for (const html of [adoptionPage, workflowsPage]) {
    const body = html.replace(/<[^>]*>/g, '')
    assert.match(body, /原則として、支援料金は表示の月額です。/)
    assert.match(body, /月額の目安は88,000円（税抜）です。/)
    assert.match(body, /大幅な機能追加や新規開発が必要な場合は、その都度、着手前に別途お見積もりします。/)
    assert.match(body, /AIサービスや外部ツールの導入費・利用料は、原則としてお客様のご負担です。/)
    assert.match(body, /標準支援期間\s*6か月\s*最低契約期間\s*3か月/)
    assert.doesNotMatch(body, /3か月で依頼する場合|4か月目から運用支援|まずは3か月/)
    const total = html === adoptionPage ? '2,988,000円' : '3,588,000円'
    assert.ok(body.includes(`標準6か月分の支援料は${total}（税抜）です。`))
    assert.ok(body.includes('運用支援は導入・開発の支援が終了した後に、ご希望に応じて追加できます。'))
    assert.equal((html.match(/class="step-tasks"/g) ?? []).length, 4)
    assert.match(body, /1か月目.*2〜3か月目.*4〜5か月目.*6か月目.*社内マニュアル/s)
    assert.match(html, /"description":"[^"]*標準支援期間6か月。 最低契約期間3か月。/)
    assert.doesNotMatch(body, /最初の約1か月で構築|卒業判断/)
  }
  assert.equal(feeFaq.replace(/<[^>]*>/g, '').split('標準の支援期間は6か月です。').length - 1, 2)
  assert.match(feeFaq.replace(/<[^>]*>/g, ''), /基本料金は月額598,000円（税抜）です。AIサービスや外部ツールの導入費・利用料/)
  const teamQuestion = workflowsPage.match(/<details[^>]*id="faq-handover-for-team"[\s\S]*?<\/details>/)?.[0]
  assert.ok(teamQuestion, '既存のFAQへの直リンクを維持する')
  for (const time of [58, 200, 319]) assert.ok(teamQuestion.includes(`https://youtu.be/ai2qHlNOFFY?openExternalBrowser=1&amp;t=${time}s`))
  assert.match(teamQuestion.replace(/<[^>]*>/g, ''), /担当者による成果のばらつき/)
  // 本人が限定公開中の共有を指定した2本を、文字起こしに対応するFAQへ掲載する。
  const contact = await readFile(join(fixture, 'dist/contact/index.html'), 'utf8')
  const services = await readFile(join(fixture, 'dist/services/index.html'), 'utf8')
  for (const [html, faq, video, seconds] of [
    [contact, 'consultation-preparation', 'iMtZTUjqwMM', [141, 339]],
    [services, 'combining-services', '9KYwHtlAGac', [198]],
    [adoptionPage, 'fit-for-ai', '9KYwHtlAGac', [198, 314]],
    [workflowsPage, 'requirements-before-building', 'iMtZTUjqwMM', [182]],
  ]) {
    const question = html.match(new RegExp(`<details[^>]*id="faq-${faq}"[\\s\\S]*?</details>`))?.[0]
    assert.ok(question, faq)
    for (const time of seconds) assert.ok(question.includes(`https://youtu.be/${video}?openExternalBrowser=1&amp;t=${time}s`), `${faq}: ${time}`)
  }
  // 既存FAQの補足は、対象の回答の表示・構造化データ・llms.txt に同じ文で出る。
  const supplemented = services.match(/<details[^>]*id="faq-combining-services"[\s\S]*?<\/details>/)?.[0]
  assert.ok(supplemented?.replace(/<[^>]*>/g, '').includes(supplement), '回答の表示')
  const faqEntities = DomUtils.findAll(node => node.name === 'script' && node.attribs.type === 'application/ld+json', parseDocument(services).children)
    .map(node => JSON.parse(node.children.map(child => child.data ?? '').join('')))
    .filter(entity => entity['@type'] === 'FAQPage').flatMap(entity => entity.mainEntity)
  assert.deepEqual(faqEntities.filter(entity => entity.acceptedAnswer.text.includes(supplement)).map(entity => entity['@id'].split('#')[1]), ['faq-combining-services'])
  assert.ok((await readFile(join(fixture, 'dist/llms.txt'), 'utf8')).includes(supplement), 'llms.txt')
  const trainingRules = trainingPage.match(/<details[^>]*id="faq-group-training-rules"[\s\S]*?<\/details>/)?.[0]
  assert.ok(trainingRules?.includes('https://youtu.be/xNku461riB8?openExternalBrowser=1&amp;t=625s'))
  const workshop = await readFile(join(fixture, 'dist/works/akashi-ai-lab/index.html'), 'utf8')
  assert.match(workshop, /id="next-lab-title"/)
  assert.ok(workshop.includes(event.url))
  assert.ok(workshop.replace(/<[^>]*>/g, '').includes(event.title))
  assert.doesNotMatch(workshop, /検証用の開催済み勉強会|https:\/\/peatix\.com\/event\/123456789/)
  for (const [record, servicePage, source] of [
    ['minutes-adoption', adoptionPage, 'nd958cd5f42dd'],
    ['ai-adoption-design-practice', adoptionPage, 'necb8a22fb290'],
    ['minutes-workflow-practice', workflowsPage, 'n8c49ce25cd47'],
    ['ai-evaluation-practice', workflowsPage, 'na919df9a154b'],
    ['ai-task-workflow-practice', workflowsPage, 'n803003cff9ed'],
    ['ai-knowledge-practice', workflowsPage, 'n4843067455e2'],
  ]) {
    const section = practice.match(new RegExp(`<section id="${record}"[\\s\\S]*?</section>`))?.[0]
    assert.ok(section, record)
    assert.ok(section.includes(`https://note.com/ishida_man/n/${source}`), record)
    const category = record === 'minutes-adoption' ? '導入支援実績' :
      record === 'ai-adoption-design-practice' ? '導入支援の設計・振り返り' : '自身の'
    assert.ok(section.replace(/<[^>]*>/g, '').includes(category), record)
    assert.ok(servicePage.includes(`/works/practice/#${record}`), record)
  }
  assert.doesNotMatch(practice, /50時間|月100件/)
  assert.doesNotMatch(adoptionPage, /#minutes-workflow-practice/)
  const home = await readFile(join(fixture, 'dist/index.html'), 'utf8')
  assert.ok(home.includes('href="/works/practice/"'))

  const pages = (await readdir(join(fixture, 'dist'), { recursive: true }))
    .filter(path => path.endsWith('index.html'))
  // FAQ一覧から各原本の質問・回答と構造化データを照合する。新しい掲載元も対象。
  const owners = new Map()
  const faqText = (node, cls) => DomUtils.textContent(DomUtils.findOne(
    child => child.attribs?.class?.split(' ').includes(cls), node.children)).replace(/\s/g, '')
  for (const item of questions) {
    assert.equal(item.attribs.id, 'faq-' + item.attribs['data-faq-id'])
    const link = DomUtils.findOne(child => child.name === 'a' && child.attribs.href?.endsWith('#' + item.attribs.id), item.children)
    const sourcePath = link?.attribs.href.split('#')[0] ?? '/faq/'
    const owner = sourcePath.slice(1) + 'index.html'
    assert.ok(pages.includes(owner), `${item.attribs.id} 掲載先が存在しません: ${owner}`)
    if (!owners.has(owner)) owners.set(owner, new Map())
    owners.get(owner).set(item.attribs.id, item)
  }
  for (const path of pages) {
    const html = await readFile(join(fixture, 'dist', path), 'utf8')
    assert.doesNotMatch(html, /(?:id|href)="[^"\n]*(?:in-house-development|faq-in-house-app)|xNku461riB8[^"\s]*[?&]t=817s|xNku461riB8[^"\s]*&amp;t=817s/, path)
    const document = parseDocument(html)
    const entities = DomUtils.findAll(node => node.name === 'script' && node.attribs.type === 'application/ld+json', document.children)
      .map(node => JSON.parse(node.children.map(child => child.data ?? '').join('')))
    const structured = entities.filter(entity => entity['@type'] === 'FAQPage').flatMap(entity => entity.mainEntity)
    const originals = owners.get(path) ?? new Map()
    const visible = DomUtils.findAll(node => node.attribs?.['data-faq-id'], document.children)
    const expected = [...originals.keys()].sort()
    if (path !== 'faq/index.html') assert.deepEqual(visible.map(n => n.attribs.id).sort(), expected, path)
    assert.deepEqual(structured.map(q => q['@id'].split('#')[1]).sort(), expected, path)
    for (const node of visible) {
      const copy = originals.get(node.attribs.id)
      if (copy) {
        assert.equal(faqText(node, 'question-text'), faqText(copy, 'question-text'), node.attribs.id)
        // 記事側では本文にある出典を再掲しない。質問・回答・関連リンクは一覧の原本と照合する。
        if (path.startsWith('articles/')) {
          // 時刻なしと0秒は同じ先頭リンク。
          const destination = href => href.startsWith('https://youtu.be/') ? href.replace(/&t=0s?$/, '') : href
          const inArticle = new Set(DomUtils.findAll(el => el.name === 'a' && !!el.attribs.href, document.children)
            .map(el => destination(el.attribs.href)))
          for (const source of DomUtils.findAll(el => el.name === 'a' && el.attribs['data-source-id'], copy.children)) {
            const href = source.attribs.href
            assert.ok(inArticle.has(destination(href)), `${path}: FAQの出典 ${href}`)
          }
          const answerText = item => {
            const clone = item.cloneNode(true)
            // 本文に移ったリンクと見出しだけを除き、出典についての補足文も比較する。
            const box = DomUtils.findOne(el => el.attribs?.class === 'reference-body', clone.children)
            if (box) {
              for (const el of [...box.children]) {
                if (el.name !== 'p' || el.attribs?.class === 'reference-label') DomUtils.removeElement(el)
              }
            }
            return faqText(clone, 'faq-body')
          }
          assert.equal(answerText(node), answerText(copy), node.attribs.id)
        } else {
          assert.equal(faqText(node, 'faq-body'), faqText(copy, 'faq-body'), node.attribs.id)
        }
      }
    }
    const links = DomUtils.findAll(node => node.name === 'a' && !!node.attribs.href, document.children)
    if (/^articles\/[^/]+\/index\.html$/.test(path)) {
      const articleEntity = entities.find(entity => entity['@type'] === 'Article')
      assert.ok(articleEntity, `${path}: 記事の構造化データ`)
      // 本文・記事末尾・FAQを通して同じnote記事へは一度だけ案内する。
      const noteLinks = links.map(link => link.attribs.href).filter(url => url.startsWith('https://note.com/') && url.includes('/n/'))
      assert.equal(new Set(noteLinks.map(url => new URL(url).pathname)).size, noteLinks.length, `${path}: noteへのリンクの重複`)
      const citations = articleEntity.citation
      assert.ok(Array.isArray(citations) && citations.length, `${path}: 出典`)
      assert.equal(new Set(citations).size, citations.length, `${path}: 出典の重複`)
      for (const citation of citations) assert.ok(links.some(link => link.attribs.href === citation), `${path}: ${citation}`)
    }
    for (const link of links) {
      const href = link.attribs.href
      if (!/^https:\/\/(?:www\.|m\.)?youtube\.com(?:\/|$)|^https:\/\/youtu\.be(?:\/|$)/.test(href)) continue
      const url = new URL(href)
      assert.deepEqual(url.searchParams.getAll('openExternalBrowser'), ['1'], `${path}: ${href}`)
      assert.notEqual(url.pathname, '/watch', `${path}: ${href}`)
    }
  }
})
