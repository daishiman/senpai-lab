-- 管理者が実際に確認した回答だけ。AIの回答本文やアカウント情報は保持しない。
CREATE TABLE IF NOT EXISTS regional_ai_checks (
  prompt_id TEXT NOT NULL,
  provider TEXT NOT NULL,
  checked_on TEXT NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('cited', 'linked', 'named', 'absent', 'unclear')),
  cited_path TEXT,
  recorded_at TEXT NOT NULL,
  PRIMARY KEY (prompt_id, provider, checked_on)
);
