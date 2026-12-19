import type { EvidenceId } from './evidence'
import weeklyReadings from './weekly-readings.json'

const baseArticles: Article[] = [
  {
    slug: 'find-the-first-task',
    draftedOn: '2026-12-17',
    topic: 'AI導入',
    service: 'ai-adoption',
    title: 'AI導入を考えたら、最初にどの業務を聞くか',
    description: 'アプリやツールを選ぶ前に、一日の仕事をたどります。時間や確認の手間が大きい作業から、試す対象を選びます。',
    sections: [
      {
        title: '担当者と一日の流れをたどる',
        outlineTitle: '仕事の流れを聞く',
        paragraphs: [
          '以前、AIの導入支援で「次はどんなアプリを作りますか？」と先に聞いたことがあります。何を作るかに目が向いていたと、Xで振り返りました。',
          '相談では、解決したいことを聞いたうえで、担当者と普段の一日を順にたどります。',
        ],
      },
      {
        title: '日報なら、元の情報から確認までを見る',
        outlineTitle: '日報の作業を見る',
        paragraphs: ['例えば日報づくりでは、担当者が現場のメモを転記し、上長が内容を確認します。どの作業に時間がかかるかを見ます。'],
        points: ['担当者が同じ内容を何度も転記しているか。', '上長が事実や記入漏れを確認するのに時間がかかっているか。'],
      },
      {
        title: '試す方法を一つ選ぶ',
        outlineTitle: '試す方法を選ぶ',
        paragraphs: [
          '登壇では、仕事に合うならExcelや手書きも使えると話しました。',
          '日報の転記が負担なら、今の表のつなぎ方を見直します。自由記述に時間がかかるなら、AIで下書きを作る方法を試せます。普段の作業を一件選び、手直しや確認の時間も含めて比べます。',
        ],
      },
    ],
    references: ['x-discovery', 'youtube-hearing', 'youtube-method'],
    faq: 'before-choosing',
  },
  {
    slug: 'set-a-finish-line',
    draftedOn: '2026-12-17',
    topic: '試作品',
    service: 'workflows',
    title: 'AIの試作品で、どの状態を完成とするか決める',
    description: '試作品を実際に使う人と見て、どこまでできたら仕事で使えるかを確かめます。',
    sections: [
      {
        title: '試作品を見ながら仕上がりを話す',
        outlineTitle: '試作品で話し合う',
        paragraphs: [
          '動画では、提案でできることを広く伝えすぎて、相手が必要とする仕上がりを聞ききれなかった経験を話しました。',
          'その振り返りから紹介したのが、最初に小さな試作品を作り、実物を見ながら完成の基準をそろえる方法です。',
        ],
      },
      {
        title: '完成したと分かる条件を言葉にする',
        outlineTitle: '仕上がりを決める',
        paragraphs: ['議事メモを作る場合は、次のような条件を先に決めておけます。'],
        points: ['議題、決まったこと、担当者、次の作業のうち、必要な項目。', '担当者が未定の場合は、空欄にするか、確認が必要と表示するか。'],
      },
      {
        title: 'いつもの入力と、判断に迷う入力を試す',
        outlineTitle: '入力を変えて試す',
        paragraphs: ['実際に使う人と、性質の違う入力を一件ずつ試します。'],
        points: ['普段の入力では、必要な項目がそろうか。', '情報が一部欠けた入力では、確認が必要な箇所を見分けられるか。'],
      },
      {
        title: '引き渡す手順を試作品に反映する',
        outlineTitle: '確認手順を残す',
        paragraphs: [
          '試した入力、必要な出力、例外の扱い、確認する人を記録します。',
          '次の修正でも同じ例を使うと、最初に決めた条件を満たしたか確かめられます。',
        ],
      },
    ],
    references: ['youtube-prototype-background', 'youtube-prototype', 'x-prototype'],
    faq: 'try-a-prototype',
  },
  {
    slug: 'ai-harness-design',
    draftedOn: '2026-12-18',
    topic: '業務の仕組み化',
    service: 'workflows',
    title: 'チームでAIを使うための仕組みの作り方',
    description: 'AIの指示、必要な情報、実行手順、評価を組み合わせ、チームで使える形に整える考え方を紹介します。',
    sections: [
      {
        title: '入力と実行の流れを設計する',
        outlineTitle: '入力と実行を設計する',
        paragraphs: [
          '例えば議事メモを作る場合、必要な情報や仕上がりの形式を先に決め、情報が欠けていれば追加の確認を行うようにします。担当者による頼み方の違いを吸収することが、チームで使うための設計の一つです。',
          'このように複数の工程をつなぎ、生成AIが業務を進められる環境を構築することを、AIハーネス構築（ハーネスエンジニアリング）と呼んでいます。',
        ],
      },
      {
        title: '必要な作業手順や機能をまとめて共有する',
        outlineTitle: '作業手順をまとめる',
        paragraphs: [
          '公開のnoteで、個々の作業手順、作業を分担するAI、処理を行うプログラム、参考資料をまとめて共有する方法を紹介しました。機能をひとまとめにしたものはプラグインと呼ばれます。',
        ],
      },
      {
        title: '成果物を評価して、改善を重ねる',
        outlineTitle: '出力を検証する',
        paragraphs: [
          '公開のnoteで紹介した評価の仕組みでは、決められた形式の検査など機械で確認できる条件と、AIが内容を評価する条件を分けて考えています。成果物が期待に合っているかを確かめ、修正してから再度検証します。',
          '仕組みを作る過程でも、必要な作業を順序に沿ってつなぎ、問題が出たときの対応や記録を組み込む構想を公開のnoteで説明しました。',
        ],
      },
    ],
    references: ['note-harness-package', 'note-harness-evaluation', 'note-harness-improvement'],
    faq: 'skills-harness-plugins',
  },
  {
    slug: 'review-an-ai-workflow',
    draftedOn: '2026-12-17',
    topic: '運用改善',
    service: 'workflows',
    title: '使い始めたAIの仕組みを、実際の出力で見直す',
    description: '出力に手直しが続くなら、目的や仕上がりが伝わっているか、指示や確認が重なっていないかを見ます。',
    sections: [
      {
        title: '目的と完了条件を見直す',
        outlineTitle: '目的と完了条件',
        paragraphs: [
          '以前は手順を細かく指定していました。今は背景、目的、目標、完了条件を伝える形も使っています。',
          '文章の出力が合わないときは、誰に何を伝え、どんな情報がそろえば使えるのかを見直します。',
        ],
      },
      {
        title: '重複した指示を一箇所へまとめる',
        outlineTitle: '重複した指示',
        paragraphs: ['修正のたびに指示やチェックを足していると、同じ確認が複数の工程に残ることがあります。似た内容を見比べて、必要な条件を一箇所にまとめます。'],
      },
      {
        title: '途中の評価を見直し、最後に完了条件を確かめる',
        outlineTitle: '確認のタイミング',
        paragraphs: [
          'Claude CodeやCodexで使う手順について、途中の評価を減らし、最後に全体を確認する形を動画で検討しました。',
          '試すときは、同じ入力を使い、品質と所要時間を比べて判断します。',
        ],
      },
      {
        title: '修正前後を同じ入力で見比べる',
        outlineTitle: '修正前後の比較',
        paragraphs: [
          '自分のSNS原稿では、話した内容から作った下書きを自分で直し、繰り返す修正の理由を次の指示に反映する方法を動画で紹介しました。',
          '別の作業で試したときは、使った入力と変更点も記録しておくと、何が変化に効いたかを確かめやすくなります。',
        ],
      },
    ],
    references: ['youtube-workflow', 'youtube-writing'],
    faq: 'improve-after-launch',
  },
]

