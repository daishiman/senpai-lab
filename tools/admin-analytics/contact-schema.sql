-- migrations/contacts/0001_contacts.sql から生成。直接編集しないでください。
-- 問い合わせ・連絡者の蓄積スキーマ（D1 ADMIN_CONTACTS バインディング）
-- 分析用の ADMIN_ANALYTICS（KV）とは完全に分離する。
-- 個人情報を含むため、公開ページや AI 分析には混入させない。

-- 連絡者（顧客）マスタ
CREATE TABLE IF NOT EXISTS people (
  id            TEXT PRIMARY KEY,                -- UUID v4
  name          TEXT NOT NULL DEFAULT '',
  email         TEXT,
  phone         TEXT,
  line_user_id  TEXT,
  line_display_name TEXT,
  note          TEXT DEFAULT '',
  first_contact_at TEXT NOT NULL,                -- ISO 8601
  last_contact_at  TEXT NOT NULL,                -- ISO 8601
  created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  updated_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_people_email ON people(email) WHERE email IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS idx_people_line  ON people(line_user_id) WHERE line_user_id IS NOT NULL;

-- 個別の問い合わせ・受信メッセージ
CREATE TABLE IF NOT EXISTS contacts (
  id            TEXT PRIMARY KEY,                -- UUID v4
  source        TEXT NOT NULL CHECK(source IN ('google_form','line','manual')),
  source_id     TEXT,                            -- 外部ID（冪等性キー）
  person_id     TEXT REFERENCES people(id),
  name          TEXT NOT NULL DEFAULT '',
  email         TEXT,
  subject       TEXT DEFAULT '',
  body          TEXT NOT NULL DEFAULT '',
  status        TEXT NOT NULL DEFAULT 'new' CHECK(status IN ('new','in_progress','resolved','archived')),
  received_at   TEXT NOT NULL,                   -- 外部での受信時刻 ISO 8601
  created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  updated_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  metadata      TEXT DEFAULT '{}'                -- JSON: フォーム回答の追加フィールド等
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_contacts_source ON contacts(source, source_id) WHERE source_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_contacts_person   ON contacts(person_id) WHERE person_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_contacts_status   ON contacts(status);
CREATE INDEX IF NOT EXISTS idx_contacts_received ON contacts(received_at);

-- LINE Webhook イベント（冪等性・送信取消の追跡）
CREATE TABLE IF NOT EXISTS line_events (
  id            TEXT PRIMARY KEY,                -- UUID v4
  message_id    TEXT UNIQUE,                     -- LINE メッセージID
  event_type    TEXT NOT NULL,                   -- message, unsend, follow, unfollow 等
  user_id       TEXT NOT NULL,
  reply_token   TEXT,                            -- 保存のみ。返信には使用しない
  timestamp     INTEGER NOT NULL,                -- LINE のミリ秒タイムスタンプ
  payload       TEXT NOT NULL DEFAULT '{}',      -- イベント全体の JSON
  unsent        INTEGER NOT NULL DEFAULT 0,      -- 1 = 送信取消済み
  created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS idx_line_events_user ON line_events(user_id);
