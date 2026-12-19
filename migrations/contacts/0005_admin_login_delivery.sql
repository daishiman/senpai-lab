-- 認証コードの受付と実際の送信結果を区別する。メール本文・コード・資格情報は保存しない。
ALTER TABLE admin_login_send_limit ADD COLUMN last_outcome TEXT NOT NULL DEFAULT 'unknown';
ALTER TABLE admin_login_send_limit ADD COLUMN last_reason TEXT;
ALTER TABLE admin_login_send_limit ADD COLUMN last_finished_at INTEGER;
