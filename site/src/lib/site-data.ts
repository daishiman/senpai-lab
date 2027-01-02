import { z } from 'astro/zod'
import config from '../data/site.json'
import theme from '../data/theme.json'
import overrides from '../data/seo-overrides.json'
import policies from '../data/policies.json'

const text = z.string().trim().min(1)
export const pageOverrides = z.record(z.string(), z.strictObject({
  title: text.max(65).optional(),
  description: text.max(130).optional(),
  cta: text.max(18).optional(),
  intro: text.max(180).optional(),
  // 既存FAQの回答の末尾へ足す補足。キーは質問のID。
  faq: z.record(z.string(), text.max(360)).optional(),
})).parse(overrides)
const slug = z.string().regex(/^[a-z0-9]+(?:-[a-z0-9]+)*$/)
export const policyPages = z.array(z.strictObject({
  path: z.string().regex(/^\/[a-z0-9]+(?:-[a-z0-9]+)*\/$/),
  title: text,
  description: text,
  titleParts: z.array(text).min(2).optional(),
}).refine(policy => !policy.titleParts || policy.titleParts.join('') === policy.title,
  '運営方針のタイトルと表示用の分割が一致していません。')).min(1).refine(
  items => new Set(items.map(item => item.path)).size === items.length,
  '運営方針のURLが重複しています。',
).parse(policies)
const origin = z.url().refine(value => {
  const parsed = new URL(value)
  return parsed.protocol === 'https:' && value === parsed.origin
}, '末尾スラッシュなしの HTTPS オリジンを指定してください。')
const httpsUrl = z.url({ protocol: /^https$/ })
const lineUrl = httpsUrl.refine(value => {
  const { hostname, pathname } = new URL(value)
  return (hostname === 'lin.ee' && pathname.length > 1)
    || (hostname === 'line.me' && pathname.startsWith('/R/ti/p/'))
}, 'LINE公式アカウントの友だち追加URLを指定してください。')
const formUrl = httpsUrl.refine(value => {
  const { hostname, pathname } = new URL(value)
  return (hostname === 'forms.gle' && pathname.length > 1)
    || (hostname === 'docs.google.com' && /^\/forms\/(?:u\/\d+\/)?d\/(?:e\/)?[^/]+\/viewform\/?$/.test(pathname))
}, 'Googleフォームの回答用URLを指定してください。')

const priceFields = {
  name: text,
  detail: text,
  audience: text.optional(),
  supportExamples: z.array(text).min(1).optional(),
  estimateNote: text.optional(),
  amount: z.number().int().positive(),
  tax: z.literal('exclusive'),
}
const servicePrice = z.discriminatedUnion('unit', [
  z.object({
    ...priceFields,
    unit: z.literal('month'),
    standardMonths: z.number().int().positive(),
    minimumMonths: z.number().int().positive().optional(),
  }),
  z.object({
    ...priceFields,
    unit: z.literal('two-hours'),
    minimumMonths: z.never().optional(),
  }),
  z.object({
    ...priceFields,
    unit: z.literal('project'),
    minimumMonths: z.number().int().positive().optional(),
  }),
])

export type ServicePrice = z.infer<typeof servicePrice>
const workflowKinds = ['trigger', 'process', 'confirm', 'handoff', 'followup'] as const
export type WorkflowKind = typeof workflowKinds[number]

const service = z.object({
  slug,
  concern: text,
  guideDescription: text,
  // 対面で相談できる範囲と、一緒に確かめること。サービスごとに違う文にし、市名の一覧は並べない。
  areaSupport: z.array(text).length(2),
  supportReadings: z.array(slug).refine(ids => new Set(ids).size === ids.length, '支援内容の関連する読みものが重複しています。').default([]),
  comparison: z.object({
    development: z.enum(['開発あり', '開発なし']),
    scope: text,
    outcome: text,
    example: text,
  }).optional(),
  title: text,
  searchName: text,
  headline: text,
  description: text,
  rationale: z.array(text).min(1).optional(),
  supportItems: z.array(z.object({ title: text, description: text })).min(1),
  prices: z.array(servicePrice).min(1).optional(),
  scenarios: z.array(text).min(1),
  example: z.object({ id: slug.optional(), title: text, description: text, readingSlug: slug.optional(), steps: z.array(z.object({ title: text, description: text })).min(2).optional() }).optional(),
  examples: z.array(z.object({ id: slug.optional(), title: text, description: text, readingSlug: slug.optional(), steps: z.array(z.object({kind: z.enum(workflowKinds), text})).min(2).optional() })).optional(),
  additionalExamples: z.array(z.object({ id: slug.optional(), title: text, description: text, readingSlug: slug.optional(), steps: z.array(z.object({ title: text, description: text })).min(2).optional() })).optional(),
  approach: z.array(z.object({ period: text.optional(), title: text, description: z.union([text, z.array(text).min(1)]) })).min(1),
  agreement: z.object({ deliverables: z.union([text, z.array(text).min(1)]), estimate: text, duration: text.optional(), conditions: z.array(text).min(1).optional(), scopeNote: text.optional(), sharedPlanSupport: text.optional(), deliveryNote: text.optional() }),
})
export type Service = z.infer<typeof service>

