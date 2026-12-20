/** 固定ヘッダーと下端のSNS帯で隠れる、本文の上下の領域を測る。 */
export function contentViewportInsets(header: HTMLElement | null, dock: HTMLElement | null) {
  const rect = dock?.getBoundingClientRect()
  return {
    top: header?.offsetHeight ?? 0,
    bottom: rect && rect.width > rect.height ? Math.max(0, Math.round(innerHeight - rect.top)) : 0,
  }
}
