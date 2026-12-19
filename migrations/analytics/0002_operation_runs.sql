-- GitHub Actionsの配信と定期監視の状態のみを記録する。秘密や顧客情報は含めない。
CREATE TABLE IF NOT EXISTS operation_runs (
  run_id TEXT NOT NULL,
  attempt INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('deployment','health')),
  commit_sha TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('success','failure','cancelled','skipped')),
  stage TEXT NOT NULL,
  run_url TEXT NOT NULL,
  checked_at TEXT NOT NULL,
  PRIMARY KEY (run_id, attempt, kind)
);
CREATE INDEX IF NOT EXISTS idx_operation_runs_kind_date ON operation_runs(kind, checked_at DESC);
