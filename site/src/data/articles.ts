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
    description: 'AIを入れたいけれど何から始めるか迷ったら、普段の仕事を一件たどります。手間がかかる場面、結果を受け取る人、試した効果を確かめる方法を考えます。',
    sections: [
      {
        title: '担当者と一日の流れをたどる',
        outlineTitle: '仕事の流れを聞く',
        paragraphs: [
          '以前、AIの導入支援で「次はどんなアプリを作りますか？」と先に聞いたことがあります。何を作るかに目が向いていたと、Xで振り返りました。',
          '今は、解決したいことを伺い、担当者と普段の一日を順にたどります。時間がかかる作業や、作ったものを次に受け取る人からも、改善したい場面を探します。',
        ],
      },
      {
        title: '日報なら、現場メモから共有・引き継ぎまでを見る',
        outlineTitle: '日報の作業を見る',
        paragraphs: ['例えば日報づくりでは、担当者が現場のメモを転記し、上長が内容を確認し、関係者に共有します。翌日に対応する仕事があれば、その担当者への引き継ぎまでたどってみます。'],
        points: ['提出する時刻や現場メモを受け取る条件は何か。', '担当者が同じ内容を何度も転記しているか、上長が事実や記入漏れの確認に時間がかかっているか。', '必要な情報や翌日の対応事項が次の担当者に伝わっているか。'],
      },
      {
        title: '試す方法を一つ選ぶ',
        outlineTitle: '試す方法を選ぶ',
        paragraphs: [
          '登壇では、仕事に合うならExcelや手書きも使えると話しました。',
          '日報の転記が負担なら、今の表のつなぎ方を見直します。文章を考えることに時間がかかるなら、AIで下書きを作る方法を試せます。一日分の記録を用い、確認・共有・引き継ぎにかかる時間も含めて今のやり方と比べます。',
          'まずは最近の一件を選び、何がきっかけで仕事が始まり、どんな資料を使い、何を次の人へ渡すかを書き出してみてください。試した結果をもとに、定時の日報作成・共有や翌日の対応事項の通知など、自動化する範囲を考えられます。',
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
    title: 'AIの試作品を、仕事で使えるか確かめる方法',
    description: '実際の担当者が仕事で使える状態を、小さな試作品で確かめます。会議終了から議事録の共有、予定登録、次の仕事の確認までを想定例に、自動化を始めるための基準を考えます。',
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
        paragraphs: ['会議後に議事録を共有する仕組みを試すなら、会議記録がいつ利用できて、何がそろえば次の仕事へ進めるのかを、実際に使う人と決めます。'],
        points: ['議論の結果、決定事項、担当者、期限など、受け取る人が必要とする項目。', '担当者や期限が未定なら、確認待ちとして残す方法。', '共有内容を誰が確かめ、どの条件で関係者に送り、予定や次の仕事を登録するか。'],
      },
      {
        title: 'いつもの入力と、判断に迷う入力を試す',
        outlineTitle: '入力を変えて試す',
        paragraphs: ['普段の会議記録と、担当者や期限が未確定の会議記録などを用意します。メールや予定登録を試す場合は、確認用の宛先・カレンダーを使って動作を見ます。'],
        points: ['決まったことと未決定のことを、元の記録と照らして確認できるか。', '必要な承認が済むまで、送付・登録が保留されるか。', '確定した予定の登録結果が分かり、同じ会議記録で試しても二重登録しないか。', '完了状況と連携する場合は、決めた通知時刻に未完了の作業を確かめられるか。'],
      },
      {
        title: '引き渡す手順を試作品に反映する',
        outlineTitle: '確認手順を残す',
        paragraphs: [
          '試した資料、必要な結果、承認条件、情報や権限が足りない場合の扱い、確認する人を記録します。',
          '次の修正でも同じ例を使えば、決めた条件を満たしたか確かめられます。普段の作業にかかる時間や手直しの内容も残すと、使い続けるか判断する材料になります。',
        ],
      },
    ],
    references: ['youtube-prototype-background', 'youtube-prototype', 'x-prototype', 'note-adoption-expectations'],
    faq: 'try-a-prototype',
  },
  {
    slug: 'ai-harness-design',
    draftedOn: '2026-12-18',
    topic: 'AI業務自動化',
    service: 'workflows',
    title: '会議終了から議事録・メール・予定登録・次の作業までAIでつなぐ',
    description: 'Google Meet後の議事録作成、関係者へのメール、カレンダー登録、未完了時の通知をつなぐ想定例と、自身の試行から、仕事を自動化する際の確認事項を紹介します。',
    sections: [
      {
        title: '会議の終了をきっかけに、次の仕事へつなげる',
        outlineTitle: '会議終了から次の仕事へ',
        paragraphs: [
          '会議が終わった後、記録をまとめて関係者に連絡し、誰が何をするかを整理する作業にも時間がかかります。自動化を考えるなら、この一連の流れを見ていきます。',
          '例えばGoogle Meetで会議を行う場合、文字起こしを利用できる契約・設定を確認し、会議中に有効にします。会議終了後、文字起こしが利用できる状態になった時点をきっかけに、議事録作成を自動で始める仕組みを検討できます。Google公式の資料には、会議終了や文字起こしの生成を知るための機能があります。',
        ],
        points: ['AIが会議の文字起こしから議事録を作り、決定事項・担当者・期限・次回予定を整理する。', '元の記録との照合や事前に決めた確認を行い、承認が必要な内容や宛先を担当者が確認する。', '合意した条件を満たした議事録をGmailなどで関係者に送り、確定した次回予定・期限をGoogleカレンダーや利用中のタスク管理に登録する。', '登録結果と次の仕事の状況を記録する。完了状況を連携できる場合は、期限前や次回会議前に未完了の仕事を確認し、必要に応じて担当者へ通知する。'],
      },
      {
        title: '利用する道具と、人が確認する箇所を決める',
        outlineTitle: '連携先と承認条件',
        paragraphs: [
          '2026年6月28日のnoteでは、依頼する人が欲しいものを聞き、必要な作業手順や資料、使う機能をまとめ、できるだけ扱いやすい形にする方法を紹介しました。',
          '会議の例なら、利用できる文字起こしの機能、閲覧・送付・登録の権限、関係者に共有してよい情報、誰が内容や宛先を承認するかを先に確認します。利用するAIや外部サービスへの連携には、契約や社内の情報管理ルールによる制約もあります。',
          '文字起こしがまだ生成されていない場合は利用可能になるまで待ち、取得できない場合は担当者へ知らせます。未確定の担当者や期限は確認待ちとして残し、必要な権限や承認がそろわない送付・登録は保留します。',
        ],
      },
      {
        title: '実行結果を記録し、期限前に未完了の仕事を確かめる',
        outlineTitle: '実行結果と次の仕事の追跡',
        paragraphs: [
          '2026年7月4日のnoteでは、必要な項目がそろっているかを自動で検査する方法と、内容の妥当性をAIで確かめる方法を分けて考えました。7月15日のnoteでは、作業を順序に沿って進め、問題が出たときに解決する作業へつなげる構想を紹介しています。',
          '会議後の作業では、メールの送付、予定やタスクの登録、それぞれの結果を分けて記録します。失敗や結果が不明の場合は担当者に知らせ、既存の送付・登録記録を照合して必要な工程だけ再処理します。予定の変更や取消があった場合は、登録済みの予定を確認して更新します。',
          'カレンダーの通常のリマインドは指定した時刻に行う通知です。仕事が未完了の場合だけ知らせるには、利用するタスク管理などから完了状況を取得できる必要があります。確認する時刻、通知先、未完了の判定方法を先に決めます。完了済みの仕事や取り消された予定への通知を避け、状況を取得できない場合は確認待ちとして扱います。',
        ],
      },
      {
        title: 'いつもの会議と、判断に迷う会議の両方で試す',
        outlineTitle: '実際の試行と改善',
        paragraphs: [
          '2026年8月27日のnoteでは、スライドとレポートを作るための仕組みをAIに任せ、評価と修正を細かい工程ごとに重ねた結果、一日経過しても進捗が約3割だったと振り返りました。',
          'その経験から、まず一通り動くものを作り、実際に使う側が確かめて改善する方針に変えました。会議後の仕事なら、普段の記録に加え、文字起こしが未生成、期限や宛先が未確定、承認待ち、メール送付や予定登録の失敗、同じ記録での再実行などを想定して試します。',
          '完了状況を連携する場合は、通知直前に仕事が完了したときや、期限・次の会議が変更された場合も確かめます。議事録の修正から共有、予定登録、期限確認にかかった時間や漏れを今の方法と比べて、自動化を進めるか判断します。',
        ],
      },
    ],
    references: ['note-harness-package', 'youtube-company-rules', 'note-harness-evaluation', 'note-harness-improvement', 'note-harness-overevaluation', 'google-meet-events', 'google-meet-artifacts', 'google-gmail-sending', 'google-calendar-events'],
    faq: 'skills-harness-plugins',
  },
  {
    slug: 'review-an-ai-workflow',
    draftedOn: '2026-12-17',
    topic: '運用改善',
    service: 'workflows',
    title: 'AIで仕事を始めた後、手直しが続くときの見直し方',
    description: 'AIに任せても毎回手直しが必要なら、実際の結果を見て原因を探します。自分のSNS原稿を改善した経験と、同じ資料で変更前後を比べる方法を紹介します。',
    sections: [
      {
        title: '目的と完了条件を見直す',
        outlineTitle: '目的と完了条件',
        paragraphs: [
          '以前は手順を細かく指定していました。今は背景、目的、目標、完了条件を伝える形も使っています。',
          '文章の仕上がりが合わないときは、誰に何を伝え、どんな情報がそろえば仕事に使えるのかを見直します。連絡や予定登録も含む仕事なら、いつ処理を始め、どの工程まで進めばよいかも確かめます。',
        ],
      },
      {
        title: '重複した指示を一箇所へまとめる',
        outlineTitle: '重複した指示',
        paragraphs: ['修正のたびに指示や確認を足していると、同じ作業が複数の場所に残ることがあります。例えば報告書の書式を何度も直しているなら、どの指示で書式を決めているかを調べ、必要な条件をまとめます。'],
      },
      {
        title: '途中の評価を見直し、最後に完了条件を確かめる',
        outlineTitle: '確認のタイミング',
        paragraphs: [
          'Claude CodeやCodexで使う手順について、途中の評価を減らし、最後に全体を確認する形を動画で検討しました。',
          '試すときは、同じ資料を使い、必要な条件を満たしたかと作業時間を比べて判断します。',
        ],
      },
      {
        title: '修正前後を同じ入力で見比べる',
        outlineTitle: '修正前後の比較',
        paragraphs: [
          '自分のSNS原稿では、YouTubeで話した内容の文字起こしから下書きを作ります。下書きを自分の言葉で直してから公開し、修正前後の差分と理由を次の投稿の指示に反映しています。動画では、繰り返し修正していた箇所が減ったと振り返りました。',
          '今使っているAIで毎回同じ箇所を直しているなら、元の資料と修正前後の結果を一件残してみてください。どこが繰り返し手間になるかを見て、次に見直す方法を考えます。',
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
