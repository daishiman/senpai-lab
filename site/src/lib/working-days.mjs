// 内閣府 https://www8.cao.go.jp/chosei/shukujitsu/gaiyou.html
// 振替休日・祝日に挟まれた休日を含む。土日と重なる日を二度引かない。
const holidays = {
  2026: '0101 0112 0211 0223 0320 0429 0503 0504 0505 0506 0720 0811 0921 0922 0923 1012 1103 1123',
  2027: '0101 0111 0211 0223 0321 0322 0429 0503 0504 0505 0719 0811 0920 0923 1011 1103 1123',
}

export function workCalendar(year) {
  // 次年分が未掲載なら、根拠となる年を明示したまま直近の暦を使う。
  const reference = Object.hasOwn(holidays, year) ? year : Math.max(...Object.keys(holidays).map(Number))
  const excluded = new Set(holidays[reference].split(' '))
  let weekdays = 0
  let working = 0
  for (let day = new Date(Date.UTC(reference, 0, 1)); day.getUTCFullYear() === reference; day.setUTCDate(day.getUTCDate()+1)) {
    if (day.getUTCDay() === 0 || day.getUTCDay() === 6) continue
    weekdays++
    const key = day.toISOString().slice(5,10).replace('-', '')
    if (!excluded.has(key)) working++
  }
  return {year:reference, weekdays, working, average:Math.round(working / 12)}
}
