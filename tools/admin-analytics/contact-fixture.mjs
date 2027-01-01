// テスト用 D1 互換データベースと合成データ。実際の個人情報は一切使用しない。
// Node.js 22+ の node:sqlite を使用してインメモリ（またはファイル）で動作する。
import { DatabaseSync } from 'node:sqlite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';
import { intakeForm } from './intake-form.mjs';

const __dirname = dirname(fileURLToPath(import.meta.url));
const MIGRATIONS = join(__dirname, '../../migrations/contacts');

// D1 互換の prepare().bind().all() / .first() / .run() インターフェースを提供する
export function createD1Wrapper(sqliteDb) {
  return {
    batch(statements) {
      sqliteDb.exec('BEGIN');
      try {
        const result = statements.map(statement => /^\s*SELECT\b/i.test(statement._sql) ? statement.all() : statement.run());
        sqliteDb.exec('COMMIT');
        return result;
      } catch(error) {sqliteDb.exec('ROLLBACK');throw error;}
    },
    prepare(sql) {
      return {
        _sql: sql,
        _bindings: [],
        bind(...args) {
          this._bindings = args;
          return this;
        },
        all() {
          try {
            const stmt = sqliteDb.prepare(this._sql);
            const results = stmt.all(...this._bindings);
            return { results, success: true };
          } catch (error) {
            throw new Error(`D1 query failed: ${error.message}\nSQL: ${this._sql}`);
          }
        },
        first(column) {
          try {
            const stmt = sqliteDb.prepare(this._sql);
            const row = stmt.get(...this._bindings);
            if (!row) return null;
            if (column) return row[column];
            return row;
          } catch (error) {
            throw new Error(`D1 query failed: ${error.message}\nSQL: ${this._sql}`);
          }
        },
        run() {
          try {
            const stmt = sqliteDb.prepare(this._sql);
            const { changes } = stmt.run(...this._bindings);
            return { success: true, meta: { changes } };
          } catch (error) {
            throw new Error(`D1 query failed: ${error.message}\nSQL: ${this._sql}`);
          }
        },
      };
    },
  };
}

// ---- 合成データ ----

const FIXTURE_PEOPLE = [
  { id: 'p-001', name: '山田 太郎', email: 'taro@example.invalid', line_user_id: 'U0001test', line_display_name: 'タロウ', note: '初回相談済み' },
  { id: 'p-002', name: '佐藤 花子', email: 'hanako@example.invalid', line_user_id: null, line_display_name: null, note: '' },
  { id: 'p-003', name: '', email: null, line_user_id: 'U0003test', line_display_name: 'LINE太郎', note: 'LINEからの問い合わせのみ' },
];

const intakeValues = {
  name: '佐藤 花子',
  company: '佐藤企画（サンプル）',
  role: '部門責任者・マネージャー',
  email: 'hanako@example.invalid',
  website: '',
  services: ['自社の仕事にAIを取り入れ、業務を見直したい', 'AIの使い方を学びたい・社員向け研修をお願いしたい'],
  intent: ['料金・契約期間・続けて相談できるか知りたい', '社員へのAIの教え方や質問対応を相談したい'],
  tasks: ['事務・書類づくり・日報・議事録', '仕事の手順づくり・引き継ぎ'],
  message: 'サービスの料金体系を教えてください。',
  ai_tools: ['ChatGPT', 'Gemini'],
  ai_stage: '個人・一部担当者が試している',
  conditions: [],
  meeting: 'オンラインで相談したい（地域を問わず）',
  timing: '1か月以内',
  candidate_1: '2026/12/22 10:00〜11:00',
  candidate_2: '2026/12/23 14:00〜15:00',
  additional_questions: '研修の参加人数についても相談したいです。',
};
const intakeAnswers = intakeForm.sections.flatMap(section => section.items.map(item => ({
  id: String(item.verifiedId ?? item.existingId ?? `fixture-${item.key}`),
  title: item.title,
  value: intakeValues[item.key] ?? '',
})));

const FIXTURE_CONTACTS = [
  { id: 'c-001', source: 'google_form', source_id: 'gf-resp-001', person_id: 'p-001', name: '山田 太郎', email: 'taro@example.invalid', subject: 'AI導入の相談', body: '中小企業向けのAI導入について相談したいです。現在の業務フローの見直しを検討しています。', status: 'resolved', received_at: '2026-12-01T10:30:00Z', metadata: { formTitle: '相談フォーム', 会社名: '山田商事' } },
  // 既存の合成受信件数を保ち、新フォーム回答の表示を検証する。
  { id: 'c-002', source: 'google_form', source_id: 'gf-resp-002', person_id: 'p-002', name: intakeValues.name, email: intakeValues.email, subject: '料金について', body: intakeValues.message, status: 'in_progress', received_at: '2026-12-05T14:00:00Z', metadata: { formTitle:'senpai-lab｜AI活用のご相談', answers: intakeAnswers } },
  { id: 'c-003', source: 'line', source_id: 'line-msg-003', person_id: 'p-003', name: '', email: null, subject: '', body: 'はじめまして。AI構築支援について詳しく知りたいです。', status: 'new', received_at: '2026-12-10T09:15:00Z', metadata: {} },
  { id: 'c-004', source: 'line', source_id: 'line-msg-004', person_id: 'p-001', name: '山田 太郎', email: 'taro@example.invalid', subject: '', body: '先日の相談の続きです。見積もりをお願いできますか？', status: 'new', received_at: '2026-12-15T16:45:00Z', metadata: {} },
  { id: 'c-005', source: 'google_form', source_id: 'gf-resp-005', person_id: 'p-002', name: '佐藤 花子', email: 'hanako@example.invalid', subject: '導入事例', body: '他社の導入事例があれば教えてください。', status: 'archived', received_at: '2026-11-20T11:00:00Z', metadata: { formTitle: '相談フォーム' } },
  { id: 'c-006', source: 'manual', source_id: null, person_id: null, name: '電話問い合わせ', email: null, subject: '折り返し希望', body: '午後に折り返し電話を希望。', status: 'resolved', received_at: '2026-12-18T13:00:00Z', metadata: {} },
  // XSS テスト用
  { id: 'c-007', source: 'google_form', source_id: 'gf-xss-007', person_id: null, name: '<script>alert(1)</script>', email: null, subject: '<img src=x onerror=alert(2)>', body: 'テスト<b>太字</b>本文', status: 'new', received_at: '2026-12-19T00:00:00Z', metadata: { '<key>': '<value>' } },
];

