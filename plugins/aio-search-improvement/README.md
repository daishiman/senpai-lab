# aio-search-improvement

サイトの SEO と AI 検索（AI Overviews・AI Mode・ChatGPT Search・Copilot・Perplexity など）への掲載・引用を、公開状態の実測、検索意図と実際の結果、一次資料と外部根拠に基づいて改善する汎用プラグインです。Claude Code・Codex・Grok で使えます。Antigravity など、プラグインを登録できないホストでも `SKILL.md` の絶対パスを指定して使えます。Claude 用のマニフェスト（`.claude-plugin/plugin.json`）を正本とし、Codex 用の定義は harness-creator の `sync-plugin-platforms.py` で同期します。

検索の掲載可否（公開・クロール・インデックス）、引用の実測（検索機能ごとの観測）、仮説の効果（研究の提案や AI 専用の工夫）を混ぜると施策を誤ります。このプラグインはそれらを実行記録 `run.json` の上で分け、施策ごとに検査と再検証の方法を残します。

## スキルの構成

| スキル | 役割 | 持っているもの |
|---|---|---|
| `run-improve-aio` | 公開状態の実測・検索意図と結果の照合・根拠の確認から施策を決め、編集範囲の中で実装して検査し、初回の観測と知見を記録する | `workflow-manifest.json`・`prompts/R1〜R6`・`schemas/run.schema.json` |
| `run-observe-aio` | 施策の公開から日をおいて、前回の記録に残した観測待ちを同じ条件で再観測し、比べられる組だけを比べて記録を更新する。サイトは編集しない | `workflow-manifest.json`・`prompts/R1〜R4` |
| `assign-aio-evaluator` | 上の2つの実行記録を、書き手と別の読み取り専用の文脈で確かめる。利用者からは直接呼ばない | `references/rubric.json`（AIO-001〜017）・`schemas/verdict.schema.json`・`prompts/R1-evaluate.md`・`references/evaluator-contract.md` |

再観測を別のスキルにしたのは、施策の公開から反映・再クロールまで日をおくため、同じ会話で続けられないからです。2つの実行スキルは同じ記録の形（`skills/run-improve-aio/schemas/run.schema.json`）と、プラグイン直下の共有部品を使います。

## 起動

- Claude Code: プラグインを読み込み、`/aio-search-improvement:run-improve-aio [対象のHTTPSオリジン] [目的]` で改善を、`/aio-search-improvement:run-observe-aio <既存の run.json の絶対パス>` で再観測を始めます。
- Codex: 登録したプラグインのスキル `run-improve-aio`・`run-observe-aio` を使います。
- Grok: 次の検証とインストールのあとに、同じ2つのスキルを使います。

```sh
grok plugin validate /absolute/path/to/aio-search-improvement
grok plugin install /absolute/path/to/aio-search-improvement
```

プラグインを登録できないホストでは、`skills/<スキル名>/SKILL.md` の絶対パスを指定します。対象オリジン、目的、言語・地域、編集範囲、対象とする検索サービス、使える計測や公開情報を伝えてください。公開先・編集権限・計測の接続は対象プロジェクトの既存の仕組みに従います。追加の接続サービスや課金 API は要りません。検索エンジン（AI概要・AIモードを含む）は、いつも新しく開いたログインしていない画面で観測します。ChatGPT・Gemini・Claude・Grokなどの対話型AIは、ログインありかなしのどちらかに固定し、質問ごとに新しい会話で観測します。作業中に新しくログインはせず、求められたら未取得として記録します（`validate_run.py` が、条件に合わない・確かめていない2026-12-25以降の実測を拒みます）。判定や文章の作業に使う AI はサブスクリプションのログインの範囲だけで動かし、API キーは使いません。評価者を別セッションで起動するときも同じで、キーしか無い環境では起動せず、評価を未検査として報告します。

実行記録は対象プロジェクトの非公開の作業場所（既定の提案は `<対象プロジェクト>/.aio-search-improvement/<実行ID>/`）に置きます。Git の追跡外で、公開する出力先（ビルドの出力フォルダ・直接アップロードするフォルダ・公開サーバーの文書ルート）の中にも無いことを確かめてから記録を写します。取得した証跡の写しは同じフォルダの `evidence/` に保存し、`sources[].snapshot` にそのパスを書きます。評価者はこの写しを読んで判定します。

