# 観測記録と測定方法

`../templates/run.json` は空の記録用テンプレート。対象プロジェクトの非公開保存先にコピーし、実測と根拠を追記する。下記の項目名・識別子は `../scripts/validate_run.py` の契約と一致する。文字列の例示や選択肢はそのまま実測として保存しない。

## 実行記録

- 新規の `version` = `2`（旧 `1` は過去の照合用に読み取れる）、`target_origin` は公開HTTPSオリジン（末尾スラッシュなし）、`objective` は利用者の具体的な目的。`run_state` は `complete` / `pending`。完了は検索語・完全観測・発見事項・検査済み施策・知見がそろい、宣言された `pending` が空の状態。公式計測を利用する場合は取得状態も照合する。観測がない、部分観測、検査未実施、データ取得不能の場合は `pending` として実際の理由と次回確認事項を記録する。改善不要と判断した場合も、その判断に至った確認を検査済み施策として記録する。
- `sources` は `{id, kind, locator, checked_at, summary, snapshot}` のリスト（`snapshot` は省略できる）。`kind` は `first_party`（本人の公開発信。`locator` は公開 HTTPS URL に限り、未公開の本人回答は `owner_confirmation` として区別する）、`owner_confirmation`（生成前に確認した本人回答・公開範囲・用途・確認日時の非公開証跡、snapshot 必須）、`technical_check`（公開レスポンスや検査）、`search_capture`（実際の検索UI・応答証跡）、`provider_report`（検索事業者の集計）、`other`（その他現地資料）。`locator` は実際に確認したURL、または証跡ファイルへの参照。`snapshot` は取得した時点の証跡の写しの、`run.json` と同じフォルダの `evidence/` から始まる相対パス（例: `evidence/capture-1.png`）で、保存できなければ `null`。写しは非公開の作業場所の中だけに置き、評価者はこの写しを読んで判定する。写しの無い資料があるあいだは `complete` にできない。AI の回答を写した資料は `search_capture` にし、事実・要件・事業情報の根拠にしない。URL が `validate_run.py` の `ANSWER_PAGES` の表にあるホストとパス（ChatGPT・Gemini・Perplexity・Claude・Copilot・Grok・Meta AI などの回答、Bing・Yahoo! の検索結果）か Google の検索結果（パスが `/search`）に当たる資料を `search_capture` 以外にすると、`validate_run.py` が記録を拒む。ホストは完全一致で照合するので、`developers.google.com/search/…` のような公式資料は拒まない。表に当たらない URL と URL の無い写しは、評価者が読んで確かめる。日付と時刻はISO 8601、タイムゾーン付き。`summary` には本文を転載せず必要な要約と判定範囲を保持する。
- `queries` は `{id, query, brand, intent, target_url}` のリスト。`brand` は `branded` / `non_branded` / `unknown`、`intent` は調査者が根拠を付けた意図、`target_url` は対象サイトの代表ページ。ブランドの有無は集計事業者の独自分類と区別する。
- `findings` は `{id, kind, statement, evidence_ids}` のリスト。`kind` は `official_requirement` / `official_recommendation` / `research_hypothesis` / `first_party_fact` / `owner_confirmed_fact` / `observation` / `hypothesis`。外部カタログの根拠IDと現地資料・観測・公式レポートのIDを参照する。公式要件・推奨と研究仮説にはカタログの該当種別を必ず関連付ける。`observation` には `technical_check` の資料ID、実測済み `observations` または `metrics` のIDが必要。
- `actions` は `{id, target_url, finding_ids, change, verification, status, result, evidence_ids}` のリスト。`verification` は事前に決めた検査・観測条件、`status` は `planned` / `implemented` / `verified` / `blocked`。`verified` は `technical_check` の資料IDまたは実測済み `observations` / `metrics` のIDを参照する。一次資料のみや未観測のレコードを検査結果として扱わず、公開後の事業効果を含めるのは実際にその効果を観測した場合とする。
- `knowledge` は `{id, action_id, lesson, conditions, confidence, evidence_ids}` のリスト。`confidence` は `hypothesis` / `observed`。`observed` には技術検査または実測済みの観測・公式集計の根拠IDが必要。証拠のない成果を追加しない。`pending` は観測待ち・制約・未接続などの文字列のリスト。

## 個別の検索観測

`observations` の項目は次の通り。

