import { dataTable, escape, number } from './charts.mjs';
import { block } from './discovery-summary.mjs';

function rank(row) {
  if (row.position) return `${number(row.position)}位`;
  return row.depth ? `取得した${number(row.depth)}件に掲載なし` : '自然検索の結果なし';
}

function comparison(report) {
  const cities = report.cities ?? ['明石'];
  if (report.related) {
    const primary = comparison({cities,rows:report.rows,daily:report.daily,repeat:[],extra:[]});
    const extra = comparison({cities,rows:report.rows,daily:[],repeat:[],extra:report.related});
    return primary + `<details class="more"><summary>追加枠の検索語（${number(report.related.length)}語）</summary>${extra}</details>`;
  }
  const groups = report.daily ? [
    ['毎朝優先', report.daily], ['原則隔日', report.repeat], ['追加枠', report.extra],
  ] : [['以前の記録', [...new Set(report.rows.map(row => row.term))]]];
  const rows = groups.flatMap(([label, terms]) => terms.map(term => {
    const results = cities.map(city => {
      const row = report.rows.find(r => r.term === term && (r.city ?? '明石') === city);
      return row ? `${rank(row)}（${row.day}）` : '未取得';
    });
    return [term, label, ...results];
  }));
  return rows.length ? dataTable(['検索語', '頻度', ...cities.map(city => `${city}からの検索`)], rows,
    {caption:'自社の直近の順位と取得日', text:[0,1,2,3], stacked:true}) : '';
}

function detail(row) {
  const sites = row.results.map(link =>
    `<li><strong>${escape(link.title)}</strong><br><small>${escape(link.host)}${escape(link.page)}</small></li>`).join('');
  const history = (row.samples ?? []).slice().reverse().map(s => [s.day,rank(s)]);
  const trend = history.length > 1 ? dataTable(['取得日','自社の順位'],history,{caption:'直近30回までの記録',text:[1]}) : '';
  return `<details class="more"><summary>${escape(row.term)}（${escape(row.city ?? '明石')}・${escape(row.day)}）</summary>` +
    (row.page ? `<p>自社の掲載ページ　${escape(row.page)}</p>` : '') + trend +
    (sites ? `<h5>直近の掲載順</h5><ol>${sites}</ol>` : '') + '</details>';
}

export function rankProgress(scope) {
  const report = scope?.organic_check;
  if (!report || !Array.isArray(report.rows)) return null;
  const date = report.day && report.status !== 'unset' ? `${escape(report.day)}　` : '';
  const notice = `<p>${date}${escape(report.message)}</p>`;
  const quote = Number.isInteger(report.left)
    ? `<p>本日の取得 ${number(report.checked)} / ${number(report.quota)}回　共有無料枠の残り（見込み）${number(report.left)} / ${number(report.cap)}回${report.renewal ? '　次回更新日 ' + escape(report.renewal) : ''}</p>` : '';
  const plan = report.cities
    ? '<p>毎朝7時（日本時間）に明石と東京のスマホで、明石・兵庫を含む同じ検索語をGoogleで調べます。両地点で1語につき2回分です。重点8語を優先し、共有の無料枠から8回分を残して止めます。</p>' : '';
  const details = report.rows.map(detail).join('');
  return block('organic-check', '他社と自社の自然検索の順位', notice + quote + plan + comparison(report) +
    (details ? '<h4>自社の順位の推移と上位サイト</h4><p class="muted">Googleの自然検索を上位10件まで記録します。</p>' + `<details class="more"><summary>地点別の履歴と掲載順を開く</summary>${details}</details>` : ''));
}
