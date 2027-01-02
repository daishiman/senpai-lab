import assert from 'node:assert/strict'
import { readdir, readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'

const source = fileURLToPath(new URL('../src/', import.meta.url))
const read = path => readFile(source + path, 'utf8')
const theme = JSON.parse(await read('data/theme.json'))
const site = JSON.parse(await read('data/site.json'))

const channel = value => value <= .04045 ? value / 12.92 : ((value + .055) / 1.055) ** 2.4
const luminance = hex => [.2126, .7152, .0722]
  .reduce((sum, weight, index) => sum + weight * channel(Number.parseInt(hex.slice(1 + index * 2, 3 + index * 2), 16) / 255), 0)
const contrast = (a, b) => {
  const [dark, light] = [luminance(a), luminance(b)].sort((x, y) => x - y)
  return (light + .05) / (dark + .05)
}

test('影と角丸は共通の変数から選び、ページや部品に数値を直接書かない', async () => {
  const files = (await readdir(source, { recursive: true }))
    .filter(file => /\.(?:astro|css)$/.test(file) && file !== 'layouts/Base.astro')
  const direct = []
  for (const file of files) {
    for (const [declaration, property, value] of (await read(file)).matchAll(/(box-shadow|border-radius)\s*:\s*([^;}]+)/g)) {
      const allowed = property === 'box-shadow'
        ? /^(?:none|var\(--shadow-|inset )/.test(value)
        : value.trim().split(/\s+(?![^(]*\))/).every(part => /^(?:0|0px|50%|inherit|calc\(.*\)|var\(--[\w-]*radius[\w-]*\))$/.test(part))
      if (!allowed) direct.push(`${file}: ${declaration}`)
    }
  }
  assert.deepEqual(direct, [])
})

test('見出しの行の淡い緑と、文字の色には、読める濃さの差がある', async () => {
  // 見出しの行は淡い緑を白へ、触れたときのボタンは濃い緑を黒へ寄せて作る。元の2色どうしが読めれば、寄せた色はそれより読みやすい。
  for (const ink of [theme.text, theme.muted, theme.accent, theme.accentHover, theme.deep]) {
    assert.ok(contrast(ink, theme.wash) >= 4.5, `淡い緑の上の ${ink}: ${contrast(ink, theme.wash).toFixed(2)}`)
  }
  assert.ok(contrast(theme.accentText, theme.deep) >= 4.5, '濃い緑の上のボタンの文字')
})

test('面は1色で塗り、グラデーションを使わない', async () => {
  const files = (await readdir(source, { recursive: true })).filter(file => /\.(?:astro|css)$/.test(file))
  const used = []
  for (const file of files) if (/gradient\(/.test(await read(file))) used.push(file)
  assert.deepEqual(used, [])
})

test('面と文字の色は緑1色にそろえ、別の色味を混ぜない', async () => {
  const hue = hex => {
    const [r, g, b] = [1, 3, 5].map(index => Number.parseInt(hex.slice(index, index + 2), 16))
    const [low, , high] = [r, g, b].sort((x, y) => x - y)
    assert.equal(high, g, `${hex} は緑が一番強い色`)
    return 120 + 60 * (b - r) / (high - low)
  }
  for (const name of ['wash', 'deep', 'surfaceAlt', 'accent', 'accentHover']) {
    assert.ok(Math.abs(hue(theme[name]) - 162) <= 12, `${name}: 色相 ${hue(theme[name]).toFixed(0)}度`)
  }
})

test('塗る面の色は共通の変数から選び、淡い面と濃い面で別の色を混ぜない', async () => {
  const files = (await readdir(source, { recursive: true }))
    .filter(file => /\.(?:astro|css)$/.test(file) && file !== 'layouts/Base.astro')
  const direct = []
  for (const file of files) {
    for (const [declaration, value] of (await read(file)).matchAll(/background(?:-color|-image)?\s*:\s*([^;}]+)/g)) {
      // 白の透明度と、YouTubeの再生の赤、入力の誤りを知らせる赤だけは、意味のある別の色として残す。
      const own = [...value.matchAll(/#[\da-f]{3,8}\b/gi)].map(match => match[0]).filter(color => !/^#fff[\da-f]?$/i.test(color))
      const warning = file === 'styles/ai-estimate.css' && own.every(color => color === '#ffe6e3')
      const play = file === 'components/VideoLink.astro' && own.every(color => color === '#c52a2a')
      if (own.length && !warning && !play) direct.push(`${file}: ${declaration}`)
      // 文字を載せる濃い面は、面の上端の淡い色と組になる--deepだけを使う。
      if (/^var\(--accent(?:-hover)?\)$/.test(value.trim()) && !/ServiceFlow/.test(file)) direct.push(`${file}: ${declaration}`)
    }
  }
  assert.deepEqual(direct, [])
})

test('スクロールに合わせた動きは位置と大きさだけを変え、軽減設定では動かさない', async () => {
  const css = (await read('styles/scroll-motion.css')).replace(/\/\*[\s\S]*?\*\//g, '')
  const frames = [...css.matchAll(/@keyframes [\w-]+ \{ (?:from|to) \{ ([\w-]+):/g)].map(match => match[1])
  assert.ok(frames.length > 0)
  assert.ok(frames.every(property => ['translate', 'scale'].includes(property)), frames.join())
  const before = css.slice(0, css.indexOf('@media (prefers-reduced-motion: no-preference)'))
  assert.doesNotMatch(before, /animation/)
  // 直接の値は、ビルドの圧縮でanimationの一括指定へまとめられ、ブラウザーに無視される。
  const timelines = [...css.matchAll(/^\s*animation-timeline: ([^;]+);/gm)].map(match => match[1])
  assert.ok(timelines.length > 0)
  assert.ok(timelines.every(value => value.startsWith('var(')), timelines.join())
})

test('スクロールで動く文字は章の見出しだけにし、最初の画面の題名と読む文章は動かさない', async () => {
  const css = (await read('styles/scroll-motion.css')).replace(/\/\*[\s\S]*?\*\//g, '')
  const rules = [...css.matchAll(/([^{}]+)\{[^{}]*animation: (?:title|text)-rise/g)].map(match => match[1].trim())
  assert.deepEqual(rules, ['main :is(.title-text, .group-head > *, .faq-fold > summary h2)'])
  // 追従する欄を動かすと、途中の位置で止まったままになる。
  assert.match(css, /\.video-link-card:not\(\[data-side-news\] \*\)/)
  // 見出しの行は動かさず、中の文字だけを動かす。文字を包む処理と動きの指定は同じ名前を使う。
  assert.match(await read('lib/pinned-titles.ts'), /className = 'title-text'/)
})

test('動きの時間は役割の名前から選び、秒数と動きの部品を各所へ持ち込まない', async () => {
  const files = (await readdir(source, { recursive: true })).filter(file => /\.(?:astro|css|ts)$/.test(file))
  const direct = []
  for (const file of files) {
    const text = (await read(file)).replace(/\/\*[\s\S]*?\*\//g, '')
    // 動きの部品を読み込むと、見た目の前に届ける量が増える。
    if (/from ['"]motion(?:\/|['"])|import\(['"]motion/.test(text)) direct.push(`${file}: motion`)
    if (file.endsWith('.ts')) continue
    for (const [declaration, value] of text.matchAll(/(?:transition|animation)(?:-duration|-delay)?\s*:\s*([^;}]+)/g)) {
      if (/(?<![\w.-])(?!0m?s)(?:\d*\.)?\d+m?s\b/.test(value)) direct.push(`${file}: ${declaration}`)
    }
  }
  assert.deepEqual(direct, [])
})

test('見出しは本文と同じ書体にし、太さは題名・中の見出し・本文の順に段を付ける', async () => {
  const base = await read('layouts/Base.astro')
  const weight = name => Number(base.match(new RegExp(`--weight-${name}: (\\d+);`))[1])
  const body = Number(base.match(/\n {2}body \{[^}]*font-weight: (\d+);/)[1])
  assert.ok(weight('title') > weight('heading') && weight('heading') > body, '太さの段')
  assert.match(base, /--font-display: var\(--font-ui\);/)
  // 書体を読み込むと、届くまでと届いた後で見出しの形が変わり、表示も遅れる。
  const files = (await readdir(source, { recursive: true })).filter(file => /\.(?:astro|css)$/.test(file))
  const loaded = []
  for (const file of files) if (/@font-face/.test(await read(file))) loaded.push(file)
  assert.deepEqual(loaded, [])
})

test('ロゴの文字の画像は、サイトの正式名称を名前に持つ', async () => {
  for (const name of ['senpai-lab-wordmark', 'senpai-lab-wordmark-small']) {
    const logo = await readFile(new URL(`../public/images/${name}.svg`, import.meta.url), 'utf8')
    assert.match(logo, new RegExp(`<title>${site.brand}</title>`))
  }
})
