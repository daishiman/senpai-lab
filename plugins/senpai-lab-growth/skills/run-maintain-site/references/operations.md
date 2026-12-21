# run-maintain-site の操作一覧

`scripts/run.py` のサブコマンドごとに、外部への影響・実行する主体・書き込む場所をまとめる。スキル（モデル）が実行してよいのは「スキルが実行」の行だけで、外部へ書き込む処理は定期ジョブが受け持つ。

## サブコマンド

| サブコマンド | 外部への影響 | 実行する主体 | 書き込む場所 |
|---|---|---|---|
| `measurement-refresh` | Googleの読み取りAPI・公開URLのGET。集計の外部通知・同期なし | スキルが実行 | `knowledge/local/measurement-checks/`・`daily/`・`analysis/`・`insights/`・非公開の設定済み集計フォルダ |
| `status` | なし（読み取りだけ） | スキルが実行 | なし |
| `insights` | なし（外部取得・AI実行なし） | スキルが実行 | `knowledge/local/analysis/<検索の確定日>.json`（期間比較）、`knowledge/local/insights/<検索の確定日>.json`・`.md`、`knowledge/local/analytics-history.sqlite3`（分析の行を上書き保存） |
| `cloudflare [--force]` | Cloudflare公開RSS・公式仕様・料金への無料GETと、既存非公開D1の公式観測の読取り | スキルと日次・週次の定期ジョブが同じ処理を使用 | `knowledge/local/cloudflare-updates/` |
| `db` | なし（外部取得・AI実行なし）。正常な行は取り込む。読めない記録か読めない行があると終了コード1 | スキルが実行 | `knowledge/local/analytics-history.sqlite3` |
| `weekly --prepare-only --vault <Vault>` | 準備。下の「週次の外部への影響」を参照 | スキルが実行 | `knowledge/local/readings/`・`aio/`・`improvements/`・`operations/`、`~/.senpai-lab/weekly-readings/`。あわせて `insights` と同じ `analysis/`・`insights/` を作り直し、`analytics-history.sqlite3` に取り込む |
| `weekly --as-of <日付> --vault <Vault>` | 検証。記事の照合だけを行う。下の「週次の検証（`--as-of`）」を参照 | 利用者が検証のときだけ実行 | `~/.senpai-lab/weekly-readings/verification/<日付>/` だけ。`knowledge/local/` には書かない |
| `collect` | GA4・Search Console の読み取りに加え、接続の照合・管理画面への同期・Gmail 通知を行うことがある | 毎日 10:30 の定期ジョブ | 上記に加えて外部サービス |
| `weekly --vault <Vault>`（準備だけでない） | 通常実行。下の「週次の外部への影響」を参照 | 編集予定日 8:00 の定期ジョブ（集中30日間は3日ごと、以降は毎週月曜） | 上記に加えてリモートの機能ブランチと PR |

`check_invariants.py` は `baseline --out <ファイル>` で保護対象のハッシュ値を記録し、`check --baseline <ファイル>` で作業後に照合する。書き込むのは `--out` のファイルだけ。

## 週次の外部への影響

外部への影響の正本はこの節。他の文書はここを参照する。

- **準備**（`--prepare-only`）: YouTube・note の公開ページと X の原稿を読む。AI・機能ブランチ・PR はしない。観測・改善・分析は準備モードで動く。
- **通常実行**（定期ジョブ）: 費用条件（`ai_enabled` と `auto_reload_off_confirmed`）がそろうと、AI で原稿を作って評価する。そろわないときは照合だけを行い、配信もしない。そのときの記事の段は、意図した準備として `prepared` になる。
- **機能ブランチ**: 配信の条件がそろうと `feat/weekly-<日>` を作ってコミットする。main へ直接は push しない。
- **PR**: そのブランチを push し、main への PR を作る。その後、手元を main に戻す。
- **配信の保留**: 次のときは配信を保留し、変更はローカルに残す。main がクリーンでない。自動更新以外の変更がある。公開先と手元が一致しない。検証済みビルドと一致しない。配信条件を確認できない。保留は `incomplete` として台帳に残り、次の実行で再試行する。この実行で配信記録が作られなかったときと、配信記録の状態が不明なときは `failed` にする。
- **X の原稿**: 公開を確認できない。題材の候補として読み、根拠にしない。

## 週次の検証（`--as-of`）

