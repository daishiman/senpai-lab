# CI/CDと本番運用

## ブランチとデプロイの流れ

機能ブランチで変更を作成し、`main` に向けたPull Requestで検査します。合格した変更をmainへ統合すると、本番用の公開フィード取得・ビルド・検査からCloudflare Pagesの配信まで進みます。GitHubの `production` 環境はmainだけを許可します。日次の発信更新も同じ本番配信経路を通します。常設の開発・ステージング環境は使用しません。

| 段階 | 自動処理 | 記録 |
|---|---|---|
| PR | Python・JavaScriptのテスト、全対象ファイルの行・分岐80%以上、D1マイグレーション、静的ビルド、実ブラウザー検査 | GitHub Actions・カバレッジ・ブラウザー検査結果 |
| main | 最新コミットと検査済み成果物を照合 | コミットSHA・実行ID |
| DB更新 | D1の復元地点を確認し、未適用のマイグレーションを順に適用 | 非公開D1のTime Travel復元地点・公開CIの処理結果 |
| Pages配信 | 検査済みHTMLとFunctionsをDirect Upload | GitHub Actions・Pagesの配信履歴 |
| 反映確認 | 配信版、全ページ、資産、管理者画面の認証拒否を確認 | 成否・処理段階・実行ログURL |
| 定期点検 | Cloudflare WorkersのCron Triggersで30分ごとの本番HTTP点検 | 非公開D1の `operation_runs`・`monitor_snapshots` とCloudflare Workers Logs |

工程が失敗すれば後続の配信工程を止めます。配信と監視の結果は分析D1へ蓄積し、管理画面の「稼働状況」に表示します。GitHubには個人情報を含まないテスト・配信記録を7～30日間保持します。定期点検はCloudflareの非公開ログに記録します。日次集計・監視・受信の実績は非公開のデータベースに蓄積します。

## 本番資源

| 資源 | 役割 |
|---|---|
| `senpai-lab` Pages | 公開サイト・管理者画面・受信API |
| `senpai-lab-monitor` Worker | 30分間隔で主要ページとサイトマップ全ページの巡回点検、検索掲載制限、管理者画面の認証拒否を確認。公開URLを持たない |
| `senpai-lab-contacts` D1 / `ADMIN_CONTACTS` | 問い合わせ・顧客・相談案件・返信履歴 |
| `senpai-lab-analytics-history` D1 / `ANALYTICS_HISTORY_DB` | 匿名の日次・期間分析、監視状態、配信・定期監視の実行結果 |
| `senpai-lab-admin-analytics` KV / `ADMIN_ANALYTICS` | 管理画面の最新分析スナップショット |

本番公開先はCloudflareのアカウントを事前に確認してから接続します。Pages・D1・KV・Workers Scriptsを編集できる対象アカウント限定のAPIトークンを作成し、Macの作業ツリー外の権限600のファイルに保存します。APIトークンとアカウント・DB・KV識別子はGitHubのproductionシークレットに登録します。Access、受信API、Gmail、LINEの認証情報は既存の [管理画面設定](../admin-analytics/README.md) に従って本番Pagesへ登録します。

初回接続は次のコマンドで行います。同じ名前の資源がある場合は再利用し、既存の別DBへの接続やGit連携型Pagesと衝突した場合は処理を止めます。Mac同期も設定する場合は、D1とKVの編集権限に限定した専用トークンを `--sync-token-file` で指定します。省略した場合は本番接続のみ行い、Macの既存同期設定は維持されます。

```sh
python3 tools/deployment/provision.py --account-id '<対象のCloudflareアカウントID>' \
  --token-file ~/.senpai-lab/cloudflare-deploy-token \
  --repo daishiman/senpai-lab --enable
```

`--enable` で `SENPAI_DEPLOY_ENABLED=true` を設定します。既存独自ドメインが別サービスで公開中の場合は、Cloudflareの本番 `pages.dev` で配信を検査できます。独自ドメインを接続し、DNS・サイト・管理者ログイン・受信APIを確認した後はリポジトリ変数 `SENPAI_CUSTOM_DOMAIN_CONNECTED=true` を設定します。

## 版管理されたD1マイグレーション

`migrations/contacts/` と `migrations/analytics/` がD1スキーマの正本です。PRで連番、既存ファイルの改変、SQLiteとWranglerのローカルD1による実行、受信・送信・案件・AI・集計の一意制約を検査します。旧SQLパスは互換用生成ファイルです。正本からの差分はCIで検出し、再生成には `python3 tools/deployment/migrations.py --sync-compatibility` を使います。自動適用は既存データを保持できるテーブル・索引・列の追加に対応しています。既存データを変更する必要がある場合は、用途に応じた移行SQLと移行前後の検査を用意します。既存のマイグレーションを書き換えるとCIが失敗します。

異常時にはPagesの配信履歴から直前版に戻せます。D1のTime Travelはアプリの版とは独立しているため、DB復元は対象時刻以降の受信・更新を確認してから行います。自動配信を一時停止する場合は `SENPAI_DEPLOY_ENABLED=false` を設定します。分析履歴D1を復元した場合は、Macで `python3 tools/growth/d1_history_sync.py --full-resync --config ~/.senpai-lab/admin-analytics.json --repo-root "$PWD"` を実行し、ローカルに保存済みの分析履歴を再同期します。問い合わせやクラウド側で記録された運用履歴は、この再同期の対象外です。

