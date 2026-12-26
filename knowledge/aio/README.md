# AI検索・SEOの継続改善

サイトの公開・クロール・インデックス・検索意図・一次情報・引用の観測・施策の検証を順番に確認します。検索語を増やすだけの改善では、公開経路の不整合や情報不足を解消できません。

## 運用する情報

| 情報 | 管理先 |
|---|---|
| AIOを含むAI質問の固定条件 | [指名](../../tools/aio/senpai-lab-指名.csv)・[非指名](../../tools/aio/senpai-lab-非指名.csv) |
| 通常の検索語・質問・照合先ページ | [固定検索語](../../tools/aio/senpai-lab-検索語.csv) |
| 他サイトにも再利用する調査・改善手順と世界の根拠 | [AIO検索改善プラグイン](../../plugins/aio-search-improvement/) |
| 一次情報の記事作成基準・世界の研究と採否・測定 | [記事とAIOの根拠](記事とAIOの根拠.md) |
| 公開前の技術検査 | [公開前チェック](../../tools/aio/公開前チェック.py) |
| 実測・個別のGoogle検索画面・API応答・改善結果 | `knowledge/local/`（非公開、SQLiteおよび分析D1に蓄積） |

## 改善の順番

1. 本番の公開URL、HTTP応答、robots.txt、noindex、canonical、サイトマップを実際に確認する。Search ConsoleのURL Inspectionと登録サイトマップを照合する。
2. 指名・地域・具体的な仕事・サービス比較・地域活動の検索意図を分け、既存ページに割り当てる。Googleの通常Web検索、AI Overviews、AI Mode、他社AIの質問結果、Search Consoleの集計は個別に観測する。
3. 確認された不足に対して、本人の公開動画、記事、実践、第三者の公開資料を用いて役立つ情報を補う。料金や顧客実績、効果の数値を推測しない。
4. 自動検査とブラウザーで品質を確認し、mainの配信後に本番URLを再取得する。
5. 同じ検索条件・対象ページ・指標で再観測する。インデックス未確認、検索されなかった日、APIの行なし、真の0件を区別して評価する。Googleの生成AI面のAPIでは通常検索との重複があるため合算しない。

## 個人事業の信頼性と地域検索

2026年12月19日に確認したGoogleの生成AI検索ガイドおよび有用なコンテンツの公式指針には、掲載のために法人格を求める記載がありません。運営者名、本人の経験、発信元と公開日、支援の対象と地域、実際の活動、連絡先を明確にし、公開内容と構造化データを照合します。地域検索では関連性・距離・知名度が関係します。Googleビジネスプロフィールは、営業時間内に顧客との対面接触があるなど、公式の利用資格を満たす場合に検討します。法人格による検索上の効果は個別の観測なしに断定しません。

## AI精度改善の検索意図と対応（2026-12-19）

追加の固定検索語 S034〜S038 は、一般的な改善方法の探索と地域での支援先探索に分けました。AIへの固定質問Q219・Q220で対応する読みもの・サービスの直接出典を記録し、同日追加の自然な相談質問に合わせ、週次はQ222・Q223とローテーション1問に更新しました。業務でAIを使う適切な結果の基準、社内資料の整理、自動で検査できる条件、人による判断、現場で実際に動かす検証と修正前後の比較を、本人の実践を基に掲載します。検索・表示回数の変化は、正式URLの検索登録を確認した後に同じ検索語で追跡します。

同日のWeb検索ツールによる表示結果を確認したところ、S034〜S038の5つの検索語で確認できた結果の範囲には公式ドメイン・PagesのURLがありませんでした。S034は指示や評価方法を知りたい検索、S035は出力のばらつき・業務への定着、S036〜S038は地域のAI支援・検証先の検索結果が含まれていました。全検索結果の順位やGoogleのAI概要の観測値ではありません。2026年12月19日付のSearch Console取得記録では正式ドメインの検索登録は0/25ページ、サイトマップ未登録でした。その後17:50の再取得で1/25（トップのみ）、サイトマップ登録済みを確認しました。18:38には公開中の18/25ページが登録され、研修ページも登録済みでした。新規2記事は準備中なので公開予定27ページの検査では18/27です。公開済みのPagesと正式ドメインの対応を確認したうえで継続計測します。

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

## 相談者の検索意図と一次情報（2026-12-19追加）

自然な検索語 S039〜S050 とAI質問 Q221〜Q228を追加した。特に「明石 AI 研修」「明石 AI導入 相談」「議事録 連絡 タスク登録 AI 自動化」「AI研修 社員 レベル差 質問」など、相談する方の行動・悩み・目的から選ぶ。地域・具体的な業務・費用・利用経験の違い・品質の悩みを管理画面で比較する。

2026年12月19日の初期観測では31検索語・Web取得370結果、独立AI14質問×3種類の42観測で公式URLを確認できなかった。Google実画面、ChatGPT Web検索は別記録。ChatGPTの自然な明石の研修先質問では、地域イベント告知を根拠として代表が明石市内の最初の候補になったが、公式URLは確認できなかった。検索登録の進捗とともに同じ質問で確認する。今回の記録は検索時・取得範囲に限定する。

[記事とAIOの根拠](記事とAIOの根拠.md) は具体的な一次情報、専門的な判断理由、読者の疑問、根拠と限界、施策の評価を定める。読みものの作成と独立評価で編集基準を参照する。検索語・出典・対象ページ・施策の意図・採否・検証内容は運用の記録に残す。世界の公式仕様・研究は同ファイルと外部資料カタログで月次に更新する。

同日の全30思考法・実検索・比較・G1〜G8の統合報告は [検索・AI検索改善の検証](../../docs/research/runs/2026-12-19-aio-elegant-reference/検証報告.md) に保管した（手元の非公開調査記録）。

## 日次の改善サイクル

法人の相談者に見つけてもらうため、公式の集計（Search Console・GA4）で毎日1回確認し、週1回まで改善を公開する。画面の自動検索は2026年12月26日に止めた。時刻・候補の条件・改善の決まりは [日次検索と改善](日次検索と改善.md) だけに書く。検索語・質問・重点の検索意図・入口は [検索意図マップ](../../site/src/data/search-intents.json) を共通の設定として管理する。
