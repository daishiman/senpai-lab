export function suggestFaqIds(
  candidates: readonly string[],
  opened: readonly string[],
  trail: readonly string[],
  neighbors: ReadonlyMap<string, readonly string[]>,
  hits: ReadonlySet<string>,
): string[] {
  const current = trail[trail.length - 1] ?? opened[0]
  const excluded = new Set([...opened, ...trail])
  const unread = [...new Set(candidates)].filter(id => !excluded.has(id))
  if (unread.length <= 1) return unread

  const [previous, earlier] = opened.filter(id => id !== current)
  const recent = new Set(neighbors.get(previous) ?? [])
  // 直前の話題と重なる未読候補がなければ、古い話題を持ち込まない。
  const older = new Set(unread.some(id => recent.has(id)) ? neighbors.get(earlier) : [])

  // 未読の先頭は固定。検索一致で3位分、直前・その前との共通性で2位分・1位分優先する。
  // 同点では現在の質問の関連順を保ち、同じ候補への加点は一度ずつに限る。
  const ranked = unread.slice(1).map((id, index) => ({
    id,
    rank: index - (hits.has(id) ? 3 : 0) - (recent.has(id) ? 2 : 0) - (older.has(id) ? 1 : 0),
  }))
  ranked.sort((a, b) => a.rank - b.rank)
  return [unread[0], ...ranked.slice(0, 2).map(item => item.id)]
}
