import { workPath, works } from './works'

export const news = works.flatMap(work => {
  if (!work.announcementTitle || !work.date) return []
  return [{
    date: work.date,
    title: work.announcementTitle,
    summary: work.description,
    href: workPath(work.id),
  }]
}).sort((a, b) => b.date.localeCompare(a.date))
