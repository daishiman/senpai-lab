import type { EvidenceId } from './evidence'
import { canonicalUrl, person, site } from '../lib/site-data'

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
  alt: 'ウィズあかしで開催したHyogo AIの交流会で、万壽本大嗣が事業のAI活用を紹介している様子',
  width: 1280,
  height: 960,
  caption: '主催したHyogo AIの交流会で事業のAI活用を紹介した様子',
}

export const currentChallenge = {
  name: 'Hyogo AI',
  alternateNames: ['兵庫AI', '兵庫 AI'],
  title: 'AIの疑問を、気軽に聞ける場を広げる',
  targetParticipants: 120,
  introduction: '2026年10月に万壽本大嗣が仲間と立ち上げた、兵庫のAI交流コミュニティです。明石で、仕事でAIを使う人も、これから学ぶ人も、疑問や実践を持ち寄れる場を目指しています。',
  frequency: '約3か月に1回',
  attendance: 44,
  organizers: 4,
  groupUrl: 'https://hyogo-ai.peatix.com/',
  articleSlug: 'hyogo-ai-community',
  reflection: '参加者の声を次の開催に生かし、質問や情報交換ができる地域の場を育てていきます。',
  references: ['note-hyogo-origin', 'youtube-event-feedback'] satisfies EvidenceId[],
}

export const akashiAiLab = {
  name: '明石AIラボ',
  introduction: '兵庫県明石市で、AIの使い方を学び、自分の仕事や身近な課題を題材に手を動かす勉強会を開いています。',
  frequency: '月2回ほど',
  groupUrl: 'https://akashi-ai-lab.peatix.com/',
  formats: [
    {
      title: 'AI活用の質問会',
      description: 'AIの始め方、指示の出し方、料金や仕事を任せる範囲など、参加者の疑問に画面を見せながら答えます。他の方の質問からも自分の仕事に役立つ考え方を学べます。',
    },
    {
      title: 'Claude Codeなどの実践勉強会',
      description: '自分の仕事や作りたいものを題材に、AIへの頼み方を試し、結果を確かめて手直しします。各自で作業しながら、行き詰まったところを相談できる回もあります。',
    },
  ],
  topics: [
    '狙った答えになるように、AIへの頼み方を見直す',
    'うまくいった会話を、毎回使える仕事の手順にまとめる',
    '役割を分けてAIに複数の作業を任せる',
    '自分の題材で試作し、結果を見て改善する',
  ],
}

export const hyogoAiPath = '/works/hyogo-ai/'
export const hyogoAiLabel = `${currentChallenge.name}（${currentChallenge.alternateNames[0]}）`
export const hyogoAiEntity = {
  '@type': 'Organization',
  '@id': canonicalUrl(`${hyogoAiPath}#community`),
  name: currentChallenge.name,
  alternateName: currentChallenge.alternateNames,
  url: canonicalUrl(hyogoAiPath),
  sameAs: [currentChallenge.groupUrl],
  description: currentChallenge.introduction,
  founder: { '@type': person['@type'], '@id': person['@id'], name: person.name },
}

export const workPageLinks = [
  { href: hyogoAiPath, label: hyogoAiLabel },
  { href: '/works/akashi-ai-lab/', label: '明石AIラボ' },
  { href: '/works/practice/', label: '仕事に関する取り組み' },
]

export const challengePath = `${hyogoAiPath}#current-challenge`

export const works: Work[] = [
  {
    id: 'akashi-ai-meetup',
    group: 'hyogo-ai',
    category: '主催イベント',
    title: '明石で「Hyogo AI vol.1」を主催',
    announcementTitle: `${hyogoAiLabel}を立ち上げ、明石で第1回のAI交流会を開催しました`,
    date: '2026-12-06',
    services: ['ai-adoption'],
    description: 'ウィズあかしで、AIの仕事での活用事例を聞き、参加者同士で質問・情報交換ができる第1回交流会を主催しました。運営4名を含む44名が参加しました。',
    references: ['peatix-hyogo-vol1', 'youtube-event', 'x-event-photo', 'akashi-event', 'youtube-event-recap'],
    photos: [
      hyogoTalkPhoto,
      {
        src: '/images/hyogo-ai-group.webp',
        smallSrc: '/images/hyogo-ai-group-640.webp',
        alt: 'ウィズあかしで開催したHyogo AIの交流会で、参加者と運営メンバーが並んだ集合写真',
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
    description: 'Claude Codeの勉強会で、役割を決めてAIに個別の作業を任せる「サブエージェント」を紹介しました。',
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
      context: 'グループ研修で、参加者自身の業務に関する疑問を題材にする方法を紹介しました。',
      approach: '一人ずつ質問を伺い、実演や参加者本人の操作を交えて進めます。',
    },
    references: ['youtube-training', 'youtube-training-demo'],
  },
  {
    id: 'akashi-training-announcements',
    group: 'practice',
    category: '地域メディアの開催告知',
    title: '明石商工会議所で案内されたAI勉強会・質問会',
    services: ['training'],
    description: '明石じゃーなるには、万壽本大嗣による2026年5月16日の体験型勉強会と6月13日のAI質問会の開催案内が掲載されています。AIへの指示や文章生成に関する質問を扱う公開の勉強会です。法人研修の提供内容と開催条件は、サービスページでご案内しています。',
    references: ['akashi-workshop-may', 'akashi-workshop'],
  },
  {
    id: 'in-house-development',
    group: 'practice',
    category: '登壇で紹介した取り組み',
    title: '社内でアプリを作るための支援',
    services: ['ai-adoption'],
    details: {
      context: '業務用アプリを自社のメンバーで開発する支援を紹介しました。',
      approach: '開発用キットを使い、担当メンバーと一緒に作る進め方です。',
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
      context: '自分の動画から作成したSNS原稿を見直す方法を公開しました。',
      approach: '修正した箇所と理由を、次の投稿に使うAIへの指示に反映します。',
    },
    references: ['youtube-writing', 'youtube-use'],
  },
  {
    id: 'ai-evaluation-practice',
    group: 'practice',
    category: '自身の開発・公開検証',
    title: 'Claude Codeで成果物を評価する仕組みを試した記録',
    services: ['workflows'],
    details: {
      context: '2026年7月4日の本人記事で、Claude Codeを使う仕組みづくりの中で、AIの成果物を評価して修正する工程を組み込んだ試行を紹介しました。',
      approach: '決められた形式など自動で確かめられる項目と、目的に合っているかなど内容の評価を分けました。評価を増やせばよいと考えず、仕事の完了条件と検証にかかる負担の両方を確認します。',
      outcome: '2026年8月27日の本人記事では、別の仕組みを作る試行で評価工程が重く、1日で進捗が約3割だったと報告しました。品質や効果はその時点で未確認で、動く試作品を先に作って確かめる進め方へ見直した記録です。',
    },
    references: ['note-harness-evaluation', 'note-harness-overevaluation'],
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