## 本番Pagesの処理負荷とエラー

管理画面の「稼働状況」→「配信と定期監視の記録」で件数とCPU時間を確認する。毎時7分の既存ワークフローが、集計遅延を見込んで10分前までの6時間を取得する。Cloudflare側で停止した場合も、管理画面とは別のGitHub Actionsから取得する。メインブランチの「無料の時間別アクセス計測」を手動実行して再取得できる。対象Pagesの読み取り、アカウントの分析読み取り、履歴D1の読み書きには既存の本番トークンを使う。失敗時は前回値を維持し、集計終了から150分を過ぎたら管理画面に取得遅れを表示する。

- `monitor_snapshots` の `pages_health / production` は1行だけ。正常時もリクエスト数、エラー数、CPU時間p99を上書きする。エラーは同じUTC分・実行結果ごとに重複を除き、直近30日かつ最新40行まで。JSON全体の上限は32KiB。集計はCloudflareの推計を含み、個々のメモリ使用量やCPU・メモリの区別は取得できない。
- `admin_screen` は管理者認証後のGETだけを対象に、1分・1画面で先頭の代表Ray IDを記録する。6時間分の360枠を循環使用し、毎時の正常収集で期限を過ぎた一時行も削除する。許可した画面名16個と最大20文字のRay IDで、1枠のJSONは1KiB未満。追加するJSONは合計392KiB未満。索引・SQLiteの管理領域は別途。保持期限は集計実行時に適用する。処理が長期間止まっても枠数は増えない。
- 管理画面を開くたびに認証後のバックグラウンドで主キーを使ったSQLを最大1回発行し、同じ分・同じ画面の再訪は行を更新しない。URL、検索語、メール、問い合わせ、Cookie、IP、ヘッダー全体は収集しない。画面とRay IDは同時刻の候補。認証前やWorkerが強制終了した場合は記録が欠け得る。エラー画面のRay IDがあるときは直接照合する。

## 根拠となる仕様

- [Pages Functionsの指標](https://developers.cloudflare.com/pages/functions/metrics/)
- [Pages Functionsのリアルタイムログ](https://developers.cloudflare.com/pages/functions/debugging-and-logging/)

- [Cloudflare Pages Direct Upload](https://developers.cloudflare.com/pages/how-to/use-direct-upload-with-continuous-integration/)
- [D1マイグレーション](https://developers.cloudflare.com/d1/reference/migrations/)
- [D1 Time Travel](https://developers.cloudflare.com/d1/reference/time-travel/)
- [GitHubの環境と配信ブランチポリシー](https://docs.github.com/en/rest/deployments/branch-policies)
- [Cloudflare Cron Triggers](https://developers.cloudflare.com/workers/configuration/cron-triggers/)
- [Workers Freeの上限](https://developers.cloudflare.com/workers/platform/limits/)
- [D1 Freeの上限](https://developers.cloudflare.com/d1/platform/pricing/)
- [Cloudflare Workers Logs](https://developers.cloudflare.com/workers/observability/logs/workers-logs/)

## 無料枠と公開範囲

公開サイトの `sitemap.xml` はAstroのビルドで全公開ページから生成されます。監視Workerは30分ごとにこの一覧を取得し、トップ・サービス一覧・相談などの固定点検に加えて、その他の公開ページを1回最大12件ずつ巡回します。新しいページを追加して公開すると、個別のURL登録をせず監視対象に入ります。一覧の取得・検証が成功し対象が変わらない状態では、最大200ページを17回、8時間30分以内で巡回します。管理画面には一覧の公開ページ総数、今回の点検件数、巡回番号を記録します。今回の対象外のページは、その記録では未確認です。

サイトマップは上限64KiB、200ページ、自サイトの公開用正規パスのみを受け付けます。独自ドメインの接続前に `senpai-lab.pages.dev` を点検する場合も、サイトマップのURLはビルドと同じ `CANONICAL_ORIGIN`（`https://senpai-lab.com`）と照合し、HTTP点検先は `PUBLIC_ORIGIN` のまま維持します。取得失敗、形式不正、重複URL、他のオリジンのURL、認証・API経路、上限超過の場合は追加巡回を停止し、固定点検を続けて失敗を記録します。同時接続は最大3件です。HTTP応答と検索掲載制限の巡回に加え、内部リンク・資産・ページ内容はPR、配信後検収、Macの定期監視で検査します。

30分間隔で1日48回の起動、1回最大20件の点検（管理者認証確認の追加リクエストを含めてもHTTP最大24件）と2件のD1記録です。Workers Freeの1日10万リクエスト、1回50サブリクエスト、Cron Trigger 5件（アカウント合算）とD1 Freeの1日10万行書き込みに収まる構成です。索引更新分を含めても監視単体の書き込みは少量で、他サービスの利用量と合わせてCloudflareの使用状況を確認します。CPU上限はCron起動1回10msなので、大規模なHTML解析・ブラウザー起動はPRと既存のローカル点検で行います。GitHub Actionsは公開リポジトリの標準ランナーが無料で、非公開リポジトリのGitHub Freeは月2,000分の対象枠があります。公開リポジトリのテスト・配信ログは公開されるため、運用の実データ・監視ログはCloudflareとMacの非公開DBへ蓄積します。
