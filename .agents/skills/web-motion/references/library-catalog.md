# アニメーション選定カタログ

2026年12月20日確認。指定短縮URL11件を展開し、リンク先の公式リポジトリ、README、取得した基準コミットとライセンスファイルを照合した。以下は自社サイト（地域の事業者にAI業務改善を説明して相談につなぐサイト）での判断と、別のサイトで使う際の条件。

| 指定URL・公式リポジトリ | 得意な領域・利用環境 | 選定条件・今回の判断 | ライセンス確認先 |
|---|---|---|---|
| [指定1](https://t.co/E9rPUC78M8)・[Lume](https://github.com/lume/lume) | HTMLカスタム要素、CSS3D/WebGLによる2D/3Dシーン | 製品を回転して確認する、空間関係を説明する場合。今回は写真と文章で十分。 | [MIT](https://github.com/lume/lume/blob/6336e365f1c02af6316017bcd6d7f79bd2efe13b/LICENSE) |
| [指定2](https://t.co/4ApKhGxTML)・[TweenJS](https://github.com/CreateJS/TweenJS) | JavaScriptオブジェクトの数値補間、イージング、CreateJS連携 | Canvas/CreateJSの既存制作物や任意値の補間。今回のDOM演出はMotionと機能が重なる。 | [MIT](https://github.com/CreateJS/TweenJS/blob/6df2b9ce7e68d3d824cc490b67cab2bc3204810a/LICENSE.txt) |
| [指定3](https://t.co/PJ8wvAF5dN)・[Konva](https://github.com/konvajs/konva) | Canvasのシーン管理、イベント、ドラッグ、変形、描画・アニメーション。Vanilla JSや各フレームワーク | 編集可能な図、ホワイトボード、ドラッグ式シミュレーション。読むだけの図はHTMLや静止画で成立する。 | [MIT](https://github.com/konvajs/konva/blob/46b890fea10a92e3d91a51bba346d7b35cc5580c/LICENSE) |
| [指定4](https://t.co/FvcOdfPxrs)・[Two.js](https://github.com/jonobr1/two.js) | SVG、Canvas、WebGLの2D図形・シーン | 図形の関係、データの流れ、ベクターによる説明に有効。今回の業務フローはHTMLの番号・線を共通化する。 | [MIT](https://github.com/jonobr1/two.js/blob/47dc4f43974fc439a5f74bb800362a17bd5779e4/LICENSE) |
| [指定5](https://t.co/EuTA3jQLy1)・[Manim Community](https://github.com/ManimCommunity/manim) | Pythonで数式・図形・数学的関係を映像化し、事前レンダリング | 教材、数理・データの説明動画。制作環境を分け、必要なときに完成動画を埋め込む。 | [MIT](https://github.com/ManimCommunity/manim/blob/637c86fd63af247eee6adde55fb9280a8e2ac422/LICENSE) |
| [指定6](https://t.co/RbVmcxLV0G)・[Motion Canvas](https://github.com/motion-canvas/motion-canvas) | TypeScriptと2D描画、タイムライン、編集UI、ブラウザー用プレイヤー | AIが入力・処理・承認・共有する仕組みなどの解説映像。まず事前出力を候補にし、必要ならプレイヤーを選ぶ。今回のHPは実行時ライブラリを追加しない。 | [MIT](https://github.com/motion-canvas/motion-canvas/blob/7b91435c301d530351dcf5ebb91dd139c002e405/LICENSE) |
| [指定7](https://t.co/6PMC63fcfU)・[Anime.js](https://github.com/juliangarnier/anime) | CSS、HTML、SVGなどのJavaScriptアニメーション、時間差、同期、複数値の演出 | SVGパスや複数の図形の同期など、既存Motionで不足する演出を比較するときの候補。今回の短い見出し・操作はMotion miniとCSSで賄える。 | [MIT](https://github.com/juliangarnier/anime/blob/271ec6787976305647d63cb4d406a8b3ca4fe447/LICENSE.md) |
| [指定8](https://t.co/fAOoLjpBSN)・[Lottie Web](https://github.com/airbnb/lottie-web) | After Effectsから書き出したJSONアニメーションをSVG/Canvas/HTMLで再生 | 権利確認済みのベクター素材がある場合の成功アイコンや説明図など。意味のある静止代替、停止、遅延ロードを設計する。今回の操作には既存CSSで足りる。 | [MIT（プレイヤー）](https://github.com/airbnb/lottie-web/blob/bede03d25d232826e0c9dca1733d542d8a7754fb/LICENSE.md)。素材自体の条件は別途確認。 |
| [指定9](https://t.co/zAFnuQEQm7)・[Motion](https://github.com/motiondivision/motion) | ReactとJavaScriptのDOM/SVGアニメーション。miniはブラウザーのWeb Animations APIを使う | **採用済み**。`motion/mini` を一度だけ画面外の対象見出しが表示される時に動的取得する。静的HTMLとCSSが主体のサイトに適合する。 [API](https://motion.dev/docs/animate) | [MIT](https://github.com/motiondivision/motion/blob/95c12c662dafdc03a923567d930a132b33e585f4/LICENSE.md) |
| [指定10](https://t.co/nDfVcg41N1)・[Remotion Skills](https://github.com/remotion-dev/skills) | Remotionで動画やコンポジションを制作するAIエージェント向けスキル集 | Reactベースの動画制作、分かりやすい字幕、動画テンプレートを設計するとき使用。公開HPでは動画の成果物を必要時に配置する。 | 調査した[リポジトリ](https://github.com/remotion-dev/skills/tree/5aa7ec5dea3e3f8dcb97345393b05a4f43648e1a)のルートに明示的なライセンスファイルを確認できず。スキルの公開配布手順と実制作の[Remotionの条件](https://www.remotion.dev/license)を個別確認する。 |
| [指定11](https://t.co/7OWq43Pw5n)・[AffectUI](https://github.com/flohoeller/affectui) | React 19のAIエージェント画面部品。実行状態、ツール呼出、トレース、承認、メニューなど。CSS内包のTSX | 実際のAIの進行表示や承認画面に適合。今回は手順と承認の関係を伝える設計の参考にする。架空の進行状況表示を加えない。Proの部品が別に存在するため配布条件を確認。 | [公開リポジトリはMIT](https://github.com/flohoeller/affectui/blob/8e46c90d65284c57d4b476fb3ac65b1a3ac61a05/LICENSE) |

## 用途に応じた絞り込み

- HTMLの操作・表示状態は CSS → Motion mini → 必要に応じてMotion hybrid / Anime.js / TweenJS の順に既存環境と機能を比較。
- 複雑な2D図形はSVG/HTMLで成立するか確認し、自在な描画・編集・ドラッグなら Two.js / Konva を比較する。3D空間が目的なら Lume。
- 完成済みのベクターアニメーションは Lottie。コードで内容・タイミングを組む解説動画は Motion Canvas / Manim / Remotion の制作環境を比較する。
- 実行の可視化には AffectUI の公開部品を個別に確認し、実データと結び付ける。
- テキスト専用の8件（Typed.js、Splitting、Cult UI、Animate UI、Motion Primitives、Magic UI、React Bits、GSAP）の演出・依存・利用条件は[テキストアニメーション選定カタログ](text-animation-catalog.md)を参照。特に日本語は意味単位で区切り、文字の再構成は元の読み順・改行・アクセシビリティを壊さない条件で選ぶ。採用時に当該版の公式ドキュメント・ライセンスを照合する。

確認範囲は11件の展開、GitHubの既定ブランチ・基準コミット、README、上記のライセンスファイル。実行時に採用した依存は既存のMotionのみで、他の10件の全機能をインストール・実験したわけではない。実際の版・商用条件・Pro素材等は導入時に再確認する。
