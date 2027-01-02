import { dataTable, escape, number } from './charts.mjs';

const labels = {
  crawled: '見つけて読みに来た',
  discovered: '見つけたが、まだ読みに来ていない',
  unseen: 'まだ見つかっていない',
  unavailable: '取得できず',
};

export function bingPages(report) {
  if (!report?.counts) return '<p>公開ページの発見状況は未取得です。</p>';
  const pages = Object.entries(report.pages);
  const source = report.sitemap_current ? '公開ページ' : '前回のサイトマップ';
  const counts = Object.entries(labels).map(([state, label]) => [label, number(report.counts[state])]);
  const rows = pages.map(([path, { status, last }]) => [
    path, labels[status], last?.day ?? '—', last?.discovered ?? '—', last?.crawled ?? '—',
    status === 'unavailable' && last ? labels[last.status] : '—',
  ]);
  return `<p class="conclusion">${source} ${number(pages.length)}件・最終確認日 ${escape(report.checked_on ?? '未確認')}</p>
    ${dataTable(['Bingの発見状況', '件数'], counts, { caption: '公開ページの発見状況' })}
    <details class="more"><summary>ページごとの確認結果を見る</summary>
      <p class="muted">${escape(report.day)}に取得できなかったページには、前回の確認日と結果を示します。発見や読み取りだけでは検索結果に出るかは分かりません。</p>
      ${dataTable(['ページ', '今回の結果', '最終確認日', '発見日', '最後に読みに来た日', '前回の結果'], rows, { caption: 'Bingが見つけた日と読みに来た日', text: [1, 2, 3, 4, 5] })}
    </details>`;
}

const japanDay = date => date.toLocaleDateString('sv-SE', { timeZone: 'Asia/Tokyo' });

export function aiCheck(report, now = new Date()) {
  const checked = report?.checked_at && new Date(report.checked_at);
  if (!checked || Number.isNaN(checked.valueOf())) return { dates: '最終確認日 未確認・次回 未定', task: '' };
  const day = japanDay(checked);
  const next = new Date(day);
  next.setUTCDate(next.getUTCDate() + 7);
  const due = next.toISOString().slice(0, 10);
  return { dates: `最終確認日 ${day}・次回 ${due}`,
    task: japanDay(now) >= due ? 'AI Performanceは公式画面での確認が必要です。' : '' };
}