export const priceUnitLabels = { month: '月', 'two-hours': '2時間', project: '案件' } as const
const yenFormat = new Intl.NumberFormat('ja-JP')

export function formatYen(amount: number) {
  return `${yenFormat.format(amount)}円`
}

export function standardFee(price: Extract<ServicePrice, { unit: 'month' }>) {
  return `標準${price.standardMonths}か月分の支援料は${formatYen(price.amount * price.standardMonths)}（税抜）です。`
}

export function sharedMinimumMonths(prices: ServicePrice[]) {
  const months = prices[0]?.minimumMonths
  return months && prices.every(price => price.minimumMonths === months) ? months : undefined
}

// 代表本人のアカウントだけを持つ。Peatixはグループ（団体）のページなので works.ts で管理する。
const personalProfileIds = ['youtube', 'standfm', 'note', 'x', 'facebook', 'threads', 'instagram', 'linkedin'] as const
export type PersonalProfileId = typeof personalProfileIds[number]
const profileHosts: Record<PersonalProfileId, string[]> = {
  youtube: ['www.youtube.com'],
  standfm: ['stand.fm'],
  note: ['note.com'],
  x: ['x.com'],
  facebook: ['www.facebook.com'],
  threads: ['www.threads.com'],
  instagram: ['www.instagram.com'],
  linkedin: ['www.linkedin.com'],
}

const configuredOrigin = import.meta.env.SITE ? new URL(import.meta.env.SITE).origin : null

export const site = z.object({
  brand: text,
  // 検索結果のサイト名としてGoogleへ伝える名前。画面と題名の表記は brand を使う。
  searchName: text,
  workflowPrinciple: text,
  preview: z.boolean(),
  origin: origin.nullable(),
  profile: z.object({
    name: text,
    reading: text,
    description: text,
    // 公開する所在地は市まで。番地・郵便番号・建物名は項目として受け付けない。
    location: z.strictObject({ region: text, locality: z.string().regex(/^[^\s\d]+市$/) }),
    serviceArea: text.nullable(),
    serviceAreas: z.array(z.object({
      title: text,
      places: z.array(z.object({ name: text, type: z.enum(['City', 'AdministrativeArea', 'Country']), area: text })).min(1),
      description: text,
    })).length(2),
    activity: text,
    affiliations: z.array(z.object({
      name: text,
      alternateName: text.optional(),
      url: httpsUrl,
    })),
    profiles: z.array(z.object({
      id: z.enum(personalProfileIds),
      label: text,
      url: z.url({ protocol: /^https$/ }),
    }).refine(
      // 取り違えを防ぐため、各IDのURLはそのサービスの公式ドメインに限る。
      ({ id, url }) => profileHosts[id].includes(new URL(url).hostname),
      'SNSのIDとURLのドメインが一致していません。',
    )).refine(
      items => new Set(items.map(item => item.id)).size === items.length,
      '外部発信のIDが重複しています。',
    ),
  }),
  mainService: slug,
  toolPolicy: z.object({ statement: text, usageFeeNote: text, tools: z.array(text).min(1) }),
  operationSupport: z.object({
    amount: z.number().int().positive(),
    available: text,
    cycle: text,
    included: text,
    extra: text,
    end: text,
  }),
  services: z.array(service).min(1).refine(
    items => new Set(items.map(item => item.slug)).size === items.length,
    'サービスのURLが重複しています。',
  ),
  contact: z.object({
    label: text,
    initialConsultation: text,
    meeting: text,
    schedule: z.object({ candidateInstruction: text, locationInstruction: text }),
    lineUrl: lineUrl.nullable(),
    formUrl: formUrl.nullable(),
    preparation: z.array(text).min(1),
  }),
}).parse({ ...config, origin: configuredOrigin, preview: !configuredOrigin })

if (!site.preview && (!site.origin || !site.contact.formUrl)) {
  throw new Error('公開設定では本番オリジンとGoogleフォームを指定してください。')
}

