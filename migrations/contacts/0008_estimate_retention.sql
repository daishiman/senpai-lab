-- 以前の90日保存と、新画面で期限なしの保存を選んだ試算を区別する。
ALTER TABLE estimates ADD COLUMN retention TEXT NOT NULL DEFAULT '90d' CHECK (retention IN ('90d', 'indefinite'));

CREATE INDEX IF NOT EXISTS estimates_legacy_created ON estimates (created) WHERE retention = '90d';
