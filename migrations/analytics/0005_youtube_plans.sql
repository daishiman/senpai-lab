CREATE TABLE IF NOT EXISTS youtube_plans (
  id TEXT PRIMARY KEY NOT NULL,
  script_data TEXT NOT NULL CHECK (json_valid(script_data)),
  initial_flag INTEGER NOT NULL CHECK (initial_flag IN (0, 1))
);

CREATE TABLE IF NOT EXISTS youtube_plan_events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  plan_id TEXT NOT NULL REFERENCES youtube_plans(id),
  revision TEXT NOT NULL UNIQUE,
  checked INTEGER NOT NULL CHECK (checked IN (0, 1)),
  measured TEXT NOT NULL CHECK (json_valid(measured)),
  recorded_on TEXT,
  at_utc TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS youtube_plan_recent ON youtube_plan_events(plan_id, seq DESC);
