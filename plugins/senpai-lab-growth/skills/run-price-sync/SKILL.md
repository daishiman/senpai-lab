---
name: run-price-sync
description: 社内の単価表（Googleスプレッドシート）とHPの料金をそろえるときに使う。料金・契約期間・運用支援の金額を変えたとき、単価表を直したとき、HPの料金表示を直したとき、両方が一致しているか確かめたいとき。
argument-hint: "[check|apply]"
version: 1.0.0
kind: run
prefix: run
effect: local-artifact
owner: senpai-lab
since: 2026-12-25
disable-model-invocation: false
user-invocable: true
contract:
  intent: 単価表を大元に、シートとHPの料金を食い違いなく保つ。
  interface:
    command: "python3 $PLUGIN_ROOT/scripts/run.py --repo-root <repo> prices {connect|check|apply}"
    input: 登録済みの単価表、対象リポジトリのルート、利用者の依頼
    output: 照合の結果、HPの原稿（site/src/data/site.json）の金額・期間、確認用サーバーのURL
  invariant:
    - 金額と期間を決めるのは本人。シートに本人が入れた値か、本人の明示の指示だけを反映する。
    - シートのURL・時給・工数・利益などの内訳を、HP・Git・PRの説明に書かない。
    - コミットと公開は、本人が確認用サーバーで見て承認した後に行う。
script_refs:
  - ../../scripts/run.py
source: 2026-12-25の本人の依頼（単価表とHPを相互に反映し、スキルとプラグインに組み込む）
source-tier: internal
last-audited: 2026-12-25
audit-trigger: on-change
---

# 単価表とHPの料金をそろえる

大元は単価表。HPの料金の正本は `site/src/data/site.json` で、ページ・よくある質問・構造化データはここから金額を読む。
定期ジョブはこのスキルを実行しない。`run-maintain-site` と `run-cross-review` が料金を変えない決まりもそのまま。

## 1. 照合する

```sh
python3 "$PLUGIN_ROOT/scripts/run.py" --repo-root "$REPO" prices check
```

終了コードは、0がすべて一致、1が違いまたは以前の金額の残りあり、2が照合できない。
シートはOrcaのログイン済みの画面から読む。Orcaを使えないときは、Excel形式で保存したファイルを `--xlsx` で渡す。初回だけ `prices connect --url <単価表のURL>` で登録する。

## 2. 変わった側に応じて直す

| 照合の結果 | すること |
|---|---|
| シートが変わった | `prices apply` でHPの原稿へ反映する |
| HPだけが変わった | 本人の決定かを確かめ、シートの黄色のセルを直してから `check` し直す |
| 両方が変わった | 2つの値を示し、本人に選んでもらう。シートを選んだときだけ `prices apply --prefer-sheet` を使う |
| 以前の金額が残っている | 示された文を今の金額へ直す。経緯として残す行は、日付を付けて記録にする |

シートを直すときの決まり：

- 直すのは黄色のセルだけ。金額の計算式は上書きしない。
- 計算で出している金額を変えたいと言われたら、元のどの値を変えるかを本人に聞く。
- 直すセルだけを1つずつ書き換える。Excelファイルの取り込みで全体を置き換えると、本人が同じ時間に入れた値が消える。
- 書き込む前と後のシートを比べ、変えたセルが予定どおりか、エラーや負の数が出ていないかを見る。
- 見出しの頭の言葉（「公開料金（」「最低」「運用・保守」など）は変えない。照合がこの言葉で行と列を探している。
- 直した後、「根拠と履歴」の経緯に、日付・変更・理由の行を足す。説明の文に数値を直接書かず、セルを参照する式にする。

道具が照合する期間は、開発・導入支援の最低契約期間。運用支援は1か月ごとの更新で、HPに期間の数字がないため金額だけを照合する。標準の支援期間は照合の対象外なので、「運用と効果の試算」とHPを人が見比べる。

契約期間を変えたときは、「3か月」などの文がHPに残っていないかも検索する。支援の内容や文面の改良は金額と違って自動では写らないため、シートの「含むもの」とHPの説明を読み比べ、食い違いを本人に示す。

## 3. 確かめる

1. `npm --prefix site run check`、`npm --prefix site run build`、`python3 tools/aio/公開前チェック.py` を通す。
2. 確認用サーバーで、`/services/`、変えたサービスのページ、`/contact/`、`/faq/` の金額を実際に見る。
3. もう一度 `prices check` を実行し、終了コード0を確かめる。

## 4. 報告する

変わった金額（前 → 後）、直したページのURL、残っている確認を短く伝える。公開は本人の承認を待つ。
`run.py status` の「単価表とHPの料金」には、最後に見たシートとの比較が出る。シート自体は読みに行かないため、確認の日時も合わせて見る。
