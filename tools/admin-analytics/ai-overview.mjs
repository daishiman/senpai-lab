import { escape } from './charts.mjs';

const labels = new Map([
  ['cited', '概要に自社のリンクあり'], ['shown', '概要に自社のリンクなし'],
  ['absent', '概要の表示なし'], ['unknown', '判定できず'],
]);

export function aiOverview(report) {
  const title = 'GoogleのAIによる概要: ';
  const rows = Object.entries(report?.ai_overview ?? {}).filter(([,state]) => labels.has(state));
  if (!rows.length) return `<p>${title}次の取得で確認します</p>`;
  const checked = rows.filter(([,state]) => state !== 'unknown');
  const shown = checked.filter(([,state]) => state !== 'absent');
  const cited = shown.filter(([,state]) => state === 'cited');
  const result = checked.length
    ? `確認 ${checked.length}語・表示 ${shown.length}・自社の引用 ${cited.length}` : '判定できず';
  const items = rows.map(([term,state]) => `<li>${escape(term)}　${labels.get(state)}</li>`);
  return `<details class="area-topics"><summary>${title}${result}（${escape(report.day)}）</summary>
    <ul>${items.join('')}</ul><p class="muted">明石からの検索で、判定できた語だけを数えます。手動記録や自動確認には足しません。</p></details>`;
}
