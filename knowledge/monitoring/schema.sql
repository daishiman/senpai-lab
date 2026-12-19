-- senpai-lab 監視・分析の蓄積DB。SQLite（ローカル）と Cloudflare D1 の両方で使える構文だけを使う。
-- 値はすべて knowledge/local/analytics-history.sqlite3 に保存し、Gitには入れない（公開リポジトリのため）。
-- 取得できなかった日は行を作らない。0 と「未取得」を混同しない。

CREATE TABLE IF NOT EXISTS ingested_files (
  path TEXT PRIMARY KEY,
  digest TEXT NOT NULL,
  ingested_at TEXT NOT NULL
);

-- 日ごとの合計値（GA4のセッション・閲覧数、検索の表示・クリック、生成AI面の表示・クリック）
CREATE TABLE IF NOT EXISTS daily_metrics (
  day TEXT NOT NULL,
  source TEXT NOT NULL,
  metric TEXT NOT NULL,
  value REAL NOT NULL,
  PRIMARY KEY (day, source, metric)
);

-- 検索のページ別（scope: overall | generativeAi）
CREATE TABLE IF NOT EXISTS search_pages (
  day TEXT NOT NULL,
  scope TEXT NOT NULL,
  page TEXT NOT NULL,
  impressions INTEGER NOT NULL,
  clicks INTEGER NOT NULL,
  PRIMARY KEY (day, scope, page)
);

-- 検索語×ページ
CREATE TABLE IF NOT EXISTS search_queries (
  day TEXT NOT NULL,
  page TEXT NOT NULL,
  query TEXT NOT NULL,
  impressions INTEGER NOT NULL,
  clicks INTEGER NOT NULL,
  PRIMARY KEY (day, page, query)
);

-- 流入元（GA4のセッションの参照元 / メディア）
CREATE TABLE IF NOT EXISTS traffic_sources (
  day TEXT NOT NULL,
  source TEXT NOT NULL,
  medium TEXT NOT NULL,
  sessions INTEGER NOT NULL,
  PRIMARY KEY (day, source, medium)
);

-- 日次収集・週次記事・改善・AIO観測・公開処理の結果
CREATE TABLE IF NOT EXISTS job_runs (
  kind TEXT NOT NULL,
  run_key TEXT NOT NULL,
  status TEXT NOT NULL,
  detail TEXT NOT NULL,
  payload TEXT NOT NULL,
  PRIMARY KEY (kind, run_key)
);

-- 稼働監視（公開先・ビルド・CI・保存領域・ブラウザー検査など）の各回の結果
CREATE TABLE IF NOT EXISTS monitor_checks (
  checked_at TEXT NOT NULL,
  check_key TEXT NOT NULL,
  label TEXT NOT NULL,
  status TEXT NOT NULL,
  detail TEXT NOT NULL,
  PRIMARY KEY (checked_at, check_key)
);

-- 次の施策（日ごとの順位の移り変わりを残す）
CREATE TABLE IF NOT EXISTS recommendations (
  generated_on TEXT NOT NULL,
  rank INTEGER NOT NULL,
  rec_id TEXT NOT NULL,
  area TEXT NOT NULL,
  title TEXT NOT NULL,
  priority INTEGER,
  effort TEXT NOT NULL,
  automation TEXT NOT NULL,
  payload TEXT NOT NULL,
  PRIMARY KEY (generated_on, rec_id)
);

-- Claude Code・Codex・Grokの相互レビュー
CREATE TABLE IF NOT EXISTS review_runs (
  stamp TEXT PRIMARY KEY,
  created TEXT NOT NULL,
  files INTEGER NOT NULL,
  tests_ok INTEGER,
  gap_verdict TEXT,
  missing INTEGER
);

CREATE TABLE IF NOT EXISTS review_findings (
  stamp TEXT NOT NULL,
  agent TEXT NOT NULL,
  finding_id TEXT NOT NULL,
  severity TEXT NOT NULL,
  category TEXT NOT NULL,
  file TEXT NOT NULL,
  line INTEGER NOT NULL,
  problem TEXT NOT NULL,
  fix TEXT NOT NULL,
  PRIMARY KEY (stamp, agent, finding_id)
);

CREATE TABLE IF NOT EXISTS review_tasks (
  stamp TEXT NOT NULL,
  task_id TEXT NOT NULL,
  title TEXT NOT NULL,
  severity TEXT NOT NULL,
  decision TEXT NOT NULL,
  assignee TEXT NOT NULL,
  files TEXT NOT NULL,
  sources TEXT NOT NULL,
  PRIMARY KEY (stamp, task_id)
);

CREATE INDEX IF NOT EXISTS search_queries_query ON search_queries (query, day);
CREATE INDEX IF NOT EXISTS monitor_checks_key ON monitor_checks (check_key, checked_at);
CREATE INDEX IF NOT EXISTS recommendations_rec ON recommendations (rec_id, generated_on);
