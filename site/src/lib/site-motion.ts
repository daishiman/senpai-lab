import { initMotion } from './motion-primitives'
import { contentViewportInsets } from './viewport'

export function initSiteMotion() {
  const header = document.querySelector<HTMLElement>('.site-header')
  const dock = document.querySelector<HTMLElement>('.social-dock')

  return initMotion({
    getInsets() {
      const insets = contentViewportInsets(header, dock)
      document.documentElement.style.setProperty('--site-header-height', `${insets.top}px`)
      return insets
    },
    resizeElements: [header, dock].filter(element => element !== null),
  })
}
