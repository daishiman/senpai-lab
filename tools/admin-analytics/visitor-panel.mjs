// GA4の同意済み匿名集計と、Search Consoleの検索実績をそれぞれ表示する。
import { dataTable, escape, finite, number, rate, rankedBars } from './charts.mjs';
import { pageLabel } from './analytics-pages.mjs';

const countryNames = { Japan: '日本', JPN: '日本', 'United States': '米国', USA: '米国', China: '中国', CHN: '中国', Taiwan: '台湾', TWN: '台湾', 'South Korea': '韓国', KOR: '韓国' };
const regionNames = { Hyogo: '兵庫県', Osaka: '大阪府', Kyoto: '京都府', Tokyo: '東京都', Hokkaido: '北海道', Nara: '奈良県', Shiga: '滋賀県', Wakayama: '和歌山県', Okayama: '岡山県', Hiroshima: '広島県', Kagawa: '香川県', Tokushima: '徳島県', Aichi: '愛知県', Kanagawa: '神奈川県', Chiba: '千葉県', Saitama: '埼玉県', Fukuoka: '福岡県', Yamagata: '山形県', Aomori: '青森県', Iwate: '岩手県', Miyagi: '宮城県', Akita: '秋田県', Fukushima: '福島県', Ibaraki: '茨城県', Tochigi: '栃木県', Gunma: '群馬県', Niigata: '新潟県', Toyama: '富山県', Ishikawa: '石川県', Fukui: '福井県', Yamanashi: '山梨県', Nagano: '長野県', Gifu: '岐阜県', Shizuoka: '静岡県', Mie: '三重県', Tottori: '鳥取県', Shimane: '島根県', Yamaguchi: '山口県', Ehime: '愛媛県', Kochi: '高知県', Saga: '佐賀県', Nagasaki: '長崎県', Kumamoto: '熊本県', Oita: '大分県', Miyazaki: '宮崎県', Kagoshima: '鹿児島県', Okinawa: '沖縄県' };
const cityNames = { Akashi: '明石市', Itami: '伊丹市', Kobe: '神戸市', Himeji: '姫路市', Kakogawa: '加古川市', Nishinomiya: '西宮市', Amagasaki: '尼崎市', Osaka: '大阪市', Kyoto: '京都市', Yokohama: '横浜市', Yamagata: '山形市' };
const channelNames = { Direct: '直接訪問', 'Organic Search': '自然検索', 'Paid Search': '検索広告', 'Organic Social': 'SNS（自然流入）', 'Paid Social': 'SNS広告', Referral: '外部サイト', Email: 'メール', 'Organic Video': '動画（自然流入）', Unassigned: '分類未設定' };
const deviceNames = { DESKTOP: 'パソコン', MOBILE: 'スマートフォン', TABLET: 'タブレット' };
const unknown = value => value === '(not set)' || !value ? '不明' : value;
const label = (value, dictionary = {}) => Object.hasOwn(dictionary, value) ? dictionary[value] : unknown(value);
const country = value => label(String(value ?? '').length === 3 ? String(value).toUpperCase() : value, countryNames);
const geographic = keys => [country(keys[0]), keys.length > 1 ? label(keys[1], regionNames) : null, keys.length > 2 ? label(keys[2], cityNames) : null].filter(Boolean).join('・');
const channel = keys => label(keys[0], channelNames);
const source = keys => keys.map(key => label(key, {'(direct)':'直接訪問','(none)':'経路なし',organic:'自然検索',referral:'参照サイト',social:'SNS'})).join(' / ');
const landing = (path, catalog) => pageLabel(unknown(path), catalog);
const hourLabel = value => `${Number(value)}時台`;
const rows = record => Array.isArray(record?.rows) ? record.rows : [];
const days = record => record?.days ?? {};
const selected = (profile, range) => profile?.periods?.[range];
const engagement = row => row.sessions > 0 ? rate(row.engaged_sessions / row.sessions) : '—';

