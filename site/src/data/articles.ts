import { evidence } from './evidence'
import type { EvidenceId, EvidenceSource } from './evidence'
import weeklyReadings from './weekly-readings.json'
import { manualPageUpdates } from './search-intents.json'
import type { ReadingCategoryId } from '../lib/article-directory'
import { sentenceSegments } from '../lib/phrase-text'
import { akashiAiLab, currentChallenge, hyogoAiLabel, hyogoAiPath } from './works'

const baseArticles: Article[] = [
  {
    slug: 'fax-order-ai-workflow',
    draftedOn: '2026-12-29',
    topic: 'FAX注文書の読み取りと受発注',
    service: 'workflows',
    title: 'FAXの注文をAIで読み取り、発注と連絡に使うには',
    description: 'FAX注文書をAIやOCRで読み取り、Excelに転記する想定例です。担当者が内容を確認して仕入れ先に発注し、一覧を「発注済み」に更新すると、お客様に自動で連絡が届きます。',
    coreMessage: 'FAXを一枚見ながら、誰がどの欄を書き写し、その情報を発注や連絡にどう使うかを決めます。',
    publishedOn: '2026-12-29',
    sections: [
      {
        title: '届いたFAXの注文を一件も見落とさないために',
        outlineTitle: '注文を受け取る側の仕事',
        paragraphs: [
          '建設業で働いていた頃、私はよくFAXで注文を送っていました。送る側の私にとっては、注文書を送ればひと区切りでした。',
          '一方、受け取る側なら、届いた注文を一件も見落としたくありません。以下は、私が受注側の仕事を想像して考えた仕組みの案です。',
          '例えば、お客様から「先日の注文、もう手配できていますか」と電話がかかってきたとします。Excelに品名と数量しか残っていないと、仕入れ先への発注が済んだかどうか、発注書の控えを探すこともあるでしょう。',
          '私なら、届いたFAXと注文一覧を突き合わせて記録漏れを確認します。同じ一覧で「発注待ち」と「発注済み」も見分けられれば、電話を受けた人がその場で答えられます。',
        ],
      },
      {
        title: 'FAX注文書をAIやOCRで読み取り、Excelに記録するには',
        outlineTitle: 'FAXからExcelへの転記',
        paragraphs: [
          'まず、受信したFAXをパソコンやサーバーに直接保存できるか、機種や設定を確認します。保存できる場合はそのファイルを使います。紙で届く場合はスキャンするか、社内で業務利用を認めた端末で撮影し、決めたフォルダーに保存します。',
          'OCRは、画像の中の文字を読み取ってデータに変える技術です。例えば、OCRで読み取った文字の中からAIが品名と数量を拾い、Excelの注文一覧に書き込みます。',
        ],
        table: {
          caption: '注文一覧に残す情報の例',
          headers: ['項目', '何に使うか'],
          rows: [
            ['注文元・連絡先', '注文を受けた相手と、発注後に連絡する宛先を確かめる。'],
            ['品名・数量', '原本と照らし合わせ、仕入れ先への発注書に使う。'],
            ['発注先', 'どの仕入れ先に発注するかを担当者が確認し、記録する。'],
            ['発注状況', '発注待ちの注文を探し、発注が済んだらお客様に知らせる。'],
          ],
        },
      },
      {
        title: '発注待ちと発注済みをどう区別するか',
        outlineTitle: '発注とお客様への連絡',
        paragraphs: [
          '注文書を読み取った時点では、まだ「発注待ち」です。例えば、FAXの数量がかすれていたら、担当者がお客様に数量を確かめてから仕入れ先に発注します。',
          'お客様への連絡を自動化する場合、何をきっかけに「発注しました」と知らせるかを決めます。ここでは、担当者が注文一覧を更新したときに連絡する例を考えます。',
        ],
        flow: [
          { title: '注文を受け付ける', description: 'FAXから読み取った内容を注文一覧に記録します。発注状況は「発注待ち」にします。' },
          { title: '原本を確認して発注する', description: '担当者が品名と数量を原本と照らし合わせ、確認した内容で仕入れ先に発注します。' },
          { title: 'お客様に発注を知らせる', description: '担当者が仕入れ先への発注内容とお客様の連絡先を確かめて「発注済み」に更新すると、お客様に自動で連絡が届きます。' },
        ],
      },
      {
        title: '一枚の注文書で、どこまで試せばよいか',
        outlineTitle: '最初に試す範囲',
        paragraphs: [
          '普段の注文書を一枚選びます。私なら「この欄は誰が、どの表に書き写しますか」「その後、同じ内容をどこにもう一度入力しますか」と伺います。',
          '作業の流れを聞いてからAIを使う範囲を決める理由は、note「[[source:note-adoption-scope-20261225]]」に書きました。',
          '転記に時間がかかる場合は、普段のExcelに読み取り結果を入れ、担当者が直した箇所を記録します。発注書や連絡文に同じ内容を何度も打ち込んでいる場合は、確認済みの品名や数量を使って下書きを作る仕組みまで検討します。',
          '転記を減らしても、確認に時間がかかれば、仕事全体の手間は増えるかもしれません。実際に試して、書き写さずに済んだ箇所と、新たに確認が必要になった箇所を担当者と見比べます。',
        ],
        relatedArticles: ['review-an-ai-workflow'],
      },
    ],
    references: ['youtube-fax-order', 'note-adoption-scope-20261225'],
    relatedLinks: [
      { href: '/services/ai-adoption/', label: '今のExcelを使って転記を見直すAI導入・業務改善支援' },
      { href: '/articles/ai-business-efficiency-examples/', label: 'ほかの業務でのAI活用例を見る' },
    ],
  },
  {
    slug: 'ai-business-efficiency-examples',
    draftedOn: '2026-12-20',
    revisedOn: '2026-12-25',
    topic: 'AI業務効率化・自動化の具体例',
    service: 'workflows',
    title: '企業のAI業務効率化・自動化の具体例｜事務・営業・経理・建設業',
    description: '明石・神戸など兵庫県の企業でAI業務効率化を検討する方へ。企業の議事録作成支援、運送会社の配車表データ化、自社のSNS発信の実践を紹介します。部門別の業務自動化の想定例では、見積書やメールの下書きをAIに任せ、担当者が金額や宛先を確認する流れを説明します。',
    coreMessage: '仕事の入力から確認・共有・次の作業までをつなぎ、使った結果や修正理由を蓄積して業務全体を改善する。',
    publishedOn: '2026-12-20',
    sections: [
      {
        title: '企業での支援事例｜議事録作成と配車表の見直し',
        outlineTitle: '企業の支援事例',
        paragraphs: [
          '面談を繰り返し行う企業では、議事録を作成する担当者の負担が課題でした。既存の仕組みを生かし、GeminiのGemでAIに渡す指示と作成手順を整えました。AIに慣れていない担当者も使いやすい形にし、導入先から作業時間の削減の報告を受けました。',
          '運送会社では、手書きの配車表を専用システムへ入力し直す業務を見直しました。配車表をスマートフォンで撮影してデータに変換するツールを開発し、手入力の負担を減らすことを目指しました。',
          'どちらの事例でも、日々の仕事の流れと使う人を確認して、既存環境を活用する方法や、必要な仕組みを開発する方法を検討しています。',
        ],
        references: ['note-minutes-adoption'],
      },
      {
        title: '自社の実践例｜複数のSNSへの発信を30分未満に',
        outlineTitle: 'SNS原稿作成の実践と結果',
        paragraphs: [
          '建設業の現場管理とソフトウェア開発を経験し、明石を拠点に兵庫県内の企業のAI活用を支援する中で、自分自身の業務にもAIを使い続けています。発信では、毎日投稿していても自分の思いが乗っていないという指摘を受けました。そこで、YouTubeで話した内容を文字起こしして、note・Facebook・X・Threadsに展開する方法へ変えました。',
          '投稿頻度を見直して約1か月が経った時点で、発信本数は従来の1日約10本からYouTubeを含む約2〜3本に変わり、インプレッションの合計は大きく変わらなかったと振り返りました。',
          '2026年12月15日のnote「[[source:note-own-words-edit]]」とYouTubeでは、原稿作成の方法も紹介しました。自分が話した内容からAIで下書きを作り、手で直した文章との差分から、AIに何をもとに修正したかを分析させ、次回以降の投稿に生かしています。',
          '5〜10分ほど話した内容を素材に、複数媒体への発信までを合計30分未満で終えられると話しています。',
          'これらは2026年12月15日に公開した自社の運用実感です。別の会社でも、判断基準や対応例、修正理由を自社のナレッジとして残し、利用結果を確かめながら手順を更新できます。業務内容、利用環境、確認にかかる時間を実際に測って効果を判断します。',
        ],
        table: {
          caption: '自社の発信業務で見直した流れ',
          headers: ['工程', '実際に行っていること'],
          rows: [
            ['内容を用意する', '5〜10分ほど自分の言葉で話す。'],
            ['原稿を作る', '文字起こしをAIに渡し、各媒体向けに整える。'],
            ['確認する', '自分の言い回しや伝えたい内容を確認して直す。'],
            ['次回に反映する', 'AIの下書きと修正後の差分を分析し、次回以降の投稿に生かす。'],
          ],
        },
        references: ['note-own-words-edit', 'youtube-writing', 'youtube-writing-volume', 'youtube-writing-results'],
        relatedArticles: ['review-an-ai-workflow', 'find-the-first-task'],
      },
      {
        title: 'AI業務効率化とは？ 部門別に見る自動化の具体例',
        outlineTitle: '業務効率化の具体例',
        paragraphs: [
          'AI業務効率化とは、AIを活用して時間や手戻りを減らし、仕事を進めやすくすることです。情報の整理や文章作成、判断の補助に活用できます。作成した成果を確認・共有し、その後の予定やタスク登録までつなぐと、業務全体が進みやすくなります。',
          '日報なら、AIが進捗・課題・対応案をまとめる方法を試せます。上司が日報を確認して、翌日の優先度や担当を判断します。確定した予定をカレンダーに、担当・期限をタスク管理に登録する方法も検討できます。',
          '以下は各部門の業務に合わせて検討する想定例です。利用環境や社内ルールに応じて、実施する範囲を決めます。',
        ],
        table: {
          caption: '企業の業務と自動化できる作業の想定例',
          headers: ['業務', 'AI・自動化の活用例'],
          rows: [
            ['事務・総務・バックオフィス', '議事録作成、報連相の整理・共有、データ入力、Excelやスプレッドシートの集計・確認、業務マニュアルの下書き'],
            ['営業・顧客対応', '問い合わせの分類、メール返信案の作成、対応期限・日程の通知、見積書の下書き作成'],
            ['受注・購買', 'FAX注文書の品名・数量を読み取り、仕入れ先への発注やお客様への連絡に活用'],
            ['経理・会計事務所', '請求書や領収書のAI OCR読み取り・データ入力、経費精算や入金記録の照合で要確認箇所を抽出、受発注データの突合'],
            ['建設業', '現場日報の作成、工事の進捗集計、上司による対応判断、確定した翌日の予定・担当タスクの登録、申し送りの共有'],
            ['製造業', '実績・在庫表の集計、異常報告の整理と担当者への通知'],
            ['ソフトウェア開発', 'テストの自動化と実行結果の整理、コードレビューの補助、修正後の確認'],
          ],
        },
        relatedArticles: ['fax-order-ai-workflow', 'ai-harness-design'],
      },
      {
        title: '生成AI・AIエージェント・自動化ツールの選び方',
        outlineTitle: 'ツールの選び方',
        paragraphs: [
          '仕事の回数、扱う資料、必要な確認に応じて手段を選びます。AIエージェントは、目的に沿って複数の作業を進める仕組みとして活用できます。',
          '自身のClaude Code導入支援では、業務の手順・資料・評価をまとめ、仕上がりを検証しながら改善する方法を公開しています。',
        ],
        table: {
          caption: '目的に応じた自動化の方法',
          headers: ['目的', '検討する方法'],
          rows: [
            ['情報整理・下書き', 'ChatGPT・Claude・Geminiなどの生成AIに資料とプロンプト（指示）を渡す。'],
            ['資料の調査や複数の作業', 'Claude Code・CodexなどのAIエージェントを利用し、目的・権限・完了条件に合わせて作業を進める。'],
            ['定型作業・ツール間の連携', 'ExcelやGoogle Workspaceなどの既存ツール、APIやプログラムを使い、集計・転記・通知を自動化する。'],
          ],
        },
        references: ['youtube-method', 'note-harness-evaluation', 'youtube-ai-plan'],
        relatedArticles: ['compare-ai-research-results'],
      },
      {
        title: 'AI業務自動化の始め方：業務フローの棚卸しから',
        outlineTitle: '導入方法',
        paragraphs: [
          'まず現在の業務フローを整理します。誰が、いつ、何を、どの道具で処理し、次に誰へ渡すかを書き出す業務フローの棚卸しが出発点です。棚卸しの結果から、繰り返す仕事を一つ選び、実際の資料で小さく試します。',
          '複数の工程をつなぐAIワークフローでは、開始条件、仕上がりの基準、人が確認する箇所を決めます。業務フローの可視化によって、どこに手作業や待ち時間が集中しているかが分かり、自動化の優先順位を判断しやすくなります。',
        ],
        relatedArticles: ['find-the-first-task', 'set-a-finish-line'],
      },
      {
        title: 'AI業務効率化の効果・デメリット・注意点',
        outlineTitle: '効果と注意点',
        paragraphs: [
          '作業時間の短縮や連絡漏れの減少を目指せます。一方、AIには誤った出力（ハルシネーション）、確認や手直しの増加、情報管理や利用費用といった課題もあります。現在の方法と同じ条件で試し、結果を比較します。',
          'AI業務効率化が期待どおりに進まない場合もあります。元の業務の手順が整理されていない、判断基準が担当者の経験に依存している、AIに渡す資料の質が不十分といった状態では、AIを導入しても手直しが増えることがあります。その場合は業務フローの整理や資料の標準化を先に進めます。',
        ],
        points: [
          '時間・費用　確認・手直し・共有までの時間と利用費用',
          '精度　転記誤り、抜け漏れ、元資料との一致。AIが事実と異なる出力をする場合は必ず元資料で確認する',
          '運用　承認、権限、個人情報、誤送信',
          'セキュリティ・情報管理　社内のAI業務利用ガイドラインの整備、個人情報や機密情報をAIに渡す範囲の取り決め、情報漏洩の防止策を確認する',
        ],
        relatedArticles: ['review-an-ai-workflow'],
      },
      {
        title: 'AI業務効率化を相談・学習したい方へ',
        outlineTitle: '相談・研修・勉強会',
        references: ['note-claude-study'],
        paragraphs: [
          '既存のAI・アプリ・システムの活用や業務手順の見直しは、AI導入・業務改善支援で相談いただけます。独自のシステム・アプリや業務自動化の仕組みが必要なら、AI業務自動化支援で開発を行います。既存ツールの標準機能で自動化できる場合も、仕事に合う方法を一緒に考えます。',
          '社員が自分の仕事を題材に質問できるAI研修・講座も行っています。明石AIラボの勉強会・AI業務効率化セミナーやHyogo AIの交流イベント、YouTube・noteの発信でも学べます。',
          '個人で試す場合は無料枠から始め、企業ではAI業務利用ガイドラインの整備や利用条件・管理のしやすさも確かめることを勧めています。社内にAIに詳しい担当者がいない場合や、業務改善の進め方が分からない場合も、初回相談から一緒に整理できます。',
        ],
      },
      {
        title: '見積書・返信・照合・集計で、AIや自動化に任せる部分と人が確認する部分',
        outlineTitle: '見積書・返信・照合・集計の進め方',
        paragraphs: [
          '見積書の作成やメールの返信、経理の照合、進捗や在庫の集計に時間がかかる場合は、AI・自動化と人で作業を分ける方法を検討できます。下書きや要確認箇所の抽出、集計はAI・自動化に任せ、金額や送信、対応の判断は人が行います。次の表は、支援の実績ではなく想定例です。',
          'まず一つの業務を選び、実際の資料で小さく試します。確認や手直しの時間も含めて、今のやり方と比べます。',
        ],
        table: {
          caption: '任せる作業と人が確認することの想定例',
          headers: ['業務', 'AI・自動化に任せる作業と、人が確認すること'],
          rows: [
            ['見積書の作成', 'AIが既存のひな形と案件の資料をもとに下書きを作り、担当者が金額・数量・条件を元の資料と照らし合わせて確定する。'],
            ['メールの返信', 'AIが問い合わせを分類して返信案を作り、担当者が返信内容と宛先を確認して、承認したものを送る。'],
            ['経費精算・入金の照合', '記録を自動で突き合わせて一致しない箇所を抜き出し、担当者が元の領収書や入金記録で確かめる。'],
            ['工事の進捗・在庫の集計', '提出された報告や表を自動で集計し、責任者が未提出の記録や気になる数字を確かめて対応を決める。'],
          ],
        },
        relatedArticles: ['find-the-first-task'],
      },
    ],
    references: ['youtube-use', 'youtube-ai-plan', 'note-claude-study'],
    faq: 'build-company-knowledge',
    relatedLinks: [
      { href: '/works/practice/#minutes-adoption', label: '企業の議事録作成支援の実績' },
      { href: '/works/practice/#dispatch-sheet-digitization', label: '運送会社の配車表データ化の事例' },
      { href: '/services/workflows/', label: '問い合わせの返信案を人が確認してから送る仕組み' },
      { href: '/services/ai-adoption/', label: '既存のAI・ツールを活用するAI導入・業務改善支援' },
      { href: '/services/training/', label: '法人向けAI研修・使い方相談' },
      { href: '/works/akashi-ai-lab/', label: '明石AIラボのAI勉強会' },
      { href: '/works/hyogo-ai/', label: 'AI交流イベント Hyogo AI' },
      { href: '/works/practice/#sns-writing', label: 'SNS原稿の自動化と改善の実践' },
    ],
  },
  {
    slug: 'parent-child-ai-game-workshop',
    draftedOn: '2026-12-20',
    topic: '親子で学ぶAI・ゲームづくり',
    service: 'training',
    title: '親子でAIゲームづくり｜明石の子ども向けAI勉強会で学んだこと',
    description: '2026年10月17日、明石のAI勉強会で子どもと保護者の方が一つのゲームを作りました。AIに思いを伝え、実際に遊びながら改善する体験について紹介します。',
    publishedOn: '2026-12-20',
    sections: [
      {
        title: '親子でAIに触れるゲームづくりの勉強会',
        outlineTitle: '当日の様子',
        paragraphs: [
          '子どものうちからAIに触れ、自分がやりたいことを形にする楽しさを知ってもらいたいと思ってきました。9月のnote「[[source:note-parent-ai-planning]]」でも、親子でゲームを作れる場を開きたいと書きました。',
          '10月17日の勉強会には子ども3名と保護者の方が参加し、みんなで一つの簡単なブラウザゲームを作りました。画面で実際に動きを確認しながら進めました。',
        ],
        references: ['x-parent-game-workshop', 'note-parent-ai-planning', 'youtube-parent-game-workshop'],
      },
      {
        title: '伝える、遊ぶ、次の人が伝え直す',
        outlineTitle: 'ゲームづくりの流れ',
        paragraphs: ['最初の人が作りたいゲームをAIに伝え、次の人が実際に遊びながら、機能やデザインをさらに良くするための希望を伝えるリレー形式で取り組みました。'],
        flow: [
          { title: '作りたいゲームを伝える', description: 'どんな遊びをしたいか、自分の言葉でAIに伝えます。' },
          { title: '実際に遊んで確かめる', description: 'ゲームが思ったとおりに動くかを試します。' },
          { title: '次の人が希望を伝える', description: '直したいところや追加したい機能を一つずつ伝え、再び遊んで確かめます。' },
        ],
        references: ['youtube-parent-game-process'],
      },
      {
        title: '思ったとおりにならないことも学びになる',
        outlineTitle: '参加者の気づき',
        paragraphs: [
          '私自身も、最初から意図したゲームを作れなかった場面がありました。その失敗を見てもらい、AIにどう伝えると良いかを一緒に考える機会になりました。',
          '子どもたちからは、言葉を変えるとゲームの内容が変わることや、頭の中で考えたことを言葉にする難しさについての気づきを聞きました。自分で希望を伝え、試して、次の工夫を考える体験になったことがうれしかったです。',
        ],
      },
      {
        title: '親子で何かを作るきっかけを増やしたい',
        outlineTitle: 'これからの勉強会',
        paragraphs: [
          'ゲームを入り口に、画像や物語など、子どもも大人も身近な題材をAIで形にする経験を重ねられたらと考えています。自分の言葉で伝えて、出来上がったものを確かめる学び方は、普段の仕事にもつながります。',
          '明石AIラボでは、回ごとにテーマを設けて勉強会を開催しています。親子で参加できる回など、最新の開催情報は参加案内をご覧ください。',
        ],
      },
    ],
    references: ['youtube-parent-game-workshop'],
    relatedLinks: [
      { href: akashiAiLab.groupUrl, label: '明石AIラボの開催情報・参加案内（Peatix）' },
    ],
  },
  {
    slug: 'akashi-ai-consultation',
    draftedOn: '2026-12-20',
    revisedOn: '2026-12-22',
    topic: '明石のAI活用・相談・研修',
    title: '明石でAI活用を相談したいとき｜勉強会・法人研修・業務改善の選び方',
    description: '明石で生成AIを学びたい方、会社の業務効率化やAI導入を考えている方へ。明石での勉強会・交流会の開催と、仕事の相談を伺った経験から、目的に合う学び方・相談方法を紹介します。',
    coreMessage: 'AIを学ぶ場、社員が実務で質問する研修、会社の業務改善・自動化から、今の課題に合う進み方を選ぶ。',
    publishedOn: '2026-12-20',
    sections: [
      {
        title: 'AIについて気軽に質問できる場を探している方へ',
        outlineTitle: '勉強会・交流会',
        references: ['akashi-workshop', 'akashi-event', 'youtube-event-recap'],
        paragraphs: [
          '私自身、AIを使い始めたときは、コミュニティで仲間と情報交換をしながら学びました。疑問を聞ける相手がいることの大切さを感じ、明石でAIの質問会や交流会を企画してきました。',
          '2026年6月13日の明石商工会議所でのAI質問会は、社内でAIを使う際の困りごとや文章の作り方などを相談できる会として、[[source:akashi-workshop]]で案内されました。12月6日にはウィズあかしでHyogo AIの交流会を主催し、仕事での活用例について話し合う場を設けました。',
          '個人でAIを学んでいる方や、業務の悩みを他の方にも聞いてみたい方は、明石AIラボやHyogo AIの最新の開催案内をご覧ください。各回のテーマや参加条件は案内ページで確認できます。',
        ],
      },
      {
        title: '社員が自分の仕事でAIを使えるようにしたい場合',
        outlineTitle: '法人向けAI研修',
        references: ['youtube-training'],
        paragraphs: [
          '法人研修では、2時間を参加者自身の業務に充て、疑問が生じたときに助言や実演を交えて質問に答える形式です。例えば報告書を作る方なら、誰に何を伝えるか、元の資料をどう渡すか、どこを確認するかが相談の材料になります。',
          '社内で利用しているAIや、情報管理のルールも踏まえて研修内容を相談します。仕事で試したいことが少しでもあれば、それを扱うことで、日々の業務につなげやすくなります。',
          '例えば日報なら、まず書き方を知りたい方は勉強会へ。社員が自分の日報で試すなら法人研修、承認後の共有まで自動化したい場合は業務自動化の相談が向いています。',
        ],
      },
      {
        title: '会社の業務効率化やAI導入を依頼したい場合',
        outlineTitle: '業務改善・AI導入',
        references: ['note-task-discovery-20261212', 'note-realistic-automation-20261219', 'youtube-method', 'note-ai-listening', 'x-discovery'],
        paragraphs: [
          'AIを導入する相談であっても、最初に普段の仕事を聞くことを大切にしています。note「[[source:note-task-discovery-20261212]]」（2026年12月12日）でも、業務の課題を洗い出したうえで、AIやいま使っている道具、仕事の手順を見直す方法から考える理由を書きました。',
          '相談する前に、日報の転記、議事録の整理、報告の作成など、手間がかかる仕事を一つ思い浮かべてみてください。実際に行う作業、確認する人、目指す仕上がりを整理できると、どこから試すかを一緒に考えやすくなります。',
          'AI導入・業務改善支援では、既存のAI・アプリ・システムを活用します。AIを使わない方法も含め、業務の流れや確認手順、ルールを見直します。',
          'note「[[source:note-realistic-automation-20261219]]」（2026年12月19日）では、AIを使った簡単な自動化と、人の確認を減らして継続的に使える仕組みにする難しさについて、自分の開発経験から振り返りました。独自システム・アプリや自動化の機能を開発する場合は、AI業務自動化支援として範囲・費用・期間を相談して決めます。',
        ],
      },
    ],
    references: ['akashi-workshop', 'akashi-event', 'youtube-event-recap', 'youtube-training', 'youtube-method', 'note-ai-listening', 'x-discovery'],
    relatedLinks: [
      { href: '/works/practice/#minutes-adoption', label: '企業の議事録作成支援の実績' },
      { href: '/works/practice/#dispatch-sheet-digitization', label: '運送会社の配車表データ化の事例' },
      { href: '/works/akashi-ai-lab/', label: '明石AIラボの勉強会・質問会' },
      { href: hyogoAiPath, label: `${hyogoAiLabel}の交流会・参加案内` },
      { href: '/services/training/', label: '法人向けAI研修の内容を見る' },
      { href: '/services/ai-adoption/', label: 'AI導入・業務改善支援の内容を見る' },
      { href: '/services/workflows/', label: 'AI業務自動化の支援内容を見る' },
      { href: '/contact/', label: '仕事のAI活用について相談する' },
    ],
  },
  {
    slug: 'training-by-individual-questions',
    draftedOn: '2026-12-19',
    revisedOn: '2026-12-22',
    topic: '法人向けAI研修・社員のAI活用',
    service: 'training',
    title: '法人向けAI研修｜社員の担当業務・利用経験に合わせた質問形式',
    description: 'グループでのAI研修を、一人ひとりの質問や仕事の悩みに応じる形式へ見直した理由と、研修中の進め方を実践経験から紹介します。',
    coreMessage: '社員が自分の仕事でAIを活用できるよう、実際の業務を進めながら、その人が直面する疑問を一緒に解決する。',
    publishedOn: '2026-12-19',
    sections: [
      {
        title: '同じ内容を一緒に学ぶ研修で感じた課題',
        outlineTitle: '研修で感じた課題',
        references: ['youtube-training-consultation-format'],
        paragraphs: [
          '上場企業でプロンプトの研修を担当したとき、参加者のAI利用経験に合わせて内容をかみ砕いて説明する必要があると学びました。',
          '企業でAI研修をする際、参加者によって担当業務、AIを使ってきた経験、今知りたいことがそれぞれ違うと感じてきました。同じ説明でも、初めて聞く方には難しく、普段から使っている方には既に知っている内容である場合があります。',
          '会社で研修を受けるときは、普段の仕事の時間を調整して参加する方もいます。自分が今困っていることと内容が離れていると、せっかく確保した時間を仕事へ生かしづらいことがあります。',
          'そこで、固定カリキュラムを設ける研修から、各自が普段の業務を進めながら質問し、その場で解決に取り組む形式へ切り替えました。',
        ],
      },
      {
        title: '一人ひとりの質問から研修を組み立てる',
        outlineTitle: '質問から進める方法',
        references: ['youtube-training-demo'],
        paragraphs: [
          '2時間を各自の実務に充てていただきます。作業中にAIの使い方や進め方で疑問が出たら質問してください。担当業務、利用経験、困りごとに応じて助言します。',
          '例えば、報告書の下書きが思うような内容にならないという質問なら、元の資料、報告先が必要な情報、出力の確認方法を一緒に整理します。画面で実演しながら、必要に応じて参加者本人にも操作していただきます。',
          '例えば「この報告書を要約して」を「部長が判断するために、予定との差とその理由を抜き出して。資料に理由がなければ『記載なし』と書いて」に変えてみます。出てきた数字と理由を元の資料と照らし合わせます。',
          '参加者ごとに異なる質問に応じることで、実際の仕事で直面している問題の解決を一緒に考えられます。',
        ],
      },
      {
        title: 'グループで学ぶからこそ、他の人の質問も役に立つ',
        outlineTitle: 'グループで学ぶ理由',
        references: ['youtube-training-peer-learning'],
        paragraphs: [
          '一人ひとりに合わせる研修でも、複数の方に同じ会場で参加していただきます。ある方の質問に答えている話を他の方が聞いて、自分も同じところで困っていたと気づいたり、別の業務にも使えそうだと考えたりできるからです。',
          '参加中は、自分の業務やAIで試したいことを進めていただきます。原則として途中の入退室や私語を控え、質問・回答に必要な会話を行う形です。会社の勤務・情報管理などのルールに応じて、開催前に参加方法を協議します。',
          '聞き逃した内容の個別の再説明は後から行いません。質問や確認したいことは研修の時間内に伺い、その場で解決に取り組みます。',
        ],
      },
      {
        title: '知りたいことを聞ける時間を大切にする',
        outlineTitle: '研修を見直して気づいたこと',
        paragraphs: [
          'これまでの研修の中で、一律の講義を準備するより、参加者が本当に知りたいことを聞き、その仕事の悩みに一緒に取り組む形式の方が、満足していただける手応えがありました。これは研修を実施してきた私自身の実感です。',
          '一人ずつ異なる疑問に対応し、他の方の質問も共有できることで、参加者それぞれにとって必要なことを学ぶ時間を作りやすくなります。AIの使い方が分からない方も、すでに実務で使っていて改善したい方も、今の課題を題材にできます。',
          '企業でAI研修を検討される際は、社員が普段困っている仕事や今使っているAIについて、分かる範囲でお聞かせください。内容や参加人数、開催方法に応じて研修を相談します。',
        ],
      },
    ],
    references: ['youtube-training-consultation-format', 'youtube-training-peer-learning', 'youtube-training-demo'],
    faq: 'different-training-levels',
    relatedLinks: [{ href: '/services/training/', label: '一人ひとりの質問に応える法人向けAI研修を見る' }],
  },
  {
    slug: 'compare-ai-research-results',
    draftedOn: '2026-12-19',
    topic: 'AIによる調査・結果の検証',
    service: 'workflows',
    title: '複数のAIで同じことを調べても結果が違うとき、どう確かめるか',
    description: '自社のウェブサイトを題材に、Claude Code、Codex、Grokの検索結果を比較した実践から、仕事でAIの調査を確認する方法を紹介します。',
    publishedOn: '2026-12-19',
    sections: [
      {
        title: '同じ質問で、別々のAIに調査を頼んでみる',
        outlineTitle: '実際に調べたこと',
        paragraphs: [
          '2026年12月19日、自社のサービスが、AIで支援先を探している方の検索結果に出てくるかを調べました。社員のAI研修先を探す質問や、議事録の作成から連絡・タスク登録までを自動化する仕組みの相談先を探す質問など、実際の仕事を想定した6つの質問を用意しました。',
          'Claude Code、Codex、Grokにはそれぞれ別の実行環境と新規の会話で同じ質問を渡し、Web検索を実行した記録と回答を照合しました。6問を3種類のAIで調べた計18回答の範囲では、当サイトの公式URLが提示された回答はありませんでした。',
        ],
      },
      {
        title: '結果に名前が出たことと、根拠が確認できたことを分ける',
        outlineTitle: '回答と参照元を比べる',
        references: ['akashi-workshop-may', 'akashi-workshop'],
        paragraphs: [
          '社員の利用経験や仕事の悩みに合わせて質問できる明石の研修先を調べた際には、Claude CodeとGrokの回答に私の名前が出ました。イベントの開催告知から見つけた情報でした。同じ質問でも、自社の公式サイトや研修の依頼条件まで確認できた回答はありませんでした。',
          'この経験から、調査結果を評価するときは、名前が挙がったか、どの資料を参照したか、知りたい条件まで裏付けられているかを、それぞれ確認しています。自社サイトの公開経路と検索登録も調べ、回答が変わらない理由を検討する材料にしました。',
          'この調査は特定の日と質問での実践です。モデルや検索する時期、地域によって結果は変わるため、すべての検索で同じ結果になるとは判断できません。',
        ],
      },
      {
        title: '調査の根拠と判断を残して、次の改善につなげる',
        outlineTitle: '仕事での検証に使う',
        paragraphs: [
          '例えば取引先や商品を比較する調査であれば、価格や提供条件など確認したい項目を先にそろえ、回答ごとに出典、確認日、確認できた条件を記録します。資料を取得できなかった項目や、回答が一致していても出典で確認できない項目は、その状態を残します。',
          '今回の調査でも、質問、検索の実行記録、回答、参照元、改善理由をまとめました。次に同じ質問で調べるとき、どの情報が見つかるようになったのかを確かめるためです。複数のAIを使った調査の仕組みを作る際にも、こうした検証を組み合わせています。',
        ],
      },
    ],
    references: ['akashi-workshop-may', 'akashi-workshop'],
    relatedLinks: [{ href: '/articles/review-an-ai-workflow/', label: '業務で使うAIの精度を確かめる方法' }],
  },
  {
    slug: 'hyogo-ai-community',
    draftedOn: '2026-12-19',
    topic: `地域活動・${hyogoAiLabel}`,
    title: `${hyogoAiLabel}を立ち上げ、AIの疑問を相談できる場を育てたい`,
    description: `明石でAI交流会を主催する${hyogoAiLabel}。立ち上げた理由、初回の交流会で得た気づき、兵庫でこれから育てたい学びの場について。`,
    publishedOn: '2026-12-19',
    sections: [
      {
        title: 'AIを学べる仲間がいたから、仕事につながった',
        outlineTitle: '立ち上げた理由',
        references: ['note-hyogo-origin', 'youtube-hyogo-purpose'],
        paragraphs: [
          '私自身、AIを学び始めた頃、疑問を相談できる人や、一緒に使い方を考える仲間がいました。情報交換や実践を重ねたことが、現在のAI活用支援につながっています。',
          `同じように、兵庫でも、仕事で迷ったときに身近な人へ質問できる場をつくりたい。そう考え、2026年10月に仲間と${hyogoAiLabel}を立ち上げました。`,
        ],
      },
      {
        title: '明石で第1回の交流会を開催',
        outlineTitle: '第1回の開催',
        references: ['youtube-event-recap', 'youtube-hyogo-outreach', 'youtube-event-feedback', 'peatix-hyogo-vol1', 'akashi-event'],
        paragraphs: [
          `2026年12月6日、ウィズあかしで「Hyogo AI vol.1」を主催しました。仕事でのAI活用例を共有するトークと、軽食を囲んだ交流を組み合わせ、参加者同士や登壇者と直接話せる機会を設けました。`,
          `定員${currentChallenge.firstEventCapacity}人の会場での初挑戦でした。当日は運営${currentChallenge.organizers}名を含む${currentChallenge.attendance}名が集まりました。開催後の動画「[[source:youtube-hyogo-outreach]]」では、来場者数と集客方法を振り返り、次回も来てもらえるようイベントの価値を伝えることを課題に挙げています。動画「[[source:youtube-event-feedback]]」では、参加者から寄せられた要望も紹介しました。`,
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
    revisedOn: '2026-12-25',
    topic: 'AI導入',
    service: 'ai-adoption',
    title: '企業のAI導入・業務効率化の相談｜最初に何を依頼するか',
    description: '明石・神戸などで会社のAI導入支援を検討している方へ。実際に事業者を訪ねて仕事の流れを伺った経験から、相談する業務と支援先を選ぶ際の確認事項を紹介します。',
    coreMessage: '普段の仕事の流れから負担の原因を見つけ、自社の課題に合う改善方法を実際に試して選ぶ。',
    publishedOn: '2026-12-19',
    sections: [
      {
        title: '担当者と一日の流れをたどる',
        outlineTitle: '仕事の流れを聞く',
        references: ['x-discovery', 'note-ai-listening', 'youtube-hearing', 'youtube-workplace-conversation'],
        paragraphs: [
          '以前、AIの導入支援で「次はどんなアプリを作りますか？」と先に聞いたことがあります。何を作るかに目が向いていたと、[[source:x-discovery]]で振り返りました。',
          'note「[[source:note-ai-listening]]」（2026年11月22日）では、事業者を訪ね、お店を一緒に見る中で、一日の作業で情報をうまく使いきれないという困りごとを聞いた経験を紹介しました。そこからさまざまな話題に広がったと振り返りました。',
          'お店や会社で作業を見せてもらうと、気になったことをその場で尋ねられます。打ち合わせに参加していなかった従業員の方にも話を聞けたのは、こうした会話がきっかけでした。動画『[[source:youtube-workplace-conversation]]』で、そのときの様子をお話ししています。',
          '今は、解決したいことを伺い、担当者と普段の一日を順にたどります。現場や使用する資料も見ながら、時間がかかる作業や、作ったものを次に受け取る人からも、改善したい場面を探します。',
        ],
      },
      {
        title: '日報作成から上司の判断・翌日の予定までを見る',
        outlineTitle: '日報の作業を見る',
        paragraphs: ['例えば日報では、既存の様式や記入項目を見直し、必要に応じて現場メモから進捗・課題・対応案をAIで整理する方法を試せます。日報を提出し、上司が翌日の優先度・担当・日程を判断できる形にします。確認された予定はカレンダー、担当と期限はタスク管理に登録する手順を整えます。利用中のツールの機能や権限、承認条件を確認します。'],
        points: ['提出する時刻や現場メモを受け取る条件は何か。', '上司が進捗・問題・対応案を判断するために必要な情報は何か。', '確認済みの予定・担当・期限が次の人に伝わり、対応できる状態か。'],
      },
      {
        title: '試す方法を一つ選ぶ',
        outlineTitle: '試す方法を選ぶ',
        references: ['youtube-method'],
        paragraphs: [
          '登壇動画「[[source:youtube-method]]」では、仕事に合うならExcelや手書きも使えると話しました。',
          '日報なら、何に時間がかかっているかで、最初に試す方法が変わります。どちらも一日分の記録を用い、確認・共有・引き継ぎにかかる時間も含めて今のやり方と比べます。',
          'まずは最近の一件を選び、何がきっかけで仕事が始まり、どんな資料を使い、何を次の人へ渡すかを書き出してみてください。試した結果をもとに、定時の日報作成・共有や翌日の対応事項の通知など、自動化する範囲を考えられます。',
        ],
        table: {
          caption: '日報で最初に試す方法',
          headers: ['負担になっていること', '最初に試す方法'],
          rows: [
            ['同じ内容の転記', '今の表のつなぎ方を見直します。'],
            ['文章を考えること', 'AIで下書きを作り、担当者が内容を確かめます。'],
          ],
        },
        relatedArticles: ['set-a-finish-line'],
      },
      {
        title: '依頼先を比較するときに聞いておくこと',
        outlineTitle: '依頼先を比較する',
        references: ['youtube-prototype'],
        paragraphs: [
          'AI導入の相談先には、まずどの仕事で何に困っているかを伝えます。既存のAI・アプリやシステムを活用し、業務手順やルールを見直す場合はAI導入・業務改善支援です。専用アプリや個別の自動化機能の開発が必要なら、AI業務自動化支援をご相談いただけます。',
          '最初に小さな業務で試す場合は、何をもって使える状態と判断するか、試作と本導入それぞれの見積もりを確認しておきます。導入後に現場で使う人への説明や、修正の相談についても聞いておくと、依頼先を比較しやすくなります。',
        ],
      },
    ],
    references: ['x-discovery', 'youtube-hearing', 'youtube-method', 'note-ai-listening', 'youtube-workplace-conversation', 'youtube-prototype'],
    faq: 'before-choosing',
    relatedLinks: [{ href: '/services/workflows/', label: '独自システム・アプリや自動化の開発を相談する' }],
  },
  {
    slug: 'set-a-finish-line',
    draftedOn: '2026-12-17',
    revisedOn: '2026-12-23',
    topic: '試作品',
    service: 'workflows',
    readingCategory: 'start',
    title: 'AI業務自動化の始め方｜試作品で使えるか確かめる方法',
    description: '実際の担当者が仕事で使える状態を、小さな試作品で確かめます。会議終了から議事録の共有、予定登録、次の仕事の確認までを想定例に、自動化を始めるための基準を考えます。',
    publishedOn: '2026-12-19',
    sections: [
      {
        title: '試作品を見ながら仕上がりを話す',
        outlineTitle: '試作品で話し合う',
        references: ['youtube-prototype-background', 'youtube-prototype', 'x-prototype', 'note-adoption-expectations'],
        paragraphs: [
          '動画「[[source:youtube-prototype-background]]」では、提案でできることを広く伝えすぎて、相手が必要とする仕上がりを聞ききれなかった経験を話しました。',
          'note「[[source:note-adoption-expectations]]」（2026年7月3日）でも、導入前の設定や運用ルールを決め切れず、目に見える成果を出せなかった経験を振り返りました。この経験を踏まえ、支援では導入前に期待する成果を共有することを重視しています。',
          'その振り返りを生かし、最初に小さな試作品を作り、実物を見ながら完成の基準をそろえる方法を紹介しました。',
        ],
      },
      {
        title: '完成したと分かる条件を言葉にする',
        outlineTitle: '仕上がりを決める',
        references: ['note-goal-before-delegation-20261223'],
        paragraphs: [
          '自分で作業している間は、進めながら欲しい成果が明確になることがあります。AIに任せるとその機会が減り、仕上がりを伝えきれずに手直しが続くこともあります。note「[[source:note-goal-before-delegation-20261223]]」（2026年12月23日）では、私自身の失敗を踏まえ、先に欲しい成果を決めてAIの出力と照らし、差を具体的に修正する考え方を紹介しました。',
          '会議後に議事録を共有する仕組みを試すなら、会議記録がいつ利用できて、何がそろえば次の仕事へ進めるのかを、実際に使う人と決めます。',
        ],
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
          'AI業務自動化支援では、自社に合わせたシステム・アプリや自動化の仕組みを開発し、お客様に実際の仕事で使っていただきます。改善点を共有していただいてから調整を重ねます。数か月かけて使いながら見直すこともあるため、必要な期間は進み具合に合わせて相談します。',
        ],
        references: ['youtube-workflow-feedback-cycle', 'youtube-workflow-improvement-period'],
      },
    ],
    references: ['youtube-prototype-background', 'youtube-prototype', 'x-prototype', 'note-adoption-expectations'],
    faq: 'try-a-prototype',
  },
  {
    slug: 'ai-harness-design',
    draftedOn: '2026-12-18',
    revisedOn: '2026-12-22',
    topic: 'AI業務自動化',
    service: 'workflows',
    title: 'AI議事録の自動化｜Google Meetからメール・予定・タスク登録まで',
    description: 'Google Meetの文字起こしからAIで議事録を作り、関係者へのメール送信や予定・タスク登録を自動化する想定例です。自身の試行も踏まえ、担当者が送信前に確認する内容や、未完了の仕事だけを通知するために必要な条件を紹介します。',
    coreMessage: '会議の記録を作り、確認された決定事項を担当者の次の仕事へつなぎ、実行結果まで確かめられる仕組みを整える。',
    publishedOn: '2026-12-19',
    sections: [
      {
        title: 'AIワークフローで会議終了から次の仕事へつなぐ',
        outlineTitle: '会議終了から次の仕事へ',
        references: ['google-meet-events', 'google-meet-artifacts', 'google-gmail-sending', 'google-calendar-events'],
        paragraphs: [
          '会議が終わった後、記録をまとめて関係者に連絡し、誰が何をするかを整理する作業にも時間がかかります。この一連の流れを自動化する想定例を紹介します。',
          '既存ツールの機能や設定で必要な処理ができる場合は、その活用方法を検討します。業務に合わせた個別の処理や連携機能が必要な場合は、AI業務自動化支援で仕組みを開発します。',
          '例えばGoogle Meetで会議を行う場合、文字起こしを利用できる契約・設定を確認し、会議中に有効にします。会議終了後、文字起こしが利用できる状態になった時点をきっかけに、議事録作成を自動で始める仕組みを検討できます。',
          'Google公式の「[[source:google-meet-events]]」と「[[source:google-meet-artifacts]]」には、会議終了や文字起こしの生成・取得に関する機能があります。',
        ],
        points: ['AIが会議の文字起こしから議事録を作り、決定事項・担当者・期限・次回予定を整理する。', '元の記録との照合や事前に決めた確認を行い、承認が必要な内容や宛先を担当者が確認する。', '合意した条件を満たした議事録をGmailなどで関係者に送り、確定した次回予定・期限をGoogleカレンダーや利用中のタスク管理に登録する。', '登録結果と次の仕事の状況を記録する。完了状況を連携できる場合は、期限前や次回会議前に未完了の仕事を確認し、必要に応じて担当者へ通知する。'],
      },
      {
        title: '利用する道具と、人が確認する箇所を決める',
        outlineTitle: '連携先と承認条件',
        references: ['note-harness-package', 'youtube-company-rules'],
        paragraphs: [
          '仕組みを作り始めた頃は、相手の希望を正確に把握できず、意図と違うものを作ってしまうことがありました。note「[[source:note-harness-package]]」（2026年6月28日）では、依頼する人が欲しいものを聞き、必要な作業手順や資料、使う機能をまとめ、できるだけ扱いやすい形にする方法を紹介しました。',
          '一つの指示に多くの作業を詰め込む方法も見直し、作業手順や機能、参考資料を分けてまとめるようになりました。使う方が毎回複雑な準備をしなくても、必要な仕事を進められる形を目指したためです。',
          '会議の例なら、利用できる文字起こしの機能、閲覧・送付・登録の権限、関係者に共有してよい情報、誰が内容や宛先を承認するかを先に確認します。利用するAIや外部サービスへの連携には、契約や社内の情報管理ルールによる制約もあります。',
          '未確定の担当者や期限は確認待ちとして残し、必要な権限や承認がそろわない送付・登録は保留します。',
        ],
        relatedArticles: ['weekly-workflows-2026-12-21'],
      },
      {
        title: '実行結果を記録し、期限前に未完了の仕事を確かめる',
        outlineTitle: '実行結果と次の仕事の追跡',
        references: ['note-harness-evaluation'],
        paragraphs: [
          'note「[[source:note-harness-evaluation]]」（2026年7月4日）では、必要な項目がそろっているかを自動で検査する方法と、内容の妥当性をAIで確かめる方法を分けて考えました。',
          '会議後の作業では、メールの送付、予定やタスクの登録、それぞれの結果を分けて記録します。予定の変更や取消があった場合は、登録済みの予定を確認して更新します。',
          '例えば、議事録のメールは送信済みで、次回の予定だけが登録できなかったとします。送信記録を確認し、カレンダーに同じ予定がないことを確かめてから、予定の登録だけをやり直します。',
          'カレンダーの通常のリマインドは指定した時刻に行う通知です。仕事が未完了の場合だけ知らせるには、利用するタスク管理などから完了状況を取得できる必要があります。確認する時刻、通知先、未完了の判定方法を先に決めます。完了済みの仕事や取り消された予定への通知を避け、状況を取得できない場合は確認待ちとして扱います。',
        ],
      },
      {
        title: 'いつもの会議と、判断に迷う会議の両方で試す',
        outlineTitle: '実際の試行と改善',
        references: ['note-harness-overevaluation'],
        paragraphs: [
          'note「[[source:note-harness-overevaluation]]」（2026年8月27日）では、スライドとレポートを作るための仕組みをAIに任せた経験を振り返りました。評価と修正を細かい工程ごとに重ねた結果、一日経過しても進捗は約3割でした。',
          'その経験から、まず一通り動くものを作り、実際に使う側が確かめて改善する方針に変えました。会議後の仕事なら、普段の記録に加え、期限や宛先の確認、送付前の承認が必要な場合も試します。',
          '完了状況を連携する場合は、通知直前に仕事が完了したときや、期限・次の会議が変更された場合も確かめます。議事録の修正から共有、予定登録、期限確認にかかった時間や漏れを今の方法と比べて、自動化を進めるか判断します。',
        ],
        relatedArticles: ['set-a-finish-line', 'review-an-ai-workflow'],
      },
    ],
    references: ['note-harness-package', 'youtube-company-rules', 'note-harness-evaluation', 'note-harness-overevaluation', 'google-meet-events', 'google-meet-artifacts', 'google-gmail-sending', 'google-calendar-events'],
    faq: 'skills-harness-plugins',
  },
  {
    slug: 'review-an-ai-workflow',
    draftedOn: '2026-12-17',
    revisedOn: '2026-12-28',
    topic: 'AIの精度改善・業務自動化',
    service: 'workflows',
    title: '業務で使うAIの精度を上げる方法｜プロンプト・ナレッジ・検証',
    description: '生成AIの回答に誤りや抜けがある、毎回仕上がりが違う。業務でAIの精度を上げるために、目的、参照資料、AIへの指示、評価基準、実務での検証と改善をどう整えるかを紹介します。',
    coreMessage: '仕事で使える結果の基準を決め、利用結果と判断理由を残しながら、AIへの指示や参照資料を改善する。',
    publishedOn: '2026-12-19',
    sections: [
      {
        title: 'AIの精度を上げるには、仕事で使える結果の基準を決める',
        outlineTitle: '目的と完成の基準',
        references: ['youtube-workflow', 'youtube-quality-criteria'],
        paragraphs: [
          'AIの回答精度を高めるには、何を正しいと判断するかを決め、必要な情報を渡し、出てきた結果を実際の業務に照らして確かめ、問題が起きた原因を改善することが大切です。',
          '例えば、AIが作った議事録で、担当者は合っていても、まだ相談中の期限が決定事項として書かれていたらどうでしょうか。元の会議記録と見比べて、確定した期限と相談中の候補日を区別できているかを確かめます。',
          '以前は手順を細かく指定していました。今は背景、目的、目標、完了条件を伝える形も使っています。例えば議事録なら、決定事項・担当者・期限が元の会議記録と一致し、未確定の内容を区別できるかを担当者と決めます。連絡や予定登録も含む仕事なら、いつ始め、どこまで進めば完了かも確かめます。',
        ],
        points: ['事実の正しさと抜け漏れ。', '依頼した書式・表現・目的との一致。', '次の作業に進める状態か、必要な確認が残っていないか。'],
      },
      {
        title: '参照資料・プロンプト（AIへの指示）・AIの選定を整える',
        outlineTitle: '参照資料・指示・AIの選定',
        references: ['note-model-output-analysis-20261221'],
        paragraphs: [
          '社内の業務には、会社独自のルール、製品情報、用語、過去の記録が関係します。どの資料が最新で正しいか、AIがどの資料を参照できるかを整理し、必要に応じて社内文書の検索や既存のシステムとの連携を使います。',
          'AIへの指示（プロンプト）には目的、使う資料、必要な項目、仕上がりの見本、判断できない場合の扱いを含めます。業務改善プロンプトとして、同じ業務で繰り返し使える指示の形にまとめると、担当者が変わっても同じ品質を保ちやすくなります。同じ指示が複数ある場合は、修正箇所がばらばらにならないようまとめます。数字や定型処理は通常のプログラムで扱う方法も検討します。',
          'どのAIを利用するかは、仕事の内容、使える資料や機能、社内ルール、費用などを確認し、実際の結果を比べて考えます。',
          '別のAIでは期待した成果が得られたのに、普段使うAIでは仕上がりが違う場合、まず良い成果物を分析して必要な要素と抜け漏れを整理します。集めた要素を指示に加え、普段使うAIで試します。',
          '期待した結果にならなければ、そのAIに目指す成果・実際の出力・使った指示や要素を渡し、違いを埋めるために必要なことを分析させます。指示を調整して試すことを繰り返します。note「[[source:note-model-output-analysis-20261221]]」（2026年12月21日）では、動画作成を例にこの進め方を紹介しました。',
        ],
      },
      {
        title: '精度を測る観点を分け、同じ資料で検証する',
        outlineTitle: '評価方法とテスト',
        references: ['note-harness-evaluation', 'youtube-quality-repeat-test', 'youtube-quality-programmatic-check'],
        sourceIds: ['openai-evaluation-practices'],
        paragraphs: [
          'note「[[source:note-harness-evaluation]]」（2026年7月4日）では、作成されたものを評価する項目を2つに分けた仕組みを紹介しました。決まった形式や数値のように機械で確認できる項目と、目的に合っているかなど内容を判断する項目です。',
          '実務では普段の資料、情報不足や例外がある資料、調整に使っていない資料も用意します。期待する結果を担当者と決め、同じ条件で変更前後を比べます。',
          'AIを使い始めた頃は、指示を一つ変えるたびに同じ指示で10回ずつ成果物を作り、求める結果が出るかを確かめていました。指定文字数のように明確な条件は、プログラムで実際の文字数を数え、条件を満たさない結果をAIに修正させる方法を使えます。',
        ],
        points: ['正確さ・網羅性：元資料の数値や事実と合うか、必須項目の欠落がないか。', '安定性：同じ条件で繰り返し使っても必要な基準を満たすか。', '業務の完了：所定の連絡や登録が成功したか、同じ処理が重複していないか。', '使い勝手：人の確認・修正にかかる時間と利用費用も含めて比べる。'],
      },
      {
        title: 'ハルシネーション・誤出力・誤操作に対応する',
        outlineTitle: '誤回答・例外への対応',
        references: ['youtube-company-rules'],
        paragraphs: [
          'AIの出力には事実と異なる内容（ハルシネーション）が含まれる場合があります。もっともらしく見える数字や文章でも、元の資料に記載がないことがあります。重要な数字や相手に送る内容は参照元を確認し、情報や権限が足りないときは未確認として残して担当者へ確認します。',
          '社内のAI業務利用ガイドラインでは、AIに渡してよい情報の範囲、出力を利用する前の確認手順、個人情報や機密情報の取り扱い、情報漏洩を防ぐための措置を定めます。ガイドラインが未整備の場合は、利用範囲を限定しながら段階的に整備します。',
        ],
      },
      {
        title: '実際に使い、どこを直すと改善するか確かめる',
        outlineTitle: '使いながら改善する',
        paragraphs: [
          '自分の公開原稿では、話した内容から下書きを作り、自分で修正した箇所と理由を次の指示に反映してきました。使った資料と修正前後の結果を残すと、繰り返し手直ししている部分を発見できます。',
          '目指す成果と実際の出力の差をAIにも分析させ、改善案を既存の指示やスキルに反映するときは、条件同士に矛盾がないかを整理します。修正後にもう一度成果物を作り、同じ評価基準で確認する過程を重ねます。',
          '一方、note「[[source:note-harness-overevaluation]]」（2026年8月27日）では、AIによる評価・修正の工程を増やしすぎて、仕組みづくりが進まなかった経験を振り返りました。今は一通り使えるものを作って人が確かめ、必要な確認を組み込んで改善することを重視しています。',
          'AIを仕事で使える精度に近づけるには時間がかかります。問題を記録し、資料・指示・手順やAIの選定を見直して、修正した箇所が以前できていた仕事に影響していないかも確認します。',
          '実際の担当者が使うと、最初の試作では分からなかった改善点が見つかることがあります。業務自動化支援では、そのフィードバックを受けて調整し、再利用して確かめる過程を重ねます。',
        ],
        references: ['note-instruction-priority', 'youtube-quality-feedback', 'youtube-workflow-feedback-cycle', 'youtube-workflow-improvement-period', 'youtube-writing', 'note-harness-overevaluation'],
      },
      {
        title: '業務でのAIの精度改善を相談したい方へ',
        outlineTitle: '精度改善の相談',
        paragraphs: [
          '明石を拠点に、神戸・加古川・姫路など兵庫県内や大阪市周辺の事業者を支援しています。すでにAIを使っている場合も、使う仕事から相談したい場合も、普段の作業と期待する結果を伺い、改善する範囲や方法を検討します。',
          '利用中のAIの設定や指示、業務手順の見直しはAI導入・業務改善支援で相談いただけます。独自の評価・検証機能や自動化の仕組みを開発する場合は、AI業務自動化支援でご相談いただけます。',
          '相談時には、個人名や顧客情報を伏せた資料、AIが出した結果、修正した結果が1件ずつあると、見直すべき箇所を具体的に考えやすくなります。必要な期間や費用は対象業務と改善範囲に応じてご相談します。',
        ],
      },
      {
        title: '使っているAIの性能が変わったら、同じ記録でもう一度確かめる',
        outlineTitle: 'AIの性能が変わったとき',
        paragraphs: [
          '利用しているAIの性能が変わると、これまで使えていた仕組みにも調整が必要になることがあります。例えば議事録なら、以前うまく処理できた会議記録をもう一度使い、決定事項・担当者・期限が従来の基準を満たすか確認します。仕上がりが変わった場合は、指示や参照資料を見直し、同じ記録で再度確かめます。',
        ],
        references: ['note-retest-workflow'],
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

interface ArticleSection {
  title: string
  outlineTitle: string
  paragraphs: string[]
  points?: string[]
  table?: { caption: string; headers: [string, string]; rows: [string, string][] }
  flow?: { title: string; description: string }[]
  references?: EvidenceId[]
  sourceIds?: string[]
  relatedArticles?: string[]
}

interface Article {
  slug: string
  draftedOn: string
  publishedOn?: string
  updatedOn?: string
  revisedOn?: string
  topic: string
  service?: string
  /** 一覧の分類を、話題や関連サービスからの自動判定と変えたいときだけ指定する。 */
  readingCategory?: ReadingCategoryId
  title: string
  description: string
  /** 読みもので発信者が一番伝えたいことを一文で示す。 */
  coreMessage?: string
  sections: ArticleSection[]
  references: EvidenceId[]
  sources?: EvidenceSource[]
  /** 本人の動画・noteをもとにした読みもの。末尾に元の発信をまとめて案内する。 */
  showOriginals?: true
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

// 個別に確認した関連質問だけを案内する。
const relatedFaqs: Record<string, string> = {
  'weekly-workflows-2026-12-21': 'skills-harness-plugins',
}

// 本番の配信で確認した公開日（日本時間）。編集期間の末日・原稿の作成日とは分けて記録する。
const weeklyPublicationDates: Record<string, string> = {
  'weekly-workflows-2026-12-21': '2026-12-19',
  'weekly-ai-adoption-2026-12-27': '2026-12-30',
  'weekly-training-2026-12-30': '2026-12-30',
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
    const faq = relatedFaqs[reading.slug]
    if (articles.some(article => article.slug === reading.slug)) throw new Error(`週次読みものの設定を確認してください: ${reading.slug}`)
    articles.unshift({
      slug: reading.slug, title: reading.title, description: reading.description,
      coreMessage: reading.coreMessage, topic: reading.topic, service: reading.service, draftedOn: reading.draftedOn,
      publishedOn: weeklyPublicationDates[reading.slug],
      sections: reading.sections, references: [], sources: reading.sources, showOriginals: true, faq,
    })
  }
}

// サイトマップと同じ、公開したページの変更記録を使う。
for (const article of articles) {
  if (!article.publishedOn) continue
  for (const change of manualPageUpdates) {
    if (change.path === articlePath(article.slug) && change.date > (article.updatedOn ?? article.publishedOn)) {
      article.updatedOn = change.date
    }
  }
}

/** 一覧で見せる1文。「〜方へ。」のような前置きを飛ばし、内容を言い切る最初の文を選ぶ。なければ最後の文にする。 */
export function articleSummary({ description }: Pick<Article, 'description'>) {
  const sentences = sentenceSegments(description)
  return sentences.find(sentence => /(?:ます|ました|ません|です|か)。$/u.test(sentence)) ?? sentences.at(-1)!
}

export function articlePath(slug: string) {
  return `/articles/${slug}/`
}

export const inlineSourcePattern = /\[\[source:([a-zA-Z0-9_-]+)\]\]/g

export function sectionInlineSources(article: Article, section: ArticleSection): EvidenceSource[] {
  const ids = new Set(section.paragraphs.flatMap(paragraph =>
    [...paragraph.matchAll(inlineSourcePattern)].map(match => match[1]),
  ))
  return [...ids].map(id => {
    const custom = article.sources?.find(source => source.id === id)
    if (custom) return custom
    if (Object.hasOwn(evidence, id)) return { id, ...evidence[id as EvidenceId] }
    throw new Error(`読みものの本文に対応する出典が見つかりません: ${article.slug}/${id}`)
  })
}

export function sectionSources(article: Article, section: ArticleSection): EvidenceSource[] {
  return (section.sourceIds ?? []).map(id => {
    const source = article.sources?.find(item => item.id === id)
    if (!source) throw new Error(`読みものの節に対応する出典が見つかりません: ${article.slug}/${id}`)
    return source
  })
}

export function articleLink(slug: string) {
  const article = articles.find(item => item.slug === slug)
  if (!article) throw new Error(`関連記事が見つかりません: ${slug}`)
  return { href: articlePath(article.slug), label: article.title }
}

// 読む順は表示だけで変える。後から足した節もデータの末尾に置き、公開済みの目次ID・計測IDは元の番号を保つ。
const sectionOrders: Record<string, number[]> = {
  'ai-business-efficiency-examples': [0, 2, 7, 1],
  'review-an-ai-workflow': [0, 1, 2, 3, 4, 6],
}

/** 記事ページの目次・本文と、記事一覧の「書いてあること」で使う、読む順に並べた節。 */
export function sectionsInReadingOrder(article: Article) {
  const indexed = article.sections.map((section, index) => ({ section, index }))
  const leading = sectionOrders[article.slug] ?? []
  return [...leading.map(index => indexed[index]), ...indexed.filter(({ index }) => !leading.includes(index))]
}
