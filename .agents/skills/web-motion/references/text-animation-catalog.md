# テキストアニメーションの選定カタログ

2026年12月20日に確認した8件のGitHubと代表的な演出。サイトの目的、利用者、文言、実行環境に合わせて選び、実装時点の依存関係・ライセンスを一次資料で再確認する。

## 選定の手順

1. 画面ごとに、訴求・理解・探索・比較・精読・操作・実演のどれを促すかを明確にする。動きが何を伝えるかを一文にし、使う位置と静的にする位置を記録する。
2. 目的に関連する演出を下表から選ぶ。日本語は空白で単語分割せず、既存の文節・意味単位・明示的な行を活かす。1文字単位が必要な場合は書記素クラスタ、禁則、アクセシビリティを検証する。
3. 既存のCSS、Web Animations API、Motion等で実現できるか確認し、必要な場合はライブラリを導入する。特にReact専用コンポーネントを静的サイトで使う場合のランタイム依存を評価する。直接転用するコードの利用条件・著作権表示を確認する。
4. 短い入場、一度だけのスクロール到達、意味のある状態更新を共通コンポーネントの方式として提供する。静的表示も選択できるようにする。時間・距離・イージング・軽減・一度だけの制御を共通CSS/処理に集約する。
5. 原文、意味、読み順、見出し階層、選択・コピー、リンク、改行、操作を保持する。重要情報を隠さず、低速・JS無効・軽減設定でも利用できることを実画面で確認する。

## 一次情報から選ぶ

