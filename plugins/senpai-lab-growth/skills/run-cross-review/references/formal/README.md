# TLA+ による相互レビューの検証

`ElegantReview.tla` は思考リセット、9・9・12種の並列分析、最大3回の改善、検証、承認済み反映を有限状態で表す。検証結果には4条件、必須配列、担当・検査の成功、30種の網羅、記録と版の一致、保護条件を含める。

実際のコードの `verify` / `gate` / `apply` に対応する抽象モデルであり、ブラウザーの見た目、事業の未確定条件、実装全体の正しさは個別に検査する。

TLC 1.7.4 の公式配布 jar を取得し、このフォルダで次のように実行する。公式配布物の SHA-1 は `bee4a54f3ee3d4afc347c3240ec2d9e93b075104`。

```sh
java -cp /path/to/tla2tools.jar tlc2.TLC -config ElegantReview.cfg -workers 1 ElegantReview.tla
java -cp /path/to/tla2tools.jar tlc2.TLC -config LegacyGate.cfg -workers 1 ElegantReview.tla
```

`ElegantReview.cfg` は全状態で `TypeOK`、`AnalysisBeforeImprovement`、`SafeApply` が成立すること。`LegacyGate.cfg` は旧合格条件の欠落を意図的に再現し、`SafeApply` の反例で失敗することを期待する。TLC の反例と実機械検査の結果は実行の記録に保存する。TLC は [公式リリース](https://github.com/tlaplus/tlaplus/releases/tag/v1.7.4) から取得できる。
