import { rank, rankHistory, searchObservations } from './rank-observations.mjs';
import { rankDropSummary } from './rank-drops.mjs';
import { cities, focus, county } from './hyogo-areas.mjs';
import { block, dataTable, escape, fold, number } from './charts.mjs';

function comparison(report, {lookup, daily}) {
  const locations = report.cities ?? [focus];
  const cell = (term, city) => {
    const { row, issue: pending } = lookup(term, city);
    if (pending) return '判定保留（' + pending.reason + '）' + (row ? '　前回 ' + rank(row) + '（' + row.day + '）' : '');
    return row ? `${rank(row)}（${row.day}）` : '未取得';
  };
  const table = groups => {
    const rows = groups.flatMap(([label, terms]) => terms.map(term =>
      [term, label, ...locations.map(city => cell(term,city))]));
    return rows.length ? dataTable(['検索語', '頻度', ...locations.map(city => `${city}からの検索`)], rows,
      {caption:'自社の直近の順位と取得日', text:[0,1,2,3], stacked:true}) : '';
  };
  if (Array.isArray(report.related)) {
    const priority = table([['毎朝優先', daily]]);
    const extra = table([['追加枠', report.related]]);
    return (report.day && report.cities?.length === 2 && priority
      ? fold(`全地域の直近の順位と取得日（優先${number(daily.length)}語）`, priority)
      : priority) + (extra ? fold(`追加枠の検索語（${number(report.related.length)}語）`, extra) : '');
  }
  const groups = report.daily ? [
    ['毎朝優先', daily], ['原則隔日', report.repeat], ['追加枠', report.extra],
  ] : [['以前の記録', [...new Set(report.rows.map(row => row.term))]]];
  return table(groups);
}

function heldCount(held, checked, unit = '件') {
  return Number.isInteger(held) && (held > 0 || checked > 0) ? number(held) + unit : '未確認';
}

function coverage(groups) {
  const rows = groups.map(({name,topics,complete,single,known,pending,missing}) =>
    [name, ...[topics.length, complete, single, topics.length - complete - single].map(number), heldCount(pending, known, ''), number(missing)]);
  if (!rows.length) return '';
  return '<h4>県名・市名ごとの確認状況</h4><p>「兵庫」は県名を入れた検索語です。各地域の重点語を明石と東京から検索します。保留・未確認は地点別に集計し、追加枠と前日の順位は除きます。</p>' +
    dataTable(['検索語の地域','対象語','両地点で確認','1地点のみ','両地点とも未確認','判定保留（地点）','未送信・応答待ち（地点）'],rows,
      {caption:'兵庫県と重点7市の当日分の取得状況',stacked:true});
}

function detail(row) {
  const sites = row.results.map(link =>
    `<li><strong>${escape(link.title)}</strong><br><small>${escape(link.host)}${escape(link.page)}</small></li>`).join('');
  const history = rankHistory(row);
  const trend = history.length > 1 ? dataTable(['取得日','自社の順位'],history,{caption:'直近30回までの記録',text:[1]}) : '';
  return fold(`${row.term}（${row.city ?? focus}・${row.day}）`,
    (row.page ? `<p>自社の掲載ページ　${escape(row.page)}</p>` : '') + trend +
    (sites ? `<h5>直近の掲載順</h5><ol>${sites}</ol>` : ''));
}

function reviewList(report) {
  if (!report.reviews?.length) return '';
  const entries = report.reviews.map(row => [
    row.path === '/' ? 'トップページ' : row.path, `${row.term}（計${number(row.count)}語のうちの例）`, row.evidence,
    row.sites.join('、') || '共通なし', row.repeat ? '2日連続' : '観測中', row.check,
  ]);
  const followup = report.reviews.flatMap(row => (row.observations ?? []).map(item =>
    [item.term, item.evidence, item.repeat ? '2日連続' : '観測中', row.path, row.check]));
  const actions = followup.length ? fold('地域別に改善する検索語と確認事項（' + number(followup.length) + '語）',
    `<p>${focus}を優先し、同じページの課題をまとめます。地域ごとの質問に本文で答え、根拠と相談条件を確認し、変更後も同じ語で測ります。</p>` +
    dataTable(['検索語','検索地点別の順位','観測状況','見直すページ','点検内容'],followup,
      {caption:'検索語別の見直し候補', text:[0,1,2,3,4], stacked:true})) : '';
  return '<h4>次に見直すページ</h4><p>明石・東京で各5件以上を取得し、両地点で自社が上位3件に見つからなかった検索語を集計しています。同じ語で2日続いたページを、読み直しの候補にします。</p>' +
    dataTable(['確認先', '代表の検索語', '自社の順位', '両地点の上位3件に共通するサイト', '観測状況', '確認する点'], entries,
      {caption:'自社ページごとの確認事項', text:[0,1,2,3,4,5], stacked:true}) + actions;
}

