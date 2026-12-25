# senpai-lab のGoogle計測初期設定

対象は `https://senpai-lab.com` です。Google AnalyticsとSearch Consoleのプロパティを登録し、継続改善プラグインの読み取り用認証を接続します。計測用のイベント実装は既にサイトにあります。

## 現在の設定状況（2026-12-19）

| 項目 | 状況・設定値 |
|---|---|
| GA4プロパティ | 作成済み。`senpai-lab`（プロパティID `570979535`） |
| ウェブストリーム | 作成済み。`senpai-lab Web`、`https://senpai-lab.com`、測定ID `G-NEGVWC4D0X`、拡張計測機能オフ |
| Search Console | `senpai-lab.com` のDNS所有権証明完了（ドメインプロパティ） |
| Google Cloud認証 | 専用プロジェクト `senpai-lab-analytics` の3つの計測APIを有効化。組織内の専用OAuthクライアントで読取認証済み |
| GitHubの変数 | `SENPAI_SITE_ORIGIN` と `GA4_MEASUREMENT_ID` を登録し、実際のストリームとの一致を確認済み |
| 日次集計 | Macで実行成功。GA4・Search Consoleの結果を保存し、履歴DBにも取り込み済み。毎日実行 |
| Googleフォーム・回答シート | [Googleフォーム](https://docs.google.com/forms/d/1aZ7-6BDARS9QaUOMTT6S6hra8FjB6Ts8znByJvmJ78A/edit) と [回答シート](https://docs.google.com/spreadsheets/d/1P6U2UCHw0HsxBwQ7uzZyaRWSK4X8MMHvdD-NpGVwb8o/edit) を接続。業務アカウントに編集者権限を付与し、テスト回答がシートに自動追加されることを確認済み |
| Gmail通知 | `manjumoto.daishi@senpai-lab.com` のフォーム新着回答通知と毎日の集計後の通知を有効化し、両方の実メールを受信トレイで確認済み。回答シートの編集通知も「変更が入ったとき」「メール - その都度」で登録済み |
| 問い合わせのGmail受信・返信 | 業務アカウントの送信用、受信用OAuthを別々に認証済み。専用ラベル `senpai-lab/お問い合わせ` を作成し、返信スレッド・フォーム連絡者・このラベルに限定する。管理画面の本番接続後に同期を開始 |
| クリック先のカスタムディメンション | `クリック先`（イベントスコープ、`link_destination`）をGA4に登録済み |
| 管理画面 | HPのCloudflare本番公開、管理者認証、非公開KV・D1の接続が必要。フォーム・Gmail返信連携は [問い合わせ管理の手順](../admin-analytics/contacts-README.md) を参照 |

作業順は GA4 → Search Console → Google Cloud → 各サービスのアクセス権 → GitHub・Macの接続 → 本番公開後の実測です。GA4の作成画面、Search ConsoleのDNS確認画面、Squarespaceのログイン画面は実際に確認済みです。その他の管理画面は公式手順を参照しています。

## 1. Google Analytics

### 1-1. プロパティ作成（完了済み）

1. [Google Analytics](https://analytics.google.com/) を開き、右上のGoogleアカウントがHP管理者であることを確認します。
2. 左側の歯車アイコン **「管理」** をクリックします。
3. 管理ナビゲーション上部の **「作成」 → 「プロパティ」** をクリックします。既存のアナリティクスアカウント `manju` の配下に新規プロパティを作成しました。
4. 「プロパティを作成する」画面の各欄を次のとおり入力し、**「次へ」** をクリックします。

   | 項目 | 入力・選択値 |
   |---|---|
   | プロパティ名（必須） | `senpai-lab` |
   | レポートのタイムゾーン・国 | 日本（検索欄で「日本」を絞り込み） |
   | レポートのタイムゾーン | `(GMT+09:00) 日本時間` |
   | 通貨 | `日本円 (¥)` |

5. 「お店やサービスの詳細」では、業種を **「ビジネス、産業」**、ビジネスの規模を **「小規模 - 従業員数 1～10 名」** として **「次へ」** をクリックします。AI導入支援を行う小規模事業として設定しました。
6. 「ビジネス目標」では **「見込み顧客の発掘」** と **「ウェブ / アプリのトラフィックの分析」** にチェックし、**「プロパティを作成する」** をクリックします。`senpai-lab` の作成完了が表示されました。

### 1-2. ウェブデータストリーム作成（完了済み）

1. 「データ収集を開始する」のプラットフォームで **「ウェブ」** をクリックします。
2. 「データ ストリームの設定」の各欄を以下のとおり指定します。

   | 項目 | 設定値 |
   |---|---|
   | URL プロトコル | `https://` |
   | ウェブサイトのURL | `senpai-lab.com` |
   | ストリーム名 | `senpai-lab Web` |
   | 拡張計測機能 | オフ（切替後の確認で **「オフにする」** をクリック） |

3. **「作成して続行」** をクリックします。ストリーム一覧に `senpai-lab Web` が表示されます。
4. Googleタグ設定のウィンドウが出たら閉じます。HPのコードに計測設定に従って発火するタグが実装済み（共通のURL設定をタグ読み込み前に適用し、ページビューはGoogleタグの自動計測を使用）のため、測定IDを既存のCI/CDに設定して接続します。実際のタグ設定ウィンドウでは権限エラーが表示されましたが、ストリーム作成と測定IDの発行は成功しています。
5. **「次へ」 → 「ホームに移動」** をクリックします。
6. [senpai-labの管理画面](https://analytics.google.com/analytics/web/#/a317772291p570979535/admin) で **「データの収集と修正」 → 「データ ストリーム」 → `senpai-lab Web`** を開くと、測定IDとURLを確認できます。

現在のプロパティIDは `570979535`、測定IDは `G-NEGVWC4D0X` です。拡張計測機能をオフにしたのは、HP側の計測と重複しないようにするためです。同一サイトのストリームを重複作成すると自動照合が停止するため、一つのウェブストリームを利用します。

[Google公式のGA4設定手順](https://support.google.com/analytics/answer/14183469?hl=ja) · [拡張計測機能](https://support.google.com/analytics/answer/9216061?hl=ja)

## 2. Google Search Console

### 2-1. ドメイン登録（入力済み）

1. [Google Search Console](https://search.google.com/search-console) を同じ管理者アカウントで開きます。
2. 初回画面の **「ウェブサイトを追加」** をクリックします。
3. 「プロパティ タイプの選択」では左側の **「ドメイン」** 欄に `senpai-lab.com` を入力し、その下の **「続行」** をクリックします。
4. 「DNS レコードでのドメイン所有権の確認」の種類を **「TXT（推奨）」** にして、`google-site-verification=` から始まる文字列の横の **「コピー」** をクリックします。

### 2-2. SquarespaceでDNSのTXTを追加

現在のDNSネームサーバーは `ns-cloud-e*.googledomains.com` です。実際にSquarespaceのドメイン管理画面でパスキーによるログインとDNS編集時の再認証を行い、確認用TXTを追加しました。Google側で「所有権を証明しました」と表示され、確認方法も「ドメイン名プロバイダ」と確認済みです。

1. [Squarespaceのドメイン一覧](https://account.squarespace.com/domains) を開きます。ログイン画面の **「Continue with Google」** からドメイン管理者のGoogleアカウントでログインします。パスキーなどの本人確認が求められた場合は本人が認証します。
2. 一覧で **`senpai-lab.com`** をクリックし、**「DNS」 → 「DNS設定」** に進みます。[実際のDNS設定画面](https://account.squarespace.com/domains/managed/senpai-lab.com/dns/dns-settings)
3. **「カスタム レコード」 → 「レコードを追加」** をクリックします。再認証が求められる場合は完了します。
4. 下表の値でTXTレコードを追加し、**「レコードを保存」** をクリックします。

   | 入力欄 | 値 |
   |---|---|
   | タイプ | `TXT` |
   | 名前 | `@` |
   | テキスト | Search Console画面でコピーした `google-site-verification=...` の全文 |
   | TTL | 既定値（実際は4時間） |

5. Search ConsoleのDNS確認画面に戻り **「確認」** をクリックします。「所有権を確認しました」が表示されたら完了です。DNS反映に時間がかかる場合は時間をおいて確認します。

ドメインの配信先やメール関連のDNSレコードはHP公開の別工程です。CloudflareにDNSを移行する際には、この所有権確認用TXTも引き継ぎます。

### 2-3. サイトマップの送信（HP公開後）

1. Search Consoleで `senpai-lab.com` を選択します。
2. 左メニューの **「サイトマップ」** をクリックし、「新しいサイトマップの追加」に `https://senpai-lab.com/sitemap.xml` を入力します。入力欄に先頭のURLが固定で表示されている場合は `sitemap.xml` だけを入力します。
3. **「送信」** を押し、ステータスと検出されたページ数を確認します。

[Google公式の所有権確認手順](https://support.google.com/webmasters/answer/9008080?hl=ja) · [Squarespace公式のTXT追加手順](https://support.squarespace.com/hc/en-us/articles/31120980444429-Adding-TXT-records)

## 3. 定期集計用の認証

### 3-1. 専用Google Cloudプロジェクト（完了済み）

1. [Google Cloud Console](https://console.cloud.google.com/) をHP管理者のGoogleアカウントで開きます。組織による本人確認が求められた場合はパスキーで認証します。
2. 画面上部のプロジェクト選択メニューから **「新しいプロジェクト」** をクリックします。すでに計測専用のプロジェクトがある場合はそちらを選択します。
3. プロジェクト名を `senpai-lab Analytics` とし、場所・組織はsenpai-labの管理組織を選択して **「作成」** をクリックします。生成されたプロジェクトIDを確認します。
4. 作成したプロジェクトを選択します。別の用途のプロジェクトへの設定変更を避けるため、以降も画面上部の選択が計測用プロジェクトであることを確認します。

### 3-2. 3つのAPIを有効化（完了済み）

1. 計測プロジェクトを選択して [APIライブラリ](https://console.cloud.google.com/apis/library) を開きます。
2. 次のAPIを1つずつ検索して詳細ページを開き、**「有効にする」** をクリックします。すでに有効な場合は「管理」と表示されます。

   | API名・直接リンク | 用途 |
   |---|---|
   | [Google Analytics Admin API](https://console.cloud.google.com/apis/library/analyticsadmin.googleapis.com) | GA4プロパティ・データストリームの照合 |
   | [Google Analytics Data API](https://console.cloud.google.com/apis/library/analyticsdata.googleapis.com) | アクセス実績の取得 |
   | [Google Search Console API](https://console.cloud.google.com/apis/library/searchconsole.googleapis.com) | Google検索の実績取得 |

3. [有効なAPIとサービス](https://console.cloud.google.com/apis/dashboard) で3つのAPIが登録されていることを確認します。

### 3-3. サービスアカウント作成（完了済み）

1. [IAMと管理 → サービスアカウント](https://console.cloud.google.com/iam-admin/serviceaccounts) で対象プロジェクトを確認します。
2. **「サービス アカウントを作成」** をクリックします。下表の設定で作成します。

   | 入力欄 | 値 |
   |---|---|
   | サービスアカウント名 | `senpai-lab Analytics Reader` |
   | サービスアカウントID | `senpai-lab-analytics-reader` |
   | 説明 | `senpai-lab.com のGA4・Search Consoleの日次集計用` |

3. **「作成して続行」** をクリックします。プロジェクトの追加ロールや別のユーザーへのアクセス権の付与は任意項目なので空欄のまま **「完了」** します。
4. 作成済みアカウントのメールアドレス（`senpai-lab-analytics-reader@<プロジェクトID>.iam.gserviceaccount.com`）を控えます。

### 3-4. GA4の閲覧権限を付与（Google側の登録エラーを確認）

1. [senpai-labのGA4管理画面](https://analytics.google.com/analytics/web/#/a317772291p570979535/admin) を開きます。
2. **「プロパティ設定」 → 「プロパティ」 → 「プロパティのアクセス管理」** をクリックします。
3. 右上の **「＋」 → 「ユーザーを追加」** をクリックします。
4. サービスアカウントのメールアドレスを入力して、役割は **「閲覧者」** を選択します。通知のチェックが初期選択されていれば、機械用アカウントなので外します。
5. **「追加」** をクリックし、対象プロパティのユーザー一覧に閲覧者として追加されたことを確認します。

### 3-5. Search Consoleの閲覧権限を付与（Google側の登録エラーを確認）

1. [Search Console](https://search.google.com/search-console) のドメイン `senpai-lab.com` を選択します。
2. 左メニューの **「設定」 → 「ユーザーと権限」** をクリックします。
3. **「ユーザーを追加」** をクリックし、サービスアカウントのメールアドレスと **「制限付きユーザー」** を指定して **「追加」** します。
4. ユーザー一覧で対象アカウントを確認します（検索パフォーマンスの閲覧は制限付きユーザーに許可されています）。HP管理者と読取用アカウントだけに閲覧を許可します。

### 3-6. JSON資格情報をMacに保存（完了済み）

1. [サービスアカウント一覧](https://console.cloud.google.com/iam-admin/serviceaccounts) に戻り、作成したサービスアカウントのメールアドレスをクリックします。
2. **「キー」 → 「鍵を追加」 → 「新しい鍵を作成」** を選び、種類は **「JSON」** を選択して **「作成」** をクリックします。Google Cloudの組織ポリシーによって鍵の作成が禁止されている場合は、許可された別の認証方法を使います。
3. ダウンロードした認証ファイルをFinderで `~/.senpai-lab/` に移し、`google-analytics.json` という名前にします。すでに同名の資格情報がある場合は用途を確認したうえで更新します。
4. ターミナルで以下を実行し、ファイルの閲覧権限を本人のみにします。

```sh
chmod 600 "$HOME/.senpai-lab/google-analytics.json"
```

資格情報の内容をチャット・GitHubなどで共有する必要はありません。Macの定期集計はこの非公開ファイルを読み取ります。

[Analytics APIの認証手順](https://developers.google.com/analytics/devguides/reporting/data/v1/quickstart?hl=ja) · [Search Consoleの権限](https://support.google.com/webmasters/answer/7687615?hl=ja) · [サービスアカウントの資格情報](https://cloud.google.com/iam/docs/keys-create-delete)

### 3-7. 組織内部の専用OAuth読取認証（完了済み・現在使用中）

サービスアカウント `senpai-lab-analytics-reader@senpai-lab-analytics.iam.gserviceaccount.com` は作成済みですが、GA4とSearch Consoleの両方が新規アカウントのメールアドレスを認識しないエラーを返しました。組織内部の専用OAuthアプリで業務アカウントを読み取りに限定して認証した結果、両サービスの照合と日次集計に成功しました。

1. [Google Auth Platform](https://console.cloud.google.com/auth/overview?project=senpai-lab-analytics) で **「開始」** をクリックします。アプリ名は `senpai-lab Analytics`、サポートメールと連絡先は `manjumoto.daishi@senpai-lab.com`、対象は **「内部」** として登録済みです。
2. **「クライアント」 → 「OAuth クライアントを作成」** を開き、アプリケーションの種類を **「デスクトップ アプリ」**、名前を `senpai-lab Analytics Mac` とします。JSONをダウンロードし、`~/.senpai-lab/google-analytics-oauth-client.json` に所有者だけが読み取れる権限で保管しています。
3. Googleのログイン画面で `manjumoto.daishi@senpai-lab.com` を選び、GoogleアナリティクスとSearch Consoleの読み取り権限を許可します。再認証する場合は次の手順を使います。Mac全体の既定認証を変更せず、計測専用の更新資格情報を作成します。

```sh
~/.senpai-lab/analytics-venv/bin/python3 -m pip install google-auth-oauthlib
~/.senpai-lab/analytics-venv/bin/python3 - <<'PY'
from pathlib import Path
import json
from google_auth_oauthlib.flow import InstalledAppFlow

private = Path.home() / '.senpai-lab'
scopes = ['https://www.googleapis.com/auth/analytics.readonly',
          'https://www.googleapis.com/auth/webmasters.readonly']
flow = InstalledAppFlow.from_client_secrets_file(
    str(private / 'google-analytics-oauth-client.json'), scopes=scopes)
credentials = flow.run_local_server(port=0, access_type='offline', prompt='consent',
                                    login_hint='manjumoto.daishi@senpai-lab.com')
if not credentials.refresh_token or set(scopes) - set(credentials.granted_scopes or credentials.scopes):
    raise SystemExit('必要な権限を確認してください')
data = json.loads(credentials.to_json())
data['type'] = 'authorized_user'
path = private / 'google-analytics-user.json'
path.write_text(json.dumps(data))
path.chmod(0o600)
PY
```

[Google公式の既定認証設定](https://docs.cloud.google.com/sdk/gcloud/reference/auth/application-default/login) · [OAuthの更新トークン期限](https://developers.google.com/identity/protocols/oauth2)

## 4. 照合と実測

### 4-1. GitHubに計測用の変数を登録する（完了済み）

1. [senpai-labリポジトリのActions変数設定](https://github.com/daishiman/senpai-lab/settings/variables/actions) を開きます。画面上の経路はリポジトリの **「Settings」 → 「Secrets and variables」 → 「Actions」 → 「Variables」** です。
2. Repository variables欄の **「New repository variable」** をクリックします。
3. Name と Value に下表の組をそれぞれ設定し、**「Add variable」** をクリックします。既存の変数がある場合は値を照合します。

   | Name | Value |
   |---|---|
   | `SENPAI_SITE_ORIGIN` | `https://senpai-lab.com` |
   | `GA4_MEASUREMENT_ID` | `G-NEGVWC4D0X` |

### 4-2. Macからの照合を行う（完了済み）

このMacのリポジトリルートから、既存の集計フォルダーと専用資格情報を渡して `connect.py` を実行します。資格情報のファイル名は実際に保存したものを指定します。

```sh
cd '/Users/dm/orca/workspaces/HP/環境構築'
~/.senpai-lab/analytics-venv/bin/python3 tools/analytics/connect.py \
  --origin https://senpai-lab.com \
  --output-dir "$(python3 -c 'import json; from pathlib import Path; print(json.loads((Path.home()/".senpai-lab/analytics.json").read_text())["output_dir"])')" \
  --credentials "$HOME/.senpai-lab/google-analytics-user.json" \
  --configure-ci
```

接続設定は非公開の `~/.senpai-lab/analytics.json` に保存します。ドメインが一致したGA4とSearch Consoleのみを接続し、CIの対象オリジンが一致する場合は測定IDを登録します。日次ジョブは新規接続と欠測の補完を自動で行います。

照合の完了時には `GA4の自社ドメインのストリームを確認しました。`、`Search Consoleの自社ドメインのプロパティを確認しました。`、`公開CIの測定ID一致` と表示されます。Search Consoleドメインプロパティの識別子は `sc-domain:senpai-lab.com` です。

GitHubの `SENPAI_SITE_ORIGIN` は、[リポジトリ変数](https://github.com/daishiman/senpai-lab/settings/variables/actions) に `https://senpai-lab.com` を登録しておきます。これにより照合済みのGA4測定IDを `GA4_MEASUREMENT_ID` に登録できます。サイトの本番配信は [公開手順](../publishing/README.md) に従います。

認証後すぐに登録済みの日次ジョブを実行して接続結果を確認できます。

```sh
launchctl kickstart "gui/$(id -u)/jp.senpai-lab.analytics"
```

以後は毎日自動で集計します（時刻は [日次検索と改善](../../knowledge/aio/日次検索と改善.md)）。最新の実行結果は `~/.senpai-lab/アクセス日次集計.log` で確認できます。

日次集計後のGmail通知は、非公開の `~/.senpai-lab/analytics.json` の `gmail_daily_notification` を `true` に設定して有効化済みです。送信専用のOAuth資格情報 `~/.senpai-lab/google-contact-gmail-user.json` を使用し、業務アカウント本人であることを照合して同アドレスへ集計結果を送信します。2026-12-19の初回メールはGmailの受信トレイで確認できました。毎日の送信結果は `~/.senpai-lab/analytics-mail-YYYY-MM-DD.json` に記録されます。通信結果が不明な場合は重複送信を避けるため同日中の自動再送を保留し、Gmailの送信済みを確認します。

日次集計は、GA4からセッション流入元・入口ページ・閲覧ページ・同意済みリンク操作・端末別/初回再訪別のセッションと利用者集計を、Search Consoleからページ別の表示・クリックとGoogle検索語を取得します。直近７日と前の７日を同じ長さで比較し、編集履歴と合わせて `knowledge/local/analysis/` に蓄積します。日別 `activeUsers` はその日ごとのdistinct人数です。複数日の合計は人数ではなくuser-daysのため、７日間のユニーク人数としては表示しません。期間の平均は日別人数の算術平均です。GA4は同意済みの計測、検索語はGoogleが返す集計行が対象です。検索語の匿名化、欠測、取得制限がある場合は該当指標の比較を保留します。

### クリック先の実測

既存の `interest_click_*` イベントとその他のリンクを選んだ `site_link_click` イベントには、クリックしたリンクの遷移先を `link_destination` パラメーターで加えます。登録リンクはページごとに1回、その他のリンクはクリック操作ごとに記録します。送信値からquery、fragment、userinfo、メールアドレス・電話番号らしいpath値を除き、`mailto:` / `tel:` はschemeだけを残します。GA4では **管理 → データの表示 → カスタム定義 → カスタムディメンションを作成** を開き、ディメンション名 `クリック先`、イベントスコープ、イベントパラメーター `link_destination` を登録済みです。登録前後のディメンションが未取得・制限中なら管理画面は状態を表示し、過去のリンク定義から実際のクリック先を推定しません。登録後も既存イベントに遷移先値が保存されていない過去期間は実測値として扱いません。

[イベントスコープのカスタムディメンション作成手順](https://support.google.com/analytics/answer/14240153?hl=ja) · [Data APIのカスタムディメンション名と未登録時の動作](https://developers.google.com/analytics/devguides/reporting/data/v1/api-schema) · [activeUsers / newUsers と端末区分の公式定義](https://developers.google.com/analytics/devguides/reporting/data/v1/api-schema)

日次JSONの原本は従来通り `knowledge/local/daily/` に保持します。日別集計、期間分析、collectionやAIO・記事・改善などの状態JSONは、冪等なSQLite DB `knowledge/local/analytics-history.sqlite3` にも蓄積します。`knowledge/local/` とDB実データはGit管理外です。Cloudflare D1と共通のスキーマ正本は `migrations/analytics/0001_analytics_history.sql` です。`ANALYTICS_HISTORY_DB` の接続と版管理マイグレーションの適用は [本番CI/CDの手順](../deployment/README.md#版管理されたd1マイグレーション) で確認します。

管理者画面の接続後は `/admin/analytics/` でも全保存期間の連続推移を確認できます。GA4のクリック先レポートはイベントスコープのカスタムディメンションが登録済みで、APIから取得できる場合にのみ数値を出します。

公開後、実サイトのフッターから計測に同意して操作し、GA4のリアルタイムレポートとSearch Consoleの取得状況を確認します。実装の検証は仮の測定IDで実施済みです。定点観測と自動改善は、[継続改善プラグインの手順](../../plugins/senpai-lab-growth/README.md) に従います。

管理者画面への表示は [HP管理者画面の公開と初回設定](../admin-analytics/README.md) に沿って、Cloudflareの管理者認証と非公開KVを接続し、本人のログインと許可されていないアクセスの拒否を確認します。

## ボット混入の点検と除外

GA4は既知のボットを自動で除外しますが、除外された量は確認できず、実際のブラウザーを装うアクセスは残ることがあります。日次集計は「流入チャネル別」と「国・OS・ブラウザ・言語別」に次の兆候を点検し、日次レポートと管理画面の「訪問者」に根拠の数値と全体に占める割合を表示します。**点検は表示だけを行い、集計から除外しません。**

| 兆候 | 成立する条件 |
|---|---|
| 滞在がほぼゼロ | 20訪問以上で、1訪問あたり5秒未満 |
| 新規の1ページ閲覧だけ | 20訪問以上で、1訪問あたり1.2閲覧以下、かつ新規が90%以上 |
| 反応率が極端に低い | 20訪問以上で、反応のあった訪問が20%未満 |
| 読まずに多数のページを巡回 | 20閲覧以上で、1訪問あたり10閲覧以上、かつ1閲覧あたり3秒未満 |
| 急に増えた | 直近7日で20訪問以上、訪問の構成比がそれ以前の3倍以上（比較元の実測7日以上・20訪問以上） |

巡回は1つだけで「要確認」、それ以外は3つ以上重なると「要確認」、1〜2つなら「経過観察」と表示します。短い滞在・1ページだけ・低い反応率は、すぐ帰った人でも同時に出やすく、急増は投稿や掲載でも起きるためです。「要確認」はボットの確定ではなく、下の手順1から人が確かめる目印です。

しきい値は初期値です。定義は [traffic_quality.py](../growth/traffic_quality.py) にあり、実測が28日分たまった時点で見直します。兆候は証拠ではありません。自分たちの自動点検、リダイレクトによる参照元の消失、UTMの付け忘れ、メールやアプリからの訪問でも出ます。

除外は人が決め、次の順に進めます。

1. **確かめる**　GA4の「探索」で該当区分を除くセグメントを作ります。元のデータは残り、過去にもさかのぼれます。国やDirect全体のような1条件だけで切らず、OS・ブラウザ・言語などを3つ以上重ねます。
2. **検証する**　除外条件に使っていない指標で確かめます。訪問は減っても、相談ボタンの操作や実際の相談件数がほぼ減らなければ妥当です。相談まで減る条件は人を巻き込んでいるので使いません。
3. **捨てるのは最後**　GA4の「データフィルタ」を有効にすると、該当データは処理されず復元できません。過去のデータには効きません。必ず「テスト」で始め、`Test data filter name` で対象を確認してから有効にします。

ホスト名のデータフィルタは「指定したものだけ含める」を選べます。このリポジトリの集計はすでに本番ホスト名だけに絞っているため、集計のために有効化する必要はありません。本番ホスト名を名乗るアクセスには効きません。

公式仕様：[既知のボットの除外](https://support.google.com/analytics/answer/9888366?hl=ja)、[データフィルタ](https://support.google.com/analytics/answer/10108813?hl=ja)、[ホスト名のフィルタ](https://support.google.com/analytics/answer/16608575?hl=ja)。

## Search Consoleの追加観測（Web・SNS）

非公開の日次設定 `~/.senpai-lab/analytics.json` に `"search_extended": true` を設定すると、通常検索・生成AI面の表示/クリックに加え、国と端末、検索結果の表示形式、指名・非指名の分類、検索語とページ別の平均掲載順位、画像・動画・ニュース・Discover・マルチモーダル検索を日次集計します。生成AI面はWeb、マルチモーダル、Discoverで観測し、検索語と平均掲載順位を求めません。

Search ConsoleでYouTube・X・Instagram・TikTokの対象プロパティを本人が確認・接続後、Sites APIが返す `sc-creator-profile:` から始まる正確な識別子を `"search_platform_properties": {"youtube": "<確認済みID>"}` へ指定します。追加観測はWebサイトとSNSを混ぜず、確定日別に既存の `overall.json` の `extended` 項目へ保存します。日次のSearch Console全体レポートにも取得状況・通常検索の検索語と掲載順位を表示します。検索語が匿名化されている場合や取得行がない場合、表示回数0と判定しません。

公式仕様：[検索パフォーマンスAPI](https://developers.google.com/webmaster-tools/v1/searchanalytics/query)、[生成AI・プラットフォームAPI](https://developers.google.com/search/blog/2026/12/search-console-api-ai-platforms)。

## 時間別の速報計測（無料・Macの稼働に依存しない）

`.github/workflows/hourly-analytics.yml` は毎時7分に公開リポジトリの標準GitHub-hosted runnerを利用し、既存の読み取り専用GA4・Search Console APIから直近3暦日の時間別観測を取得します。GA4は訪問・反応・ページ・入口・流入チャネルと端末・FAQや相談などの操作、Search Consoleは通常検索を含む全体の時間別表示・クリック・掲載順位とページ別実績、生成AI面の時間別表示・クリックを収集します。スクロールやフォームのイベントはGA4に計測された場合のみ記録されます。

計測途中の遅延を回収するため同じ日時を毎回読み直し、取得日時ごとに原本を保管します。速報を日次の確定集計と合算せず、同じ時間・区分の最新観測と変更前後を照合します。空の応答、取得制限、失敗は区別し、利用者数を時間ごとに足して期間の人数とはしません。Search Consoleの生成AI面は検索全体に含まれます。AI検索を実行する処理や有料APIの呼び出しは含みません。

集計は既存の非公開D1の `monitor_snapshots`・種別 `hourly_analytics` に圧縮して保存します。公開CIのログには取得成否と保存量だけを記録し、計測行・認証情報を公開しません。Google認証はproduction環境のSecret `SENPAI_HOURLY_GOOGLE` にGA4・Search Consoleの読み取り専用OAuthと計測先のみを格納します。既存のD1用Secretを再利用します。DB単体400MB、合計4GBの保存上限確認とGA4割当残量の確認を行い、リポジトリ非公開化時は実行を停止します。利用枠の超過やAPI障害時には有料サービスへ切り替えません。

Macが起動しているときの既存の日次計測と定点検索後の改善で、`hourly_cloud_enabled` が有効なら未取得のクラウド観測を `knowledge/local/hourly-analytics/` へ取り込みます。手動取り込みは `python3 tools/analytics/hourly_remote.py --import-local`、手元だけでの検収は `python3 tools/analytics/hourly_measurements.py` を使用します。継続改善の集計には最新速報の状態と原本の場所を記録します。

公式仕様は [GA4 Data APIの利用上限](https://developers.google.com/analytics/devguides/reporting/data/v1/quotas)、[Search Consoleの時間別API](https://developers.google.com/search/blog/2025/04/san-hourly-data)、[GitHub Actionsの標準ランナー](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)、[Cloudflare D1の無料枠](https://developers.cloudflare.com/d1/platform/pricing/) を参照します。
