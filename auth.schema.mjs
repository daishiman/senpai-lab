// Better Auth CLI専用。ローカルの一時SQLiteで本番と同じモデルを生成する。
import { DatabaseSync } from 'node:sqlite';
import { createEmailAuth } from './tools/admin-analytics/email-auth.mjs';
export const auth = createEmailAuth(new DatabaseSync(':memory:'), 'schema-generation-only-secret-00000000000000000000000000000000', 'https://senpai-lab.com');
