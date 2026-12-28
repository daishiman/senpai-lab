// Authentication is provided by the existing admin route. This module never handles public traffic.
export const videoId = /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,59}$/;
const revisionId = /^[a-f0-9-]{36}$/;
const numberFields = ['volume', 'old', 'new', 'check', 'days'];
const validNumber = n => Number.isFinite(n) && n >= 0 && n <= 10000;
function validWorkflow(flow) {
  const text = s => typeof s === 'string' && s.trim().length > 0 && s.length <= 500;
  const series = a => Array.isArray(a) && a.length >= 2 && a.length <= 20 && a.every(text);
  return flow && text(flow.problem) && series(flow.connections) && series(flow.steps) &&
    (flow.agent == null || (Array.isArray(flow.agent) && flow.agent.length === 7 && flow.agent.every(text))) &&
    (flow.proposal == null || typeof flow.proposal === 'boolean');
}
function validEntry(row) {
  return row && videoId.test(row.id) && typeof row.id === 'string' &&
    typeof row.title === 'string' && row.title.trim() && row.title.length <= 230 &&
    typeof row.script === 'string' && row.script.length <= 12000 &&
    typeof row.done === 'boolean' &&
    (row.workflow == null || validWorkflow(row.workflow)) &&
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

export async function recordingData(db, data) {
  if (data) {
    if (data.operation === 'import') {
      const rows = data.rows;
      if (!Array.isArray(rows) || rows.length < 1 || rows.length > 500 ||
          !rows.every(validEntry) || new Set(rows.map(r => r.id)).size !== rows.length) return 400;
      const history = data.history ?? [];
      const keys = new Set(rows.map(plan => plan.id));
      if (!Array.isArray(history) || !history.every(e => e && keys.has(e.id) &&
          typeof e.done === 'boolean' && validRecordingDay(e.recordedOn,e.done) && revisionId.test(e.previous) &&
          typeof e.at === 'string' && Number.isFinite(Date.parse(e.at)) &&
          (e.measurement === null || validMeasure(e.measurement)))) return 400;
      // A later import refreshes the draft, never a saved state or its audit trail.
      const drafts = db.prepare("INSERT INTO youtube_plans (id, script_data, initial_flag) " +
        "SELECT json_extract(value,'$.id'),value,json_extract(value,'$.done') FROM json_each(?) WHERE 1 " +
        "ON CONFLICT(id) DO UPDATE SET script_data=CASE " +
        "WHEN json_extract(script_data,'$.title') IS NOT json_extract(excluded.script_data,'$.title') THEN excluded.script_data " +
        "WHEN json_type(excluded.script_data,'$.workflow') IS NULL AND json_type(script_data,'$.workflow')='object' " +
        "THEN json_set(excluded.script_data,'$.workflow',json_extract(script_data,'$.workflow')) " +
        "WHEN json_type(excluded.script_data,'$.workflow')='object' AND json_type(excluded.script_data,'$.workflow.agent') IS NULL " +
        "AND json_type(script_data,'$.workflow.agent')='array' AND json_extract(script_data,'$.workflow.problem')=json_extract(excluded.script_data,'$.workflow.problem') " +
        "THEN json_set(excluded.script_data,'$.workflow.agent',json_extract(script_data,'$.workflow.agent')) " +
        "ELSE excluded.script_data END")
        .bind(JSON.stringify(rows));
      if (history.length) {
        // Keep the order of each plan's changes, and preserve existing history on re-import.
        const restore = db.prepare("INSERT INTO youtube_plan_events(plan_id,revision,checked,measured,recorded_on,at_utc) " +
          "SELECT json_extract(value,'$.id'),json_extract(value,'$.previous'),json_extract(value,'$.done')," +
          "COALESCE(json_extract(value,'$.measurement'),'null'),json_extract(value,'$.recordedOn'),json_extract(value,'$.at') FROM json_each(?) " +
          "WHERE json_extract(value,'$.id') NOT IN (SELECT plan_id FROM youtube_plan_events) ORDER BY key DESC")
          .bind(JSON.stringify(history));
        await db.batch([drafts,restore]);
      } else {
        await drafts.run();
      }
    } else {
      const { id, previous, done, measurement, recordedOn = null } = data;
      if (data.operation !== 'save' || typeof id !== 'string' || !videoId.test(id) ||
          typeof previous !== 'string' || (previous && !revisionId.test(previous)) ||
          typeof done !== 'boolean' || !validRecordingDay(recordedOn,done) ||
          (measurement !== null && !validMeasure(measurement))) return 400;
      const result = await db.prepare("INSERT INTO youtube_plan_events (plan_id, revision, checked, measured, recorded_on, at_utc) " +
        "SELECT id, ?, ?, ?, ?, ? FROM youtube_plans WHERE id=? AND COALESCE(" +
        "(SELECT revision FROM youtube_plan_events WHERE plan_id=? ORDER BY seq DESC LIMIT 1),'')=?")
        .bind(crypto.randomUUID(), Number(done), JSON.stringify(measurement), recordedOn, new Date().toISOString(), id, id, previous).run();
      if (result.meta.changes !== 1) return 409;
    }
  }
  const plans = await db.prepare("SELECT script_data, initial_flag FROM youtube_plans ORDER BY id").all();
  const events = await db.prepare("SELECT plan_id, revision, checked, measured, recorded_on, at_utc FROM youtube_plan_events ORDER BY seq DESC").all();
  return {
    rows: plans.results.map(p => ({ ...JSON.parse(p.script_data), done: !!p.initial_flag })),
    history: events.results.map(e => ({
      id: e.plan_id, previous: e.revision, done: !!e.checked, recordedOn: e.recorded_on,
      measurement: JSON.parse(e.measured), at: e.at_utc,
    })),
  };
}
