# senpai-lab 継続改善プラグイン

このリポジトリ専用のClaude Code・Codex・Grok・Antigravityプラグインです。harness-creatorでClaude用マニフェストを正本とし、Codex用の定義とAntigravity用の配布パッケージを同期します。共通スキルは、日々の運用の `run-maintain-site` と、3者の相互レビューで改善する `run-cross-review` です。定期処理はMacの既存LaunchAgentを入口にし、同じスクリプトを呼び出します。

## 導入

Claude Code 2.1.275 以降では、このリポジトリのマーケットプレイス（`senpai-lab-local`）から1行で導入できます。

```text
/plugin install senpai-lab-growth --marketplace daishiman/senpai-lab
```

## スキルの構成

| スキル | 役割 | 持っているもの |
|---|---|---|
| `run-maintain-site` | 計測・検索語・AIO・週次の読みものを確かめ、根拠つきの運用報告を残す | `workflow-manifest.json`・`prompts/R1〜R3`・`schemas/run-report.schema.json`・`references/operations.md` |
| `run-cross-review` | Claude Code・Codex・Grok の独立レビューを Codex が統合し、改善と抜け漏れ確認を経た差分だけを反映候補にする | `workflow-manifest.json`・`prompts/R1〜R4`・`schemas/` 4つ・`references/review-brief.md` |
| `assign-growth-evaluator` | 上の2つの成果物を、書き手と別の読み取り専用の文脈で確かめる | `references/rubric.json`（SLG-001〜012）・`schemas/verdict.schema.json`・`prompts/R1-evaluate.md` |

機械で決められることはスクリプトが判定し、評価者はその結果を覆しません。

- `scripts/check_invariants.py`: 保護対象（事業方針・料金・法務・`site/src/data/site.json`）が変わっていないか、`score()` が人の承認した版（`invariants.json` の `reserved.sha256`）のままか、`knowledge/local/` が Git に入っていないかを確かめます。正本は `references/invariants.json` です。
- `scripts/check_report.py`: 運用報告の施策の id・priority・evidence が最新の insights の記録と一字一句一致するか、引用したファイルが実在するかを確かめます。記録にない施策や数値を作ると失敗します。

スキルから実行するのは `status`・`insights`・`db`・`cloudflare`・`weekly --prepare-only` と検査スクリプトだけです。`collect` と `weekly` は公開CIの変数の登録・通知・機能ブランチへのpushとPR作成を含むため、定期ジョブ（`tools/publishing/install-weekly.py` が登録する LaunchAgent）で実行します。

| 処理 | 実行頻度 | 確認する情報 |
|---|---|---|
| 時間別速報計測 | 毎時7分（GitHub Actions） | GA4の閲覧・訪問・反応・相談導線とSearch Consoleの時間別表示・クリック。非公開D1に保管し、Mac起動時に既存の運用で取り込む |
| 日次集計 | 毎日10時30分 | GA4のページ別流入元・閲覧反応・地域・利用環境・訪問時間、Search Consoleの検索語・検索全体・生成AI面、未取得日の補完・施策候補 |
| Cloudflare公式情報 | 日次・週次、手動 | 公式RSS、仕様、料金、前回との差分、費用・権限・導入判断・検収の記録 |
| 読みもの | 集中30日間は3日に1回、以降は月曜8時 | 公開YouTube・noteと文字起こし、出典評価、既存記事との重複 |
| AIO定点観測 | 1日3回 | 媒体ごとに固定したログイン条件での検索、Web検索確認済み回答、公式ページの出典、同一質問の比較 |
| 検索改善 | 週次 | AIO観測を優先し、２つの確定７日間の実績、過去の判断、本文に沿うメタ情報も利用 |
| 障害監視 | 30分ごと | 更新・計測・公開URL・表示検査・独立停止点検 |

