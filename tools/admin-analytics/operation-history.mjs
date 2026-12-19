import { escape, dataTable } from './charts.mjs';

export async function loadOperationHistory(env) {
  const db = env.ANALYTICS_HISTORY_DB;
  if (!db?.prepare) return {status:'not_configured',runs:[]};
  try {
    const result = await db.prepare('SELECT run_id, attempt, kind, commit_sha, status, stage, run_url, checked_at FROM operation_runs ORDER BY checked_at DESC LIMIT 30').all();
    const latest = await db.prepare("SELECT payload_json FROM monitor_snapshots WHERE kind='cloudflare_health' ORDER BY updated_at DESC LIMIT 1").first();
    const health = latest ? JSON.parse(latest.payload_json) : null;
    return {status:'ready',runs:result.results ?? [],health};
  } catch {
    return {status:'unavailable',runs:[]};
  }
}

const statuses = {success:'成功',failure:'失敗',cancelled:'中止',skipped:'見送り'};
const stages = {verification:'検査・配信先',migration:'DB更新',upload:'アップロード',smoke:'公開後の点検',monitor:'監視Worker更新',complete:'完了','public-check':'公開監視'};

export function renderOperationHistory(value) {
  if (value?.status !== 'ready') return `<section><h2>配信と定期監視の記録</h2><p class="notice">${value?.status==='unavailable'?'本番の運用履歴DBを読み込めません。':'本番の運用履歴DBへの接続を待っています。'}</p></section>`;
  const runs = value.runs ?? [];
  const rows = runs.map(run=>[run.checked_at,run.kind==='deployment'?'配信':String(run.run_id).startsWith('cf-')?'Cloudflare監視':'定期監視',statuses[run.status]??'不明',stages[run.stage]??'不明',String(run.commit_sha??'').slice(0,8),`${run.run_id}-${run.attempt}`]);
  const latest = runs.find(run=>run.kind==='deployment');
  const url = latest?.run_url;
  const link = typeof url==='string' && /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/actions\/runs\/\d+$/.test(url) ? `<p><a href="${escape(url)}">直近のGitHub Actionsログを開く →</a></p>` : '';
  const health = value.health;
  const stale = health && Date.now()-Date.parse(health.date)>75*60*1000;
  const detail = health ? `<h3>Cloudflareの直近の定期点検</h3><p class="muted">${escape(health.date)}・${escape(health.origin)}${stale?'・75分以上新しい記録がありません':''}</p>${dataTable(['点検対象','HTTP','結果','応答時間（ms）'],(health.checks??[]).map(check=>[check.label,check.http_status??'未取得',check.status==='ok'?'正常':'失敗',check.elapsed_ms]))}` : '<p class="muted">Cloudflareの初回定期点検を待っています。</p>';
  return `<section><h2>配信と定期監視の記録</h2><p class="muted">本番DBに保存した直近30件の実行結果です。</p>${detail}<details class="more"><summary>配信・監視の実行履歴</summary>${dataTable(['確認日時','処理','結果','段階','コミット','実行ID'],rows)}${link}</details></section>`;
}
