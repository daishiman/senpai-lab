import { escape, dataTable } from './charts.mjs';

export async function loadOperationHistory(env) {
  const db = env.ANALYTICS_HISTORY_DB;
  if (!db?.prepare) return {status:'not_configured',runs:[]};
  try {
    const result = await db.prepare('SELECT run_id, attempt, kind, commit_sha, status, stage, run_url, checked_at FROM operation_runs ORDER BY checked_at DESC LIMIT 30').all();
    return {status:'ready',runs:result.results ?? []};
  } catch {
    return {status:'unavailable',runs:[]};
  }
}

const statuses = {success:'成功',failure:'失敗',cancelled:'中止',skipped:'見送り'};
const stages = {verification:'検査・配信先',migration:'DB更新',upload:'アップロード',smoke:'公開後の点検',complete:'完了','public-check':'公開監視'};

export function renderOperationHistory(value) {
  if (value?.status !== 'ready') return `<section><h2>配信と定期監視の記録</h2><p class="notice">${value?.status==='unavailable'?'本番の運用履歴DBを読み込めません。':'本番の運用履歴DBへの接続を待っています。'}</p></section>`;
  const runs = value.runs ?? [];
  const rows = runs.map(run=>[run.checked_at,run.kind==='deployment'?'配信':'定期監視',statuses[run.status]??'不明',stages[run.stage]??'不明',String(run.commit_sha??'').slice(0,8),`${run.run_id}-${run.attempt}`]);
  const latest = runs[0];
  const url = latest?.run_url;
  const link = typeof url==='string' && /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/actions\/runs\/\d+$/.test(url) ? `<p><a href="${escape(url)}">直近のGitHub Actionsログを開く →</a></p>` : '';
  return `<section><h2>配信と定期監視の記録</h2><p class="muted">本番DBに保存した直近30件の実行結果です。</p>${dataTable(['確認日時','処理','結果','段階','コミット','実行ID'],rows)}${link}</section>`;
}
