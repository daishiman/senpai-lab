import { canonicalUrl } from '../lib/site-data'
import { publicContentSignal } from '../../scripts/site-origin.mjs'

export function GET() {
  const sitemap = canonicalUrl('/sitemap.xml')
  const body = 'User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\n' + (sitemap ? `Content-signal: ${publicContentSignal}\nSitemap: ${sitemap}\n` : '')
  return new Response(body, { headers: { 'Content-Type': 'text/plain; charset=utf-8' } })
}