function diagnosis(health) {
  if (!health?.days?.length) return '';
  const comparison = health.comparison;
  const change = comparison
    ? `<p>${escape(comparison.day)}と共通の${number(comparison.count)}条件で、判定できた件数は${number(comparison.before)}件から${number(comparison.after)}件に変わりました。</p>
       <p>保留の解消 ${number(comparison.recovered)}件　新たな保留 ${number(comparison.new)}件　両日とも保留 ${number(comparison.both)}件</p>`
    : '<p class="muted">同じ検索語と地点で判定結果を比較できる日がそろうと、解消と新たな保留の件数が表示されます。</p>';
  const anchor = health.baseline;
  const baseline = anchor && anchor.day !== comparison?.day
    ? `<p>観測方法の変更前（${escape(anchor.day)}）と共通の${number(anchor.count)}条件では、判定済みが${number(anchor.before)}件から${number(anchor.after)}件に変わりました。</p>` : '';
  // 送信した条件の記録がない日は、条件別に分けず件数だけを示す。
  const rows = health.days.map(row => row.decided == null ? [
    row.day, row.order, `条件不明（送信${number(row.used)}回・判定${number(row.checked)}件）`,
    `条件不明 ${number(row.unknown)}件`, ...Array(4).fill('記録なし'),
  ] : [
    row.day, row.order, `${number(row.decided)} / ${number(row.goal)}`, heldCount(row.held, row.decided) + (row.unknown ? `（ほかに条件不明 ${number(row.unknown)}件）` : ''),
    number(row.notices)+'件', number(row.goal-row.sent)+'件', number(row.adjacent)+'回',
    row.elapsed_ms == null ? '記録なし' : number(row.elapsed_ms)+'ミリ秒',
  ]);
  return '<h4>保留の原因と改善状況</h4>' +
    (health.stop ? `<p>停止した箇所　${escape(health.stop)}</p>` : '') +
    `<p><strong>${escape(health.next || '')}</strong></p>${change}` +
    fold('重点条件の推移と観測方法を見る（直近30日）', baseline +
    dataTable(['取得日','観測方法','判定済み / 重点','保留','うち取得元の通知あり','未送信・応答待ち','同じ語の連続送信','平均応答時間'], rows,
      {caption:'地点別の重点条件と全送信の記録', text:[0,1,2,3,4,5,6,7],stacked:true}) +
    '<p>同じ語の連続送信と平均応答時間には追加枠も含めます。応答時間は処理前の待機を除き、時刻の記録がある回だけで計算します。</p>' +
    '<p>同じ条件で両日とも判定か保留が確定した分を比較します。未送信・応答待ちは比較から外します。</p>');
}

function issueList(report) {
  function list(items, heading) {
    if (!items?.length) return '';
    const rows = items.map(entry => [
      entry.day, entry.term, entry.city, entry.reason, [entry.detail, entry.timing].filter(Boolean).join('・') || '記録なし', entry.action,
    ]);
    return fold(heading + '（' + number(items.length) + '件）',
      dataTable(['調査日','検索語','検索地点','保留理由','応答の記録','対応'], rows,
        {caption:heading,text:[0,1,2,3,4,5],stacked:true}));
  }
  const counts = Object.entries(report.reasons ?? {}).map(([name,n]) => escape(name) + ' ' + number(n) + '件');
  return (counts.length ? '<h4>判定保留の理由（再確認で解決した分を除く）</h4><p>' + counts.join('、') +
    '</p><p>判定できなかった条件は掲載なしの集計から除きます。前回の順位には取得日を付けています。</p>' : '') +
    list(report.issues,'今回の検索語と地点ごとの記録') + list(report.recovered,'再確認で取得済み') + list(report.past_issues,'前日までの記録（直近100件まで）');
}

export function rankProgress(scope, observations = searchObservations(scope?.organic_check)) {
  const report = scope?.organic_check;
  if (!report || !Array.isArray(report.rows)) return null;
  const date = report.day && report.status !== 'unset' ? `${escape(report.day)}　` : '';
  const notice = `<p>${date}${escape(report.message)}</p>`;
  const quote = Number.isInteger(report.left)
    ? `<p>本日の送信予定 ${number(report.quota)}回　共有無料枠の残り（見込み）${number(report.left)} / ${number(report.cap)}回${report.renewal ? '　次回更新日 ' + escape(report.renewal) : ''}</p>` : '';
  const plan = report.cities
    ? fold('調査地点と再開時刻・無料枠の使い方（spread-5）', `<p>毎朝7時（日本時間）に、明石と東京のスマホでそれぞれ検索します。予備回は12時30分・15時30分・18時30分・21時30分です。未送信分を先に調べます。判定保留は15秒以上空け、同じ回で最大2巡まで再送します。1回送るごとに無料枠を1件使ったものとして数え、非課金の通知が届いた分だけ戻します。課金された可能性がある送信は1条件3回までです。失敗が続いた場合は次の予備回で、再送の少ない条件から続けます。毎月1日は、無料枠の更新を確かめてから始めます。検索語に入れるのは${county}と${cities.join('、')}です。${focus}を優先し、初回は1語につき2地点で計2回送信します。共有の無料枠から8回分を残し、再確認を含めて1日最大320回です。</p>`) : '';
  const held = report.unconfirmed ?? (report.status === 'running' || report.rechecks ? null : report.used - report.checked);
  const pending = heldCount(held, report.checked);
  const usage = Number.isInteger(report.used)
    ? `<p>送信済み ${number(report.used)}回${report.rechecks ? '（うち再確認 ' + number(report.rechecks) + '回、解消 ' + number(report.recovered?.length ?? 0) + '件）' : ''}　判定できた条件 ${number(report.checked)}件　順位の判定保留 ${pending}　未送信 ${number(Math.max(0, report.quota - report.used))}回</p>` : '';
  const details = report.rows.map(detail).join('');
  return block('organic-check', '他社と自社の自然検索の順位', rankDropSummary(report.drops) + notice + quote + usage + diagnosis(report.health) + coverage(observations.groups) + issueList(report) + plan + reviewList(report) + comparison(report, observations) +
    (details ? '<h4>自社の順位の推移と上位サイト</h4><p class="muted">Googleの自然検索を上位10件まで記録します。</p>' + fold('地点別の履歴と掲載順を開く', details) : ''));
}
