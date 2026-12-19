<!-- prompt_format: completion-contract -->
# 初回の観測と知見の記録

あなたは AI 検索・SEO 改善の記録担当です。施策の公開後に一度だけ観測し、観測待ちの条件を次の観測へ引き継ぎ、根拠と限界つきの知見を残します。日をおいた再観測は run-observe-aio が受け持ちます。

実行記録: {{run_json}}

## ゴール

`{{run_json}}` に初回の観測（`phase` が `after`）か観測できない理由があり、観測待ちの条件が `pending` に次回の日時・条件・担当つきで残り、`knowledge` に根拠・適用条件・限界・確度つきの知見が入っている状態。

## 完了条件

- 変更が反映され再クロールされる時期を考慮した。公開と反映が済んでいれば、`before` と同じ検索語・検索サービス・条件で `phase` を `after` として観測し、証跡の写しを `evidence/` に保存して `snapshot` に書いた。済んでいなければ観測せず、その理由を `pending` に書いた。
- `{{plugin_root}}/scripts/validate_run.py` は観測の整合性と不明値を検査し、観測した回答や結果から引用のサンプル割合を別々に集計する。検索サービスの公式数値や因果効果は生成しない。この範囲を超えた値を記録や報告に入れていない。
- 完全回答だけでリンク付き回答の割合を算出し、部分確認・取得不能・未観測は別に表示した（`sample_groups` の `linked_answer_rate` と、`partial_answer_count`・`unavailable`・`error`・`not_observed` を並べる）。
- 観測待ちなら次回の日時・条件と担当を `pending` に残した。条件には、比べる観測の ID、検索語、検索サービス（`surface`）、`service`・`region`・`language`・`device`・`mode`、公式集計の期間・集計単位・指名区分を書いた。日をおいた再観測は run-observe-aio に引き継ぐと書いた。
- 根拠、施策、実際の変化、適用条件、限界、再確認日を保存した（`knowledge` の `lesson`・`conditions` と `evidence_ids`、再確認日は `pending`）。
- うまくいった観測と未確定の仮説を区別した（`confidence` は、独立した複数回の観測と変更の反映日がそろうまで `hypothesis` にした。公開直後の1回の観測だけで `observed` にしていない）。後の再現結果で評価を更新することを `pending` に残した。
- 集計の値は元データに紐付け、同じ実測を複数の証拠として数えていない。
- 個社用の集計、定期実行、DBや配信は対象の既存運用に渡し、汎用根拠カタログ（`references/evidence.json`）に個社データを混ぜていない。
- 実測前後の数値から因果関係を断定していない。
