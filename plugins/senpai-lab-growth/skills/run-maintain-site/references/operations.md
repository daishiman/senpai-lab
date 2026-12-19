# run-maintain-site の操作一覧

`scripts/run.py` のサブコマンドごとに、外部への影響・実行する主体・書き込む場所をまとめる。スキル（モデル）が実行してよいのは「スキルが実行」の行だけで、外部へ書き込む処理は定期ジョブが受け持つ。

## サブコマンド

| サブコマンド | 外部への影響 | 実行する主体 | 書き込む場所 |
|---|---|---|---|
| `status` | なし（読み取りだけ） | スキルが実行 | なし |
| `insights` | なし（外部取得・AI実行なし） | スキルが実行 | `knowledge/local/analysis/<検索の確定日>.json`（期間比較）、`knowledge/local/insights/<検索の確定日>.json`・`.md`、`knowledge/local/analytics-history.sqlite3`（分析の行を上書き保存） |
| `cloudflare [--force]` | Cloudflare公開RSS・公式仕様・料金への無料GETと、既存非公開D1の公式観測の読取り | スキルと日次・週次の定期ジョブが同じ処理を使用 | `knowledge/local/cloudflare-updates/` |
| `db` | なし（外部取得・AI実行なし）。読めない記録があると終了コード1 | スキルが実行 | `knowledge/local/analytics-history.sqlite3` |
| `weekly --prepare-only --vault <Vault>` | 公開済みの YouTube・note・X と検索結果を読むだけ。AI・push はしない | スキルが実行 | `knowledge/local/readings/`・`aio/`・`improvements/`、`~/.senpai-lab/weekly-readings/`。あわせて `insights` と同じ `analysis/`・`insights/` を作り直し、`analytics-history.sqlite3` に取り込む |
| `collect` | GA4・Search Console の読み取りに加え、GitHub の変数設定（`connect.py --configure-ci`）・管理画面への同期・Gmail 通知を行うことがある | 毎日 10:30 の定期ジョブ | 上記に加えて外部サービス |
| `weekly --vault <Vault>`（準備だけでない） | AI による原稿生成・評価のあと、条件がそろえば `git commit` と `git push origin main`（`release()`） | 毎週月曜 8:00 の定期ジョブ | 上記に加えてリモートリポジトリと公開サイト |

`check_invariants.py` は `baseline --out <ファイル>` で保護対象のハッシュ値を記録し、`check --baseline <ファイル>` で作業後に照合する。書き込むのは `--out` のファイルだけ。

## 外部へ書き込む処理を定期ジョブに残す理由

- `collect` と準備だけでない `weekly` は、GitHub・管理画面・メール・公開サイトへ書き込む。取り消しにくく、利用者の確認なしに会話の中で走らせない。
- 定期ジョブは `tools/publishing/install-weekly.py` が LaunchAgent として登録する（毎日 10:30 の集計と、毎週月曜 8:00 の読みもの・改善）。実行条件（利用枠・追加料金の設定・公開データの変化・リモートと手元の一致・ビルドの指紋）はジョブ側で確かめる。
- 利用者が今すぐ実行したい場合は、利用者自身が `! python3 "$PLUGIN_ROOT/scripts/run.py" --repo-root "$REPO" collect` のように実行する。スキルはコマンドを示すだけにする。

## 非公開の設定（`~/.senpai-lab/`）

| ファイル | 中身 | 読む処理 |
|---|---|---|
| `analytics.json` | GA4 のプロパティ、Search Console のプロパティ、測定ID、出力先、Gmail 通知の有無 | `status`・`insights`・`collect` |
| `weekly-readings.json` | `ai_enabled`・`auto_reload_off_confirmed`（両方 true のときだけ AI を使う） | `status`・`weekly` |
| `admin-analytics.json` | 管理画面への同期先 | `collect` |

中身を会話・Git・公開ファイルに写さない。`status` が表示する「設定済み／未設定」だけを報告に使う。

## 記録の読み方

- `knowledge/local/insights/<日付>.json` の `recommendations[]` は、`id`・`title`・`why`・`how`・`metric`・`evidence`・`priority`・`priority_reason`・`automation`（`auto`・`semi`・`manual`。報告の `owner` はここから決まる）を持つ。`priority` は `tools/growth/insights.py` の `score()` で決まる（本人が実装する予定）。
- `knowledge/local/readings/<週>/status.json` は週次の読みものの状態、`sources.json` は照合済みの出典・未使用の候補・取得できなかったもの（X の主張は入れない）、`signals.json` は X の主張を記事の題材候補（根拠ではない）として分けて残したもの、`manual-draft.json`・`manual-review.json` は手作業の下書きと評価。
- `knowledge/local/cloudflare-updates/latest.json` はCloudflare公式文書の取得・差分・再評価待ちの記録。判断・設定適用・本番検収は `cloudflare-operations.md` と `tools/deployment/CloudflareのAI検索向け設定と検収.md` に沿って行う。
- `knowledge/local/aio/<週>/status.json` は AIO 定点観測の状態。外部 AI の回答は観測であって根拠ではない。
- `knowledge/monitoring/catalog.json`・`schema.sql` は監視項目と DB の定義（Git の正本）。値は `knowledge/local/analytics-history.sqlite3` に入る。