| 提供元 | アニメーション・特徴 | 有効な用途・注意点 | 依存・ライセンス（確認日時点） |
|---|---|---|---|
| [Typed.js](https://github.com/mattboldt/typed.js) | 入力・消去・カーソル。[静的HTMLからの入力](https://github.com/mattboldt/typed.js#strings-from-static-html-seo-friendly) | 入力・ターミナル・AI指示の実演。固定された重要な説明や操作ラベルには不向き。 | ブラウザー向けJS。[GPL-3.0または有償商用](https://github.com/mattboldt/typed.js#licensing) |
| [Splitting](https://github.com/shshaw/Splitting) | [文字・単語・行への分割とCSS変数](https://splitting.js.org/guide.html) | 意味の流れを伝える時間差、文字ごとの演出。日本語の単語やリンクの分割を注意して設計。 | JSマイクロライブラリ、[MIT](https://github.com/shshaw/Splitting/blob/master/LICENSE.md) |
| [Cult UI](https://github.com/nolly-studio/cult-ui) | [Text Animate](https://www.cult-ui.com/docs/components/text-animate) のcalmInUp、fadeInUp、rollIn等 | 穏やかな入場は閲覧の入口、強い回転などはイベント・キャンペーンの演出。 | React、Tailwind、Motion、shadcn/ui。[MIT](https://github.com/nolly-studio/cult-ui/blob/main/LICENSE.md) |
| [Animate UI](https://github.com/imskyleen/animate-ui) | [Splitting Text](https://animate-ui.com/docs/primitives/animate-ui/splitting-text)、[Highlight Text](https://animate-ui.com/docs/primitives/animate-ui/highlight-text) | 意味ごとの入場、文字を読める状態にしたままの背景強調。長い時間と大移動のプリセットは用途に合わせて抑える。 | React・Vue版、Motion等、[MIT + Commons Clause](https://github.com/imskyleen/animate-ui/blob/main/LICENSE.md) |
| [Motion Primitives](https://github.com/ibelick/motion-primitives) | [Text Effect](https://motion-primitives.com/docs/text-effect)、[Text Morph](https://github.com/ibelick/motion-primitives/blob/main/app/docs/text-morph/page.mdx) | 意味単位のフェード・スライド・ぼかし、実際の状態更新時の文字切替。 | React、Motion、Tailwind。[MIT](https://github.com/ibelick/motion-primitives/blob/main/LICENCE.md) |
| [Magic UI](https://github.com/magicuidesign/magicui) | [Text Animate](https://magicui.design/docs/components/text-animate)、[Text Reveal](https://magicui.design/docs/components/text-reveal)、[Word Rotate](https://magicui.design/docs/components/word-rotate) | 短い訴求の入場、到達時に一度だけの演出、多案の紹介。重要情報をスクロール量・切替時間に依存させない。 | React、Motion、Tailwind。[MIT](https://github.com/magicuidesign/magicui/blob/main/LICENSE.md) |
| [React Bits](https://github.com/DavidHDev/react-bits) | [Split Text](https://reactbits.dev/text-animations/split-text)、[Blur Text](https://reactbits.dev/text-animations/blur-text)、[Scroll Reveal](https://reactbits.dev/text-animations/scroll-reveal) | 訴求やイベントの印象づけ、焦点が合うような入場、物語に沿ったスクロール演出。文字の鮮明さを優先する。 | React、MotionまたはGSAP・関連プラグイン等。[MIT + Commons Clause](https://github.com/DavidHDev/react-bits/blob/main/LICENSE.md) |
| [GSAP](https://github.com/greensock/GSAP) | [SplitText](https://gsap.com/docs/v3/Plugins/SplitText/)、[ScrollTrigger](https://gsap.com/docs/v3/Plugins/ScrollTrigger/) | 複数要素の連動・緻密なタイムライン・視覚的ストーリーテリング。文字分割時のARIA、入れ子のリンク、非空白区切り言語、幅・フォント変化に注意。 | JS。独自の[無償ライセンス](https://gsap.com/community/standard-license/)（適用する配布形態を確認）。 |

## モーション方式と使い分け

| 方式 | 代表的な使い場所 | 適用を控える場所 |
|---|---|---|
| 意味単位の時間差入場 | トップの2区切りの価値提案、サービス紹介の短い見出し | 本文、CTA、長い列挙、比較項目、利用条件 |
| 1見出しの穏やかな入場 | 初めてサービス・活動のページを訪れたとき | 規約、相談・フォーム、検索結果、精読ページなど目的が明確なページ |
| 一度だけの到達時入場 | スクロール途中の新しい論点・ストーリーの入口 | 価格・数値・説明本文、密な一覧、連続した小見出し |
| 背景・下線の出現 | 意味のある強調や状態更新 | 重要な文字を覆う装飾、強調箇所の乱立 |
| 入力・消去・回転・タイムライン | 入力過程や変化自体を説明するデモ、演出が主目的の特設ページ | 常時必要な説明、アクセスや操作の導線 |

### 再利用の実装例

冒頭見出しを意味単位で2つに分けるなら、元のH1の中に文字を保持したまま子要素を置き、CSSで短く順に入場させる。再利用部品のAPI例は `MotionHeading(as, motion, children)` としてH1に `arrive` / `stagger`、H2に `reveal` を選択し、未指定は静的。命名・タグ・対象をサイトの設計に合わせる。例としてSenpAI Labでは2つの意味単位、各240ms、2つ目60ms（総300ms）、文字の濃さと鮮明さを保つ6pxの上方向移動とした。スクロール入場は見出し自体が画面内に入った時だけ発火し、初期画面・再スクロール・固定ヘッダー・軽減中・モーダル中を考慮する。

CSS/JSの統合では [共通モーションの移植と使い方](usage.md) の実装・軽減・操作フィードバックを参照する。HTMLを初期状態から隠す指定、全見出しへの一律セレクタ、文字の重複、空白での日本語分割、画面外のタイムライン常時実行を避ける。`prefers-reduced-motion` が途中で変化したら実行中の演出を終了し、解除だけで既読要素が再演出されないことを確認する。

## 検収の観点

- 対象のページと要素・使用理由・見送った候補を記録する。実際のDOMで意図した要素だけに演出が適用されている。
- 通常と軽減、途中切替、JS無効、スマートフォン・広い画面、長い日本語、読み込みの遅延、アンカー移動で意味・可読性・操作を保持する。
- 変更前後の原文・階層・導線を比較し、実際のアニメーション開始時刻と終了状態を調べる。スクロール後にだけ必要な処理を取得する場合はネットワークで照合する。
- 同じ種類の演出は共通部品で再利用でき、追加画面の既定は装飾なし。速度や方式がプロジェクトごとに独立調整できる。公開・導入前に対象ライブラリの利用条件を確認する。

各URLは2026年12月20日の調査をもとに記録した。個々のライブラリをそのまま組み込む場合の検証・ライセンス判断は導入する版に対して行う。
