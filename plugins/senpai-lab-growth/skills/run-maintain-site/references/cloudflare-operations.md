# Cloudflare の公式情報と施策の更新

Cloudflareの新機能、仕様・提供条件、料金改定を既存の日次・週次運用で継続して確認する。収集対象は `../../../references/cloudflare-sources.json`。変更された公式仕様を実際の構成と照合し、根拠付きで判断し、必要な改善を実施・検証する。

## 取得と保存

- `run.py cloudflare` は Cloudflare の公開公式RSSと公式Markdownへの無料GETを行い、既存の非公開分析D1から公式観測を読み込む。AI Searchや外部AIは呼ばない。`collect`（毎日10:30）と `weekly`（月曜8:00）から同じ処理を使用する。当日に全件正常取得済みなら再利用し、取得失敗は次回再試行する。手動更新には `cloudflare --force` が使える。
- `knowledge/local/cloudflare-updates/` の `latest.json` と `runs/` は取得日時、URL、取得成否、前回差分、未判断項目。`sources/` は成功した仕様・料金・RSS本文の識別値付きスナップショット。`changes/` は変更ごとの識別値、公式出典、前回/今回のスナップショット、差分と検収先。初回の仕様・料金資料もレビュー対象にする。既存RSS項目が配信期間から消えても新たな発表と扱わない。
- 2026-12-22にWorkers公式RSSの14項目で、取得日のUTC日付に連動するサンプル設定の変更を原文照合した。`reviewed_example_templates` に照合済みの本文識別値と公式URLを記録する。同じ本文で日付だけが変わった場合に限り要再評価候補から除き、取得日時・本文の原記録と除外件数を保存する。未照合の本文や設定・提供条件の変更は通常の候補として確認する。
- `status`・`insights`・`weekly` に取得状態と未評価件数を出す。失敗ソースの前回成功記録を保持し、取得済みの最新情報と、変更有無を確認できない状態を分ける。公式RSS一覧にも追加・変更がないかを確認し、現構成に関係する製品と料金のソースを追加する。
- 通常の週次レビューでは、既存構成に影響する未判断の差分を確認する。既存の週1回の `tools/growth/insights.py` のAI分析は、追加呼び出しを作らず、未確認の差分と前回確認が古い差分を優先し、最大6件を同じ入力で判断する。公式出典・取得日時・変更点を `insights/<検索確定日>.json` の `cloudflare`、公式差分IDごとの未検証の判断候補を `insights/<検索確定日>/ai.json` の `cloudflare_review` に保存する。確認できた設定と費用は運用正本で照合する。判断候補の `review-code` はコード・規約改善、`verify-conditions` は費用・権限・適用条件・本番検収の追加確認、`no-change` は対象外の見解を示す。これらは判断候補であり、完了状態への変更は既存検収の結果と根拠を記録したときだけ行う。`run-cross-review` は公開公式情報の根拠を隔離レビューに渡し、コード・規約の改善対象として扱う。既存の利用枠の制約と統合・テスト・適用の方針を使い、外部への設定変更を伴う事項は実際の権限・費用条件を調べる。

## Mac停止中の公式情報取得

