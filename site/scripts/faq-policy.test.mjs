import assert from 'node:assert/strict'
import { execFile } from 'node:child_process'
import { cp, mkdtemp, readFile, readdir, rm, symlink, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { DomUtils, parseDocument } from 'htmlparser2'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'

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
  readings.push({ ...published, slug: newSlug, target: null, title: '検証専用の新規記事' })
  await writeFile(dataPath, JSON.stringify(readings))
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
    env: { ...process.env, SENPAI_SITE_ORIGIN: 'https://senpai-lab.com' },
  })
  const article = slug => readFile(join(fixture, 'dist/articles', slug, 'index.html'), 'utf8')
  const existing = await article(published.slug)
  const added = await article(newSlug)
  assert.match(existing, /data-faq-id=/)
  assert.match(existing, /"@type":"FAQPage"/)
  assert.match(existing, /#faq-skills-harness-plugins/)
  assert.doesNotMatch(added, /data-faq-id=|"@type":"FAQPage"|#faq-skills-harness-plugins/)
  assert.match(added, /この記事で伝えたいこと/)
  assert.match(added, /data-interest-link="article_contact"/)

  const adoptionPage = await readFile(join(fixture, 'dist/services/ai-adoption/index.html'), 'utf8')
  const feeFaq = await readFile(join(fixture, 'dist/faq/index.html'), 'utf8')
  assert.match(adoptionPage.replace(/<[^>]*>/g, ''), /498,000円〜／月（税抜）最低契約期間\s*3か月/)
  assert.match(feeFaq.replace(/<[^>]*>/g, ''), /月額498,000円（税抜）から、最低契約期間は3か月/)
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
  for (const path of pages) {
    const html = await readFile(join(fixture, 'dist', path), 'utf8')
    assert.doesNotMatch(html, /(?:id|href)="[^"\n]*(?:in-house-development|faq-in-house-app)|xNku461riB8[^"\s]*[?&]t=817s|xNku461riB8[^"\s]*&amp;t=817s/, path)
    const document = parseDocument(html)
    const links = DomUtils.findAll(node => node.name === 'a' && !!node.attribs.href, document.children)
    if (/^articles\/[^/]+\/index\.html$/.test(path)) {
      const entities = DomUtils.findAll(node => node.name === 'script' && node.attribs.type === 'application/ld+json', document.children)
        .map(node => JSON.parse(node.children.map(child => child.data ?? '').join('')))
      const articleEntity = entities.find(entity => entity['@type'] === 'Article')
      assert.ok(articleEntity, `${path}: 記事の構造化データ`)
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
