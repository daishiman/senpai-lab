import type { EvidenceId } from './evidence'
import weeklyReadings from './weekly-readings.json'
import { currentChallenge, hyogoAiLabel, hyogoAiPath } from './works'

const baseArticles: Article[] = [
  {
    slug: 'training-by-individual-questions',
    draftedOn: '2026-12-19',
    topic: '法人向けAI研修・社員のAI活用',
    service: 'training',
    title: '社員によってAIの利用経験や悩みが違うとき、どんな研修なら仕事に生かせるか',
    description: 'グループでのAI研修を、一人ひとりの質問や仕事の悩みに応じる形式へ見直した理由と、研修中の進め方を実践経験から紹介します。',
    sections: [
      {
        title: '同じ内容を一緒に学ぶ研修で感じた課題',
        outlineTitle: '研修で感じた課題',
        paragraphs: [
          '企業でAI研修をする際、参加者によって担当業務、AIを使ってきた経験、今知りたいことがそれぞれ違うと感じてきました。同じ説明でも、初めて聞く方には難しく、普段から使っている方には既に知っている内容である場合があります。',
          '会社で研修を受けるときは、普段の仕事の時間を調整して参加する方もいます。自分が今困っていることと内容が離れていると、せっかく確保した時間を仕事へ生かしづらいことがあります。',
          'そこで、参加者が自分の仕事について質問し、その場で解決に取り組む形に研修の進め方を見直しました。',
        ],
      },
      {
        title: '一人ひとりの質問から研修を組み立てる',
        outlineTitle: '質問から進める方法',
        paragraphs: [
          'まず、普段どのような仕事をしているか、仕事の中でどこに困っているか、どのAIをどう使っているかを伺います。今はAIを使っていない方でも、知りたいことや試してみたいことを教えていただければ、その内容から始められます。',
          '例えば、報告書の下書きが思うような内容にならないという質問なら、元の資料、報告先が必要な情報、出力の確認方法を一緒に整理します。画面で実演しながら、必要に応じて参加者本人にも操作していただきます。',
          '参加者ごとに異なる質問に応じることで、実際の仕事で直面している問題の解決を一緒に考えられます。',
        ],
      },
      {
        title: 'グループで学ぶからこそ、他の人の質問も役に立つ',
        outlineTitle: 'グループで学ぶ理由',
        paragraphs: [
          '一人ひとりに合わせる研修でも、複数の方に同じ会場で参加していただきます。ある方の質問に答えている話を他の方が聞いて、自分も同じところで困っていたと気づいたり、別の業務にも使えそうだと考えたりできるからです。',
          '参加中は、自分の業務やAIで試したいことを進めていただくこともできます。作業の中で疑問が出たら質問し、他の方への説明も聞きながら自分の課題に引き寄せて考えていただきます。',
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
    references: ['youtube-training', 'youtube-training-demo'],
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
    references: ['akashi-workshop-may', 'akashi-workshop', 'note-harness-evaluation', 'note-harness-overevaluation'],
    relatedLinks: [{ href: '/articles/review-an-ai-workflow/', label: '業務で使うAIの精度を確かめる方法' }],
  },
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
    revisedOn: '2026-12-19',
    topic: 'AI導入',
    service: 'ai-adoption',
    title: '会社のAI導入を依頼するとき、最初に何を相談するか',
    description: '明石・神戸などで会社のAI導入支援を検討している方へ。実際に事業者を訪ねて仕事の流れを伺った経験から、相談する業務と支援先を選ぶ際の確認事項を紹介します。',
    sections: [
      {
        title: '担当者と一日の流れをたどる',
        outlineTitle: '仕事の流れを聞く',
        paragraphs: [
          '以前、AIの導入支援で「次はどんなアプリを作りますか？」と先に聞いたことがあります。何を作るかに目が向いていたと、Xで振り返りました。',
          '2026年11月22日のnoteでは、実際に事業者を訪ね、仕事の現場を見ながら一日の流れについて伺った経験を紹介しました。仕事の中にすでにある情報について話し合うと、活用できそうなことが見つかり、AIを使う方法についても会話が広がりました。',
          '相談では、解決したいことを聞いたうえで、担当者と普段の一日を順にたどります。現場や使っている資料を見せていただくことで、どこに手間があり、何につながる情報なのかを一緒に考えられます。',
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
      {
        title: '依頼先を比較するときに聞いておくこと',
        outlineTitle: '依頼先を比較する',
        paragraphs: [
          '明石や神戸で業務のAI導入を相談する場合も、まずどの業務の困りごとを解消したいかを伝えます。業務の聞き取りから実際に使う仕組みの構築や社員の研修まで、どの範囲を依頼できるか確かめます。',
          '最初に小さな業務で試す場合は、何をもって使える状態と判断するか、試作と本導入それぞれの見積もり、導入後に現場で使う人への説明や修正の相談についても確認しておくと、依頼先を比較しやすくなります。',
        ],
      },
    ],
    references: ['x-discovery', 'youtube-hearing', 'youtube-method', 'note-ai-listening', 'youtube-prototype'],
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
    revisedOn: '2026-12-19',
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
          '仕組みを作り始めた頃は、相手の希望を正確に把握できず、意図と違うものを作ってしまうことがありました。2026年6月28日のnoteでは、聞き取りの項目を整理し、実際に自分で使って改善するようにした過程を振り返っています。',
          '一つの長い指示に多くの仕事を詰め込んだ方法も見直しました。それぞれの作業手順、作業を分担するAI、処理を行うプログラム、参考資料を組み合わせ、共有できる形にしました。機能をまとめたものはプラグインと呼ばれます。使う方が複雑な準備や指示を毎回意識せずに、必要な仕事を進められる形を目指したためです。',
        ],
      },
      {
        title: '成果物を評価して、改善を重ねる',
        outlineTitle: '出力を検証する',
        paragraphs: [
          '2026年7月4日のnoteでは、Claude Codeで使う仕組みに、形式の検査など機械で確認できる条件と、AIが内容を評価する条件を組み込んだ実践を紹介しました。成果物が期待に合っているかを確かめ、修正してから再度検証します。',
          '8月27日の振り返りには、評価工程を増やしすぎた結果、その日の作業が思うように進まなかった経験も書きました。必要な品質を保ちながら、どの確認が本当に必要なのかを見直すようにしました。',
          '仕組みを作る過程でも、必要な作業を順序に沿ってつなぎ、問題が出たときの対応や記録を組み込む構想を公開のnoteで説明しました。',
        ],
      },
    ],
    references: ['note-harness-package', 'note-harness-evaluation', 'note-harness-improvement', 'note-harness-overevaluation'],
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
          '以前は手順を細かく指定していました。今は背景、目的、目標、完了条件を伝える形も使っています。例えば議事録なら、決定事項・担当者・期限が元の会議記録と一致し、未確定の内容を区別できるかを担当者と決めます。連絡や予定登録も含む仕事なら、いつ始め、どこまで進めば完了かも確かめます。',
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