- `<日付>` は `YYYY-MM-DD` で書く。形が違うと終了コード2で止まり、何も実行しない。
- 編集予定日でない日付と未来の日付は、記事コマンドが拒否する。そのときは記事の段が `failed` になる。
- 記事の照合だけを行う。記事コマンドには `--prepare-only` と `--as-of` を付ける。`--prepare-only` を付けて実行しても同じ動作になる。
- 読む外部は準備と同じ。AI・機能ブランチ・PR はしない。
- 照合が成功すると記事の段は `prepared` になる。照合の失敗は `failed`、状態記録が無いときは `incomplete` になる。
- 観測・改善・分析・配信・DB の取り込みは実行しない。台帳には `not_applicable` と、理由「検証では通常の履歴に触れないため実行しない」を残す。
- 記録は `~/.senpai-lab/weekly-readings/verification/<日付>/` だけに置く。照合の `status.json`・`sources.json` と、段階の台帳 `stages.json` がここに入る。
- 通常の履歴（`knowledge/local/`）には書かない。本番の週次台帳 `knowledge/local/operations/weekly-<週>.json` も読まず、変えない。
- `~/.senpai-lab/weekly-readings/<週>/` から `knowledge/local/readings/` への転記もしない。
- 同じ日付の検証をもう一度実行すると、前の検証の結果を使わずに照合をやり直す。
- 検証のあとの通常の実行は、検証の記録の影響を受けない。
- 例外が1つある。`tools/aio/cloudflare_aio_check.py` があるときは、週次の最初に Cloudflare 公式情報を取得し、`knowledge/local/cloudflare-updates/` に書く。検証のときも同じ。

## 段階の結果と終了コード

- `collect` と `weekly` は、段階ごとの結果を `knowledge/local/operations/collect-<日>.json`・`weekly-<週>.json` に残す。
- `ok`（成功）・`prepared`（意図した準備）・`not_applicable`（対象なし）は完了として扱う。次の実行ではやり直さない。ただし、準備でない `weekly` は `prepared` の段階をやり直す。
- `failed`（失敗・不明な結果）と `incomplete`（記録の欠損・確認待ち）は障害として扱う。次の実行では、その段階と、それに依存する段階だけをやり直す。
- 終了コードは、必要な段階がすべて完了したときだけ0になる。
- 子処理の状態記録が無いときは `incomplete` にする。未知の状態は `failed` にする。
- Gmail 通知が送信前に失敗すると `failed` になり、次の実行で通知だけを再試行する。送信結果が分からないときは `incomplete` になる。二重送信を避けるため、管理者が送信済みを確かめるまで再送しない。
- DB の取り込みで読めない記録か読めない行があると `failed` になる。正常な行は取り込む。読めなかったファイルは台帳の `retry` に残り、次の実行で再処理する。
- 管理画面への同期を再試行するときは、当日の収集結果を同期前の状態で確定してから分析を作る。前回の同期失敗を含む分析は送らない。同期の結果は同期の後にだけ記録する。

## 外部へ書き込む処理を定期ジョブに残す理由

- `collect` は接続の照合・管理画面への同期・メール通知を行うことがある。準備だけでない `weekly` は、条件がそろったとき機能ブランチと PR を作る（「週次の外部への影響」）。どちらも取り消しにくく、利用者の確認なしに会話の中で走らせない。
- 定期ジョブは `tools/publishing/install-weekly.py` が LaunchAgent として登録する（毎日 10:30 の集計と、編集予定日 8:00 の読みもの・改善（集中30日間は3日ごと、以降は毎週月曜））。実行条件（利用枠・追加料金の設定・公開データの変化・リモートと手元の一致・ビルドの指紋）はジョブ側で確かめる。
- 利用者が今すぐ実行したい場合は、利用者自身が `! python3 "$PLUGIN_ROOT/scripts/run.py" --repo-root "$REPO" collect` のように実行する。スキルはコマンドを示すだけにする。

## 非公開の設定（`~/.senpai-lab/`）

| ファイル | 中身 | 読む処理 |
|---|---|---|
| `analytics.json` | GA4 のプロパティ、Search Console のプロパティ、測定ID、出力先、Gmail 通知の有無 | `status`・`insights`・`collect` |
| `weekly-readings.json` | `ai_enabled`・`auto_reload_off_confirmed`（両方 true のときだけ AI を使う） | `status`・`weekly` |
| `admin-analytics.json` | 管理画面への同期先 | `collect` |

