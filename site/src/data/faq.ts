import type { EvidenceId, EvidenceSource } from './evidence'
import { articlePath, articles } from './articles'
import { addFaqSupplements } from '../lib/faq-supplements'
import { formatYen, standardFee, operationSummary, pageOverrides, priceUnitLabels, sharedMinimumMonths, site } from '../lib/site-data'
import { akashiAiLab, currentChallenge, hyogoAiLabel } from './works'

const adoption = site.services.find(service => service.slug === 'ai-adoption')
const adoptionPrice = adoption?.prices?.find(price => price.unit === 'month')
if (!adoption || !adoptionPrice?.minimumMonths || !adoption.agreement.duration || !adoption.agreement.conditions?.length) throw new Error('AI導入支援の料金・最低契約期間・契約条件を設定してください。')
const adoptionPriceLabel = `${priceUnitLabels[adoptionPrice.unit]}額${formatYen(adoptionPrice.amount)}（税抜）`
const workflow = site.services.find(service => service.slug === 'workflows')
const workflowAgreementDuration = workflow?.agreement.duration
const monthlyPlans = (workflow?.prices ?? []).filter(price => price.unit === 'month')
if (!workflowAgreementDuration || !monthlyPlans.length || monthlyPlans.some(price => !price.minimumMonths)) throw new Error('AI業務自動化支援の契約期間を設定してください。')
const workflowPriceLabel = monthlyPlans.length === 1
  ? `月額${formatYen(monthlyPlans[0].amount)}（税抜）です。`
  : `${monthlyPlans.map(price => `${price.name}は月額${formatYen(price.amount)}（税抜）から`).join('、')}です。`
const commonWorkflowMinimum = sharedMinimumMonths(monthlyPlans)
const workflowMinimumPeriod = commonWorkflowMinimum
  ? `最低契約期間は${commonWorkflowMinimum}か月です。`
  : `${monthlyPlans.map(price => `${price.name}は最低${price.minimumMonths}か月`).join('、')}です。`

const training = site.services.find(service => service.slug === 'training')
const trainingPrice = training?.prices?.find(price => price.unit === 'two-hours')
const trainingDeliveryNote = training?.agreement.deliveryNote
if (!training || !trainingPrice || !trainingDeliveryNote) throw new Error('AI研修の料金目安と開催条件を設定してください。')

export interface FaqGroup {
  id: string
  title: string
  directoryTitle?: string
  questions: Array<{
    id: string
    question: string
    // FAQ一覧だけに使う、個々の質問に即した検索の手がかり。
    // 次に役立つ質問が明確なときだけ指定。その他の候補は自動で選ぶ。
    nextIds?: readonly string[]
    searchTerms?: string[]
    // 冒頭は質問に直接答える短い文。理由や具体例、条件は後続の短い文やpointsで補う。
    answer: string
    points?: string[]
    example?: string
    sourceContext?: string
    references: EvidenceId[]
    relatedLinks?: { href: string; label: string }[]
    sources?: EvidenceSource[]
  }>
}

