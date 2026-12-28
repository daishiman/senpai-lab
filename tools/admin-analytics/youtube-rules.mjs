// 収録管理のAPIと持ち運び用HTMLが同じ規則を使う。関数の外の変数は参照しない。
export function recordingRules() {
  const guideLabels = ['連携のコツ','きっかけ','AIで読み取る','担当に振り分ける','確認して実行','結果を記録する','判断に迷ったら'];
  const videoId = /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,59}$/;
  const revisionId = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/;
  const numberFields = ['volume', 'old', 'new', 'check', 'days'];
  const validNumber = n => Number.isFinite(n) && n >= 0 && n <= 10000;
  function validWorkflow(flow) {
    const text = s => typeof s === 'string' && s.trim().length > 0 && s.length <= 500;
    const series = a => Array.isArray(a) && a.length >= 2 && a.length <= 20 && a.every(text);
    return flow && text(flow.problem) && series(flow.connections) && series(flow.steps) &&
      (flow.agent == null || (Array.isArray(flow.agent) && flow.agent.length === guideLabels.length && flow.agent.every(text))) &&
      (flow.proposal == null || typeof flow.proposal === 'boolean');
  }
  function validEntry(row) {
    return row && typeof row.id === 'string' && videoId.test(row.id) &&
      typeof row.title === 'string' && row.title.trim() && row.title.length <= 230 &&
      typeof row.script === 'string' && row.script.length <= 12000 &&
      typeof row.done === 'boolean' &&
      (row.workflow == null || validWorkflow(row.workflow)) &&
      (row.details == null || (Array.isArray(row.details.roles) && Array.isArray(row.details.roi?.division) &&
        row.details.roles.every(part => Array.isArray(part?.raw)))) &&
      (row.pair == null || (Array.isArray(row.pair) && row.pair.length >= 2 && row.pair.every(Array.isArray))) &&
      Array.isArray(row.industry) && row.industry.every(x => typeof x === 'string' && x.length <= 120) &&
      (row.jobs == null || (Array.isArray(row.jobs) && row.jobs.every(x => typeof x === 'string' && x.length <= 100))) &&
      (row.notes == null || (Array.isArray(row.notes) && row.notes.every(part =>
        Array.isArray(part) && typeof part[0] === 'string' && Array.isArray(part[1]) &&
        part[1].every(point => typeof point === 'string')))) &&
      (row.volume == null || (numberFields.every(key => validNumber(row[key])) &&
        validNumber(row.day) && Number.isInteger(row.volume) && Number.isInteger(row.days) && row.days <= 20));
  }
  function validMeasure(value) {
    return value && ['count','before','after','extra','workdays'].every(k => validNumber(value[k])) &&
      value.workdays > 0 && value.workdays <= 31 && value.count > 0 && Number.isInteger(value.count) &&
      Number.isInteger(value.workdays) && value.before > 0;
  }

  function validRecordingDay(value, done) {
    if (value == null) return true;
    if (!done || typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
    const date = new Date(value);
    return Number.isFinite(date.getTime()) && date.toISOString().slice(0,10) === value;
  }
  function validChange(change) {
    return change && typeof change.id === 'string' && videoId.test(change.id) &&
      typeof change.done === 'boolean' && validRecordingDay(change.recordedOn,change.done) &&
      (change.measurement === null || validMeasure(change.measurement));
  }

  function validBackup({rows,history=[]}, {allowEmpty=false}={}) {
    if (!Array.isArray(rows) || (!allowEmpty && (!rows.length || rows.length > 500)) || !rows.every(validEntry)) return false;
    const ids = new Set(rows.map(row => row.id));
    const revisions = new Set();
    if (ids.size !== rows.length || !Array.isArray(history)) return false;
    for (const e of history) {
      if (!validChange(e) || !ids.has(e.id) || typeof e.previous !== 'string' ||
          !revisionId.test(e.previous) || revisions.has(e.previous) ||
          typeof e.at !== 'string' || !Number.isFinite(Date.parse(e.at))) return false;
      revisions.add(e.previous);
    }
    return true;
  }
  return {validBackup, validChange, videoId, revisionId, guideLabels};
}
