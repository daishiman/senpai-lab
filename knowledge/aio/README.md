# AI検索・SEOの継続改善

サイトの公開・クロール・インデックス・検索意図・一次情報・引用の観測・施策の検証を順番に確認します。検索語を増やすだけの改善では、公開経路の不整合や情報不足を解消できません。

## 運用する情報

| 情報 | 管理先 |
|---|---|
| AIOを含むAI質問の固定条件 | [指名](../../tools/aio/senpai-lab-指名.csv)・[非指名](../../tools/aio/senpai-lab-非指名.csv) |
| 通常の検索語・質問・照合先ページ | [固定検索語](../../tools/aio/senpai-lab-検索語.csv) |
| 他サイトにも再利用する調査・改善手順と世界の根拠 | [AIO検索改善プラグイン](../../plugins/aio-search-improvement/) |
| 公開前の技術検査 | [公開前チェック](../../tools/aio/公開前チェック.py) |
| 実測・個別のGoogle検索画面・API応答・改善結果 | `knowledge/local/`（非公開、SQLiteおよび分析D1に蓄積） |

## 改善の順番

1. 本番の公開URL、HTTP応答、robots.txt、noindex、canonical、サイトマップを実際に確認する。Search ConsoleのURL Inspectionと登録サイトマップを照合する。
2. 指名・地域・具体的な仕事・サービス比較・地域活動の検索意図を分け、既存ページに割り当てる。Googleの通常Web検索、AI Overviews、AI Mode、他社AIの質問結果、Search Consoleの集計は個別に観測する。
3. 確認された不足に対して、本人の公開動画、記事、実践、第三者の公開資料を用いて役立つ情報を補う。料金や顧客実績、効果の数値を推測しない。
4. 自動検査とブラウザーで品質を確認し、mainの配信後に本番URLを再取得する。
5. 同じ検索条件・対象ページ・指標で再観測する。インデックス未確認、検索されなかった日、APIの行なし、真の0件を区別して評価する。Googleの生成AI面のAPIでは通常検索との重複があるため合算しない。

## サービス名・業務課題からの発見を優先する

| 優先する検索意図 | 代表ページ | 判断材料 |
|---|---|---|
| AI業務自動化支援・会議終了や定刻を起点とした議事録・日報、連絡、タスク・予定登録、リマインドまでの自動化 | `/services/workflows/` | 対象業務、資料・手順・承認・連絡・次の作業・結果確認、契約条件、公開した自身の実践 |
| AIの精度を上げる方法、回答の誤り・ばらつき、既存のAIの品質改善を相談したい | `/articles/review-an-ai-workflow/`（方法の情報）・`/services/workflows/`（地域の支援先） | 参照元、目的・仕上がりの基準、指示、実際の資料と例外での評価、操作の安全性、手直し・時間・費用、修正前後の比較 |
| 明石のAI導入・業務改善、二重入力や報告書の課題 | `/services/ai-adoption/` | 現状確認、小さな試行、所要時間や記入漏れの比較、地域での相談会告知 |
| 法人向けAI研修・Claude Codeの実務相談 | `/services/training/` | 対象者、業務を題材にした学習、時間・料金、本人による開催後の記録と地域メディアの告知 |

検索語が表す困りごとに対応するサービスを、冒頭の見出しと説明に明示します。具体的な業務の想定例、実際の取り組み、外部公開資料を内容と照合し、告知・実施報告・第三者評価を区別します。既存料金の目安は正本データから表示します。公開・検索登録を確認した後、非指名の3サービスを週次で定点観測し、Googleの実際のAI概要で対象ページの出典、冒頭の候補紹介、表示された先頭出典を別に確認します。取得不能・未観測・部分観測を区別する記録方法は [観測手順](../../tools/aio/使い方.md) を参照します。

## 個人事業の信頼性と地域検索

2026年12月19日に確認したGoogleの生成AI検索ガイドおよび有用なコンテンツの公式指針には、掲載のために法人格を求める記載がありません。運営者名、本人の経験、発信元と公開日、支援の対象と地域、実際の活動、連絡先を明確にし、公開内容と構造化データを照合します。地域検索では関連性・距離・知名度が関係します。Googleビジネスプロフィールは、営業時間内に顧客との対面接触があるなど、公式の利用資格を満たす場合に検討します。法人格による検索上の効果は個別の観測なしに断定しません。

## AI精度改善の検索意図と対応（2026-12-19）

追加の固定検索語 S034〜S038 は、一般的な改善方法の探索と地域での支援先探索に分けました。AIへの固定質問Q219・Q220で対応する読みもの・サービスの直接出典を記録し、既存3問の週次観測は維持します。業務でAIを使う適切な結果の基準、社内資料の整理、自動で検査できる条件、人による判断、現場で実際に動かす検証と修正前後の比較を、本人の実践を基に掲載します。検索・表示回数の変化は、正式URLの検索登録を確認した後に同じ検索語で追跡します。

同日のWeb検索ツールによる表示結果を確認したところ、S034〜S038の5つの検索語で確認できた結果の範囲には公式ドメイン・PagesのURLがありませんでした。S034は指示や評価方法を知りたい検索、S035は出力のばらつき・業務への定着、S036〜S038は地域のAI支援・検証先の検索結果が含まれていました。全検索結果の順位やGoogleのAI概要の観測値ではありません。2026年12月19日付のSearch Console取得記録では正式ドメインの検索登録は0/25ページ、サイトマップ未登録でした。公開済みのPagesと正式ドメインの対応を確認したうえで継続計測します。

[本人の評価設計の実践（2026-07-04）](https://note.com/ishida_man/n/na919df9a154b) と [評価工程を見直した実践（2026-08-27）](https://note.com/ishida_man/n/n7fa18bdf7158) を公開説明の根拠としました。実務に即した評価項目・例外事例・継続的な検証は [OpenAI公式の評価方法](https://developers.openai.com/api/docs/guides/evaluation-best-practices) も確認しました。実際のAI回答の精度や検索上の順位は、対象業務・検索条件ごとの観測結果から判断します。

## 主な根拠

- [Google生成AI検索の最適化ガイド](https://developers.google.com/search/docs/fundamentals/ai-optimization-guide)（2026年12月改訂）
- [Search Console AI・プラットフォームのAPI更新](https://developers.google.com/search/blog/2026/12/search-console-api-ai-platforms)（2026年12月9日）
- [Google Search Essentials](https://developers.google.com/search/docs/essentials)
- [Googleの有用なコンテンツの指針](https://developers.google.com/search/docs/fundamentals/creating-helpful-content)
- [Googleビジネスプロフィールの利用資格](https://support.google.com/business/answer/13763036)
- [Googleビジネスプロフィールの地域検索](https://support.google.com/business/answer/2911778)
- [OpenAIクローラーの公式仕様](https://developers.openai.com/api/docs/bots)
- [Bing Webmaster Tools AI Performance](https://www.bing.com/webmasters/help/ai-performance-9f8e7d6c)
- [Perplexity公式クローラー](https://docs.perplexity.ai/docs/resources/perplexity-crawlers)
- [Cloudflare AIクローラーアクセス制御](https://developers.cloudflare.com/bots/additional-configurations/block-ai-bots/)
- [GEO: Generative Engine Optimization（KDD 2024）](https://arxiv.org/abs/2311.09735)（実験研究の知見。現在の各検索製品や自社での同等の効果は再計測が必要）

検索エンジン公式仕様は技術要件・測定の正本として扱います。研究論文は改善仮説の根拠、個社の実測は変更の適否を判断する証拠として扱います。
