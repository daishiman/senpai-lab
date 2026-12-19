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
          '日報の転記が負担なら、今の表のつなぎ方を見直します。文章を考えることに時間がかかるなら、AIで下書きを作る方法を試せます。普段の作業を一件選び、手直しや確認の時間も含めて比べます。',
          'まずは最近の一件を選び、どんな資料を使い、誰が確認し、何を次の人へ渡すかを書き出してみてください。相談でも、そのメモをもとに改善の方法を考えられます。',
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
    description: '実際の担当者が仕事で使える状態を、小さな試作品で確かめます。会議の決定事項や担当者の確認を想定例に、納得して自動化を始めるための基準を考えます。',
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
        paragraphs: ['会議の記録を整理して関係者と共有する仕組みを試す場合は、何がそろえば次の仕事へ進めるのかを、実際に使う人と先に決めます。'],
        points: ['議論の結果、決定事項、担当者、期限など、受け取る人が必要とする項目。', '担当者や期限が未定なら、確認待ちとして残す方法。', '共有内容を誰が確かめ、どの状態で関係者に送るか。'],
      },
      {
        title: 'いつもの入力と、判断に迷う入力を試す',
        outlineTitle: '入力を変えて試す',
        paragraphs: ['例えば普段の会議記録と、担当者や期限が未確定の会議記録を一件ずつ用意します。'],
        points: ['決まったことと未決定のことを、元の記録と照らして確かめられるか。', '送付の確認が終わるまで、関係者への連絡を保留できるか。', '担当者が、次に行う仕事と確認が必要な情報を見分けられるか。'],
      },
      {
        title: '引き渡す手順を試作品に反映する',
        outlineTitle: '確認手順を残す',
        paragraphs: [
          '試した資料、必要な結果、情報が足りない場合の扱い、確認する人を記録します。',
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
    title: '会議の議事録から、関係者への連絡と次の仕事をAIでつなぐ',
    description: '会議後の議事録作成、メールやメッセージでの共有、担当者別の次の作業をつなぐ想定例と、自身のAI活用の試行から、自動化を考えるときの確認事項を紹介します。',
    sections: [
      {
        title: '会議で決まったことを、次の仕事へつなげる',
        outlineTitle: '議事録から次の仕事へ',
        paragraphs: [
          '会議が終わった後、記録をまとめて関係者に連絡し、誰が何をするかを整理する作業にも時間がかかります。自動化を考えるなら、この一連の流れを見ていきます。',
          '例えば、会議記録を次の仕事につなげる仕組みは次のように設計できます。実際に対応できる範囲は、利用する道具や社内ルールに合わせて決めます。利用できないAIや、社外サービスへの情報連携が禁止されている場合などは、希望どおりの自動化を構築できないこともあります。',
        ],
        points: ['AIが会議の文字起こしから議事録を作り、決定事項・担当者・期限を整理する。', '担当者が元の記録と照らし、連絡する相手と内容を確認して承認する。', '確認した議事録を関係者にメールやメッセージで送付し、担当者ごとの次の作業を確認できるようにまとめる。'],
      },
      {
        title: '誰に何を送るか、人が確認する箇所を決める',
        outlineTitle: '送付する情報の確認',
        paragraphs: [
          '2026年6月28日のnoteでは、依頼する人が欲しいものを聞き、必要な作業手順や資料、使う機能をまとめ、できるだけ扱いやすい形にする方法を紹介しました。',
          '先ほどの会議の例なら、誰にどんな情報を送ってよいか、どの送付先を使うか、誰が内容を承認するかを先に決めます。情報や権限が足りないときは送付を保留し、担当者へ確認を求めるようにします。担当者や期限が決まっていない仕事は未決定として残します。',
        ],
      },
      {
        title: '送付結果と、次に行う仕事を確かめる',
        outlineTitle: '送付結果と例外への対応',
        paragraphs: [
          '2026年7月4日のnoteでは、必要な項目がそろっているかを自動で検査する方法と、内容の妥当性をAIで確かめる方法を分けて考えました。7月15日のnoteでは、作業を順序に沿って進め、問題が出たときに解決する作業へつなげる構想を紹介しています。',
          'この考え方を会議後の作業に当てはめるなら、議事録を送付した後に、送付できたもの・失敗したもの・結果が不明なものを区別して記録します。失敗や不明の場合は担当者に知らせ、確認してから必要な分を再処理します。同じ会議の連絡が重複しないよう、送付済みの記録も確かめます。',
          '送付結果に加えて、次の仕事が誰に割り当てられたか、確認待ちの事項が残っているかを見られるようにすると、その後の対応も進めやすくなります。',
        ],
      },
      {
        title: 'いつもの会議と、判断に迷う会議の両方で試す',
        outlineTitle: '実際の試行と改善',
        paragraphs: [
          '2026年8月27日のnoteでは、スライドとレポートを作るための仕組みをAIに任せ、評価と修正を細かい工程ごとに重ねた結果、一日経過しても進捗が約3割だったと振り返りました。',
          'その経験から、まず一通り動くものを作り、実際に使う側が確かめて改善する方針に変えました。会議後の仕事なら普段の記録から試し、未確定事項、承認待ち、送付失敗、同じ記録での再実行なども確認します。',
          '議事録の修正にかかる時間、共有漏れ、次の作業の見落としを今の方法と比べると、自動化を進めるか判断しやすくなります。',
        ],
      },
    ],
    references: ['note-harness-package', 'youtube-company-rules', 'note-harness-evaluation', 'note-harness-improvement', 'note-harness-overevaluation'],
    faq: 'skills-harness-plugins',
  },
  {
    slug: 'review-an-ai-workflow',
    draftedOn: '2026-12-17',
    revisedOn: '2026-12-19',
    topic: 'AIの精度改善・業務自動化',
    service: 'workflows',
    title: '業務で使うAIの精度を上げる方法｜回答の誤りや手直しを減らすには',
    description: '生成AIの回答に誤りや抜けがある、毎回仕上がりが違う。業務でAIの精度を上げるために、目的、参照資料、AIへの指示、評価基準、実務での検証と改善をどう整えるかを紹介します。',
    sections: [
      {
        title: 'AIの精度を上げるには、仕事で使える結果の基準を決める',
        outlineTitle: '目的と完成の基準',
        paragraphs: [
          'AIの回答精度を高めるには、何を正しいと判断するかを決め、必要な情報を渡し、出てきた結果を実際の業務に照らして確かめ、問題が起きた原因を改善することが大切です。',
          '以前は手順を細かく指定していました。今は背景、目的、目標、完了条件を伝える形も使っています。例えば議事録なら、決定事項・担当者・期限が元の会議記録と一致し、未確定の内容を区別できるかを担当者と決めます。',
        ],
        points: ['事実の正しさと抜け漏れ。', '依頼した書式・表現・目的との一致。', '次の作業に進める状態か、必要な確認が残っていないか。'],
      },
      {
        title: '必要な資料とAIへの指示を整える',
        outlineTitle: '参照資料・指示・AIの選定',
        paragraphs: [
          '社内の業務には、会社独自のルール、製品情報、用語、過去の記録が関係します。どの資料が最新で正しいか、AIがどの資料を参照できるかを整理し、必要に応じて社内文書の検索や既存のシステムとの連携を使います。',
          'AIへの指示には目的、使う資料、必要な項目、仕上がりの見本、判断できない場合の扱いを含めます。同じ指示が複数ある場合は、修正箇所がばらばらにならないようまとめます。数字や定型処理は通常のプログラムで扱う方法も検討します。',
          'どのAIを利用するかは、仕事の内容、使える資料や機能、社内ルール、費用などを確認し、実際の結果を比べて考えます。',
        ],
      },
      {
        title: '精度を測る観点を分け、同じ資料で検証する',
        outlineTitle: '評価方法とテスト',
        paragraphs: [
          '2026年7月4日のnoteでは、作成されたものを評価する際、決まった形式や数値のように機械で確認できる項目と、目的に合っているかなど内容を判断する項目を分けた仕組みを紹介しました。',
          '実務では普段の資料、情報不足や例外がある資料、調整に使っていない資料も用意します。期待する結果を担当者と決め、同じ条件で変更前後を比べます。',
        ],
        points: ['正確さ・網羅性：元資料の数値や事実と合うか、必須項目の欠落がないか。', '安定性：同じ条件で繰り返し使っても必要な基準を満たすか。', '業務の完了：所定の連絡や登録が成功したか、同じ処理が重複していないか。', '使い勝手：人の確認・修正にかかる時間と利用費用も含めて比べる。'],
      },
      {
        title: '根拠が足りない結果や誤った操作に対応する',
        outlineTitle: '誤回答・例外への対応',
        paragraphs: [
          'AIの出力には事実と異なる内容が含まれる場合があります。重要な数字や相手に送る内容は参照元を確認し、情報や権限が足りないときは未確認として残して担当者へ確認します。',
          'メール送信や登録まで自動化するときは、出力の内容とは別に操作の成功、失敗、結果不明を確認します。承認の要否、再実行の条件、重複処理を防ぐ記録を用意します。',
        ],
      },
      {
        title: '実際に使い、どこを直すと改善するか確かめる',
        outlineTitle: '使いながら改善する',
        paragraphs: [
          '自分の公開原稿では、話した内容から下書きを作り、自分で修正した箇所と理由を次の指示に反映してきました。使った資料と修正前後の結果を残すと、繰り返し手直ししている部分を発見できます。',
          '一方、2026年8月27日のnoteでは、AIによる評価・修正の工程を増やしすぎて、仕組みづくりが進まなかった経験を振り返りました。今は一通り使えるものを作って人が確かめ、必要な確認を組み込んで改善することを重視しています。',
          'AIを仕事で使える精度に近づけるには時間がかかります。問題を記録し、資料・指示・手順やAIの選定を見直して、修正した箇所が以前できていた仕事に影響していないかも確認します。',
        ],
      },
      {
        title: '業務でのAIの精度改善を相談したい方へ',
        outlineTitle: '精度改善の相談',
        paragraphs: [
          '明石を拠点に、神戸・加古川・姫路など兵庫県内や大阪市周辺の事業者を支援しています。すでにAIを使っている場合も、使う仕事から相談したい場合も、普段の作業と期待する結果を伺い、改善する範囲や方法を検討します。',
          '相談時には、個人名や顧客情報を伏せた資料、AIが出した結果、修正した結果が1件ずつあると、見直すべき箇所を具体的に考えやすくなります。必要な期間や費用は対象業務と改善範囲に応じてご相談します。',
        ],
      },
    ],
    references: ['youtube-workflow', 'youtube-writing', 'note-harness-evaluation', 'note-harness-overevaluation', 'youtube-company-rules'],
    sources: [{ id: 'openai-evaluation-practices', label: '参考資料｜OpenAI公式の評価設計・継続検証ガイド', url: 'https://developers.openai.com/api/docs/guides/evaluation-best-practices' }],
    faq: 'improve-ai-accuracy',
    relatedLinks: [
      { href: '/articles/set-a-finish-line/', label: '試作品を仕事で使えるか確かめる方法' },
      { href: '/services/ai-adoption/', label: 'AI導入・業務改善支援を見る' },
      { href: '/contact/', label: 'AIの精度や業務の仕組みを相談する' },
    ],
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
