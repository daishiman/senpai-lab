-- created はサーバーで保存した時刻（Unix ミリ秒）。
CREATE TABLE IF NOT EXISTS estimates (
  id TEXT PRIMARY KEY NOT NULL,
  created INTEGER NOT NULL,
  version INTEGER NOT NULL,
  conditions TEXT NOT NULL,
  result TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT '試算' CHECK (kind IN ('試算','実測入力','参考例'))
);

CREATE INDEX IF NOT EXISTS estimates_created_id ON estimates (created DESC, id DESC);

CREATE INDEX IF NOT EXISTS estimates_kind_created ON estimates (kind, created DESC, id DESC);
