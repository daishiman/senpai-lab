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
if (!workflowAgreementDuration || !monthlyPlans.length || minimumPeriods.includes(undefined)) throw new Error('AI業務自動化支援の契約期間を設定してください。')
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
        question: 'AIで業務効率化を進めたいとき、どのサービスを選べばよいですか？',
        answer: "いま困っていることに近い支援から選べます。どの支援が合うか決まっていなくてもご相談いただけます。",
        points: [
          "AI導入・業務改善支援は、自社の仕事を調べ、どの業務にAIを使うか決めたい企業向けです。",
          `${workflow.title}は、会議終了や指定時刻などをきっかけに、情報整理、関係者への連絡、次の作業・予定登録までを自動でつなぎたい企業向けです。`,
          "AIの使い方相談・研修は、社員や担当者が、自分の仕事でAIを使う方法を学びたいときにご利用いただけます。",
        ],
        sourceContext: "登壇では、研修、仕組みづくり、アプリ開発の仕事を紹介しています。",
        references: ['youtube-event'],
      },
      {
        id: 'akashi-activity',
        question: '明石ではどのようなAIの活動をしていますか？',
        answer: `${hyogoAiLabel}を仲間と立ち上げ、明石でAI交流イベントを主催しています。${akashiAiLab.name}では${akashiAiLab.frequency}、AI活用の質問会や実際に手を動かす勉強会を明石市内で開いています。`,
        example: "2026年12月6日にウィズあかしで「Hyogo AI vol.1」を開催しました。今後も約3か月に1回、大型交流会を開いていく予定です。",
        sourceContext: "初回の開催経緯と振り返りは本人の公開発信でご覧いただけます。",
        references: ['note-hyogo-origin', 'youtube-event-recap', 'peatix-hyogo-group', 'peatix-akashi-ai-lab', 'akashi-event'],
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
        question: '現在使っているAIで、業務自動化や研修を相談できますか？',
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
        question: 'AI導入・業務自動化・研修を組み合わせて相談できますか？',
        answer: "はい。改善する仕事の整理から、実際に使える仕組みの構築、社員が使い方を学ぶ研修まで、必要な範囲を組み合わせてご相談いただけます。",
        points: [
          "導入支援では、普段の仕事を調べ、改善する箇所と試す方法を決めます。",
          "業務自動化支援では、仕事が始まる条件から、AIによる処理・他の道具への連絡や登録・結果の確認までをつなぎます。",
          "研修では、参加者の疑問に合わせて、操作や結果の確認方法をお伝えします。",
        ],
        example: "例えば日報なら、導入支援で負担が大きい作業を選び、業務自動化支援で作成から共有・引き継ぎまでをつなぎ、研修では社員が使い方を学ぶことができます。",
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
        question: '明石でAI導入を検討していますが、何をAIに任せるか決まっていなくても相談できますか？',
        answer: "はい。明石や兵庫県内・大阪市周辺では、対面またはオンラインでご相談いただけます。見直したい仕事が一つあれば、そこから相談できます。",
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
        answer: "減らしたい手間やミスを一つ決め、今のやり方と試した方法を比べます。",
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
        question: 'AI導入・業務自動化を試した結果は、何を見て判断しますか？',
        answer: "減らしたい手間やミスを決め、同じ業務で今の方法と試した方法を比べます。",
        points: [
          "時間を比べるなら、AIが作った内容の確認、手直し、提出・共有までにかかる時間も含める。",
          "ミスを減らしたいなら、誤りや記入漏れが出た資料と、後の作業に伝わらなかった情報を記録する。",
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
        example: "例えば日報なら、一日分のメモで下書きを作り、確認・共有までにかかる手間を今の方法と比べます。試した結果をもとに、日報の提出や引き継ぎを自動化する範囲を考えます。",
        sourceContext: "動画では、最初に簡単な形を作り、相手と認識を合わせる方法を紹介しています。",
        references: ['youtube-prototype'],
      },
    ],
  },
  '/services/workflows/': {
    id: 'building-workflows',
    title: 'AI業務自動化支援について',
    directoryTitle: 'AI業務自動化',
    questions: [
      {
        id: 'try-a-prototype',
        question: '本格的に作る前に、使えるか試せますか？',
        answer: "はい。小さな試作品を実際の担当者と見ながら、現時点でできることと目指す状態を確認します。完成の基準と改善が必要な点をすり合わせます。",
        points: [
          "普段の資料から、必要な内容がそろうか。",
          "資料に不足がある場合に、担当者が確認する箇所を見つけられるか。",
          "連絡や予定登録を含む場合は、確認用の宛先・予定で処理結果と再実行時の動作を確かめられるか。",
        ],
        sourceContext: "本人が動画で説明するのは、デモを見ながら完成の基準をそろえ、使いながら直す方法です。",
        references: ['youtube-prototype'],
      },
      {
        id: 'skills-harness-plugins',
        question: '会議が終わったら、議事録の送付や予定登録、リマインドまで自動化できますか？',
        answer: "はい。例えばGoogle Meetでは、会議後に文字起こしが利用できるようになった時点を起点にできます。議事録の作成、関係者へのメール、予定や次の仕事の登録までをつなぐ方法を検討します。利用できる機能や権限、社内ルールに合わせて実現可能な範囲を相談します。",
        points: [
          "決定事項・担当者・期限を議事録にまとめ、確定していない内容や宛先を承認する人が確認できるようにする。",
          "合意した範囲でメールを送り、確定した予定や次の仕事を利用中のカレンダーやタスク管理に登録する。",
          "仕事の完了状況を連携できる場合は、期限前や次の会議前に未完了の仕事だけを担当者へ通知する。",
        ],
        sourceContext: "会議後の作業は想定例です。Google公式の資料で会議・文字起こし・メール・予定登録の機能を確認できます。YouTube「AIに渡す情報の線引き」やnoteでは、社内ルールに沿って手順をまとめ、実行結果を確かめて改善する考え方を紹介しています。",
        references: ['youtube-company-rules', 'youtube-skill', 'note-harness-package', 'note-harness-evaluation', 'google-meet-events', 'google-meet-artifacts', 'google-gmail-sending', 'google-calendar-events'],
      },
      {
        id: 'minimum-service-period',
        question: 'AI業務自動化支援の契約期間はどのくらいですか？',
        answer: `${workflowMinimumPeriod}${workflowAgreementDuration}`,
        sourceContext: '動画では、自分の原稿作成を例に、フィードバックを反映して使い直す流れや、数か月単位で調整する必要性について説明しています。',
        references: ['youtube-workflow-feedback-cycle', 'youtube-workflow-improvement-period'],
      },
      {
        id: 'included-workflow-support',
        question: '月額料金には、どのような対応が含まれますか？',
        answer: '構築した仕組みを実務で使っていただいた結果や改善点をもとに、調整を重ねる支援に加え、次の対応が含まれます。',
        points: workflow.agreement.conditions,
        example: workflow.agreement.scopeNote,
        references: [],
      },
      {
        id: 'requirements-before-building',
        question: '業務の自動化を依頼する前に、何を決めればよいですか？',
        answer: "期待する成果と現時点で実現できる範囲をすり合わせます。いつ仕事が始まり、何ができれば完了か、実行する範囲と人が判断する範囲を決めます。",
        points: [
          "会議終了・フォーム送信・指定時刻など、仕事が始まる条件と普段使う資料・道具。",
          "AIに使わせる情報と操作の権限、社内で承認が必要な範囲。",
          "結果を受け取る人と、完了状況を確認する方法、期限や通知の条件。",
        ],
        sourceContext: "動画では、背景・目的・目標・完了条件をAIに伝える方法を解説しています。noteでは、導入前にお客様と成果の認識をそろえる大切さを実際の支援経験から振り返っています。",
        references: ['youtube-workflow', 'note-adoption-expectations'],
      },
      {
        id: 'build-company-knowledge',
        question: '自社のナレッジを蓄積し、業務自動化に活用できますか？',
        answer: '一つの業務でも複数の工程でも、業務知識や実務で得た知見を蓄積し、AIが次の仕事で参照できる仕組みを構築します。',
        points: [
          '既存の業務手順・判断基準・対応例を整理する。',
          '実行結果や人が修正した内容・理由を記録する。',
          '確認した知見でナレッジを更新し、次の業務で効率や精度を確かめる。',
        ],
        sourceContext: '本人のnoteでは、ナレッジを業務の仕組みに組み込む方法と、過去の作業記録を活用して各社の仕組みを育てる構想を紹介しています。YouTubeでは、自身のSNS原稿の手直しを次の指示に生かした実践を紹介しています。',
        references: ['note-harness-package', 'note-harness-improvement', 'youtube-writing'],
      },
      {
        id: 'improve-ai-accuracy',
        question: '業務で使うAIの精度を上げるには何が必要ですか？',
        answer: '精度を高めるには、実務で継続してお使いいただき、誤りや抜け、手直しした点を共有いただくことが必要です。必要な結果の基準、参照資料、AIへの指示、検証方法を整えます。使った結果と修正前後を比較しながら改善します。',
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
        question: '自動化した仕事が途中で止まったとき、どう見直しますか？',
        answer: "使った資料、実行した作業、止まった箇所を残し、原因と対応方法を確認します。",
        points: [
          "必要な情報が足りていたか、利用できる権限や承認がそろっていたか。",
          "メール送付、予定・タスク登録などの結果を個別に記録し、失敗や結果が不明な工程を担当者が確認できるようにする。",
          "再実行する前に、送付済みのメールや登録済みの予定を照合して重複を防ぐ。期限の変更や取消、通知の要否も確認する。",
          "手順を直したら、確認用の同じ資料を使い、以前の問題が解消したか確かめる。",
        ],
        sourceContext: "送付・登録時の扱いは設計時の確認例です。動画では、目的や仕上がりの条件、確認する工程、重複した指示の見直し方を話しています。",
        references: ['youtube-workflow'],
      },
      {
        id: 'review-ai-writing',
        question: 'AIで下書きを作るとき、自分の言葉をどう残しますか？',
        answer: "自分が話した内容から下書きを作り、公開前に自分の言葉で手直しします。",
        example: "下書きと公開した文章を見比べ、繰り返す修正とその理由を次の指示に反映します。",
        sourceContext: "動画では、自分のSNS原稿でこの改善を続け、手直しが必要な箇所が減ったと振り返っています。",
        references: ['youtube-writing'],
      },
      {
        id: 'handover-for-team',
        question: 'チームで使い始めるとき、担当者に何を引き継ぎますか？',
        answer: "新しい担当者でも仕事を進められるよう、操作手順と結果の確認方法を共有します。",
        points: [
          "使う資料と、操作・承認・結果確認を担当する人。",
          "送付・登録の結果と次の仕事の完了状況をどこで確認し、失敗や未完了のときに誰が対応するか。",
          "試作で使った資料と、期待する結果の見本。",
        ],
        sourceContext: "登壇では、社内のメンバーが自分たちで開発を続けられるように、必要な道具や手順を用意して一緒に作る方法を紹介しています。",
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
        id: 'group-training-work',
        question: 'グループ研修中に、自分の仕事やAIでの作業を進めてもよいですか？',
        answer: 'はい。会場に参加しながら、自分の業務やAIで試したいことに取り組んでいただけます。他の方へのアドバイスから気づいたことも、その場で質問できます。聞き逃した内容は研修時間内に確認していただき、後からの個別の再説明は行いません。',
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
        question: '企業向けAI研修で、自社の仕事を題材にできますか？',
        answer: "はい。社員や業務担当者が日々の仕事で困っている場面を題材にできます。",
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
        answer: "AIを使った経験や担当業務、知りたいことに合わせて、一人ひとりの質問を伺います。自分の疑問をその場で解決することを目指し、他の方への説明も自分の業務に置き換えて学べます。",
        sourceContext: "登壇では、理解度の差から研修の進め方を見直し、質問に応じて実演や操作を組み立てるようにしたと説明しています。",
        references: ['youtube-training', 'youtube-training-demo'],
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
        id: 'initial-consultation-cost',
        question: '初回相談に費用はかかりますか？',
        answer: '初回相談は無料です。具体的な支援のご依頼については、内容と費用を事前にご案内します。',
        references: [],
      },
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
        answer: "期待する成果と、どこまで支援が必要かを整理しておくと話しやすくなります。ご依頼前に、実現できる範囲や必要な改善期間について認識を合わせます。",
        points: [
          "相談、試作品、実際の業務自動化、研修のどこまで必要か。",
          "対象とする仕事、使っているメールやカレンダーなどの道具、参加する人数、希望する時期。",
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
        example: "議事録なら、誰が読むのか、決定事項・担当者・期限など何が必要なのか、未確定の内容をどう扱うかを伝えます。",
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