const curatedFaqGroups = {
  '/': {
    id: 'questions',
    title: 'サービスの選び方',
    directoryTitle: 'サービスの選び方',
    questions: [
      {
        id: 'choose-service',
        question: 'AIで業務効率化を進めたいとき、どのサービスを選べばよいですか？',
        answer: `自社専用のプラグインやスキル、アプリを開発したい場合は${workflow.title}です。開発せずに既存のAIやツールの設定と仕事の手順を見直す場合は${adoption.title}です。社員が普段の仕事でAIの使い方を学ぶ場合は${training.title}です。`,
        sourceContext: '交流会で、研修・仕組みづくり・アプリ開発などの支援内容を紹介しました。',
        references: ['youtube-event'],
      },
      {
        id: 'akashi-activity',
        question: '明石ではどのようなAIの活動をしていますか？',
        answer: `${hyogoAiLabel}を仲間と立ち上げ、明石でAI交流イベントを主催しています。${akashiAiLab.name}では${akashiAiLab.frequency}、AI活用の質問会や実際に手を動かす勉強会を明石市内で開いています。`,
        example: "2026年12月6日にウィズあかしで「Hyogo AI vol.1」を開催しました。今後も約3か月に1回、大型交流会を開いていく予定です。",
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
        sourceContext: '使う道具は業務の改善につながる方法から考える、という支援方針を動画で紹介しています。',
        references: ['youtube-method'],
      },
      {
        id: 'regional-consultation',
        question: '兵庫県内やほかの地域でもAI導入・業務効率化を相談できますか？',
        answer: `はい。${site.contact.meeting}`,
        sourceContext: '動画では、直接会って話す機会を大切にしながら、距離に応じてオンラインも利用する理由をお話ししています。',
        references: ['youtube-meeting-format'],
        relatedLinks: [{ href: '/contact/#visit-area', label: '対面相談の対応エリアと日程の相談方法' }],
      },
      {
        id: 'combining-services',
        question: 'AI業務自動化支援とAI導入・業務改善支援の違いは何ですか？',
        answer: `違いは、業務に合わせた機能を開発するかどうかです。${workflow.title}は開発あり、${adoption.title}は開発なしです。`,
        points: [
          `${workflow.title}では、${workflow.guideDescription}`,
          `${adoption.title}では、${adoption.guideDescription}`,
          `既存のプラグインを設定して使う場合や、標準機能でできる自動化も${adoption.title}に含みます。自社専用のプラグインやスキルを新しく作る場合は${workflow.title}です。`,
          '両方が必要な場合は、設定で済む部分と開発する部分に分けて、着手前に範囲と費用を確認します。',
        ],
        example: `同じ「日報を自動化したい」というご相談でも、今のフォームの通知設定で済むなら${adoption.title}です。上司の承認後に日報の作業人数を工事台帳に転記する機能を新たに開発するなら${workflow.title}です。`,
        sourceContext: '動画では、目的や課題を先に整理し、今あるツールを活用するか新しい仕組みを導入するかを考える進め方を紹介しています。日報は支援を選ぶときの例です。',
        references: ['youtube-existing-or-new', 'youtube-consultation-options', 'youtube-event', 'youtube-training'],
      },
    ],
  },
  '/services/ai-adoption/': {
    id: 'getting-started',
    title: 'AI導入のポイント',
    directoryTitle: 'AI導入',
    questions: [
      {
        id: 'ai-adoption-operation-fee',
        searchTerms: ['運用支援', '保守費用', '別途見積もり', '追加開発'],
        question: 'AI導入・業務改善の後も、調整や機能追加を相談できますか？',
        answer: `${operationSummary}${site.operationSupport.included}${site.operationSupport.extra}`,
        references: [],
      },
      {
        id: 'before-choosing',
        question: '明石・神戸など兵庫県内でAI導入を検討しています。何をAIに任せるか決まっていなくても相談できますか？',
        answer: "はい。兵庫県内と大阪市周辺では、対面でもご相談いただけます。見直したい仕事が一つあれば、そこから相談できます。",
        points: [
          "普段は誰が、何を使って進めているか。",
          "どの場面で時間や手間がかかるか。",
        ],
        example: "例えば日報なら、一日分のメモで下書きを試し、確認や提出まで含めて手間を比べます。",
        references: ['x-discovery', 'youtube-hearing'],
      },
      {
        id: 'adoption-price-and-duration',
        searchTerms: ['標準支援期間', '最低利用期間', '契約は何ヶ月'],
        question: 'AI導入・業務改善支援の費用や期間はどのくらいですか？',
        answer: `標準の支援期間は${adoptionPrice.standardMonths}か月です。基本料金は${adoptionPriceLabel}です。${standardFee(adoptionPrice)}${adoption.agreement.duration}最低契約期間は${adoptionPrice.minimumMonths}か月です。${site.toolPolicy.usageFeeNote}`,
        points: adoption.agreement.conditions,
        example: adoption.agreement.scopeNote,
        references: [],
      },
      {
        id: 'ai-not-used',
        nextIds: ['measure-first-trial', 'fit-for-ai', 'combining-services'],
        searchTerms: ['社内に定着しない', '使ってくれない', '活用が進まない', '使われない'],
        question: 'AIを導入したのに社員が使わない場合も相談できますか？',
        answer: 'はい。最近の仕事を一つ取り上げ、どこで以前の手順に戻ったのか、その理由を担当者に伺います。',
        points: [
          '入力が二度手間なら、今使っているフォームの記録をそのまま使えるかを調べます。',
          '確認に時間がかかるなら、誰がどの項目を確かめるか決めます。',
          '次に同じ作業をするとき、担当者が一人で進められたか、転記や手直しが減ったかを確かめます。負担が残れば設定や手順を調整します。',
        ],
        example: '例えば、メールのたびにAIへ本文を貼り付ける手間が残る場合、受信時に返信案を準備する方法も検討します。独自の連携機能が必要な場合は、業務自動化支援の範囲と費用を事前に相談して決めます。',
        references: [],
      },
      {
        id: 'fit-for-ai',
        question: '今の仕事にAIが向いているか、どう判断しますか？',
        answer: "減らしたい手間やミスを一つ決め、既存のAIを使う方法と、既存システムの機能や業務手順の見直しで改善する方法を比べます。使う人が新しい操作を覚える時間や、他の担当者の負担も含め、会社全体で業務が改善されるかを考えます。",
        example: "今のExcelで作業がスムーズに進んでいる場合は、AIを加えることでかえって手間が増えないかを確かめ、今の方法を残すこともあります。AIを使いたい方と、使うことに乗り気でない方がいる場合は、それぞれの意見を伺い、どの作業までAIを使うかを一緒に決めます。",
        sourceContext: "動画では、既存ツールの活用、新しいAIの導入、担当者の負担や会社全体の効果の判断について話しています。noteでもExcelや手書きなどを含めた手段の選び方を紹介しています。",
        references: ['youtube-existing-or-new', 'youtube-company-wide-benefit', 'note-task-discovery-20261212', 'note-adoption-scope-20261225'],
      },
      {
        id: 'choose-ai-plan',
        searchTerms: ['有料版', '課金が必要', '無料プラン'],
        question: '業務でAIを試すときに有料プランは必要ですか？',
        answer: "個人ならまず無料枠で試し、企業では管理のしやすい有料のチーム向けプランをおすすめしています。必要な機能や利用上限、社内ルールに応じて選びます。",
        points: [
          "個人で使うなら、まず無料枠で試し、必要な機能があるときや、利用上限で作業が止まるときに有料を検討する。",
          "企業で使うなら、設定管理や一括請求のしやすさから、有料のチーム向けプランを勧めています。",
        ],
        references: ['x-ai-plan', 'x-company-plan', 'youtube-ai-plan'],
      },
      {
        id: 'measure-first-trial',
        question: '業務改善を試した結果は、何を見て判断しますか？',
        answer: "次の仕事に進めるまでの時間や手間、ミスを比べます。同じ業務を使い、作成後の確認・提出・引き継ぎまで確かめます。",
        points: [
          "時間を比べるなら、AIが作った内容の確認、手直し、提出・共有までにかかる時間も含める。",
          "ミスを減らしたいなら、誤りや記入漏れが出た資料と、後の作業に伝わらなかった情報を記録する。",
        ],
        sourceContext: "動画では、AIとのやり取りに時間を使いすぎた経験を振り返り、手直しにかかる時間も比べる考え方を話しています。",
        references: ['youtube-compare-manual-time'],
      },
      {
        id: 'no-ai-specialist',
        searchTerms: ['AI担当者がいない', '専門部署がない'],
        question: '社内にAIに詳しい人がいない場合、誰が相談に参加するとよいですか？',
        answer: "普段その仕事をしている方が参加すると、具体的な流れを確認できます。",
        example: "別の方が出来上がった資料や結果を確認している場合は、その方が何を見ているかも材料になります。",
        sourceContext: '動画では普段の一日の仕事の流れを聞く、という支援の出発点を説明しています。',
        references: ['youtube-hearing'],
      },
      {
        id: 'choose-a-small-trial',
        question: 'いくつか困りごとがあるとき、どの業務から試すと判断しやすいですか？',
        answer: "仕事で普段使っている資料を一つ用意でき、担当者が結果を確かめられる作業から始めます。",
        example: "例えば日報なら、一日分のメモで既存の様式やAIの下書きを試します。提出・上司の判断・翌日の予定や対応事項へつなぐ手順を整え、手間を比べます。",
        sourceContext: "動画では、日々繰り返す仕事を小さく分け、人が行う部分とAIに任せる部分を決める進め方を紹介しています。",
        references: ['youtube-small-recurring-task'],
      },
    ],
  },
  '/services/workflows/': {
    id: 'building-workflows',
    title: 'AI業務自動化支援について',
    directoryTitle: 'AI業務自動化',
    questions: [
      {
        id: 'workflows-operation-fee',
        searchTerms: ['運用支援', '保守費用', '別途見積もり', '追加開発'],
        question: '自動化の仕組みを導入した後も、調整や機能追加を相談できますか？',
        answer: `${operationSummary}${site.operationSupport.included}${site.operationSupport.extra}`,
        references: [],
      },
      {
        id: 'inquiry-approval',
        nextIds: ['try-a-prototype', 'requirements-before-building', 'daily-report-next-action'],
        searchTerms: ['問い合わせ対応', 'メールの自動返信', '対応漏れ', '毎回指示する'],
        question: '毎回AIに指示しなくても、問い合わせの返信案を用意できますか？',
        answer: 'はい。連携に必要な機能と権限があれば、メールの受信やフォームの送信をきっかけに処理を始められます。',
        example: '例えば、AIが返信案を作り、担当者が宛先・文面・日程を確認します。承認後に返信し、確定した日程を予定表に登録します。情報が足りないときは送信を保留し、未対応のまま期限が近づいたら担当者に知らせます。',
        references: [],
      },
      {
        id: 'try-a-prototype',
        searchTerms: ['試作', 'プロトタイプ', '導入前に試したい'],
        question: '本格的に作る前に、使えるか試せますか？',
        answer: "ご相談内容やご希望に合わせて、試作の必要性と実施範囲を調整します。試作を行う場合は、実際の担当者と結果を確認し、完成の基準をすり合わせます。",
        points: [
          "普段の資料から、必要な内容がそろうか。",
          "資料に不足がある場合に、担当者が確認する箇所を見つけられるか。",
          "連絡や予定登録を含む場合は、確認用の宛先・予定で処理結果を確かめられるか。",
        ],
        sourceContext: "動画とnoteでは、作る前に完成の基準を試作品で見える形にして合わせる考え方を紹介しています。",
        references: ['youtube-prototype', 'note-prototype-expectations'],
      },
      {
        id: 'skills-harness-plugins',
        searchTerms: ['会議後の送信'],
        question: '会議が終わったら、議事録の送付や予定登録、リマインドまで自動化できますか？',
        answer: "必要な機能や権限があり、社内ルールに合う場合は自動化できます。Google Meetでは、文字起こしが利用可能になった時点を起点にできます。議事録の作成からメール送信、予定やタスク登録までをつなぎます。リマインドも含め、実現可能な範囲を個別に相談します。",
        points: [
          "決定事項・担当者・期限を議事録にまとめ、確定していない内容や宛先を承認する人が確認できるようにする。",
          "合意した範囲でメールを送り、確定した予定や次の仕事を利用中のカレンダーやタスク管理に登録する。",
          "仕事の完了状況を連携できる場合は、期限前や次の会議前に未完了の仕事だけを担当者へ通知する。",
        ],
        sourceContext: '会議後の作業は想定例です。Googleの公式資料で各機能の条件を確認できます。',
        references: ['google-meet-events', 'google-meet-artifacts', 'google-gmail-sending', 'google-calendar-events'],
      },
      {
        id: 'minimum-service-period',
        nextIds: ['included-workflow-support'],
        searchTerms: ['標準支援期間', '最低契約期間', '最低利用期間', '契約は何ヶ月'],
        question: 'AI業務自動化支援の契約期間はどのくらいですか？',
        answer: `標準の支援期間は${monthlyPlans[0].standardMonths}か月です。${monthlyPlans.map(standardFee).join('')}${workflowAgreementDuration}${workflowMinimumPeriod}`,
        sourceContext: '動画は実務で使いながら改善する理由と、数か月単位で調整するという考え方を紹介しています。現在の契約条件は上記の案内をご確認ください。',
        references: ['youtube-workflow-feedback-cycle', 'youtube-workflow-practical-use-20261222'],
      },
      {
        id: 'daily-report-next-action',
        question: '日報をAIで作成した後、上司への提出や翌日の予定登録まで効率化できますか？',
        answer: 'はい、必要な機能・権限や承認条件がそろえば可能です。AIで進捗・課題・対応案を日報にまとめます。上司が確認して決めた予定はカレンダーへ登録します。担当・期限はタスクにして関係者に共有します。未確定の項目は確認待ちにします。',
        sourceContext: "動画では、カレンダーなどから日報の元になる情報を集め、足りない情報を人が補う考え方を紹介しています。",
        references: ['youtube-daily-report-input'],
      },
      {
        id: 'included-workflow-support',
        nextIds: ['minimum-service-period', 'requirements-before-building', 'try-a-prototype'],
        searchTerms: ['業務自動化', 'AI業務自動化支援', '自動化の料金', '月々のサポート'],
        question: '月額料金には、どのような対応が含まれますか？',
        answer: `基本料金は${workflowPriceLabel}${site.toolPolicy.usageFeeNote}構築後の調整・改善支援と、以下の対応が含まれます。`,
        points: workflow.agreement.conditions,
        example: workflow.agreement.scopeNote,
        references: [],
      },
      {
        id: 'requirements-before-building',
        searchTerms: ['開発の事前準備', '要件が決まっていない'],
        question: '業務自動化やシステム・アプリ開発を相談する際に、何を伝えればよいですか？',
        answer: "最初は困っている仕事や目指す成果、ご希望を共有できる範囲でお聞かせください。契約後に業務の詳細を伺い、実行する範囲や人が判断する範囲、完了の基準などを一緒に具体化します。",
        points: [
          "会議終了・フォーム送信・指定時刻など、仕事が始まる条件と普段使う資料・道具。",
          "AIに使わせる情報と操作の権限、社内で承認が必要な範囲。",
          "結果を受け取る人と、完了状況を確認する方法、期限や通知の条件。",
        ],
        sourceContext: '無料相談の動画では、普段の仕事から開発や既存の方法を一緒に考える流れを紹介しています。仕組みづくりの動画とnoteでは、目的・完了条件や導入時の設定・運用について話しています。',
        references: ['youtube-consultation-options', 'youtube-workflow-criteria', 'note-adoption-expectations'],
      },
      {
        id: 'build-company-knowledge',
        searchTerms: ['社内のノウハウ', '社内の知識を残したい'],
        question: '自社のナレッジを蓄積し、業務自動化に活用できますか？',
        answer: 'はい、自社のナレッジを業務自動化に活用できます。対象業務や連携する工程に応じて、実務で得た知見を蓄積します。AIが次の仕事で参照できる仕組みを構築します。',
        points: [
          '既存の業務手順・判断基準・対応例を整理する。',
          '実行結果や人が修正した内容・理由を記録する。',
          '以前の指示と新しい指示が違う場合は、どちらを優先するかをお客様と一緒に決める。',
          '確認した知見でナレッジを更新し、次の業務で効率や精度を確かめる。',
        ],
        sourceContext: "参考資料は、業務の手順・資料をまとめる考え方、SNS原稿の修正差分の再利用、蓄積した情報の矛盾解消、指示が食い違うときの優先順位の決め方をそれぞれ紹介しています。",
        references: ['note-harness-package', 'youtube-writing', 'note-remove-contradictions', 'note-instruction-priority'],
      },
      {
        id: 'improve-ai-accuracy',
        question: '業務で使うAIの精度を上げるには何が必要ですか？',
        answer: '実務で使い続け、誤りや抜け、手直しした点を共有することが必要です。必要な結果の基準、参照資料、AIへの指示、検証方法を整えます。修正前後の結果を比べながら改善します。',
        points: [
          '元の資料と照らして事実、数値、必要な項目を確かめます。',
          '決まった形式は自動で検査し、内容の判断や重要な操作は担当者による確認を組み込みます。',
          '普段と例外の両方で試し、同じ記録から修正前後の結果、時間や費用を比較します。',
        ],
        sourceContext: '動画では、完成形と出力の差をAIにも分析させ、指示の矛盾を整理して再検証する方法や、指定文字数をプログラムで確かめる例を紹介しています。',
        references: ['youtube-quality-feedback', 'youtube-quality-programmatic-check', 'note-harness-evaluation', 'note-harness-overevaluation', 'youtube-workflow'],
        relatedLinks: [{ href: '/articles/review-an-ai-workflow/', label: 'AIの出力を分析して精度を上げる具体的な方法' }],
      },
      {
        id: 'review-ai-writing',
        question: 'AIで下書きを作るとき、自分の言葉をどう残しますか？',
        answer: "自分が話した内容から下書きを作り、公開前に自分の言葉で手直しします。",
        example: "下書きと公開した文章を見比べ、繰り返す修正とその理由を次の指示に反映します。",
        sourceContext: "noteでは、自分の話した言葉をAIで整え、本人が修正して発信する進め方を紹介しています。",
        references: ['youtube-writing', 'note-own-words-edit'],
      },
      {
        id: 'handover-for-team',
        question: 'チームでAIを使うとき、担当者による成果のばらつきを減らすにはどうすればよいですか？',
        answer: 'AIの利用経験や業務知識が異なる人を想定し、誰が使っても必要な成果を安定して得られるように、仕組みを設計・検証します。',
        points: [
          'AIを使い慣れた人から初めて使う人、業務経験の浅い人からベテランまでを想定し、異なる入力や利用場面で試します。',
          '期待する成果を基準に、AIへの指示、参照するナレッジや処理の仕組みを改善します。修正後は、以前うまくいった入力でも必要な結果が得られるかを確かめます。',
          '実際に担当者に使ってもらい、操作手順・成果の確認方法を共有し、現場の意見をもとに改善を続けます。確認の基準は業務の重要度に応じて決めます。',
        ],
        example: '以前は一つの仕組みを作るために何百回も質問し、10回中8回の成功を一つの目標に検証してきました。チームでの運用では、使いながら調整する期間として3か月から半年ほどを見込む考え方を紹介しています。必要な基準や期間は対象業務に応じて異なります。',
        sourceContext: '動画では、個人利用とチーム利用の違い、条件を変えた検証と再確認、実務で使いながら改善する方法を紹介しています。',
        references: ['youtube-team-ai-usage', 'youtube-team-ai-testing', 'youtube-team-ai-improvement'],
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
        nextIds: ['training-format', 'training-with-own-work', 'training-company-rules'],
        searchTerms: ['社員研修', '社内研修', '生成AI研修', '法人研修', '研修料金'],
        question: '法人向けAI研修の料金と開催方法は？',
        answer: `料金は${priceUnitLabels[trainingPrice.unit]}${formatYen(trainingPrice.amount)}（税抜）からです。${trainingDeliveryNote}${training.agreement.estimate}${site.toolPolicy.usageFeeNote}`,
        sourceContext: '動画では、参加者の様子から疑問に気づき、その場で声をかけられることが対面研修の良さだとお話ししています。',
        references: ['youtube-training-reactions'],
      },
      {
        id: 'group-training-work',
        question: 'グループ研修中に、自分の仕事やAIでの作業を進めてもよいですか？',
        answer: 'はい。2時間を自分の業務に充てていただくことを前提としています。仕事を進める中で疑問が生じたら質問し、必要に応じて助言や実演を受け、その場で試すことができます。他の方への回答も参考にできます。',
        sourceContext: '動画では、待ち時間に業務を進め、必要なときに相談できるグループ研修の進め方を紹介しています。',
        references: ['youtube-training-work-time'],
      },
      {
        id: 'training-format',
        nextIds: ['training-with-own-work', 'different-training-levels', 'training-company-rules'],
        searchTerms: ['カリキュラム', '講座内容', '研修で学べること'],
        question: 'AI研修では決まった内容を学びますか？',
        answer: "固定のカリキュラムはありません。会社ごとに扱う資料や手順が違うため、参加者がそれぞれ自分の仕事を進めながら、困ったところで質問します。",
        sourceContext: '動画では、固定の研修内容から一人ひとりの仕事の相談へ切り替えた理由を話しています。',
        references: ['youtube-training-consultation-format'],
      },
      {
        id: 'group-training-rules',
        searchTerms: ['途中退出', '遅刻', '早退'],
        question: '研修中の入退室や会話、参加時のルールはありますか？',
        answer: 'はい。研修時間中の入退室や会話には基本ルールがあります。各自が仕事に集中でき、質問や回答を共有できる場を目指します。開催前に企業のルールに合わせて協議します。',
        points: training.agreement.conditions,
        sourceContext: '動画では、研修の待ち時間は各自の業務を進め、質問のときに話を聞く進め方を紹介しています。具体的な参加ルールは上記の内容をもとに開催前に協議します。',
        references: ['youtube-training-work-time'],
      },
      {
        id: 'training-company-rules',
        searchTerms: ['自社ルール', '社内規定に合わせたい'],
        question: '会社独自のルールに合わせて研修を開催できますか？',
        answer: 'はい、会社独自のルールに合わせて調整できます。利用できるAI、情報の取り扱い、入退室や会話などを事前に協議します。',
        references: ['youtube-company-rules'],
        relatedLinks: [{ href: '/contact/', label: '研修の開催方法を相談する' }],
      },
      {
        id: 'training-with-own-work',
        searchTerms: ['研修に仕事を持ち込みたい', '自社の実務'],
        question: '企業向けAI研修で、自社の仕事を題材にできますか？',
        answer: "はい。社員や業務担当者が普段の仕事を進めながら、AI活用で困っている場面を相談できます。",
        example: "例えば報告書なら、元の資料と必要な項目をAIに伝えます。下書きを確認し、提出先と次に行う作業へつなぐ方法も考えます。",
        references: ['youtube-training'],
      },
      {
        id: 'interactive-training',
        searchTerms: ['ハンズオン', '実際に操作', '自分で試す'],
        question: '研修は実演を見る形式ですか、自分でも操作しますか？',
        answer: "実演と参加者による操作を、質問に応じて使い分けます。",
        references: ['youtube-training-demo'],
      },
      {
        id: 'ask-ai-more-clearly',
        question: 'AIの回答がずれたとき、研修ではどう直しますか？',
        answer: "欲しかった結果とAIの回答を並べて、必要な資料、指示、確認項目のどこに原因があるかを探します。",
        example: "例えば報告書の提出先や長さが伝わっていなければ、その条件を足してもう一度試します。",
        sourceContext: "動画では背景・目的・目標・完了条件の伝え方を、noteでは指示や蓄積した情報の矛盾を解消する考え方を紹介しています。",
        references: ['youtube-workflow-criteria', 'note-remove-contradictions'],
      },
      {
        id: 'different-training-levels',
        searchTerms: ['初心者', '未経験', '研修のレベル', '経験差'],
        question: '研修の参加者で、AIの使用経験に差がある場合はどう進めますか？',
        answer: "AIを使った経験や担当業務、知りたいことに合わせて、一人ひとりの質問を伺います。自分の疑問をその場で解決することを目指し、他の方への説明も自分の業務に置き換えて学べます。",
        references: ['youtube-training', 'youtube-training-peer-learning'],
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
        sourceContext: '本人がSNS原稿を修正して差分を次回の投稿に生かした実践を紹介しています。',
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
        references: ['note-hyogo-origin', 'peatix-hyogo-group'],
      },
      {
        id: 'hyogo-ai-participation',
        nextIds: ['article-hyogo-next', 'activities-choose'],
        searchTerms: ['初心者', '未経験'],
        question: 'AIを学び始めたばかりでも、明石のHyogo AI交流会に参加できますか？',
        answer: 'はい。AIを学び始めた方、仕事でAIを使う方、学生の方も歓迎しています。開催日や参加方法はHyogo AIのPeatixで確認できます。',
        references: ['peatix-hyogo-group'],
      },
      {
        id: 'event-feedback',
        nextIds: ['article-hyogo-next', 'activities-choose'],
        searchTerms: ['交流会の感想'],
        question: '明石のAI交流会で、参加者からどんな要望がありましたか？',
        answer: "実例トークをもっと長く聞きたいという要望が最も多くありました。相談できる時間や場所がほしいという声が続きました。",
        sourceContext: 'noteには12月6日に開いたAIイベントのアンケート結果が記録されています。',
        references: ['youtube-event-feedback', 'note-event-survey-results'],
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
        nextIds: ['discuss-scope-and-cost', 'consultation-preparation', 'sensitive-materials'],
        searchTerms: ['初回無料相談', '相談料', '無料相談', '初めの相談'],
        question: '初回相談に費用はかかりますか？',
        answer: `${site.contact.initialConsultation}具体的なご要望は、相談フォームからお知らせください。`,
        references: [],
        relatedLinks: [{ href: '/contact/#intake-title', label: '相談フォームへ' }],
      },
      {
        id: 'consultation-preparation',
        searchTerms: ['初めての相談', '事前準備', '何から相談'],
        question: '相談したいことがまだ漠然としていても大丈夫ですか？',
        answer: 'はい。例えば毎週の報告書づくりなど、手間に感じる仕事を一つ挙げてください。1日の仕事の流れや、1か月の中で時間がかかる業務を伺い、見直す箇所を一緒に整理します。思いつく範囲でお話しいただければ大丈夫です。',
        sourceContext: '無料相談で最初に聞く内容と、相談前に準備しておくと話が進めやすい内容を動画で紹介しています。',
        references: ['youtube-initial-consultation', 'youtube-consultation-preparation', 'note-task-discovery-20261212'],
      },
      {
        id: 'consultation-in-person',
        searchTerms: ['訪問相談'],
        question: '対面での相談を大切にしているのはなぜですか？',
        answer: '普段の作業を一緒に見ながら話すと、相談の前には思い浮かばなかった困りごとにも気づけるからです。',
        sourceContext: 'お店や会社を訪ねたとき、雑談をきっかけに、その場で働く方にも話を聞けた経験を動画で紹介しています。',
        references: ['youtube-workplace-conversation'],
      },
      {
        id: 'sensitive-materials',
        searchTerms: ['機密資料', '相談で資料は必須', '資料を見せたくない'],
        question: '普段の作業を説明するとき、社内資料を共有する必要はありますか？',
        answer: "初回相談では社内資料の共有は必須ではありません。作業の流れと困っている箇所を説明できれば十分です。",
        example: "具体例を用意する場合は、社内の共有ルールを確認し、個人名や取引先名を伏せたサンプルを使います。",
        sourceContext: "noteでは、会社でAIに渡せる情報の範囲を決める考え方を紹介しています。",
        references: ['site-privacy', 'note-info-sharing-boundaries'],
      },
      {
        id: 'discuss-scope-and-cost',
        searchTerms: ['相談で話すこと', '相談のときに伝えること'],
        question: '初回相談では、どんな内容を伝えればよいですか？',
        answer: "困っている仕事や目指す成果、ご希望の時期など、分かる範囲でお聞かせください。契約前に支援の方向性・費用をご案内し、契約後に業務の詳細を確認しながら必要な支援内容を具体化します。",
        points: [
          "既存ツールや業務手順の見直し、独自システム・アプリや自動化の開発、社員向け研修のどこまで必要か。",
          "対象とする仕事、使っているメールやカレンダーなどの道具、参加する人数、希望する時期。",
        ],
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
        answer: "手間やミスが繰り返し発生する仕事から見直します。手間が重なっている場面を一つ書き出し、いつ誰が困るかを確認します。",
        example: "例えば、同じ情報の転記、文章の下書き、担当者ごとに異なる確認手順です。",
        sourceContext: '普段の仕事の流れを聞いて改善できる作業を考える方針を紹介しています。',
        references: ['x-discovery', 'youtube-hearing'],
      },
      {
        id: 'first-ai-request',
        question: 'AIへの指示に、どんな情報を入れますか？',
        answer: "作る目的、元の資料、できあがりの条件をAIに伝えます。",
        example: "議事録なら、読む人と必要な決定事項・担当者・期限を伝えます。未確定の内容をどう扱うかも決めます。",
        sourceContext: "背景・目的・目標・完了条件を伝える解説動画と、日報の形式・必要な内容・読み手を決める実例の動画です。",
        references: ['youtube-workflow-criteria', 'youtube-daily-report-criteria'],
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
        sourceContext: "動画の日報の例では、カレンダーに記録されていない情報は人がAIに伝える必要があると説明しています。",
        references: ['youtube-daily-report-missing'],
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
        sourceContext: '動画では、指示を一つ変えるたび、同じ指示で10回ずつ成果物を出して確かめていた経験を話しています。',
        references: ['youtube-quality-repeat-test'],
      },
    ],
  },
  // 各ページの内容に即した質問と、参照できる発信・次のページ。
  '/works/akashi-ai-lab/': {
    id: "akashi-lab-questions",
    title: "よくある質問",
    directoryTitle: "明石AIラボ",
    questions: [
      {
        id: "akashi-lab-what",
        question: "明石AIラボではどんなことを学べますか？",
        answer: "AIの使い方や、自分の仕事で活用する方法を学べます。質問会を中心に、Claude Codeなどを使った実践勉強会も開催しています。",
        references: [
          "youtube-akashi-question-format",
          "note-claude-study"
        ]
      },
      {
        id: "akashi-lab-frequency",
        question: "勉強会はどのくらいの頻度で開催していますか？",
        answer: "明石市内で毎月2回ほど、継続して対面の勉強会を開催しています。最新の日程・参加条件・参加費はPeatixでご確認ください。",
        references: [
          "youtube-akashi-frequency",
          "peatix-akashi-ai-lab"
        ]
      },
      {
        id: "akashi-lab-beginner",
        searchTerms: ['初心者', '未経験'],
        question: "AIを使った経験が浅くても参加できますか？",
        answer: "はい。AIの使い方で分からないことや試したいことを持ち寄れます。経験が異なる方の質問からも学べる形式です。",
        sourceContext: '勉強会での質問の様子と、直接顔を合わせると疑問を口にしやすいと感じた理由を、それぞれの動画で紹介しています。',
        references: ['youtube-akashi-question-format', 'youtube-in-person-learning']
      },
      {
        id: "akashi-lab-own-task",
        question: "自分の仕事や作りたいものを持ち込めますか？",
        answer: "質問会や実践勉強会には、自分の仕事や試したいものを持ち込めます。指示の出し方や作業で困ったことを相談できます。開催回によって内容が異なるので、案内をご確認ください。",
        references: [
          "note-claude-study",
          "akashi-workshop-may"
        ]
      },
      {
        id: "akashi-lab-peer",
        question: "他の方の質問も聞けますか？",
        answer: "はい。グループで行う質問会では、他の方の質問と回答からも自分の業務に役立つ方法を学べます。",
        references: [
          "youtube-akashi-peer-learning"
        ]
      },
      {
        id: "akashi-lab-parent",
        searchTerms: ['子どもと参加'],
        question: "親子で参加できる勉強会もありますか？",
        answer: "親子で参加する勉強会の開催実績があります。2026年10月17日には、親子で一つのゲームを作り、遊びながら改善する勉強会を開催しました。次回の開催日や参加条件はPeatixでご確認ください。",
        references: [
          "youtube-parent-game-workshop",
          "youtube-parent-game-process"
        ],
        relatedLinks: [
          {
            href: "/articles/parent-child-ai-game-workshop/",
            label: "親子でAIゲームづくりの様子を読む"
          }
        ]
      },
      {
        id: "akashi-lab-company",
        question: "会社で同じような実務型の研修を依頼できますか？",
        answer: "はい、法人向けの実務型AI研修をご依頼いただけます。社員が2時間の中で自分の仕事を進め、必要なときに質問・助言を受ける形式です。",
        references: [
          "youtube-training-consultation-format"
        ],
        relatedLinks: [
          {
            href: "/services/training/",
            label: "法人向けAI研修の内容を見る"
          }
        ]
      }
    ]
  },
  '/works/practice/': {
    id: "practice-questions",
    title: "よくある質問",
    directoryTitle: "AI勉強会・登壇・実践活動",
    questions: [
      {
        id: "practice-study-frequency",
        question: "明石では継続的にAI勉強会を開催していますか？",
        answer: "明石市内で毎月2回ほど、AI質問会や実践勉強会を継続して開催しています。明石商工会議所での開催案内は明石じゃーなるにも掲載されました。",
        references: [
          "youtube-akashi-frequency",
          "akashi-workshop"
        ],
        relatedLinks: [
          {
            href: "/works/akashi-ai-lab/",
            label: "勉強会・参加方法を見る"
          }
        ]
      },
      {
        id: "practice-training-method",
        searchTerms: ['生成AI研修', '社員研修'],
        question: "AI研修ではどのように実際の仕事を進めますか？",
        answer: "各自の仕事を進める時間を設け、必要なときにAI活用について質問・相談できる形式です。",
        references: [
          "youtube-training-consultation-format",
          "youtube-training-peer-learning"
        ],
        relatedLinks: [
          {
            href: "/services/training/",
            label: "研修の進め方と料金を見る"
          }
        ]
      },
      {
        id: "practice-in-house",
        question: "自社の業務に合わせたアプリ開発も依頼できますか？",
        answer: "はい。AI業務自動化支援で、業務に合わせたアプリやシステム、プラグインやスキルなどを開発します。普段の仕事や必要な機能を伺い、開発や試作の範囲を調整します。",
        references: ["youtube-hearing"],
        relatedLinks: [
          {
            href: "/services/workflows/",
            label: "AI業務自動化支援を見る"
          }
        ]
      },
      {
        id: "practice-sns",
        question: "SNS原稿の改善では何を工夫しましたか？",
        answer: "動画から原稿の下書きを作り、自分で直した箇所と理由を次の指示に反映しました。",
        sourceContext: '文章を手直しし、差分を次回に生かす方法を動画で説明しています。仕組みを実用できるまで改善した経験も紹介しています。',
        references: [
          "youtube-writing"
        ],
        relatedLinks: [
          {
            href: "/articles/review-an-ai-workflow/",
            label: "AIの精度改善の方法を読む"
          }
        ]
      },
      {
        id: "practice-evaluation",
        question: "自動化の仕組みを作るとき、どう品質を確認しますか？",
        answer: "形式や必須項目と内容の良し悪しを分けて確認し、評価にかかる負担も見ながら改善します。",
        sourceContext: "動画では、評価基準を設け、文字数のように明確な条件はプログラムで確かめる方法を紹介しています。",
        references: [
          "youtube-quality-programmatic-check",
          "note-harness-evaluation",
          "note-harness-overevaluation"
        ]
      }
    ]
  },
  '/works/': {
    id: "activities-questions",
    title: "よくある質問",
    directoryTitle: "活動・発信",
    questions: [
      {
        id: "activities-choose",
        question: "勉強会と交流会はどう選べばよいですか？",
        answer: "自分の仕事やAIの疑問を相談したい方は明石AIラボへ。活用事例を聞き、情報交換したい方はHyogo AIの開催案内をご覧ください。",
        references: [
          "youtube-akashi-question-format",
          "peatix-hyogo-group"
        ],
        relatedLinks: [
          {
            href: "/works/akashi-ai-lab/",
            label: "明石AIラボ"
          },
          {
            href: "/works/hyogo-ai/",
            label: "Hyogo AI"
          }
        ]
      },
      {
        id: "activities-company",
        question: "地域で開催している活動を会社の研修につなげられますか？",
        answer: "はい。地域の学びを、参加者の仕事を題材にした法人向けAI研修につなげられます。開催方法は企業の状況に合わせてご相談いただけます。",
        references: [
          "youtube-training-consultation-format"
        ],
        relatedLinks: [
          {
            href: "/services/training/",
            label: "法人向けAI研修"
          }
        ]
      }
    ]
  },
  '/about/': {
    id: "business-questions",
    title: "よくある質問",
    directoryTitle: "事業概要",
    questions: [
      {
        id: "business-support",
        question: "どのような仕事を相談できますか？",
        answer: "議事録、日報、報告書、問い合わせ対応など、時間や手間がかかる業務をご相談いただけます。業務の手順を伺い、既存のAI・ツールや業務の進め方の改善、独自システム・アプリや自動化の開発、実務型の研修から合う方法を一緒に考えます。",
        sourceContext: '普段の業務を聞き、課題を解決できる方法を選ぶことを支援の出発点としています。',
        references: [
          "youtube-hearing",
          "youtube-method"
        ],
        relatedLinks: [
          {
            href: "/services/",
            label: "支援内容と料金"
          }
        ]
      },
      {
        id: "business-area",
        searchTerms: ['遠方から相談', '県外から相談', '対応エリア', '訪問エリア', '訪問先', '市外', '訪問エリア外'],
        question: "明石市以外でも、対面で相談できますか？",
        answer: "はい。神戸市や姫路市、伊丹市など、明石市以外でも対面でご相談いただけます。ご希望の場所と日時をお知らせください。移動時間を確認のうえ、日程を調整します。",
        sourceContext: '動画では、遠方の方とのオンラインでの打ち合わせにも触れています。',
        references: ['youtube-meeting-format'],
        relatedLinks: [
          {
            href: "/contact/#visit-area",
            label: "対面相談の場所と候補日時の伝え方"
          }
        ]
      }
    ]
  },
  '/about/approach/': {
    id: "approach-questions",
    title: "よくある質問",
    directoryTitle: "支援方針",
    questions: [
      {
        id: "approach-first",
        question: "AIで改善する仕事はどう選びますか？",
        answer: "負担が大きく、改善結果を確かめられる仕事を選びます。仕事の開始条件、資料、次に受け取る人を伺い、負担の原因を整理します。",
        sourceContext: '動画では、一日の仕事の流れを聞くことと、業務改善を目的に手段を選ぶ考え方を紹介しています。',
        references: [
          "youtube-hearing",
          "youtube-method"
        ],
        relatedLinks: [
          {
            href: "/articles/find-the-first-task/",
            label: "最初の仕事の選び方"
          }
        ]
      },
      {
        id: "approach-feedback",
        question: "仕組みができた後はどう改善しますか？",
        answer: "実際に使っていただき、利用結果や手直しの理由を共有いただきます。その結果から仕組みを改善し、再び試す流れを重ねます。",
        references: [
          "youtube-workflow-feedback-cycle",
          "youtube-workflow-improvement-period"
        ],
        relatedLinks: [
          {
            href: "/services/workflows/",
            label: "AI業務自動化支援"
          }
        ]
      }
    ]
  },
  '/about/profile/': {
    id: "profile-questions",
    title: "よくある質問",
    directoryTitle: "代表紹介",
    questions: [
      {
        id: "profile-experience",
        question: "どのような経験をAI活用支援に生かしていますか？",
        answer: "建設業の現場管理、ソフトウェア開発・品質管理の経験を生かしています。現場の仕事と課題を聞いて、AIの活用方法を考えます。",
        sourceContext: '登壇で現場監督からシステム開発に転じた経緯と、普段の仕事の流れを聞く支援方針を紹介しました。',
        references: [
          "youtube-career",
          "youtube-hearing"
        ]
      },
      {
        id: "profile-community",
        question: "地域ではどのような活動をしていますか？",
        answer: "明石AIラボで毎月2回ほどAI勉強会を開催しています。仲間と立ち上げたHyogo AIでも地域のAI交流会を開催しています。",
        references: [
          "youtube-akashi-frequency",
          "note-hyogo-origin"
        ],
        relatedLinks: [
          {
            href: "/works/",
            label: "活動一覧"
          }
        ]
      }
    ]
  },
  '/articles/': {
    id: "readings-index-questions",
    title: "よくある質問",
    directoryTitle: "読みものの探し方",
    questions: [
      {
        id: "readings-start",
        question: "AI業務効率化について最初にどの記事を読めばよいですか？",
        answer: "部署ごとの使い方を知りたい方は「企業のAI業務効率化・自動化の具体例」を、最初に何を頼むか迷っている方は「企業のAI導入・業務効率化の相談」をご覧ください。",
        references: [],
        relatedLinks: [
          {
            href: "/articles/ai-business-efficiency-examples/",
            label: "企業のAI業務効率化・自動化の具体例"
          },
          {
            href: "/articles/find-the-first-task/",
            label: "企業のAI導入・業務効率化の相談"
          }
        ]
      },
      {
        id: "readings-video",
        question: "記事と関連する動画やnoteはどこで見られますか？",
        answer: "各記事の関連情報からご覧いただけます。YouTube・noteの発信ページにも、テーマ別のおすすめと新着投稿を掲載しています。",
        references: [],
        relatedLinks: [
          {
            href: "/works/publishing/",
            label: "YouTube・noteの発信"
          }
        ]
      }
    ]
  },
  '/news/': {
    id: "news-questions",
    title: "よくある質問",
    directoryTitle: "お知らせ",
    questions: [
      {
        id: "news-event",
        searchTerms: ['勉強会の日程', '次回の開催予定'],
        question: "勉強会や交流会の開催予定はどこで確認できますか？",
        answer: "明石AIラボ・Hyogo AIの参加案内に掲載される最新の開催情報をご覧ください。",
        references: [
          "peatix-akashi-ai-lab",
          "peatix-hyogo-group"
        ]
      },
      {
        id: "news-follow",
        searchTerms: ['最新の発信', '新着動画'],
        question: "新しい動画や記事を確認したいときは？",
        answer: "YouTube・noteの発信ページに新着投稿をまとめています。",
        references: [],
        relatedLinks: [
          {
            href: "/works/publishing/",
            label: "新着とテーマ別の発信を見る"
          }
        ]
      }
    ]
  },
  '/works/publishing/': {
    id: "publishing-questions",
    title: "よくある質問",
    directoryTitle: "YouTube・noteの発信",
    questions: [
      {
        id: "publishing-topic",
        question: "どんなテーマの動画や記事がありますか？",
        answer: "仕事にAIを活かす方法や、仕組みを使いながら改善する考え方を発信しています。学び方や地域の活動も紹介しています。",
        references: [
          "youtube-workflow-feedback-cycle",
          "youtube-akashi-question-format"
        ]
      }
    ]
  },
  '/ai-policy/': {
    id: "ai-policy-questions",
    title: "よくある質問",
    directoryTitle: "AI活用方針",
    questions: [
      {
        id: "policy-ai-data",
        question: "研修や試作ではどんな資料を用意すればよいですか？",
        answer: "個人名や取引先名を伏せたサンプルを優先します。実データが必要な場合は、社内ルールと利用するAIの条件を事前に確認します。",
        references: [
          "youtube-company-rules"
        ]
      },
      {
        id: "policy-ai-review",
        searchTerms: ['成果物の確認者', '誰がチェック'],
        question: "AIで作った成果物は誰が確認しますか？",
        answer: "人が確認する手順を設けます。元の資料との違い、数字・固有名詞・抜けている項目を照合します。",
        sourceContext: "noteでは、人が成果物を確認する工程が必要だという考え方を紹介しています。動画では、目指す成果の具体的なイメージを持ち、評価基準と照らして確かめる方法を話しています。",
        references: ['note-realistic-automation-20261219', 'youtube-quality-criteria']
      }
    ]
  },
  '/privacy/': {
    id: "privacy-questions",
    title: "よくある質問",
    directoryTitle: "個人情報の取り扱い",
    questions: [
      {
        id: "privacy-contact-purpose",
        question: "お問い合わせで送った情報は何に使われますか？",
        answer: "ご相談への返信、面談の調整、支援内容や見積もりのご案内に使います。ご依頼を受けた場合は、支援の実施と連絡にも使います。",
        references: []
      },
      {
        id: "privacy-request",
        searchTerms: ['個人情報の問い合わせ'],
        question: "個人情報の取り扱いについて質問したい場合は？",
        answer: "情報の開示・訂正・削除などのご希望は、相談窓口からご連絡ください。内容に応じて本人確認方法をご案内します。",
        references: [],
        relatedLinks: [
          {
            href: "/contact/",
            label: "相談窓口"
          }
        ]
      }
    ]
  },
  '/customer-harassment-policy/': {
    id: "interaction-policy-questions",
    title: "よくある質問",
    directoryTitle: "ご意見・ご指摘への対応",
    questions: [
      {
        id: "interaction-feedback",
        question: "支援内容について意見や指摘を伝えたいときは？",
        answer: "相談窓口からご連絡ください。経緯と事実を確認し、必要な説明や対応を行います。",
        references: [],
        relatedLinks: [
          {
            href: "/contact/",
            label: "相談窓口"
          }
        ]
      }
    ]
  },
  '/security-policy/': {
    id: 'security-policy-questions',
    title: 'よくある質問',
    directoryTitle: '情報セキュリティ',
    questions: [
      {
        id: 'security-incident-contact',
        searchTerms: ['事故の連絡先'],
        question: '情報の漏えいやセキュリティ上の問題に気づいた場合は？',
        answer: '相談窓口へご連絡ください。状況を確認し、影響に応じて被害の拡大防止など必要な対応に取り組みます。法令や契約に従って必要な報告を行います。',
        references: [],
        relatedLinks: [{ href: '/contact/#intake-title', label: '相談窓口' }],
      },
    ],
  },
  '/terms/': {
    id: 'site-terms-questions',
    title: 'よくある質問',
    directoryTitle: 'サイトの利用条件',
    questions: [
      {
        id: 'site-terms-citation',
        searchTerms: ['リンクを貼りたい'],
        question: 'サイトの記事を引用したり、リンクを紹介したりできますか？',
        answer: '法律で認められる引用や当サイトへの通常のリンクは可能です。SenpAI Labが権利を持つ記事や教材の転載・配布などで許諾が必要な場合は、事前に運営者であるSenpAI Labの許諾を得てください。第三者の著作物については、許諾が必要な場合にその権利者の許諾を得てください。',
        references: [],
        relatedLinks: [{ href: '/contact/#intake-title', label: '掲載内容の利用について相談する' }],
      },
    ],
  },
  '/anti-social-forces-policy/': {
    id: 'anti-social-forces-policy-questions',
    title: 'よくある質問',
    directoryTitle: '反社会的勢力への対応',
    questions: [
      {
        id: 'anti-social-forces-transaction',
        question: '契約後に反社会的勢力との関係が判明した場合は？',
        answer: '法令や契約に従い、契約解除など関係を解消するために必要な対応を行います。必要に応じて関係機関や専門家に相談します。',
        references: [],
      },
    ],
  },
  '/articles/ai-business-efficiency-examples/': {
    id: "efficiency-example-questions",
    title: "よくある質問",
    directoryTitle: "AI業務効率化の具体例",
    questions: [
      {
        id: "article-examples-first",
        question: "AI業務効率化はどの業務から試せますか？",
        answer: "議事録、日報、報告書、問い合わせ対応などから試せます。繰り返し行う仕事の流れを整理し、時間のかかる作業を選びます。",
        references: [
          "youtube-hearing"
        ],
        relatedLinks: [
          {
            href: "/articles/find-the-first-task/",
            label: "最初の仕事を選ぶ方法"
          }
        ]
      },
      {
        id: "article-examples-review",
        question: "AIの出力をそのまま使ってもよいですか？",
        answer: "重要な業務では、出力内容を確認してから使います。数字、必要な項目、送信先などの確認手順を決め、使った結果をもとに改善します。",
        sourceContext: "noteでは、AIが作った成果を人が確かめてから業務で使うことの重要性を説明しています。動画では、指定文字数のような条件をプログラムで確かめ、基準を満たさない場合に再修正する方法を紹介しています。",
        references: ['note-realistic-automation-20261219', 'youtube-quality-programmatic-check'],
        relatedLinks: [
          {
            href: "/articles/review-an-ai-workflow/",
            label: "精度の改善方法"
          }
        ]
      }
    ]
  },
  '/articles/parent-child-ai-game-workshop/': {
    id: "parent-game-questions",
    title: "よくある質問",
    directoryTitle: "親子のAIゲームづくり",
    questions: [
      {
        id: "article-game-method",
        question: "親子でどんな方法でゲームを作りましたか？",
        answer: "親子が順番に希望を伝えるリレー形式で進めました。AIが作ったゲームで遊び、次の人が変更したいことを伝えます。",
        references: ['youtube-parent-game-process', 'note-parent-game-relay']
      },
      {
        id: "article-game-events",
        question: "親子向けの勉強会の開催情報はどこで見られますか？",
        answer: "明石AIラボの参加案内で開催回ごとの内容や参加条件をご確認ください。",
        references: [
          "peatix-akashi-ai-lab"
        ],
        relatedLinks: [
          {
            href: "/works/akashi-ai-lab/",
            label: "明石AIラボの活動"
          }
        ]
      }
    ]
  },
  '/articles/akashi-ai-consultation/': {
    id: "akashi-consultation-reading-questions",
    title: "よくある質問",
    directoryTitle: "明石でのAI相談",
    questions: [
      {
        id: "article-akashi-choose",
        question: "個人でAIを学ぶ場合と会社で相談する場合はどう選びますか？",
        answer: "個人の学びや質問には明石AIラボの勉強会が適しています。社員の実務には法人向けAI研修です。既存ツールや業務手順の見直しはAI導入・業務改善支援、独自のシステム・アプリや自動化の開発はAI業務自動化支援をご検討ください。",
        references: [
          "youtube-akashi-question-format",
          "youtube-training-consultation-format"
        ],
        relatedLinks: [
          {
            href: "/works/akashi-ai-lab/",
            label: "勉強会を見る"
          },
          {
            href: "/services/",
            label: "支援を比較する"
          }
        ]
      },
      {
        id: "article-akashi-prep",
        question: "会社でどこからAIを導入するか分からないときは？",
        answer: "手間がかかる仕事を一つ挙げて、使う資料や作業手順を伺いながら試す範囲を整理します。",
        sourceContext: '普段の仕事を聞いて課題を洗い出し、手段を考える進め方を紹介しています。',
        references: [
          "youtube-hearing",
          "note-task-discovery-20261212"
        ],
        relatedLinks: [
          {
            href: "/contact/",
            label: "初回無料相談"
          }
        ]
      }
    ]
  },
  '/articles/training-by-individual-questions/': {
    id: "training-reading-questions",
    title: "よくある質問",
    directoryTitle: "実務型のAI研修",
    questions: [
      {
        id: "article-training-own-time",
        question: "2時間のAI研修中は何をしますか？",
        answer: "各自の仕事を進め、困ったことが出たら質問してください。必要なアドバイスを受け、時間内に実務で試します。",
        references: [
          "youtube-training-consultation-format",
          "youtube-training-peer-learning"
        ],
        relatedLinks: [
          {
            href: "/services/training/",
            label: "研修の料金・参加方法"
          }
        ]
      },
      {
        id: "article-training-format",
        question: "なぜ固定のカリキュラムを設けていないのですか？",
        answer: "参加する方によって担当業務や知識が異なるため、自分の課題に合う質問から学ぶ形式を選んでいます。",
        references: [
          "youtube-training-consultation-format",
          "youtube-akashi-question-format"
        ]
      }
    ]
  },
  '/articles/compare-ai-research-results/': {
    id: "research-reading-questions",
    title: "よくある質問",
    directoryTitle: "AIの調査結果の比較",
    questions: [
      {
        id: "article-research-verify",
        question: "複数のAIの調査結果が異なったときはどう確かめますか？",
        answer: "質問条件と検索結果を比較し、回答が挙げた出典のURLを開いて内容が主張を支えているか確認します。",
        references: []
      },
      {
        id: "article-research-exclude",
        question: "AIの回答数をそのまま事実の裏付けにできますか？",
        answer: "回答数だけでは事実の裏付けにはなりません。回答ごとの出典と内容を確認し、実際に確認できた事実とAIの見立てを整理します。",
        references: [],
        relatedLinks: [
          {
            href: "/articles/review-an-ai-workflow/",
            label: "AIの結果を確認する方法"
          }
        ]
      }
    ]
  },
  '/articles/hyogo-ai-community/': {
    id: "hyogo-reading-questions",
    title: "よくある質問",
    directoryTitle: "Hyogo AIの活動",
    questions: [
      {
        id: "article-hyogo-purpose",
        question: "Hyogo AIはどんな人が集まる場ですか？",
        answer: "AIに関心を持つ方が、利用経験や疑問を共有し、地域でお互いに学べる場を目指しています。",
        references: [
          "peatix-hyogo-group"
        ],
        relatedLinks: [
          {
            href: "/works/hyogo-ai/",
            label: "活動・参加案内"
          }
        ]
      },
      {
        id: "article-hyogo-next",
        question: "次回の交流会はどこで確認できますか？",
        answer: "Hyogo AIのPeatixグループで開催日や参加方法をご案内します。",
        references: [
          "peatix-hyogo-group"
        ]
      }
    ]
  },
  '/articles/ai-harness-design/': {
    id: "harness-design-questions",
    title: "よくある質問",
    directoryTitle: "議事録と業務の自動化",
    questions: [
      {
        id: "article-harness-meeting",
        question: "議事録を作った後の仕事も自動化できますか？",
        answer: "はい。必要な機能や権限、承認条件がそろえば、議事録作成後の連絡や予定・タスク登録も自動化できます。会議終了をきっかけに各作業をつなぐ仕組みを検討し、利用環境は事前に確認します。",
        references: [
          "google-meet-events",
          "google-calendar-events"
        ],
        relatedLinks: [
          {
            href: "/services/workflows/",
            label: "AI業務自動化支援"
          }
        ]
      },
      {
        id: "article-harness-test",
        question: "業務の仕組みをどのように確かめますか？",
        answer: "実際の入力を使い、完成基準を満たすか、必要な承認を経て処理が進むかを確かめます。試した結果をもとに改善します。",
        sourceContext: '動画では、試作品を見せて完成の基準をすり合わせる進め方を紹介しています。',
        references: [
          "youtube-prototype"
        ]
      }
    ]
  }
} satisfies Record<string, FaqGroup>

