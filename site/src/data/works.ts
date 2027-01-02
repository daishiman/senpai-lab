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

type WorkGroup = 'hyogo-ai' | 'akashi-ai-lab' | 'practice'

/** 事例を続けて読む話として見せる項目名。この名前だけで書いた要点は、項目名を文の上に置く。 */
export const changeLabel = '変化'
export const storyLabels = ['困りごと', '取り組み', changeLabel, '学び'] as const
type BriefLabel = typeof storyLabels[number] | '会場' | '回数' | '内容'

interface WorkFields {
  id: string
  category: string
  title: string
  announcementTitle?: string
  articleSlug?: string
  date?: string
  services: string[]
  description?: string
  /** 一覧で見せる要点。descriptionとdetailsに書いた事実だけを、見出しと短い一文の組にする。 */
  brief?: readonly (readonly [label: BriefLabel, text: string])[]
  details?: {
    context: string
    approach: string
    /** 確認した変化だけを書く。動きを付けて強調することがあるため、許可や公開日はoutcomeNoteに分ける。 */
    outcome?: string
    outcomeNote?: string
  }
  references: EvidenceId[]
  photos?: WorkPhoto[]
}

// 分類は公開する説明文から推定せず、実績の性質を独立した属性として保存する。
export type Work = WorkFields & (
  { group: 'practice'; practiceKind: 'company' | 'community' | 'own'; featuredCase?: boolean }
  | { group: Exclude<WorkGroup, 'practice'>; practiceKind?: never }
)
/** いくつもの事例から選ぶ一覧で使う大きな分類。詳しいページでは、事例ごとの category を見せる。 */
export const practiceLabels = { company: '企業への支援・研修', community: '地域での活動', own: '自社の実践' }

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
    practiceKind: 'company',
    category: '支援実績',
    title: 'AI導入・業務改善支援の実績',
    services: ['ai-adoption'],
    description: 'コンサルティング事業者、店舗、福祉施設、運送会社などへの導入支援に取り組んできました。',
    references: [],
  },
  {
    id: 'minutes-adoption',
    group: 'practice',
    practiceKind: 'company',
    category: '導入支援実績',
    title: '面談・会議の議事録作成をAIで効率化',
    services: ['ai-adoption'],
    brief: [
      ['困りごと', '面談のたびに、担当者が議事録の作成に時間を取られていました。'],
      ['取り組み', '今ある仕組みで使える、議事録作成用のプロンプトを提供しました。'],
      ['変化', '導入先から、作業時間を削減できたとの報告を受けました。'],
    ],
    description: '企業の既存の議事録作成の仕組みに、AIに慣れていない担当者も使いやすい議事録作成用のプロンプトを提供しました。',
    details: {
      context: '企業で複数の面談が行われており、担当者が面談に同席してその都度議事録を作成する業務に時間がかかっていました。',
      approach: '既存の仕組みを活用し、GeminiのGemで議事録作成用のプロンプトを設計・提供しました。AIに慣れていない担当者も同じ手順で作業できるよう整えました。',
      outcome: '導入先から作業時間を削減できたとの報告を受けました。',
      outcomeNote: '実績として紹介する許可をいただき、2026年6月11日のnoteで支援の経緯を紹介しました。',
    },
    references: ['note-minutes-adoption'],
  },
  {
    id: 'dispatch-sheet-digitization',
    group: 'practice',
    practiceKind: 'company',
    category: '業務自動化の開発事例',
    title: '運送会社の手書き配車表をスマートフォンでデータ化',
    featuredCase: true,
    services: ['workflows'],
    brief: [
      ['困りごと', '運送会社で、手書きの配車表を専用システムへ転記していました。'],
      ['取り組み', 'スマートフォンで撮った配車表をデータに変えるツールを開発しました。'],
    ],
    description: '運送会社で手書きの配車表の情報を既存の専用システムへ入力する業務を見直し、スマートフォンの撮影画像をデータに変換するツールを開発しました。',
    details: {
      context: '従来は配車表を手書きで作り、同じ内容を専用システムへ転記した後、管理者が確認していました。',
      approach: '撮影した配車表から情報をデータ化することで、手入力の負担を減らす方法を設計しました。',
    },
    references: [],
  },
  {
    id: 'ai-adoption-design-practice',
    group: 'practice',
    practiceKind: 'company',
    category: '導入支援の設計・振り返り',
    title: '業務のヒアリングから利用後の改善につなげる仕組み',
    featuredCase: true,
    services: ['ai-adoption'],
    brief: [
      ['取り組み', '業務と欲しい成果を聞き取り、要望を改善につなげる手順を整えました。'],
      ['学び', '目に見える成果が出なかった経験から、作る前に目安と条件を確認します。'],
    ],
    articleSlug: 'set-a-finish-line',
    details: {
      context: '過去のAI導入支援で、お客様の業務や欲しい成果を聞き出し、打ち合わせで認識を合わせ、作った仕組みへの要望を改善につなげる手順を整えてきました。現在の業務改善や開発前の認識合わせにも生かしている経験です。独自の開発はAI業務自動化支援でご相談いただけます。',
      approach: '聞き取った情報を共通の書式にまとめ、業務を実行する仕組みづくりに活用します。実際に使う人の声を聞いて、必要な修正点を次の改善に生かすように設計しました。',
      outcome: '導入準備や期待値の認識合わせが足りず、目に見える成果につなげられなかった経験もあります。その振り返りから、構築前に成果の目安や利用に必要な条件を確認することを重視するようになりました。',
    },
    references: ['note-adoption-expectations', 'note-harness-package', 'youtube-prototype'],
  },
  {
    id: 'ai-training-industry-experience',
    group: 'practice',
    practiceKind: 'company',
    category: '研修実績',
    title: 'AI研修の実績',
    featuredCase: true,
    services: ['training'],
    description: '建築業、エンターテインメント業、不動産業、福祉業、製造業などでAI研修を行ってきました。',
    references: [],
  },
  {
    id: 'individual-training',
    group: 'practice',
    practiceKind: 'company',
    category: '登壇・実践活動',
    title: '仕事の疑問を一人ずつ聞くAI研修',
    services: ['training'],
    brief: [
      ['困りごと', '社員によって、AIの利用経験や理解度が違います。'],
      ['取り組み', '2時間の研修で、一人ひとりの仕事の疑問に答えます。'],
    ],
    details: {
      context: '上場企業でプロンプト研修を担当した経験から、社員ごとのAI利用経験や理解度に応じた説明が必要だと学びました。現在のグループ研修では、2時間を一人ひとりの業務に充て、疑問が生じたときに助言を受けられる形で進めています。',
      approach: '各自の実務を進めながら、必要に応じて一人ずつ質問を伺います。その場で実演や操作を行い、他の方への回答も自分の仕事に生かしていただきます。',
    },
    references: ['youtube-training-consultation-format', 'youtube-training-peer-learning', 'youtube-training-demo'],
  },
  {
    id: 'akashi-training-announcements',
    group: 'practice',
    practiceKind: 'community',
    category: '勉強会・地域メディア掲載',
    title: '明石商工会議所でのAI勉強会・質問会',
    services: ['training'],
    brief: [
      ['会場', '明石商工会議所'],
      ['回数', `明石市内で${akashiAiLab.frequency}`],
      ['内容', 'プロンプト・議事録・資料・SNS原稿・作業の自動化'],
    ],
    description: `明石商工会議所でAI勉強会や質問会を開催してきました。明石市内では${akashiAiLab.frequency}継続し、仕事に合うプロンプトの作成、議事録やプレゼン資料づくり、SNS原稿、日々の作業の自動化などをテーマにしています。個人事業主・会社員などの質問に応じ、その場で一緒に試します。2026年2月から7月にかけて、地域メディアの明石じゃーなるにも複数回、開催案内が掲載されました。`,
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
    practiceKind: 'own',
    category: '自身の運用・公開発信',
    title: 'SNS原稿を作る仕組みの見直し',
    services: ['workflows'],
    brief: [
      ['困りごと', 'SNSの投稿で、自分の思いが伝わっていないと指摘を受けました。'],
      ['取り組み', 'AIの下書きを手直しし、直した理由を次の投稿の指示に反映しました。'],
      ['変化', '自分のSNS原稿で、何度も直していた箇所が減りました。'],
    ],
    details: {
      context: 'SNS発信を続ける中で、自分の思いが伝わっていないと指摘を受けたことがきっかけでした。YouTubeで話した内容を文字起こしし、SNS原稿の材料にしました。',
      approach: 'AIに下書きを作ってもらい、自分の言葉で手直ししてから公開します。修正前後の文章を見比べ、直した理由を次の投稿の指示に反映しています。',
      outcome: 'この見直しを続けるうちに、何度も直していた箇所が減りました。交流会での登壇動画では、自分で手直しをしなくても満足できる原稿になるまでに約1年かかったと振り返っています。',
    },
    references: ['youtube-writing-background', 'youtube-writing', 'youtube-use'],
  },
  {
    id: 'minutes-workflow-practice',
    group: 'practice',
    practiceKind: 'own',
    category: '自身の開発・運用',
    title: '会議の記録から議事録の共有までを自動化',
    services: ['workflows'],
    brief: [
      ['取り組み', '会議の記録から議事録を作り、Slackで共有する仕組みを作りました。'],
      ['変化', '自身の運用で、議事録の作成時間と情報共有の負担を減らせました。'],
    ],
    articleSlug: 'ai-harness-design',
    details: {
      context: '自身でGoogle Meetの会議記録を使い、議事録の作成からSlackでの共有までをつなぐ仕組みを構築し、運用しました。',
      approach: '文字起こし、議題の整理、決定事項や担当作業の抽出を段階に分け、必要な情報を次の工程へ渡しました。専門用語の辞書も用意しました。',
      outcome: '自身の運用の振り返りでは、議事録の作成時間や情報共有の負担を減らせたと報告しています。担当者への情報共有や次の作業の把握にも活用しました。',
    },
    references: ['note-minutes-workflow'],
  },
  {
    id: 'ai-evaluation-practice',
    group: 'practice',
    practiceKind: 'own',
    category: '自身の開発・公開検証',
    title: 'AIの成果物を評価基準に沿って確認・改善する仕組み',
    featuredCase: true,
    services: ['workflows'],
    brief: [
      ['取り組み', '自身の開発で、AIの成果物を仕事ごとの基準で検査・修正しました。'],
      ['変化', '品質が高まった試行も、評価が重く進みの遅い試行もありました。'],
      ['学び', '動く試作品を先に作り、確かめながら評価の方法を見直します。'],
    ],
    articleSlug: 'review-an-ai-workflow',
    details: {
      context: 'Claude Codeでの自身の開発で、仕事ごとの評価基準を定め、AIの成果物を検査し、修正した結果を再評価する工程を組み込みました。',
      approach: '必須項目、数値や形式、処理が正しく動くかはプログラムで確認し、目的への適合や文章の内容はAIによる評価を活用しました。基準を満たさない場合の修正・再評価と、仕事に応じた評価基準の生成も試しました。',
      outcome: '7月の試行では品質が高まったと振り返りました。一方、別の試行では評価工程が重く、1日の進捗は約3割でした。その経験から、動く試作品を先に作り、実際に確かめて評価の方法を見直す方針を示しました。',
    },
    references: ['youtube-quality-feedback', 'youtube-quality-programmatic-check', 'note-harness-evaluation', 'note-harness-overevaluation'],
  },
  {
    id: 'ai-task-workflow-practice',
    group: 'practice',
    practiceKind: 'own',
    category: '自身の開発・公開検証',
    title: '複数の作業を順序立てて進めるAIの仕組み',
    services: ['workflows'],
    brief: [
      ['取り組み', '作業の仕様と実行結果を記録し、次の作業へつなぐ仕組みを試しました。'],
      ['変化', '自身の試行で、複数の機能を並行して開発できました。'],
      ['学び', 'AIの利用量も増えたため、必要な工程に絞る改善点が見つかりました。'],
    ],
    details: {
      context: '複数の開発作業について、AIへ渡す作業の仕様と実行結果を記録し、後続の作業へ連携する仕組みを試しました。',
      approach: '作業ごとにレポートを作り、次の工程の材料として利用しました。',
      outcome: '試行では複数の機能を並行して開発し、成果物を確認しました。同時にAIの利用量も増えたため、必要な工程や情報に絞る改善点が見つかりました。',
    },
    references: ['note-task-workflow'],
  },
  {
    id: 'ai-knowledge-practice',
    group: 'practice',
    practiceKind: 'own',
    category: '自身の運用・公開発信',
    title: 'AIが参照するナレッジ情報の矛盾を減らす運用',
    services: ['workflows'],
    brief: [
      ['困りごと', '情報や指示が食い違い、AIから意図した回答を得にくくなりました。'],
      ['取り組み', '似た情報を足すとき、既存の情報との食い違いを確認しました。'],
      ['変化', '自身の運用で、意図した回答を得やすくなりました。'],
    ],
    details: {
      context: '蓄積した情報やAIへの指示に食い違いがあると、意図した回答を得にくくなる経験から、自身のナレッジの更新方法を見直しました。',
      approach: '内容が似た情報を追加する際、既存の情報との食い違いを確認して、現在使うべき情報を整理する運用にしました。',
      outcome: '自身の振り返りでは、矛盾を減らすことで意図した回答を得やすくなったと報告しています。情報の正確性を保ちながら、利用する業務に応じた更新方法を考えています。',
    },
    references: ['note-knowledge-consistency', 'note-harness-overevaluation'],
  },
]

