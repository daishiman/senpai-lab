# テキストアニメーションの選定ナレッジ

2026年12月20日調査。指定された8件の短縮URLを展開し、GitHubの既定ブランチ、公式ドキュメント、主要なコンポーネントのソースおよびライセンスを確認した。下記の適用判断は、地域の事業者が業務改善支援を理解し、安心して相談できるSenpAI Labのホームページを基準とする。

## 1. 一次情報と実装候補

| 提供元・指定URL | 演出と技術要件 | 向いている使い方・採用判断 | ライセンス（調査日現在） |
|---|---|---|---|
| [Typed.js](https://github.com/mattboldt/typed.js)・[指定URL](https://t.co/YCrsclABGB) | 文字の入力・消去・繰り返し・カーソル。ブラウザー向けJavaScript。`stringsElement` で静的HTMLの文字列を読み取れる。[使用方法](https://github.com/mattboldt/typed.js#strings-from-static-html-seo-friendly) | AIへの入力やターミナルの操作例など、入力過程そのものが説明対象のデモに有効。サービス名・訴求文・相談リンクは到着時から全文を読める必要があるため、今回のHPへの導入は見送る。 | 現行READMEはGPL-3.0と有償の単一／無制限商用ライセンスを案内。[ライセンス選択](https://github.com/mattboldt/typed.js#licensing) |
| [Splitting](https://github.com/shshaw/Splitting)・[指定URL](https://t.co/TrlK79KUTp) | `words`、`chars`、`lines` 等に分割しCSS変数で順番を指定。DOMを操作するJavaScript、実行時依存なし。演出はCSS等で実装。[公式ガイド](https://splitting.js.org/guide.html) | 短い見出しの意味単位に時間差を付ける考え方を参照。日本語の文節や既存の改行位置を維持するため、Astroの既存マークアップを単位に演出する。1文字ごとの再分割やDOM書換えは今回のHPでは避ける。 | [MIT](https://github.com/shshaw/Splitting/blob/master/LICENSE.md) |
| [Cult UI](https://github.com/nolly-studio/cult-ui)・[指定URL](https://t.co/kqlSLAxIm4) | `TextAnimate` は `fadeInUp`、`calmInUp`、`rollIn`、`whipInUp` 等を持つ。React、Motion、shadcn/ui、Tailwind CSSベース。[Text Animate](https://www.cult-ui.com/docs/components/text-animate)、[ソース](https://github.com/nolly-studio/cult-ui/blob/main/apps/www/registry/default/ui/text-animate.tsx) | 落ち着いた上方向の入場を訴求見出しに使える。弾む・回転・大きく振れる演出や[Text GIF](https://www.cult-ui.com/docs/components/text-gif)はイベント告知などの表現に適する。今回の本文・相談・規約は静的表示とし、部品の直接導入は不要。 | [MIT](https://github.com/nolly-studio/cult-ui/blob/main/LICENSE.md) |
| [Animate UI](https://github.com/imskyleen/animate-ui)・[指定URL](https://t.co/aEdAPZLiuu) | `SplittingText` は文字・単語・行の時間差入場、`HighlightText` は背景の横方向の展開。React版／Vue版がありMotion等を使用。[Splitting Text](https://animate-ui.com/docs/primitives/animate-ui/splitting-text)、[Highlight Text](https://animate-ui.com/docs/primitives/animate-ui/highlight-text) | 見出しを順に見せる方法と、文字を常に読める下線・背景の強調を参照。分割演出の標準設定は0.7秒・横150px移動、強調は2秒なので、業務支援HPには短く小さく調整する。運営方針や注意事項の意味を演出に依存させない。 | [MIT + Commons Clause](https://github.com/imskyleen/animate-ui/blob/main/LICENSE.md)。用途に応じ部品自体の販売・再配布制限を確認。 |
| [Motion Primitives](https://github.com/ibelick/motion-primitives)・[指定URL](https://t.co/NWKF4AaJNc) | `TextEffect` は文字・単語・行を単位とするプリセット／任意の変化と速度設定。`TextMorph` は共通文字を利用してテキストを切り替える。React、Motion、Tailwind CSS。[Text Effect](https://motion-primitives.com/docs/text-effect)、[Text Effect原典](https://github.com/ibelick/motion-primitives/blob/main/app/docs/text-effect/page.mdx)、[Text Morph原典](https://github.com/ibelick/motion-primitives/blob/main/app/docs/text-morph/page.mdx) | 意味単位で静かに現れる見出しに好適。切替演出は表示内容が実際に変わるUIの候補に残す。今回の固定された見出しや相談ボタンの文言は切り替えない。 | [MIT](https://github.com/ibelick/motion-primitives/blob/main/LICENCE.md) |
| [Magic UI](https://github.com/magicuidesign/magicui)・[指定URL](https://t.co/qYhy8WzsdG) | `TextAnimate` は全体・単語・文字・行単位のFade／Slide／Blur等、表示開始・一度だけの再生・ARIAラベルを設定可能。React、Motion、Tailwind CSS。[Text Animate](https://magicui.design/docs/components/text-animate)、[Text Reveal](https://magicui.design/docs/components/text-reveal)、[Word Rotate](https://magicui.design/docs/components/word-rotate) | `slideUp` と `fadeIn` を短い訴求や主要見出しに応用する候補。スクロール距離による読み取り制限や単語の繰り返し切替は、正確に比較・理解したいサービス説明に適さない。 | [MIT](https://github.com/magicuidesign/magicui/blob/main/LICENSE.md) |
| [React Bits](https://github.com/DavidHDev/react-bits)・[指定URL](https://t.co/vd6UFhJSxY) | `Split Text` は文字等の時間差入場、`Blur Text` は焦点が合うような演出、`Scroll Reveal` はスクロール連動。React必須。前者はGSAP／SplitText／ScrollTrigger／@gsap/react、Blur TextはMotion、Scroll RevealはGSAP／ScrollTriggerを使用。[Split Text](https://reactbits.dev/text-animations/split-text)、[Blur Text](https://reactbits.dev/text-animations/blur-text)、[Scroll Reveal](https://reactbits.dev/text-animations/scroll-reveal)、[ソース一覧](https://github.com/DavidHDev/react-bits/tree/main/src/ts-default/TextAnimations) | Revealの考え方を短い見出しに応用する候補。ぼかし・グリッチ・文字シャッフルは実演やイベントの短い装飾に限定すると効果が明確。今回の閲覧中心のサイトでは可読性と描画負荷を優先し、直接採用は見送る。 | [MIT + Commons Clause](https://github.com/DavidHDev/react-bits/blob/main/LICENSE.md)。部品自体の販売・再配布等は移植版を含め制限あり。 |
| [GSAP](https://github.com/greensock/GSAP)・[指定URL](https://t.co/tYpu4Kql8K) | `SplitText` のマスク・行や文字の分割・レスポンシブ再分割・ARIA支援、`ScrollTrigger` のスクロール連動、タイムラインによる同期。フレームワーク非依存のJS＋必要なプラグイン。[SplitText](https://gsap.com/docs/v3/Plugins/SplitText/)、[ScrollTrigger](https://gsap.com/docs/v3/Plugins/ScrollTrigger/) | 複雑なストーリー型LPで、画像・文字・背景などを同期する必要があるときの候補。今回の短い見出し演出は既存CSS・Motion miniで表現可能。GSAP公式説明にあるフォントロード・サイズ変化・リンク等の入れ子要素への配慮は実装点検に活かす。 | [独自Standard License](https://gsap.com/community/standard-license/)。通常の商用サイト利用は無料。Webflowのビジュアルアニメーション構築機能と競合する用途等を制限。 |

調査したリポジトリの状態を追跡できるよう、既定ブランチのコミットを記録する。[Typed.js](https://github.com/mattboldt/typed.js/commit/b2d6a7d9af6d9cd39830701f6b6a7cd98a37e13f)、[Splitting](https://github.com/shshaw/Splitting/commit/d5a8fd0137e90770ae10d2e0e874a4a101161544)、[Cult UI](https://github.com/nolly-studio/cult-ui/commit/d71b1428b811c2779d46ea41b7ef8c9f9c9991c2)、[Animate UI](https://github.com/imskyleen/animate-ui/commit/bb02a8258a0d50908c940b9d2cf17ef89ce3400b)、[Motion Primitives](https://github.com/ibelick/motion-primitives/commit/120f64f6ca60348e251f929e9c81f11ccbe45eda)、[Magic UI](https://github.com/magicuidesign/magicui/commit/53fb253d746927af033138e4e8b64a2f1b52151c)、[React Bits](https://github.com/DavidHDev/react-bits/commit/283ef4333d9a0d4cf8a7a22a45529cd14f266692)、[GSAP](https://github.com/greensock/GSAP/commit/5e6c35ff8eedea12d4f229129def635277d8b0f2)。

## 2. 演出と閲覧目的から選ぶ

| 読み手の目的・画面の役割 | 有力なパターン | 選定理由・注意 |
|---|---|---|
| 初めて事業の考え方を知る | 意味単位の時間差入場（Splitting、Motion Primitives、Magic UI、Animate UI） | 最初の訴求の流れが伝わる。短い見出しの語順を保ち、全文はHTMLに常時置く。 |
| 支援・活動の内容を順に理解する | 短い上方向の入場や強調線（Cult UI、Magic UI、Motion Primitives、Animate UI） | 見出しや区切りに視線を導き、下の内容へつなぐ。既存の区切りや写真切替と同時に強い動きを加えることは避ける。 |
| 記事・FAQ・条件・規約・相談内容を読む | 始めから読める静的な文字、利用者の操作に対応する開閉や状態変化 | 読みやすさ、比較や確認の速さ、問い合わせ操作に集中できる。 |
| 入力やAI動作を実演する | 入力・文字切替（Typed.js、Motion Primitives、Magic UI） | 文字変化そのものがデモの意味になる。固定の見出しへ転用すると全文理解が遅れる。 |
| 作品・イベントなどの世界観を表現する | Blur、Glitch、GIF、文字シャッフル、同期タイムライン（React Bits、Cult UI、GSAP） | 演出が目的に直結する短いセクションに適する。実測で視認性と処理負担を確認する。 |

## 3. SenpAI Labでの実装方針

既存のAstro静的サイト、BudouXを使った日本語の文節処理、CSSと遅延読み込みのMotion miniを活かす。現行の技術設計と実装は [モーションCSS](../site/src/styles/motion.css)、[スクロール処理](../site/src/lib/site-motion.ts)、[文節コンポーネント](../site/src/components/PhraseText.astro)、[文節処理](../site/src/lib/phrase-text.ts) を参照する。

- 採用優先度が高いのは、意味のあるまとまりに時間差を付けて現れる演出と、区切りを知らせる軽いフェード／移動。既存CSS・Motion miniで表現できる範囲から選ぶ。
- 追加ライブラリを導入する判断は、既存の表現能力、ブラウザーの描画負担、React等の追加依存、アクセシビリティ対応、配布条件を比較して行う。
- 初期表示をCSSまたはJavaScriptの成功に依存させない。見出しや本文の意味、読み順、リンク、選択・コピー、検索向けのテキストを保持する。
- 英語の空白区切りによる単語分割は日本語の文節と一致しない。現在の文節・見出しの明示区切りを使う。フォントの読み込みや幅の変化があっても意味のまとまりと行の自然な折り返しを維持する。
- 見出しの装飾は、短い距離・短い時間・一度の演出を基本とする。本文・価格・数値の意味・規約・質問・相談窓口などの理解や操作を遅らせない。
- `prefers-reduced-motion` 有効時は最初から最終状態にする。途中の切替、アンカー移動、再訪、JS無効、狭幅でも情報を保つ。分割・スクロール演出の実装で重要な観点は[GSAPのSplitText解説](https://gsap.com/docs/v3/Plugins/SplitText/)および[Animate UIのSplitting Text](https://animate-ui.com/docs/primitives/animate-ui/splitting-text)も参照する。

## 4. 次回の採用・検証手順

1. 何を伝えるための動きか、どのページのどの要素を動かすと理解・操作につながるかを先に決める。
2. 演出と意味の単位を選ぶ。原文、既存の読み順、文字サイズ、改行、フォントとレスポンシブ条件を確認する。
3. 一次資料の最新仕様と、実際に利用するリビジョン・配布形態のライセンスおよび依存を再確認する。MIT等のコードを実際に複製するときは必要な著作権表示・許諾文を保持する。
4. 実機で静止時と動作中を比較する。モバイル／PC、モーション軽減／通常、JS有効／無効、ページ内リンク、キーボード、遅い回線・フォント読み込み、長い日本語見出しなどの条件を含める。
5. 変更前後の挙動・読みやすさ・表示負担、採用理由と見送った演出を記録し、次回の見直しに活かす。利用可能なサイトの [ブラウザー検査](../tools/site-quality/ブラウザー点検.py) と [アニメーション検査](../tools/site-quality/アニメーション点検.py) を利用する。

確認範囲は8件のリンク展開、現行リポジトリとREADME・ライセンス表記、表に記載した代表的なコンポーネントのドキュメント・該当ソースの確認まで。個別ライブラリのインストール、全コンポーネントの動作実験、ライセンスの法的判断、サイトへの導入後の実測値はこの資料の調査範囲外。実装の採用判定はサイトの実物に照らした検証結果に基づく。
