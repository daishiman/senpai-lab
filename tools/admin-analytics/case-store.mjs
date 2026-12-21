// 相談案件台帳。D1 ADMIN_CONTACTS の追加テーブルだけを読み書きする。
// contacts / people は更新しない。認証と Origin 検証は親が済ませてから handleCaseAction を呼ぶ。
// 件数は登録済み案件を初回受付日（ひも付いた連絡の最古日時）で数える。受信件数からの推定はしない。
import { sourceExpression } from './contact-source.mjs';
import { recognitionSummary } from './recognition-paths.mjs';

export const CASE_POST_ACTION = '/admin/analytics/?view=contacts';

export const CASE_CHOICES = {
  conditions: [
    { value: 'fit', label: '適合' },
    { value: 'out', label: '条件外' },
    { value: 'unknown', label: '未確認' },
  ],
  channels: [
    { value: 'google_form', label: 'Googleフォーム' },
    { value: 'line', label: 'LINE' },
    { value: 'phone', label: '電話' },
    { value: 'reservation', label: '予約' },
    { value: 'manual', label: '手動' },
    { value: 'mixed', label: '複数の窓口' },
    { value: 'unknown', label: '窓口不明' },
  ],
  services: [
    { value: 'workflows', label: 'AIによる業務の仕組み化（主力）' },
    { value: 'ai-adoption', label: 'AI導入・業務改善支援' },
    { value: 'training', label: 'AIの使い方相談・研修' },
    { value: 'other', label: 'その他' },
  ],
  verdicts: [
    { value: 'valid', label: '有効' },
    { value: 'pending', label: '判定保留' },
    { value: 'excluded', label: '対象外' },
  ],
};

const SOURCE_LABELS = { google_form: 'Googleフォーム', line: 'LINE', gmail:'Gmail', manual: '手動' };
const CONDITION_VALUES = CASE_CHOICES.conditions.map(item => item.value);
const CHANNEL_VALUES = CASE_CHOICES.channels.map(item => item.value);
const SERVICE_VALUES = CASE_CHOICES.services.map(item => item.value);

const UNBOUND_MESSAGE = 'D1（ADMIN_CONTACTS）が未接続です。相談台帳の件数は出していません。';
const SCHEMA_MESSAGE = '相談台帳のテーブルが未作成です。migrations/contacts/ の版管理マイグレーションを ADMIN_CONTACTS に適用すると登録できます。件数は出していません。';
const READ_MESSAGE = '相談台帳を読めませんでした。件数は出していません。';

export function judgeVerdict(region, service, next) {
  const values = [region, service, next];
  if (values.some(value => value === 'out')) return 'excluded';
  if (values.every(value => value === 'fit')) return 'valid';
  return 'pending';
}

export function tokyoDate(value) {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.valueOf())) return null;
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Tokyo', year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(date);
  const pick = type => parts.find(part => part.type === type)?.value;
  const year = pick('year');
  const month = pick('month');
  const day = pick('day');
  return year && month && day ? `${year}-${month}-${day}` : null;
}

export function caseWindows(now = new Date()) {
  const end = tokyoDate(asDate(now));
  const currentStart = addDays(end, -6);
  const previousEnd = addDays(currentStart, -1);
  const previousStart = addDays(previousEnd, -6);
  return {
    timezone: 'Asia/Tokyo',
    current: { start: currentStart, end },
    previous: { start: previousStart, end: previousEnd },
  };
}

function asDate(now) {
  const date = now instanceof Date ? now : new Date(now ?? Date.now());
  return Number.isNaN(date.valueOf()) ? new Date() : date;
}

function addDays(isoDate, days) {
  const [year, month, day] = isoDate.split('-').map(Number);
  return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10);
}

function db(env) {
  if (!env?.ADMIN_CONTACTS?.prepare) return null;
  return env.ADMIN_CONTACTS;
}

function cleanId(value) {
  const text = String(value ?? '').trim();
  return /^[A-Za-z0-9_-]{1,80}$/.test(text) ? text : null;
}

