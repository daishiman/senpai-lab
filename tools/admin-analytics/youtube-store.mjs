// Authentication is provided by the existing admin route. This module never handles public traffic.
import { recordingRules } from './youtube-rules.mjs';

const {validBackup, validChange, revisionId, videoId} = recordingRules();
export { videoId };

export async function recordingData(db, data) {
  if (data) {
    if (data.operation === 'import') {
      if (!validBackup(data)) return 400;
      const {rows,history=[]} = data;
      // A later import refreshes the draft, never a saved state or its audit trail.
      const drafts = db.prepare("INSERT INTO youtube_plans (id, script_data, initial_flag) " +
        "SELECT json_extract(value,'$.id'),value,json_extract(value,'$.done') FROM json_each(?) WHERE 1 " +
        "ON CONFLICT(id) DO UPDATE SET script_data=CASE " +
        "WHEN json_extract(script_data,'$.title') IS NOT json_extract(excluded.script_data,'$.title') THEN excluded.script_data " +
        "WHEN json_extract(excluded.script_data,'$.workflow') IS NULL AND json_type(script_data,'$.workflow')='object' " +
        "THEN json_set(excluded.script_data,'$.workflow',json_extract(script_data,'$.workflow')) " +
        "WHEN json_type(excluded.script_data,'$.workflow')='object' AND json_extract(excluded.script_data,'$.workflow.agent') IS NULL " +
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
      if (data.operation !== 'save' || !validChange(data) || typeof previous !== 'string' ||
          (previous && !revisionId.test(previous))) return 400;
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
