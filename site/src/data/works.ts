import type { EvidenceId } from './evidence'
import { site } from '../lib/site-data'

export interface WorkPhoto {
  src: string
  smallSrc: string
  alt: string
  width: number
  height: number
  caption?: string
}

export type WorkGroup = 'hyogo-ai' | 'akashi-ai-lab' | 'practice'

export interface Work {
  id: string
  group: WorkGroup
  category: string
  title: string
  announcementTitle?: string
  date?: string
  services: string[]
  description?: string
  details?: {
    context: string
    approach: string
    outcome?: string
  }
  references: EvidenceId[]
  photos?: WorkPhoto[]
}

export const hyogoTalkPhoto: WorkPhoto = {
  src: '/images/hyogo-ai-talk.webp',
  smallSrc: '/images/hyogo-ai-talk-640.webp',
  alt: 'ウィズあかしで、万壽本大嗣がスライドを使って事業のAI活用を紹介している様子',
  width: 1280,
  height: 960,
  caption: '事業でのAI活用を紹介した登壇の様子',
}

export const currentChallenge = {
  title: 'AIの疑問を、気軽に聞ける場を広げる',
  targetParticipants: 120,
  introduction: 'Hyogo AIでは、AIを使っていて迷ったことを持ち寄り、近くの人に聞ける場をつくっています。',
  reflection: 'これまでの交流会で分かったことを次の企画に生かしながら、YouTubeでも毎日、自分が試したことや迷ったことを発信しています。',
  references: ['note-hyogo-challenge', 'akashi-event'] satisfies EvidenceId[],
}

export const workPageLinks = [
  { href: '/works/hyogo-ai/', label: '兵庫AI（Hyogo AI）' },
  { href: '/works/akashi-ai-lab/', label: '明石AIラボ' },
  { href: '/works/practice/', label: '仕事に関する取り組み' },
]

export const challengePath = '/works/hyogo-ai/#current-challenge'

export const works: Work[] = [
  {
    id: 'akashi-ai-meetup',
    group: 'hyogo-ai',
    category: '登壇・交流会',
    title: '明石の「Hyogo AI vol.1」で登壇',
    announcementTitle: '明石の「Hyogo AI vol.1」で登壇しました',
    date: '2026-12-06',
    services: ['ai-adoption'],
    description: 'ウィズあかしでのAI交流会で、仕事の疑問を一人ずつ聞く研修、AIを使った仕組みづくり、アプリ開発の取り組みを紹介しました。実践例を聞き、登壇者や参加者と直接話せる交流の場でした。',
    references: ['youtube-event', 'x-event-photo', 'akashi-event', 'youtube-event-recap'],
    photos: [
      hyogoTalkPhoto,
      {
        src: '/images/hyogo-ai-group.webp',
        smallSrc: '/images/hyogo-ai-group-640.webp',
        alt: 'ウィズあかしの会場で、交流会の参加者と運営メンバーが並んだ集合写真',
        width: 1280,
        height: 960,
        caption: '交流会の集合写真',
      },
    ],
  },
  {
    id: 'claude-code-study',
    group: 'akashi-ai-lab',
    category: '勉強会',
    title: 'AIに作業を分担させる勉強会',
    announcementTitle: '勉強会でAIに作業を分担させる方法を紹介しました',
    date: '2026-10-30',
    services: ['training'],
    description: 'Claude CodeというAIツールの勉強会で、AIに作業を分担させる方法を紹介しました。役割を決めて個別の作業を任せる仕組みを、サブエージェントと呼びます。',
    references: [],
    photos: [
      {
        src: '/images/claude-code-study.webp',
        smallSrc: '/images/claude-code-study-640.webp',
        alt: '万壽本大嗣が「自分のサブエージェントをつくる」という資料を使って説明している様子',
        width: 1024,
        height: 768,
        caption: 'AIに作業を分担させる方法を紹介',
      },
    ],
  },
  {
    id: 'individual-training',
    group: 'practice',
    category: '登壇で紹介した取り組み',
    title: '仕事の疑問を一人ずつ聞くAI研修',
    services: ['training'],
    details: {
      context: 'グループでAIを学ぶ場で、参加者それぞれの仕事に関する疑問を取り上げる研修を紹介しました。',
      approach: '一人ずつ質問を伺い、質問の内容に合わせて実演や参加者本人による操作を行う進め方を説明しました。',
    },
    references: ['youtube-training', 'youtube-training-demo'],
  },
  {
    id: 'in-house-development',
    group: 'practice',
    category: '登壇で紹介した取り組み',
    title: '社内でアプリを作るための支援',
    services: ['ai-adoption'],
    details: {
      context: '自社のメンバーで業務に使うアプリを開発したい場合の支援について紹介しました。',
      approach: '開発用のキットを使い、担当メンバーと一緒に作りながら進める方法を登壇で説明しました。',
    },
    references: ['youtube-in-house'],
  },
  {
    id: 'sns-writing',
    group: 'practice',
    category: '自身の運用・公開発信',
    title: 'SNS原稿を作る仕組みの見直し',
    services: ['workflows'],
    details: {
      context: '毎日のSNS発信で、自分の思いが伝わっていないと指摘を受けたことがきっかけでした。自分がYouTubeで話した内容を文字起こしし、SNS原稿の材料にする方法を公開動画で紹介しました。',
      approach: 'AIの下書きを本人が読み、自分の言葉で手直しして公開します。直す前と後の違い、その理由を分析し、次の投稿の指示に反映しています。',
      outcome: '公開動画では、この見直しを続けるうちに繰り返し修正していた箇所が減ったと話しています。',
    },
    references: ['youtube-writing', 'youtube-use'],
  },
]

export function workPath(id: string) {
  const work = works.find(item => item.id === id)
  if (!work) throw new Error(`活動「${id}」が見つかりません。`)
  return `/works/${work.group}/#${work.id}`
}

const serviceSlugs = new Set(site.services.map(service => service.slug))
for (const work of works) {
  const unknownService = work.services.find(slug => !serviceSlugs.has(slug))
  if (unknownService !== undefined) {
    throw new Error(`活動「${work.id}」が未定義のサービス「${unknownService}」を参照しています。`)
  }
}
