# 形式検証

仕様の正本はプラグイン直下の [formal/README.md](../../../formal/README.md) です。このファイルは場所を示すだけで、状態機械そのものは持ちません。

## 評価結果の保存

評価者は読み取り専用で、記録を書きません。呼出元が `record-evaluation` で `verify/evaluation.json` に保存します。

- 評価を始める前に、呼出元は今の `verify/checks.json` から次の値を写して固定する。
  - `run_id`: 実行ID（記録フォルダの名前）
  - `target`: `{"skill": "run-cross-review", "run_dir": <記録フォルダの相対パス>}`
  - `patch_sha256`: `checks.json` の `patch_sha256`（検証した `verify/merged.patch` の SHA-256）
  - `inputs`: `checks.json` の `inputs`
  - `checks_sha256`: `checks.json` そのものの SHA-256
- 評価が終わったら、固定した値に評価者の判定を `result` として加え、`record-evaluation --result` に渡す。判定は `result.verdict` にあり、`pass`・`needs_work`・`blocked` のどれかである。
- `record-evaluation` は、古い `evaluation.json` を先に消す。次に `gate` を確かめ、`check_verdict.validate(result)` で判定を確かめる。固定した値が今の `checks.json` と一致するときだけ保存する。`verdict` が `pass` でなければ、保存したうえで不合格として止まる。

## 反映の前の照合

`apply` は、`gate` が通り、`evaluation.json` が次をすべて満たすときだけ反映します。

- `result.verdict` が `pass` で、`check_verdict.validate(result)` に問題がない。
- `run_id` と `target` が今の記録フォルダと一致する。
- `patch_sha256` が `checks.json` の値と今の `merged.patch` の両方と一致する。
- `inputs` が `checks.json` の値と今の段階の記録の両方と一致する。
- `checks_sha256` が今の `checks.json` の SHA-256 と一致する。

`verify` は `evaluation.json` を消しません。やり直しの `verify` で `checks.json` が書き直されると `checks_sha256` が変わるので、古い `pass` では反映しません。形式モデルでは、この性質を `NoStalePassApply` として確かめます。