// 自社の開発・活用例を用途別に追加できる一覧。企業への導入実績は works の個別事例として記録する。
export const practiceCapabilities = [
  {
    id: 'business-apps',
    title: '業務アプリ・社内の課題解決ツール',
    examples: [
      '入力・確認・情報共有など、個別の業務に合わせたオリジナルアプリの開発や試作',
      '手作業や既存の業務ツールを使うときの困りごとを整理し、解決に必要な機能や手順を考える仕組み',
    ],
    consultation: '紙やExcelで行う業務を、自社の仕事に合ったアプリで進めたい。',
    related: [],
  },
  {
    id: 'documents-and-presentations',
    title: '書類・資料・プレゼンテーションの作成',
    examples: [
      '目的や読み手、元の情報に応じた説明資料・プレゼン資料・レポートの作成を助けるツール',
      'ヒアリングから業務システムの要件・仕様・画面イメージを整理し、打ち合わせ資料にまとめる仕組み',
      '手順書・導入ガイドや、既存のひな形を使った書類の下書きを作成する仕組み',
    ],
    consultation: '打ち合わせ資料や報告書を、同じ形式で作れるようにしたい。',
    related: [],
  },
  {
    id: 'information-and-tasks',
    title: '情報整理・タスク管理・会計ソフトの活用',
    examples: [
      'スクリーンショットの文字情報を読み取り、対応が必要な内容をタスクとして整理する仕組み',
      '会議の記録から決定事項や次の行動を整理し、共有につなげる自動化',
      '自身の会計ソフトや日々の業務情報を整理し、必要な情報を管理する仕組みの検討',
    ],
    consultation: '会議やチャット、画像に散らばった情報を整理して、次の作業につなげたい。',
    related: ['minutes-workflow-practice'],
  },
  {
    id: 'publishing-workflow',
    title: 'SNS投稿・コンテンツ制作の自動化',
    examples: [
      '自身のYouTubeの文字起こしを元にSNS向けの原稿を作成する仕組み',
      '投稿作業の自動化、原稿の手直し理由の蓄積と次の発信への反映',
    ],
    consultation: '発信内容を複数のSNS向けに整え、繰り返す投稿作業を効率化したい。',
    related: ['sns-writing'],
  },
  {
    id: 'skills-and-plugins',
    title: 'AIスキル・プラグインの開発と自動生成',
    examples: [
      '繰り返す仕事の手順や判断基準をAIが再利用できるスキルとして作成し、自動生成・更新するツール',
      '複数の機能やスキルを組み合わせたオリジナルのプラグインの開発・品質検査',
      '開発作業の計画、仕様の整理、進行管理、AIの成果物の検証と修正をつなぐ仕組み',
    ],
    consultation: '社内独自の作業手順をAIのスキルにまとめ、複数の担当者が使えるようにしたい。',
    related: ['ai-evaluation-practice', 'ai-task-workflow-practice', 'ai-knowledge-practice'],
  },
  {
    id: 'goal-and-action-management',
    title: '目標設定・行動管理・学びの活用',
    examples: [
      '目標や目的を整理し、日々のタスクや実行したことの振り返りにつなげる自分用の仕組み',
      '尊敬する経営者や先輩から受けた助言、動画で学んだことをナレッジとして整理し、次の行動や改善に活用する取り組み',
    ],
    consultation: '目標や学んだ内容を、日々のタスク管理や振り返りにつなげたい。',
    related: [],
  },
] satisfies { id: string; title: string; examples: string[]; consultation: string; related: string[] }[]

export function workById(id: string) {
  const work = works.find(item => item.id === id)
  if (!work) throw new Error(`活動「${id}」が見つかりません。`)
  return work
}

export function workPath(input: string | Work) {
  const work = typeof input === 'string' ? workById(input) : input
  return `/works/${work.group}/#${work.id}`
}

const serviceSlugs = new Set(site.services.map(service => service.slug))
for (const work of works) {
  const unknownService = work.services.find(slug => !serviceSlugs.has(slug))
  if (unknownService !== undefined) {
    throw new Error(`活動「${work.id}」が未定義のサービス「${unknownService}」を参照しています。`)
  }
}
