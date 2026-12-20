# Changelog

このプラグインの変更を記録する。書式は [Keep a Changelog](https://keepachangelog.com/ja/1.1.0/)、版は [Semantic Versioning](https://semver.org/lang/ja/) に従う。

## [1.9.1] - 2026-12-20

- 登録確認日から7日後以降の有効な2観測を改善条件とする。追加取得失敗時は公開文改善を保留し、30思考法・8条件の根拠と独立確認範囲を検査する。

## [1.9.0] - 2026-12-20

- Google計測の読み取り診断・日次取得・補完・施策更新を統合し、運用初期の計測待ちを判定する。日次・週次改善にelegant-reviewの30思考法・8条件を追加。

## [1.8.1] - 2026-12-20

- 初回相談フォームの自動受付メール・業務用Gmailへの控え・お礼文と重複防止を共通確認基準に追加。

## [1.8.0] - 2026-12-20

- 本人が確定した指摘を共通の再発防止基準として管理。週次記事・日次公開文改善・横断レビューの生成と独立評価に読み込み、各基準の根拠付き判定を確認する。基準・事業情報変更時は再評価する。
- 研修の対面原則・出張費、初回打ち合わせの交通費無料、日程候補と対面場所のフォーム案内を反映した。

## [1.7.5] - 2026-12-20

- 目次の設置基準と無料相談案内を全ページで共通管理し、公開文とYouTube・note原典の全件棚卸し・三者独立照合を運用へ追加。週次読みものの各節に確認済み出典と再生位置を対応させる。

## [1.7.4] - 2026-12-20

- 屋号の表示を SenpAI Lab に統一し、目次の冒頭配置と控えめな無料相談案内を共通レイアウトで管理する。

## [1.7.3] - 2026-12-20

- Googleタグの実通信を確認し、ページビューの二重送信を解消。共通のURL設定を初期化前に適用する運用手順を追加。

## [1.7.2] - 2026-12-20

- 目次の内容を優先し、無料相談への案内を一覧の下に控えめに配置する共通設計とビルド検査を追加。
- 日本国内の閲覧ではアクセス計測を初期状態で有効にし、明示的な選択の優先と地域判定・停止の検査を追加。

## [1.7.1] - 2026-12-20

- 各ページのFAQ・目次の無料相談導線・テーマ別の発信ページと日次更新を共通の運用手順に追加。

## [1.7.0] - 2026-12-20

- 地域検索と検索意図ごとのページ対応をデータ化し、公開ビルドで情報のつながり・無料相談への導線を更新する。管理画面で実測クリックと照合する。Web版のAI検索を優先し、CLIは確認できない対象の補完として記録する。

### Added

- `scripts/check_verdict.py`: 評価者の判定が rubric の12規則すべてに理由を持ち、機械検査の結果と食い違わないかを確かめる。`run-cross-review` の `record-evaluation`・`apply` と、`run-maintain-site` の評価の直後（`check_verdict --report`）で使う。
- `scripts/ai_launch.py`: AI を起動する直前の共通判定。Codex は通常の利用枠が60%未満のときだけ起動し、Claude と Grok は残量を確かめる方法がないので「利用者の判断待ち」と記録する。APIキーの類は子プロセスに渡さず、外した変数の名前だけを残す。読み書きの境界（実データ・秘密情報・他の担当のコピー・本物の作業ツリー）を保証できないときは起動しない。
- `formal/`: 判定・評価・反映の結び付きの TLA+ モデル（`ElegantReview`、58,982 状態で違反なし）と、旧来の判定の反例（`LegacyGate`、9手）。`skills/run-cross-review/references/formal/` から移した。

### Changed

- `run-cross-review`: `apply` は判定に使ったバイト列を `apply/frozen.patch` に固定してそのまま当て、排他（`.apply.lock`）で1つずつ行う。作業ツリーに触る前に `applied.json`（`state: prepared`）を残す。`gate --final` で、独立評価との一致を含めた反映前の最終判定を確かめられる。
- `run-cross-review`: `record-evaluation` は評価結果を `check_verdict` で確かめ、実行ID・対象スキル・`patch_sha256`・検証の入力・`checks.json` の識別値が一致するときだけ保存する。
- `run-cross-review`: verify は基準版の写しでもテストを回し、パッチで新しく落ちた項目だけを不合格の理由にする（前からの失敗は要確認）。improve は基準版を写す直前300秒以内に変わったファイルを `base-recent.json` に記録する。起動直前の判定は段階・担当ごとに `allowance.json` に残す。Claude Code の改善には Bash を渡さない。
- `run-maintain-site`: `weekly` の段階の結果を `RECORD_STATES`・`NOTIFY_STATES` に揃えた。DB への取り込みは読めない記録や行を飛ばして件数を表示し、正常な部分だけを取り込む。飛ばしたものが残る記録は次回も読み直し、`db` は終了コード1を返す。同期の再試行と `--as-of` の台帳を加えた。
- 週次の改善の分析期間を、管理画面と同じ確定日に揃えた。記録の置き場所と1週1件の判定は、週の終わりのまま。
- 施策IDで提案から効果測定まで追えるようにした。管理画面の最上位の提案と週次の改善対象を、同じ順位付け（`improvement_targets`）で決める。
- 管理画面: Codex の定点質問と Search Console の生成AI面を分けて表示し、施策カードから改善記録へ移れるようにした。375px 幅の表示・キー操作の順序・読み上げ・データ欠けの表示を整え、各表に見出しと同じ名前を付けた。
- `run-cross-review`（20261219-135511 の1回目の実測を受けた作り直し）。
  - 担当の割り当て: 依存する課題（`depends_on` と、題・理由・確かめ方で言及された id）と、同じファイルを触る課題を1つのまとまりにし、まとまりごとに担当を1人に決める。統合結果の型に `depends_on` を加えた。
  - `reassign` を加えた。保存済みの統合結果から、AI を動かさずに割り当て直せる。
  - `improve --agent` を加えた。基準版と割り当てが前回と同じときに限り、1担当だけをやり直せる。
  - 前回の記録を `rounds/` に写す。担当範囲の分だけ、前回の差分（報告前のものは `reported: false`）と抜け漏れ確認の指摘を `carried.json` で引き継ぐ。当て直せなかった差分は指示文に載せる。
  - 改善の時間上限を割り当ての件数に比例させた。`min(5400, 900 + 450 × 件数)` で、`workflow-manifest.json` の `time_budget` が正本。
  - `apply` の照合を、統合パッチが触るファイルだけに絞った（T21 の本人判断）。反映した後に、今の作業ツリーでテストをもう一度回す。不合格のときは、ファイルごとに `git apply -R --include` で統合パッチの部分だけを外す。別の作業の変更と重なって外せないファイルは、戻さずに `kept` に記録する。
- 施策の優先度 `score()` を実装した（利用者が式の実装を委ね、写しで試験に合格した版を反映することを承認した）。効果・確かさ・急ぎ度の重み（急ぎ度0でも半分残す）・工数による着手しやすさ・人の手の要る度合いを掛け合わせ、0〜100 の整数にする。読めない値は上に出しすぎない側に倒す。
- `rank()`: `evidence_order` の段を先に守り、同じ段の中を `score()` の高い順、同点は ID 順に並べる。`priority_method` は `evidence_order+score`、`priority_reason` に段と段の中の優先度を書く。
- INV-reserved: `score()` の TODO(human) と NotImplementedError の目印を確かめる検査から、人の承認した版の sha256（`references/invariants.json` の `reserved.sha256`）と照合する検査に変えた。モジュールの最上位で `score` を2回以上定義・代入・import したときも fail にする。`check_invariants.py digest` で今の値を出せる。式を変えるのは人だけで、変えたら値を `reserved.sha256` に写す。
- `assign-growth-evaluator` の rubric を 1.3.1 にした（SLG-002 の説明の文言だけ。判定は INV-reserved の結果のまま）。

### Fixed

- `run.py`: 実行ロックを、変数の削除に頼らず明示的に閉じる。
- `tools/test-coverage.py`: どれかのスイートが落ちても全スイートを最後まで回し、失敗をまとめて終了コード1を返す。
- `cross_review.py`: `apply` が不合格のときに backup を写して戻していたため、backup の後に別の作業が入れた変更まで消していた（TLA+ のモデル検査の反例、8 状態）。統合パッチの部分だけを外す方式にした（同じモデルで 69 状態を検査し成立）。
- `run-maintain-site` の `workflow-manifest.json`: `weekly` の説明を `release.py` の実装（機能ブランチと PR）に合わせた。
- `cross_review.py`: git が日本語のファイル名を引用符付きで返し、割り当てと照合できなかった。`core.quotePath=false` で実名のまま扱う。
- `cross_review.py`: Grok の利用者フックが作業コピーに作る `.artifact-delivery/`（秘密の鍵を含む）を差分から外した。あった場合は `verify/checks.json` の `tool_state` に記録する。
- `tools/monitoring/test_monitor.py`: 再試行の時間切れの試験が `ROOT/knowledge/local` を差し替えておらず、本物の監視記録と履歴 DB に試験の点検を書いていた。保存先を一時フォルダへ差し替え、書いた件数も確かめる。
- `run-maintain-site` の `SKILL.md`: 呼び出し条件の数、説明の動詞、冒頭 30 行の禁則が採点基準を満たさず 77 点だった。説明と冒頭の禁則を直して 100 点にした。

## [1.6.7] - 2026-12-19

### Changed

- AIの精度向上と業務自動化の品質改善について、本人の実践・参照資料・評価と改善の観点を公開説明と検索意図に反映し、定点観測で対象ページを確認する。トップは課題解決、人の育成、組織の継続改善を中心に据える。

## [1.6.6] - 2026-12-19

### Changed

- 顧客の繰り返す業務を、出来事・指定時刻・受信から自動で開始し、情報処理、承認、他の道具への連携、カレンダー・タスク登録、条件付きリマインド・完了確認まで進める想定例に改善。工程の順序と公開HTMLの表示、顧客ごとの調整条件を検査する。生成記事にも同じ説明・根拠の規律を反映。

## [1.6.5] - 2026-12-19

### Changed

- 活動紹介、過去の開催記録と今後の参加導線、勉強会の概要、重複ナビゲーション、公式動画サムネイル、導入に必要な時間と金額の目安、税抜の統一と日常業務・自動化を中心にした相談フォームを継続レビューの基準に追加する。

## [1.6.3] - 2026-12-19

### Changed

- 相談フォームと一般サービスの説明を顧客の課題・成果・相談目的で表現し、既存回答ID、管理と公開の整合、AI製品の提供元・公式の名称/改称確認を継続レビューの基準に追加する。

## [1.6.2] - 2026-12-19

### Added

- 既存の定期CIと同じ22:17 JSTにCloudflare公式情報をMacと独立して取得し、非公開の分析D1へ保存する。日別・ソース別の観測状態、時刻と成功本文の識別値を記録する。公式文書の成功本文は圧縮・SHA照合し、同じ版を重複保存しない。
- Macの日次・週次・手動の取得時にD1の未処理観測を取り込み、既存差分と判断台帳に統合する。部分失敗の再試行、遅着観測の原本保存、同じ版の二重差分防止を検証した。D1側の公式情報はローカル通常履歴の同期対象から除外する。

## [1.6.1] - 2026-12-19

### Changed

- 既存の週1回のAI施策分析にCloudflare公式差分の確認を含める。公式URL・取得日時と判断候補を記録し、未確認の差分を優先して、費用・権限・検収の確認先を示す。
- AIの判断候補を確定済みの設定や適用実績と分け、既存の相互レビューに公式差分IDと判断の種類を渡す。AI呼び出しの回数・利用枠・費用の条件を維持する。

## [1.6.0] - 2026-12-19

### Added

- Cloudflare公式RSS・仕様・料金の取得、前回差分、取得失敗と既存の成功記録、再評価・導入判断・検収結果を保存する。既存の日次収集と週次運用から同じ無料の公式情報取得処理を使う。
- 本番の検索可読性、Cloudflareネイティブ機能と費用、固定検索語、問い合わせ4区分と管理同期の確認手順を運用・相互レビューに追加。
- 実画面の余白・見出し階層・自然改行・スクロール・サービス、料金条件、AI製品選択、Hyogo AIの公開事実を同じ正本と照合する。

## [1.5.0] - 2026-12-19

### Added

- `run-cross-review` に30種の思考法、4条件、ページ設計とヒアリングの確認基準、TLA+ の検証モデルを追加。
- 思考法の適用記録と検証した版の照合を共通の実行記録に残す。

### Fixed

- 検査記録の欠損、担当の統合失敗、検証した版との不一致を合格として扱わないよう相互レビューの判定を強化。
- 3スキルの独立評価（N1〜N12）の指摘を直した。
  - `allowed-tools` の Bash 規則を `${CLAUDE_PLUGIN_ROOT}` で始まる形に固定し、記録の書き込みは `Edit(knowledge/local/**)` にした。
  - `check_invariants.py`: 保護対象の判定を1つの関数にまとめ、入れ子の `.gitignore` も読むようにした。git の時間切れを失敗として扱う。`verify/merged.patch` がなければ `skip`（verify が終わっていない）、空なら `pass` にした。
  - `check_report.py`: insights に施策があるのに `next_actions` が空なら不合格にした。
  - 評価者: 作業前の状態（baseline）がないときの差し戻し先を `user` にした。対象リポジトリと記録フォルダを書き換えない範囲を `references/evaluator-contract.md` に明記した。
  - `cross_review.py`: 担当へ渡す型で、レビューの `method` と抜け漏れ確認の `condition` を正本の id に絞った。Grok が表示名や4条件を書いて記録不完全になるのを防ぐ。
  - `run-maintain-site`: 週次の準備の出力に `analysis/`・`insights/`・`analytics-history.sqlite3` を加え、`weekly --prepare-only --vault` の引数の順を揃えた。`check_report.py` の終了コード 1（記録して評価へ進む）と 2（止める）の扱いを書いた。
- `cross_review.py`: macOS の一時領域（`/var` は `/private/var` への別名）で、基準版の対象ファイルが 0 件になり、指紋が空入力の SHA-256 のまま照合されていた。作業領域と照合の root を実体パスに揃え、対象 0 件では指紋を作らずに止めるようにした。

## [1.4.0] - 2026-12-19

### Added

- `assign-growth-evaluator`: 2つの run スキルの成果物を、書き手と別の読み取り専用の文脈で確かめる評価者。判定基準 `references/rubric.json`（SLG-001〜012）、判定の形 `schemas/verdict.schema.json`、指示 `prompts/R1-evaluate.md`、責務の境界 `references/evaluator-contract.md` を持つ。
- `run-maintain-site` に `workflow-manifest.json`・`prompts/`（R1-operate・R2-report・R3-weekly-essence）・`schemas/run-report.schema.json`・`references/`（operations.md・resource-map.yaml）を追加した。
- `run-cross-review` に `workflow-manifest.json` と `references/resource-map.yaml` を追加した。
- `scripts/check_report.py`: 運用報告が入れ子の項目までスキーマどおりか、施策が最新の insights の上位から記録の順に並び、id・title・priority・evidence・metric が一字一句一致し、担当（owner）が automation と対応するか、引用したファイルが実在するかを機械検査する。
- `run-cross-review` の `gate` 段階（`cross_review.py gate`）: 統合後のテスト・抜け漏れ確認・退行の合否を終了コードで返す。
- `scripts/check_invariants.py`: 保護対象・`score()` の TODO(human)・管理データの扱いを機械検査する。守ることの正本を `references/invariants.json` に置いた。

### Changed

- 2つの run スキルの SKILL.md を、ゴールシーク実行・選ぶ前の実成果物・評価者による完了検査・frontmatter の契約（contract・feedback_contract・参照の一覧）を持つ形に作り直した。
- 外部へ書き込む `collect` と `weekly`（公開CIの変数・通知・main への push）は定期ジョブだけが実行し、スキルからは実行しない（`effect: local-artifact`）。
- `scripts/run.py` に実行条件のヘッダ（PEP 723）を付けた。

### Removed

- 中身のない `skills/maintain-site/` フォルダを削除した。

### Fixed

独立した評価で見つかった問題を直した。

- `check_invariants.py`: `--baseline` に渡したファイルがない・読めない・`protected` がないときに `skip` で通っていたのを `fail` にした。統合パッチの検査で、名前を変えたファイルと消したファイルの元のパス・管理データ・`score()` の予約・`.gitignore` の除外も確かめるようにした。パッチは空の一時リポジトリで読み、作業ディレクトリに左右されない。
- `cross_review.py`: `apply` が gate を通らない記録と、今の作業ツリーに当たらないパッチを反映しないようにした。反映前のファイルの控えと新しく作ったファイルを `applied.json` に残す。2人以上の担当にまたがるタスクは needs_human にする。段階をやり直したときに前回の結果が残らないようにした。管理データ・`.gitignore` に触れる差分を統合しない。
- `run.py`: 週次の一次情報（YouTube・note と文字起こし）の一覧を `readings/<週>/sources.json` に残すようにした。X の投稿は `signals.json` に分け、題材の候補として扱う。
- 運用報告の `owner` を `scheduled-job`・`user` の2つにし、`automation` から決まるようにした。
- 3つのスキルの `allowed-tools` を、使うサブコマンドだけに絞った。`collect`・準備だけでない `weekly`・`apply` は事前に許可せず、Claude Code では実行のたびに利用者の確認が出る。評価者は3つの検査コマンドだけを使う。判定基準 SLG-001 をスキルごとの判定に分け、SLG-008 には機械検査で実行者を区別できないことを書いた。
- 文書を実装に合わせた（`db` の終了コード、`insights` の書き込み先、DB への取り込みの時機、`{{week}}` の定義、レビューの指示での X の扱い）。

## [1.3.0] - 2026-12-19

### Added

- 監視項目の定義（`knowledge/monitoring/`）と観測値のDB取り込み（`run.py db`）。
- 3者の相互レビュー（`run-cross-review` と `scripts/cross_review.py`）。
