import { dataTable, escape, number } from './charts.mjs';
import { block } from './discovery-summary.mjs';

const total = values => values.reduce((sum, value) => sum + value, 0);
const share = (value, base) => (100*value/base).toFixed(1) + '％';
const fold = (title, body) => '<details class="more"><summary>' + escape(title) + '</summary>' + body + '</details>';

function sectors(region, codes) {
  return region.sectors.map((value,index) => [codes[index],value])
    .sort((a,b) => b[1] - a[1]).filter(([,value]) => value > 0);
}

function regionalTable(title, items, stats) {
  const data = items.map(row => {
    const industries = sectors(row,stats.industries).slice(0,2)
      .map(([name,n]) => name + ' ' + number(n)).join('、');
    return [row.name, number(row.size[0]), share(row.size[0],stats.prefecture.size[0]), number(total(row.size)),
      number(row.hq), industries];
  });
  return dataTable(['地域','50〜99人の拠点','県内比','50人以上の拠点','全規模の会社数','50〜99人の主な業種と拠点数'], data,
    {caption:title,text:[2,5],stacked:true});
}

function regionDetails(stats) {
  const rows = [...stats.municipalities,...stats.wards].map(city => {
    const header = city.name + '　' + number(city.size[0]) + '事業所';
    const bySize = dataTable(['常用雇用者規模','会社の事業所数'],
      ['50〜99人','100〜199人','200〜299人','300人以上'].map((label,i) => [label,number(city.size[i])]),
      {caption:city.name+'の規模別事業所数'});
    const bySector = dataTable(['業種','50〜99人の拠点数'],sectors(city,stats.industries).map(([name,n]) => [name,number(n)]),
      {caption:city.name+'の業種別内訳'});
    return fold(header, '<p>会社の全規模の事業所は' + number(city.total) + '拠点。このうち50〜99人の割合は' +
      share(city.size[0],city.total) + 'です。</p>' + bySize + bySector);
  });
  return fold('市町・区ごとの規模別と業種別の内訳',rows.join(''));
}

function candidates(examples) {
  if (!examples?.list?.length) return '';
  const rows = examples.list.map(row => [row.place,row.name,number(row.size),row.asof,row.ref]);
  return fold('従業員数を公表している会社の例（' + number(rows.length) + '社）',
    '<p>確認日 ' + escape(examples.checked) +
    '。公開資料の従業員数は、統計の常用雇用者と条件や時点が異なる場合があります。各社の最新の人数と相談窓口を確認してからお使いください。</p>' +
    dataTable(['所在地','会社名','従業員数（人）','人数の基準日','公開資料'],rows,
      {caption:'公表された人数が50〜99人の会社例',text:[1,3,4],links:[4],stacked:true}));
}

export function hyogoMarket(stats) {
  if (!stats?.municipalities?.length) return null;
  const places=stats.municipalities;
  const top=places.slice(0,7);
  const region=stats.prefecture;
  const seven=total(top.map(row => row.size[0]));
  const hq = dataTable(['本社所在地','50〜99人の会社数','50人以上の会社数','全規模の会社数'],
    stats.companies.map((row,i) => [row.name,number(row.sizes[0]),number(total(row.sizes)),number(i===0?region.hq:places[0].hq)]),
    {caption:'会社全体の常用雇用者数で集計した会社数'});
  const links=stats.sources.map(entry => '<a target="_blank" rel="noopener noreferrer" href="https://www.e-stat.go.jp/stat-search/files?layout=dataset&amp;stat_infid=' +
    encodeURIComponent(new URL(entry.url).searchParams.get('stat_infid'))+'">'+escape(entry.table)+'</a>');
  const lead = '<p><strong>県内の50〜99人の会社の事業所は' + number(region.size[0]) +
    '拠点。上位7市に' + number(seven) + '拠点（' + share(seven,region.size[0]) + '）があります。</strong></p>' +
    '<p>地域名を選ぶときは、各拠点で働く常用雇用者の数を使います。本社・支店・工場・店舗をそれぞれ1拠点と数えます。会社全体の人数は下の会社数で確認できます。</p>';
  const evidence = '<h4>会社全体で50〜99人の企業</h4>' + hq +
    '<p>企業全体の規模別に会社数を確認できるのは、県内では兵庫県計と神戸市です。全規模の会社数は本社所在地で集計しています。神戸市の数は兵庫県計に含まれます。</p>' +
    '<p class="muted">常用雇用者は無期雇用または1か月以上の契約で雇用されている人です。中小企業の判定には業種・資本金なども関わります。拠点の多さは検索需要や成約率の実績とは別に確認してください。</p>';
  return block('hyogo-market','兵庫県の営業候補地域｜50〜99人規模',lead +
    regionalTable('重点7市の規模と業種',top,stats) +
    fold('全41市町の比較を開く（29市・12町）',regionalTable('兵庫県全41市町',places,stats)) +
    fold('神戸市9区の内訳を開く',regionalTable('神戸市の内訳・県計に再加算しない',stats.wards,stats)) +
    regionDetails(stats) + evidence + candidates(stats.examples) +
    '<p>基準日 ' + escape(stats.date) + '　記録日 ' + escape(stats.reviewed) +
    '<br>出典　' + escape(stats.source) + '（e-Stat）を加工　' + links.join('　') + '</p>');
}