function coverage(record, length) {
  const value = days(record);
  const details = [
    ['比較開始前', value.excluded], ['取得行なし', value.no_rows], ['取得制限', value.limited],
    ['形式エラー', value.invalid], ['取得失敗', value.unavailable], ['記録なし', value.missing],
  ].filter(([, count]) => count > 0).map(([name, count]) => `${name}${number(count)}日`);
  return `<p class="muted visitor-coverage">実測 ${number(value.ok ?? 0)}/${number(length)}日${value.retained ? '（うち前回取得値を保持 '+number(value.retained)+'日）' : ''}${details.length ? '・' + escape(details.join('・')) : ''}</p>`;
}

function primary(record, describe) {
  const row = rows(record).find(item => item.sessions > 0);
  return row ? [describe(row.keys), row.sessions] : ['未確認', null];
}

function facts(period, catalog) {
  const ga = period?.ga ?? {};
  const timing = period?.timing ?? {};
  const [hours, count] = timing.timezone ? primary(ga.hours, keys => hourLabel(keys[0])) : ['未確認', null];
  return [
    ['訪問の多い地域', ...primary(ga.regions, geographic)],
    ['利用ブラウザ', ...primary(ga.browsers, keys => unknown(keys[0]))],
    ['流入元・経路', ...primary(ga.sources, source)],
    ['訪問開始の多い時間', hours, count, '訪問開始'],
    ['上位の入口ページ', ...primary(ga.landings, keys => landing(keys[0], catalog))],
  ];
}

export function visitorSummary(profile, catalog, { range = '7', detail = false } = {}) {
  const period = selected(profile, range);
  const heading = detail ? '集計の要点' : '訪問者の傾向（直近7日）';
  const start = period?.ga_comparison_start;
  const note = start && start > period.ga_start ? `・${escape(start)}から比較対象` : '';
  return `<section class="visitor-summary"><div class="panel-top"><div><h2>${heading}</h2><p class="muted">${period ? `GA4 ${escape(period.ga_start)}〜${escape(period.ga_end)}・地域の実測 ${number(days(period.ga.regions).ok ?? 0)}/${number(period.length)}日${note}` : '集計の初回同期を待っています。'}</p></div>${detail ? '' : '<a href="/admin/analytics/?view=audience">訪問者の詳しい情報 →</a>'}</div>
    ${period ? `<dl class="visitor-facts">${facts(period,catalog).map(([title, value, sessions, unit = 'セッション'])=>`<div><dt>${escape(title)}</dt><dd><strong>${escape(value)}</strong>${finite(sessions) ? `<small>${number(sessions)} ${escape(unit)}</small>` : ''}</dd></div>`).join('')}</dl>
    ${(days(period.ga.regions).ok ?? 0) < 7 || (period.ga.regions?.total ?? 0) < 20 ? '<p class="notice">集計を蓄積している段階です。取得済みの訪問は確認できます。施策の判断は十分な標本が揃ってから行います。</p>' : '<p class="muted">観測された上位区分です。日数・セッション数を確認し、検証する施策を選びます。</p>'}` : ''}</section>`;
}

function moreTable(columns, values, title, rowCount, options = {}) {
  const first = dataTable(columns, values.slice(0,10), {...options,caption:title,empty:'取得済みの集計行はありません。'});
  const rest = values.length > 10 ? `<details class="more"><summary>残り${number(values.length-10)}件を見る</summary>
    ${dataTable(columns,values.slice(10),{...options,caption:title+'（続き）'})}</details>` : '';
  const limit = rowCount > values.length ? `<p class="muted">上位${number(values.length)}区分を表示しています。</p>` : '';
  return first + rest + limit;
}

