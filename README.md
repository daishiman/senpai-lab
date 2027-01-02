# senpai-lab ホームページ

明石を拠点に、兵庫県内・大阪市周辺の事業者へAI業務自動化支援（独自システム・アプリや自動化の開発）、AI導入・業務改善支援（既存ツール・業務手順の改善）、AIの使い方相談・研修を案内するサイトです。

トップ、サービス一覧と詳細3件、事業紹介、活動・公開発信、読みもの、お知らせ、FAQ、相談、運営方針をローカルで確認できます。相談はLINE公式アカウントとGoogleフォームで受け付け、訪問・オンラインの希望は相談時に伺います。[要件と画面設計](docs/要件と画面設計.md)

mainへのマージを起点にGitHub Actionsがサイトを検査し、Cloudflare Pagesへ本番配信します。配信後は独自ドメイン上の全ページ・資産・管理者画面の認証を照合します。[配信と接続条件](tools/publishing/README.md) · [計測の接続状況](docs/運用と改善.md#接続と稼働の確認状況)

新しい公開ページや記事は通常のビルドから公開ページ一覧、サイトマップ、AI向け参照先、管理者画面のページ情報に取り込まれます。Google Analyticsは共通レイアウトから計測し、Search Consoleの日次確認とCloudflareの巡回監視は公開サイトマップのURLを利用します。ページ単位の管理画面やCloudflareへの登録操作は不要です。計測値は実際に取得できたデータに基づいて表示します。

本文・構造化データ・重要なリンクを実際に更新したときは、`site/src/data/search-intents.json` の `manualPageUpdates` に公開パス・変更日・理由を記録します。サイトマップには確認済みの変更日や記事の公開・更新日を反映します。公開前検査で記事の日付とサイトマップの整合を確認します。

[CI/CDと本番運用](tools/deployment/README.md) に、機能ブランチのテスト、mainへの統合後のD1マイグレーション・Cloudflare Pagesへの配信・反映確認、定期点検とログの保存をまとめています。

日次アクセス集計を新規環境に設定する場合は、Python 3.11以上の仮想環境へ `pip install -r tools/analytics/requirements.txt` で依存ライブラリを導入します。

[監視とAI改善の設定](tools/monitoring/README.md) では、公開サイト、定期更新、アクセス分析を30分ごとに確認し、新たな障害や週1回の見直しで必要なときにCodexを隔離環境で利用する構成を管理します。

[senpai-lab 継続改善プラグイン](plugins/senpai-lab-growth/README.md) はSearch Console・GA4の日次集計、毎日1回の確認と週1回までの改善の公開、読みものの一次情報評価をつなぎます。1日の流れと時刻は [日次検索と改善](knowledge/aio/日次検索と改善.md) に、定期収集と手動実行の手順は [AI引用の確認](knowledge/aio/日次検索と改善.md#ai引用の確認) にまとめています。過去の観測と変更は[改善ナレッジ](knowledge/README.md)に蓄積します。

[HP管理者専用のアクセス分析画面](tools/admin-analytics/README.md) はGoogle Analytics・Search Consoleの日次集計を表示します。Cloudflare Accessで管理者だけに制限します。ローカル確認方法と問い合わせ・顧客管理は[管理者画面README](tools/admin-analytics/README.md)を参照してください。

テストは `python3 -m pip install coverage==7.15.2` で計測用ライブラリを導入し、`python3 tools/test-coverage.py --output knowledge/local/verification/coverage` で実行できます。CIではPythonの運用コード全体と各ファイル、管理者画面のJavaScriptについて行・分岐をそれぞれ80%以上とする基準を検査します。ブラウザー点検用スクリプトは実ブラウザーで実行し、レイアウト・操作・計測・認証を検査します。

## どこを見ればよいか

`docs/` はこの作業ツリーで参照する非公開の設計・調査資料です。公開リポジトリには含めないため、以下の資料リンクはローカルで利用してください。配信・調査ツールの実行方法は `tools/` から確認できます。

| 場所 | 用途 |
|---|---|
| [サイトの要件と構成案](docs/要件と画面設計.md) | 対象顧客、サービス、ページ、配色、相談への導線を決める |
| [掲載情報と根拠](docs/掲載情報の確認.md) | 主力サービス、料金、公開発信、FAQ、相談の掲載内容と根拠を確認する |
| [情報の管理方法](docs/情報管理.md) | 出典、公開可否、原稿、費用を更新する手順 |
| [技術と公開の設計](docs/技術と公開設計.md) | Astro、共通コンポーネント、アニメーション、更新・公開の方式 |
| [計測と継続改善](docs/運用と改善.md) | GA4の日次分析、Search Console、週次レポート、FAQと相談導線の改善 |
| [30種の思考法による再検証（2026-12-19）](docs/research/runs/2026-12-19-elegant-review/検証報告.md) | tmuxの新規セッション、並列分析、改善と4条件の検証 |
| [監視・サイト・AI改善の独立レビュー](docs/research/runs/2026-12-19-monitor-elegant-review/検証報告.md) | 30種の思考法、停止点検、隔離検証、モーションと公開監視の共通化 |
| [画面の比較とAIO公開前点検](docs/research/runs/2026-12-17-ui-aio/検証報告.md) | 改善前後のスクリーンショット、GrokとCodexのレビュー、実際に計測できる条件 |
| [計測・速度・SEOとAIOの再点検](docs/research/runs/2026-12-17-site-quality/確認記録.md) | 全17ページのスマホ・PC画面、独立レビューの反映、共通部品と公開後の確認 |
| [構成の共通化とトップページの再点検](docs/research/runs/2026-12-17-refactor/確認記録.md) | 30の観点の確認結果、配信・計測の修正、背景とスクロール演出、端末別の画面 |
| [YouTube・noteの新着更新](tools/publishing/README.md) | 公式フィードからの更新、日次ビルド、取得障害時の動作 |
| [senpai-labの再確認](docs/research/runs/2026-12-17-senpai-lab/再確認.md) | 事業紹介の追加、参考サイトとの差、Xと動画の照合、画面の再点検 |
| [AI・SEOの調査](docs/research/reports/05_AIOとSEOの定点調査.md) | 参考サイトの調査、検索の検証結果、調査の根拠 |
| [技術選定の調査](docs/research/reports/06_技術選定の調査.md) | 最新版の互換性、GrokによるX検索と運用事例、CMS・復元・維持費の比較 |
| [検索語・質問の一覧と公開前の検査](tools/aio/使い方.md) | 検索語とAI質問の一覧の決まり、公開前のHTML検査 |

## 継続改善の画面品質

- 事業の目的、独自の実績、支援内容、料金・契約条件、根拠への参照を保ち、要点から詳細へ進める情報配置を使う。検索・AI回答に必要な本文HTML、メタ情報、構造化データ、内部リンクを照合する。
- 同種の情報の配置・用語・料金・集計定義は共通化する。ページ内の追従目次、FAQの分類・探索、無料相談ボタンの一度だけの光と軽減設定を維持する。
- 管理画面は同じ行の指標の数値を揃え、各表で列ごとの昇順・降順を選べるようにする。実測0と未取得を区別し、未取得値を末尾に置く。絞り込み、リンク、確認操作とデータの意味を維持する。
- これらは公開前検査、`tools/site-quality/アニメーション点検.py`、`tools/site-quality/ブラウザー点検.py`、`tools/site-quality/見やすさ点検.py`、`tools/admin-analytics/browser-check.py`、計測点検を含む配信CIで再検証する。
- ページごとに確かめる内容は`tools/site-quality/ページ別の確認項目.json`に残す。手順と項目の足し方は[画面の点検手順](tools/site-quality/README.md)を参照する。

## 仮サイトをローカルで確認

Node.js 24.15.0、npm 10.9.4で確認しました。リポジトリのルートから実行します。

```sh
cd site
volta run --node 24.15.0 --npm 10.9.4 npm ci
volta run --node 24.15.0 --npm 10.9.4 npm run check
volta run --node 24.15.0 --npm 10.9.4 npm run build
python3 ../tools/aio/公開前チェック.py --dist dist
volta run --node 24.15.0 --npm 10.9.4 npm run preview -- --host 127.0.0.1 --port 4378
```

起動後に [トップ](http://127.0.0.1:4378/)、[サービス一覧](http://127.0.0.1:4378/services/)、[活動・公開発信](http://127.0.0.1:4378/works/)、[読みもの](http://127.0.0.1:4378/articles/)、[よくある質問](http://127.0.0.1:4378/faq/)、[相談](http://127.0.0.1:4378/contact/) を確認できます。代表名・サービス・料金・相談窓口は [サイトの共通データ](site/src/data/site.json)、FAQ・記事・活動は [原稿データ](site/src/data/) を編集します。LINEでの一次受付とGoogleフォームの設定は [相談の受付と日程調整](docs/運用と改善.md#相談の受付と日程調整) にまとめています。

## 以前の資料の場所

| 旧フォルダ | 移動先 |
|---|---|
| `調査資料` | [docs/research/reports](docs/research/reports/) |
| `調査記録` | [docs/research/runs](docs/research/runs/) |
| `eval-log` | [docs/research/eval-log](docs/research/eval-log/) |
| `調査ツール` | [tools/aio](tools/aio/) |
