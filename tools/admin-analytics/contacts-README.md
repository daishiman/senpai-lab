# 問い合わせ・顧客管理

問い合わせ一覧、連絡者と受信・メール返信履歴、Googleフォームの全回答項目、対応状況、相談案件の紐付け・有効相談の判定を管理者画面で扱います。公開サイトの閲覧情報とはDBを分離します。

## 公開環境の接続

2026-12-19時点、Googleフォームと回答シートの連携・業務アカウントの通知設定・Gmail送信専用／受信読み取り専用認証・問い合わせ用ラベルの作成は完了しています。MacのCodexサブスクリプションによる返信文作成とGmail受信同期は、PagesとD1への接続を確認した後にジョブを起動します。Cloudflare Accessで管理者画面を保護してから利用します。

1. Cloudflareの同じアカウントで問い合わせ専用のD1 DBを作成します。
2. Pagesプロジェクトの本番環境に `ADMIN_CONTACTS` のD1バインディングを追加します。プレビューでは本番の問い合わせDBを紐付けません。
3. [本番CI/CDの手順](../deployment/README.md#版管理されたd1マイグレーション) に従って、`migrations/contacts/` の未適用分を順番に適用します。既存DBは復元地点を確認してから更新します。配送詳細、Codexキュー、Gmail受信の識別テーブルが追加され、過去の受信・返信履歴は維持されます。返信履歴を作成しても受信件数や相談件数は増えません。
4. Pagesの本番環境で共有秘密 `CONTACT_FORM_SECRET`（32文字以上のランダム値）、LINEの `LINE_CHANNEL_SECRET`、任意で `LINE_CHANNEL_ACCESS_TOKEN` を設定します。

[Cloudflare PagesのD1バインディング](https://developers.cloudflare.com/d1/best-practices/use-d1-from-pages/)

## Googleフォーム

対象は [SenpAI Lab｜初回無料相談・お問い合わせ](https://docs.google.com/forms/d/1aZ7-6BDARS9QaUOMTT6S6hra8FjB6Ts8znByJvmJ78A/edit) です。[回答シート](https://docs.google.com/spreadsheets/d/1P6U2UCHw0HsxBwQ7uzZyaRWSK4X8MMHvdD-NpGVwb8o/edit) に連携済みです。フォームと回答シートは業務アカウント `manjumoto.daishi@senpai-lab.com` に編集共有し、同アカウントの「新しい回答についてのメール通知を受け取る」を有効にしました。実際のテスト回答を送信し、回答シートの行追加と業務Gmailの受信を確認済みです。回答シートの「ツール → 通知設定 → 編集通知」も、変更時に業務Gmailへその都度通知する設定を保存済みです。

フォーム編集画面で「︙」→「Apps Script」を開き、[google-forms-bridge.gs](google-forms-bridge.gs) を設置・保存します。実際のフォームに紐づく [senpai-lab 問い合わせ同期](https://script.google.com/u/0/home/projects/1YANQY7KRdqG_wuWeIKRXbeaXSxojiYO6jFvuE-5BBNh0ilMCilc4SXJk/edit) を作成し、コードの保存と対象フォームに限定した権限の認可を完了しました。

2026年12月19日に既存フォームを4セクション・17質問に更新しました。連絡先・所属、相談したい支援と目的、現在のAI活用状況、ご相談の進め方・日程の順に進みます。氏名・会社名・役職・返信用メールアドレスは必須で、メールアドレスの形式を検査します。サービス、目的、利用中のAI、希望条件等は複数選択に対応し、選択肢にない回答はその他欄で記入できます。既存の2質問のIDと3件の回答を維持したこと、4セクションが公開済みであることを実際の編集画面で確認しました。

質問ID・必須条件・旧質問・受付時の案内文は [intake-form.json](intake-form.json) に定義します。事業条件と利用するAI・日程の案内は [サイト共通データ](../../site/src/data/site.json) を参照し、[intake-form.mjs](intake-form.mjs) で実際に使う質問定義を組み立てます。管理画面とフォーム設定が同じ定義を参照します。変更時は `node tools/admin-analytics/google-forms-intake.mjs` の出力を既存バインドプロジェクトの「相談フォーム項目設定.gs」へ保存し、`configureIntakeForm` を実行します。既存の質問IDを維持し、必要な項目だけを追加します。その後、実行ログの質問ID・質問名と回答者向けプレビューを照合します。質問の削除や回答シートの解除は行いません。日程調整は日本時間の1時間枠（例：2026/12/22 10:00〜11:00）を最大5件と、対面時の住所・駅周辺等の希望場所へ変更します。旧曜日・時間帯・日時地域の質問は送信で到達しない末尾区分へ移して回答とIDを保全し、新規回答の管理画面に空欄を追加しません。

- エディタ上部の関数選択で `listFormFields` →「実行」をクリックし、ログの「返信用メールアドレス」「相談したいこと」の実際の質問IDを確認します。実行ログで `1860346062` と `1360116114` を確認済みです。
- 左側の「プロジェクトの設定」→「スクリプト プロパティ」で以下を設定します。URLと質問IDを保存済みです。新しいフォームの設定処理で名前・相談サービスのIDも設定しました。

  | プロパティ | 値・状況 |
  |---|---|
  | `WEBHOOK_URL` | `https://senpai-lab.com/api/contact/google-form`（設定済み） |
  | `EMAIL_ITEM_ID` | `1860346062`（設定済み） |
  | `MESSAGE_ITEM_ID` | `1360116114`（設定済み） |
  | `NAME_ITEM_ID` | `801904043`（設定済み） |
  | `SUBJECT_ITEM_ID` | `676977975`（相談したいサービス・プラン、設定済み） |
  | `FORM_SECRET` | 本番Pagesの `CONTACT_FORM_SECRET` と同じ非公開のランダム値（本番接続時に設定） |

- 本番D1とWebhookの受信APIが動作してから、`backfillResponses` を実行して既存の回答を同期します。回答IDで冪等処理するので再実行できます。
- `installSyncTriggers` を実行するとフォーム送信時の即時同期と毎時の再試行が登録されます。本番接続前のためトリガーは未設定です。

通信の失敗や受信APIの受付IDが返らない応答は成功として記録せず、最後に成功した受付時刻から再試行します。ログには回答本文や返信先を出しません。質問ID・原本の質問名・回答値を配列で保存するので、同名の質問、複数選択、未回答欄も識別できます。旧版のスクリプトからの更新時は一度全回答を再送し、以前の受信記録に原本項目を補完します。

[Google FormResponse](https://developers.google.com/apps-script/reference/forms/form-response) · [インストール型トリガー](https://developers.google.com/apps-script/guides/triggers/installable)

## 管理画面からGmailで返信する

返信専用OAuthは、業務アカウントで `https://www.googleapis.com/auth/gmail.send` と `https://www.googleapis.com/auth/userinfo.email` の権限のみを認可済みです。認証情報はMacの `~/.senpai-lab/google-contact-gmail-user.json`（権限600）に保持しています。メールボックス全体を読み取る権限は必要ありません。

1. Cloudflareの **senpai-labのアカウント** に切り替え、対象のPagesプロジェクトを開きます。「設定」→「変数とシークレット」→「本番環境」で以下の3つのシークレットを登録します。プレビュー環境には登録しません。

   | 名前 | 認証ファイルの項目 |
   |---|---|
   | `CONTACT_GMAIL_CLIENT_ID` | `client_id` |
   | `CONTACT_GMAIL_CLIENT_SECRET` | `client_secret` |
   | `CONTACT_GMAIL_REFRESH_TOKEN` | `refresh_token` |

   CLIで設定する場合も、値を画面・シェル履歴へ表示せず標準入力で渡します。`<対象Pagesプロジェクト名>` は実際のプロジェクト名に置き換え、事前に `wrangler whoami` でアカウントを確認します。

   ```sh
   python3 -c 'import json, pathlib, sys; print(json.loads(pathlib.Path("~/.senpai-lab/google-contact-gmail-user.json").expanduser().read_text())[sys.argv[1]])' client_id | wrangler pages secret put CONTACT_GMAIL_CLIENT_ID --project-name '<対象Pagesプロジェクト名>'
   python3 -c 'import json, pathlib, sys; print(json.loads(pathlib.Path("~/.senpai-lab/google-contact-gmail-user.json").expanduser().read_text())[sys.argv[1]])' client_secret | wrangler pages secret put CONTACT_GMAIL_CLIENT_SECRET --project-name '<対象Pagesプロジェクト名>'
   python3 -c 'import json, pathlib, sys; print(json.loads(pathlib.Path("~/.senpai-lab/google-contact-gmail-user.json").expanduser().read_text())[sys.argv[1]])' refresh_token | wrangler pages secret put CONTACT_GMAIL_REFRESH_TOKEN --project-name '<対象Pagesプロジェクト名>'
   ```

2. 「問い合わせ」の個別ページを開き、件名と本文を入力します。送信先は既定で「先方へ送信・自分へ控え（Bcc）」です。「自分だけに確認送信」を選ぶと業務Gmailのみに送ります。先方と業務アドレスが同一の場合は1通にします。「宛先と本文を確認しました」にチェックし、「Gmailから送信する」を選択します。送信時にGoogleの認証先メールが指定業務アカウント本人であることを検証します。
3. 返信履歴で「送信済み」とGmailのメッセージID、送信先・控え・送信方法・内容を確認します。Googleから明確な拒否が返った場合は「送信失敗」と表示され、内容を再編集できます。通信切断等で送信結果が確定していない場合は、新しい送信が保留されます。Gmail送信済みフォルダでメールID・宛先・件名・本文を照合し、確定できた結果を管理画面へ記録します。判明しない場合は未確定の状態を保ちます。同じ送信操作は再実行されません。照合で送信済みと記録してもGmailの受付IDが未復旧の場合があります。その場合、フォームの連絡者以外から返信が届いたら、届いたメールに問い合わせ用ラベルを付けて受信同期を補完します。

Gmail認証未設定時は「Gmailでメールを作成する（先方と自分へ）」「Gmailで自分宛ての確認メールを作成する」で業務Gmailの作成画面に移動できます。Gmail画面で直接送ったメールは管理画面の送信履歴に保存されません。フォーム回答への返信は新規メールとして送信し、Gmailで受信した返信では元のスレッドID・Message-IDが確認できる場合に先方宛の返信を同じスレッドへ送ります。自分のみの確認メールは別のメールにします。

合成の問い合わせ記録で「自分だけに確認送信」を実際の業務Gmail認証で検証済みです。送信先が業務Gmailのみ、Cc/Bccが存在しないことを送信前に確認し、Gmailの受付ID・スレッドIDの取得と業務Gmail受信トレイへの到着を確認しました。先方宛ての実メール送信は行っていません。

[Gmail APIの送信](https://developers.google.com/workspace/gmail/api/guides/sending) ・ [OAuthの本人照合](https://developers.google.com/identity/openid-connect/reference)

### 初回相談フォームの受付メール

フォーム回答は管理画面へ保存し、ご入力のメールアドレスにお礼と入力内容の控えを自動送信します。送信元・管理者へのBccは `manjumoto.daishi@senpai-lab.com` です。本人と管理者のアドレスが同じ場合は1通です。返信先が無効な場合は業務Gmailのみに通知します。

本番の受付メール機能の配信後、既存フォームにバインドした `google-forms-bridge.gs` と、生成した「相談フォーム項目設定.gs」を更新してから `enableFormReceipts` を一度実行します。フォームの説明と送信完了画面の受付控え案内は、受付メールの有効化と同時に設定されます。開始時刻 `FORM_RECEIPT_FROM` を保持し、開始前の回答の再同期は通知の対象外です。受付IDと固定した配送IDで同一回答の再送を排除し、Gmailの配送結果・控え・本文を管理画面の返信履歴に自動受付メールとして保存します。下書きの抑止に使う手動返信の履歴とは区別します。送信失敗は管理者が再編集して送信できます。結果不明は送信済みメールを照合します。

## CodexのサブスクリプションでAI返信文を作成する

既存のChatGPT Pro/Codexサブスクリプションで返信文を作成します。管理画面のボタンはD1に作成要求を登録し、Macの専用Codexランナーが30秒間隔で取得・作成し、完成した内容を管理画面に返します。APIキーや追加の従量課金契約は不要です。Codexの通常利用枠と自動購入オフの状態を確認済みで、専用ランナーはAPIキーを使いません。

実際のCodex CLIで合成問い合わせの返信文作成に成功しました。続けてローカルの合成データで、管理画面の作成要求、受信APIのリース取得、MacランナーによるCodex実行、結果の同期、返信編集欄への表示まで一続きで確認しました。生成前後に追加クレジット残高が変わらず、自動購入がオフであることも確認しました。

- 返信詳細画面でCodexへ渡す件名・問い合わせ本文の伏字プレビューと補足指示を確認し、「AIで返信文を作成（Codex）」を押します。既知の連絡者名・メールアドレス・電話番号を伏せます。自由記述に第三者などの固有情報が残っていないかも確認します。個人情報の開示・訂正・利用停止等の請求や本人確認資料を含む場合は手入力で返信し、Codexへの入力や補足指示に含めません。
- 「Codexの作成待ち」「Codexで作成中」を表示します。「AI下書きの状況を更新」で完成内容を取り出し、件名・本文を編集できます。管理者が内容と送信先を確認した後に別の操作で送信します。
- 1日30件の要求上限、同じ問い合わせの同時処理1件、最大10分の作成リース、最大3回の試行、1～2分の再試行待機、24時間の要求有効期限を設けています。リースの残り時間が作成時間に足りない場合は作成を見送ります。完成・最終失敗・期限切れ時はキューの入力を消去します。月間の要求・作成試行・完了回数を表示します。サブスクリプションの実際の利用枠はCodex側で管理されます。

本番Pagesのシークレット `CONTACT_AI_WORKER_SECRET` は `~/.senpai-lab/contact-ai-worker-secret` の非公開値と一致させます。ランナーの `POST https://senpai-lab.com/api/contact/ai-draft-worker` は `X-Contact-AI-Worker-Secret` で認証します。操作は `claim`（伏せ字済み入力と10分の作成リース発行）、`complete`（下書き保存）、`fail`（失敗コードと再試行判定）です。このAPIはメール送信機能を持ちません。

## 業務Gmailの問い合わせ関連受信を管理画面へ同期する

Gmail読み取り専用認証は送信認証から分離し、`~/.senpai-lab/google-contact-gmail-reader-user.json` に保存済みです。「senpai-lab/お問い合わせ」ラベル（`Label_45`）を作成しています。フォーム連絡者の返信、管理画面から送信してGmailの受付IDまたはスレッドIDを取得できたメールのスレッド、およびこのラベルの付いたメールだけを同期します。送信結果を管理者が照合して送信済みと記録したものの受付IDがない場合は、フォーム外の返信メールに問い合わせ用ラベルを付けます。同期されたスレッドIDは既知のスレッドとして以降の返信同期に使われます。

- Macのランナーは60秒間隔でGmail APIを確認し、`POST https://senpai-lab.com/api/contact/gmail-inbound` で受信ID・スレッドID・送信者・件名・本文（テキスト）・受信日時を送信します。初回のフォーム連絡者・返信スレッドの検索範囲は過去30日、それ以降は前回の取得状態から補完します。問い合わせ用ラベルを後から付けたメールは過去分も対象です。本人送信・Bccの本人控え・自動通知・送信済み・下書き・迷惑メール・ゴミ箱は対象から除外します。添付ファイルは取り込まず、受信IDで重複を防ぎます。
- 本番Pagesのシークレット `CONTACT_GMAIL_INBOUND_SECRET` と `~/.senpai-lab/contact-gmail-inbound-secret` の値を一致させ、変数 `CONTACT_GMAIL_INBOUND_LABEL_ID` に `Label_45` を設定します。APIは `X-Contact-Gmail-Inbound-Secret` で認証し、`targets` で対象メール・送信済みID・スレッドIDを返し、`ingest` で対象に一致する受信記録だけを保存します。
- 管理画面の「問い合わせ」で経路を「Gmail」に絞り込めます。同じ連絡者のメールアドレスをキーに顧客別受信履歴へ紐付けます。フォームの即時Webhook、Gmailの定期受信処理で蓄積した最新の記録を「最新の受信記録を表示」で確認できます。

Macの設定・ジョブ登録は次の共通入口から行います。実際に30秒間隔のCodex下書きランナーと60秒間隔のGmail受信ランナーの定期実行を登録済みです。初期状態は停止にしておき、本番Pages、D1、シークレット設定とAPI接続が確認できてから起動します。

```sh
python3 tools/growth/contact_integrations.py install --auto-reload-off-confirmed
python3 tools/growth/contact_integrations.py install --activate
```

停止するときは `python3 tools/growth/contact_integrations.py install --deactivate`。設定は `~/.senpai-lab/contact-integrations.json` に保存されます。秘密は表示せず、正しいCloudflareアカウントの本番Pagesへ以下のように登録します。

```sh
wrangler pages secret put CONTACT_AI_WORKER_SECRET --project-name '<対象Pagesプロジェクト名>' < ~/.senpai-lab/contact-ai-worker-secret
wrangler pages secret put CONTACT_GMAIL_INBOUND_SECRET --project-name '<対象Pagesプロジェクト名>' < ~/.senpai-lab/contact-gmail-inbound-secret
```

## LINE公式

Messaging APIチャネルのWebhookを `https://senpai-lab.com/api/contact/line-webhook` に設定し、署名検証とテスト受信を確認します。Webhookの再送を有効にすると保存失敗の再処理が可能です。

- HMAC-SHA256により受信したバイト列の署名を検証します。
- メッセージIDで再送を排除し、同じLINEユーザーIDで連絡者を紐付けます。
- 送信取消は本文を消去した状態で保持し、取消後の再送で復元しません。
- プロフィール名は取得できた場合に反映します。返信用トークンは保存せず、返信メッセージを送信しません。
- 連携前のLINE履歴はWebhookから自動取得できません。管理者画面の手動登録で既存の連絡を記録できます。LINE公式の過去チャット履歴ダウンロードは契約条件をご確認ください。

[LINE Webhook受信](https://developers.line.biz/en/docs/messaging-api/receiving-messages) · [署名検証](https://developers.line.biz/en/docs/messaging-api/verify-webhook-signature/) · [LINE公式チャット履歴](https://www.lycbiz.com/jp/manual/OfficialAccountManager/chats/)

## 管理画面の使い方

- 「問い合わせ」で受信一覧、返信用メール、経路・対応状況・検索、内容を確認します。個別ページでフォームの質問名と全回答を確認できます。
- 「受信記録を追加」から電話やメール、以前の連絡を手動登録できます。
- 受信詳細で対応状況を変更し、同じ案件に複数の連絡を紐付けます。
- 有効相談の3条件は [既存の運用方針](../../docs/運用と改善.md#有効相談の判定) に従って管理者が記録します。定義版と開始日を保存します。
- 「顧客」で連絡者ごとの連絡先と受信履歴・フォーム回答の詳細・管理画面からのメール返信履歴を確認できます。

ローカルの保存済み情報モードは非公開の `knowledge/local/admin-local-contacts.sqlite3` を使用します。画面確認用合成DBとの分離、Cloudflare本番への接続は別途行います。