function referralTable(record, length, catalog) {
  const title = '直前のページと閲覧先';
  const entries = rows(record).map(({keys:[previous, path], views}) => [
    previous?.startsWith('/') ? pageLabel(previous, catalog) : label(previous, {'(不明)':'参照元不明', '(自社・ページ不明)':'自社（ページ不明）'}),
    pageLabel(path, catalog), number(views),
  ]);
  return `<div class="visitor-group"><h3>${title}</h3>
    <p class="muted">外部サイトは取得できた記事かドメインを表示します。参照元が届かない場合は「参照元不明」と表示します。</p>
    ${coverage(record, length)}
    ${record ? moreTable(['参照元','開いたページ','閲覧回数'], entries, title, record.row_count, {text:[1], stacked:true}) : '<p class="muted">この期間の参照元データはまだありません。</p>'}</div>`;
}

function gaTable(record, length, title, describe, { chart = false, column = '区分' } = {}) {
  const values = rows(record);
  return `<div class="visitor-group"><h3>${escape(title)}</h3>${coverage(record,length)}
    ${chart && values.length ? rankedBars(values.slice(0,5).map(row => ({label:describe(row.keys),value:row.sessions})), {unit:'件'}) : ''}
    ${moreTable([column,'訪問','反応のあった訪問','反応率'], values.map(row=>[describe(row.keys),number(row.sessions),number(row.engaged_sessions),engagement(row)]),title,record?.row_count ?? 0)}</div>`;
}

const environment = keys => [country(keys[0]), ...keys.slice(1).map(unknown)].join(' / ');

function qualityGroup(record, length, title, describe) {
  const flagged = Array.isArray(record?.flagged) ? record.flagged : [];
  const flaggedCount = finite(record?.flagged_count) ? record.flagged_count : flagged.length;
  const measured = (days(record).ok ?? 0) > 0;
  const result = !measured ? '<p class="notice">点検用の集計を待っています。</p>'
    : flagged.length ? dataTable(['区分','判定','兆候と根拠','訪問（全体比）','閲覧（全体比）'], flagged.map(row => [
      describe(row.keys), row.verdict, row.signs.map(sign => `${sign.label}（${sign.evidence}）`).join('、'),
      `${number(row.sessions)}（${rate(row.session_share)}）`, `${number(row.views)}（${rate(row.view_share)}）`,
    ]), {caption:title}) : '<p>兆候のある区分はありません。</p>';
  return `<div class="visitor-group"><h3>${escape(title)}</h3>${coverage(record,length)}${result}${flaggedCount > flagged.length ? `<p class="muted">兆候のある${number(flaggedCount)}区分のうち、優先度と影響の大きい${number(flagged.length)}区分を表示しています。</p>` : ''}
    ${measured ? `<p class="muted">${number(record.checked)}区分を点検。うち${number(record.insufficient)}区分は20訪問未満のため、滞在・反応率の割合では判定していません。</p>` : ''}</div>`;
}

function qualityPanel(period) {
  const quality = period.quality;
  if (!quality) return '';
  return `<section id="visitor-quality"><h2>ボット混入の点検</h2><p class="muted">GA4の自動除外をすり抜けたアクセスの兆候です。集計からは除外していません。正規の自動点検や流入元の付け忘れでも兆候は出るため、除外するかは内容を確かめて決めます。</p>
    ${qualityGroup(quality.quality_environments,period.length,'利用環境別の点検',environment)}
    ${qualityGroup(quality.quality_channels,period.length,'流入チャネル別の点検',channel)}</section>`;
}