中身を会話・Git・公開ファイルに写さない。`status` が表示する「設定済み／未設定」だけを報告に使う。

## 記録の読み方

- `knowledge/local/insights/<日付>.json` の `recommendations[]` は、`id`・`title`・`why`・`how`・`metric`・`evidence`・`priority`・`priority_reason`・`automation`（`auto`・`semi`・`manual`。報告の `owner` はここから決まる）を持つ。`priority` は `tools/growth/insights.py` の `score()` の値（0〜100）。並び順は `rank()` が決め、`evidence_order` の段を先に守り、同じ段の中を `priority` の高い順にする（`priority_method: evidence_order+score`）。
- `knowledge/local/readings/<週>/status.json` は週次の読みものの状態、`sources.json` は照合済みの出典・既出かを含む候補・取得できなかったもの（X の主張は入れない）、`signals.json` は X の主張を記事の題材候補（根拠ではない）として分けて残したもの、`manual-draft.json`・`manual-review.json` は手作業の下書きと評価。
- `knowledge/local/cloudflare-updates/latest.json` はCloudflare公式文書の取得・差分・再評価待ちの記録。判断・設定適用・本番検収は `cloudflare-operations.md` と `tools/deployment/CloudflareのAI検索向け設定と検収.md` に沿って行う。
- `knowledge/local/aio/<週>/status.json` は AIO 定点観測の状態。外部 AI の回答は観測であって根拠ではない。
- `knowledge/monitoring/catalog.json`・`schema.sql` は監視項目と DB の定義（Git の正本）。値は `knowledge/local/analytics-history.sqlite3` に入る。

## 情報のつながりの継続改善

- 公開ページ追加・本文変更・週次読みもの更新の度に、関連する読みものと本文内の無料相談を確認する。検索意図の候補・優先順位は [検索意図の運用](keyword-intent.md) と照合する。
- `site/scripts/content-journey.mjs` はビルド時に全公開ページの実リンクを解析する。管理画面の「情報のつながり」は現在の公開資産を取得して最新の版を表示する。リンク切れ、相談未到達、検索意図に存在しないページを公開手順で検証する。
- 管理画面のクリック先・検索語・相談の実測を見て、関連情報への遷移が少ないページや支援検討から相談への移動が少ないページの文章とリンクを改善する。未取得は未確認として保持する。

## 計測の取得・再検証

`measurement-refresh` は既存の認証を使い、GA4の日次集計・Search Consoleの検索全体、生成AI面、検索語・ページを取得して最大3日を補完し、Googleの登録状態と公開経路、GA4ストリーム・本番測定ID・クリック先定義・対象ホストの実測行を読み取り照合する。リアルタイムイベントはプロパティ単位の参考値として保存する。通常の定期処理と同じ取得・分析を使う。`--sync` は管理画面への反映を明示された場合に既存の非公開同期を使う運用者向けの引数で、保守スキルは付けない。

比較の基準日は任意設定 `measurement_started_on`（ISO日付）または最初の正常な対象サイトの収集記録。開始日は推定で固定しない。開始後14日分の比較期間が揃うまでは観測蓄積を示す。GA4のAPI成功・行なしは障害と断定せず、24〜48時間の集計時間を考慮する。通常の日次収集と定期検索で米国西海岸の日付切替後のSearch Console確定対象日を取り込む。

日次収集ではGA4の地域・利用環境・流入経路・訪問開始時間と入口ページの組み合わせ、Search Consoleの国・端末・検索語を日別原本とSQLiteに蓄積する。管理画面の「訪問者の傾向」で7日・28日と取得状態を確認し、十分な観測が揃えば地域・入口・時間帯・検索意図の検証候補を「次の施策」に反映する。SNS案内の表示と外部遷移クリックも同意済み集計に含める。取得失敗や行なしの再取得で同一対象日の実測値を上書きしない。施策の効果は反映後の同条件の観測で検証する。

公開文の日次・週次改善は `../../references/elegant-review.md` の30思考法とG1〜G8を使用する。提案と独立評価が根拠付きで揃い、既存の公開検査を通過した場合だけ反映する。未掲載や初期の計測待ちだけを本文変更の根拠にしない。
登録直後の未掲載は登録確認日の7日後以降の同じ条件での有効な2回の観測を待つ。取得失敗は観測回数に含めず、追加の日次取得が失敗した日は公開文の改善を保留する。
