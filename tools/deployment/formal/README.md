# 本番接続・回復の形式検証

`ProductionGate.tla` は、アカウント・資源照合、配信停止中かつ既存ジョブ終了後の設定更新、同じ世代のSecret登録、D1更新、公開、未認証拒否、監視Worker更新、独自ドメインと本人認証を有限状態で表します。設定途中の誤配信、検証していない認証先への転送を成功とすること、本人認証を見ず利用可能と判定することを検証します。

`HistoryRecovery.tla` はTime Travel復元で古い分析履歴を失った場合の、ローカルの既知履歴を全件再送する操作を抽象化します。クラウド固有の履歴、問い合わせを対象外とします。

`Legacy` を有効にした設定は修正前の欠落条件を再現する反例検査です。正常モデルの状態数と反例はローカル検証記録に残します。各モデルはコード・CIの安全条件の抽象化であり、実サービス・顧客データ・ネットワーク動作は実テストにより検証します。

```sh
java -cp ~/.senpai-lab/verification-tools/tla2tools-v1.7.4.jar tlc2.TLC -config ProductionGate.cfg ProductionGate.tla
java -cp ~/.senpai-lab/verification-tools/tla2tools-v1.7.4.jar tlc2.TLC -config ProductionGateLegacy.cfg ProductionGate.tla
java -cp ~/.senpai-lab/verification-tools/tla2tools-v1.7.4.jar tlc2.TLC -config HistoryRecovery.cfg HistoryRecovery.tla
java -cp ~/.senpai-lab/verification-tools/tla2tools-v1.7.4.jar tlc2.TLC -config HistoryRecoveryLegacy.cfg HistoryRecovery.tla
```

TLC 1.7.4（公式配布の SHA-1 `bee4a54f3ee3d4afc347c3240ec2d9e93b075104`）を使用します。[TLA+公式配布](https://github.com/tlaplus/tlaplus/releases/tag/v1.7.4)


## Cloudflare公式情報の継続観測

`CloudflareObservation.tla` は、クラウド側の定期取得、D1の公開公式情報原本、Macでの取り込みとカーソル更新、取得履歴と差分・判断の保持を有限状態に抽象化します。成功済み観測の欠落、原本の欠落、取り込み完了前のカーソル更新、重複記録、古い基準への逆戻り、判断履歴の消失、非許可情報の保存・公開を検査します。

```sh
java -cp ~/.senpai-lab/verification-tools/tla2tools-v1.7.4.jar tlc2.TLC -config CloudflareObservation.cfg CloudflareObservation.tla
```

TLC 1.7.4による2026年12月19日の有限モデル検査では、正常設定で生成476,099状態・到達207,162状態・深さ34となり、不変条件と時間的性質に違反しませんでした。故障設定では8種類すべてで反例を検出しました。設定の `Fault` を `lost-success`、`missing-body`、`early-cursor`、`duplicate`、`stale-baseline`、`decision-reset`、`private-upload`、`private-export` に切り替えることで、それぞれの故障を再現できます。

この結果は有限の抽象モデルに関する検査です。実コードの全入力に対する同値性やクラウドサービス自体の可用性は、実装の回帰テスト・D1実測・定期実行の監視を合わせて確認します。
