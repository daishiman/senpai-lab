// ループバック限定の手元確認用。実際の管理・保存ハンドラへテスト用の署名とDBを渡す。
import { DatabaseSync } from 'node:sqlite';
import { readFileSync, mkdirSync } from 'node:fs';
import { join } from 'node:path';
import { homedir } from 'node:os';
import { Readable } from 'node:stream';
import { createD1Wrapper, createContactFixtureDb } from './contact-fixture.mjs';
import { estimateKind } from './estimate-store.mjs';

const directory = process.env.ESTIMATE_DIR || join(homedir(), 'Library', 'Application Support', 'SenpAI-Lab-Local')
export const estimateFile = join(directory, 'estimates.sqlite')

let store;
export function openEstimates() {
  if (store) return store;
  mkdirSync(directory, { recursive:true, mode:0o700 });
  const db = new DatabaseSync(estimateFile);
  try {
    migrateEstimates(db);
    store = db;
    return db;
  } catch (error) {
    db.close();
    throw error;
  }
}

export function migrateEstimates(db) {
  db.exec('BEGIN IMMEDIATE');
  try {
    // 旧版と同じファイルを利用し、既存の入力条件と保存時の結果は保持する。
    const fields = db.prepare('PRAGMA table_info(estimates)').all();
    if (fields.length && !fields.some(field => field.name === 'kind')) {
      db.exec("ALTER TABLE estimates ADD COLUMN kind TEXT NOT NULL DEFAULT '試算'");
      const update = db.prepare('UPDATE estimates SET kind = ? WHERE id = ?');
      for (const row of db.prepare('SELECT id, conditions FROM estimates').iterate()) {
        update.run(estimateKind(JSON.parse(row.conditions)), row.id);
      }
    }
    db.exec(readFileSync(new URL('../../migrations/contacts/0007_estimates.sql', import.meta.url), 'utf8'));
    if (!fields.some(field => field.name === 'retention')) {
      db.exec(readFileSync(new URL('../../migrations/contacts/0008_estimate_retention.sql', import.meta.url), 'utf8'));
    }
    db.exec('COMMIT');
  } catch (error) {
    db.exec('ROLLBACK');
    throw error;
  }
}

const origin = 'https://senpai-lab.com';
export async function submitEstimate(req) {
  const { onRequest } = await import('../../functions/api/ai-estimate.js');
  const headers = new Headers({Origin:origin, 'Content-Type':req.headers['content-type'] || ''});
  if (req.headers['content-length']) headers.set('Content-Length', req.headers['content-length']);
  const method = req.method;
  const request = new Request(origin + req.url, { method, headers,
    ...(!['GET','HEAD'].includes(method) ? {body:Readable.toWeb(req), duplex:'half'} : {}),
  });
  return (await onRequest({request, env:{ ADMIN_CONTACTS:createD1Wrapper(openEstimates()) }})).status;
}

let fixture;
export async function previewAdmin(url) {
  const { onRequest } = await import('../../functions/admin/analytics.js');
  const { mockEnv, token, fetchKeys } = await import('./fixture.mjs');
  const { previewSnapshot } = await import('./preview-snapshot.mjs');
  // 合成鍵はこのローカル用プロセス内だけ。試算以外のプレビュー操作は一時DBに分離する。
  globalThis.fetch = fetchKeys;
  fixture ??= await createContactFixtureDb(undefined);
  const env = { ...mockEnv, ...fixture.env, ADMIN_ANALYTICS:{get:async () => previewSnapshot()} };
  if (url.searchParams.get('view') === 'estimates') env.ADMIN_CONTACTS = createD1Wrapper(openEstimates());
  const request = new Request(origin + '/admin/analytics/' + url.search, {
    headers:{ 'Cf-Access-Jwt-Assertion':await token() },
  });
  return onRequest({request,env});
}
