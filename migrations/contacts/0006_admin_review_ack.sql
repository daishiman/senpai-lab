-- 確認済みの対象と版を保存する。閲覧や問い合わせの対応状態は独立して保持する。
CREATE TABLE IF NOT EXISTS admin_review_ack (
  kind TEXT NOT NULL CHECK(kind IN ('contacts','people','audience','actions','system','improvements')),
  item_key TEXT NOT NULL,
  revision TEXT NOT NULL,
  acknowledged_at TEXT NOT NULL,
  PRIMARY KEY(kind,item_key,revision)
);
