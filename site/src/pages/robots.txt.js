import { canonicalUrl } from '../lib/site-data'

export function GET() {
  const sitemap = canonicalUrl('/sitemap.xml')
  const body = 'User-agent: *\nAllow: /\n' + (sitemap ? `Sitemap: ${sitemap}\n` : '')
  return new Response(body, { headers: { 'Content-Type': 'text/plain; charset=utf-8' } })
}