- GitHub Actionsの `cloudflare-official.yml` は既存の定期CIと同じ22:17 JSTにmainで独立実行する。既存productionのCloudflare資格情報と分析D1を使い、`monitor_snapshots` の `cloudflare_official` だけに書き込む。公開artifact、commit、外部AI、顧客データ・判断台帳・認証情報の転送は行わない。
- 日別・ソース別の成功/失敗、公式URL、観測時刻、成功本文のSHA-256を観測行に保存する。本文はgzip+base64を用い、SHAごとの別行で共有する。成功の観測・本文は同時に保存し、日内の失敗は再試行して成功へ更新する。同日成功の版を失敗や別の内容で上書きしない。手動検証の `--verify-fetch` は同じ版の取得成功時刻だけを更新する。
- Macは既存同期資格情報で未処理観測を時系列に取得し、既存の原本・差分・状態を保存した後、取込記録とcursorを保存する。直近1分の重複読取と観測内容の識別値で同時刻の更新を確認し、失敗した取込は次回再試行する。直接取得済みの版より古い観測は原本を保存し、現行状態を巻き戻さない。過去に未確認だった版には履歴として判断候補を記録する。通常のローカル→D1同期はこのkindを更新しない。
- D1の公式制限はFree 1DBあたり500MB、行・文字列・BLOBあたり2,000,000B、SQL文100,000B、クエリ結果50MB。成功本文は元の取得上限12MiB・圧縮後750,000Bで検査し、SHAと展開サイズを照合する。上限を超えた資料や取得失敗は明示的に記録する。同一本文の識別値を再利用し、GitHubのログには専用記録件数・保存バイト数・取得失敗件数だけを出す。実測2026-12-19の初回は31件・失敗0・62行・562,001B。容量・課金条件は公式文書の日次収集と既存利用量を確認する。[D1の上限](https://developers.cloudflare.com/d1/platform/limits/)・[D1の料金](https://developers.cloudflare.com/d1/platform/pricing/)
- `status` と日次収集記録はD1読取状態・取込件数・保留件数を表示する。Macの日次処理がネットワーク障害に遭った場合は公式文書の直接取得を継続し、D1は次回取り込む。

## 再評価・改善・検収

1. 変更のURL、取得日時、前回との意味のある差分を読む。新機能の名称、公開・ベータ段階、提供プラン、追加料金・無料枠・従量上限、認証・権限・既定設定、予定日・廃止日を必要範囲で確認する。新しい記述は公式仕様書と公式料金表を突き合わせる。
2. 現在の構成と設定値を `tools/deployment/CloudflareのAI検索向け設定と検収.md`、公開HTTP、Cloudflare所有アカウントのゾーン・Pages・各機能の読み取り情報、既存監視結果に照合する。文書の古い実績を現在の観測と取り違えない。費用・設定権限・利用目的、管理やAPIの秘匿性、検索・学習・第三者統計共有は個別に判断する。
3. 公開コンテンツや検査処理・運用規約に改善が必要なら、既存のコードと検査を再利用して変更し、相互レビューと検収を通す。Cloudflare側の変更が必要な場合も、既に許可された範囲なら適用して直後の公開検査まで行う。利用者の判断が必要な追加料金、学習方針・外部への統計共有・未付与権限、DNS・認証の変更は理由と解消条件を記録する。
4. 対象の版・設定値・日時と、公開前の検査、本番HTTP・検索可読性・管理/APIの拒否・キャッシュ禁止・配信版の一致、次回監視・AIOの再観測を保存する。検査に失敗したら未完了のまま再評価する。期待効果と実測を分け、検索順位やAIの推薦を保証しない。

判断は `knowledge/local/cloudflare-updates/decisions/<changesと同じID>.json` に保存する。差分は過去の記録を維持する。`state` は `pending`（判断前）、`planned`（適用・検収待ち）、`defer`（条件待ち）、`disputed`（CodexとClaudeの判断が不一致、または有料・費用不明）、`not-applicable`（根拠付き対象外）、`verified`（適用・検収済み）。費用や権限が未確定ならその状態と確認手順を書く。

2026年12月24日以降の判断は、CodexとClaudeがそれぞれ独立に行い、両者の結論と根拠を `reviewers` に残す（本人指示。片方のAIだけで判断しない）。未判断の差分は `tools/growth/cloudflare_review.py` が毎回の検索の後に最大8件ずつ照合し、両者とも対象外なら `not-applicable`、両者とも採用で無料なら `planned`、それ以外は `disputed` にする。`planned` は無料の範囲で適用・検収してから `verified` にする。例は以下。

```json
{
  "state": "defer",
  "reviewed_at": "<JSTの確認日時>",
  "reason": "現状との差分・適用判断・保留理由・再確認条件",
  "cost_evidence": "公式価格のURL、取得日時、現在のプランと費用条件",
  "access_evidence": "現在の設定値・ゾーン状態・権限の証拠（秘密値を含めない）",
  "reviewers": {
    "codex": {"verdict": "adopt / not-applicable / verified", "evidence": "独立した判断の根拠"},
    "claude": {"verdict": "adopt / not-applicable / verified", "evidence": "独立した判断の根拠"}
  },
  "applied_version": "適用したコミット・設定の安全な識別値（未適用なら空文字）",
  "verification": [
    {"result": "pending", "evidence": "実行した/予定する既存検査のファイル・結果・公開URL・日時"}
  ]
}
```

`verified` は適用版・費用・権限根拠と成功した検査が揃った場合、`not-applicable` は確認日時、理由、費用・権限の根拠がある場合に完了扱いにする。どちらも2026年12月24日以降の判断では、結論に合う両AIの判断と根拠が必要になる。それ以外は次週も表示する。

## 検収対象の正本と検索登録

- `tools/deployment/CloudflareのAI検索向け設定と検収.md` を現在の運用規約と最新の設定実績の正本とする。Pagesとゾーンの接続・DNS・証明書、Search/Agent許可、Training方針、Bot Preference Sync、外部統計共有を別々に確認する。
- robots.txt・Content Signals・HTTPヘッダーの意図を揃え、公開経路を検索・AI回答に許可し、管理・受信APIの除外と実際のアクセス拒否を検収する。Crawler HintsとAgent Readinessは有効条件、診断結果、変更後再診断を確認する。
- Markdown for AgentsとSearch for Agentsのプラン・無料枠・従量課金を取得時点の公式資料で確認する。公開サイトだけに適用し、サイトマップを索引対象として非公開経路を除外する。Search for Agentsの有料利用につながる検索リクエストは、承認済みの利用枠と条件を確認してから既存検査の `--search` を使用する。
- `python3 tools/aio/cloudflare_aio_check.py --origin https://senpai-lab.com` と `tools/publishing/verify_deployed.py`、`tools/monitoring/public_checks.py` の既存検査を用いる。DNS切替中はPages公開先と独自ドメインを別々に確認し、正規URL・robots.txt・sitemap・Content Signals・管理/API経路の本番応答を記録する。Markdown機能を適用済みの場合は `--require-markdown` を使う。
- 独自ドメインの公開200、noindex解除、robots.txtとサイトマップ、canonicalの整合、Google Search Consoleの所有権・サイトマップ・URL検査を確認する。`tools/aio/senpai-lab-検索語.csv` と指名/非指名の既存CSVの固定質問を使い、検索語・表示ページ・公式URLの露出・未確認を日時とともに記録する。定点観測は `tools/aio/使い方.md` と `tools/growth/aio_observations.py` に従い、無料検索の確認とAIによる観測、検索登録状況を区別する。
