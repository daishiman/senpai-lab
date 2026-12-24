# assign-aio-evaluator の契約

## 責務の境界

| 確かめること | 担当 | 方法 |
|---|---|---|
| 記録の形・ID・根拠の参照先と種別・一次情報の locator・表に当たる回答のページの種別・証跡の写しの置き場・観測条件の8項目・欠測・分母・重複計上・complete の未達 | `validate_run.py` | 機械検査（AIO-001） |
| 再観測（`followup`）の検索サービス・場所・言語・デバイス・モード・ログインの有無が基準と一致し、基準の実測がある | `validate_run.py` | 機械検査（AIO-014） |
| 公開状態の診断・検索意図・検索機能の取り違え・根拠と文の対応・事業の事実・禁じ手・施策の検査・承認・秘密・知見・集計の比べ方・因果・確度の更新・API キーを使わないこと | 本評価者 | run.json と証跡の写しを読んで判定（AIO-002〜013・015〜017） |
| 判定が今の run.json（SHA-256）に対して規則を各1回理由つきで判定し、機械検査の結果・当てはまり方（`applies_if`）・指摘の付け方・verdict の決め方と一致する | `check_verdict.py` | 機械検査（評価者が返す前に自分の判定に対して実行する） |
| 直すこと・利用者への報告・記録の更新 | 呼出元（run-improve-aio・run-observe-aio） | 判定の `findings[].return_to` に従って局面を選ぶ |

評価者は判定だけを行い、直さない。書き手（呼出元）と判定者を分けることで、自分の成果物を甘く見る偏りを避ける。規則どうしで同じことを二度確かめない。根拠の参照先の種別は AIO-001 が、文が根拠の内容と合っているかは AIO-006 が受け持つ。AI の回答や検索結果の写しの `kind` は、URL が表に当たる資料なら AIO-001 が機械で拒み、表に当たらない URL と URL の無い写しなら AIO-006 が読む。

## 入力

呼出元は次の2つだけを渡す。呼出元の判断の経緯は渡さない。

- `skill`: `run-improve-aio` か `run-observe-aio`
- `run_json`: 実行記録の絶対パス（run-improve-aio は非公開の作業場所の `run.json`、run-observe-aio は引数で受け取った `run.json`）

## 機械検査の終了コード

| スクリプト | 0 | 1 | 2 |
|---|---|---|---|
| `validate_run.py <run.json>` | 記録の形が通った（未達は `unmet_checks` に出る） | 記録が読めないか形が違う（`error` に理由。complete なのに未達があるときも1） | 引数の誤り（argparse） |
| `check_verdict.py <verdict.json か -> [--run <run.json>]` | 判定が規則・機械検査・決め方と一致 | 判定に誤りがある（`errors` に理由） | 判定・規則・記録・局面の定義が読めない |

validate_run.py の出力の `run_json_sha256` は判定の `target.run_json_sha256` に写す。check_verdict.py は今の run.json の SHA-256 と照合し、判定のあとに記録が変わっていれば終了コード1を返す。

validate_run.py を実行できない（Python がない）ときは、`mechanical[0].exit_code` を `null`、`unmet_checks` を空、`error` に理由、`target.run_json_sha256` を `null` にし、AIO-001 と AIO-014 を `skip` にする。`verdict` は `pass` にならない。

## 判定の決め方

- `pass`: 規則がすべて `pass` か `not_applicable` で、validate_run.py の終了コードが0。`run_state` が `pending` でも、未達が `pending` に具体的に書かれていれば（AIO-002）`pass` になる。完了かどうかは `run_state` が表す。
- `blocked`: `return_to` が `user` の指摘が1件以上ある。呼出元は利用者の判断を待つ。
- `needs_work`: 上のどちらでもない。呼出元は `return_to` の局面へ戻り、修正できる項目だけを1回直す。
- `skip` だけで `needs_work` になったとき: 評価者は、補える `skip` に写しを作る局面を `return_to` に書いた指摘を付ける。呼出元はその局面へ戻る。指摘がなければ `reason` に書かれた足りない証跡を作る局面へ戻る（run-improve-aio は `diagnose`・`observe`・`evidence`・`verify`、run-observe-aio は `reobserve`・`metrics`）。戻る局面を決められなければ利用者に尋ねる。

## 当てはまり方

- `targets` に対象のスキルがない規則は `not_applicable`。
- `conditional` が true の規則は、`applies_when` に当たらなければ `not_applicable`。false の規則は、対象のスキルでは `not_applicable` にせず判定する（check_verdict.py が確かめる）。
- `applies_if` は機械で決められる適用条件（`run.json` の項目が空でない、または値が同じ）。validate_run.py の終了コードが0のとき、check_verdict.py は条件が成り立つ規則の `not_applicable` と、成り立たない規則の `not_applicable` 以外を誤りにする。
- machine の規則の状態は `check_verdict.py` が validate_run.py の実際の結果から決め直し、食い違えば終了コード1を返す。

## 製品ごとの起動

- Claude Code: frontmatter の `context: fork` と `agent: general-purpose` で別文脈になる。道具は `Read`・`Glob`・`Grep` と、validate_run.py・check_verdict.py を呼ぶ `Bash` だけ。2つとも読み取りだけで、記録と証跡を書き換えない。
- Codex・Grok・Antigravity: 呼出元が新しいセッションを読み取り専用で起動し、`prompts/R1-evaluate.md` に `skill`・`run_json`・`plugin_root` を埋めて渡す。
- どの製品でも、AI の CLI と別セッションはサブスクリプションのログインで起動し、API キーの環境変数を設定も要求もしない。キーしか無い環境では起動せず、評価を未検査として報告する（AIO-017）。検索の観測はこの決まりの対象ではなく、検索機能ごとのログイン条件（[measurement.md](../../../references/measurement.md)）に従う。

## 機械検査の限界

- validate_run.py は記録の形と参照、証跡の写し（`sources[].snapshot`）が run.json と同じフォルダの `evidence/` の下にあるかを確かめるだけで、写しの中身（実際の検索結果・引用の有無・ページの本文）を開かない。中身は評価者が `snapshot` の写しを読んで判定する。
- 写しが無く外部のページだけのとき、評価者は開き直さない。該当する規則を `skip` にし、保存されていないことを `reason` に書き、写しを作る局面を `return_to` に書いた指摘を付ける。写しの無い資料があるあいだ、記録は `complete` にならない（validate_run.py の `unmet_checks` に出る）。
- AIO-014 が照合するのは `service`・`region`・`language`・`device`・`mode`・`session` で、`model` は比べない。モデルの更新は、AIO-013・015 で書き方として確かめる。2026-12-25以降の実測のうち、検索エンジンの機能で `signed_out` でないもの、対話型AIで `session` が `signed_out`・`signed_in` のどちらでもないものは、validate_run.py が終了コード1で拒む（AIO-001）。
