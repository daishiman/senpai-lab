# Changelog

このプラグインの変更を記録する。書式は [Keep a Changelog](https://keepachangelog.com/ja/1.1.0/)、版は [Semantic Versioning](https://semver.org/lang/ja/) に従う。

## [0.5.0] - 2026-12-24

- 検索時のログインの条件を、検索機能ごとに決めた。検索エンジン（通常検索・AI概要・AIモード・Bingの生成AI概要）はログインしていない画面、ChatGPT・Gemini・Claude・Grokなどの対話型AIは対象の事業が決めた状態（ログインありかなし）に固定し、質問ごとに新しい会話で行う。対話型AIは、ログインしないとWeb検索つきの回答を安定して得られないため。
- `validate_run.py`: 2026-12-25以降の実測は、検索エンジンの機能なら `signed_out` だけ、対話型AIなら `signed_out` か `signed_in` のどちらかを受け付ける。`unknown` はどちらでも拒む。
- ログインありとログインなしの観測を互いに比べない決まり（再観測の `session` の照合）は続ける。

## [0.4.0] - 2026-12-24

- 検索と検証を、ログインしていない画面だけで行う決まりにした。誰がいつ実行しても同じ条件になるようにするため。検索語・質問ごとに新しい画面を開き、送信前と採用前に未ログインを確かめる。ログインを求められたサービスには入らず、未取得として残す。
- `validate_run.py`: 2026-12-25以降の実測は `session` が `signed_out` のものだけを受け付ける。それより前の記録は、そのまま読める。
- `validate_run.py`: 再観測の照合に `session` を加え、ログインありの基準とログインなしの再観測を比べない。
- AIO-017（判定や文章の作業に使う AI の起動）は検索の観測とは別の決まりだと明記。

## [0.3.1] - 2026-12-21

- FAQの採用・見送りを実際の読者の疑問と既存情報・代替形式の比較から決める施策手順を明示。

## [0.3.0] - 2026-12-21

- 新規記録版2でSEO基盤、回答品質、競合の同条件比較、本人ヒアリング・公開範囲、実測による再検証を契約化。旧版1の閲覧と検査に対応。
- Bing Search Performance/AI PerformanceとChatGPT Business Hubの公式集計を区別して記録できるようにした。

## [0.2.0] - 2026-12-19

### Added

- `run-observe-aio`: 施策の公開から日をおいた再観測を、改善の実行から分けた。前回の `run.json` の観測待ちを読み、同じ条件で再観測し、比べられる組だけを比べて記録を更新する。サイトは編集しない。
- `assign-aio-evaluator`: 2つの実行スキルの記録を、書き手と別の読み取り専用の文脈で確かめる評価者。規則は `references/rubric.json`（AIO-001〜017）、判定の形は `schemas/verdict.schema.json`。
- `scripts/check_verdict.py`: 評価者の判定が規則を各1回理由つきで判定し、validate_run.py の実際の結果・規則の当てはまり方・判定の決め方と一致するかを検査する。テストは `scripts/test_check_verdict.py`。
- `skills/run-improve-aio/workflow-manifest.json`・`prompts/R1〜R6`・`schemas/run.schema.json`: 局面・責務プロンプト・記録の形を、harness-creator の書式で分けて持つ。
- `references/package-contract.json`: 配布の契約。
- `validate_run.py`: 再観測（`phase` が `followup`）が、同じ検索語・検索機能で実測済みの基準（`before`・`after`）と、検索サービス・場所・言語・デバイス・モードが一致するかを確かめ、一致しなければ `unmet_checks` に入れる。
- `references/rubric.json` に AIO-017 を足した。AI の CLI と別セッション（評価者を含む）をサブスクリプションのログインだけで起動し、API キーを設定も要求もしないことを確かめる。3スキルの「守ること」と `evaluator-contract.md` にも同じ規則を書いた。
- 証跡の写し: `sources[].snapshot` に、`run.json` と同じフォルダの `evidence/` の下のパスを書く。validate_run.py は形・ファイルの有無・`evidence/` の外（シンボリックリンクを含む）を確かめ、写しの無い資料があると `complete` にしない。評価者は写しを読んで判定する。
- 判定の版の照合: validate_run.py が `run_json_sha256` を出力し、評価者が判定の `target.run_json_sha256` に写す。check_verdict.py は今の run.json と照合する。
- `references/rubric.json` の `applies_if`: 記録の項目から機械で決まる適用条件。check_verdict.py が `not_applicable` の付け方を照合する。

### Changed

- `run-improve-aio`: harness-creator の仕様（頭書きの契約、OS の判定、ゴールシーク実行、完了検査の評価者、実行時のルートの決め方）に合わせて作り直した。日をおいた再観測は `run-observe-aio` へ引き継ぐ。事前に許可するシェルコマンド（`allowed-tools`）は、validate_run.py を `python3 -I`（Windows では `python -I`）で実行する形だけにした。
- `plugin-composition.yaml`: 3つのスキルを `skills/<名前>` の形で宣言した。
- README を新しい構成に合わせた。頭書き（composition の写し）は `plugin-composition.yaml` と二重になるので外した。
- 一次情報（`first_party`）を本人の公開発信に限り、validate_run.py で参照先が公開 HTTPS URL かを確かめる。承認済みでも公開されていない資料は `pending` に残す。
- check_verdict.py: `skip` の規則にも `return_to` つきの指摘を許す。呼出元は、`skip` だけの `needs_work` のときに戻る局面を SKILL と `workflow-manifest.json` に書いた。終了コード0の `error` が null か、実行できなかったときの `unmet_checks` が空かも確かめる。
- AIO-014 の判定の順番を、文書（rubric・R1）を validate_run.py と check_verdict.py に合わせて書き直した。
- 知見の確度: run-improve-aio と run-observe-aio の両方で、独立した複数回の観測と変更の反映日がそろうまで `hypothesis` にする。
- 外部 AI の回答は `search_capture` として記録するだけにし、事実・要件・事業情報の根拠にしない（R3・AIO-006・守ること）。
- `run-observe-aio`: `run.json` の編集の事前許可（`Edit`）を外し、書き込むたびに確認を出す。書き込む前に、記録のフォルダが Git の追跡外かを確かめる。
- 3スキルの「目的と出力契約」の頭に禁則の1行を置いた。
- 配布の分類（`package-contract.json` の `category`）を、Codex 用の定義と marketplace に合わせて `Development Tools` にした。Codex 用の `longDescription` と `defaultPrompt` を `.codex-plugin-overrides.json` に書き、自動生成の文から変えた。
- `.gitignore` を置き、`scripts/__pycache__/` を Git に入れないようにした。
- validate_run.py: URL が `ANSWER_PAGES` の表（ChatGPT・Gemini・AI Studio・Perplexity・Claude・Copilot・Grok・Meta AI・DeepSeek の回答、Bing・Yahoo!・Kagi・You.com の検索結果と Bing のチャット）か Google の検索結果（パスが `/search`）に当たる資料は、findings の有無に関係なく `search_capture` 以外を拒む。ホストは完全一致で照合し、公式資料（`developers.google.com/search/…`・`blogs.bing.com/search/…`・`docs.perplexity.ai` など）は拒まない。Perplexity は回答と同じホストに公式のブログ（`/hub/…`）とヘルプ（`/help-center/…`）があるので、回答のページのパス（`/search`・`/page`・`/discover`・`/spaces`）に限って拒む。外部根拠カタログの全 URL と、これらの公式のページを拒まないことをテストで確かめる。表に当たらない URL と URL の無い写しは評価者が AIO-006 で読む。
- 評価者の受け持ち（`assign-aio-evaluator` の SKILL と `evaluator-contract.md`）: 表に当たらない URL と URL の無い写しが AI の回答や検索結果を写したものなら、その `kind` は AIO-006 で読むと書いた。AIO-001 が根拠の種別を受け持つという書き方だけでは、この写しを見逃しえた。rubric の AIO-006 の括弧の説明も、本文と同じ「表に当たらない URL」にそろえた（文言だけの修正なので `rubric_version` を patch で 0.2.1 にした）。
- 作業場所の確認を、Git の追跡外に加えて、公開する出力先（ビルドの出力フォルダ・直接アップロードするフォルダ・公開サーバーの文書ルート）の外にも広げた（2スキルの SKILL と `workflow-manifest.json`、README）。確かめられないときの扱いを `work_not_private` にした。
- `run-observe-aio`: 書き込む先に、同じフォルダの `evidence/` の写しを含めて書いた。作業ディレクトリ（`cwd`）の書き方を2スキルでそろえた。
- 2つの run スキルの本文は100行を超えるが、`skills/<名前>/references/` は置いていない（採点の PD-001、重さ low）。中身のある資料はプラグイン直下の `references/` にまとめている。
- テストの完了の例で、知見の確度を `hypothesis` にした。観測が1回だけでは `observed` にしない規則（AIO-012）に合わせた。

## [0.1.0] - 2026-12-19

### Added

- 最初の版。`run-improve-aio` の1スキル、外部根拠カタログ、測定方法、記録のテンプレート、validate_run.py とテスト。