| 項目 | 内容 |
|---|---|
| `id`, `query_id` | 一意な測定IDと既存の検索語ID |
| `surface` | `google_web`、`google_ai_overview`、`google_ai_mode`、`chatgpt_search`、`bing_web`、`bing_ai_summary`、`copilot`、`perplexity`、`other_web`、`other_ai` のいずれか |
| `phase` | `before` / `after` / `followup` |
| `observed_at` | タイムゾーン付きISO 8601日時 |
| `conditions` | `{service, language, region, device, session, mode, model, depth}`。すべて文字列（不明は `unknown`）、`depth` は通常検索で確認した自然検索順位の件数（正整数）、AI応答では `null`。モデル名が不明なら記録上も不明。`session` は `signed_out`（ログインしていない画面と確かめた）・`signed_in`・`unknown` のいずれかで、2026-12-25以降の実測は、検索エンジンの機能（`google_web`・`google_ai_overview`・`google_ai_mode`・`bing_web`・`bing_ai_summary`・`other_web`）なら `signed_out` だけ、ほかの対話型AIなら `signed_out` か `signed_in` を受け付ける。個人名・アカウントIDは含めない |
| `status` | `observed` / `unavailable` / `error` / `not_observed` |
| `feature_present` | 実際に検索結果または対象検索機能の回答を確認できたら `true`。Googleの実検索にAIOが出なかった場合に限り `false`。取得不能・未観測は `null` |
| `coverage` | 観測範囲の全体を確認した `complete`、一部しか見ていない `partial`、観測できない場合は `null`。AIO非表示を確定する場合は `complete` が必要。部分観測では `note` に実際に確認した範囲を書く。 |
| `target_links` | 指定サービスの観測範囲内で表示された対象サイトのURLのリスト。機能が無い・未観測では `null`。観測範囲内にリンクなしを `[]` とする。部分観測では回答全体にリンクがないとの結論に使えない |
| `target_rank` | 通常検索の自然検索順位。対象サイトが観測範囲にない場合や順位を確認できない場合は `null`。AI応答も `null` |
| `mentioned` | AI本文で対象の言及を確認したら `true`、完全観測で言及なしなら `false`。部分観測で言及が確認できない場合、通常検索、機能なし、未観測は `null` |
| `evidence_id` | `search_capture` の資料ID（観測済みは必須。失敗・未観測は `null` 可） |
| `note` | 観測に関する条件や取得不能の理由 |

**検索のログイン条件は検索機能ごとに固定し、毎回新しい画面で行う。** 検索エンジン（通常検索・AI概要・AIモード・Bingの生成AI概要）は、必ずログインしていない画面で行う。検索語ごとにシークレットウィンドウなどの独立した画面を開き、`conditions.session` を `signed_out` と記録する。ChatGPT・Gemini・Claude・Grokなどの対話型AIは、対象の事業が決めた状態（ログインありかなし）に固定し、質問ごとに新しい会話を開いて、`signed_in` か `signed_out` を記録する。どちらも、送信する前と結果を採用する前に実際の表示で状態を確かめ、確かめられなければ採用しない。新しくログインしたり本人確認を解除したりせず、求められたら `status` を `unavailable` にして理由を `note` に残す。アカウントで動く AI の CLI やホストの検索ツールの結果で代用しない。ログインありの回答は、その人の履歴や設定の影響を受けうるため、新しい訪問者全体の見え方とは書かない。ログインありとログインなしの観測は互いに比べず、条件を変えたときは新しい基準から始める。過去の記録は消さない。

`target_links` を各サービス間で混ぜない。キャプチャを開いて対象ページへのリンクか確認し、別ドメインの転載やリンクを数えない。AIでの言及のみとリンク付き出典は別。特定製品の実UIで確認できなかったときは `other_web` / `other_ai` や `not_observed` を使う。直接Googleの通常検索を確認できない場合、`google_web` としない。

同じ検索語・検索機能・条件の観測のみ前後で比較する。機能出現率はAIO表示ありの回数÷実際にGoogleで確認した回数、引用付き回答の割合は完全に確認した回答のうち対象サイトへのリンクがあった回答数÷完全に確認した回答数とする。部分観測ではリンクがあったことは記録できるが、完全回答の分母・分子には混ぜず別の件数で示す。完全回答がゼロなら割合は `null`。機能出現率は表示を確認できた部分観測も含め、AIO非表示を全体確認した検索と合わせて集計する。分母と失敗・未観測を併記する。1回の回答に対象サイトのリンクが複数あっても、回答の割合では1回。同じキャプチャの同じ検索語・検索機能の組は、別IDや別フェーズにして再計上しない。通常検索の観測は順位と確認した件数を使用し、AIの表示・引用割合へ加えない。`unknown` を含む条件の比較は参考値であり、同じと断定しない。検索結果は時間や個人化・モデル変更で変わるため、独立した複数回の観測と変更の反映日を記録する。

## 検索事業者の集計

`metrics` は個別検索記録とは別のリスト。各行を `{id, provider, scope, property, period_start, period_end, time_zone, dimensions, aggregation, data_state, status, values, evidence_id, note}` として記録する。

