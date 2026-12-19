import { readFileSync } from 'node:fs'

// 公開情報を検索と回答時の引用に利用できるよう明示する。
export const publicContentSignal = 'search=yes, ai-input=yes'

export function resolveSiteOrigin() {
  const config = JSON.parse(readFileSync(new URL('../src/data/site.json', import.meta.url), 'utf8'))
  const environmentOrigin = process.env.SENPAI_SITE_ORIGIN
  if (environmentOrigin === undefined && config.preview) return undefined

  const origin = environmentOrigin ?? config.origin
  const parsed = URL.canParse(origin) ? new URL(origin) : null
  if (parsed?.protocol !== 'https:' || parsed.origin !== origin) {
    throw new Error('公開オリジンには末尾スラッシュなしのHTTPS URLを指定してください。')
  }
  return origin
}
