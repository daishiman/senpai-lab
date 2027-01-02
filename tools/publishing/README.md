# 発信欄を更新する

ホームページの「YouTubeとnoteの発信」には、媒体ごとに直近2本の見出し、公開日、公式リンクが表示されます。活動・発信内の専用ページでは最大10本ずつの新着とテーマ別のおすすめを表示します。YouTubeとnoteは公式サムネイルを日次更新時に取得し、`site/src/assets/youtube/` と `site/src/assets/note/` に保存します。画像を取得できなかった場合も投稿へのリンクを表示できます。表示データと取得元は `site/src/data/publishing.json` に保存します。投稿を取得したアカウントが現在のプロフィール設定と異なる場合は、その媒体の一覧へのリンクだけを表示します。閲覧時に外部の画像、動画、フィードを読み込みません。

閲覧者に共有するYouTube動画URLは `https://youtu.be/動画ID?openExternalBrowser=1` に統一し、途中再生は `&t=秒s` で維持します。チャンネルや再生リストは元の公式URLに同じパラメータを付けます。公開サイトのリンクは共通の `SiteLink` が自動変換するため、新しい発信やFAQでも適用されます。公開フィードや文字起こしとの原典照合用URLは保存時の値を保持します。

公開フィードには `site/src/data/site.json` のYouTubeチャンネルURLとnoteクリエイターページURLを使います。YouTubeの動画概要欄に同じnoteへのリンクがあります。［[YouTubeの動画一覧](https://www.youtube.com/@manjumoto_daishi/videos)、[相互の紐付けを確認した動画](https://www.youtube.com/watch?v=f3j9xW2U-vA)、[noteのRSSの案内](https://www.help-note.com/hc/ja/articles/4402395202841)］

## 手動更新と公開時の運用

リポジトリのルートで下記を実行すると、公開フィードの取得と静的ページの再生成を続けて行います。

```sh
npm --prefix site run build:publishing
```

表示データだけ更新する場合は `npm --prefix site run refresh:publishing` です。一時的な通信障害は、2秒・5秒・10秒と間隔を広げて最大3回再試行します。確認用設定でフィードを取得できないときは、失敗した媒体の投稿を保持し、失敗理由をログに出します。本番配信では一時障害の媒体だけ、公開中の `publishing-snapshot.json` を投稿の形式・現行の発信元と照合し、保存済み一覧と比べて新しい投稿を含む方を引き継いで続行します。出典不正・形式違い・照合不能の場合は更新を停止します。通常の `npm run build` は保存済みのデータを読み込みます。

## Obsidianの原稿と照合する

公式フィードの公開投稿と、VaultのYouTube原稿・長文投稿を照合します。題名とURLの一致、題名の一致、URLの参照、未特定を区別します。照合結果の保存先には、公開用ワークツリー外のVaultを指定します。候補をVaultで読み、元の発信と確認してから事業紹介・記事・FAQに反映します。

```sh
bash tools/publishing/update-local.sh '<Vaultのルート>' '<Vault内の照合結果ファイルの絶対パス>'
```

このMacでは `jp.senpai-lab.editorial` が日本時間21:45に実行します。媒体ごとに同じ取得結果を原稿照合と発信欄の表示更新に使います。いずれかのフィードで取得・発信元の検証が失敗した場合は、前回の照合結果と表示データを保持します。結果はVaultのAIコンサル事業計画フォルダに保存し、ローカルのプレビューを再生成します。実行の開始時刻・完了または失敗・各媒体の取得件数や失敗理由は `~/.senpai-lab/発信日次更新.log` に残ります。

## 日次の公開発信と改善の接続

毎日の確認で `daily_sources.py` が当日を含む最新公開発信を取得し、既存の原典照合を再利用します。`daily_editorial.py` は日次施策と全公開ページ・FAQ・事業正本に照らし、通常契約内のCodex提案とClaude Codeの独立検収に合格した1件を非公開で保存します。根拠不足・取得欠損・既存の説明で十分な場合は状態と理由を残します。非公開の `knowledge/local/search-cycle/YYYY-MM-DD/editorial/` に記録し、既存FAQの補足だけを自動で公開します。新しいFAQは本人の確認、記事と関連説明は手動の編集PRへ引き継ぎます（[最新の公開発信と日次改善の連携](../../knowledge/aio/日次検索と改善.md)）。完了の確かめ方も同じ文書にまとめています。料金・サービス条件・個人的な金額目標と未確認の実績値は掲載対象外です。

## 読みものと継続改善

「読みもの」への採用は、[編集基準](../../knowledge/aio/記事とAIOの根拠.md#発信を読みものに編集する)と[プラグインの検収項目](../../plugins/senpai-lab-growth/references/editorial-feedback.json)を生成・評価の両方に渡します。原稿の `reason` に比較先と判断理由を記録し、公開用には本文・図表と出典を渡します。節内は空行で段落を分けます。文章だけの節は `visual: null`、比較には `table`、順番のある作業には `flow` を使えます。図表の行・手順も原典と照合し、公開後は表示されている内容と順番を検収済み原稿と比べます。本人が確認した従来の文章だけの原稿もそのまま検収できます。

`jp.senpai-lab.weekly-readings` は毎朝、その日が編集予定日かを判定します。記事の新規公開・既存記事への追記は1期間最大1件です。切替時の対象期間を含め、前回の編集予定日以降の公開済みYouTube・noteを照合し、YouTubeは題名とURLが一致した時刻付き文字起こし、noteは公開本文を根拠に使います。掲載は最大1件で、既存記事への追記も選択できます。サービスとの関連、記事間の重複、読みやすさは、原稿生成とは別に、CodexとClaude Codeが同じ資料で1回ずつ評価します。さらにClaude Code・Codex・Grokの独立したtmuxセッションで各節の主張と原典を照合します。節ごとの出典IDを保存し、読者が対応する箇所から原典へ進めるようにします。独立評価の不合格と、原典の裏付けを確認できない箇所がある原稿は掲載しません。独立評価の合格・不合格と、原稿を作らない見送りは、CodexとClaude Codeが同じ結論のときだけ確定します。意見が分かれた回、利用枠が足りない回、Codexの時間切れや応答の崩れで判断を得られなかった回、出典照合が終わらない回、公開の直前に公開ページを読み直せないか、評価中に公開ページが変わった回は判断待ちとし、次の編集期間に入っても先に、翌朝もう一度判断します。掲載範囲だけを許可した期間、一次情報か公開ページを取得できなかった期間、待ちの間に始められなかった期間も、古い順に同じように続け、結論が出るまで未完了の一覧に残します。3回試してもそろわない期間は本人の確認へ、3回続けて取得できない期間は手動の対応へ回し、後の期間を止めません。本人確認の前に取得できなかった期間は、その期間の投稿まで後の期間が残さず読んだと記録で確かめられたときだけ、引き継ぎ済みとして閉じます。待たずに進めるときは、取得できない理由を直してから `python3 tools/growth/owner_interview.py read-again <編集期間の終了日>` を実行すると、次の朝8時からもう一度取得します。その期間を終えるときは、取得できた後に出る本人確認を取り下げます。掲載範囲を許可した期間は、許可した出典を取得できたうえで内容が変わっているか、一覧から消えたと確かめられたときだけ、質問を作り直します。取得できなかっただけの朝は、同じ許可のまま、上の取得できなかった期間と同じように続けます。見送った期間も、本人がその後に原稿まで許可すれば続けます。本人が許可し直した期間は、同じ週の中でも翌朝に始めからやり直します。評価記録は非公開の週次実行記録とObsidianで確認できます。

日次の集計と読みものの更新は [継続改善プラグイン](../../plugins/senpai-lab-growth/README.md) の同じ実行入口を利用します。時刻・編集予定日と、ほかの処理と重なったときの待ち方、日次の集計を動かす専用コピーは [日次検索と改善](../../knowledge/aio/日次検索と改善.md) にまとめています。初回登録・再登録のコマンドは下記です。

```sh
python3 tools/publishing/install-weekly.py --vault '<Vaultのルート>'
```

週次記事を本番へ反映する運用では、編集中の作業ツリーと独立した、公式リポジトリのmainのコピーを指定します。追加利用の自動購入が無効であることを確認したうえで、`--enable-ai --weekly-repo '<専用コピー>'` を指定します。専用コピーで最新mainを取得し、編集予定日に原典と三者の検証、CIが合格した記事のPRだけを統合します。コミットや送信の前に止まった記事は、検収した内容と一致するときだけ、翌朝の実行が続きから送信します。遅延した記事PRを統合した日は、別の新規記事の生成・統合は行いません。公開の終わり方は [日次検索と改善](../../knowledge/aio/日次検索と改善.md) と同じです。料金・事業の条件や無関係なファイルが含まれる変更は保留します。AIによる追加購入やAPIキーの使用は行いません。

## 掲載文と発信元の全件照合

サービス、活動、代表紹介、読みもの、FAQなどの公開文や出典を変更した際は、ビルドしたHTMLから全YouTube・noteリンクを抽出して確認します。同じ主張・URLの再掲は掲載位置を保ってまとめます。FAQの追加・見直しは実際の疑問と既存本文の情報不足を確かめ、FAQが適切な場合に行います。各質問の回答を読んで、本人のYouTube・noteの公開原典や公式資料から理解を直接深めるものを探します。適切な資料が見つからない質問は参照欄を空にして構いません。新しい週次記事にはFAQを自動生成せず、必要に応じ個別に登録します。新着一覧と媒体の入口は題名・公開情報・リンク先を照合し、解説やFAQの出典は文意・条件・対象者・時刻まで確認します。

```sh
npm --prefix site run build
python3 tools/publishing/evidence_inventory.py --dist site/dist --vault '<Vaultのルート>' --output knowledge/local/evidence-audit/corpus.json
python3 tools/publishing/evidence_review.py start --corpus knowledge/local/evidence-audit/corpus.json --run knowledge/local/evidence-audit/review-<実行ID>
python3 tools/publishing/evidence_review.py status --run knowledge/local/evidence-audit/review-<実行ID>
```

三者は同じ公開原典・掲載文を別々に照合し、主張ごとの判定、理由、原文抜粋、修正候補を記録します。確認対象の原典と掲載文をハッシュで固定します。`comparison.json` の `review` と `unverified` は根拠を読み、適切な内容・リンク先へ修正して再照合します。AIの見解に差がある箇所は原文と照らして採否を判断し、原文・掲載位置・判定を記録します。新着の自動表示には公式フィードを使い、記事・FAQなどの解説の変更にはこの照合を行います。原文、実行ログ、私用Vaultの情報は公開リポジトリへ反映しません。

## GitHub ActionsからCloudflare Pagesへ配信する

明石AIラボの次回勉強会は、同じ本番ビルド時に `akashi_events.py` で公式Peatixグループの公開イベント一覧を確認します。公開している `akashi-events.json` の確認日時を基準に7日経過すると再取得し、取得失敗時は確認日時を進めず次の日次配信で再試行します。説明文に【開催日時】があれば、日時欄より優先してその時刻を使います（日時欄の午前・午後の入れ間違いに備えるため）。日付まで違う回は掲載せず、実行記録に残します。開催開始時刻を過ぎた告知はページの生成時に表示対象から外します。開催予定がない場合はPeatixグループへの案内を表示します。

明示的に更新して確認する場合は、`python3 tools/publishing/akashi_events.py --force` を使用します。公開する項目は開催名・日時・会場・参加費・説明の抜粋・申込リンクに限定します。

[ワークフロー](../../.github/workflows/publishing-refresh.yml) は公開リポジトリの標準ランナーで変更をテストし、`main` の配信が有効な場合には公開フィードの取得と本番HTMLの検査を実行します。配信ファイルには生成時のソース識別情報と生成日時を含め、静的検査および実ブラウザーの操作検査に合格したファイルをCloudflare Pagesへ直接配信します。公開URLで今回の配信版を確認した後、全ページ・robots.txt・サイトマップ・資産・配信版記録のHTTP 200応答、ファイル形式、検査済み出力との内容一致を検査します。HTMLの検索掲載・スニペットを抑止する `X-Robots-Tag` が返る場合にも失敗します。日次も日本時間22:17を目安に同じ経路を通ります。［[GitHub Actionsの実行条件](https://docs.github.com/ja/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)・[Cloudflare PagesのDirect Upload](https://developers.cloudflare.com/pages/how-to/use-direct-upload-with-continuous-integration/)］

1. senpai-lab用のCloudflareアカウントで、Direct Upload方式のPagesプロジェクト名と本番ブランチ `main` を確認します。
2. GitHubのリポジトリ変数に `SENPAI_SITE_ORIGIN` を登録します。例は `https://senpai-lab.com` です。GA4の測定IDを使う場合は `GA4_MEASUREMENT_ID` も登録します。
3. [本番接続ツール](../deployment/README.md) で、GitHubの `production` 環境にPages名を変数として登録し、アカウントID、D1・KVの識別子、対象アカウントのPages・D1・KV・Workers Scriptsを編集できるAPIトークンをシークレットとして登録します。
4. Pagesにドメインを追加します。ルートドメインを使う場合は、Cloudflareにゾーンを作成し、既存のDNSレコードを確認したうえでドメインの管理画面でネームサーバーを変更します。［[Cloudflare Pagesのカスタムドメイン](https://developers.cloudflare.com/pages/configuration/custom-domains/)］
5. 検査が通ることを確認し、リポジトリ変数 `SENPAI_DEPLOY_ENABLED=true` を設定します。

GitHubへはサイトと検査に必要な公開用ファイルを反映します。Obsidianのノートや文字起こし、`docs/` の運用・調査資料は手元で管理します。配信の一時停止には `SENPAI_DEPLOY_ENABLED` を解除します。以前の配信へ戻す操作はPagesの配信履歴から行います。［[Pagesのロールバック](https://developers.cloudflare.com/pages/configuration/rollbacks/)］
