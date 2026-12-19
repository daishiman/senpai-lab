# Changelog

このプラグインの変更を記録する。書式は [Keep a Changelog](https://keepachangelog.com/ja/1.1.0/)、版は [Semantic Versioning](https://semver.org/lang/ja/) に従う。

## [1.6.7] - 2026-12-19

### Changed

- AIの精度向上と業務自動化の品質改善について、本人の実践・参照資料・評価と改善の観点を公開説明と検索意図に反映し、定点観測で対象ページを確認する。トップは課題解決、人の育成、組織の継続改善を中心に据える。

## [1.6.6] - 2026-12-19

### Changed

- 顧客の繰り返す業務を、出来事・指定時刻・受信から自動で開始し、情報処理、承認、他の道具への連携、カレンダー・タスク登録、条件付きリマインド・完了確認まで進める想定例に改善。工程の順序と公開HTMLの表示、顧客ごとの調整条件を検査する。生成記事にも同じ説明・根拠の規律を反映。

## [1.6.5] - 2026-12-19

### Changed

- 活動紹介、過去の開催記録と今後の参加導線、勉強会の概要、重複ナビゲーション、公式動画サムネイル、導入に必要な時間と金額の目安、税抜の統一と日常業務・自動化を中心にした相談フォームを継続レビューの基準に追加する。

## [1.6.4] - 2026-12-19

### Changed

- 読者の仕事・課題から、連絡や次の作業まで進むAI業務自動化の具体例を示す。本人の実践・公開発信・活動によって人となりと支援方針の根拠を伝える。旧専門用語の再混入、想定例と実績の混同、固定フッターの再導入を公開前検査で防ぐ。旧定点観測を保ち、業務語の新質問IDで比較する。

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