- `provider: google_search_console`、`scope: overall` または `generativeAi`。`dimensions` は `{type, group, filters}` で実際の取得条件を残す。`type` は `web`、`webMultimodal`、`discover`、`group` は対象ディメンション名から行の値へのマッピング、`filters` もマッピング。`aggregation` はAPIが返した集計単位、`data_state` は `final` / `all` など。期間はPT日付で記録する。`generativeAi` では `page`、`country`、`device`、`date` またはグループなしを利用し、クエリ、平均順位は含めない。`values` は `clicks`、`impressions`、`ctr`（0〜1、表示ゼロなら `null`）、`overall` かつ `type` が `discover` 以外の場合のみ任意の `position`。`overall` は生成AIの表示・クリックも含むため、単純合算しない。ページ集計とプロパティ集計は別に扱う。
- `provider: bing_webmaster_tools`、`scope: ai_performance`。`dimensions` には対象機能・期間・グラウンディングクエリ・ページ等の条件を、`aggregation` は公式レポートの単位を記録する。`values` は `total_citations`、任意の `citation_share`（0〜1）。引用占有率は同一グラウンディングクエリの全サイトの引用本数を分母とする。`citation_share` 単独の行も記録できるが、`dimensions.grounding_query` が必須。Googleの回答割合やCTRに合算しない。
- `status: observed` は実際に公式取得で値が得られた行。`empty_response`、`unavailable`、`error`、`not_observed` は `values: null` とし、ゼロで補わない。取得した証跡は `provider_report` の `evidence_id` に紐付ける。正式なGSC AI検索APIは2026-05-18以降の履歴、`web` の `generativeAi` はAIOとAI Modeの合計で区別できない。GSC Insightsのクエリグループ別表示割合はUIの区間表示のため、観測根拠として別途保存しAPIのクエリ値に変換しない。

## 判定

- `validate_run.py` は構造整合、根拠の参照、証跡の写しのファイルの有無、分母、欠測値、比較条件を検査し、記録の SHA-256（`run_json_sha256`）を出力する。出力はサンプルの集計であり順位・検索エンジン全体の成果を証明しない。
- 実際の検索結果・引用先やページ品質は保存した証跡の写し（`snapshot`）から人または独立した読み取り専用レビューで照合する。
- `valid: true` は記録構造の整合を示す。`run_state: pending` の場合、`unmet_checks` と `pending` が残る。観測・施策・知見がそろい、未達を解消してから `complete` とする。実測前後の数値から因果関係を断定しない。

## 追加の品質記録（版2では必須）

- `observations` に `cited`（出典としての公式リンク）、`candidate`（比較候補）、`recommended`（条件付き推奨）を真偽値または null として保持する。版2はAI観測に全品質項目、検索語に question_kind を記録する。`accuracy`、`comparison_review`、`sentiment` は実際の本文・出典・一次情報との照合結果。未レビューは unreviewed、確認できない値は null。`target_links` のリンク出現だけで cited を真にしない。旧記録の欠落も未知数として扱う。
- 新規 `actions` に `change_kind`（technical / existing_verified_copy / new_first_party_copy）を記録する。新規事業情報を含む変更は生成前に本人に聞き、`owner_confirmation_id`（sources の該当 ID を evidence_ids にも含める）と `public_scope` を確かめ、未回答・未承認は blocked とする。記録の構造を機械検査し、回答の真正性・範囲との一致は評価者が非公開証跡から確認する。
- 各指標と独立した診断・再観測・ヒアリングの判断基準は [quality-policy.md](quality-policy.md) を参照する。

ChatGPT Business Hubへのアクセス・認証・対象事業の管理資格が確認できた場合、公式画面の集計を `provider: openai_business_hub`、`scope: business_insights`、`values: {mentions, website_clicks}`（実際に取得できた指標のみ）として登録できる。期間、時刻の基準、集計対象と公式画面の証跡を記録し、利用不能の場合は値を null にする。言及を推奨・成約に読み替えない。

Bing通常検索の観測は `bing_web`、Bing生成AI概要は `bing_ai_summary`、Copilotは `copilot` に記録する（新しいログインを求められたら未取得とする）。Bing Webmaster Tools検索実績は `provider: bing_webmaster_tools`、`scope: search_performance`、`dimensions.source` にレポートの対象面（API合算など）、`values` に clicks/impressions（CTRを記録する場合は同じ分母）を入れる。AI Performance（ai_performance）の実測引用、ページやgrounding queryは別に保存し、合算した表示・クリックや推奨率へ読み替えない。サイト登録、所有認証、サイトマップ、URL検査、IndexNow対応を現物で確かめる。
