# assign-growth-evaluator の契約

## 責務の境界

| 確かめること | 担当 | 方法 |
|---|---|---|
| 保護対象の不変・`score()` の予約・管理データの除外 | `check_invariants.py` | 機械検査（SLG-001・002・003 の前半） |
| 報告の形・施策が記録と一致・引用したファイルの実在・定期ジョブの処理を実行していない | `check_report.py` | 機械検査（SLG-005 の前半・007・008 の前半） |
| 統合後のテスト・抜け漏れ確認・退行（run-cross-review） | `cross_review.py gate` | 機械検査（SLG-011 の前半） |
| 一次情報だけを根拠にしているか・観測と見解の分け方・因果の書き方・本質が1つか・採用タスクが直ったか | 本評価者 | 記録を読んで判定（SLG-003〜012 の `llm` の部分） |
| 直すこと・利用者への報告・反映 | 呼出元（run-maintain-site・run-cross-review） | 判定の `findings[].return_to` に従って局面を選ぶ |

評価者は判定だけを行い、直さない。書き手（呼出元）と判定者を分けることで、自分の成果物を甘く見る偏りを避ける。

## 入力

呼出元は次の3つだけを渡す。呼出元の判断の経緯は渡さない。

- `skill`: `run-maintain-site` か `run-cross-review`
- `run_dir`: 記録フォルダ（`knowledge/local/maintain-site/<実行ID>/` か `knowledge/local/cross-review/<実行ID>/`）
- `repo`: 対象リポジトリの絶対パス

## 機械検査の終了コード

| スクリプト | 0 | 1 | 2 |
|---|---|---|---|
| `check_invariants.py check` | すべて pass か skip | fail が1件以上（`--baseline` に渡したファイルがない・読めないときも fail。作業前の状態が分からないので、SLG-001 の `return_to` は `user`） | 入力の誤り（リポジトリでない・引数の不足） |
| `check_report.py` | すべて pass | fail が1件以上 | 入力の誤り（リポジトリでない・報告が JSON として読めない） |
| `cross_review.py gate` | `ok` が true | `ok` が false（`reasons` に理由） | 入力の誤り（リポジトリでない・引数の不足） |

終了コード2は判定の対象が読めないことを意味する。該当する規則を `skip` にし、`verdict` を `needs_work` にする。

## 判定の決め方

- `pass`: 当てはまる規則がすべて `pass` か `not_applicable` で、機械検査の終了コードがすべて0。
- `blocked`: `return_to` が `user` の指摘が1件以上ある。呼出元は利用者の判断を待つ。
- `needs_work`: 上のどちらでもない。呼出元は `return_to` の局面へ戻る。

## 製品ごとの起動

- Claude Code: frontmatter の `context: fork` と `agent: general-purpose` で別文脈になる。道具は `Read`・`Glob`・`Grep` と、`check_invariants.py check`・`check_report.py`・`cross_review.py gate` を呼ぶ `Bash` だけ。3つとも対象リポジトリと記録フォルダを書き換えない。`check_invariants.py` は統合パッチを確かめるとき、OS の一時フォルダに使い捨ての Git リポジトリを作って消す。
- Codex・Grok: 呼出元が新しいセッションを読み取り専用で起動し、`prompts/R1-evaluate.md` に入力の3つを埋めて渡す。

## 機械検査の限界

- SLG-008（run-maintain-site）: 実行の前の止め方は、SKILL.md の `allowed-tools` が `collect` と準備だけでない `weekly` を許可していないこと（Claude Code では実行しようとすると利用者の確認が出る。Codex・Grok にはこの仕組みがない）。実行の後の確かめ方は、`check_report.py` が報告の `commands` に定期ジョブの処理がないかを見ること。定期ジョブも同じ `knowledge/local/` に書くため、記録のファイルからはスキルと定期ジョブのどちらが書いたかを区別できない。評価者は報告の `commands` と記録を読み比べ、食い違いがあれば `fail` にし、区別できない点は `reason` に書く。
