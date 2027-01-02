import assert from 'node:assert/strict'
import { readdir, readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

const source = fileURLToPath(new URL('../src/', import.meta.url))

// Safari系の描画は text-wrap: pretty で、幅と文の組み合わせによってページごと落ちる。
// Base.astro の --tidy-wrap だけが、Safari系を除いて pretty を使う。
test('text-wrap: pretty を直接書かず、--tidy-wrap を使う', async () => {
  const files = (await readdir(source, { recursive: true })).filter(file => /\.(?:astro|css)$/.test(file))
  assert.ok(files.length > 0)
  const direct = []
  for (const file of files) {
    if (/text-wrap(?:-style)?\s*:\s*pretty/.test(await readFile(source + file, 'utf8'))) direct.push(file)
  }
  assert.deepEqual(direct, [])
  const base = await readFile(`${source}layouts/Base.astro`, 'utf8')
  assert.match(base, /@supports \(font: -apple-system-body\)\s*\{\s*html\s*\{\s*--tidy-wrap: wrap;/)
})