// 公開済みの質問を保持する。新しい記事は既定でFAQなしとし、実際の疑問と根拠を確認した場合にだけ個別登録する。
const publishedArticleQuestions: Record<string, { question: string; sourceIds: string[] }> = {
  'weekly-workflows-2026-12-21': {
    question: 'この読みものの考え方を自分の仕事でどう生かせますか？',
    sourceIds: ['weekly-note--ishida_man-n-n11128a20875b', 'weekly-youtube-_CsuidzNBHA'],
  },
}

for (const slug of Object.keys(publishedArticleQuestions)) {
  if (!articles.some(article => article.slug === slug)) throw new Error(`掲載済みの質問に対応する記事が見つかりません: ${slug}`)
}

export const faqGroups: Record<string, FaqGroup> = { ...curatedFaqGroups }
for (const article of articles) {
  const path = articlePath(article.slug)
  const published = publishedArticleQuestions[article.slug]
  if (faqGroups[path] || !published) continue
  const last = article.sections.at(-1)
  faqGroups[path] = {
    id: `${article.slug}-questions`, title: 'よくある質問',
    questions: [{
      id: `${article.slug}-takeaway`,
      question: published.question,
      answer: article.coreMessage ?? article.description,
      points: last?.points,
      references: article.references,
      sources: article.sources?.filter(source => published.sourceIds.includes(source.id)),
      relatedLinks: article.service ? [{ href: `/services/${article.service}/`, label: '関連する支援を見る' }] : undefined,
    }],
  }
}

export const supplementedQuestions = addFaqSupplements(faqGroups, pageOverrides)

export function getFaqGroup(path: string) {
  return faqGroups[path]
}
