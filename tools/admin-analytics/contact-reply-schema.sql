-- migrations/contacts/0003_contact_replies.sql から生成。直接編集しないでください。
-- 管理者の返信。1件は送信操作（UUID）。受付記録・相談件数とは独立。
-- 日時は UTC ISO 8601。管理者限定の ADMIN_CONTACTS に保存する。
CREATE TABLE IF NOT EXISTS contact_replies (
  id TEXT PRIMARY KEY,
  contact_id TEXT NOT NULL REFERENCES contacts(id),
  recipient TEXT NOT NULL,
  subject TEXT NOT NULL,
  body TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('sending','sent','failed','uncertain')),
  provider_id TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_contact_replies_contact ON contact_replies(contact_id, created_at DESC);

-- AI利用量のみ記録。問い合わせ本文・生成文・APIの応答は記録しない。
CREATE TABLE IF NOT EXISTS contact_ai_usage (
  id TEXT PRIMARY KEY,
  model TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('started','completed','failed')),
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_contact_ai_usage_date ON contact_ai_usage(created_at);

-- 既存返信テーブルに非破壊で追加。従来の履歴は配送詳細なしのまま表示可能。
CREATE TABLE IF NOT EXISTS contact_reply_delivery (
  reply_id TEXT PRIMARY KEY REFERENCES contact_replies(id),
  mode TEXT NOT NULL CHECK(mode IN ('both','self')),
  bcc TEXT,
  thread_id TEXT
);

-- Codex専用の非同期キュー。入力は伏せ字済み、完了・最終失敗時に消去。
CREATE TABLE IF NOT EXISTS contact_ai_requests (
  id TEXT PRIMARY KEY,
  contact_id TEXT NOT NULL REFERENCES contacts(id),
  status TEXT NOT NULL CHECK(status IN ('queued','running','completed','failed')),
  input_json TEXT NOT NULL,
  draft_subject TEXT,
  draft_body TEXT,
  attempt INTEGER NOT NULL DEFAULT 0,
  available_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  lease_token TEXT,
  lease_expires_at TEXT,
  error_code TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_contact_ai_one_active ON contact_ai_requests(contact_id) WHERE status IN ('queued','running');
CREATE INDEX IF NOT EXISTS idx_contact_ai_claim ON contact_ai_requests(status,available_at,lease_expires_at);
CREATE INDEX IF NOT EXISTS idx_contact_ai_contact ON contact_ai_requests(contact_id,created_at DESC);
CREATE INDEX IF NOT EXISTS idx_contact_ai_created ON contact_ai_requests(created_at);

-- Gmailの実受信IDとスレッド。既存contactsのsource制約を変えず同じ顧客履歴へ紐付ける。
CREATE TABLE IF NOT EXISTS contact_gmail_messages (
  message_id TEXT PRIMARY KEY,
  contact_id TEXT NOT NULL UNIQUE REFERENCES contacts(id),
  thread_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_contact_gmail_thread ON contact_gmail_messages(thread_id);
