# senpai-lab 改善ナレッジ

`local/` に日次のアクセス・検索集計、期間比較、週次読みものの出典評価、改善の判断と結果を保存します。公開リポジトリからは除外する管理者用の記録です。認証情報は `~/.senpai-lab/` またはGoogleの認証環境で管理します。

日付・取得元ごとに記録し、取得できた期間を比較します。接続前、取得失敗、取得制限はそれぞれ状態として記録します。過去の改善理由と結果を次回の分析に使用します。

監視する項目の定義は [monitoring/](monitoring/README.md) で Git 管理します。観測値は `local/analytics-history.sqlite3` に貯めます。

ページを改善するときは、[ページ設計とヒアリングの確認基準](../plugins/senpai-lab-growth/skills/run-cross-review/references/site-review-guide.md) と [30種の思考法・4条件の定義](../plugins/senpai-lab-growth/skills/run-cross-review/references/thinking-methods.json) を使います。参考サイトの構成、確認できた自社の事実、未確認のヒアリング項目、実際の表示検査を記録し、次回のレビューに引き継ぎます。

[実行方法](../plugins/senpai-lab-growth/README.md)

AI検索と記事の継続改善は [検索・AIOのナレッジ](aio/README.md) に、採用した根拠・記事作成基準・効果判定を [記事とAIOの根拠](aio/記事とAIOの根拠.md) に保管します。
