import assert from 'node:assert/strict'
import { execFile } from 'node:child_process'
import { cp, mkdtemp, readFile, readdir, rm, symlink, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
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

  const pages = (await readdir(join(fixture, 'dist'), { recursive: true }))
    .filter(path => path.endsWith('index.html'))
  for (const path of pages) {
    const html = await readFile(join(fixture, 'dist', path), 'utf8')
    assert.doesNotMatch(html, /(?:id|href)="[^"\n]*(?:in-house-development|faq-in-house-app)|xNku461riB8(?:&|&amp;)t=817s/, path)
  }
})
