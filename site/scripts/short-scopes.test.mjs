import assert from 'node:assert/strict'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import test from 'node:test'
import { shortenScopes, shortScopes } from './short-scopes.mjs'

test('部品の目印は、重ならない長さまで短くする', () => {
  assert.deepEqual([...shortScopes(['abcdefgh', 'xyz12345', 'abcdefgh']).values()], ['data-_abc', 'data-_xyz'])
  assert.deepEqual([...shortScopes(['abcdefgh', 'abcd1234']).values()], ['data-_abcde', 'data-_abcd1'])
  assert.equal(shortScopes([]).size, 0)
})

test('CSSと要素の目印を、全ページで同じ短い名前にそろえる', async () => {
  const folder = await mkdtemp(join(tmpdir(), 'scopes-'))
  try {
    await writeFile(join(folder, 'a.html'), '<style>.x[data-astro-cid-abcdefgh]{color:red}</style><p class="x" data-astro-cid-abcdefgh>data-count</p>')
    await writeFile(join(folder, 'b.html'), '<p data-astro-cid-abcdefgh data-astro-cid-abcd1234></p>')
    await shortenScopes(pathToFileURL(`${folder}/`))
    assert.equal(await readFile(join(folder, 'a.html'), 'utf8'), '<style>.x[data-_abcde]{color:red}</style><p class="x" data-_abcde>data-count</p>')
    assert.equal(await readFile(join(folder, 'b.html'), 'utf8'), '<p data-_abcde data-_abcd1></p>')
  } finally {
    await rm(folder, { recursive: true })
  }
})
