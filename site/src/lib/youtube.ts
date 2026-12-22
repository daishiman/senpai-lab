const videoHosts = new Set(['www.youtube.com', 'youtube.com', 'm.youtube.com'])
const shortHost = 'youtu.be'
const videoIdPattern = /^[\w-]{11}$/

function youtubeUrl(href: string) {
  try {
    const url = new URL(href)
    if (url.protocol === 'https:' && !url.username && !url.password && !url.port &&
        (videoHosts.has(url.hostname) || url.hostname === shortHost)) return url
  } catch {
    // 相対リンクなど、YouTube以外のURLはそのまま使う。
  }
}

function videoId(url: URL) {
  const path = url.pathname.split('/').filter(Boolean)
  let id: string | null | undefined
  if (url.hostname === shortHost && path.length === 1) id = path[0]
  else if (videoHosts.has(url.hostname) && url.pathname === '/watch') id = url.searchParams.get('v')
  else if (videoHosts.has(url.hostname) && path.length === 2 && ['shorts', 'live'].includes(path[0])) id = path[1]
  return id && videoIdPattern.test(id) ? id : undefined
}

// 外部向けのリンクは短縮URLと指定のパラメータで統一する。
// 公開フィード・原典照合のURLは原文のまま保存し、再生時刻などは引き継ぐ。
export function youtubeExternalLink(href: string) {
  const url = youtubeUrl(href)
  if (!url) return href
  const id = videoId(url)
  const destination = id ? new URL(`https://${shortHost}/${id}`) : new URL(url.origin + url.pathname)
  destination.searchParams.set('openExternalBrowser', '1')
  for (const [key, value] of url.searchParams) {
    if (key === 'openExternalBrowser' || (id && key === 'v')) continue
    destination.searchParams.append(key, value)
  }
  destination.hash = url.hash
  return destination.href
}

export function youtubeVideo(href: string) {
  const url = youtubeUrl(href)
  if (!url) return
  const id = videoId(url)
  if (!id) return

  const offset = url.searchParams.get('t')
  const seconds = offset && /^\d+s?$/.test(offset) ? Number.parseInt(offset, 10) : 0
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor(seconds / 60) % 60
  const remainder = String(seconds % 60).padStart(2, '0')
  const timestamp = seconds > 0 ? `${hours ? `${hours}:${String(minutes).padStart(2, '0')}` : minutes}:${remainder}` : undefined
  return { id, timestamp }
}
