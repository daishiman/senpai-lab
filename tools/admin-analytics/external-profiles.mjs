import { dataTable, escape } from './charts.mjs';
import { block } from './discovery-summary.mjs';

export function externalProfiles(checks) {
  if (!checks?.items?.length) return null;
  const state = { matched: '確認済み', missing: '記載不足', gone: 'ページ消失' };
  const mark = value => value === true ? 'あり' : value === false ? 'なし' : '未確認';
  const rows = checks.items.map(({label, status, presence, url}) => [
    label, state[status] ?? '未確認', mark(presence?.name), mark(presence?.brand), mark(presence?.link), url,
  ]);
  return block('external-profiles', 'プロフィールと第三者の掲載', `
    ${dataTable(['掲載先','照合','氏名','屋号','公式サイトへのリンク','掲載ページ'], rows, {text:[1,2,3,4,5], links:[5]})}
    <p class="muted">${escape(checks.date)}の確認結果です。屋号とリンクの有無は参考です。URLの文字だけならリンクには数えません。</p>`);
}
