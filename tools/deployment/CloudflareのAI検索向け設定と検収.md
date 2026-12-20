# CloudflareのAI検索向け設定と検収

2026年12月19日確認。公開先は既存のCloudflare Pagesを利用する。独自ドメインがCloudflareで稼働した後、公開サイトのクロール許可、AI向け文書変換、サイト内検索の提供を順番に確認する。GoogleのAI OverviewsとAI Modeでは、検索インデックスと既存のSEO・コンテンツ品質が基本となる。Cloudflareの機能は他のAIエージェントによる取得・検索にも役立つが、Googleの生成AI検索での掲載順位を保証する機能ではない。[Googleの公式ガイド](https://developers.google.com/search/docs/fundamentals/ai-optimization-guide)

## 現在の確認結果

| 確認したもの | 結果 |
| --- | --- |
| Cloudflare APIの対象アカウントとPagesプロジェクト | 既存のデプロイ用トークンでGET成功。プロジェクト名 `senpai-lab`、接続済みドメイン `senpai-lab.pages.dev` |
| `senpai-lab.com` のゾーン照会 | 2026-12-19、既存Pagesの所有アカウントに新規ゾーン登録済み。Free、pending。既存ネームサーバーはGoogle Domains系、HTTP応答はSquarespace。 |
| Pagesカスタムドメイン | `senpai-lab.com` と `www.senpai-lab.com` をPages APIで追加済み。両方pending、ネームサーバー・DNSと証明書の検収待ち。 |
| ゾーンのプランと各AI機能の設定値 | FreeでSearch・Agentは許可、Trainingは既定の許可を維持。Bot Preference Syncはオン。サイトとページのインサイト共有はオフ（閲覧数等を含む統計の外部提供を別途判断するため）。 |
| DNS移行準備 | 自動取り込み10件。旧権威DNSと割り当て済みCloudflare権威DNSのA、www CNAME、MX、SPF・確認TXT、DKIM、Domain Connect CNAMEの値一致を確認。レジストラの全設定確認・ネームサーバー変更は本人のログイン待ち。 |
| AI Searchの名前空間・インスタンス | 認証済み資格で一覧取得不可（権限不足）。有無は未確認 |
| `senpai-lab.pages.dev` の公開HTML | トップ・仕組み化詳細はHTTP 200。`Accept: text/markdown` に対してもHTMLを返す |
| 非公開経路 | 未認証管理画面は403、各4受信APIの読取要求は405。Markdownとして公開されていない |
| ローカル改修 | `robots.txt` で公開ページを許可し、`/admin` と `/api` をクロール対象外とする。公開前検査でも両経路の除外を要求する。受信APIにnoindex等、本番HTMLとrobots.txtに検索・AI入力を許可するContent Signalsを追加する |

アカウント・ゾーン識別子、トークン、管理画面の内容を公開記録・出力しない。ゾーンとPagesの接続先は登録済み。独自ドメインのネームサーバー切替、証明書の有効化、Access、Crawler Hints、Agent Readinessの診断、AI Searchの作成は未完了。既存のデプロイトークンはゾーン情報を取得できるが、ゾーン作成・DNS変更・Accessの権限が不足するため、今回のゾーン設定は管理画面を利用した。独自ドメインの最終切替は [Squarespaceの公式手順](https://support.squarespace.com/hc/en-us/articles/4404183898125-Review-change-or-reset-your-domain-s-nameservers) と [Cloudflare Pagesの公式手順](https://developers.cloudflare.com/pages/configuration/custom-domains/) に沿って行う。

## 利用する機能と費用

| 機能 | 適用方針 | 費用・条件 |
| --- | --- | --- |
| AI Crawl Control | SearchとAgentsを許可し、参照需要のあるAIクローラーの拒否やrobots.txt違反を確認する | Freeでも自己識別するAIクローラーをユーザーエージェントで確認できる。有料プランで検知精度向上 |
| Markdown for Agents | 公開HTMLの情報をMarkdownにも変換し、AIが文章構造とJSON-LDを取得できるようにする | Pro、Business、Enterprise、SSL for SaaSの対象者に追加料金なし。Proは年払い月換算20米ドルまたは月払い25米ドル。Freeゾーンは公式の対象外 |
| Search for Agents | 公開サイトのみをAI Searchへ索引し、サイト内検索のエンドポイントを提供する | 全プランでbeta。利用量に応じたAI Search料金 |
| Crawler Hints | 更新の可能性がある公開URLをIndexNow等の対応検索サービスへ通知する | Freeを含む全プラン。ゾーン全体に適用 |
| Agent ReadinessのDiagnostics | 公開ページをサンプル検査し、AIエージェントから利用する際の問題を把握する | Activeなゾーンと、そのゾーンの閲覧権限が必要。結果は所有者のみ閲覧 |

出典　[AI Crawl Controlの管理](https://developers.cloudflare.com/ai-crawl-control/features/manage-ai-crawlers/)・[Markdown for Agentsの提供条件](https://developers.cloudflare.com/fundamentals/reference/markdown-for-agents/)・[Cloudflareの料金表](https://www.cloudflare.com/plans/)・[Search for Agents](https://developers.cloudflare.com/ai-search/how-to/search-for-agents/)・[Crawler Hints](https://developers.cloudflare.com/cache/advanced-configuration/crawler-hints/)・[Diagnostics](https://developers.cloudflare.com/agent-readiness/features/diagnostics/)

AI Searchは2026年12月1日から課金開始。毎月のアカウント共通の含有枠は取り込み500万トークン、保存10GB-month、セマンティック検索1,000回、全文検索1,000回。Workers Freeで1日500ページまでクロール可能。超過時の料金は取り込み100万トークンあたり0.75米ドル、画像処理100万トークンあたり追加0.50米ドル、保存1GB-monthあたり2米ドル、セマンティック・ハイブリッド検索1,000回あたり0.75米ドル、全文検索1,000回あたり0.10米ドル。公開エンドポイントの利用回数は第三者の利用にも左右されるため、枠と請求状況を確認してから有効化する。[AI Searchの料金と上限](https://developers.cloudflare.com/ai-search/platform/limits-pricing/)

## 独自ドメイン接続後の設定手順

### 1. クロールのアクセス方針

1. 対象ゾーンがActive、WebアクセスがCloudflare経由、公開HTMLがHTTP 200で検索除外されていないことを確認する。管理・受信APIの認証とキャッシュ禁止も照合する。
2. CloudflareのSecurity → Settings → Bot traffic → AI Crawler and Agent access policiesを開き、SearchとAgentsがAllowになっていること、個別のPersonal Agentが意図せず拒否されていないことを確認する。
3. AI Crawl ControlのSecurityから個別クローラーの許可・拒否とリクエストを確認する。WAFなどの既存制限による拒否も確認する。
4. Trainingの方針とBot Preference Syncの設定を確認する。Trainingの変更は利用範囲の方針が確定した時点で行う。検索用と学習用が混在するクローラーの扱いに注意する。Cloudflare管理のrobots.txtが生成された場合は、公開ページの許可と管理/APIの除外を改めて検収する。

[AIのアクセス方針](https://developers.cloudflare.com/bots/additional-configurations/block-ai-bots/)・[管理robots.txt](https://developers.cloudflare.com/bots/additional-configurations/managed-robots-txt/)

公開HTMLの応答ヘッダーと本番robots.txtに `search=yes, ai-input=yes` を明示する。検索索引への利用とリアルタイムAI回答への利用を許容する。学習・微調整に対応する `ai-train` は今回指定しないため、その用途の許諾・制限をContent Signalsでは表明しない。CloudflareのMarkdown for Agentsはオリジンで指定したContent-Signalを保持する。Cloudflare管理robots.txtを併用した際に別方針が付加されないよう検収する。[Content Signalsの公式説明](https://developers.cloudflare.com/bots/additional-configurations/managed-robots-txt/#content-signals-policy)・[Markdown変換時のヘッダー保持](https://developers.cloudflare.com/fundamentals/reference/markdown-for-agents/#content-signals-policy)

### 2. Markdown for Agents

対応プランで利用する場合は、Zone全体の変換はオフのまま、Rules → Overview → Configuration Rulesで公開サイトだけに変換を許可する。既存の構成ルールを置き換えず、次の条件に一致する通信でMarkdown for AgentsをOnにする。

```txt
(http.host eq "senpai-lab.com"
 and not starts_with(http.request.uri.path, "/admin")
 and not starts_with(http.request.uri.path, "/api")
 and not starts_with(http.request.uri.path, "/cdn-cgi/"))
```

公式機能は`Accept: text/markdown`へのMarkdown応答を提供し、`Vary: Accept`でHTMLと区別する。オリジンの検索・キャッシュ・セキュリティ関係のヘッダーは維持される。変換対象は6MiB以下のHTML。オリジンにContent-Signalがない場合は学習・検索・AI入力を許可する既定シグナルが付くため、前節で定めたシグナルが変換後も保持されることを検収する。管理・APIの保護は既存のAccessとアプリ側認証で行う。[公式の変換とパス別設定](https://developers.cloudflare.com/fundamentals/reference/markdown-for-agents/)

### 3. Search for Agents

1. 同一アカウントの公開Webサイト専用AI Searchインスタンスを作成する。サイトマップ方式で公開URLだけを取得し、可能なら同期頻度と利用量を確認する。ダッシュボードのQuick ActionsはDiscover方式で広くクロールを開始するため、事前に範囲を決定する。
2. インデックスのPath Filtersには管理・API・Cloudflare内部経路を除外する規則を追加する（例 `**/admin*`、`**/admin/**`、`**/api*`、`**/api/**`、`**/cdn-cgi/**`）。公開サイトマップに含まれるURLだけが想定どおり索引され、非公開のパスや接続先が含まれないことをIndexed ItemsとJobsで確認する。
3. ゾーン設定 `search_for_agents` を有効にし、その公開Web専用インスタンスを対象ホストへリンクする。2026年12月11日追加のAPIではZone Settings WriteとAI Search Writeで操作できる。専用の`/.well-known/search`のみで検索を提供できるため、別の公開REST/MCPエンドポイントは必要に応じて判断する。
4. 公開HTMLに追加される公式の`agent:endpoint`などの案内と、実際の検索結果を検収する。Search for Agentsを有効化するとHTMLに公式メタ情報が挿入され、既存の`tools/publishing/verify_deployed.py`は配信ファイルのバイト一致検査を行っているため、有効化前に当該メタだけを識別して検収できるようにする。本文・料金・正規URL・構造化データ等の一致検証は引き続き必要。

[Search for Agentsの公式手順](https://developers.cloudflare.com/ai-search/how-to/search-for-agents/)・[API追加履歴](https://developers.cloudflare.com/changelog/post/2026-12-11-search-for-agents-api/)・[サイトマップによる索引](https://developers.cloudflare.com/ai-search/configuration/data-source/website/parse-types/)・[パスの除外規則](https://developers.cloudflare.com/ai-search/configuration/indexing/path-filtering/)

### 4. Crawler HintsとAgent Readiness

- Crawler HintsはCaching → Configurationで有効にする。キャッシュ状態などの情報から、対応する検索エンジンに更新の可能性を通知する。ゾーン全体に適用されるため、管理画面・受信API・プレビューなど検索対象外の経路に `X-Robots-Tag: noindex`（またはHTMLの検索除外指定）があることを先に確認する。通知は検索エンジン側の掲載を保証しない。[公式の機能と除外方法](https://developers.cloudflare.com/cache/advanced-configuration/crawler-hints/)
- Agent Readiness → Diagnosticsは接続済みのActiveゾーンで実行する。robots.txtに従った公開ページの抽出、HTTPからHTTPSへの転送、apex/www、末尾スラッシュ、UTMパラメータ、Markdown交渉などの診断結果を確認し、課題の修正後に再診断する。診断は認証情報を送らず、認証済みページへのアクセスや脆弱性検査は行わないため、既存のアクセス検査も維持する。[公式の診断対象と挙動](https://developers.cloudflare.com/agent-readiness/features/diagnostics/)

## 状態の読み取りと公開HTTP検収

対象アカウントでZone Read・Zone Settings Read・AI Search Readの権限を持つ資格を利用する。使用中のデプロイトークンの権限拡大は行わず、必要な場合は読み取り専用の資格を別途用意する。APIの設定変更は承認された手順で行う。

```sh
cf zones list --name senpai-lab.com
cf zones settings get content_converter --zone senpai-lab.com
cf zones settings get search_for_agents --zone senpai-lab.com
cf ai-search list --hostname senpai-lab.com
```

ゾーンの有無とプラン・対象設定の状態を確認してから、公開HTTPを検収する。

```sh
# DNS接続前は既存のPages配信を確認する
python3 tools/aio/cloudflare_aio_check.py --origin https://senpai-lab.pages.dev
# DNS接続後、通常HTMLと公開/非公開経路を確認する
python3 tools/aio/cloudflare_aio_check.py --origin https://senpai-lab.com
# 対象機能を有効にした後だけ、必要なフラグを指定する
python3 tools/aio/cloudflare_aio_check.py --origin https://senpai-lab.com --require-markdown --search
```

HTTP検収は公開HTMLのContent-Signal、Markdown応答とVary・Content-Signal、robots.txtの公開範囲およびContent-signal、未認証の管理/API応答を確認する。受信APIは拒否応答とあわせてnoindex/no-storeを確認する。Search for Agentsの検収は`--search`指定時だけ公開クエリを1回送る。管理/APIの本文やAccess転送先の値は出力しない。2026年12月19日の既存Pages配信の検収では8項目が未反映（robots.txtの除外1件、受信APIのnoindex 4件、Content Signals 3件）。新しい配信で再確認する。独自ドメイン接続後は既存の配信後検査とAccess検査にも通し、Cloudflareの実クローラー観測、検索枠・索引状況、Search Consoleと既存AIO定点調査で効果を追う。


### 2026年12月19日 15:52〜15:53 JST 配信の検収結果

PR #5のCI/CDが成功し、Pagesの本番配信版 `50456384325-1`（main `d5ef2b38b6be8556949dd4a9b3db5105a587bc2e`）を `https://senpai-lab.pages.dev` で確認した。CIと実HTTP検査の結果、次のすべてが合格した。

- 公開25ページはHTTP 200で検査済みHTMLとの内容が一致し、全ページで `Content-Signal: search=yes, ai-input=yes` を確認。robots.txtの管理/API除外、Content-signal、正式ドメインを指す25URLのサイトマップと資産260件も一致。
- サービスの月額30万円・60万円、契約3か月、月2回の打ち合わせ、主催イベントおよびHyogo AI・兵庫AIの表記と新規記事を確認。公開GA4の計測識別子は接続済みの値と一致。
- 管理の2経路は未認証HTTP 403。受信API4経路のGETは405、未認証POSTはGoogleフォーム・Gmail・AI下書きが401、LINEは未接続のため503。管理・APIとも `noindex`・`no-store` を確認。Markdownとしての応答はなし。
- 配信対象のアカウント・既存Pages、問い合わせD1・分析履歴D1・分析KVの接続と互換設定を読み取り照合。監視Worker更新と配信成功のDB記録もCIで完了。

旧版の8未反映項目は解消。Pagesの検収時にも正式canonicalへのサイトマップを要求するよう検収スクリプトを修正し、14項目がすべて合格した。独自ドメインのネームサーバー切替・証明書・Access認証の実接続、Markdown変換、AI Search、Crawler Hints、Agent Readinessは別途検証する。[本番CI/CD実行](https://github.com/daishiman/senpai-lab/actions/runs/50456384325)


### 2026年12月19日 16:02〜16:05 JST 継続観測・配信の検収

PR #6の本番配信 `50457512295-1`（main `b58d2fa6dce84e46101d5deb7f9f28a877706575`）について、公開25ページの内容、robots.txt、サイトマップ、各Content Signalsと既存GA4、4受信API・管理の未認証拒否、既存D1・KV・Pagesの互換設定の一致を再確認した。AIO向けHTTP検査14項目すべて合格。管理の配色統一は合成データによる14画面×4幅で認証・各画面の操作・横幅・XSS対策を確認した。[本番CI/CD実行](https://github.com/daishiman/senpai-lab/actions/runs/50457512295)

Cloudflare公式情報の独立したGitHub実行（16:02 JST）で31ソースを実取得、失敗0件、非公開D1の公式記録62件を確認した。16:02:45 JSTにMacで当該31観測を取り込み、保留・失敗0件、差分台帳の19件と既存の未判断17件を保持した。日次定期実行は22:17 JSTの設定である。[公式情報の取得実行](https://github.com/daishiman/senpai-lab/actions/runs/50457523568)


### 2026年12月19日 16:19 JST 最終配信の検収

PR #8のCI/CDが成功し、Pagesの本番配信版 `50458814969-1`（main `42ab492df016b2db8cdcd0f2aac8f252229ed040`）を確認した。CIによる配信済み25ページ・robots.txt・サイトマップ・資産260件の照合と管理者未認証拒否、監視Worker更新、本番配信成功のDB記録はすべて成功した。独立した実HTTP検査でも公開25ページすべてが検査済みHTMLと一致。各HTMLのContent Signals、公開GA4、料金・契約条件、Hyogo AI記事・表記を保持した。

全25HTMLでGroq誤記なし、FAQおよび4サービス関連ページでは19製品の表記と順序が正本と一致。問い合わせ・FAQには兵庫県内と大阪市周辺の対面相談、その他地域のオンライン相談の案内があり、問い合わせページのフォームURLは実18問のフォームと一致した。実フォームは全18質問のID・題名・必須任意・選択肢順・その他を別途HTTP 200で確認した。既存D1・KVとPagesの互換設定、管理2経路403・受信4APIの認証拒否/noindex/no-store、AIO向け公開HTTP検査14項目を再確認した。[最終本番CI/CD実行](https://github.com/daishiman/senpai-lab/actions/runs/50458814969)

独自ドメインのDNS切替・Access実認証とGoogleフォーム本番受信同期は引き続き別途確認する。

### 2026年12月19日 17:27 JST 独自ドメイン・検索登録の検収

- `.com` の親ゾーンと公開DNS（Cloudflare・Google）で、割り当て済みのCloudflareネームサーバーへの切替を確認。CloudflareのDNS画面でルートドメインと `www` のCNAMEが `senpai-lab.pages.dev` を指していることを確認した。旧権威DNSと新権威DNSのMX、ルートTXT、Google DKIMおよびDomain Connect CNAMEは一致した。ローカルのDNSには旧サイトのキャッシュが残るため、反映完了までは到達するサイトが異なる場合がある。
- Cloudflareの配信先を指定したHTTPS検査で正式ドメインの配信版 `50463423013-1` を取得し、サイトマップ全25ページのHTTP 200、正式canonical、検索除外指定なし、robots.txtの管理・API除外を確認した。正式URLとPages別名の管理画面は未認証で403、`noindex`、`private, no-store` を確認した。
- Search Consoleのドメインプロパティ `senpai-lab.com` に `https://senpai-lab.com/sitemap.xml` を送信し、ステータス成功、検出ページ数25を確認した。トップページのインデックス登録リクエストも受理された。検索掲載の実績は日次のSearch Consoleと定点調査で確認する。
- CloudflareのCrawler Hintsを有効化した。Agent Readinessの正式ドメイン診断でrobots.txtとサイトマップの形式、Content Signalsの存在を確認した。AI Crawl ControlでGooglebot、BingBot、OAI-SearchBot、Claude-SearchBot、PerplexityBot等のブロックが無効であることを確認した。Markdown for AgentsはPro以上が必要との表示を確認した。
- Zero Trustの無料プランは月額0ドル・50ユーザーまで。初回有効化では利用規約および無料枠超過時のカード課金への同意が求められている。管理者メールの指定・同意の確認後に、Accessアプリの許可ポリシーとPagesのJWT検証設定を整合させ、実認証を検収する。未認証アクセスは拒否されているため、実認証が完了するまでは本番管理画面の利用開始としない。

### 2026年12月19日 20:25〜20:29 JST 独自ドメインと管理画面の再確認

- `.com` 親DNSとCloudflare・Googleの公開DNSは新しいCloudflareネームサーバーを返した。ローカルDNSには旧Google DomainsのNSキャッシュ約30分と旧サイトのIPv4キャッシュ4時間が残っていた。IPv4指定のHTTPS実測では旧サイトの「近日中に公開」が200、IPv6指定とCloudflareの新IPv4指定では新しいサイトが200。通常のHTTPSでも新サイトが200、`pages.dev` の公開HPも200。回線のキャッシュ更新までは表示が異なる。DNS伝播完了日時は利用する再帰リゾルバーに依存する。
- 独自ドメインと `pages.dev` の管理画面は未認証で403。Pages本番にはAccess発行元・AUD・管理者メールが未設定で、Access管理APIの読取り権限も既存のトークンには無かった。管理者メールは利用者の確認済み。Zero Trust初回の契約条件への同意とAccess設定・本人の実認証は未完了。
- `pages.dev` の本番ホストを追加の明示的なAUDで認証できるコードを作成し、正しい署名付きテストJWT、他ホスト用AUD、許可外メール、匿名、プレビューURLで認否を検査した。Cloudflare側の設定と本番配信、本人によるログイン成功を確認してから完了とする。

### 2026年12月19日 21時台 管理画面の認証・配信・メール再送の改善

- Cloudflare Zero Trustの支払情報登録へ同意しないという利用者の条件に合わせ、既存のPages、D1、Gmail送信OAuthを利用する管理者メールOTP認証を採用した。追加の課金契約は不要。管理者は指定の1名に限定した。PR #15で実装し、PR #16で配信ジョブの依存関係不足を修正した。両PRのCIと本番配信を確認し、独自ドメイン・Pagesドメインで管理画面303、ログイン画面200を確認した。
- 21:33の操作では認証コード送信の受付件数は1回、60秒以内の再送は拒否されていた。1日の上限到達ではなかった。管理者Gmailの本人照合と該当メールのメタデータ検索では確認コードのメール到着を確認できず、認証そのものは未完了。送信専用の既存ローカルOAuthはアクセストークン更新と指定管理者の本人照合に成功した。
- 再送待ち（残り秒数）・処理中・日本時間の日次上限を別々に表示する。正常送信後30秒、失敗後10秒の待機と、競合送信を防ぐ期限付き受付を採用する。メール送信成否と失敗段階だけをD1に記録し、コードやトークンは記録しない。管理者認証専用のSecret設定で、問い合わせ返信用の資格情報を変更せず、確認済みの送信専用資格情報を利用する。実メール到着と管理者本人のログインは再配信後の検収対象とする。
- 2026-12-19 22:19（JST）の本番は4回目の受付で、通信段階の失敗をD1で確認した。本番の互換日付2026-04-28では `fetch` の `redirect: "error"` が通信前にTypeErrorとなり、同じworkerd実行環境で再現した。`redirect: "manual"` と既存のHTTP成功判定を組み合わせて転送先に認証情報を送らず、ローカルworkerdで確認済みOAuthの実トークン更新HTTP 200・本人照合HTTP 200・指定メール一致と確認済み属性を実測した。各3xxの拒否を回帰テストし、実メールの到着と本人ログインは本番で検収する。根拠は[Cloudflare Request仕様](https://developers.cloudflare.com/workers/runtime-apis/request/)のRedirect handling。

## 2026年12月20日の再確認

独自ドメインはActive、ゾーンはFree。apex・wwwのHTTPS応答は200、wwwの正規URLはapexを指す。管理画面のAI Crawl Controlで主要検索・AI取得のクローラーが許可されていることを確認した。Googlebot・OAI-SearchBotのUAによる公開ページの取得も200。Agent Readinessのスキャンはrobots.txtとsitemap.xmlの形式、およびContent Signalsを検出した。管理者ログインへの303にはnoindex・no-storeが付くことを検収に含める。

Crawler Hintsは有効。12月19日改訂の公式仕様によると、通知には訪問者のリクエスト、キャッシュMISSと200応答、クエリなし、Worker経由でないことが必要で、除外にはHTTPのX-Robots-Tagが必要。公開用の情報のつながりとビルド情報はnoindexヘッダーを付ける。 [Crawler Hints公式仕様](https://developers.cloudflare.com/cache/advanced-configuration/crawler-hints/)

Markdown for Agentsは現行のゾーンFreeでは提供対象外。Search for Agentsは無料枠があるものの超過利用による料金の可能性があるため、費用上限を確実に制御できるまで導入対象から外す。現行HTML、サイトマップ、実際の関連情報と公開検索の観測を優先する。 [Markdown for Agents](https://developers.cloudflare.com/fundamentals/reference/markdown-for-agents/)・[AI Searchの料金](https://developers.cloudflare.com/ai-search/platform/limits-pricing/)
