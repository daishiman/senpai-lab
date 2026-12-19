export function youtubeVideo(href: string) {
  if (!href.startsWith('https://www.youtube.com/watch?')) return
  const url = new URL(href)
  const id = url.searchParams.get('v')
  if (url.protocol !== 'https:' || url.hostname !== 'www.youtube.com' || url.pathname !== '/watch' || !id || !/^[\w-]{11}$/.test(id)) return

  const offset = url.searchParams.get('t')
  const seconds = offset && /^\d+s?$/.test(offset) ? Number.parseInt(offset, 10) : 0
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor(seconds / 60) % 60
  const remainder = String(seconds % 60).padStart(2, '0')
  const timestamp = seconds > 0 ? `${hours ? `${hours}:${String(minutes).padStart(2, '0')}` : minutes}:${remainder}` : undefined
  return { id, timestamp }
}
