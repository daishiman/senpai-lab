import { dataTable, escape, number } from './charts.mjs';
import { block } from './discovery-summary.mjs';

function rank(row) {
  if (row.position) return `${number(row.position)}位`;
  return row.depth ? `取得した${number(row.depth)}件に掲載なし` : '自然検索の結果なし';
}

function comparison(report) {
  const cities = report.cities ?? ['明石'];
  if (report.related) {
    const primary = comparison({issues:report.issues,cities,rows:report.rows,daily:report.daily,repeat:[],extra:[]});
    const extra = comparison({issues:report.issues,cities,rows:report.rows,daily:[],repeat:[],extra:report.related});
    return primary + `<details class="more"><summary>追加枠の検索語（${number(report.related.length)}語）</summary>${extra}</details>`;
  }
  const groups = report.daily ? [
    ['毎朝優先', report.daily], ['原則隔日', report.repeat], ['追加枠', report.extra],
  ] : [['以前の記録', [...new Set(report.rows.map(row => row.term))]]];
  const rows = groups.flatMap(([label, terms]) => terms.map(term => {
    const results = cities.map(city => {
      const pending = report.issues?.find(note => note.term === term && note.city === city);
      const row = report.rows.find(r => r.term === term && (r.city ?? '明石') === city);
      if (pending) return '判定保留（' + pending.reason + '）' + (row ? '　前回 ' + rank(row) + '（' + row.day + '）' : '');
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

function reviewList(report) {
  if (!report.reviews?.length) return '';
  const entries = report.reviews.map(row => [
    row.path === '/' ? 'トップページ' : row.path, `${row.term}（計${number(row.count)}語のうちの例）`, row.evidence,
    row.sites.join('、') || '共通なし', row.repeat ? '2日連続' : '観測中', row.check,
  ]);
  const followup = report.reviews.flatMap(row => (row.observations ?? []).map(item =>
    [item.term, item.evidence, item.repeat ? '2日連続' : '観測中', row.path, row.check]));
  const actions = followup.length ? '<details class="more"><summary>地域別に改善する検索語と確認事項（' + number(followup.length) + '語）</summary>' +
    '<p>明石市を優先し、同じページの課題をまとめます。地域ごとの質問に本文で答え、根拠と相談条件を確認し、変更後も同じ語で測ります。</p>' +
    dataTable(['検索語','検索地点別の順位','観測状況','見直すページ','点検内容'],followup,
      {caption:'検索語別の見直し候補', text:[0,1,2,3,4], stacked:true}) + '</details>' : '';
  return '<h4>次に見直すページ</h4><p>明石・東京で各5件以上を取得し、両地点で自社が上位3件に見つからなかった検索語を集計しています。同じ語で2日続いたページを、読み直しの候補にします。</p>' +
    dataTable(['確認先', '代表の検索語', '自社の順位', '両地点の上位3件に共通するサイト', '観測状況', '確認する点'], entries,
      {caption:'自社ページごとの確認事項', text:[0,1,2,3,4,5], stacked:true}) + actions;
}

function issueList(report) {
  function list(items, heading) {
    if (!items?.length) return '';
    const rows = items.map(entry => [
      entry.day, entry.term, entry.city, entry.reason, entry.detail || '記録なし', entry.action,
    ]);
    return '<details class="more"><summary>' + heading + '（' + number(items.length) + '件）</summary>' +
      dataTable(['調査日','検索語','検索地点','保留理由','応答の記録','対応'], rows,
        {caption:heading,text:[0,1,2,3,4,5],stacked:true}) + '</details>';
  }
  const counts = Object.entries(report.reasons ?? {}).map(([name,n]) => escape(name) + ' ' + number(n) + '件');
  return (counts.length ? '<h4>初回に順位を判定できなかった理由</h4><p>' + counts.join('、') +
    '</p><p>判定できなかった条件は掲載なしの集計から除きます。前回の順位には取得日を付けています。</p>' : '') +
    list(report.issues,'今回の検索語と地点ごとの記録') + list(report.recovered,'再確認で取得済み') + list(report.past_issues,'前日までの記録（直近100件まで）');
}

export function rankProgress(scope) {
  const report = scope?.organic_check;
  if (!report || !Array.isArray(report.rows)) return null;
  const date = report.day && report.status !== 'unset' ? `${escape(report.day)}　` : '';
  const notice = `<p>${date}${escape(report.message)}</p>`;
  const quote = Number.isInteger(report.left)
    ? `<p>本日の取得 ${number(report.checked)} / ${number(report.quota)}回　共有無料枠の残り（見込み）${number(report.left)} / ${number(report.cap)}回${report.renewal ? '　次回更新日 ' + escape(report.renewal) : ''}</p>` : '';
  const plan = report.cities
    ? '<p>毎朝7時（日本時間）に明石と東京のスマホで、明石・兵庫と神戸・姫路・尼崎・西宮・加古川・伊丹を含む検索語を調べます。1語につき2地点で2回分です。明石市を最優先に、7市と県名で共通の10テーマを繰り返し調べます。月5,000回のうち8回分を確保し、残日数に合わせて1日最大200回まで調べます。</p>' : '';
  const usage = Number.isInteger(report.used)
    ? `<p>送信済み ${number(report.used)}回　順位の判定保留 ${number(report.unconfirmed ?? (report.used - report.checked))}回　未送信 ${number(Math.max(0, report.quota - report.used))}回</p>` : '';
  const details = report.rows.map(detail).join('');
  return block('organic-check', '他社と自社の自然検索の順位', notice + quote + usage + issueList(report) + plan + reviewList(report) + comparison(report) +
    (details ? '<h4>自社の順位の推移と上位サイト</h4><p class="muted">Googleの自然検索を上位10件まで記録します。</p>' + `<details class="more"><summary>地点別の履歴と掲載順を開く</summary>${details}</details>` : ''));
}
