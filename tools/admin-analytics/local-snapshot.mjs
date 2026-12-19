// ローカル専用。既存の日次集計・施策の非公開保存ファイルを読み出す。合成データや外部APIは使わない。
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HISTORY = fileURLToPath(new URL('../../knowledge/local/', import.meta.url));
const read = path => JSON.parse(readFileSync(path, 'utf-8'));
function latest(folder) {
  let names;
  try { names = readdirSync(join(HISTORY, folder)).filter(name => /^\d{4}-\d{2}-\d{2}\.json$/.test(name)).sort(); }
  catch (error) { if (error.code === 'ENOENT') return null; throw error; }
  if (!names.length) return null;
  const path = join(HISTORY,folder,names.at(-1));
  return { path, value: read(path) };
}

function currentHistory(previous) {
  const history = { ...(previous ?? {}) };
  const path = join(HISTORY,'analytics-history.sqlite3');
  try {
    const db = new DatabaseSync(path,{ readOnly:true });
    try {
      const count = table => db.prepare(`SELECT COUNT(*) AS total FROM ${table}`).get().total;
      history.database = { ...(history.database ?? {}), status:'ready', daily_rows:count('daily_aggregates'), analysis_rows:count('analyses'), monitor_rows:count('monitor_snapshots'), d1_status:'not_configured' };
    } finally { db.close(); }
    const script = fileURLToPath(new URL('../monitoring/history_view.py',import.meta.url));
    history.monitoring = JSON.parse(execFileSync('python3',[script,HISTORY],{encoding:'utf8',timeout:5000,maxBuffer:2_000_000}));
  } catch { /* 保存済みの直近集計を保持する */ }
  return history;
}

export function readLocalSnapshot() {
  const analysis = latest('analysis');
  const insight = latest('insights');
  const collection = latest('collection');
  const source = insight?.value.origin === 'https://senpai-lab.com' ? insight.value : null;
  const comparison = analysis?.value.origin === 'https://senpai-lab.com' ? analysis.value : null;
  return { version:source?3:1, local:true, origin:'https://senpai-lab.com',
    updated_at: new Date(Math.max(insight ? statSync(insight.path).mtimeMs : 0, analysis ? statSync(analysis.path).mtimeMs : 0, collection ? statSync(collection.path).mtimeMs : 0) || Date.now()).toISOString(),
    configured:source?.system?.configured ?? collection?.value.configured ?? [], collection_failed:Boolean(collection?.value.exit_code),
    scopes:comparison?.scopes ?? {}, traffic:comparison?.traffic ?? [], trend:source?.trend ?? {}, insights:source ?? {}, history:currentHistory(source?.history) };
}
