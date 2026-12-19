-- migrations/contacts/0002_consultation_cases.sql から生成。直接編集しないでください。
-- 相談案件台帳を D1 の ADMIN_CONTACTS に追加する準備 SQL。
-- contacts / people / line_events は contact-schema.sql のまま変更しない。
-- 受信メッセージ 1 件は相談案件 1 件とは限らない。案件は管理者が登録し、
-- case_links で複数の受信を同じ受付 ID にひも付ける。
-- contact_id は同時に 1 案件だけ（再紐付けは移動）。二重には数えない。
-- 定義版の適用開始日は管理者が入力する。このファイルは過去日を挿入しない。
-- 本番では main の検査・バックアップ後、アプリ配信より先に適用する。

CREATE TABLE IF NOT EXISTS case_definitions (
  id TEXT PRIMARY KEY,
  version_label TEXT NOT NULL,
  effective_from TEXT NOT NULL CHECK (length(effective_from) = 10),
  region_criteria TEXT NOT NULL DEFAULT '',
  form_criteria TEXT NOT NULL DEFAULT '',
  service_criteria TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_case_definitions_label ON case_definitions(version_label);

CREATE TABLE IF NOT EXISTS consultation_cases (
  id TEXT PRIMARY KEY,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'withdrawn')),
  countable INTEGER NOT NULL DEFAULT 1 CHECK (countable IN (0, 1)),
  channel TEXT NOT NULL CHECK (channel IN ('google_form', 'line', 'phone', 'reservation', 'manual', 'mixed', 'unknown')),
  service_class TEXT NOT NULL CHECK (service_class IN ('workflows', 'ai-adoption', 'training', 'other')),
  inflow TEXT NOT NULL DEFAULT '不明',
  condition_region TEXT NOT NULL DEFAULT 'unknown' CHECK (condition_region IN ('fit', 'out', 'unknown')),
  condition_service TEXT NOT NULL DEFAULT 'unknown' CHECK (condition_service IN ('fit', 'out', 'unknown')),
  condition_next TEXT NOT NULL DEFAULT 'unknown' CHECK (condition_next IN ('fit', 'out', 'unknown')),
  verdict TEXT NOT NULL DEFAULT 'pending' CHECK (verdict IN ('valid', 'excluded', 'pending')),
  definition_id TEXT,
  definition_version TEXT NOT NULL DEFAULT '',
  definition_effective_from TEXT,
  classified_at TEXT,
  first_received_at TEXT,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_consultation_cases_received ON consultation_cases(first_received_at);
CREATE INDEX IF NOT EXISTS idx_consultation_cases_status ON consultation_cases(status, countable, verdict);

CREATE TABLE IF NOT EXISTS case_links (
  id TEXT PRIMARY KEY,
  case_id TEXT NOT NULL,
  contact_id TEXT NOT NULL,
  linked_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_case_links_contact ON case_links(contact_id);
CREATE INDEX IF NOT EXISTS idx_case_links_case ON case_links(case_id);
