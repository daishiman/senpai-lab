import type { EvidenceId } from './evidence'
import weeklyReadings from './weekly-readings.json'
import { currentChallenge, hyogoAiLabel, hyogoAiPath } from './works'

const baseArticles: Article[] = [
  {
    slug: 'hyogo-ai-community',
    draftedOn: '2026-12-19',
    topic: `地域活動・${hyogoAiLabel}`,
    title: `${hyogoAiLabel}を立ち上げ、AIの疑問を相談できる場を育てたい`,
    description: `明石でAI交流会を主催する${hyogoAiLabel}。立ち上げた理由、初回の交流会で得た気づき、兵庫でこれから育てたい学びの場について。`,
    sections: [
      {
        title: 'AIを学べる仲間がいたから、仕事につながった',
        outlineTitle: '立ち上げた理由',
        paragraphs: [
          '私自身、AIを学び始めた頃、疑問を相談できる人や、一緒に使い方を考える仲間がいました。情報交換や実践を重ねたことが、現在のAI活用支援につながっています。',
          `同じように、兵庫でも、仕事で迷ったときに身近な人へ質問できる場をつくりたい。そう考え、2026年10月に仲間と${hyogoAiLabel}を立ち上げました。`,
        ],
      },
      {
        title: '明石で第1回の交流会を開催',
        outlineTitle: '第1回の開催',
        paragraphs: [
          `2026年12月6日、ウィズあかしで「Hyogo AI vol.1」を主催しました。仕事でのAI活用例を共有するトークと、軽食を囲んだ交流を組み合わせ、参加者同士や登壇者と直接話せる機会を設けました。`,
          `定員${currentChallenge.targetParticipants}人の会場での初挑戦でした。当日は運営${currentChallenge.organizers}名を含む${currentChallenge.attendance}名が集まりました。開催後の動画では、人に会って声をかけることの大切さや、次の企画に向けた改善点を振り返っています。`,
        ],
      },
      {
        title: '次は、もっと多くの方と一緒に学ぶ',
        outlineTitle: '今後の開催',
        paragraphs: [
          `これからも${currentChallenge.frequency}を目安に、大きなAI交流イベントを開催していく予定です。実践例を聞くだけでなく、自分の仕事の疑問も持ち帰った学びも共有できる会を、一緒に育てていきたいと考えています。`,
          `経営者や会社員、個人事業主、AIに興味を持ったばかりの方、学生の方も歓迎します。得意な人も初めての人も、お気軽にご参加ください。開催日や参加方法は${currentChallenge.name}のPeatixでご案内します。`,
        ],
      },
    ],
    references: ['note-hyogo-origin', 'youtube-hyogo-purpose', 'youtube-event-recap', 'youtube-hyogo-outreach', 'youtube-event-feedback', 'peatix-hyogo-vol1', 'akashi-event'],
    relatedLinks: [
      { href: hyogoAiPath, label: `${hyogoAiLabel}の活動・参加方法を見る` },
      { href: currentChallenge.groupUrl, label: '今後の開催情報・参加案内（Peatix）' },
    ],
  },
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
          '2026年7月3日のnoteでも、導入前の設定や運用ルールを決め切れず、目に見える成果を出せなかった経験を振り返りました。そこで、導入を始める前に相手と期待する成果を共有することを課題に挙げています。',
          'その振り返りを生かし、最初に小さな試作品を作り、実物を見ながら完成の基準をそろえる方法を紹介しました。',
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
    references: ['youtube-prototype-background', 'youtube-prototype', 'x-prototype', 'note-adoption-expectations'],
    faq: 'try-a-prototype',
  },
  {
    slug: 'ai-harness-design',
    draftedOn: '2026-12-18',
    topic: '業務の仕組み化',
    service: 'workflows',
    title: 'AIハーネス構築とは？チームで使うAIの仕組みづくり',
    description: 'AIエージェントが業務を進めるための指示、資料、実行手順、評価を組み合わせるAIハーネス構築。議事メモの例と自身の試行から、設計と改善の考え方を紹介します。',
    sections: [
      {
        title: 'AIハーネスの役割と実行の流れ',
        outlineTitle: '入力と実行を設計する',
        paragraphs: [
          'AIハーネスは、AIエージェントが業務を進めるための指示、参照資料、使える機能、実行手順、評価を組み合わせた仕組みです。こうした環境を整えることをAIハーネス構築（ハーネスエンジニアリング）と呼んでいます。',
          '例えば、議事メモを作る仕組みなら、会議の文字起こしを入力とし、議題、決定事項、担当者、次の作業を整理します。完成の基準と情報が欠けたときの扱いを先に決めます。',
        ],
        points: ['入力に必要な会議の文字起こしなどをそろえる。', 'AIが発言を整理し、必要な項目を抜き出す。', '情報がなければ確認が必要と表示し、人が元の発言と照らして確認する。'],
      },
      {
        title: '必要な作業手順や機能をまとめて共有する',
        outlineTitle: '作業手順をまとめる',
        paragraphs: [
          '2026年6月28日のnoteで、個々の作業手順、作業を分担するAI（サブエージェント）、処理を行うプログラム、参考資料を一つのパッケージにまとめる設計を紹介しました。そのように機能をまとめて共有できるものをプラグインと呼んでいます。',
        ],
      },
      {
        title: '成果物を評価して、改善を重ねる',
        outlineTitle: '出力を検証する',
        paragraphs: [
          '2026年7月4日のnoteでは、項目がそろっているかなど機械で確認できる条件と、内容の妥当性などAIで評価する条件を分ける仕組みを紹介しました。業務に使う結果は人も確かめ、修正後は同じ入力で再度検証します。',
          '7月15日のnoteでは、必要な作業を順序に沿って実行し、問題が出たときに追加の対応へつなげる構想を説明しました。',
        ],
      },
      {
        title: '自身の試行から、評価の入れ方を見直す',
        outlineTitle: '自身の試行と改善',
        paragraphs: [
          '2026年8月27日のnoteでは、スライドとレポートを作るための仕組みをAIに任せ、評価と修正を細かい工程ごとに重ねた結果、一日経過しても進捗が約3割だったと振り返りました。',
          'まず動くものを作って使う側が確認し、必要な評価を加える方針を示しました。実際に使う仕事を選び、仕上がりの基準を先にそろえることが、仕組みを改善する出発点になります。',
        ],
      },
    ],
    references: ['note-harness-package', 'note-harness-evaluation', 'note-harness-improvement', 'note-harness-overevaluation'],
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
          '自分のSNS原稿では、YouTubeで話した内容の文字起こしから下書きを作ります。下書きを自分の言葉で直してから公開し、修正前後の差分と理由を次の投稿の指示に反映しています。動画では、繰り返し修正していた箇所が減ったと振り返りました。',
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
  service?: string
  title: string
  description: string
  /** 週次読みもので発信者が一番伝えたいことを一文で示す。手動記事では省略する。 */
  coreMessage?: string
  sections: Array<{ title: string; outlineTitle: string; paragraphs: string[]; points?: string[] }>
  references: EvidenceId[]
  sources?: { id: string; label: string; url: string }[]
  faq?: string
  relatedLinks?: { href: string; label: string }[]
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
if (!articles.some(article => article.slug === currentChallenge.articleSlug)) {
  throw new Error('Hyogo AIの紹介記事が見つかりません。')
}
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
