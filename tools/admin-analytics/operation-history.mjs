import { loadPagesHealth, renderPagesHealth } from './pages-health.mjs';
import { escape, dataTable } from './charts.mjs';

async function loadRuns(db, kind) {
  try {
    const result = await db.prepare('SELECT run_id, attempt, kind, commit_sha, status, stage, run_url, checked_at FROM operation_runs WHERE kind = ? ORDER BY checked_at DESC LIMIT 30').bind(kind).all();
    return {status:'ready',runs:result.results ?? []};
  } catch {
    return {status:'unavailable',runs:[]};
  }
}

async function loadHealth(db) {
  try {
    const latest = await db.prepare("SELECT payload_json FROM monitor_snapshots WHERE kind='cloudflare_health' ORDER BY updated_at DESC LIMIT 1").first();
    if (!latest) return {status:'pending'};
    const health = JSON.parse(latest.payload_json);
    if (!health || !Number.isFinite(Date.parse(health.date)) || typeof health.origin !== 'string' ||
        !Array.isArray(health.checks) || health.checks.some(check => !check || typeof check.label !== 'string' || !['ok','fail'].includes(check.status))) {
      throw Error('点検記録の形式が不正です');
    }
    return {status:'ready',detail:health};
  } catch {
    return {status:'unavailable'};
  }
}

export async function loadOperationHistory(env) {
  const db = env.ANALYTICS_HISTORY_DB;
  if (!db?.prepare) return {status:'not_configured'};
  const [deployment, monitor, health, pages] = await Promise.all([
    loadRuns(db,'deployment'), loadRuns(db,'health'), loadHealth(db), loadPagesHealth(db),
  ]);
  return {status:[deployment,monitor,health,pages].every(value=>value.status==='unavailable')?'unavailable':'ready',deployment,monitor,health,pages};
}

const statuses = {success:'成功',failure:'失敗',cancelled:'中止',skipped:'見送り'};
const stages = {verification:'検査・配信先',migration:'DB更新',upload:'アップロード',smoke:'公開後の点検',monitor:'監視Worker更新',complete:'完了','public-check':'公開監視'};
const MONITOR_STALE_MS = 75*60*1000;

function monitoringIssue(value) {
  if (value?.status !== 'ready') return '';
  const cutoff = Date.now() - MONITOR_STALE_MS;
  const health = value.health?.detail;
  if (health && Date.parse(health.date) <= cutoff) return 'Cloudflareの定期点検に75分以上新しい記録がありません。監視Workerの稼働状況を確認してください。';
  if (value.health?.status === 'pending' && (value.deployment?.runs ?? []).some(run => run.status === 'success' && run.stage === 'complete' && Date.parse(run.checked_at) <= cutoff)) {
    return '本番配信の完了から75分以上、Cloudflareの初回定期点検の記録がありません。監視Workerの稼働状況を確認してください。';
  }
  return '';
}

export function renderOperationAlert(value) {
  const message = monitoringIssue(value);
  return message ? `<aside class="operation-alert" role="status"><strong>監視の確認が必要です</strong><p>${escape(message)}</p><a href="#operation-history">点検記録を見る →</a></aside>` : '';
}

function renderRuns(value, kind) {
  if (value?.status==='unavailable') return '<p class="muted">実行記録を読み込めません。</p>';
  const deployment = kind==='deployment';
  const rows = (value?.runs ?? []).map(run=>[
    run.checked_at,
    ...(deployment ? [] : [String(run.run_id).startsWith('cf-')?'Cloudflare監視':'定期監視']),
    statuses[run.status]??'不明', stages[run.stage]??'不明', String(run.commit_sha??'').slice(0,8), `${run.run_id}-${run.attempt}`,
  ]);
  return dataTable(['確認日時',...(deployment?[]:['監視方式']),'結果','段階',deployment?'配信コミット':'監視実行の版','実行ID'],rows,{caption:deployment?'配信の実行履歴（直近30件）':'定期監視の実行履歴（直近30件）'});
}

function renderCoverage(coverage) {
  if (!coverage) return '<p class="muted">巡回対象の件数は旧版の記録に含まれていません。</p>';
  const {status,sitemap_pages:total,checked_pages:checked,batch,batch_count:count}=coverage;
  if (status !== 'ready' || ![total,checked,batch,count].every(Number.isSafeInteger) ||
      checked<0 || total<checked || count<0 || batch<0 || batch>count) {
    return '<p class="muted">公開サイトマップの巡回対象は未確認です。</p>';
  }
  return `<p class="muted">公開ページ ${total}件のうち今回 ${checked}件を点検${count ? `（巡回 ${batch}/${count}回）` : ''}。${checked<total?'今回の点検対象外のページは、この記録では未確認です。':''}</p>`;
}

export function renderOperationHistory(value, { showAlert = true } = {}) {
  if (value?.status !== 'ready') return `<section id="operation-history"><h2>配信と定期監視の記録</h2><p class="notice">${value?.status==='unavailable'?'本番の運用履歴DBを読み込めません。':'本番の運用履歴DBへの接続を待っています。'}</p></section>`;
  const url = value.deployment?.runs?.[0]?.run_url;
  const link = typeof url==='string' && /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/actions\/runs\/\d+$/.test(url) ? `<p><a href="${escape(url)}">直近のGitHub Actionsログを開く →</a></p>` : '';
  const health = value.health?.detail;
  let detail;
  if (health) {
    detail = `<h3>Cloudflareの直近の定期点検</h3><p class="muted">${escape(health.date)}・${escape(health.origin)}</p>${renderCoverage(health.coverage)}${dataTable(['点検対象','HTTP','結果','応答時間（ms）','確認内容'],health.checks.map(check=>[check.label,check.http_status??'未取得',check.status==='ok'?'正常':'失敗',check.elapsed_ms,check.detail??'—']),{caption:'Cloudflareの直近の定期点検の結果'})}`;
  } else {
    detail = monitoringIssue(value) ? '' : `<p class="muted">${value.health?.status==='unavailable'?'Cloudflareの定期点検の詳細を読み込めません。':'Cloudflareの初回定期点検を待っています。'}</p>`;
  }
  return `<section id="operation-history"><h2>配信と定期監視の記録</h2>${showAlert ? renderOperationAlert(value) : ''}${renderPagesHealth(value.pages)}${detail}<p class="muted">管理者ページの点検対象は未認証時のアクセス制限です。管理者本人のログインは公開時の確認対象です。</p><details class="more"><summary>配信の実行履歴（直近30件）</summary>${renderRuns(value.deployment,'deployment')}${link}</details><details class="more"><summary>定期監視の実行履歴（直近30件）</summary>${renderRuns(value.monitor,'health')}</details></section>`;
}