## 機械検査

機械で決められることはスクリプトが判定し、評価者はその結果を覆しません。どちらも外部と通信せず、ファイルを書きません。Python 3.10 以上の標準ライブラリだけで動きます。

- `scripts/validate_run.py`: 実行記録の形、外部根拠カタログ（`references/evidence.json`）への参照、分母や測定条件、未観測の扱い、再観測の条件（基準の観測と検索サービス・場所・言語・デバイス・モードが同じか）、一次情報（`first_party`）の参照先が公開 HTTPS URL か、URL で AI の回答や検索結果と分かる資料（表にあるホストとパス）が `search_capture` か、証跡の写しが `evidence/` の下にあるかを確かめ、完全に観測した回答だけから割合を出します。記録の SHA-256（`run_json_sha256`）も出力します。写しの無い資料があるあいだは `complete` にできません。終了コード0は記録の形が通ったことだけを示し、`run_state` が `pending` のあいだは未達が `unmet_checks` と `pending` に残ります。
- `scripts/check_verdict.py`: 評価者の判定が、今の記録（SHA-256 の照合）に対して規則を各1回理由つきで判定しているか、validate_run.py の実際の結果・規則の当てはまり方（記録の項目から機械で決まる適用条件 `applies_if` を含む）・指摘の付け方・判定の決め方と一致するかを確かめます。

構造の検査では、実際の公開状態・検索結果・引用の有無、因果効果、本文の意味と品質は分かりません。それらは評価者が証跡の写し（`evidence/`）と照らして判定します。

## 記録・検査の再現方法

1. `templates/run.json` を対象プロジェクトの非公開の作業場所へ写し、`target_origin` と `objective` を入れる。
2. [run-improve-aio](skills/run-improve-aio/SKILL.md) に従い、[外部根拠カタログ](references/evidence.json) の資料を読み直して確認日時を記録する。
3. [測定方法と記録項目](references/measurement.md) に沿って記録する。検索結果を観測できない場合は未観測と書き、実際の値が分かってから更新する。
4. プラグインのルートで検査する（Windows では `python3` を `python` に読み替える）。

```sh
python3 -I scripts/validate_run.py /absolute/path/to/run.json
python3 -I scripts/check_verdict.py /absolute/path/to/verdict.json --run /absolute/path/to/run.json
cd scripts && python3 -m unittest discover -p 'test_*.py'
```

テストは架空の検査専用データで、未観測をゼロと記録する誤り、検索機能の混合、公式 API にない指標、研究と公式要件の混同、同じ証跡の重複計上、部分観測の分母混入、一次資料だけの検査済み判定、条件のそろわない再観測、評価者の判定と機械検査の食い違いなどを検出できることを確かめます。

## 個社運用との責務

`senpai-lab-growth` は個社のサイト・定期集計・管理データ・配信を運用するプラグインです。本プラグインには汎用の手順、外部の公式資料、研究の条件、観測・記録の形式を集めます。個社用の定期収集・DB・配信は対象プロジェクトの既存運用を使います。

## 構成

- `skills/run-improve-aio/` 改善の実行（局面・責務プロンプト・記録の形）
- `skills/run-observe-aio/` 日をおいた再観測
- `skills/assign-aio-evaluator/` 完了検査の評価者（規則・判定の形・評価者との約束）
- `references/evidence.json` 公式資料と研究の条件、確認日、適用範囲
- `references/measurement.md` 計測の記録・比較の方法
- `references/package-contract.json` 配布の契約（harness-creator の書式）
- `templates/run.json` 空の実行記録
- `scripts/validate_run.py` 記録の検査と検索観測の分母別の集計
- `scripts/check_verdict.py` 評価者の判定の検査
- `scripts/test_validate_run.py`・`scripts/test_check_verdict.py` 回帰検査
- `plugin-composition.yaml` プラグインの構成（3スキル）
- `CHANGELOG.md` 変更の記録

カタログは2026年12月19日の確認に基づきます。実行時には現行の資料を確かめてください。対象の検索サービスの可用性や計測の権限、掲載順位・引用・売上の変化は、対象ごとの実測で判断します。
