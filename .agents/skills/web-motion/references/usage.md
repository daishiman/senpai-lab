# 共通モーションの移植と使い方

## 導入

`assets/motion-primitives.css` と `assets/motion-primitives.ts` を対象サイトへコピーする。既存のMotionがなければ、スクロール見出しの演出を採用する場合に `motion` を依存へ追加する。このTypeScriptを使用する際は `motion/mini` のモジュールを解決できるビルド環境が必要。CSSだけで使うパターンではTypeScriptを読み込む必要がない。

```ts
import './motion-primitives.css'
import { initMotion } from './motion-primitives'

const dispose = initMotion()
```

静的サイトはDOMが揃った時点で1回呼ぶ。React等でルートが入れ替わるときは、対象の要素が生成された時点で `scope` にコンテナを渡し、アンマウント時に `dispose()` を呼ぶ。冒頭見出しの再演出は文書単位で抑制される。固定ヘッダーや下端の固定帯がある場合は、`getInsets: () => ({ top: ヘッダーの高さ, bottom: 下端の固定領域の高さ })` と `resizeElements: [ヘッダー要素, 下端の固定要素]` を指定する。

## 選べる部品

| 意図 | 使用する属性・部品 | 動作 |
|---|---|---|
| 到着直後の重要見出し | `MotionHeading.astro` の `motion="arrive"` / `data-text-motion="arrive"` | 短い上方向移動。全文は最初から表示 |
| 2つの意味単位 | `motion="stagger"` と直下の2つの `.motion-phrase` | 240ms、時間差60msの短い移動 |
| スクロール後に読む主要見出し | `motion="reveal"` / `data-text-motion="reveal"` | 一度だけMotion miniを遅延取得し、短い移動 |
| 操作の反応 | `.motion-action` と矢印の `.motion-arrow`（既存サイト用の `.action` も対応） | ホバー・押下・キーボード時の反応。矢印は意味を示す場合にだけ使用 |
| 折りたたみの開閉 | `<details data-motion-disclosure>`、通常の`summary`と内容 | 開く時に短い移動。ネイティブの開閉・フォーカスはそのまま |
| 順序の関係 | `data-motion-flow-step` を線がある手順行に使用 | 線の縦方向の伸びを240msで一度だけ演出。最終行に線は不要 |
| 意味ある背景帯・境界 | `data-motion-band` と直下の `data-motion-anchor`、必要時に `data-motion-line` | 色の変化・既存線の演出。`--band-color`・`--band-enter-color`をサイト色で指定 |
| 数字の表示 | `SectionCount.astro`（または `data-count-up`、`data-count-value`、`data-count-animation` 構造） | 確定した数値をHTMLに維持し、一時的な表示値は読み上げ対象外。範囲・単位・桁を確認する |
| 写真・パネル | `--motion-photo`, `--motion-panel`, `--motion-quick`, `--motion-ease` | 状態に応じたCSS切替に共通時間を利用 |

`MotionHeading.astro` と `SectionCount.astro` はAstro用で、そのままコピーできる。`SectionCount` の `--accent` はサイトの役割色に合わせる。別フレームワークでは同じHTML属性・意味を持つコンポーネントにできる。属性とCSS変数の仕様は付属ファイルが正本。

### 手順を読むパターン

表示するステップ自体は順序付きリストで常に読める状態にする。`::before` は静止しても意味が通る既存の縦線。下の例では2段階目が最終行なのでマーカーを付けない。

```html
<ol class="steps">
  <li data-motion-flow-step>対象業務を整理する</li>
  <li>適用範囲と確認方法を決める</li>
</ol>
```

```css
.steps > li { position: relative; margin-block: 0; padding: .5rem 0 1rem; }
.steps > li[data-motion-flow-step]::before {
  content: '';
  position: absolute;
  inset: 1.6rem auto .1rem -1.1em;
  width: 2px;
  background: currentColor;
  pointer-events: none;
}
```

### 確認

開閉や選択を操作し、元に戻せることを確認する。文言とリンクの保持、動きが少ない設定、JavaScriptなし、画面外からの再訪、固定ヘッダー、狭い画面、読み込み障害を確認する。スクロール演出によるDOMの再構成やレイアウトシフトを避ける。実際のAIの処理状況を示す場合は状態が正しいことも確認する。

移植後のアニメーション時間、CSS/JavaScriptの容量、既存の処理と重複する依存の有無、対象ブラウザーでの見え方を測る。リポジトリからの移植時は `assets/` は実装の参照リンクなので、コピー先で実ファイルになるようコピーする。
