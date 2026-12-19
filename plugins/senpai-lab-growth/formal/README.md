# TLA+ による相互レビューの検証

正本はこのフォルダです。スキルの `references/` には置かないでください。`lint-skill-tree.py` は `references/` の入れ子と `.tla`・`.cfg` を許可しません。スキルから見るときは [formal.md](../skills/run-cross-review/references/formal.md) を開きます。

## モデルが表すこと

`ElegantReview.tla` は、相互レビューの流れを有限の状態で表します。流れは、思考リセット、9・9・12種の並列分析、最大3回の改善、検証、独立評価、承認つきの反映です。

モデルの動作と、`scripts/cross_review.py` の関数の対応は次のとおりです。

| モデルの動作 | コード | すること |
|---|---|---|
| `Verify` | `verify` | 新しい `checks.json` を書く。`created` の時刻が変わるので、`checks.json` の SHA-256 は毎回変わる。モデルでは `checksId` が1つ増える。`evaluation.json` は消さない。 |
| `ChangePatch` | （改善のやり直し・手での編集） | 統合パッチの版 `patchVersion` が変わる。 |
| `GateOK` | `gate` | 機械検査がすべて通り、`checks.json` の `patch_sha256` が今の `merged.patch` と一致する。 |
| `Pin` | 呼出元 | 評価を始める前に、今の `checks.json` から `patch_sha256` と `checks.json` の SHA-256 を写して固定する。 |
| `RecordEvaluation` | `record_evaluation` | 古い `evaluation.json` を先に消す。関門が通り、固定した値が今の `checks.json` と一致するときだけ、新しい記録を書く。判定は `pass`・`needs_work`・`blocked` のどれか。機械検査に不合格が残るときは `pass` にならない（`check_verdict.validate` が拒否する）。 |
| `Approve` | `apply --approve` | 利用者が反映を承認する。 |
| `EvaluationOK` | `evaluation_ok` | 記録の判定が `pass` で、記録の `patch_sha256` と `checks_sha256` が今の版と一致する。 |
| `Apply` | `apply` | 承認・関門・評価の一致がそろったときだけ反映する。 |
| `Retry`・`Stop` | 呼出元 | 改善をやり直す。3回で止める。`blocked` なら利用者の判断を待つ。 |

モデルの `record` は `verify/evaluation.json` です。`record.verdict` は記録の `result.verdict`、`record.patch` は `patch_sha256`、`record.checks` は `checks_sha256` に当たります。実際の記録には、ほかに `run_id`・`target`・`inputs` があります。モデルでは省きます。

## 設定の定数

`ApplyPolicy` は、反映の前に評価をどう確かめるかです。

- `bound`: 判定が `pass` で、評価した版と検証の記録が今のものと一致するときだけ反映する。今のコードはこれです。
- `stale`: `pass` なら、版や検証の記録が違っても反映する。
- `unevaluated`: 評価がなくても反映する。

`LegacyGate` が TRUE のときは、旧来の検査（テスト・抜け漏れ確認）だけで反映できます。評価も、パッチの一致も見ません。

## 不変条件

- `TypeOK`: 変数の型が正しい。
- `AnalysisBeforeImprovement`: 30種の分析を終えてから改善を始める。
- `SafeApply`: 反映したパッチは、機械検査がすべて通り、検証した版と同じで、利用者が承認している。
- `NoUnevaluatedApply`: 評価者の `pass` なしに反映しない（未評価のまま反映しない）。
- `NoStalePassApply`: 別の版や別の検証に対する `pass` を使い回して反映しない（古い `pass` を流用しない）。

## 実行方法

作業フォルダはこのフォルダです。`-noGenerateSpecTE` を付けると、反例のファイル（`ElegantReview_TTrace_*.tla`）をこのフォルダに作りません。`-metadir` には、リポジトリの外のフォルダを指定します。

```sh
JAR=/path/to/tla2tools.jar
META=/tmp/tlc-meta
java -XX:+UseParallelGC -cp "$JAR" tlc2.TLC -noGenerateSpecTE -metadir "$META" -config ElegantReview.cfg ElegantReview.tla
java -XX:+UseParallelGC -cp "$JAR" tlc2.TLC -noGenerateSpecTE -metadir "$META" -continue -config LegacyGate.cfg ElegantReview.tla > legacy.log
grep 'is violated' legacy.log | sort | uniq -c
```

- `LegacyGate.cfg` では、2つの反例をどちらも見るために `-continue` を付けます。`-continue` がないと、最初の反例で止まります。
- `-continue` を付けると、違反があっても TLC の終了コードは0です。出力の `is violated` の行で判断してください。
- `-continue` の出力は100万行を超えます。ファイルに書き出してください。

## 期待する結果

- `ElegantReview.cfg`（`LegacyGate = FALSE`、`ApplyPolicy = "bound"`）: 5つの不変条件が、到達できるすべての状態で成り立つ。
- `LegacyGate.cfg`（`LegacyGate = TRUE`）: `NoUnevaluatedApply` と `NoStalePassApply` の両方に反例が出る。`TypeOK` と `AnalysisBeforeImprovement` は成り立つ。
- `ApplyPolicy` を `stale` にすると `NoStalePassApply` に、`unevaluated` にすると両方に反例が出る。この2つの設定はリポジトリに置きません。

## 実際の結果

2026-12-19 に、TLC2 Version 2026.12.16.022133（rev: 7c00e6c）、OpenJDK 19.0.1、1 worker で実行しました。

| 設定 | 結果 | 生成した状態 | 異なる状態 | 深さ |
|---|---|---|---|---|
| `ElegantReview.cfg` | エラーなし | 58,982 | 16,875 | 18 |
| `LegacyGate.cfg`（`-continue` なし） | `NoUnevaluatedApply` の反例で停止（終了コード12） | 120 | 111 | 9 |
| `LegacyGate.cfg`（`-continue`） | `NoUnevaluatedApply` の違反 2,772 件、`NoStalePassApply` の違反 834 件 | 72,725 | 21,921 | 18 |
| `ApplyPolicy = "stale"`（一時の設定） | `NoStalePassApply` の違反 46 件だけ | 59,028 | 16,921 | 18 |
| `ApplyPolicy = "unevaluated"`（一時の設定） | `NoUnevaluatedApply` 146 件、`NoStalePassApply` 46 件 | 59,174 | 17,067 | 18 |

反例の要点は次のとおりです。

- 未評価のまま反映（`LegacyGate.cfg`、9手）: 分析を終える。改善して検証する。評価を記録しないまま承認する。旧来の関門だけで反映される。
- 古い `pass` の流用（`LegacyGate.cfg`、12手）: 検証の後に統合パッチが版1に変わる。旧来の関門はパッチの一致を見ないので、評価者は版0の `pass` を記録できる。承認すると、版1が版0の `pass` で反映される。
- 古い `pass` の流用（`ApplyPolicy = "stale"`、13手）: 1回目の検証に `pass` が記録される。改善をやり直して2回目の検証をする。`verify` は `evaluation.json` を消さないので、1回目の `pass` が残る。承認すると、2回目の検証の版が1回目の `pass` で反映される。今のコードは、`checks_sha256` の一致を見るのでこれを拒否します。

`SafeApply` を `LegacyGate.cfg` に加えると、旧来の関門は機械検査の不足でも反映するので、この条件にも反例が出ます（2026-12-19 の実行で 3,414 件）。`LegacyGate.cfg` では、評価に関わる2つの条件だけを確かめます。
