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
  articleSlug?: string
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
  firstEventCapacity: 120,
  introduction: `2026年10月に${site.profile.name.replace(/\s/g, '')}（${site.profile.reading}）が仲間と立ち上げた、兵庫のAI交流コミュニティです。明石で、仕事でAIを使う人も、これから学ぶ人も、疑問や実践を持ち寄れる場を目指しています。`,
  frequency: '約3か月に1回',
  attendance: 44,
  organizers: 4,
  groupUrl: 'https://hyogo-ai.peatix.com/',
  articleSlug: 'hyogo-ai-community',
  reflection: '参加者の声を次の開催に生かし、質問や情報交換ができる地域の場を育てていきます。',
  invitation: 'この挑戦を応援してくださる方、一緒に挑戦したい方からのご連絡をお待ちしています。',
  references: ['note-hyogo-origin', 'youtube-event-feedback'] satisfies EvidenceId[],
}

export const practiceTitle = '支援実績・AI勉強会・実践活動'

export const akashiAiLab = {
  name: '明石AIラボ',
  introduction: '兵庫県明石市で毎月2回ほど、AIの使い方を学び、自分の仕事や身近な題材で手を動かす勉強会を継続して開催しています。親子でAIを使ったゲームづくりにも取り組みました。',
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
    {
      title: '親子でAIゲームづくり',
      description: '親子で一つのゲームを作る回も開催しました。順番にAIへ希望を伝え、遊んで試しながら、機能や使い方を改善しました。',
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
  { href: '/works/practice/', label: practiceTitle },
  { href: '/works/publishing/', label: 'YouTube・noteの発信' },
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
    description: `ウィズあかしで、AIの仕事での活用例を聞き、参加者同士で質問や情報交換をする第1回交流会を主催しました。運営${currentChallenge.organizers}名を含む${currentChallenge.attendance}名が参加しました。`,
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
    id: 'akashi-ai-question-media',
    group: 'akashi-ai-lab',
    category: '地域メディア掲載',
    title: '明石AIラボのAI質問会 No.11 の開催案内掲載',
    date: '2026-11-12',
    services: ['training'],
    description: '2026年11月14日のAI質問会について、地域メディア「はりまっぷ」に開催案内が掲載されました。自分の疑問を質問する枠と、他の参加者への回答から学ぶ枠が案内されています。',
    references: ['harimap-akashi-ai-question'],
  },
  {
    id: 'claude-code-study',
    group: 'akashi-ai-lab',
    category: '勉強会',
    title: '複数の作業をAIに分担させ、自分で試す勉強会',
    announcementTitle: '勉強会で複数の作業をAIに任せる方法を紹介しました',
    date: '2026-10-30',
    services: ['training'],
    description: 'Claude CodeというAIツールを使い、役割を決めて複数の作業をAIに任せる方法を紹介しました。11月7日に公開したnoteでは、参加者が自分の仕組みを作りながら、困ったことをその場で質問する作業会の様子を振り返っています。',
    references: ['note-claude-study'],
    photos: [
      {
        src: '/images/claude-code-study.webp',
        smallSrc: '/images/claude-code-study-640.webp',
        alt: '万壽本大嗣がAIに作業を分担させる方法を資料で説明している様子',
        width: 1024,
        height: 768,
        caption: 'AIに作業を分担させる方法を紹介',
      },
    ],
  },
  {
    id: 'parent-game-workshop',
    group: 'akashi-ai-lab',
    category: '親子向け勉強会',
    title: '親子でAIを使い、ゲームを作って遊ぶ勉強会を開催',
    announcementTitle: '明石のAI勉強会で、親子でゲームづくりに挑戦しました',
    articleSlug: 'parent-child-ai-game-workshop',
    date: '2026-10-17',
    services: ['training'],
    description: '子ども3名と保護者の方に参加いただき、一つのゲームを順番にAIへ指示しながら作りました。実際に遊び、機能やデザインを見直す過程で、伝え方によって結果が変わることを体験していただきました。',
    details: {
      context: '子どものうちからAIに触れ、やりたいことを形にする楽しさを知ってもらいたいと考えて開催した、新しい試みの親子向け勉強会です。',
      approach: '一人がAIにゲームを作ってほしいと伝え、次の参加者が追加したい機能や直したい箇所を伝えます。変更のたびに実際に遊び、次の指示を考えるリレー形式で進めました。',
      outcome: '参加した子どもから、言葉の選び方でゲームの内容が変わることや、希望を言葉にする難しさへの気づきを聞きました。講師自身も、みんなで試して改善する学び方を研修に生かしたいと振り返っています。',
    },
    references: ['x-parent-game-workshop', 'youtube-parent-game-workshop', 'youtube-parent-game-process'],
    photos: [
      {
        src: '/images/parent-game-workshop-play.webp',
        smallSrc: '/images/parent-game-workshop-play-640.webp',
        alt: '親子向けAI勉強会で、画面に映したカーレースゲームを参加者が確認している様子',
        width: 1280,
        height: 960,
        caption: 'AIで作ったゲームを実際に試す様子',
      },
      {
        src: '/images/parent-game-workshop-group.webp',
        smallSrc: '/images/parent-game-workshop-group-640.webp',
        alt: '親子でAIゲームを作る勉強会に参加した方々の集合写真',
        width: 1280,
        height: 960,
        caption: '勉強会の集合写真',
      },
    ],
  },
  {
    id: 'ai-adoption-industry-experience',
    group: 'practice',
    category: '支援実績',
    title: 'AI導入・業務改善支援の実績',
    services: ['ai-adoption'],
    description: 'コンサルティング事業者、店舗、福祉施設、運送会社などへの導入支援に取り組んできました。',
    references: [],
  },
  {
    id: 'ai-training-industry-experience',
    group: 'practice',
    category: '研修実績',
    title: 'AI研修の実績',
    services: ['training'],
    description: '建築業、エンターテインメント業、不動産業、福祉業、製造業などでAI研修を行ってきました。',
    references: [],
  },
  {
    id: 'individual-training',
    group: 'practice',
    category: '登壇・実践活動',
    title: '仕事の疑問を一人ずつ聞くAI研修',
    services: ['training'],
    details: {
      context: 'グループ研修では、2時間を一人ひとりの業務に充て、疑問や困りごとが生じたときに助言を受けられる形で進めています。',
      approach: '各自の実務を進めながら、必要に応じて一人ずつ質問を伺います。その場で実演や操作を行い、他の方への回答も自分の仕事に生かしていただきます。',
    },
    references: ['youtube-training-consultation-format', 'youtube-training-peer-learning', 'youtube-training-demo'],
  },
  {
    id: 'akashi-training-announcements',
    group: 'practice',
    category: '勉強会・地域メディア掲載',
    title: '明石商工会議所でのAI勉強会・質問会',
    services: ['training'],
    description: '明石商工会議所でAI勉強会や質問会を開催してきました。明石市内では毎月2回ほど継続して勉強会を開催しています。自分の仕事に合うプロンプトの作成、業務でのAI活用、SNS原稿づくりの実践などをテーマにしています。2026年2月から7月にかけて、地域メディアの明石じゃーなるにも複数回、開催案内が掲載されました。',
    references: ['akashi-prompt-workshop', 'akashi-workshop-march', 'akashi-workshop-may', 'akashi-workshop', 'akashi-writing-workshop-july'],
    photos: [
      {
        src: '/images/akashi-chamber-ai-study.webp',
        smallSrc: '/images/akashi-chamber-ai-study-640.webp',
        alt: '明石商工会議所でのAI勉強会で、万壽本大嗣が参加者にパソコンを使って説明する様子',
        width: 1280,
        height: 1640,
        caption: '明石商工会議所でのAI勉強会の様子',
      },
    ],
  },
  {
    id: 'sns-writing',
    group: 'practice',
    category: '自身の運用・公開発信',
    title: 'SNS原稿を作る仕組みの見直し',
    services: ['workflows'],
    details: {
      context: 'SNS発信を続ける中で、自分の思いが伝わっていないと指摘を受けたことがきっかけでした。YouTubeで話した内容を文字起こしし、SNS原稿の材料にしました。',
      approach: 'AIに下書きを作ってもらい、自分の言葉で手直ししてから公開します。修正前後の文章を見比べ、直した理由を次の投稿の指示に反映しています。',
      outcome: 'この見直しを続けるうちに、何度も直していた箇所が減りました。交流会での登壇動画では、自分で手直しをしなくても満足できる原稿になるまでに約1年かかったと振り返っています。',
    },
    references: ['youtube-writing-background', 'youtube-writing', 'youtube-use'],
  },
  {
    id: 'ai-evaluation-practice',
    group: 'practice',
    category: '自身の開発・公開検証',
    title: 'Claude Codeで成果物を評価する仕組みを試した記録',
    services: ['workflows'],
    details: {
      context: 'Claude Codeで作る仕組みに、AIの成果物を評価・修正する工程を組み込んで試しました。',
      approach: '決められた形式など自動で確かめられる項目と、目的に合っているかなど内容の評価を分けました。評価を増やせばよいと考えず、仕事の完了条件と検証にかかる負担の両方を確認します。',
      outcome: '別の試行では評価工程が重く、1日の進捗は約3割でした。その振り返りでは、動く試作品を先に作り、実際に確かめてから評価の方法を見直す方針を示しました。',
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
