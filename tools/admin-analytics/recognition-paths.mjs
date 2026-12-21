// フォーム回答の認知経路を、受付・有効相談の別々の母集団で集計する。
import { intakeByKey, intakeField, intakeForm } from './intake-form.mjs';
import { parsedMetadata } from './contact-http.mjs';

const field = intakeByKey.get('recognition_paths');
export const RECOGNITION_OPTIONS = field.options;
const UNKNOWN = '覚えていない・不明';

function emptyAnswers(state) {
  return { state, paths: [] };
}

export function recognitionResponse(contact) {
  const metadata = parsedMetadata(contact);
  const records = Array.isArray(metadata.answers) ? metadata.answers.filter(answer => intakeField(answer)?.key === field.key) : [];
  if (!records.length) return emptyAnswers('unavailable');
  if (records.length !== 1) return emptyAnswers('invalid');
  const value = records[0].value;
  if (value === '' || value == null || Array.isArray(value) && !value.length) {
    const received = Date.parse(contact.received_at);
    // フォームの旧回答を再同期すると、追加された質問の空欄が後から付く場合がある。
    // 選択値のある原本は、追加完了の確認時刻より前でも保持して集計する。
    if (field.introducedAt && Number.isFinite(received) && received < Date.parse(field.introducedAt)) return emptyAnswers('unavailable');
    return emptyAnswers('unanswered');
  }
  const values = Array.isArray(value) ? value : [value];
  // 過去に送信された選択肢は原本を変えず、現行の集計区分に対応付ける。
  const paths = values.map(path => typeof path === 'string' && Object.hasOwn(intakeForm.recognitionAliases, path) ? intakeForm.recognitionAliases[path] : path);
  if (paths.some(path => !RECOGNITION_OPTIONS.includes(path))) return emptyAnswers('invalid');
  return { state: 'answered', paths: RECOGNITION_OPTIONS.filter(path => paths.includes(path)) };
}

function emptyPeriod() {
  return {
    total: 0, answered: 0, confirmed: 0, unknownOnly: 0, unanswered: 0, unavailable: 0, invalid: 0, selections: 0,
    channels: Object.fromEntries(RECOGNITION_OPTIONS.map(option => [option, 0])),
  };
}

function add(period, answer) {
  period.total += 1;
  period[answer.state] += 1;
  if (answer.state !== 'answered') return;
  if (answer.paths.some(path => path !== UNKNOWN)) period.confirmed += 1;
  else period.unknownOnly += 1;
  for (const path of answer.paths) period.channels[path] += 1;
  period.selections += answer.paths.length;
}

function combine(answers) {
  const paths = new Set(answers.flatMap(answer => answer.paths));
  if (paths.size) return { state: 'answered', paths: [...paths] };
  if (answers.some(answer => answer.state === 'invalid')) return emptyAnswers('invalid');
  if (answers.some(answer => answer.state === 'unanswered')) return emptyAnswers('unanswered');
  return emptyAnswers('unavailable');
}

export function recognitionSummary(contacts, cases, periodOf) {
  const forms = { current: emptyPeriod(), previous: emptyPeriod() };
  const validCases = { current: emptyPeriod(), previous: emptyPeriod() };
  const linked = new Map();
  for (const contact of contacts) {
    const answer = recognitionResponse(contact);
    const window = periodOf(contact.received_at);
    if (window) add(forms[window], answer);
    if (contact.case_id) {
      if (!linked.has(contact.case_id)) linked.set(contact.case_id, []);
      linked.get(contact.case_id).push(answer);
    }
  }
  for (const item of cases) {
    if (item.status !== 'active' || Number(item.countable) !== 1 || item.verdict !== 'valid') continue;
    const window = periodOf(item.first_received_at);
    if (!window) continue;
    add(validCases[window], combine(linked.get(item.id) ?? []));
  }
  return { forms, validCases };
}
