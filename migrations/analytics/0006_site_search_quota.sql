CREATE TABLE IF NOT EXISTS site_search_quota (
  day TEXT PRIMARY KEY NOT NULL,
  used INTEGER NOT NULL CHECK (used >= 0),
  hour INTEGER NOT NULL,
  hour_used INTEGER NOT NULL CHECK (hour_used >= 0),
  minute INTEGER NOT NULL,
  minute_used INTEGER NOT NULL CHECK (minute_used >= 0)
);