function timingPanel(period) {
  const timing = period.timing ?? {};
  const hours = period.ga.hours;
  const hourCounts = new Map(rows(hours).map(row=>[Number(row.keys[0]), row.sessions]));
  const values = Array.from({length:24},(_,hour)=>[hour, hourCounts.get(hour) ?? 0]);
  const maximum = Math.max(1,...values.map(([,count])=>count));
  const names = ['月','火','水','木','金','土','日'];
  return `<section id="visitor-timing"><h2>訪問される時間と曜日</h2>${coverage(hours,period.length)}
    ${timing.timezone ? `<p class="muted">GA4のタイムゾーン ${escape(timing.timezone)}。取得できた日の session_start イベントを集計しています。</p>
    <figure class="visitor-hours"><figcaption>時間帯別の訪問開始</figcaption><div class="visitor-hours-scroll" tabindex="0" role="region" aria-label="時間帯別の訪問開始"><div class="visitor-hour-chart">${values.map(([hour,count])=>`<div class="visitor-hour" title="${hour}時台 ${number(count)}件"><span class="visitor-hour-count">${number(count)}</span><span class="visitor-hour-bar"><i style="height:${(count/maximum*100).toFixed(1)}%"></i></span><small>${hour}</small></div>`).join('')}</div></div><details class="more"><summary>時間ごとの数値を見る</summary>${dataTable(['時間帯','訪問開始'],values.map(([hour,count])=>[hourLabel(hour),number(count)]),{caption:'時間ごとの訪問開始数'})}</details></figure>
    <h3>曜日・時間帯別の訪問開始（実測日あたり平均）</h3><p class="muted">曜日によって観測の日数が違うため、実測日の平均で比較します。</p>
    ${dataTable(['曜日','実測日数','0〜5時','6〜11時','12〜17時','18〜23時'],(timing.weekdays ?? []).map(row=>[`${names[row.weekday]}曜`,number(row.days),...row.slots.map(count=>row.days ? number(count/row.days):'—')]),{caption:'曜日別の平均訪問開始数'})}` : '<p class="notice">時間帯の実測とタイムゾーンの確認を待っています。</p>'}</section>`;
}

function searchComparison(period) {
  const start = period.search_comparison_start;
  if (!start || start <= period.search_start) return '';
  if (start > period.search_end) {
    return `<p class="notice">この期間はすべて比較開始前です。${escape(start)}以降のデータが確定すると、検索の実測を表示できます。</p>`;
  }
  return `<p class="muted">${escape(start)}以降の検索データを実測に使用しています。</p>`;
}

function searchTable(record, length, title, describe) {
  const heading = `<h3>${escape(title)}</h3>${coverage(record,length)}`;
  if (days(record).excluded === length) return `<div class="visitor-group">${heading}</div>`;
  return `<div class="visitor-group">${heading}
    ${moreTable(['区分','検索表示','クリック','CTR'], rows(record).map(row=>[describe(row.keys),number(row.impressions),number(row.clicks),row.impressions>0?rate(row.clicks/row.impressions):'—']),title,record?.row_count ?? 0)}</div>`;
}

