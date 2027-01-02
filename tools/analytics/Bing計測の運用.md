# Bing Webmaster Toolsの公式計測

自社サイト `https://senpai-lab.com` のBingでの検索表示・クリックとAI検索での引用を確認する。公式データ・停止前のAI回答・アクセス解析・顧客の認知経路は別の母集団として扱う。

## 登録と確認

- 業務アカウントのBing Webmaster Toolsで、自社サイトのみを対象にする。[サイト追加と所有権確認](https://www.bing.com/webmasters/help/add-and-verify-site-12184f8b)。Google Search Consoleから取り込む場合は、選択した自社のプロパティのみ取り込み、所有権とサイトマップ `https://senpai-lab.com/sitemap.xml` の登録状況を実画面で確認する。
- 公式APIはOAuth読み取り権限が利用できる場合に優先する。APIキーを使う場合は、利用者単位のキーなので既存キーを再生成・削除しない。キーを `~/.senpai-lab/bing-webmaster-api-key` に保存する場合はファイルを非公開にし、権限を0600にする。外部の操作やレポートへキー値を送らない。[Bing Webmaster APIの認証](https://learn.microsoft.com/bingwebmaster/getting-access)
- `python3 tools/analytics/bing_webmaster.py refresh` で自社の登録、サイトマップ、表示・クリックの時系列とページの発見状況を読み取る。認証がない場合には未接続を記録し、確認済みデータや過去の原本を削除しない。
- 日次計測では公開サイトマップの各ページを `GetUrlInfo` で1秒ずつ間隔をあけて確認する。日本時間で1日60回まで。上限や通信失敗で止まったら、残りは「取得できず」とし、前回の結果と確認日を残す。次の実行は続きから始め、当日確認できたページは飛ばす。
- [発見日・最終クロール日](https://learn.microsoft.com/en-us/dotnet/api/microsoft.bing.webmaster.api.interfaces.urlinfo?view=bing-webmaster-dotnet)の西暦1年は記録なし。`HttpStatus` やサイズの0では判断しない。検索結果に出るかはこの記録だけでは分からない。未発見のページは「次の施策」でまとめて、サイトマップとIndexNowの受付状況を確かめる。

## 公式指標とデータの違い

| データ | 把握できる内容 | 記録の単位 |
|---|---|---|
| Bing公式Webmaster API `GetRankAndTrafficStats` | 2023年3月以降のWeb、Chat、News、Images、Videos、Knowledge Panel等の合計 | 観測済み日別のクリック数、表示回数、日数。`scope=all_verticals` |
| BingのUIでWeb検索単独の集計が確認できる場合 | 画面で実際に選択したWeb検索の結果 | 選択期間・範囲を記録。`scope=web` |
| Bing AI Performance | Microsoft Copilot、Bingの生成AI面等での引用、被引用ページ、grounding queries、テーマ | API検索実績とは別に期間・指標を記録 |

公式のAI Performanceは集約・サンプリングされた引用活動のデータで、全回答のログやクリック数、推奨数ではない。Grounding Queriesは集約した検索用の語句であり、利用者のプロンプト全文を表さない。引用が少ない場合にはデータが表示されないこともあり、取得行がない時は未取得と扱う。[API検索集計の範囲](https://learn.microsoft.com/en-us/dotnet/api/microsoft.bing.webmaster.api.interfaces.iwebmasterapi.getrankandtrafficstats)・[AI Performance公式仕様](https://www.bing.com/webmasters/help/ai-performance-9f8e7d6c)

## AI PerformanceのCSV

公開文書にAI Performance専用のAPIが確認できない場合、公式UIのエクスポートを使用する。UIで選択した対象・期間とCSVの列名を確認してから取り込む。列名は実際にダウンロードしたCSVに合わせる。

```sh
python3 tools/analytics/bing_webmaster.py import-ai-csv \
  --kind time_series --file /非公開パス/official.csv \
  --start 2026-12-01 --end 2026-12-20 \
  --label-column '実際の日付列名' --citation-column '実際の自社引用数列名'
```

`--kind` は `time_series`（日別）、`pages`（ページ別）、`grounding_queries`（検索語句別）、`topics`（テーマ別）から選ぶ。テーマの全サイト引用数と自社引用数を混同しない。異なる期間・次元の値を合算せず、ページ別や検索語句別の合計を全体の引用数にしない。原CSVのSHA-256、取得期間、実際に取得した内容を非公開で保全する。

画面での確認しかできない場合には `record-ui --file` で、実際に確認した登録・サイトマップ・画面上の指標を記録する。未取得の数値は `null` として残す。AI Performanceは画面の確認記録かCSV取り込みの7日後に本人が公式画面で確認する。集計が表示されないときも `ai_performance` の状態を `unavailable` として記録する。

## 保存と再確認

- `knowledge/local/bing-webmaster/latest.json` は現在の確認結果。`snapshots/` に時点別の結果、`exports/` に公式CSV原本を保存する。管理画面には集計結果と公開ページごとの確認結果を渡す。資格情報および他サイトの登録情報は保存しない。
- CloudflareのCrawler HintsはIndexNowへの更新候補通知を支援する。キャッシュMISS・HTTP 200・クエリなし・Worker非経由・noindexヘッダーなしの条件が必要で、通知だけでインデックス登録を保証するものではない。現在の公開HTML・サイトマップ・所有権確認を優先する。[Crawler Hints公式仕様](https://developers.cloudflare.com/cache/advanced-configuration/crawler-hints/)
