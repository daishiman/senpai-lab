import { dataTable, escape, number } from './charts.mjs';
import { block } from './discovery-summary.mjs';

export function rankProgress(scope) {
  const report = scope?.organic_check;
  if (!report || !Array.isArray(scope.watch) || !Array.isArray(report.rows)) return null;
  const total = scope.watch.length;
  const count = report.rows.length;
  const today = report.day ? `${escape(report.day)}　` : '';
  const notice = `<p>${today}${escape(report.message)}</p>`;
  const progress = `<p>重点語${number(total)}語のうち、順位を調査した語は${number(count)}語です。未調査は${number(total-count)}語です。</p>`;
  const quote = Number.isInteger(report.left)
    ? `<p>本日の取得 ${number(report.checked)} / ${number(report.quota)}語　無料枠の残り（見込み）${number(report.left)} / ${number(report.cap)}回　次回更新日 ${escape(report.renewal)}</p>` : '';
  const example = `<p class="muted">検索地点は明石、端末はスマホに固定し、Googleの自然検索を上位10件まで記録します。日付は検索語ごとの取得日です。</p>`;
  const rows = report.rows.map(row => {
    const position = row.position ? `${number(row.position)}位` : row.depth ? `取得した${number(row.depth)}件に掲載なし` : '自然検索の結果なし';
    const first = row.results[0]?.host ?? '—';
    return [row.term, row.day, position, row.page || '—', first];
  });
  const summary = count ? dataTable(['検索語','取得日','自社の順位','掲載ページ','先頭のサイト'], rows,
    {caption:'検索語別の直近の掲載位置', text:[0,1,2,3,4]}) : '';
  const details = report.rows.filter(r => r.results.length).map(row => {
    const sites = row.results.map(link =>
      `<li><strong>${escape(link.title)}</strong><br><small>${escape(link.host)}${escape(link.page)}</small></li>`).join('');
    return `<details class="more"><summary>${escape(row.term)}（${escape(row.day)}）</summary><ol>${sites}</ol></details>`;
  }).join('');
  return block('organic-check', '他社と自社の自然検索の順位', notice + progress + quote + example + summary +
    (details ? `<h4>検索語ごとの掲載順</h4>${details}` : ''));
}