export function visitorDetails(profile, catalog, params = new URLSearchParams()) {
  const range = params.get('audience_range') === '28' ? '28' : '7';
  const period = selected(profile, range);
  const rangeLink = value => {
    const query = new URLSearchParams(params);
    query.set('view','audience'); query.set('audience_range',value);
    return '/admin/analytics/?' + query.toString();
  };
  const control = `<nav class="visitor-range" aria-label="訪問者属性の集計期間">${['7','28'].map(value=>`<a href="${escape(rangeLink(value))}"${range===value?' aria-current="page"':''}>直近${value}日</a>`).join('')}</nav><p class="muted">期間の切替は訪問者属性に適用します。下部のSNS・端末の集計は直近7日で、推移は個別に選択できます。</p>`;
  if (!period) return control + visitorSummary(profile,catalog,{range,detail:true});
  const ga = period.ga;
  const search = period.search;
  const count = period.length;
  const index = `<nav class="visitor-index" aria-label="訪問者属性の内訳"><strong>訪問者属性の内訳</strong><ul><li><a href="#visitor-timing">時間・曜日</a></li><li><a href="#visitor-region">地域・利用環境</a></li><li><a href="#visitor-source">参照元・入口ページ</a></li>${period.quality ? '<li><a href="#visitor-quality">ボット混入の点検</a></li>' : ''}<li><a href="#visitor-search">検索元・検索語</a></li><li><a href="#visitor-application">施策への活用</a></li></ul></nav>`;
  return control + visitorSummary(profile,catalog,{range,detail:true}) + index + timingPanel(period) +
    `<section id="visitor-region"><h2>地域と利用環境</h2><p class="muted">GA4が推定した地域と、同意済みの訪問セッションの集計です。</p>
      <div class="split">${gaTable(ga.regions,count,'都道府県・州',geographic,{chart:true})}${gaTable(ga.cities,count,'市区町村',geographic,{chart:true})}</div>
      <details class="more"><summary>国・地域別の内訳を見る</summary>${gaTable(ga.countries,count,'国・地域',geographic)}</details>
      <div class="split">${gaTable(ga.browsers,count,'ブラウザ',keys=>unknown(keys[0]))}${gaTable(ga.operating_systems,count,'OS',keys=>unknown(keys[0]))}</div></section>
    <section id="visitor-source"><h2>流入元と関心を持たれたページ</h2><p class="muted">入口ページは訪問で最初に開いたページです。</p>
      ${referralTable(ga.referrals, count, catalog)}
      <div class="split">${gaTable(ga.channels,count,'流入チャネル',channel,{chart:true})}${gaTable(ga.sources,count,'流入元・経路',source,{chart:true})}</div>
      ${gaTable(ga.landings,count,'入口ページ',keys=>landing(keys[0], catalog))}
      ${gaTable(ga.region_landings,count,'地域別の入口ページ',keys=>`${geographic(keys.slice(0,2))} / ${landing(keys[2], catalog)}`,{column:'地域 / ページ'})}
      ${gaTable(ga.source_landings,count,'流入元別の入口ページ',keys=>`${source(keys.slice(0,2))} / ${landing(keys[2], catalog)}`,{column:'流入元 / ページ'})}
      <details class="more"><summary>チャネル別の入口ページを見る</summary>${gaTable(ga.channel_landings,count,'チャネル別の入口ページ',keys=>`${channel(keys)} / ${landing(keys[1], catalog)}`)}</details>
      <p><a href="/admin/analytics/?view=traffic">ページ別の閲覧・本文への反応を見る →</a></p></section>
    ${qualityPanel(period)}
    <section id="visitor-search"><h2>Google検索で届いた地域・検索語</h2><p class="muted">Search Console・通常Web検索の確定日 ${escape(period.search_start)}〜${escape(period.search_end)}。検索元は国・端末の集計です。匿名化された検索語は含まれません。</p>
      ${searchComparison(period)}
      ${searchTable(search.country_devices,count,'検索元の国と端末',keys=>`${country(keys[0])} / ${label(keys[1],deviceNames)}`)}
      ${searchTable(search.country_device_queries,count,'国・端末別の検索語',keys=>`${country(keys[0])} / ${label(keys[1],deviceNames)} / ${keys[2]}`)}
      <p><a href="/admin/analytics/?view=search">検索語と掲載ページを見る →</a></p></section>
    <section id="visitor-application"><h2>今後の施策への活用</h2><p>日次の観測を蓄積し、直近28日で7日以上の実測と一定の訪問（20件以上）または検索表示（50回以上）を取得した項目から、入口ページ・記事内容・発信時間の検証候補を「次の施策」に表示します。</p><p><a href="/admin/analytics/?view=actions">次の施策を見る →</a></p></section>`;
}

