# HPの管理者専用アクセス分析

公開後の管理者画面は [https://senpai-lab.com/admin/analytics/](https://senpai-lab.com/admin/analytics/) です。Google Analytics・Search Consoleの直近7日間と前の7日間の比較、7日・28日・90日・1年・全期間の履歴、クリック先、問い合わせ・顧客・相談案件、施策と監視履歴を用途別に確認できます。Google Analyticsの閲覧ページ、流入元、入口ページ、リンク・本文への反応と、Search Consoleのページ別表示・クリック、検索語を確認できます。ページ別の閲覧増減、流入元、検索語、本文の反応を照合できます。未取得の日を数値ゼロとして扱わず、集計日数を表示します。

管理者だけが閲覧できる共有の業務データです。集計の単位は日本時間または検索確定日の1日で、既存の日次収集と2つの7日間比較を利用します。自動処理が非公開KVに集計を同期し、画面はCloudflare Pages Functionから直接取得します。公開用HTML、Git、ブラウザーのストレージやキャッシュには分析結果・資格情報を含めません。HPで一般閲覧者が許可した計測は従来通りです。

## 検索とAI引用の改善を確認する

- 「検索」の「検索からの訪問」で、Search Consoleの検索語・ページ・表示・クリック・クリック率を確認する。同じ語句・ページが両方の7日間で取得されたときに前期比が出る。定点検索との照合は現在の計画と完全一致する語句に限る。サイト内の質問検索で入力した原文は記録しない。
- 「検索」の「評価結果と今後の方針」と「AI引用」の「出る・出ない理由と次の改善」で、媒体別の再確認日・対象ページ・結果・次の確認を開く。集計条件は `tools/growth/search_memory.py` に集約し、停止前の画面検索は保存記録だけを参照し、新しいページはSearch Consoleの登録状況とGA4の閲覧記録を分けて確認する。生成AI面と検索全体には重複がある。
- 「次の施策」から対応記録をたどり、「改善の記録」で公開確認・変更の重なり・測定結果を確認する。比較できない期間は保留し、次の日次集計で原本から再計算する。管理画面への同期は既存の集計処理を使う。

## ローカル起動

表示確認用の合成データ:

```sh
node tools/admin-analytics/browser-fixture.mjs --preview --port 4379
```

保存済みの実績・監視情報と手動受信登録:

```sh
python3 plugins/senpai-lab-growth/scripts/run.py --repo-root "$PWD" insights
node tools/admin-analytics/browser-fixture.mjs --local-data --port 4380
```

[合成データ画面](http://127.0.0.1:4379/admin/analytics/)・[保存済み情報画面](http://127.0.0.1:4380/admin/analytics/)。両サーバーは127.0.0.1に限定します。実運用の接続は [問い合わせ連携](contacts-README.md) と以下の公開設定を使用します。情報設計と根拠は [設計と検証](設計と検証.md) を参照してください。

## 管理者のメール認証

追加の認証サービス・支払情報登録を避けるため、Cloudflare Pages Functions・既存D1・既存のGmail送信専用OAuthを使用する。Better AuthのメールOTP方式。管理者は `manjumoto.daishi@senpai-lab.com` の1名に限る。公開HPは通常どおり配信する。

- `https://senpai-lab.pages.dev/admin/analytics/?view=aio` または `https://senpai-lab.com/admin/analytics/?view=aio` を開くと、未ログインの場合は同一ホストの `/admin/login/` へ移る。
- 管理者メールを入力し、メールで届いた8桁の確認コードを5分以内に入力する。送信成功後は30秒、送信失敗後は10秒の再送待ちを表示する。送信処理中の競合を防ぎ、2ホスト合計で日本時間の1日10回まで受付する。送信結果と失敗の段階はコードや資格情報を含めずD1に記録する。コード確認は最大5回。セッションは8時間、ログアウトで失効する。
- 本番環境に32文字以上の高エントロピーの `ADMIN_AUTH_SECRET`（Cloudflare Secret）と既存のGmail送信用3項目、または管理者認証専用の `ADMIN_GMAIL_CLIENT_ID`・`ADMIN_GMAIL_CLIENT_SECRET`・`ADMIN_GMAIL_REFRESH_TOKEN` をSecretとして登録する。`nodejs_compat` をFunctionsのビルドと本番に適用し、`migrations/contacts/0004_admin_auth.sql` と `0005_admin_login_delivery.sql` を通常のD1マイグレーションで適用する。値はGitやログに保存しない。
- 新規テーブルには認証レコードのみを保存し、既存の問い合わせ・分析データを変更しない。ログインページやメール認証のコードは検索・キャッシュの対象外。プレビューURLでは認証不可。別のメールは送信も認証も拒否する。
- `auth.schema.mjs` と `npx auth@1.7.31 generate` により認証スキーマを生成した。実装・運用検査は `tools/admin-analytics/email-auth.test.mjs`、`tools/deployment/access-smoke.mjs` を参照。

[Better AuthメールOTP](https://better-auth.com/docs/plugins/email-otp) ・ [Cloudflare Oneの無料プランでも支払情報登録が必要な旨](https://developers.cloudflare.com/cloudflare-one/setup/)

## Cloudflare Accessを選択する場合の初回設定

1. HPを配信する**senpai-labのCloudflareアカウント**のZero Trustで、自社ホストの管理者用Accessアプリを作成します。対象は `senpai-lab.com/admin/analytics` と `senpai-lab.com/admin/analytics/*` です。Allowポリシーの対象に、HP管理者本人のメールアドレスのみを指定します。ログイン方法は利用可能なGoogleなどのIDプロバイダーまたはワンタイムPINを選びます。公開HP全体へのAccess適用は不要です。
2. 同じアカウントで専用のWorkers KV名前空間（例 `senpai-lab-admin-analytics`）を作り、Pagesプロジェクトの「設定」→「バインディング」の**本番環境**に `ADMIN_ANALYTICS` という名前で紐付けます。プレビュー環境には本番KVを紐付けません。
3. 同じPagesプロジェクトの本番環境の「変数とシークレット」に以下を設定します。設定値はコードやGitHubの公開ファイルに記録せず、Cloudflareに保存します。

   | 設定名 | 内容 |
   |---|---|
   | `ADMIN_ACCESS_ISSUER` | Zero Trustのチームドメイン（例 `https://team-name.cloudflareaccess.com`。末尾スラッシュなし） |
   | `ADMIN_ACCESS_AUD` | 管理者用Accessアプリ固有のApplication Audience（AUD）タグ |
   | `ADMIN_ACCESS_PAGES_AUD` | `senpai-lab.pages.dev` の管理画面を利用する場合、そのAccessアプリのAUDタグ。未設定ならこのホストでの認証は拒否する |
   | `ADMIN_EMAILS` | AccessのAllowポリシーと同じ管理者メールのカンマ区切り（シークレット推奨） |

4. `senpai-lab.pages.dev` でも閲覧する場合は、同じZero Trustチームで管理画面に対するAccessのポリシーを設定し、管理者メールを照合します。Cloudflareが管理するPagesドメインの設定方法は[公式手順](https://developers.cloudflare.com/pages/platform/known-issues/#enable-access-on-your-pagesdev-domain)に従います。公開HPの閲覧を妨げないよう、対象パスを確認します。
5. [GitHub Actionsの配信設定](../publishing/README.md) が揃った後、既存の配信処理でPages Functionsも同時に更新されます。管理者用ページは静的サイトマップに含みません。未認証・誤ったトークン・必要な設定の不足・未登録ホストやプレビューURLではサーバー側で集計の読み出しを拒否します。いずれの本番ホストも管理者本人のログインを確認して利用を開始します。

[Accessアプリの作成](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/) · [Access JWTの公式検証手順](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/) · [Pages FunctionsのKVバインディング](https://developers.cloudflare.com/pages/functions/bindings/)

## 日次集計から画面への同期

[Google計測の初回接続](../../plugins/senpai-lab-growth/README.md#google計測の初回接続) と日次処理の準備を済ませてください。Cloudflareの対象アカウントで、KVと分析D1への書き込み権限を付与したトークンをMacの非公開フォルダに保管します。設定ファイルとトークンファイルは公開作業ツリー外に置き、パーミッションを600にします。[本番接続の一括設定](../deployment/README.md) でも生成できます。

`~/.senpai-lab/admin-analytics.json` の内容は次の形式です。

```json
{
  "origin": "https://senpai-lab.com",
  "account_id": "<CloudflareアカウントID>",
  "namespace_id": "<専用KV名前空間ID>",
  "history_database_id": "<分析履歴D1のUUID>",
  "token_file": "~/.senpai-lab/admin-analytics-token"
}
```

`admin-analytics-token` ファイルにはトークンを1行だけ保存します。ファイルを配置した後に以下を実行します。

```sh
chmod 600 ~/.senpai-lab/admin-analytics.json ~/.senpai-lab/admin-analytics-token
```

以後、毎日の既存の集計処理から画面へ自動同期します。`history_database_id` を設定すると、匿名の日次集計・期間分析・監視の履歴もD1に差分同期します。初回確認のために同じ処理を手動起動できます。

```sh
~/.senpai-lab/analytics-venv/bin/python3 plugins/senpai-lab-growth/scripts/run.py --repo-root "$PWD" collect
```

同期に失敗した場合は従来のローカル集計と前回同期済みの画面データを保持し、監視記録に失敗を残します。画面では同期日時と欠測・未接続・古い集計を確認できます。集計の閲覧認可はAccessアプリのJWTをサーバーで署名・対象・期限・管理者メールと照合します。管理者の交代時はAccessのAllowポリシーと `ADMIN_EMAILS` の両方を更新します。

## 公開前の検査

```sh
python3 tools/test-admin-coverage.py --output /tmp/senpai-admin-coverage
python3 -m unittest discover -s tools/growth -p 'test_admin_analytics.py'
python3 tools/admin-analytics/browser-check.py
```

合成データと署名付きテスト用JWTで認証成功・偽造/期限切れ/許可外アカウント/プレビューURL/未認証拒否を確認します。管理者画面と問い合わせ受信APIの本番JavaScriptを自動探索し、各ファイルの行・分岐カバレッジをそれぞれ80%以上とします。未計測ファイルも検査失敗になり、LCOVと判定結果JSONをCIに保存します。実ブラウザーで375px・768px・1280px・1600pxの13ページ、期間と指標の切替、アクセス拒否、キャッシュ禁止、XSS対策を確認します。公開用の配信処理にも自動検査を組み込みました。

画面はHPと共通の配色を `site/src/data/theme.json` から共有しています。白い背景、濃い文字色、緑のアクセントと淡い緑の補助色を使用し、主要数値・見出し・本文・補足の大きさを区別します。

## 画面の見やすさの決まり

全画面に同じ決まりを当てます。画面を作るときは、次の表で役割に合う部品を選びます。

| 決めること | 置き場所 | 内容 |
|---|---|---|
| 増減・率の良し悪し | `signals.mjs` | 赤▼は「はっきり悪化」、橙▼は「少し悪化」、緑▲は「良くなった」、灰＝は「ほぼ同じ」、青・は「比べる数字がない量」。境目の数字は `limits` だけで変える |
| 面・見出しの帯・項目名と値・結論・表の文字 | `reading-style.mjs` の `readingStyles` | 白い面を細い枠で区切り、淡い緑は見出しだけに使う。見出しの文字は本文と同じ濃い色、押して開く見出しだけ緑。項目名は左、値は右。結論の帯は1画面に1つ |
| 対応状態の札 | `charts.mjs` の `badge` | 完了・警告・失敗などの状態。増減には使わない |

- 表の増減は `changeCell(値, 差)`、率は `rateCell(件数, 母数, 平均)` を使います。下がった方が良い数字には `better: 'lower'` を渡します。符号だけを見て赤や緑にしません。件数が少ないときの揺れは灰にします。
- 色には必ず記号と言葉を添えます。増減の色がある画面には「色の見方」が自動で出ます。
- 囲みの線は、その中でいちばん悪い色に合わせます。中身が灰だけなら赤くしません。
- 文字は14px以上です。各部品のCSSで指定し、ブラウザー標準で小さくなる `small` と案件フォームのボタンは `reading-style.mjs` で補います。記号、件数の丸、グラフ内の目盛り・値は、図や枠の大きさに合わせるので例外です。YouTube収録画面を含む全画面の指定を `reading-style.test.mjs` で確認します。
- 携帯では、5列以上の表を縦に積み、4列までの表は余白を詰めて右端の増減まで見せます。
- 率のグラフには `weights`（日ごとの分母）を渡します。日ごとの率をそのまま平均すると、表示が少ない日に引きずられて増減が逆に見えることがあります。
- 色の札を表に入れるときは `SignalCell` を使います。それ以外の値は、HTMLの形をしていても文字として表示します。
- 見出しはスクロール中も画面の上に残ります。スクロールに合わせた線や、数字・図の動きは付けません。
- `:is()` にクラスと要素名を混ぜると、後に書いた指定が効かなくなることがあります。`.面>span` のように広く当てる指定は札の並びを崩すため、札を除いて書きます。

`signals.test.mjs` と `reading-style.test.mjs` が、色の境目、文字の下限、固定の見出し、「色の見方」の有無を確かめます。見た目を変えたときは、PCと携帯の幅で全画面を開いて目でも確かめます。
