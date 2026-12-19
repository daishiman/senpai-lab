-- 監視の最新記録を少ない読み取り行数で取得する。
CREATE INDEX IF NOT EXISTS idx_monitor_snapshots_kind_time ON monitor_snapshots(kind,updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_operation_runs_checked_at ON operation_runs(checked_at DESC);
