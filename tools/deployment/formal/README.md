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
