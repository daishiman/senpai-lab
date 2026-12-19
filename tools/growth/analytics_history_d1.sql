-- migrations/analytics/0001_analytics_history.sql から生成。直接編集しないでください。
-- Cloudflare D1用。Pages/Workers binding名は ANALYTICS_HISTORY_DB。
-- ローカルSQLiteと同じ複合キーで、既存JSONの原本は引き続きローカルに保持する。
CREATE TABLE IF NOT EXISTS daily_aggregates (
    day TEXT NOT NULL,
    origin TEXT NOT NULL,
    scope TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (day, origin, scope)
);

CREATE TABLE IF NOT EXISTS analyses (
    end TEXT NOT NULL,
    origin TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (end, origin, kind)
);

CREATE TABLE IF NOT EXISTS monitor_snapshots (
    kind TEXT NOT NULL,
    record_key TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (kind, record_key)
);
