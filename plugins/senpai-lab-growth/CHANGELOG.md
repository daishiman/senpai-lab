# Changelog

このプラグインの変更を記録する。書式は [Keep a Changelog](https://keepachangelog.com/ja/1.1.0/)、版は [Semantic Versioning](https://semver.org/lang/ja/) に従う。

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