時間別の速報計測と無料枠・取得範囲は [時間別計測の運用](../../tools/analytics/Google計測の初期設定.md#時間別の速報計測無料macの稼働に依存しない) を参照します。速報は `knowledge/local/hourly-analytics/` に取り込み、同じ条件での比較や追加検証に利用します。日次と週次の結果は `knowledge/local/` に蓄積します。公開情報の原稿・検索用メタ情報・トップの相談ボタン文言の変更は、独立した評価と実ブラウザーの検査に通過した場合に共通の更新処理で反映します。重要な事業方針とサービス情報の変更は別途判断します。変更後は3週間以上経過した期間の計測と比較し、次の判断に反映します。

定点観測は1日3回の定点検索（`search-round`）だけで行います。検索のログイン条件は媒体ごとに固定する。Google検索・Google AIモード・Bingはログインしていない新しい画面、ChatGPT・Gemini・Claude・Grokは仕事用Chromeのログイン状態の新しい会話で行う。質問・検索語ごとに開き直し、送信前と採用前にログイン状態の表示を確かめ、決めた条件と違う回答は採用しない。新しいログインや本人確認を求められたら応じず、未取得として記録する。AIのコマンドの結果で代用しない。条件の違う記録とは比べない。誰がいつ実行しても同じ条件にするためです。Codexによる毎週の観測は、Web画面と条件が違うため終了しました。検索確認済みの同一質問が２回そろった場合に比較し、第三者の回答を記事の出典にすることなく、公式情報の伝わり方を改善します。自社ドメインの公式ページが確認できない期間は観測を保留します。事業紹介・提供サービス・地域・料金を含む正本は自動変更の対象外です。

公開先が設定済みで、公開用mainと作業状態が一致し、自動更新したデータ・画像のみが変化した場合は機能ブランチにコミットしてPRを作成します。CIの合格後にmainへ統合すると本番配信が始まります。公開URLに反映された版は別の監視で確認します。

```sh
python3 plugins/senpai-lab-growth/scripts/run.py --repo-root "$PWD" status
python3 plugins/senpai-lab-growth/scripts/run.py --repo-root "$PWD" cloudflare  # 公式情報を無料で取得・比較
python3 plugins/senpai-lab-growth/scripts/run.py --repo-root "$PWD" weekly --prepare-only --vault '/path/to/vault'
python3 plugins/senpai-lab-growth/scripts/run.py --repo-root "$PWD" insights   # 保存済みの集計から次の施策を作り直す
python3 plugins/senpai-lab-growth/scripts/run.py --repo-root "$PWD" db         # 記録をDBへ取り込み、監視項目ごとの最新状況を表示
```

毎日の公式Cloudflare情報は `knowledge/local/cloudflare-updates/` に保存し、既存定期CIと同時刻の独立したGitHubジョブでMac停止中の公式観測も非公開D1に保持します。Macの日次・週次が新しい観測を既存台帳へ統合し、既存の週1回のAI施策分析で公式差分を最大6件判断し、必要なコード・運用規約を既存の確認と相互レビューで改善します。AI分析の呼び出しと費用条件を維持し、判断候補・公式出典・確認日時を取得済みの事実や適用検収結果と分けて保存します。`cloudflare` は公式資料だけを取得し、当日に成功した記録を再利用します。対象の一覧は `references/cloudflare-sources.json`、判断・費用・権限・適用・検収の記録方法は [継続運用規約](skills/run-maintain-site/references/cloudflare-operations.md) です。

## 監視項目とDB

監視する項目の定義は Git で管理し、観測値はローカルのDBに貯めます。リポジトリは公開されているため、値そのものは Git に入れません。

| 置き場所 | 内容 | Git |
|---|---|---|
| `knowledge/monitoring/catalog.json` | 監視項目（分類・名前・頻度・保存先の表と条件） | 管理する |
| `knowledge/monitoring/schema.sql` | 正規化した表の定義 | 管理する |
| `knowledge/local/analytics-history.sqlite3` | 観測値（日次指標・検索語・処理結果・稼働監視・施策・相互レビュー） | 除外 |

`collect` と `weekly` は終了後に自動でDBへ取り込みます。`db` は手動で取り込み直します。取り込みは記録ファイルごとに処理し、変更のないファイルは読み飛ばします。読めない記録や行は飛ばして件数を表示し、正常な部分だけを取り込みます。飛ばしたものが残る記録ファイルは取り込み済みにせず、次回も読み直します。このとき `db` は終了コード 1 を返し、`weekly` の取り込みの段階は失敗として記録されます。DBファイルは `tools/growth/analytics_history.py` の日次の生データと共有します。表名が重ならないので、両方の取り込みは互いに影響しません。

## クラウド改善と共通スキル

[run-cloud-improvement](skills/run-cloud-improvement/SKILL.md) は、毎時の取得と日次の判断資料を使い、Macの電源に依存せず生成（prepare）・独立検収（review）・仕組みの評価（audit）を進める。既存ChatGPT契約の利用枠で実行し、クラウドタスクではGitHubの同じスキル正本を読み込む。Codex・Claude Codeではプラグインから利用できる。公開変更は本人確認・elegant-review・実際の差分・独立検収と必須CIを照合する。モデルの利用枠と機密情報の取得可否に従って、根拠不足は保留する。

## 3者の相互レビュー

`scripts/cross_review.py` は Claude Code・Codex・Grok に同じ作業コピーを独立にレビューさせます。そのうえで Codex が統合と担当割り当てを行い、各担当が tmux の別セッションで改善し、最後に Codex が抜け漏れを確認します。

```sh
python3 plugins/senpai-lab-growth/scripts/cross_review.py --repo-root "$PWD" cycle    # 準備〜検証まで（反映はしない）
python3 plugins/senpai-lab-growth/scripts/cross_review.py --repo-root "$PWD" status   # 各段階の状態
python3 plugins/senpai-lab-growth/scripts/cross_review.py --repo-root "$PWD" apply           # 反映内容の確認だけ
python3 plugins/senpai-lab-growth/scripts/cross_review.py --repo-root "$PWD" apply --approve # 本体へ反映
```

- 作業コピーは利用者専用の一時フォルダ（`$TMPDIR/senpai-lab-cross-review/`）に作ります。`knowledge/local/`・秘密情報らしいファイル・画像は含めません。
- レビュー中の道具は読み取り系だけです。Claude Code は利用者設定・MCP・スラッシュコマンドを読み込みません。Grok は外部ツールの入口を塞ぎます。両者とも認証情報のフォルダと `knowledge/local/` の読み取りを拒否します。
- Codex は通常の利用枠が80%未満の場合だけ動かします。どのAIもAPIキーを外した環境で実行します。
- 本体への反映は、テストが合格し、Codexの抜け漏れ確認が `pass` で退行がない場合に限ります。保護対象（事業方針・料金・法務・`site/src/data/site.json`）の変更、割り当て外のファイル、`score()` を承認した版から変える差分は統合しません。式を変えるのは人だけです。
- 独立レビューは[30思考法の正本](skills/run-cross-review/references/thinking-methods.json)を9・9・12件に分担し、具体的な適用・根拠・結論を保存します。最終確認は[elegant-review](references/elegant-review.md)のG1〜G8を根拠・確認範囲付きで判定します。[公開サイトの再確認ガイド](skills/run-cross-review/references/site-review-guide.md)を共通で使います。
- gate は各担当の成功、統合結果、8条件、30思考法、守ることの検査、検証記録とパッチの識別値を確かめます。反映時は作業ツリーの版も照合します。旧形式の記録は再検証が必要です。

日次実行には `~/.senpai-lab/analytics-venv/bin/python3` を使用します。Google認証を接続した後に `tools/analytics/connect.py` で自社サイトに一致するプロパティを確認します。週次AI実行の有効化には追加クレジット自動購入がオフであることの確認が必要です。

## Google計測の初回接続

[Google計測の初期設定手順](../../tools/analytics/Google計測の初期設定.md) に画面操作とこのMacの具体的な接続コマンドを記載しています。

1. GA4でsenpai-lab用のウェブデータストリームを作成し、対象URLを `https://senpai-lab.com` に設定します。Search Consoleでも同じドメインのプロパティを登録して所有権を確認します。
2. Google CloudでAnalytics Admin API、Analytics Data API、Search Console APIを有効にし、読み取りが許可された資格情報を用意します。専用資格情報を使用する場合はリポジトリ外に保存します。
3. 下記で対象を照合します。既存の他サイトのプロパティは、対象ドメインが一致する場合だけ採用します。

```sh
~/.senpai-lab/analytics-venv/bin/python3 tools/analytics/connect.py \
  --origin https://senpai-lab.com \
  --output-dir '<既存のObsidian集計フォルダ>' \
  --credentials '<専用資格情報のファイルパス>'
```

Googleの既定認証に読み取り権限がある場合は `--credentials` を省略できます。定期集計は未接続のプロパティを自動照合し、直近の未取得日を補完します。GA4の測定IDは照合済みの接続設定にも保存します。自社ドメインが設定済みの公開CIには測定IDを自動登録し、異なる測定IDが既に設定されていれば確認待ちにします。公開後は同意と測定を検査します。

## 定点検索・日次統合改善

`python3 tools/publishing/install-search-cycle.py --subscription-only` でMacへSEO・AIO目標の安定達成確認まで毎日7時・13時・19時の3回の定点検索（企業向けの地域語と、企業の困りごとの語を毎回巡回。1回35語以内）と各回の直後の評価・改善判断、毎時30分の再試行、21時30分の未完了の回収を登録する。ChatGPT・Gemini・Claude・GrokのWeb版は仕事用Chromeのログイン状態、Google検索・AIモード・Bingはログインしていない画面で媒体別に観測し、既存Search Console・GA4と合わせる。追加課金用のAPIへの切替はしない。ログインや本人確認を求められて取得できない観測は欠測。 [根拠・実行条件・検証](../../knowledge/aio/日次検索と改善.md) を参照。日次ジョブが有効な場合、従来週次の検索・小規模改善は移行済みとして扱い、一次情報記事作成は集中期間（12月21日〜1月19日）に3日に1回、終了後は週1回の編集予定日で実施する。 明石を第一優先にし、神戸・兵庫県の依頼先探索を毎回観測する。日次公開専用コピーから検収済みSEO差分のPRを作成し、最新発信は別の編集判断で既存記事・FAQと照合し、必須CI合格後に自動統合・独自ドメインの反映を確認する。

## 本人の指摘を次の制作・改善に再利用する手順

[再発防止基準の正本](references/editorial-feedback.json) は Git で管理します。本人から指摘を受けたら、内容を修正すると同時に、該当するIDの `finding`・`requirement`・`verification` と `updated_on` を更新します。新しい独立した指摘なら、一意のIDと適用範囲（`article`、`copy`、`site`）を追加します。事業条件の正本は `site/src/data/site.json`。指摘が変わった場合は、同じIDの基準を更新し、履歴はGitで確認します。公開情報や確定した指示の範囲で記録し、個人情報・管理データ・未確認のAIの推測は追加しません。

週次記事・日次公開文改善は、実行のたびにこの基準を読み込み、生成AIと独立評価AIの両方に渡します。全適用IDに具体的な根拠を伴う合格記録がそろう場合のみ反映へ進みます。評価中に基準や事業情報が変更された場合は再評価します。横断レビューも準備時に正本を読み込み、最終検証で全基準の合格を確認します。公開前検査で形式・料金・開催条件等を照合します。記事の新規追加と既存記事への追記は本人の公開発信を原典として、既存の週次フローで継続します。

新しい指摘を取り込んだ作業では、変更箇所、正本への反映、適用先と再発を検出する検証を一緒に確かめてから完了します。

## Google計測の実データの確認

```sh
~/.senpai-lab/analytics-venv/bin/python3 plugins/senpai-lab-growth/scripts/run.py --repo-root "$PWD" measurement-refresh
```

Googleの既存の読み取り認証でGA4・Search Consoleの日次取得、欠損補完、プロパティ・公開測定ID・クリック先定義・公開URL登録の照合を行い、次の施策を再計算します。管理画面への同期を行う場合は `--sync` を付けます。初期の比較基準は最初の正常な収集記録から決め、収集前のデータ不足や集計待ちを異常と誤認しません。定期検索でもSearch Consoleの新たな確定対象日を補完します。

日次の `collect` でも読み取り診断を更新します。診断が当日または前日で、対象ドメインと計測設定が一致する場合に確認済みの根拠として使います。Googleの登録状況はURL検査の理由別に表示し、公開・サイトマップ登録が確認できたクロールや登録待ちと、確認・対応が必要な状態を区別します。

定点検索の再試行は `search-round --retry-missing` を使用します。取得済みの行を逐次保存して途中切断や処理終了後の再試行に利用し、取得できなかった媒体を別の手段で補いません。指定した仕事用Chromeと検索観測拡張を利用し、Google検索・AIモードはログイン状態を引き継がないシークレットウィンドウ、ChatGPT・Gemini・Claude・Grokは通常のタブの新しい会話で行います。ログイン切れや本人確認の画面になった媒体は未取得とし、本人が再ログインした後の回から再開します。初回設定は [日次検索と改善](../../knowledge/aio/日次検索と改善.md) に記載しています。URL検査が未取得の間はそのページの自動改善を保留し、再確認で同じ登録が得られれば以前の登録確認日を引き継ぎます。

日次・週次の公開文改善では [elegant-review](references/elegant-review.md) を共通の改善基準として、30種の思考法の記録とG1〜G8の独立評価を確かめてから、既存の公開検査に進みます。

## Macが停止中の継続改善

公開リポジトリの無料の標準GitHub Actionsで、日本時間19:15に `cloud-improvement.yml` を実行します。既存の読み取り専用Google認証からGA4とSearch Consoleの確定日を再取得・欠損補完し、D1の `daily_aggregates` に保全して既存の期間分析・施策候補の判定を行います。時間別速報は別の毎時計測で取得を続けます。本人指定の `rankingGoals` に従い「明石 AI 業務効率化」「兵庫 AI 業務効率化」の確定したSearch Console平均掲載順位・表示・クリックを非公開資料に追加し、Googleの実際の順位と区別します。確定日2期間の不足や指標の母数不足は改善根拠が揃うまで待ちます。

判断資料は `monitor_snapshots` の `cloud_improvement` 種別へ保存し、従来の日次通知と同じ確認済み業務Gmail本人宛に、取得日時・対象コミット・集計状況・候補・理由を送ります。公開GitHubのログ・成果物に実測値を出しません。一日1通、通知結果が不明な場合には重複送信せず確認待ちとします。productionの `SENPAI_IMPROVEMENT_MAIL` には既存Gmail送信専用のOAuthのみを格納します。

クラウドのChatGPT定期タスクは日本時間19:30に評価・改善候補を準備し、資料未完了時は20:30に予備確認します。22:00に評価・準備の完了を確認して独立検収と必要な公開改善を進め、改善フロー自体を監査します。本人宛の当日資料、現行の公式サイト、公開GitHubリポジトリの原本・編集基準を照合します。既存の適用前ヒアリング、公開範囲、優先順位、独立検収、CI合格を守る。未承認の事業条件・実績・本人の意図は推測しない。クラウドのAI検索確認は実際に得られた媒体・検索条件・引用先で記録し、Mac上の観測を代用したと扱わない。クラウドのChatGPTの回答は定点観測と実行環境が違うので、定点観測の集計・前後比較に混ぜない。Macが復帰したときは既存の定点観測・週次記事原典照合を続ける。最重点のGoogle検索語は既存の地域巡回に加えて毎回観測し、AIOの重点相談質問とともに7日間の安定達成まで日次の詳しい評価を続ける。 日次評価から根拠が揃った候補は本人確認・独立検収・CIを経てその日の改善として反映し、目標未達の間は日次の詳細監査で効果と再発を調べます。契約の利用枠による実際の停止が確認された場合、詳細監査を3日おきに調整し、通常の日次観測と適用条件を維持します。私用Vaultや未公開文字起こしを公開リポジトリ・通知に含めない。追加のAI API料金、従量課金サービス、プランの変更を行わない。
