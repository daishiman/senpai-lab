import { createHash } from 'node:crypto'
import { readdir, readFile } from 'node:fs/promises'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { join, relative, sep } from 'node:path'

const root = fileURLToPath(new URL('../', import.meta.url))

async function files(directory) {
  const entries = await readdir(directory, { withFileTypes: true })
  const paths = await Promise.all(entries.map(entry => {
    const path = join(directory, entry.name)
    if (entry.isDirectory()) return files(path)
    return entry.isFile() ? [path] : []
  }))
  return paths.flat()
}

export async function sourceFingerprint() {
  const inputs = [
    ...await files(join(root, 'src')),
    ...await files(join(root, 'public')),
    ...await files(join(root, 'scripts')),
    ...['astro.config.mjs', 'package.json', 'package-lock.json', 'tsconfig.json'].map(name => join(root, name)),
  ].sort()
  const digest = createHash('sha256')
  for (const path of inputs) {
    digest.update(relative(root, path).split(sep).join('/'))
    digest.update('\0')
    digest.update(createHash('sha256').update(await readFile(path)).digest())
  }
  return digest.digest('hex')
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  console.log(await sourceFingerprint())
}
