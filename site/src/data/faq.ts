import type { EvidenceId } from './evidence'
import { site } from '../lib/site-data'
import { akashiAiLab, currentChallenge, hyogoAiLabel } from './works'

const adoption = site.services.find(service => service.slug === 'ai-adoption')
const adoptionPrice = adoption?.prices?.find(price => price.unit === 'project')
if (!adoptionPrice) throw new Error('AI導入支援の費用目安を設定してください。')
const adoptionPriceLabel = `${new Intl.NumberFormat('ja-JP').format(adoptionPrice.amount)}円（税抜）から`
const workflow = site.services.find(service => service.slug === 'workflows')
const workflowAgreementDuration = workflow?.agreement.duration
const monthlyPlans = (workflow?.prices ?? []).filter(price => price.unit === 'month')
const minimumPeriods = [...new Set(monthlyPlans.map(price => price.minimumMonths))]
if (!workflowAgreementDuration || !monthlyPlans.length || minimumPeriods.includes(undefined)) throw new Error('業務の仕組み化の契約期間を設定してください。')
const workflowMinimumPeriod = minimumPeriods.length === 1
  ? `最低${minimumPeriods[0]}か月です。`
  : `${monthlyPlans.map(price => `${price.name}は最低${price.minimumMonths}か月`).join('、')}です。`
const trainingPrice = site.services.find(service => service.slug === 'training')?.prices?.find(price => price.unit === 'two-hours')
if (!trainingPrice) throw new Error('AI研修の料金目安を設定してください。')

export interface FaqGroup {
  id: string
  title: string
  directoryTitle?: string
  questions: Array<{
    id: string
    question: string
    answer: string
    points?: string[]
    example?: string
    sourceContext?: string
    references: EvidenceId[]
  }>
}

