# 監視項目の定義

senpai-lab で監視・分析する項目は、このフォルダで Git 管理します。リポジトリは公開されているため、観測した値は Git に入れません。値はローカルの `knowledge/local/analytics-history.sqlite3` に貯めます（`.gitignore` で除外、権限 600）。

| ファイル | 役割 |
|---|---|
| `catalog.json` | 監視項目の一覧。分類・名前・取得元・頻度・確定までの遅れ・保存先の表と条件・使い道 |
| `schema.sql` | DBの表定義。記録ファイルから正規化した値を入れる |

## 項目を増やすとき

1. `catalog.json` の `items` に1件追加します。`table` と `time` は `schema.sql` にある表と列を指定します。`filter` には、その表の中で項目を絞る列と値を書きます。
2. 新しい表が必要な場合は `schema.sql` に追加し、取り込み処理（`tools/growth/monitoring_db.py` の `units()`）に記録ファイルの読み方を足します。
3. `python3 -m unittest test_monitoring_db`（`tools/growth/` で実行）で、カタログと表定義の対応を確認します。

表名・列名はカタログからそのままSQLに使うため、英小文字と `_` だけにします。それ以外の文字を含む項目は、状況表示（`db`）の時点でエラーになります。

## 取り込みと確認

```sh
python3 plugins/senpai-lab-growth/scripts/run.py --repo-root "$PWD" db
```

`collect` と `weekly` は終了後に自動で取り込みます。相互レビュー（`cross_review.py`）も各段階の後に取り込みます。取り込み済みのファイルは内容のSHA-256で判定し、変わっていなければ読み飛ばします。

同じDBファイルには、`tools/growth/analytics_history.py` が日次の生データ（`daily_aggregates` など）も保存します。この定義の表とは名前が重ならないので、互いに影響しません。

本番では匿名の日次集計・期間分析・監視を分析履歴D1へ差分同期します。GitHub Actionsの配信結果とCloudflare Cronの30分間隔の監視はD1の `operation_runs` と `monitor_snapshots` に保存し、管理画面の稼働状況で確認します。項目・定義は `migrations/analytics/`、同期処理は `tools/growth/d1_history_sync.py` と `tools/deployment/cloudflare.py` で管理します。[CI/CDと履歴の運用](../../tools/deployment/README.md)
