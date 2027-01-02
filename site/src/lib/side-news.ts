import { youtubeVideo } from './youtube.ts'

interface NewsArticle { slug: string; path: string }
interface NewsVideo { url: string }

// 候補は新しいものだけにし、古い記事や動画を「新しい」と見せない。
const recentArticles = 5
const recentVideos = 2
const shownArticles = 3
const shownVideos = 1
/** 本文にこの本数以上の動画があるページでは、右の列に動画を足さない。 */
const enoughVideos = 3

/** 右の列に出す新着を選ぶ。本文で紹介済みのものと、いま見ている記事は出さない。引数は新しい順。 */
export function pickSideNews<A extends NewsArticle, V extends NewsVideo>({ body, currentPath, articles, videos }: {
  body: string
  currentPath: string
  articles: readonly A[]
  videos: readonly V[]
}) {
  const hrefs = [...body.matchAll(/\bhref="([^"]+)"/g)].map(match => match[1].replaceAll('&amp;', '&').replaceAll('&#38;', '&'))
  const linkedPaths = new Set(hrefs.map(href => href.split(/[?#]/)[0]))
  const linkedVideos = new Set(hrefs.flatMap(href => youtubeVideo(href)?.id ?? []))
  return {
    articles: articles.slice(0, recentArticles)
      .filter(({ path }) => path !== currentPath && !linkedPaths.has(path))
      .slice(0, shownArticles),
    videos: linkedVideos.size >= enoughVideos ? [] : videos.slice(0, recentVideos)
      .filter(({ url }) => !linkedVideos.has(youtubeVideo(url)?.id ?? ''))
      .slice(0, shownVideos),
  }
}
