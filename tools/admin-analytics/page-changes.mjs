import { dataTable, escape, finite, number, rate } from './charts.mjs';

const fields = { title: '題名', description: '説明文', body: '本文' };

export function queryImpressions(overall, scope) {
  if (!overall || overall.end !== scope.end || overall.missing.length || scope.missing.length) {
    return '<p class="muted">同じ7日間の表示回数は集計待ちです。</p>';
  }
  const total = rows => rows.reduce((sum, counts) => sum + counts[0], 0);
  const all = total(Object.values(overall.current));
  const known = total(Object.values(scope.current).flatMap(group => Object.values(group)));
  return `<p>検索全体の表示 <strong>${number(all)}回</strong>　検索語が分かる表示 <strong>${number(known)}回</strong></p>
    <details class="more"><summary>表示回数が違う理由</summary><p>差はGoogleが検索語を伏せた分などで、表示の減少ではありません。</p></details>`;
}

function comparison(row) {
  if (row.status === 'waiting') return `<p>${escape(row.due)}ごろに集計予定です。</p>`;
  const views = (days, count) => days && finite(count) ? `${number(count)}回（${number(days)}日）` : '未確認';
  const counts = values => Array.isArray(values) ? `表示${number(values[0])}回・クリック${number(values[1])}回` : '未確認';
  const terms = row.queries.map(term => [
    term.query, counts(term.before), counts(term.after),
    term.status === 'compared' ? `${rate(term.baseline_rate)} → ${rate(term.observed_rate)}`
      : term.status === 'unmatched' ? '比べられない' : '測定不能',
  ]);
  const cause = row.status === 'unmeasurable' ? '記録が足りないため測定不能です。'
    : `クリック率 ${rate(row.baseline_rate)} → ${rate(row.observed_rate)}`;
  return `<p>表示 ${views(row.baseline_days, row.baseline_views)} → ${views(row.observed_days, row.views)}　${cause}</p>
    ${terms.length ? `<p class="muted">検索語の取得日数　${row.query_days.map(days => days ? number(days) + '日' : '未確認').join(' → ')}</p>`
      + dataTable(['検索語', '変更前', '変更後', 'クリック率'], terms, { caption: '同じページの検索語別比較', text: [1, 2, 3], stacked: true })
      : '<p class="muted">検索語は未確認です。</p>'}`;
}

export function renderPageChanges(report) {
  if (!report) return '';
  const rows = report.rows.map(row => {
    const items = row.fields.map(key => fields[key]).join('・') || '項目不明';
    const status = row.status === 'waiting' ? '集計待ち' : row.status === 'unmeasurable' ? '測定不能' : row.reference ? '参考' : '比較済み';
    return `<details class="more"><summary>${escape(row.date)}　${escape(row.path)}　${escape(items)}　${status}</summary>
      ${row.reference ? `<p>${escape(row.reference)}</p>` : ''}${comparison(row)}</details>`;
  });
  const missing = report.unconfirmed;
  const notice = !missing ? '今日の公開ページは未確認です。' : missing.length ? `未確認　${missing.map(escape).join('、')}` : '';
  const count = !report.count && notice ? '件数未確認' : `${number(report.count)}件`;
  return `<section id="page-changes"><h2>ページの変更</h2><details class="more"><summary>変更 ${count}　次の判定 ${report.next ? escape(report.next) + 'ごろ' : '予定なし'}</summary>
    ${notice ? `<p class="muted">${notice}</p>` : ''}
    <p class="muted">直近の変更と集計済みの結果です。同じページの同じ日の変更をまとめ、変更日を除く前後28日を比べます。前後とも7日・50表示以上が必要です。</p>
    <p class="muted">変更日は日本時間、検索の集計は米国太平洋時間です。時刻が分からない変更は記録の日付を使います。</p>
    ${rows.join('')}</details></section>`;
}