const FIXTURE_LINE_EVENTS = [
  { id: 'le-001', message_id: 'line-msg-003', event_type: 'message', user_id: 'U0003test', reply_token: 'rt-001', timestamp: 1733821500000, payload: '{}', unsent: 0 },
  { id: 'le-002', message_id: 'line-msg-004', event_type: 'message', user_id: 'U0001test', reply_token: 'rt-002', timestamp: 1734281100000, payload: '{}', unsent: 0 },
  { id: 'le-003', message_id: 'line-msg-unsent', event_type: 'message', user_id: 'U0003test', reply_token: null, timestamp: 1734300000000, payload: '{}', unsent: 1 },
];

function insertFixtureData(d1) {
  const now = new Date().toISOString();
  for (const p of FIXTURE_PEOPLE) {
    d1.prepare(
      `INSERT OR IGNORE INTO people (id, name, email, line_user_id, line_display_name, note, first_contact_at, last_contact_at, created_at, updated_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
    ).bind(p.id, p.name, p.email, p.line_user_id, p.line_display_name, p.note, '2026-11-01T00:00:00Z', '2026-12-15T16:45:00Z', now, now).run();
  }
  for (const c of FIXTURE_CONTACTS) {
    d1.prepare(
      `INSERT OR IGNORE INTO contacts (id, source, source_id, person_id, name, email, subject, body, status, received_at, created_at, updated_at, metadata)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
    ).bind(c.id, c.source, c.source_id, c.person_id, c.name, c.email, c.subject, c.body, c.status, c.received_at, now, now, JSON.stringify(c.metadata)).run();
  }
  for (const le of FIXTURE_LINE_EVENTS) {
    d1.prepare(
      `INSERT OR IGNORE INTO line_events (id, message_id, event_type, user_id, reply_token, timestamp, payload, unsent, created_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`
    ).bind(le.id, le.message_id, le.event_type, le.user_id, le.reply_token, le.timestamp, le.payload, le.unsent, now).run();
  }
}

// 永続DBを開き直しても、適用済みのマイグレーションを繰り返さない。
function applyMigrations(sqliteDb) {
  sqliteDb.exec('CREATE TABLE IF NOT EXISTS fixture_migrations (name TEXT PRIMARY KEY)');
  const applied = new Set(sqliteDb.prepare('SELECT name FROM fixture_migrations').all().map(row => row.name));
  for (const file of readdirSync(MIGRATIONS).filter(name => name.endsWith('.sql')).sort()) {
    if (applied.has(file)) continue;
    const sql = readFileSync(join(MIGRATIONS, file), 'utf8');
    // 適用記録を持たない以前のDBは、追加先の列がすべてあれば適用済みとする。
    const added = [...sql.matchAll(/^ALTER TABLE (\w+) ADD COLUMN (\w+)/gm)];
    const present = added.length > 0 && added.every(([, table, column]) =>
      sqliteDb.prepare('SELECT 1 FROM pragma_table_info(?) WHERE name = ?').get(table, column));
    sqliteDb.exec('BEGIN');
    try {
      if (!present) sqliteDb.exec(sql);
      sqliteDb.prepare('INSERT INTO fixture_migrations (name) VALUES (?)').run(file);
      sqliteDb.exec('COMMIT');
    } catch (error) { sqliteDb.exec('ROLLBACK'); throw error; }
  }
}

// ---- 公開 API ----

/**
 * D1 互換のインメモリ SQLite データベースを合成データ付きで作成する。
 * テスト用。実際の個人情報は含まない。
 * @param {string} [filePath] - ファイルパス指定でローカル永続 SQLite を使用
 * @returns {{ db: object, env: object }} D1 wrapper と env オブジェクト
 */
export function createContactFixtureDb(filePath, { seed = true } = {}) {
  const sqliteDb = filePath ? new DatabaseSync(filePath) : new DatabaseSync(':memory:');

  // 本番と同じ版管理マイグレーションを順番に適用する。
  applyMigrations(sqliteDb);
  sqliteDb.exec('PRAGMA foreign_keys=ON');

  const d1 = createD1Wrapper(sqliteDb);

  // 合成データ挿入
  if (seed) insertFixtureData(d1);

  const env = { ADMIN_CONTACTS: d1 };
  return { db: d1, env, sqliteDb };
}

// テストデータの参照用エクスポート
export { FIXTURE_PEOPLE, FIXTURE_CONTACTS, FIXTURE_LINE_EVENTS };