function cleanText(value, max, multiline = false) {
  const pattern = multiline ? /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g : /[\u0000-\u001F\u007F]/g;
  return String(value ?? '').replace(pattern, '').trim().slice(0, max);
}

function parseIsoDate(value) {
  const text = String(value ?? '').trim();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return null;
  const [year, month, day] = text.split('-').map(Number);
  const date = new Date(Date.UTC(year, month - 1, day));
  if (date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) return null;
  return text;
}

function field(form, key) {
  if (!form) return '';
  const value = typeof form.get === 'function' ? form.get(key) : form[key];
  return value == null ? '' : String(value);
}

function labelOf(items, value) {
  return items.find(item => item.value === value)?.label ?? value ?? '';
}

function normalizeIso(value) {
  const time = Date.parse(value ?? '');
  if (Number.isNaN(time)) return null;
  return new Date(time).toISOString();
}

function truncate(value, max = 40) {
  const text = String(value ?? '').replace(/\s+/g, ' ').trim();
  if (!text) return '（件名なし）';
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

function unavailable(contactId, message, reason) {
  return {
    connected: false,
    ready: false,
    reason,
    mode: contactId ? 'detail' : 'summary',
    contactId: contactId || null,
    message,
    timezone: 'Asia/Tokyo',
    windows: null,
    current: null,
    previous: null,
    undated: null,
    heldOut: null,
    definitions: null,
    pendingCases: null,
    contact: null,
    linkedCase: null,
    cases: null,
    unlinked: null,
    choices: null,
  };
}

function emptyCounts() {
  return { registered: 0, valid: 0, pending: 0, excluded: 0 };
}

function fail(id, error) {
  return { ok: false, id: id ?? null, error };
}

function succeed(id, caseId = null) {
  return { ok: true, id, error: null, caseId };
}

async function schemaReady(d1) {
  const names = ['case_definitions', 'consultation_cases', 'case_links'];
  for (const name of names) {
    const row = await d1.prepare(
      "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?"
    ).bind(name).first();
    if (!row) return false;
  }
  return true;
}

async function runBatch(d1, statements) {
  const prepared = statements.map(({ sql, binds }) => d1.prepare(sql).bind(...binds.map(value => value === undefined ? null : value)));
  // 複数の書き込みが一部だけ成功すると案件と連絡の関係が破損する。
  return d1.batch(prepared);
}

async function getContact(d1, id) {
  return d1.prepare(
    `SELECT c.id, ${sourceExpression('c')} AS source, c.name, c.subject, c.received_at, c.status FROM contacts c WHERE c.id = ?`
  ).bind(id).first();
}

async function getCase(d1, id) {
  return d1.prepare('SELECT * FROM consultation_cases WHERE id = ?').bind(id).first();
}

async function getLink(d1, contactId) {
  return d1.prepare('SELECT id, case_id, contact_id FROM case_links WHERE contact_id = ?').bind(contactId).first();
}

// 受付日時の旧形式もUTCのISO表記にそろえてから最古日時を求める。
function oldestLinked(caseIdSql) {
  return `(SELECT MIN(strftime('%Y-%m-%dT%H:%M:%fZ', c.received_at))
    FROM case_links l JOIN contacts c ON c.id = l.contact_id
    WHERE l.case_id = ${caseIdSql})`;
}

function allowsDefinition(receivedSql, effectiveSql) {
  // NULL（受付日や定義版が未確定）は従来と同様に許可する。日付の比較は日本時間。
  return `COALESCE(date(${receivedSql}, '+9 hours') >= ${effectiveSql}, 1)`;
}

function refreshFirstReceived(caseId, stamp) {
  return {
    sql: `UPDATE consultation_cases
      SET first_received_at = ${oldestLinked('consultation_cases.id')}, updated_at = ?
      WHERE id = ? AND first_received_at IS NOT ${oldestLinked('consultation_cases.id')}`,
    binds: [stamp, caseId],
  };
}

const definitionDateError = '初回受付日が定義版の適用開始日より前になるため、保存しません。定義を過去の受付へ自動適用しません。';
const changedCaseError = '案件や連絡の紐づけが変更されました。画面を更新してから操作してください。';

function inWindow(day, window) {
  return Boolean(day) && day >= window.start && day <= window.end;
}

function addVerdict(bucket, verdict) {
  bucket.registered += 1;
  if (verdict === 'valid') bucket.valid += 1;
  else if (verdict === 'excluded') bucket.excluded += 1;
  else bucket.pending += 1;
}

async function summarize(d1, now) {
  const windows = caseWindows(now);
  const current = emptyCounts();
  const previous = emptyCounts();
  let undated = 0;
  let heldOut = 0;
  const timeline = new Map();
  const inflows = new Map();
  const pendingCases = [];
  const rows = await d1.prepare(
    `SELECT k.id, k.status, k.countable, k.verdict, k.first_received_at, k.inflow, k.service_class,
      CASE WHEN k.status='active' AND k.countable=1 AND k.verdict='pending' THEN
        (SELECT c.id FROM case_links l JOIN contacts c ON c.id=l.contact_id
         WHERE l.case_id=k.id ORDER BY c.received_at, c.id LIMIT 1)
      END AS representative_contact_id
      FROM consultation_cases k ORDER BY k.first_received_at, k.id`
  ).all();
  for (const row of rows.results ?? []) {
    if (row.status !== 'active') continue;
    if (Number(row.countable) !== 1) {
      heldOut += 1;
      continue;
    }
    const day = row.first_received_at ? tokyoDate(row.first_received_at) : null;
    if (row.verdict === 'pending' && row.representative_contact_id) {
      pendingCases.push({
        id: row.id, contactId: row.representative_contact_id,
        label: `${labelOf(CASE_CHOICES.services, row.service_class)} ${day || '受付日未確定'}（${row.id.slice(0, 8)}）`,
      });
    }
    if (!day) {
      undated += 1;
      continue;
    }
    if (!timeline.has(day)) timeline.set(day, emptyCounts());
    addVerdict(timeline.get(day),row.verdict);
    const window = inWindow(day, windows.current) ? 'current' : inWindow(day, windows.previous) ? 'previous' : null;
    if (window) {
      addVerdict(window === 'current' ? current : previous, row.verdict);
      const label = row.inflow?.trim() || '不明';
      if (!inflows.has(label)) inflows.set(label, {current:emptyCounts(),previous:emptyCounts()});
      addVerdict(inflows.get(label)[window], row.verdict);
    }
  }
  const definitions = await d1.prepare(
    'SELECT id, version_label, effective_from FROM case_definitions ORDER BY effective_from, version_label'
  ).all();
  const formRows = await d1.prepare(
    `SELECT c.received_at, c.metadata, l.case_id FROM contacts c
      LEFT JOIN case_links l ON l.contact_id = c.id
      LEFT JOIN consultation_cases k ON k.id = l.case_id
      WHERE c.source='google_form' AND (
        date(c.received_at, '+9 hours') BETWEEN ? AND ? OR
        (k.status='active' AND k.countable=1 AND k.verdict='valid'
         AND date(k.first_received_at, '+9 hours') BETWEEN ? AND ?)
      )`
  ).bind(windows.previous.start, windows.current.end, windows.previous.start, windows.current.end).all();
  const recognition = recognitionSummary(formRows.results ?? [], rows.results ?? [], value => {
    const day = value ? tokyoDate(value) : null;
    return inWindow(day, windows.current) ? 'current' : inWindow(day, windows.previous) ? 'previous' : null;
  });
  return {
    timezone: 'Asia/Tokyo',
    windows: { current: windows.current, previous: windows.previous },
    current,
    previous,
    undated,
    heldOut,
    pendingCases,
    inflows: [...inflows.entries()].map(([label, counts]) => ({label, ...counts})).sort((a,b)=>b.current.registered-a.current.registered || a.label.localeCompare(b.label,'ja')),
    recognition,
    timeline: [...timeline.entries()].sort(([left],[right])=>left.localeCompare(right)).map(([date,counts])=>({date,...counts})),
    definitions: (definitions.results ?? []).map(row => ({
      id: row.id,
      versionLabel: row.version_label,
      effectiveFrom: row.effective_from,
    })),
  };
}

function linkLabel(row) {
  const when = normalizeIso(row.received_at);
  const day = when ? tokyoDate(when) : '日時不明';
  const source = SOURCE_LABELS[row.source] ?? row.source ?? '連絡';
  const name = cleanText(row.name, 40) || '名前なし';
  return `${day} ${source} ${name} ${truncate(row.subject)}`;
}

function mapCase(row, links) {
  return {
    id: row.id,
    status: row.status,
    countable: Number(row.countable) === 1,
    channel: row.channel,
    serviceClass: row.service_class,
    inflow: row.inflow,
    conditions: {
      region: row.condition_region,
      service: row.condition_service,
      next: row.condition_next,
    },
    verdict: row.verdict,
    definitionId: row.definition_id,
    definitionVersion: row.definition_version,
    definitionEffectiveFrom: row.definition_effective_from,
    classifiedAt: row.classified_at,
    firstReceivedAt: row.first_received_at,
    note: row.note,
    links,
  };
}

async function loadDetail(d1, contactId) {
  const contact = await getContact(d1, contactId);
  if (!contact) {
    return {
      contactId,
      message: '問い合わせが見つかりません。',
      contact: null,
      linkedCase: null,
      cases: [],
      unlinked: [],
      choices: CASE_CHOICES,
    };
  }
  const link = await getLink(d1, contactId);
  let linkedCase = null;
  if (link) {
    const row = await getCase(d1, link.case_id);
    const linkRows = await d1.prepare(
      `SELECT l.id, l.contact_id, ${sourceExpression('c')} AS source, c.name, c.subject, c.received_at
       FROM case_links l JOIN contacts c ON c.id = l.contact_id
       WHERE l.case_id = ? ORDER BY c.received_at`
    ).bind(link.case_id).all();
    const links = (linkRows.results ?? []).map(item => ({
      id: item.id,
      contactId: item.contact_id,
      receivedAt: normalizeIso(item.received_at),
      source: item.source,
      label: linkLabel(item),
      current: item.contact_id === contactId,
    }));
    linkedCase = row ? mapCase(row, links) : null;
  }
  const caseRows = await d1.prepare(
    `SELECT id, verdict, service_class, channel, first_received_at, countable, status
     FROM consultation_cases WHERE status = 'active' ORDER BY created_at DESC LIMIT 100`
  ).all();
  const cases = (caseRows.results ?? []).map(row => ({
    id: row.id,
    verdict: row.verdict,
    serviceClass: row.service_class,
    channel: row.channel,
    firstReceivedAt: row.first_received_at,
    countable: Number(row.countable) === 1,
    label: `${row.id.slice(0, 8)} ${labelOf(CASE_CHOICES.services, row.service_class)} ${labelOf(CASE_CHOICES.verdicts, row.verdict)} ${row.first_received_at ? tokyoDate(row.first_received_at) : '受付日未確定'}`,
  }));
  const unlinkedRows = await d1.prepare(
    `SELECT c.id, ${sourceExpression('c')} AS source, c.name, c.subject, c.received_at
     FROM contacts c LEFT JOIN case_links l ON l.contact_id = c.id
     WHERE l.contact_id IS NULL ORDER BY c.received_at DESC LIMIT 40`
  ).all();
  const unlinked = (unlinkedRows.results ?? [])
    .filter(row => row.id !== contactId)
    .map(row => ({ id: row.id, label: linkLabel(row), receivedAt: normalizeIso(row.received_at) }));
  return {
    contactId,
    message: null,
    contact: {
      id: contact.id,
      source: contact.source,
      name: contact.name,
      subject: contact.subject,
      receivedAt: normalizeIso(contact.received_at),
      status: contact.status,
    },
    linkedCase,
    cases,
    unlinked,
    choices: CASE_CHOICES,
  };
}

export async function loadCaseContext(env, contactId = null, now = new Date()) {
  const requested = contactId == null || String(contactId).trim() === '' ? null : String(contactId).trim();
  const d1 = db(env);
  if (!d1) return unavailable(requested, UNBOUND_MESSAGE, 'unbound');
  try {
    if (!await schemaReady(d1)) return unavailable(requested, SCHEMA_MESSAGE, 'schema');
    const summary = await summarize(d1, now);
    const base = {
      connected: true,
      ready: true,
      reason: null,
      message: null,
      ...summary,
    };
    if (!requested) {
      return { ...base, mode: 'summary', contactId: null, contact: null, linkedCase: null, cases: null, unlinked: null, choices: null };
    }
    if (!cleanId(requested)) {
      return {
        ...base,
        mode: 'detail',
        contactId: null,
        message: '問い合わせIDが不正です。',
        contact: null,
        linkedCase: null,
        cases: [],
        unlinked: [],
        choices: CASE_CHOICES,
      };
    }
    return { ...base, mode: 'detail', ...await loadDetail(d1, requested) };
  } catch {
    return unavailable(requested, READ_MESSAGE, 'error');
  }
}

async function requireContact(d1, form) {
  const contactId = cleanId(field(form, 'contact_id'));
  if (!contactId) return { error: fail(null, 'contact_id が必要です') };
  const contact = await getContact(d1, contactId);
  if (!contact) return { error: fail(contactId, '問い合わせが見つかりません') };
  return { contactId, contact };
}

async function createCase(d1, form, contactId, contact, stamp) {
  const channel = field(form, 'channel');
  const serviceClass = field(form, 'service_class');
  if (!CHANNEL_VALUES.includes(channel)) return fail(contactId, '窓口を選んでください');
  if (!SERVICE_VALUES.includes(serviceClass)) return fail(contactId, 'サービス分類を選んでください');
  const existing = await getLink(d1, contactId);
  if (existing) return fail(contactId, 'この連絡はすでに案件に紐づいています');
  const received = normalizeIso(contact.received_at);
  const caseId = crypto.randomUUID();
  const inflow = cleanText(field(form, 'inflow'), 120) || '不明';
  const note = cleanText(field(form, 'note'), 2000, true);
  await runBatch(d1, [
    {
      sql: `INSERT INTO consultation_cases
        (id, status, countable, channel, service_class, inflow, condition_region, condition_service, condition_next, verdict, definition_version, first_received_at, note, created_at, updated_at)
        VALUES (?, 'active', 1, ?, ?, ?, 'unknown', 'unknown', 'unknown', 'pending', '', ?, ?, ?, ?)`,
      binds: [caseId, channel, serviceClass, inflow, received, note, stamp, stamp],
    },
    {
      sql: 'INSERT INTO case_links (id, case_id, contact_id, linked_at) VALUES (?, ?, ?, ?)',
      binds: [crypto.randomUUID(), caseId, contactId, stamp],
    },
  ]);
  return succeed(contactId, caseId);
}

async function attachCase(d1, form, contactId, stamp) {
  const caseId = cleanId(field(form, 'case_id'));
  const linkContactId = cleanId(field(form, 'link_contact_id')) || contactId;
  if (!caseId) return fail(contactId, '紐づけ先の案件を選んでください');
  const caseRow = await getCase(d1, caseId);
  if (!caseRow || caseRow.status !== 'active') return fail(contactId, '案件が見つかりません');
  const contact = await getContact(d1, linkContactId);
  if (!contact) return fail(contactId, '紐づける連絡が見つかりません');
  const existing = await getLink(d1, linkContactId);
  if (existing?.case_id === caseId) return succeed(contactId, caseId);
  if (existing) return fail(contactId, 'この連絡は別の案件に紐づいています。付け替えを使うと二重に数えません');
  const [inserted] = await runBatch(d1, [
    {
      sql: `INSERT INTO case_links (id, case_id, contact_id, linked_at)
        SELECT ?, k.id, c.id, ? FROM consultation_cases k JOIN contacts c ON c.id=?
        WHERE k.id=? AND k.status='active'
          AND ${allowsDefinition(oldestLinked('k.id'), 'k.definition_effective_from')}
          AND ${allowsDefinition('c.received_at', 'k.definition_effective_from')}
        ON CONFLICT(contact_id) DO NOTHING`,
      binds: [crypto.randomUUID(), stamp, linkContactId, caseId],
    },
    refreshFirstReceived(caseId, stamp),
  ]);
  if (inserted.meta.changes) return succeed(contactId, caseId);
  const latest = await getLink(d1, linkContactId);
  if (latest?.case_id === caseId) return succeed(contactId, caseId);
  if (latest) return fail(contactId, 'この連絡は別の案件に紐づいています。付け替えを使うと二重に数えません');
  return fail(contactId, `${changedCaseError} ${definitionDateError}`);
}

async function transferCase(d1, form, contactId, stamp) {
  const destinationId = cleanId(field(form, 'case_id'));
  const linkContactId = cleanId(field(form, 'link_contact_id')) || contactId;
  if (!destinationId) return fail(contactId, '付け替え先の案件を選んでください');
  const existing = await getLink(d1, linkContactId);
  if (!existing) return fail(contactId, 'この連絡は案件に紐づいていません');
  if (existing.case_id === destinationId) return succeed(contactId, destinationId);
  const destination = await getCase(d1, destinationId);
  if (!destination || destination.status !== 'active') return fail(contactId, '付け替え先の案件が見つかりません');
  const [moved] = await runBatch(d1, [
    {
      sql: `UPDATE case_links SET id=?, case_id=?, linked_at=?
        WHERE id=? AND contact_id=? AND case_id=? AND EXISTS (
          SELECT 1 FROM consultation_cases k JOIN contacts c ON c.id=case_links.contact_id
          WHERE k.id=? AND k.status='active'
            AND ${allowsDefinition(oldestLinked('k.id'), 'k.definition_effective_from')}
            AND ${allowsDefinition('c.received_at', 'k.definition_effective_from')}
        )`,
      binds: [crypto.randomUUID(), destinationId, stamp, existing.id, linkContactId, existing.case_id, destinationId],
    },
    refreshFirstReceived(destinationId, stamp),
    refreshFirstReceived(existing.case_id, stamp),
  ]);
  if (moved.meta.changes) return succeed(contactId, destinationId);
  return fail(contactId, `${changedCaseError} ${definitionDateError}`);
}

async function detachCase(d1, form, contactId, stamp) {
  const caseId = cleanId(field(form, 'case_id'));
  const linkContactId = cleanId(field(form, 'link_contact_id')) || contactId;
  if (!caseId) return fail(contactId, '案件が指定されていません');
  const existing = await getLink(d1, linkContactId);
  if (!existing || existing.case_id !== caseId) return fail(contactId, 'その連絡はこの案件に紐づいていません');
  const [removed] = await runBatch(d1, [
    { sql: 'DELETE FROM case_links WHERE id=? AND contact_id=? AND case_id=?', binds: [existing.id, linkContactId, caseId] },
    refreshFirstReceived(caseId, stamp),
  ]);
  return removed.meta.changes ? succeed(contactId, caseId) : fail(contactId, changedCaseError);
}

function definitionDraft(form) {
  const definitionId = cleanId(field(form, 'definition_id'));
  if (definitionId) return { definitionId };
  const versionLabel = cleanText(field(form, 'version_label'), 80);
  const effectiveFrom = parseIsoDate(field(form, 'effective_from'));
  if (!versionLabel || !effectiveFrom) return { error: '定義版の名前と適用開始日を入力してください。開始日は自動では入れません' };
  return {
    insert: {
      versionLabel,
      effectiveFrom,
      regionCriteria: cleanText(field(form, 'region_criteria'), 1000, true),
      formCriteria: cleanText(field(form, 'form_criteria'), 1000, true),
      serviceCriteria: cleanText(field(form, 'service_criteria'), 1000, true),
      note: cleanText(field(form, 'definition_note'), 1000, true),
    },
  };
}

async function definitionById(d1, definitionId) {
  const row = await d1.prepare(
    'SELECT id, version_label, effective_from FROM case_definitions WHERE id = ?'
  ).bind(definitionId).first();
  if (!row) return { error: '定義版が見つかりません' };
  return { id: row.id, versionLabel: row.version_label, effectiveFrom: row.effective_from };
}

async function newDefinition(d1, draft) {
  const duplicate = await d1.prepare('SELECT id FROM case_definitions WHERE version_label = ?').bind(draft.versionLabel).first();
  if (duplicate) return { error: '同じ名前の定義版が既にあります。一覧から選んでください。適用開始日は書き換えません' };
  return { ...draft, id: crypto.randomUUID() };
}

function definitionInsert(definition, stamp, caseId = null) {
  const { id, versionLabel, effectiveFrom, regionCriteria, formCriteria, serviceCriteria, note } = definition;
  // 分類と同時に新設する場合、分類できる案件が存在する時だけ定義を作る。
  const guard = caseId ? `WHERE EXISTS (SELECT 1 FROM consultation_cases k
    WHERE k.id=? AND k.status='active' AND ${allowsDefinition(oldestLinked('k.id'), '?')})` : '';
  const binds = [id, versionLabel, effectiveFrom, regionCriteria, formCriteria, serviceCriteria, note, stamp, stamp];
  if (caseId) binds.push(caseId, effectiveFrom);
  return {
    sql: `INSERT INTO case_definitions
      (id, version_label, effective_from, region_criteria, form_criteria, service_criteria, note, created_at, updated_at)
      SELECT ?, ?, ?, ?, ?, ?, ?, ?, ? ${guard}`,
    binds,
  };
}

async function insertDefinition(d1, draft, stamp) {
  const definition = await newDefinition(d1, draft);
  if (definition.error) return definition;
  const statement = definitionInsert(definition, stamp);
  await d1.prepare(statement.sql).bind(...statement.binds).run();
  return definition;
}

async function classifyCase(d1, form, contactId, stamp) {
  const caseId = cleanId(field(form, 'case_id'));
  const region = field(form, 'condition_region');
  const service = field(form, 'condition_service');
  const next = field(form, 'condition_next');
  if (!caseId) return fail(contactId, '案件が指定されていません');
  if (!CONDITION_VALUES.includes(region) || !CONDITION_VALUES.includes(service) || !CONDITION_VALUES.includes(next)) {
    return fail(contactId, '三条件は適合・条件外・未確認からすべて選んでください');
  }
  const caseRow = await getCase(d1, caseId);
  if (!caseRow || caseRow.status !== 'active') return fail(contactId, '案件が見つかりません');
  const draft = definitionDraft(form);
  if (draft.error) return fail(contactId, draft.error);
  const existing = draft.definitionId ? await definitionById(d1, draft.definitionId) : null;
  if (existing?.error) return fail(contactId, existing.error);
  const definition = existing ?? await newDefinition(d1, draft.insert);
  if (definition.error) return fail(contactId, definition.error);
  const verdict = judgeVerdict(region, service, next);
  const update = {
    sql: `UPDATE consultation_cases
     SET condition_region = ?, condition_service = ?, condition_next = ?, verdict = ?,
         definition_id = ?, definition_version = ?, definition_effective_from = ?, classified_at = ?, updated_at = ?,
         first_received_at = ${oldestLinked('consultation_cases.id')}
     WHERE id = ? AND status='active'
       AND ${allowsDefinition(oldestLinked('consultation_cases.id'), '?')}
       AND EXISTS (SELECT 1 FROM case_definitions WHERE id=?)`,
    binds: [region, service, next, verdict, definition.id, definition.versionLabel, definition.effectiveFrom, stamp, stamp, caseId, definition.effectiveFrom, definition.id],
  };
  const statements = existing ? [update] : [definitionInsert(definition, stamp, caseId), update];
  const results = await runBatch(d1, statements);
  return results.at(-1).meta.changes ? succeed(contactId, caseId) : fail(contactId, definitionDateError);
}

async function updateCase(d1, form, contactId, stamp) {
  const caseId = cleanId(field(form, 'case_id'));
  if (!caseId) return fail(contactId, '案件が指定されていません');
  const caseRow = await getCase(d1, caseId);
  if (!caseRow || caseRow.status !== 'active') return fail(contactId, '案件が見つかりません');
  const channel = field(form, 'channel') || caseRow.channel;
  const serviceClass = field(form, 'service_class') || caseRow.service_class;
  if (!CHANNEL_VALUES.includes(channel) || !SERVICE_VALUES.includes(serviceClass)) {
    return fail(contactId, '窓口とサービス分類を確認してください');
  }
  const countable = field(form, 'countable') === '0' ? 0 : 1;
  const inflow = cleanText(field(form, 'inflow'), 120) || '不明';
  const note = cleanText(field(form, 'note'), 2000, true);
  const saved = await d1.prepare(
    `UPDATE consultation_cases
     SET channel = COALESCE(NULLIF(?, ''), channel), service_class = COALESCE(NULLIF(?, ''), service_class),
         inflow = ?, note = ?, countable = ?, updated_at = ?
     WHERE id = ? AND status='active' RETURNING id`
  ).bind(field(form, 'channel'), field(form, 'service_class'), inflow, note, countable, stamp, caseId).first();
  return saved ? succeed(contactId, caseId) : fail(contactId, changedCaseError);
}

async function withdrawCase(d1, form, contactId, stamp) {
  const caseId = cleanId(field(form, 'case_id'));
  if (!caseId) return fail(contactId, '案件が指定されていません');
  if (field(form, 'confirm') !== 'yes') return fail(contactId, '登録解除の確認が必要です');
  const caseRow = await getCase(d1, caseId);
  if (!caseRow) return fail(contactId, '案件が見つかりません');
  if (caseRow.status === 'withdrawn') return fail(contactId, 'すでに登録解除済みです');
  const [, withdrawn] = await runBatch(d1, [
    { sql: 'DELETE FROM case_links WHERE case_id = ?', binds: [caseId] },
    {
      sql: `UPDATE consultation_cases
            SET status = 'withdrawn', first_received_at = NULL, updated_at = ?
            WHERE id = ? AND status='active'`,
      binds: [stamp, caseId],
    },
  ]);
  return withdrawn.meta.changes ? succeed(contactId, caseId) : fail(contactId, changedCaseError);
}

async function defineOnly(d1, form, contactId, stamp) {
  if (cleanId(field(form, 'definition_id'))) return fail(contactId, '新しい定義版の名前と適用開始日を入力してください');
  const draft = definitionDraft(form);
  if (draft.error) return fail(contactId, draft.error);
  const definition = await insertDefinition(d1, draft.insert, stamp);
  if (definition.error) return fail(contactId, definition.error);
  return succeed(contactId, null);
}

export async function handleCaseAction(request, env, form, now = new Date()) {
  if (request?.method && request.method !== 'POST') return fail(null, '変更は POST だけです');
  const contactId = cleanId(field(form, 'contact_id'));
  const d1 = db(env);
  if (!d1) return fail(contactId, 'D1（ADMIN_CONTACTS）が未接続です');
  try {
    if (!await schemaReady(d1)) return fail(contactId, '相談台帳のテーブルが未作成です');
    const required = await requireContact(d1, form);
    if (required.error) return required.error;
    const stamp = asDate(now).toISOString();
    const operation = field(form, 'operation');
    if (operation === 'case_create') return await createCase(d1, form, required.contactId, required.contact, stamp);
    if (operation === 'case_attach') return await attachCase(d1, form, required.contactId, stamp);
    if (operation === 'case_transfer') return await transferCase(d1, form, required.contactId, stamp);
    if (operation === 'case_detach') return await detachCase(d1, form, required.contactId, stamp);
    if (operation === 'case_classify') return await classifyCase(d1, form, required.contactId, stamp);
    if (operation === 'case_update') return await updateCase(d1, form, required.contactId, stamp);
    if (operation === 'case_withdraw') return await withdrawCase(d1, form, required.contactId, stamp);
    if (operation === 'case_define') return await defineOnly(d1, form, required.contactId, stamp);
    if (!operation) return fail(required.contactId, 'operation が必要です');
    return fail(required.contactId, '未対応の operation です');
  } catch (error) {
    if (/UNIQUE/i.test(error?.message ?? '')) return fail(contactId, 'この連絡はすでに別の案件に紐づいています');
    return fail(contactId, '相談案件の更新に失敗しました');
  }
}
