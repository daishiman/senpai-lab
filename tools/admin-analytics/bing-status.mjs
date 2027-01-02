import { addDays, tokyoDate } from './case-store.mjs';
import { conclusion, dataTable, escape, fold, number } from './charts.mjs';

const labels = {
  crawled: '見つけて読みに来た',
  discovered: '見つけたが、まだ読みに来ていない',
  unseen: 'まだ見つかっていない',
  unavailable: '取得できず',
};

const pending = '公開ページの発見状況は未取得です。';

export function bingStatus(data) {
  const failed = data.api_connection?.status === 'error' ? ['接続'] : [data.sitemap?.status === 'error' && 'サイトマップ', data.search?.status === 'error' && '検索実績'].filter(Boolean);
  const missing = data.url_info?.counts?.unavailable;
  const unknown = missing == null ? pending
    : missing ? 'Bingの発見状況が未取得のページが ' + number(missing) + '件あります。' : '';
  return { data, failed, unknown };
}

export function bingPages(report) {
  if (!report?.counts) return '<p>' + pending + '</p>';
  const pages = Object.entries(report.pages);
  const source = report.sitemap_current ? '公開ページ' : '前回のサイトマップ';
  const counts = Object.entries(labels).map(([state, label]) => [label, number(report.counts[state])]);
  const rows = pages.map(([path, { status, last }]) => [
    path, labels[status], last?.day ?? '—', last?.discovered ?? '—', last?.crawled ?? '—',
    status === 'unavailable' && last ? labels[last.status] : '—',
  ]);
  return `${conclusion(`${source} ${number(pages.length)}件・最終確認日 ${report.checked_on ?? '未確認'}`)}
    ${dataTable(['Bingの発見状況', '件数'], counts, { caption: '公開ページの発見状況' })}
    ${fold('ページごとの確認結果を見る', `
      <p class="muted">${escape(report.day)}に取得できなかったページには、前回の確認日と結果を示します。発見や読み取りだけでは検索結果に出るかは分かりません。</p>
      ${dataTable(['ページ', '今回の結果', '最終確認日', '発見日', '最後に読みに来た日', '前回の結果'], rows, { caption: 'Bingが見つけた日と読みに来た日', text: [1, 2, 3, 4, 5] })}
    `)}`;
}

export function aiCheck(report, now = new Date()) {
  const day = report?.checked_at && tokyoDate(report.checked_at);
  if (!day) return { dates: '最終確認日 未確認・次回 未定', task: '' };
  const due = addDays(day, 7);
  return { dates: `最終確認日 ${day}・次回 ${due}`,
    task: tokyoDate(now) >= due ? 'AI Performanceは公式画面での確認が必要です。' : '' };
}