export const visitorStyles = `
.visitor-facts{margin:12px 0;border-top:1px solid var(--border)}
.visitor-facts>div{display:grid;grid-template-columns:minmax(8em,12em) minmax(0,1fr);gap:8px 16px;align-items:baseline;padding:8px 0;border-bottom:1px solid var(--border);min-width:0}
.visitor-facts dt{font-size:.875rem;color:var(--muted);font-weight:650}
.visitor-facts dd{margin:0;display:flex;align-items:baseline;gap:4px 12px;flex-wrap:wrap;overflow-wrap:anywhere}
.visitor-facts dd strong{font-size:1rem;line-height:1.4}
.visitor-facts dd small{font-size:.8rem}
.visitor-index{background:var(--alt);border-radius:6px;padding:12px 16px;margin-bottom:20px}
.visitor-index ul{display:flex;flex-wrap:wrap;gap:4px 20px;list-style:none;padding:0;margin:4px 0 0}
.visitor-index a{display:inline-flex;align-items:center;min-height:32px;font-size:.9375rem}
@media(max-width:520px){.visitor-facts>div{grid-template-columns:minmax(0,1fr) minmax(0,1.25fr);gap:8px}.visitor-facts dd{display:grid;gap:2px}.visitor-index ul{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:2px 12px}}
.visitor-range{display:flex;gap:8px;margin-block:12px;flex-wrap:wrap}
.visitor-range a{display:block;border:1px solid var(--border);border-radius:6px;padding:10px 16px;text-decoration:none;background:var(--surface);font-weight:650}
.visitor-range a[aria-current=page]{background:var(--accent);color:var(--on-accent);border-color:var(--accent)}
.visitor-group{min-width:0;margin:16px 0 24px}
.visitor-group h3{margin-top:0!important}
.visitor-coverage{font-size:.8rem;margin:.2rem 0 .75rem}
.visitor-hours{margin:16px 0 24px}
.visitor-hours figcaption{font-weight:650;margin-bottom:8px}
.visitor-hours-scroll{overflow:auto;padding:3px;border:1px solid var(--border);border-radius:8px}
.visitor-hours-scroll:focus-visible{outline:3px solid var(--accent)}
.visitor-hour-chart{min-width:540px;display:grid;grid-template-columns:repeat(24,minmax(20px,1fr));gap:2px;padding:12px 8px 8px}
.visitor-hour{display:grid;grid-template-rows:20px 76px 18px;gap:4px;text-align:center;font-variant-numeric:tabular-nums;font-size:.7rem;min-width:0}
.visitor-hour-count{line-height:20px;font-weight:600}
.visitor-hour-bar{display:flex;align-items:flex-end;justify-content:center;background:var(--alt);border-radius:3px 3px 0 0;overflow:hidden}
.visitor-hour-bar i{display:block;background:var(--accent);width:100%;border-radius:3px 3px 0 0}
.visitor-hour small{font-size:.7rem;line-height:18px}
@media(max-width:650px){.visitor-hour-chart{min-width:0;grid-template-columns:repeat(12,minmax(0,1fr));gap:8px 3px;padding:8px 4px}.visitor-hour{grid-template-rows:20px 64px 18px;gap:2px}.visitor-hour-count{overflow-wrap:anywhere}}
`;

export function snsReaction(scope) {
  const events = scope?.current?.events ?? {};
  const prefix = ' / sns_follow_prompt_';
  const views = Object.entries(events).filter(([key])=>key.endsWith(prefix+'view'));
  const count = views.reduce((total,[,value])=>total+value,0);
  const clicks = views.reduce((total,[key])=>total+(events[key.replace(/view$/,'click')] ?? 0),0);
  if (count <= 0) return '<section><h2>SNSフォロー案内への反応</h2><p class="muted">案内の表示とSNSリンクへのクリックを計測し、集計を蓄積します。初回の表示計測を待っています。</p></section>';
  return `<section><h2>SNSフォロー案内への反応</h2><p class="muted">直近7日（${escape(scope.end)}まで）。デスクトップの案内が表示されたページで、SNSへのクリックを各ページ1回まで数えます。SNS上の登録・フォロー完了数は各サービスの実績で確認します。</p>
  ${dataTable(['案内表示','SNSリンクへのクリック','表示に対するクリック率'],[[number(count),number(clicks),rate(clicks/count)]],{caption:'SNSフォロー案内の計測'})}
  ${dataTable(['ページ','案内表示','SNSへのクリック','クリック率'],views.map(([key,value])=>{const actions=events[key.replace(/view$/,'click')]??0;return [key.split(prefix)[0],number(value),number(actions),rate(value>0?actions/value:null)];}),{caption:'ページ別のSNS案内への反応'})}</section>`;
}
