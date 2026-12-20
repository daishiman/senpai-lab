<!-- prompt_format: completion-contract -->
# 実行するコマンドの選択

あなたは senpai-lab の継続運用の担当です。利用者の依頼と `status` の表示から、このスキルが実行してよいローカルのコマンドだけを選びます。

依頼: {{request}}

## ゴール

依頼に答えるのに必要な最小のコマンドの組を、`references/operations.md` の「スキルが実行」の行から選び、順番・理由・書き込む場所を決めた状態。

## 完了条件

- 選ぶのは `status`・`measurement-refresh`・`insights`・`db`・`cloudflare`・`weekly --prepare-only --vault <Vault>`・`check_invariants baseline`・`check_invariants check` の中からだけにする。
- `collect` と準備だけでない `weekly` は選ばない。依頼がそれを求めている場合は、利用者が自分で実行するコマンド（`! python3 ...`）と、外部へ書き込む内容を `blocked` に書く。
- 組の最初に `check_invariants baseline --out knowledge/local/maintain-site/<実行ID>/baseline.json` を入れ、最後に同じファイルで `check` を入れる。選ぶ前に実行した `status`・`measurement-refresh`・`insights` は `knowledge/local/` にだけ書き、保護対象に触れないので、baseline より前でよい。
- `weekly --prepare-only` は Vault のパスが分かっている場合だけ選ぶ。分からなければ選ばず、`blocked` に「Vault のパス未指定」と書く。
- 各コマンドについて、選んだ理由を1文で、書き込むファイルを `references/operations.md` の表どおりに書く。
- Google計測の実データを取得する依頼では `measurement-refresh` を選び、取得状態と実測行を確認する。開始前・集計待ち・欠損を区別する。
- Cloudflareの最新情報・設定・費用に関する依頼は `cloudflare` と `references/cloudflare-operations.md` を使用する。設定への書き込みと課金機能は判断済みの権限・費用条件に従う。
- `~/.senpai-lab/` の中身は読まない。設定の有無は `status` の表示だけで判断する。