export const faqGroups = {
  '/': {
    id: 'questions',
    title: 'サービスの選び方',
    directoryTitle: 'サービスの選び方',
    questions: [
      {
        id: 'choose-service',
        question: '3つのサービスは、どのように選べばよいですか？',
        answer: "いま困っていることに近い支援から選べます。どの支援が合うか決まっていなくてもご相談いただけます。",
        points: [
          "AI導入・業務改善支援は、自社の仕事を調べ、どの業務にAIを使うか決めたい企業向けです。",
          "AIによる業務の仕組み化は、AIを使う仕事が決まり、チームで繰り返し使える仕組みを作りたい企業向けです。",
          "AIの使い方相談・研修は、社員や担当者が、自分の仕事でAIを使う方法を学びたいときにご利用いただけます。",
        ],
        sourceContext: "登壇では、研修、仕組みづくり、アプリ開発の仕事を紹介しています。",
        references: ['youtube-event'],
      },
      {
        id: 'akashi-activity',
        question: '明石ではどのようなAIの活動をしていますか？',
        answer: `${hyogoAiLabel}を仲間と立ち上げ、明石でAI交流イベントを主催しています。${akashiAiLab.name}では${akashiAiLab.frequency}、AI活用の質問会や実際に手を動かす勉強会を明石市内で開いています。`,
        example: "2026年12月6日に「Hyogo AI vol.1」を開催しました。今後も約3か月に1回、大型交流会を開いていく予定です。",
        sourceContext: "初回の開催経緯と振り返りは本人の公開発信でご覧いただけます。",
        references: ['note-hyogo-origin', 'youtube-event-recap', 'peatix-hyogo-group', 'peatix-akashi-ai-lab'],
      },
    ],
  },
  '/services/': {
    id: 'service-selection-questions',
    title: '支援の組み合わせ',
    directoryTitle: '支援の組み合わせ',
    questions: [
      {
        id: 'preferred-ai-tools',
        question: '現在使っているAIで、仕組みづくりや研修を相談できますか？',
        answer: `はい。${site.toolPolicy.statement}`,
        example: `${site.toolPolicy.tools.join('、')}など、仕事の内容や希望する使い方に合わせてご相談いただけます。`,
        sourceContext: '登壇では、課題を把握して仕事に合う手段を選ぶ考え方を説明しています。',
        references: ['youtube-method', 'youtube-workflow', 'youtube-training'],
      },
      {
        id: 'regional-consultation',
        question: '明石・神戸以外の兵庫県内や大阪市周辺、その他の地域でもAI活用の相談はできますか？',
        answer: [site.profile.serviceArea, site.contact.meeting].filter(Boolean).join(''),
        references: [],
      },
      {
        id: 'combining-services',
        question: 'AI導入支援とAIの使い方研修は、どう違いますか？',
        answer: "導入支援は企業の業務改善を進めるための支援、研修は社員や担当者がAIの使い方を身につけるための支援です。両方合わせてご相談いただけます。",
        points: [
          "導入支援では、普段の仕事を調べ、改善する箇所と試す方法を決めます。",
          "研修では、参加者の疑問に合わせて、操作や結果の確認方法をお伝えします。",
        ],
        example: "例えば日報なら、下書きの作成と、提出前の内容確認を取り上げます。",
        sourceContext: "登壇では、AI活用支援として相談型研修や仕組みづくりを紹介しています。",
        references: ['youtube-event', 'youtube-training'],
      },
    ],
  },
  '/services/ai-adoption/': {
    id: 'getting-started',
    title: 'AI導入のポイント',
    directoryTitle: 'AI導入',
    questions: [
      {
        id: 'before-choosing',
        question: '何をAIに任せるか決まっていなくても相談できますか？',
        answer: "はい。見直したい仕事が一つあれば、そこから相談できます。",
        points: [
          "普段は誰が、何を使って進めているか。",
          "どの場面で時間や手間がかかるか。",
        ],
        sourceContext: "Xでは、アプリの提案より先に解決したい課題を聞く方針を説明しています。",
        references: ['x-discovery', 'youtube-hearing'],
      },
      {
        id: 'adoption-price-and-duration',
        question: 'AI導入・業務改善支援の費用や期間はどのくらいですか？',
        answer: `${adoptionPriceLabel}が費用の目安です。対象業務や支援内容によって異なります。仕事の流れを確認し、試作した結果を確かめてから改善するため、必要な期間は個別にご相談します。利用するAIもお客様の業務や環境に合わせて検討します。`,
        references: [],
      },
      {
        id: 'fit-for-ai',
        question: '今の仕事にAIが向いているか、どう判断しますか？',
        answer: "先に、減らしたい手間やミスを一つ決めます。",
        example: "入力漏れが課題なら、今の確認手順を変える方法と、AIを使う方法を比べます。",
        sourceContext: "発信では、Excelや手書きも業務を改善する手段として取り上げています。",
        references: ['youtube-method', 'x-discovery'],
      },
      {
        id: 'choose-ai-plan',
        question: '業務でAIを試すときに有料プランは必要ですか？',
        answer: "個人と企業では、見るポイントが違います。",
        points: [
          "個人で使うなら、まず無料枠で試し、必要な機能があるときや、利用上限で作業が止まるときに有料を検討する。",
          "企業で使うなら、設定管理や一括請求のしやすさから、有料のチーム向けプランを勧めています。",
        ],
        sourceContext: "本人が個人利用と企業利用を分けて述べた判断です。",
        references: ['x-ai-plan', 'x-company-plan', 'youtube-ai-plan'],
      },
      {
        id: 'measure-first-trial',
        question: 'AIを試した結果は、何を見て判断しますか？',
        answer: "改善したいことに合わせ、今の方法と試した方法を比べます。",
        points: [
          "時間を比べるなら、AIが作った内容を確認したり、手直ししたりする時間も含める。",
          "ミスを減らしたいなら、どんな情報を渡したときに誤りや記入漏れが出たかを記録する。",
        ],
        sourceContext: "動画で扱うのは、試作品で完成の基準を合わせる考え方です。",
        references: ['youtube-prototype'],
      },
      {
        id: 'no-ai-specialist',
        question: '社内にAIに詳しい人がいない場合、誰が相談に参加するとよいですか？',
        answer: "普段その仕事をしている方が参加すると、具体的な流れを確認できます。",
        example: "別の方が出来上がった資料や結果を確認している場合は、その方が何を見ているかも材料になります。",
        sourceContext: "登壇では、現場の一日の仕事を聞き、改善する箇所を見つける進め方を説明しています。",
        references: ['youtube-hearing'],
      },
      {
        id: 'choose-a-small-trial',
        question: 'いくつか困りごとがあるとき、どの業務から試すと判断しやすいですか？',
        answer: "仕事で普段使っている資料を一つ用意でき、担当者が結果を確かめられる作業から始めます。",
        example: "例えば日報なら、一日分のメモで下書きを作り、確認にかかる手間を今の方法と比べます。",
        sourceContext: "動画では、最初に簡単な形を作り、相手と認識を合わせる方法を紹介しています。",
        references: ['youtube-prototype'],
      },
    ],
  },
  '/services/workflows/': {
    id: 'building-workflows',
    title: 'AIによる業務の仕組み化と改善',
    directoryTitle: '業務の仕組み化',
    questions: [
      {
        id: 'try-a-prototype',
        question: '本格的に作る前に、使えるか試せますか？',
        answer: "はい。小さな試作品を作り、どこまでできたら仕事で使えるかを合わせます。",
        points: [
          "普段使っている資料や情報から、欲しい結果が出るか。",
          "情報が足りない場合に、人が確認できるか。",
        ],
        sourceContext: "本人が動画で説明するのは、デモを見ながら完成の基準をそろえ、使いながら直す方法です。",
        references: ['youtube-prototype'],
      },
      {
        id: 'skills-harness-plugins',
        question: 'チームで使うAIの仕組み（AIハーネス）とは、どのようなものですか？',
        answer: "仕事に使う資料を用意し、AIが行う作業と人が確かめる箇所を決めて、仕上がりまでの流れをまとめます。担当者が変わっても同じ手順や基準で仕事を進められるようにしたもので、AIハーネスとも呼ばれます。",
        points: [
          "一つの仕事に必要なAIへの頼み方や使う資料をまとめたものを、スキルと呼びます。",
          "資料の準備や下書きなど複数の作業をつなげ、情報が足りないときに人が確認する箇所も分かるようにします。",
          "こうした作業の手順や機能を一つにまとめ、共有して使えるようにしたものを、プラグインと呼びます。",
        ],
        sourceContext: "登壇では、同じ手順や基準で使える仕組みづくりを紹介しています。noteでは作業手順をまとめて共有し、結果を確認する方法を説明しています。",
        references: ['youtube-skill', 'note-harness-package', 'note-harness-evaluation'],
      },
      {
        id: 'minimum-service-period',
        question: '仕組みづくりの契約期間はどのくらいですか？',
        answer: `${workflowMinimumPeriod}${workflowAgreementDuration}`,
        references: [],
      },
      {
        id: 'included-workflow-support',
        question: '月額料金には、どのような対応が含まれますか？',
        answer: '仕組みづくりと契約期間中の手直しに加え、次の対応が含まれます。',
        points: workflow.agreement.conditions,
        example: workflow.agreement.scopeNote,
        references: [],
      },
      {
        id: 'requirements-before-building',
        question: '繰り返し作業を仕組みにするとき、最初に何を決めますか？',
        answer: "仕事の目的と、仕上がりの基準を決めます。",
        points: [
          "何のために行い、どんな結果が必要か。",
          "使う資料と、結果を確認する人。",
        ],
        sourceContext: "動画では、背景・目的・目標・完了条件をAIに伝える方法を解説しています。",
        references: ['youtube-workflow'],
      },
      {
        id: 'improve-ai-accuracy',
        question: '業務で使うAIの精度を上げるには何が必要ですか？',
        answer: '仕事で必要な結果の基準、正しい参照資料、AIへの指示、検証する方法を整えます。実際の業務で誤りや抜け、手直しの原因を確認し、使いながら精度を高めます。',
        points: [
          '元の資料と照らして事実、数値、必要な項目を確かめます。',
          '決まった形式は自動で検査し、内容の判断や重要な操作は担当者による確認を組み込みます。',
          '普段と例外の両方で試し、同じ記録から修正前後の結果、時間や費用を比較します。',
        ],
        sourceContext: '本人のnoteでは、評価の基準を機械で確認できるものとAIが判断するものに分ける試行、確認の工程を増やしすぎた経験から使いながら改善する方法を紹介しています。',
        references: ['note-harness-evaluation', 'note-harness-overevaluation', 'youtube-workflow'],
      },
      {
        id: 'improve-after-launch',
        question: '使い始めた後に期待した結果が出ないとき、何を見直しますか？',
        answer: "どんな資料や情報をAIに渡し、どんな結果が返ってきたかを一組残して、見直します。",
        points: [
          "何のために仕事をするのか、何ができれば完成かが伝わっていたか。",
          "指示の重複や食い違いがないか。",
          "手順を直したら、同じ資料や情報を渡して確かめる。",
        ],
        sourceContext: "動画では、目的・完了条件の伝え方、確認工程、重複する指示を見直す考え方を話しています。",
        references: ['youtube-workflow'],
      },
      {
        id: 'review-ai-writing',
        question: 'AIで下書きを作るとき、自分の言葉をどう残しますか？',
        answer: "自分が話した内容から下書きを作り、公開前に自分の言葉で手直しします。",
        example: "下書きと公開した文章を見比べ、繰り返す修正とその理由を次の指示に反映します。",
        sourceContext: "本人がSNS原稿で行っている手直しと、次の投稿への反映を説明しています。",
        references: ['youtube-writing'],
      },
      {
        id: 'handover-for-team',
        question: 'チームで使い始めるとき、担当者に何を引き継ぎますか？',
        answer: "担当者が変わっても同じように仕事を進められるように、作業と確認を誰が担当するか決めます。",
        points: [
          "AIに何を渡し、結果のどこを確かめるか。",
          "結果が想定と違ったときに、誰がどう対応するか。",
          "試しに使った資料や情報と、仕上がりの手本になる結果の例。",
        ],
        sourceContext: "登壇では、社内のメンバーが開発できるようキットを提供し、一緒に作っていく方法を紹介しています。",
        references: ['youtube-in-house'],
      },
    ],
  },
  '/services/training/': {
    id: 'practical-training',
    title: 'AI研修の受け方',
    directoryTitle: 'AI研修',
    questions: [
      {
        id: 'training-company-cost-and-format',
        question: '明石・神戸の企業が社員向けAI研修を依頼するときの料金と開催方法は？',
        answer: `料金は2時間${new Intl.NumberFormat('ja-JP').format(trainingPrice.amount)}円（税抜）からです。参加人数・開催方法・時間に応じて個別にお見積もりします。${site.contact.meeting}`,
        references: [],
      },
      {
        id: 'training-format',
        question: 'AI研修では決まった内容を学びますか？',
        answer: "当日の質問に合わせて取り上げる内容を決める相談型です。参加者が仕事で疑問に思っていることを持ち寄っていただき、その場でお答えします。",
        sourceContext: "登壇では、一人ずつ相談を聞く形式に変更した経緯と、その場で実演や操作を組み立てる進め方を説明しています。",
        references: ['youtube-training', 'youtube-training-demo'],
      },
      {
        id: 'training-with-own-work',
        question: 'AI研修で、自分の仕事を題材にできますか？',
        answer: "はい。日々の仕事で困っている場面を題材にできます。",
        example: "例えば報告書なら、元の資料と必要な項目をAIに伝え、出てきた下書きと見比べます。",
        sourceContext: "登壇では、グループ研修の中で一人ずつ相談を聞く形に変えた経緯を説明しています。",
        references: ['youtube-training'],
      },
      {
        id: 'interactive-training',
        question: '研修は実演を見る形式ですか、自分でも操作しますか？',
        answer: "実演と参加者による操作を、質問に応じて使い分けます。",
        sourceContext: "登壇映像で、質問に応じてその場で実演したり本人に試してもらったりする進め方を説明しています。",
        references: ['youtube-training-demo'],
      },
      {
        id: 'ask-ai-more-clearly',
        question: 'AIの回答がずれたとき、研修ではどう直しますか？',
        answer: "欲しかった結果とAIの回答を並べて、必要な資料、指示、確認項目のどこに原因があるかを探します。",
        example: "例えば報告書の提出先や長さが伝わっていなければ、その条件を足してもう一度試します。",
        sourceContext: "動画では、AIに背景・目的・目標・完了条件を伝える考え方を説明しています。",
        references: ['youtube-workflow'],
      },
      {
        id: 'in-house-app',
        question: '自社のメンバーでAIアプリを作りたい場合も相談できますか？',
        answer: "社内でアプリを作りたい場合は、作りたいものと担当者の経験を伺います。",
        sourceContext: "登壇では、開発用キットを使い、一緒に作りながら進める方法を紹介しています。",
        references: ['youtube-in-house'],
      },
      {
        id: 'different-training-levels',
        question: '研修の参加者で、AIの使用経験に差がある場合はどう進めますか？',
        answer: "AIを使った経験や担当業務、知りたいことに合わせて、参加者一人ひとりの質問を伺います。自分の疑問をその場で解決することを目指し、他の方への説明も自分の業務に置き換えて学べます。",
        sourceContext: "登壇では、理解度の差から研修の進め方を見直し、質問に応じて実演や操作を組み立てるようにしたと説明しています。",
        references: ['youtube-training', 'youtube-training-demo'],
      },
      {
        id: 'group-training-work',
        question: 'グループ研修中に、自分の仕事やAIでの作業を進めてもよいですか？',
        answer: 'はい。会場に参加しながら、自分の業務やAIで試したいことに取り組んでいただけます。他の方へのアドバイスから気づいたことも、その場で質問できます。聞き逃した内容は研修時間内に確認していただき、後からの個別の再説明は行いません。',
        references: [],
      },
      {
        id: 'use-after-training',
        question: '相談会で解決した疑問を、職場でどう活用しますか？',
        answer: "相談した内容をもとに、職場で試せる仕事を一つ選びます。",
        points: [
          "使った指示と、確認する箇所を残しておく。",
          "次に同じ仕事をしたら、修正した箇所を見比べる。",
          "何度も同じ修正をするなら、指示に反映する。",
        ],
        sourceContext: "SNS原稿を例に、AIの下書きと手直し後の文章の差分を分析し、次の投稿に反映する方法を紹介しています。",
        references: ['youtube-writing'],
      },
    ],
  },
  '/works/hyogo-ai/': {
    id: 'work-questions',
    title: `${hyogoAiLabel}について`,
    directoryTitle: 'AI交流会・参加について',
    questions: [
      {
        id: 'hyogo-ai-community',
        question: `${hyogoAiLabel}はどのようなコミュニティですか？`,
        answer: currentChallenge.introduction,
        sourceContext: "立ち上げた経緯や、学び合う地域の場を目指す理由を発信しています。",
        references: ['note-hyogo-origin', 'youtube-hyogo-purpose'],
      },
      {
        id: 'hyogo-ai-participation',
        question: 'AIを学び始めたばかりでも、明石のHyogo AI交流会に参加できますか？',
        answer: 'AIに興味を持ち始めた方、仕事でAIを使う方、学生の方も歓迎しています。開催日や参加方法はHyogo AIのPeatixで確認できます。',
        references: ['peatix-hyogo-group'],
      },
      {
        id: 'event-feedback',
        question: '明石のAI交流会で、参加者からどんな要望がありましたか？',
        answer: "実例トークをもっと長く聞きたいという要望が最も多く、相談できる時間や場所がほしいという声が続きました。",
        sourceContext: "アンケートの結果と、次回は登壇の合間に質疑応答を設けたいという案を話しています。",
        references: ['youtube-event-feedback'],
      },
    ],
  },
  '/contact/': {
    id: 'contact-questions',
    title: '相談前に確認したいこと',
    directoryTitle: '相談準備',
    questions: [
      {
        id: 'consultation-preparation',
        question: '相談したいことがまだ漠然としていても大丈夫ですか？',
        answer: 'はい。例えば毎週の報告書づくりなど、手間に感じる仕事を一つ挙げてください。普段の手順を聞きながら、見直す箇所を整理します。',
        sourceContext: "登壇では、普段の仕事の流れを聞いてから、業務に合う手段を選ぶ考え方を説明しています。",
        references: ['youtube-hearing', 'youtube-method'],
      },
      {
        id: 'sensitive-materials',
        question: '普段の作業を説明するとき、社内資料を共有する必要はありますか？',
        answer: "最初は、作業の流れと困っている箇所を説明できれば十分です。",
        example: "具体例を用意する場合は、社内の共有ルールを確認し、個人名や取引先名を伏せたサンプルを使います。",
        references: ['site-privacy'],
      },
      {
        id: 'discuss-scope-and-cost',
        question: '費用や期間を聞く前に、どんな条件を整理するとよいですか？',
        answer: "どこまで支援が必要かと、おおまかな対象を整理しておくと話しやすくなります。",
        points: [
          "相談、試作品、運用に使う仕組み、研修のどこまで必要か。",
          "対象とする仕事、参加する人数、希望する時期。",
        ],
        sourceContext: "動画では、仕組みづくりの着手前に目標や完成の基準を共有し、試作品で期待値を合わせる方法を紹介しています。",
        references: ['youtube-prototype'],
      },
    ],
  },
  '/faq/': {
    id: 'overview-questions',
    title: 'AI活用を考え始めた方へ',
    directoryTitle: 'はじめに',
    questions: [
      {
        id: 'first-task',
        question: 'AIを試すなら、どの仕事から見直しますか？',
        answer: "手間が重なっている場面を一つ書き出し、いつ誰が困るかを確認します。",
        example: "例えば、同じ情報の転記、文章の下書き、担当者ごとに異なる確認手順です。",
        sourceContext: "発信では、何を作るかの前に、仕事の流れと解決したい課題を聞くと説明しています。",
        references: ['x-discovery', 'youtube-hearing'],
      },
      {
        id: 'first-ai-request',
        question: 'AIへの指示に、どんな情報を入れますか？',
        answer: "作る目的、元の資料、できあがりの条件をAIに伝えます。",
        example: "議事メモなら、発言の要約に加えて、担当者と次の作業を抜き出す必要があるかを伝えます。",
        sourceContext: "動画で挙げているのは、背景、目的、目標、完了条件です。",
        references: ['youtube-workflow'],
      },
    ],
  },
  '/articles/find-the-first-task/': {
    id: 'article-discovery-questions',
    title: '業務の聞き取り方',
    questions: [
      {
        id: 'who-to-interview',
        question: '同じ業務を複数人で担当している場合、誰に聞けばよいですか？',
        answer: "まず、普段その作業をする方に、直近の一件を順に説明してもらいます。",
        example: "結果を次に受け取る人にも、確認や差し戻しに時間がかかる場面を聞きます。",
        sourceContext: "登壇で説明している出発点は、普段の一日の仕事を聞くことです。",
        references: ['youtube-hearing'],
      },
    ],
  },
  '/articles/set-a-finish-line/': {
    id: 'article-prototype-questions',
    title: '試作品の確かめ方',
    questions: [
      {
        id: 'choose-test-inputs',
        question: '試作品を確かめるとき、どんな入力を選べばよいですか？',
        answer: "例として、普段よく来る入力と、情報が欠けた入力を一件ずつ用意します。",
        points: [
          "普段の入力で、必要な項目がそろうか。",
          "情報が欠けた入力で、AIが推測した箇所や人が確認する箇所を見分けられるか。",
        ],
        sourceContext: "動画では、簡単な試作品を作り、相手と仕上がりの基準を合わせながら改善する考え方を紹介しています。",
        references: ['youtube-prototype'],
      },
    ],
  },
  '/articles/review-an-ai-workflow/': {
    id: 'article-review-questions',
    title: 'AIへの指示の見直し方',
    questions: [
      {
        id: 'isolate-a-change',
        question: '指示のどこを直すと変わったか、どう確かめますか？',
        answer: "一度に一つの指示を変え、同じ入力で修正前後を比べます。",
        example: "どの箇所が変わり、必要な条件を満たせたかを残すと、次の変更を決めやすくなります。",
        sourceContext: "動画では、SNS原稿でAIの出力と自分で修正した文章を見比べ、差分を次の投稿に反映する方法を紹介しています。",
        references: ['youtube-writing'],
      },
    ],
  },
} satisfies Record<string, FaqGroup>

export function getFaqGroup(path: string) {
  return Object.entries(faqGroups).find(([page]) => page === path)?.[1]
}
