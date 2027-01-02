import { conclusion, dataTable, fold, number } from './charts.mjs';
import { rank } from './rank-observations.mjs';

const labels = { lost:'載らなくなった', down:'下がった', watch:'1回下がった', returned:'戻った', new:'新しく載った' };
const words = items => new Set(items.map(item => item.term)).size;
const result = sample => sample ? `${sample.day} ${rank(sample)}` : '記録なし';
const method = '<p>同じ地点・端末で2日以上確認できた語を数えます。保留・未送信・取得5件未満の日は飛ばします。</p>' +
  '<p>掲載なしや3位以上の低下が2回続いたら調べます。基準はその前の7回で、順位がある日の中央値です。</p>' +
  '<p>新しく載った語も「戻った」に含めます。地点ごとに変化が違うときは、同じ語をそれぞれの変化に数えます。</p>';

function details(items) {
  const rows = items.map(item => {
    const action = item.investigate ? '調べる' : ['lost','watch'].includes(item.kind) ? '様子を見る' : '';
    const device = item.device === 'mobile' ? 'スマホ' : item.device;
    const baseline = item.median ? `（中央値 ${number(item.median)}位）` : '';
    return [item.term, `${item.city}・${device}`, [labels[item.kind], action].filter(Boolean).join('・') + baseline,
      result(item.last_listed), result(item.previous), result(item.latest),
      item.investigate ? `${item.path || '対応先未確認'}　${item.check}` : '—'];
  });
  return fold('検索語・地点と確認日を見る', method +
    dataTable(['検索語','地点・端末','変化','前回までの最終掲載','前回','直近','ページと確認する点'], rows,
      {caption:'同じ条件での順位の変化', text:[0,1,2,3,4,5,6], stacked:true}));
}

export function rankDropSummary(drops) {
  if (!drops) return '';
  const {checked, total, items} = drops;
  const coverage = `（比較できた語 ${number(checked)}／全 ${number(total)}）`;
  if (!items.length) return conclusion((checked ? '調べる基準に当たる変化はまだ見つかっていません' : '順位の変化は未確認です') + coverage) +
    fold('比べた条件を見る', method);
  const count = (...kinds) => words(items.filter(item => kinds.includes(item.kind)));
  const summary = `載らなくなった ${count('lost')}語・下がった ${count('down')}語・戻った ${count('returned','new')}語`;
  const watch = words(items.filter(item => item.kind === 'watch' || (item.kind === 'lost' && !item.investigate)));
  return conclusion(summary + coverage + (watch ? `　様子を見る ${watch}語` : '')) + details(items);
}

export function rankDropAction(drops, recs) {
  const items = drops?.items.filter(item => item.investigate);
  if (!items?.length) return null;
  // 同じページの読み直しがあるときは、そのカードで手動の確認点も示す。
  const match = recs.find(rec => rec.rank_review && items.some(item => item.path === rec.path));
  const title = `順位の変化を調べる（${words(items)}語）`;
  const html = () => `<h3 id="rank-investigation">${title}</h3><p>公開の不具合、内容の不足、ページの重なりの順に手作業で確認します。</p>` + details(items);
  return { match, title, href:'/admin/analytics/?view=actions#rank-investigation', html };
}
