---
name: run-maintain-site
description: senpai-labのアクセスと検索語とAIO観測と週次の読みものの状況を評価して次の施策を決めたいとき、記録をDBへ取り込み根拠つきの運用報告を残したいときに使う。
disable-model-invocation: false
user-invocable: true
argument-hint: "[status|measurement-refresh|insights|db|cloudflare|weekly-prepare|report] [--vault <Vault>]"
arguments: [request, vault]
allowed-tools:
  - Read
  - Glob
  - Grep
  - Edit(knowledge/local/**)
  - Skill
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run.py" --repo-root "${CLAUDE_PROJECT_DIR}" status*)'
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run.py" --repo-root "${CLAUDE_PROJECT_DIR}" measurement-refresh)'
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run.py" --repo-root "${CLAUDE_PROJECT_DIR}" insights*)'
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run.py" --repo-root "${CLAUDE_PROJECT_DIR}" db*)'
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run.py" --repo-root "${CLAUDE_PROJECT_DIR}" cloudflare*)'
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/run.py" --repo-root "${CLAUDE_PROJECT_DIR}" weekly --prepare-only --vault *)'
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/check_invariants.py" --repo-root "${CLAUDE_PROJECT_DIR}" baseline --out *)'
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/check_invariants.py" --repo-root "${CLAUDE_PROJECT_DIR}" check*)'
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/check_report.py" --repo-root "${CLAUDE_PROJECT_DIR}" *)'
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/check_verdict.py" * --report *)'
  - "Bash(shasum -a 256 *)"
kind: run
prefix: run
effect: local-artifact
owner: senpai-lab
since: 2026-12-19
version: 1.4.1
manifest: workflow-manifest.json
combinators:
  - with-goal-seek
  - with-feedback-contract
goal_seek:
  activation_state: semantic_evaluator_started
  engine: inline
  fork: inline
  max_loops: 3
pair: assign-growth-evaluator
contract:
  intent: 公開発信・アクセス計測・検索傾向・AIO観測の記録から、観測と AI の見解を分けた根拠つきの運用報告と次の施策を、外部へ書き込まずに作る。
  interface:
    command: "python3 $PLUGIN_ROOT/scripts/run.py --repo-root <repo> {status|measurement-refresh|insights|db|cloudflare|weekly --prepare-only --vault <Vault>}"
    input: 対象リポジトリのルート、利用者の依頼、週次の候補を作る場合は Vault のパス
    output: knowledge/local/maintain-site/<実行ID>/report.json（schemas/run-report.schema.json）と knowledge/local/ の記録
  invariant:
    - collect と準備だけでない weekly は定期ジョブが受け持ち、このスキルは実行しない
    - site.json の事業方針・サービス・地域・料金と法的ページを変えない
    - 根拠のない成果・料金・導入事例を作らず、公開記事の一次情報は本人の公開発信に限る
responsibility_refs:
  - prompts/R1-operate.md
  - prompts/R2-report.md
  - prompts/R3-weekly-essence.md
schema_refs:
  - schemas/run-report.schema.json
reference_refs:
  - ../../references/editorial-feedback.json
  - references/operations.md
  - references/keyword-intent.md
  - references/resource-map.yaml
  - references/cloudflare-operations.md
  - ../../references/cloudflare-sources.json
  - ../../references/invariants.json
  - ../../references/elegant-review.md
  - ../../references/search-practices.md
  - ../../references/search-experts.json
  - ../../references/search-sources.json
script_refs:
  - ../../scripts/run.py
  - ../../scripts/check_invariants.py
  - ../../scripts/check_report.py
  - ../../scripts/check_verdict.py
source: 利用者の依頼（分析結果をナレッジとして貯め、週1回の本質的な読みもの、管理画面で次の施策が分かる運用）と scripts/run.py のサブコマンド
source-tier: internal
last-audited: 2026-12-19
audit-trigger: on-change
feedback_contract:
  activation_state: semantic_evaluator_started
  max_iterations: 3
  criteria:
    - id: IN1
      loop_scope: inner
      text: check_invariants.py check --baseline に作業前の baseline を渡すと終了コード0で、保護対象・score() の予約・管理データの除外を守っている。
      verify_by: script
    - id: IN2
      loop_scope: inner
      text: check_report.py に report.json を渡すと終了コード0で、next_actions の id・priority・evidence が最新の insights の記録と一致し、source のパスが実在する。
      verify_by: script
    - id: OUT1
      loop_scope: outer
      text: assign-growth-evaluator が報告と記録を読み取り専用の別文脈で確かめ、観測と AI の見解が分かれ、一次情報だけを根拠にし、作られた成果・料金・事例がないと判定する。
      verify_by: evaluator
runtime_root_policy: host-skill-path
artifact_delivery: artifact-delivery-v1
---

# run-maintain-site

senpai-lab のサイトを継続運用するためのスキル。GA4・Search Console の日次集計、Google の検索語と到達ページ、停止前（2026-12-26まで）の AIO の定点観測、YouTube・note の公開発信と文字起こし（X の投稿は題材候補）を、`knowledge/local/` の記録と共有DBから読み、次の施策と週次の読みものの状況を根拠つきで報告する。外部へ書き込む収集と配信は定期ジョブが受け持ち、このスキルは記録を読むサブコマンド・無料のCloudflare公式資料取得と検査を実行する。Googleの実データの確認が求められた場合は、読み取り専用の `measurement-refresh` で取得・補完・設定照合・URL検査・施策再計算を一括実行する。比較基準日は明示設定または最初の正常な収集記録から決め、集計待ちと取得障害を区別する。

## 目的と出力契約

- **禁則**: 事業の事実を書き換えない、根拠のない成果・料金・事例を作らない、外部 AI の回答を根拠にしない、API キーで AI を動かさない、管理データを Git・公開 HTML に出さない。全項目は「守ること」にある。
- **ゴール**: 利用者が、いま何が観測されていて、次に何をするか（誰が・どの根拠で・どの指標で確かめるか）を報告1つで決められる状態。
- **出力**: `knowledge/local/maintain-site/<実行ID>/` に `baseline.json`（作業前の保護対象のハッシュ値）と `report.json`（`schemas/run-report.schema.json`）。あわせて `insights`・`db`・`weekly --prepare-only` が `knowledge/local/` の下に書く記録。どれも Git の外に置く。
- **本人確認**: 新規の公開文・記事は `references/editorial-feedback.json` の `owner-interview` と `tools/growth/owner_interview.py` に従い、本人への質問・回答・公開範囲を原稿生成前に確かめる。未回答でも計測・調査は継続する。
- **境界**: 実行するのは `status`・`measurement-refresh`・`insights`・`db`・`cloudflare`・`weekly --prepare-only` と `check_invariants.py`・`check_report.py` だけ。`collect` と準備だけでない `weekly` は定期ジョブが受け持つ（時刻は `knowledge/aio/日次検索と改善.md`）。外部への影響（準備・通常実行・機能ブランチ・PR・配信の保留・X の原稿が公開未確認であること）と検証用の `--as-of` は、`references/operations.md` にまとめてある。
- **事業の前提**: 主力はAI業務自動化支援（独自システム・アプリや自動化の仕組みの開発）。既存のAI・アプリ・システム、業務手順やルールによる改善はAI導入・業務改善支援とする。明石を拠点とした兵庫県内・大阪市周辺の中小企業支援、課題解決を重視する事業方針、料金、個人情報の扱い、公開できる実績は `site/src/data/site.json` などの確認済みデータを正本とする。

<!-- runtime-root-contract:v1 -->
## 実行時のルートの決め方

- `runtime_root_policy: host-skill-path` を適用する。
- Claude Code では、プラグインのルートとして `CLAUDE_PLUGIN_ROOT` を使う。
- Claude Code 以外（Codex・Antigravity・Grok）では、ホストが示したこの `SKILL.md` の絶対パスから上の階層へたどり、プラグインの定義ファイル（`.claude-plugin/`・`.codex-plugin/`・`.antigravity-plugin/` のどれかの `plugin.json`）を持つ最も近い祖先を、論理上の `PLUGIN_ROOT` とする。
- 作業ディレクトリ（`cwd`）からプラグインのルートを推測しない。置き換える前のプレースホルダをそのままシェルへ渡さない。シェルを呼ぶたびに、その中で解決済みの絶対パスを `PLUGIN_ROOT` に入れる。
- `prompts/` の下のファイルも、このスキルの決まりに従う。
<!-- /runtime-root-contract:v1 -->

対象リポジトリは `${CLAUDE_PROJECT_DIR:-$PWD}` を絶対パスに解決し、`--repo-root` に明示する（以下 `$REPO`）。`site/src/data/site.json` がないフォルダはスクリプトが拒否する。

Claude Code の事前許可（`allowed-tools`）に一致するのは、`python3 "<プラグインの絶対パス>/scripts/<名前>.py" --repo-root "<CLAUDE_PROJECT_DIR の値>" <サブコマンド>` の形だけである。シェル変数のままにせず、解決した値を引用符で囲み、この順に書く。それ以外の形のコマンドは確認を求められ、安全側に倒れる。許可の照合は最初の `*` より前だけが文字どおりなので、スクリプト・対象リポジトリ・サブコマンドまでを `*` の前に置いている（[権限の書き方](https://code.claude.com/docs/en/permissions.md)）。

## 選ぶ前の実成果物の作成

「目的と出力契約」の最小の実成果物を親コンテキストで作る。`python3 "$PLUGIN_ROOT/scripts/run.py" --repo-root "$REPO" status` と `insights` だけを実行し、接続の状態と、`knowledge/local/insights/<日付>.md` に書かれた次の施策の上位を表示する。外部取得・AI・push はしない。effect に応じた最低限の検査（読み込めて開けるか・秘密情報・取り消せない操作・壊れたファイル）だけを行い、`check_invariants.py --repo-root "$REPO" check` の結果とともに、現物のパス・ハッシュ値・開き方を見せたうえで、現状で試すか診断するかを記録する（記録する値は順に `accept-as-is`・`diagnose`）。現状で試すならその場で引き継ぎを完了とし、後続の節を実行しない。

## 選んだ深さでの改善の実行

以下の既存の節（局面カタログ・ゴールシーク・評価・修正）は、「診断する」が記録されて `semantic_evaluator_started` へ遷移したときだけ実行する。リリースと完全監査は別イベントとして明示されたときだけ行う。`collect` と準備だけでない `weekly` は、この節でも実行しない。

## 局面カタログ（順序は都度判断）

`workflow-manifest.json` の `phases[].id` と対応する。`$RUN` は `knowledge/local/maintain-site/<YYYYMMDD-HHMMSS>/`。

| 局面 | 実行するもの | 出力 | 次へ進む条件 |
|---|---|---|---|
| baseline | `check_invariants.py --repo-root "$REPO" baseline --out "$RUN/baseline.json"` | `baseline.json` | operate より前に1回だけ取り、ファイルができた（作業の後で取り直さない） |
| operate | `prompts/R1-operate.md` で依頼に要るコマンドを選ぶ | 実行するコマンドの組 | `collect` と準備だけでない `weekly` を含まない |
| measurement-refresh | `run.py --repo-root "$REPO" measurement-refresh`（Google読み取り認証が必要。管理画面同期なし） | `knowledge/local/measurement-checks/`・日次集計・分析・施策 | API応答、取得日、実測行、登録状態を記録。集計待ちは正常な待機として報告 |
| db | `run.py --repo-root "$REPO" db` | `knowledge/local/analytics-history.sqlite3` と監視項目ごとの最新状況 | 終了コード0。読めない記録か読めない行があると終了コード1になる。件数とファイルを報告の `blocked` に残して先へ進む。DB に書けないときも1で、そのときは理由を残す |
| cloudflare | `run.py --repo-root "$REPO" cloudflare` で公式資料の更新・未判断項目を確認する。当日正常取得済みなら再利用する | `knowledge/local/cloudflare-updates/` | URL・日時・適用条件・費用・権限・未検収の理由を記録する |
| weekly-prepare | `run.py --repo-root "$REPO" weekly --prepare-only --vault "$VAULT"` | `knowledge/local/readings/`・`aio/`・`improvements/`・`analysis/`・`insights/` と `analytics-history.sqlite3` | Vault のパスが分かっている |
| weekly-essence | `prompts/R3-weekly-essence.md` で今週の候補を確かめる（`{{week}}` は直近の編集期間終了日。JST の `YYYY-MM-DD` で、`readings/` のフォルダ名と同じ） | 報告の `weekly` | `ready`・`needs_work`・`skip` のどれかに決まった |
| report | `prompts/R2-report.md` で `$RUN/report.json` を書く | `report.json` | `schemas/run-report.schema.json` の形で書けた |
| report-check | `check_report.py --repo-root "$REPO" "$RUN/report.json"` | 検査結果の JSON | 終了コード0（入れ子までスキーマどおり、施策が最新の insights の上位から記録の順・文言どおり、担当が automation と対応、`source` が実在）。1（検査の不合格）は記録して先へ進み、評価者の `needs_work` で report へ戻る。2（入力の誤り）は止める |
| invariants | `check_invariants.py --repo-root "$REPO" check --baseline "$RUN/baseline.json"` | 検査結果の JSON | 終了コード0 |
| evaluate | assign-growth-evaluator に `$RUN` を渡す | 評価者の verdict を `$RUN/verdict.json` に保存 | `pass` |
| verdict-check | `check_verdict.py "$RUN/verdict.json" --report "$RUN/report.json"` | 検査結果 | 終了コード0（12規則が各1回、`weekly` が null のときだけ SLG-004・SLG-012 が `not_applicable`、機械検査の失敗と規則の対応が一致）。1 は評価からやり直す。2（入力の誤り）は止める |

## ゴールシーク実行

固定の手順を順に消化するのではなく、下のゴールと完了チェックリストを満たすまで、未達の項目を埋める局面をその都度選んで実行する（`engine=inline`・`fork=inline`・`max_loops=3`）。

### ゴール

`$RUN/report.json` が `schemas/run-report.schema.json` の形で、観測・AI の見解・次の施策・進められない理由が分かれており、守ることの機械検査と評価者の `pass` がそろい、利用者に要点を報告した状態。

### 目的・背景

計測・検索・AIO・公開発信の記録は日々増えるが、見るたびに解釈が変わると次の施策が決まらない。記録どおりの値と AI の見解を分け、施策ごとに根拠のファイルと確かめる指標を付けることで、日々の変化と過去の判断を次の改善に使える。外部へ書き込む処理を定期ジョブに寄せるのは、会話の中で取り消しにくい操作を走らせないため。

### 完了チェックリスト

- [ ] `$RUN/baseline.json` があり、`check --baseline` が終了コード0
- [ ] `report.json` の `commands` に `collect` と準備だけでない `weekly` がない
- [ ] `ai_views` の各項目に `basis` があり、外部 AI の回答が `observed` に入っていない
- [ ] `check_report.py --repo-root "$REPO" "$RUN/report.json"` が終了コード0（施策が記録と一致し、`source` のパスが実在する）
- [ ] `blocked` に、未設定のプロパティ・AI の自動実行の停止のうち当てはまるものが入っている
- [ ] Cloudflareを確認した場合は公式資料のURL・取得日時・変更・適用条件・費用・権限と本番検収を実記録と照合し、未完了のものは `blocked` に記載した
- [ ] 週次の候補を確かめた場合、`weekly.primary_sources` が本人の公開発信だけでできている
- [ ] assign-growth-evaluator の `verdict` が `pass` で、`$RUN/verdict.json` を `check_verdict.py --report "$RUN/report.json"` に渡すと終了コード0

### ゴールシーク配線を持たない理由

周回をまたぐ状態は `$RUN/baseline.json`・`$RUN/report.json` と、`run.py` が `knowledge/local/` に書く記録・共有DBが持つ。周回ごとに `report.json` を書き直し、同じ情報を別の中間ファイルへ写さない。`max_loops` に達したら合格扱いにせず、未達の項目と理由を利用者に報告する。

## 評価者による完了検査

report-check と invariants が終了コード0になったら、[assign-growth-evaluator](../assign-growth-evaluator/SKILL.md) を読み取り専用の別文脈で1回起動し、`$RUN` を渡す。評価者は `check_invariants.py`・`check_report.py` の機械検査と `../assign-growth-evaluator/references/rubric.json` の意味判定を行い、`../assign-growth-evaluator/schemas/verdict.schema.json` の形で返す。`needs_work` の指摘は次の周回の report か weekly-essence に戻し、`blocked` は利用者の判断を待つ。

返った判定は `$RUN/verdict.json` に保存し、`check_verdict.py "$RUN/verdict.json" --report "$RUN/report.json"` で確かめる。報告を渡すと、`weekly` が null のときに限り SLG-004・SLG-012 の `not_applicable` を認める。報告を渡さないと、この2つの `not_applicable` は拒否される。終了コード0でなければ `pass` として扱わない。

## 守ること

- `site/src/data/site.json` の事業方針・サービス・地域・料金と、法的ページ（プライバシー・AI の利用方針・カスタマーハラスメント方針）を変えない。
- 根拠のない成果・料金・導入事例を作らない。公開記事の一次情報は本人の公開発信に限る。X の投稿は題材の候補として扱う。
- YouTube・noteの解説・FAQ・読みものを変更するときは、`tools/publishing/README.md` の全件照合手順を利用する。週次読みものは各節を公開原典に結び付け、Claude Code・Codex・Grokの独立照合が完了した場合に公開候補にする。
- YouTube動画を閲覧者へ共有するときは `https://youtu.be/動画ID?openExternalBrowser=1`、必要な再生位置は `&t=秒s` を使用する。公開サイトでは共通の `SiteLink` を使う。取得元として保存したURLは保持する。
- **画面の自動検索（Google・Bing・各AI）は行わない。** 2026-12-26に本人の決定で止めた。検索での見え方はSearch Consoleの集計で確かめる。止める前の記録は、次の条件がそろうものどうしだけで読む。Google検索・Google AIモード・Bingはログインしていない新しい画面、ChatGPT・Gemini・Claude・Grokは仕事用Chromeのログイン状態の新しい会話で行う。質問・検索語ごとに開き直し、送信前と採用前にログイン状態の表示を確かめ、決めた条件と違う回答は採用しない。新しいログインや本人確認を求められたら応じず、未取得として記録する。AIのコマンドの結果で代用しない。条件の違う記録とは比べない。
- 外部 AI の回答は検索時の観測として扱い、根拠にしない。
- AI を使う処理は、料金の条件と利用枠を確かめたうえで定期ジョブが行う。API キーでは動かさない。
- 計測値・管理データ・AI の実行記録は `knowledge/local/` に置き、Git・公開 HTML・会話への貼り付けで外に出さない。リポジトリは公開されている。
- `tools/growth/insights.py` の `score()` は人が承認した式。変えない（`check_invariants.py` の INV-reserved が `invariants.json` の `reserved.sha256` と照合する）。
- `allowed-tools` で事前に許可しているのは、`status`・`measurement-refresh`・`insights`・`db`・`cloudflare`・`weekly --prepare-only`・2つの検査・ハッシュ値の計算だけ。`collect` と準備だけでない `weekly` は許可していないので、Claude Code では実行しようとすると利用者の確認が出る。

## つまずきやすい点

- GA4 や Search Console が未設定のときは、`status` が「未設定」と表示し、`insights` は保存済みの記録だけで施策を作る。数値がないことを成果がないことと取り違えない。
- Search Console の値は3日前までしか確定しない。`insights` の日付は検索の確定日で、今日の日付ではない。
- 欠測（取得していない日）と取得制限（取得したが値が伏せられた）を書き分ける。
- 期間比較で見えるのは相関。因果を確かめるには、変更の効果を観測する期間を設けて追加の検証をする。
- `weekly --prepare-only` は Vault のパスが必要。分からないときは推測せず、`blocked` に書いて利用者に尋ねる。
- 施策の並びは、運用の前提を直す段（`evidence_order`）が先で、`priority` はその段の中の順を決める。段が上の施策は `priority` が低くても先に来る。報告で並べ替えない。

## 関連資料

- `prompts/R1-operate.md` — 実行するコマンドの選択（R1）
- `prompts/R2-report.md` — 運用報告の作成（R2）
- `prompts/R3-weekly-essence.md` — 週次の読みもの候補の確認（R3）
- `schemas/run-report.schema.json` — 運用報告の形
- `references/operations.md` — サブコマンドごとの外部への影響・実行する主体・書き込む場所
- `references/cloudflare-operations.md` — 公式情報の更新・差分再評価・適用・検収
- `references/resource-map.yaml` — 必要な分だけ開くための索引
- `../../references/invariants.json` — 保護対象と `score()` の予約の正本
- `../../scripts/run.py`・`../../scripts/check_invariants.py`・`../../scripts/check_report.py`
- 操作例とローカルの定期実行の設定は、プラグインの `README.md` を参照する

サイトの検索・読みもの・無料相談の導線を改善する作業では、[検索意図とキーワードの継続運用](references/keyword-intent.md) を確認し、地域の検索意図、記事、公開版の情報のつながり、実測クリックを同じ更新サイクルで検証する。

## 本人の指摘の再発防止

[本人の指摘を次の制作・改善に再利用する手順](../../README.md#本人の指摘を次の制作改善に再利用する手順) と [再発防止基準の正本](../../references/editorial-feedback.json) を使う。対象リポジトリの現行版を確認し、成果物ごとに該当する基準と検証結果を記録する。

公開候補は `tools/growth/site_consistency.py` で全公開ページの実物と事業正本を照合し、各URLの意味の検証結果を独立評価に保存する。公開済みタイトルは維持し、変更研究は確定集計と本人の個別決定へつなぐ。検索技術の情報収集（公式4資料は毎日、ほかは3日に1回）と採否は、共通の [検索指針](../../references/search-practices.md) に従う。
