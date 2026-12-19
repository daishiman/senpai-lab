import publishing from '../data/publishing.json'
import { site } from '../lib/site-data'

type Channel = 'youtube' | 'note'
interface PublicPost {
  title: string
  publishedAt: string
  url: string
  thumbnailUrl?: string
}

export function GET() {
  const snapshot: {
    sources?: Partial<Record<Channel, string>>
    youtube: PublicPost[]
    note: PublicPost[]
  } = publishing
  const sources: Partial<Record<Channel, string>> = {}
  const posts: Record<Channel, PublicPost[]> = { youtube: [], note: [] }
  for (const channel of ['youtube', 'note'] as const) {
    const profile = site.profile.profiles.find(profile => profile.id === channel)
    if (!profile || snapshot.sources?.[channel] !== profile.url) continue
    sources[channel] = profile.url
    posts[channel] = snapshot[channel].map(({ title, publishedAt, url, thumbnailUrl }) => ({
      title, publishedAt, url,
      ...(channel === 'note' && thumbnailUrl ? { thumbnailUrl } : {}),
    }))
  }
  return new Response(JSON.stringify({ sources, ...posts }) + '\n', {
    headers: { 'Content-Type': 'application/json; charset=utf-8' },
  })
}