const configuredMainService = site.services.find(item => item.slug === site.mainService)
if (!configuredMainService) {
  throw new Error('主力サービスは services に含まれるスラッグを指定してください。')
}
export const mainService = configuredMainService
export const servicesInDisplayOrder = [mainService, ...site.services.filter(item => item.slug !== mainService.slug)]

const configuredMeasurementId = import.meta.env.GA4_MEASUREMENT_ID
export const analyticsId = !site.preview && configuredMeasurementId
  ? z.string().regex(/^G-[A-Z0-9]+$/, 'GA4の測定IDは G- から始まります。').parse(configuredMeasurementId)
  : undefined

const color = z.string().regex(/^#[0-9a-f]{6}$/i)
// 一覧にない色を黙って捨てると、ボタンや題名が無色になっても気づけない。theme.jsonとの食い違いはビルドを止める。
export const palette = z.strictObject({
  page: color,
  surface: color,
  surfaceAlt: color,
  wash: color,
  deep: color,
  text: color,
  muted: color,
  accent: color,
  accentHover: color,
  accentText: color,
  border: color,
  chartContext: color,
  warning: color,
  serious: color,
  danger: color,
}).parse(theme)

export const operationSummary = `${site.operationSupport.available}月額の目安は${formatYen(site.operationSupport.amount)}（税抜）です。${site.operationSupport.cycle}`

export function servicePath(slug: string) {
  return `/services/${slug}/`
}

const dateFormat = new Intl.DateTimeFormat('ja-JP', { dateStyle: 'long', timeZone: 'Asia/Tokyo' })

export function formatSiteDate(date: string) {
  return dateFormat.format(new Date(date))
}

export function canonicalUrl(path: string) {
  return !site.preview && site.origin ? new URL(path, site.origin).href : undefined
}

export const aboutPages = {
  overview: { url: '/about/', label: '事業概要' },
  approach: { url: '/about/approach/', label: '支援方針' },
  representative: { url: '/about/profile/', label: '代表紹介' },
} as const

export const profilePhoto = {
  src: '/images/manjumoto-sns-profile-768.webp',
  width: 768,
  height: 768,
  alt: `${site.profile.name}のプロフィール写真`,
}

export const locationLabel = `${site.profile.location.region}${site.profile.location.locality}`

// 対面相談・支援の案内で使う地域の書き方。題名と見出しはこの言葉にそろえる（scripts/region-names.test.mjs が確かめる）。
// 活動・実績の記録には使わず、実際に行った場所を書く。
export const visitRegion = '明石・神戸など兵庫県'

// 市名の一覧を載せるのは、トップの対応エリアと問い合わせの2か所だけにする。ほかのページからはリンクで案内する。
// 対面は選べる方法として案内し、「伺います」と約束する書き方はしない。
export const [workplaceVisit, onlineConsultation] = site.profile.serviceAreas
const visitRequest = 'ご希望の場所と日時をもとに、移動時間を確認して日程を調整します。'
export const otherVisitAreas = `ほかの地域で対面をご希望の場合もご相談ください。${visitRequest}`
// 移動に時間がかかる市は主な地域に並べず、日程を調整する地域として名前を残す。
export const arrangedVisitAreas = `伊丹市など、ここにない地域で対面をご希望の場合もご相談ください。${visitRequest}`

// 対面で相談できる地域とオンライン相談の範囲を、画面と同じ設定から構造化データへ出力する。
export const areasServed = site.profile.serviceAreas.flatMap(area =>
  area.places.map(place => ({ '@type': place.type, name: place.area })),
)

// 屋号。代表・サービスのどのページから見ても、同じものだと分かるようにする。
export const brand = {
  '@type': 'Brand',
  '@id': canonicalUrl('/#brand'),
  name: site.brand,
  url: canonicalUrl('/'),
}

export const person = {
  '@type': 'Person',
  '@id': canonicalUrl('/about/profile/#person'),
  name: site.profile.name,
  alternateName: site.profile.reading,
  jobTitle: `${site.brand}代表`,
  brand,
  url: canonicalUrl('/about/profile/'),
  image: canonicalUrl(profilePhoto.src),
  address: {
    '@type': 'PostalAddress',
    addressCountry: 'JP',
    addressRegion: site.profile.location.region,
    addressLocality: site.profile.location.locality,
  },
  memberOf: site.profile.affiliations.map(affiliation => ({ '@type': 'Organization', ...affiliation })),
  sameAs: site.profile.profiles.map(profile => profile.url),
}

// サービスの提供者として参照するときの、代表の要約。
export const serviceProvider = { '@type': person['@type'], '@id': person['@id'], name: person.name, url: person.url, address: person.address }
