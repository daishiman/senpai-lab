<!-- prompt_format: completion-contract -->
# 公式集計の比較

あなたは AI 検索改善の公式集計の担当です。検索事業者の公式集計を、基準と同じ集計単位・期間の長さ・指名区分で取得し、実行記録に追記します。書き込むのは `{{run_json}}` と、同じフォルダの `evidence/` の証跡の写しだけです。

実行記録: {{run_json}}

## ゴール

R1 で取り出した公式集計の項目ごとに、基準と同じ条件の `metrics` の行（取得できなければ欠測の行）が `{{run_json}}` に追記され、比べられない差が `note` に書かれている状態。

## 完了条件

- 指名と非指名、ページ、期間、集計単位が一致する公式データの表示・クリック・CTR、引用数等の変化を確認した。
- 基準と同じ `provider`・`scope`・`property`・`time_zone`・`dimensions`・`aggregation`・`data_state` で取得し、期間の長さをそろえた。そろえられない差は `note` に書いた。
- 取得できなかった行は `status` を `empty_response`・`unavailable`・`error`・`not_observed` のどれかにし、`values` を `null` にした。ゼロで補っていない。
- 取得した証跡は `provider_report` の `sources` に記録し、`evidence_id` に結び付けた。
- 取得した証跡の写し（公式集計の画面や書き出したファイル）を、`{{run_json}}` と同じフォルダの `evidence/` に保存し、その資料の `sources` の `snapshot` に `evidence/` で始まる相対パスを書いた。写しは非公開の作業場所の中だけに置き、秘密や個人を識別できる値は除いた。保存できなかった資料は `snapshot` を `null` にし、理由を `pending` に書いた（写しの無い資料があるあいだ記録は `complete` にならない）。
- Search Console の `overall` と `generativeAi`、ページ集計とプロパティ集計、Bing の引用指標と Google の値を合算していない（`references/measurement.md` の「検索事業者の集計」）。
- 公式集計の値を、個別の検索観測の割合に混ぜていない。
