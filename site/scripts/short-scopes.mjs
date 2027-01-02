import { readdir, readFile, writeFile } from 'node:fs/promises'

// Astroは部品ごとの見た目を分けるため、CSSと要素の両方に長い目印（data-astro-cid-＋8文字）を付ける。
// CSSをHTMLへ埋め込むこのサイトでは、その文字数が最初の表示の遅さになるので、書き出した後に短くする。
const scope = /data-astro-cid-([a-z0-9]{8})/g

/** 長い目印と短い目印の対応。短くしても、部品どうしで重ならない長さにする。 */
export function shortScopes(ids) {
  const all = [...new Set(ids)]
  const length = [3, 4, 5, 6, 7, 8].find(size => new Set(all.map(id => id.slice(0, size))).size === all.length)
  return new Map(all.map(id => [id, `data-_${id.slice(0, length)}`]))
}

export async function shortenScopes(dir) {
  const names = (await readdir(dir, { recursive: true })).filter(name => /\.(?:html|js|css)$/.test(name))
  const files = await Promise.all(names.map(async name => {
    const url = new URL(name.split('/').map(encodeURIComponent).join('/'), dir)
    return { url, text: await readFile(url, 'utf8') }
  }))
  // 全ページを見てから決める。同じ部品は、どのページでも同じ目印になる。
  const short = shortScopes(files.flatMap(({ text }) => Array.from(text.matchAll(scope), match => match[1])))
  await Promise.all(files.map(({ url, text }) => {
    const next = text.replace(scope, (_, id) => short.get(id))
    return next === text ? undefined : writeFile(url, next)
  }))
}