interface Article {
  slug: string
  draftedOn: string
  publishedOn?: string
  updatedOn?: string
  revisedOn?: string
  topic: string
  service: string
  title: string
  description: string
  /** 週次読みもので発信者が一番伝えたいことを一文で示す。手動記事では省略する。 */
  coreMessage?: string
  sections: Array<{ title: string; outlineTitle: string; paragraphs: string[]; points?: string[] }>
  references: EvidenceId[]
  sources?: { id: string; label: string; url: string }[]
  faq: string
}

interface WeeklyReading {
  weekEnd: string
  draftedOn: string
  target: string | null
  slug: string
  title: string
  description: string
  coreMessage?: string
  topic: string
  service: string
  sections: Article['sections']
  sources: NonNullable<Article['sources']>
}

const relatedFaqs: Record<string, string> = {
  'ai-adoption': 'before-choosing',
  workflows: 'skills-harness-plugins',
  training: 'training-format',
}

export const articles = [...baseArticles]
for (const reading of weeklyReadings as WeeklyReading[]) {
  if (reading.target) {
    const existing = articles.find(article => article.slug === reading.target)
    if (!existing || existing.service !== reading.service) throw new Error(`追記先を確認してください: ${reading.target}`)
    existing.sections = [...existing.sections, ...reading.sections]
    existing.sources = [...(existing.sources ?? []), ...reading.sources]
    existing.revisedOn = reading.draftedOn
  } else {
    const faq = relatedFaqs[reading.service]
    if (!faq || articles.some(article => article.slug === reading.slug)) throw new Error(`週次読みものの設定を確認してください: ${reading.slug}`)
    articles.unshift({
      slug: reading.slug, title: reading.title, description: reading.description,
      coreMessage: reading.coreMessage, topic: reading.topic, service: reading.service, draftedOn: reading.draftedOn,
      sections: reading.sections, references: [], sources: reading.sources, faq,
    })
  }
}

export function articlePath(slug: string) {
  return `/articles/${slug}/`
}
