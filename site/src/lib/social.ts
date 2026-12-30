import { akashiAiLab, currentChallenge } from '../data/works'
import { site, type PersonalProfileId } from './site-data'

export type SocialId = PersonalProfileId | 'peatix'

// 代表が決めた表示の優先順。発信の主軸から、イベント告知、つながりのSNSへ並べる。
export const socialOrder = ['youtube', 'standfm', 'note', 'x', 'peatix', 'facebook', 'threads', 'instagram', 'linkedin'] as const satisfies readonly SocialId[]

export interface SocialLink {
  id: SocialId
  label: string
  url: string
  /** 代表本人のアカウント。団体のページ（Peatixのグループ）は含めない。 */
  personal: boolean
}

const rank = (id: SocialId) => socialOrder.indexOf(id)

// URLの正本は site.json（本人のアカウント）と works.ts（Peatixのグループ）に置き、ここでは並べるだけにする。
const personal: SocialLink[] = site.profile.profiles.map(({ id, label, url }) => ({ id, label, url, personal: true }))
const peatixGroups: SocialLink[] = [currentChallenge, akashiAiLab].map(group => ({
  id: 'peatix',
  label: `Peatix（${group.name}）`,
  url: group.groupUrl,
  personal: false,
}))

/** 代表紹介に載せる全件。Peatixは両方のグループを載せる。 */
export const socialLinks = [...personal, ...peatixGroups]
  .map((link, index) => ({ link, index }))
  .sort((a, b) => rank(a.link.id) - rank(b.link.id) || a.index - b.index)
  .map(({ link }) => link)

/** 常時表示の欄とフッターに載せる、サービスごとの1件。PeatixはHyogo AIのグループを代表にする。 */
export const primarySocialLinks = socialOrder.flatMap(id => socialLinks.find(link => link.id === id) ?? [])

if (socialLinks.some(link => rank(link.id) === -1)) {
  throw new Error('SNSの表示順に含まれないIDがあります。')
}
