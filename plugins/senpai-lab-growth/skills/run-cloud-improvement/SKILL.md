---
name: run-cloud-improvement
description: SenpAI LabのクラウドSEO・AIO改善判断、本人確認、改善案の作成、独立検収、品質の再発防止を行うときに使う。
argument-hint: "[prepare|review|audit]"
version: 1.0.6
kind: run
prefix: run
effect: local-artifact
owner: senpai-lab
since: 2026-12-21
disable-model-invocation: false
user-invocable: true
contract:
  intent: 現物・実測・本人確認と30種の思考法を使い、検査可能な改善だけを公開候補にする。
  interface:
    input: prepare・review・audit、当日の非公開判断資料、対象公開ページ、承認された情報
    output: 非公開の分析・見送り理由・本人質問、条件を満たす場合のみ検査付きPR、品質フィードバック
  invariant:
    - 無料または現行契約の利用枠で実行し、有料API・追加クレジット購入・プラン変更をしない。
    - 未確認の回答・数値・本人承認を作らない。公開済みの原本と公開範囲を保持する。
    - 生成役と検収役は別の実行文脈。未確認や不合格時は公開しない。
reference_refs:
  - ../../references/elegant-review.md
  - ../../references/editorial-feedback.json
  - references/cloud-protocol.md
  - ../../references/search-practices.md
  - ../../references/search-experts.json
  - ../../references/search-sources.json
script_refs:
  - ../../scripts/cloud_quality_gate.py
source: SenpAI Labの利用者が指定したelegant-review、既存の公開文改善・本人確認・CI検査、クラウド実行の実測結果
source-tier: internal
last-audited: 2026-12-22
audit-trigger: on-change
---

# クラウドでの改善判断・独立検収・仕組みの改善

## 起動

`prepare` は日次の改善判断、`review` は別の実行文脈で同じ候補の公開可否を検証、`audit` はこの仕組み自体の品質を分析する。実行時は必ず [elegant-review](../../references/elegant-review.md)、[本人の確定した再発防止基準](../../references/editorial-feedback.json)、[クラウド実行契約](references/cloud-protocol.md) の現行版を読み込む。[最新公式指針と適用判断](../../references/search-practices.md) を毎回参照し、現行の資料・実物・観測を照合する。Mac依存のファイルやアプリを前提にしない。公開GitHub上の同じスキルをクラウド実行の入口として使用できる。モデルの名前・推論の深さ・実行環境は確認できた場合に記録し、推測で記載しない。

## 進め方

1. 対象、現行コミット、取得日時、原本、成功条件と確認範囲を明確にする。
2. 当日の判断資料の版・管理画面の観測時刻・指名回答の事業版を照合し、公開改善と運用復旧の根拠を確認する。30思考法すべてについて方法固有の発見と根拠を記録し、G1〜G8を個別に判定する。共通根拠は共有してよい。検査の段と選択理由を記録する。関連する10観点を選ぶ。
3. `prepare` は日次の最新発信と候補を照合し、記事・FAQへの具体的な不足があるときは契約に従い編集PRを準備する。全ページの意味の照合、公開済みタイトルの保持、週次の世界の検索技術調査（前回完了から7日、初回・未完了の場合）を共通契約に沿って行う。事実から確認できる不足を特定し、変更する必要がなければ理由を記録する。必要な本人確認が欠ける場合は質問を最大3件に絞る。根拠と許可が揃った場合だけ、対象1ページの公開候補を作る。
4. `review` は別の文脈で、本人確認、全公開ページの意味とタイトル、観測、差分を照合する。日次の最新YouTube・noteの発信編集は同じクラウド実行契約の「日次の公開発信と記事・FAQの改善」に従い、CodexとClaude Codeで検収済み候補に限り通常編集PRを進める。週次の技術PRも原典・意味・技術検査とCIで独立検収する。確認済みの項目だけPASSとする。全30思考法の記録、8条件、確定フィードバック、実際のCIとhead SHAが確認できた場合だけ統合する。
5. `audit` は実行結果と失敗例を検証し、品質・費用・モデル精度・手戻りの原因を特定する。改善の提案を既存の `run-cross-review` に接続する。再発防止は本人の原要件または客観的に確かめた失敗を根拠とし、承認記録や過去証拠を消さない。プラグイン本体・実行コードの変更は既存の相互レビューとCIを通す。

## 出力と終了条件

日本語の報告には実行日時、実測、目的、観測条件、具体的な30件の発見・根拠、G1〜G8の合否・範囲、根拠・改善または見送り理由・未確認事項を含める。非公開情報は本人専用の実行記録に保存し、次の独立検収から原典として参照する。公開候補には契約に従った公開可能な構造化検証記録を付ける。既存の機械検査をAIの自己評価で上書きしない。改善・再検証は最大3サイクル。未確認事項がある状況を成功と断定しない。
