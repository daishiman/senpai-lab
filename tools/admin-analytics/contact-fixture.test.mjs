import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createContactFixtureDb } from './contact-fixture.mjs';

test('保存済みの確認用DBを開き直しても、列を重ねて追加せず記録を保つ', t => {
  const folder = mkdtempSync(join(tmpdir(), 'contact-fixture-'));
  t.after(() => rmSync(folder, { recursive: true }));
  const file = join(folder, 'contacts.sqlite3');
  const first = createContactFixtureDb(file);
  const before = first.sqliteDb.prepare('SELECT COUNT(*) AS n FROM contacts').get().n;
  assert.ok(before > 0);
  first.sqliteDb.close();
  const second = createContactFixtureDb(file, { seed: false });
  assert.equal(second.sqliteDb.prepare('SELECT COUNT(*) AS n FROM contacts').get().n, before);
  assert.equal(second.sqliteDb.prepare("SELECT COUNT(*) AS n FROM pragma_table_info('admin_login_send_limit') WHERE name='last_outcome'").get().n, 1);
  second.sqliteDb.close();
});
