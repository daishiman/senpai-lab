// 公式の実績から選んだ改善の候補と、止める前の自動検索の最後の結果。どの画面も同じ部品で示す。
import { badge, dataTable, escape, finite, meter, number } from './charts.mjs';
import { fold, providerName } from './discovery-summary.mjs';

const list = value => Array.isArray(value) ? value : [];
const SEARCHES = ['google', 'google-local', 'bing'];
export const unit = group => SEARCHES.includes(group) ? '語' : '問';
export const reviewTime = (hour, minute = 0) => `${number(hour)}:${String(Number(minute)).padStart(2, '0')}`;
const at = row => `${Number(row.date.slice(5, 7))}月${Number(row.date.slice(8, 10))}日 ${reviewTime(row.slot, row.minute)}の回`;

const DECISIONS = { pending: ['warning', '比較・利用条件待ち'], skipped: ['neutral', '変更見送り'], rejected: ['neutral', '評価不合格'], failed: ['critical', '実行失敗'], running: ['neutral', '実行中'] };
const PUBLICATION = { verified: 'good', withdrawn: 'neutral' };

// 公開の進み具合は集計側の判定（publication）をそのまま使う。本番で確かめた記録が届いていなければ、公開待ちとする。
export function publication(row) {
  if (row?.status !== 'updated') return null;
  return row.publication ?? (row.publication_verified_at ? { state: 'verified', label: '本番確認済み', verified_at: row.publication_verified_at } : { state: 'waiting', label: '公開待ち' });
}

// 判断の結果の色と表示名。変更した場合は、公開の進み具合を結果とする。どの画面もこの関数を使う。
export function decision(row) {
  const published = publication(row);
  if (!published && row?.status === 'pending' && row.owner_wait === true) return ['warning','本人確認待ち'];
  return published ? [PUBLICATION[published.state] ?? 'warning', published.label] : Object.hasOwn(DECISIONS, row?.status ?? '') ? DECISIONS[row.status] : null;
}

const pick = (cycle, groups) => groups.map(group => list(cycle?.current_results).find(row => row.group === group)).filter(Boolean);

function headline(rows) {
  const taken = rows.filter(row => row.observed > 0), waiting = rows.filter(row => !(row.observed > 0));
  const parts = taken.map(row => `${providerName(row.group)}で${number(row.observed)}${unit(row.group)}中${number(row.hits)}${unit(row.group)}`);
  return `${parts.length ? `公式サイトが出たのは、${parts.join('、')}。` : ''}${waiting.length ? `${waiting.map(row => providerName(row.group)).join('・')}は、取れた記録がありません。` : ''}`;
}

function change(row) {
  if (!row.compared) return '前回と比べられる記録はまだありません';
  const parts = [['▲', '新しく出た', row.gained], ['▼', '出なくなった', row.lost], ['▲', '順位が上がった', row.up], ['▼', '順位が下がった', row.down]]
    .filter(([, , count]) => count > 0).map(([mark, label, count]) => `${mark}${label} ${number(count)}`);
  return `前回も調べた${number(row.compared)}${unit(row.group)}：${parts.join('・') || '変化なし'}`;
}

function card(row) {
  const label = providerName(row.group), size = unit(row.group);
  if (!(row.observed > 0)) return `<li class="result-card"><h3>${escape(label)}</h3><p class="result-value">—<small>記録なし</small></p><p class="muted">確認できた回がありません。出なかったという意味ではありません。</p></li>`;
  const facts = [
    row.first ? `1位 ${number(row.first)}${size}` : '',
    row.unclear > 0 ? `参照先のURLが分からず判定できない ${number(row.unclear)}${size}（掲載なしには数えません）` : '',
    change(row),
    `${at(row)}${row.observed < row.planned ? `・予定${number(row.planned)}${size}のうち${number(row.observed)}${size}まで確認` : ''}`,
    row.missed_since ? 'この後の回は取得できていません' : '',
  ].filter(Boolean);
  return `<li class="result-card"><h3>${escape(label)}</h3><p class="result-value">${number(row.hits)}<small>/ ${number(row.observed)}${size}で掲載</small></p>${meter(row.hits, row.observed, `${label} ${row.observed}${size}中${row.hits}${size}`)}<ul class="result-facts">${facts.map(text => `<li>${escape(text)}</li>`).join('')}</ul></li>`;
}

// 画面での自動検索を止めた日。
export const STOPPED = '12月26日';

const day = value => `${Number(value.slice(5, 7))}月${Number(value.slice(8, 10))}日`;

const KINDS = { query: '検索語', page: 'クリックなし', ai: 'AI検索に表示', rotation: '読み直しの順番' };

// 公式の実績から選んだ改善の候補。実績のある候補と、順番の読み直しを分けて数える。
export function officialBoard(cycle) {
  const official = cycle?.official ?? {}, signals = list(official.signals), measured = signals.filter(row => row.kind !== 'rotation');
  const stopped = `<p class="muted">${STOPPED}に、画面での自動検索（Google・Bing・各AI）をすべて止めました。いまはSearch ConsoleとGA4の実績だけで候補を選びます。止める前の結果は、過去の記録として残しています。</p>`;
  if (!official.date) return `<p class="notice">実績から選んだ改善の候補は、次の確認が終わると表示します。</p>${stopped}`;
  const usable = finite(official.days) && official.days > 0
    ? `自分の自動検索が混ざっていない${number(official.days)}日分（${day(official.from)}〜${day(official.end)}）の実績を使いました。`
    : '自分の自動検索が混ざっていない日の集計は、まだ届いていません。届くまでは、答える検索意図が多く、確認した日が古いページから順番に読み直します。';
  return `<p class="conclusion">${escape(measured.length ? `実績に根拠がある改善の候補は${number(measured.length)}件です。` : '実績に根拠がある改善の候補は、まだありません。')}</p>
    ${dataTable(['ページ', '種類', '選んだ理由', '根拠'], signals.map(row => [row.path, KINDS[row.kind] ?? row.kind, row.reason, list(row.evidence).join('／')]), { caption: '改善の候補', text: [1, 2, 3], stacked: true, empty: '候補はありません。' })}
    <p class="muted">${escape(usable)}（${escape(day(official.date))}に確認）</p>${stopped}`;
}

// 日本時間で次に確認する時刻。確認中の回があれば、その回を示す。
export function nextReview(cycle, now = Date.now()) {
  const running = list(cycle.runs).find(row => row.date === cycle.date && row.status === 'running');
  const time = hour => reviewTime(hour, cycle.review_minute);
  if (running) return `${time(running.slot)}の回を確認中`;
  const hours = list(cycle.review_hours);
  if (!hours.length) return '';
  const jst = new Date(now + 9 * 3600000);
  const minutes = jst.getUTCHours() * 60 + jst.getUTCMinutes();
  const next = hours.find(hour => hour * 60 + (cycle.review_minute ?? 0) > minutes);
  return next === undefined ? `明日 ${time(hours[0])}` : `今日 ${time(next)}`;
}

export function resultFacts(cycle, owner = null, now = Date.now()) {
  const row = (label, html) => html ? `<div><dt>${label}</dt><dd>${html}</dd></div>` : '';
  const decided = list(cycle?.round_evaluations).filter(decision)
    .sort((a, b) => `${b.date ?? ''}`.localeCompare(`${a.date ?? ''}`) || (b.slot ?? 0) - (a.slot ?? 0))[0];
  const changed = decided ? `${badge(...decision(decided))} ${decided.date && finite(decided.slot) ? `${escape(at(decided))} ` : ''}<a href="/admin/analytics/?view=search#improvement-cycle">理由と方針を見る →</a>` : '';
  const html = row('サイトの変更', changed) + row('次にすること', decided && list(decided.policy).length ? escape(decided.policy[0]) : '') + row('次の確認', cycle?.date ? escape(nextReview(cycle, now)) : '') + row('本人の操作', owner);
  return html ? `<dl class="result-next">${html}</dl>` : '';
}

export function resultBoard(cycle, groups) {
  const rows = pick(cycle, groups);
  if (!rows.some(row => row.observed > 0)) return '';
  const places = rows.some(row => row.group.startsWith('google') && row.group !== 'google-ai-mode');
  return `<p class="conclusion">${escape(headline(rows))}</p><ul class="result-cards">${rows.map(card).join('')}</ul>
    <p class="muted">${places ? '東京は端末の位置を東京に指定した検索、明石は場所を指定しない検索です。' : ''}${cycle.signed_out_since ? `${Number(cycle.signed_out_since.slice(5, 7))}月${Number(cycle.signed_out_since.slice(8, 10))}日からは、Google検索・Google AIモード・Bingはログインしていない状態、ChatGPT・Gemini・Claude・Grokは仕事用アカウントの新しい会話で行いました。` : ''}1回の結果は揺れるため、1回の増減だけで良し悪しを決めません。</p>`;
}

// 検索した場所ではなく語句の先頭で分類。市・県の表記だけをまとめ、原文はそのまま残す。
const REGIONS = ['明石', '兵庫', '神戸', '姫路', '加古川', '播磨', '西宮', '尼崎', '伊丹', '大阪', '京都', '東京', '関西', '全国'];
export function regionalGroups(rows, textOf) {
  const grouped = new Map();
  for (const row of rows) {
    const text = textOf(row).normalize('NFKC').trim();
    const region = REGIONS.find(place => text.startsWith(place)) ?? 'その他の検索語';
    if (!grouped.has(region)) grouped.set(region, []);
    grouped.get(region).push(row);
  }
  return [...REGIONS, 'その他の検索語'].filter(name => grouped.has(name)).map(name => [name, grouped.get(name)]);
}

function regionalRanks(entries, sources, columns, title) {
  const regions = regionalGroups(entries, ([term]) => term);
  const totals = regions.map(([region, terms]) => [region, ...sources.map((_, index) => {
    const checked = terms.filter(([, results]) => results[index] !== undefined);
    if (!checked.length) return '未確認';
    const shown = checked.filter(([, results]) => results[index] !== false).length;
    return `${shown}/${checked.length}語（${Math.round(shown / checked.length * 100)}%）`;
  })]);
  const comparison = dataTable(['検索語の地域', ...columns], totals, { caption: '地域別に公式サイトが表示された検索語の割合', text: [1, 2, 3] });
  const links = regions.map(([region], index) => `<a href="#search-region-${index}">${escape(region)}</a>`).join('　');
  const groups = regions.map(([region, terms], index) => {
    const best = entry => Math.min(...Object.values(entry).filter(finite), Object.values(entry).includes(true) ? 999 : 1000);
    const ordered = terms.sort(([, a], [, b]) => best(a) - best(b));
    const status = value => value === undefined ? '未確認' : value === false ? '表示なし' : value === true ? '表示あり（順位不明）' : `${value}位`;
    const rows = ordered.map(([term, results]) => [term, ...sources.map((_, index) => status(results[index]))]);
    const hits = terms.filter(([, values]) => Object.values(values).some(value => value !== false)).length;
    const unknown = terms.filter(([, values]) => !Object.keys(values).length).length;
    return `<section class="region-terms" id="search-region-${index}"><h4>${escape(region)}（${number(terms.length)}語）</h4>
      <p>いずれかで表示あり ${number(hits)}語・確認した範囲で表示なし ${number(terms.length - hits - unknown)}語${unknown ? '・未確認 ' + number(unknown) + '語' : ''}</p>
      ${dataTable(['検索語', ...columns], rows, { caption: region + 'の検索語と掲載順位', text: [1, 2, 3], stacked: true })}</section>`;
  });
  return `<h3>${escape(title)}</h3>
    <p class="muted">地域は検索語の先頭から判定します。「兵庫県」は「兵庫」に含めます。列の地名は検索した場所です。</p>
    <p>表示された語数 ÷ 確認できた語数。確認できなかった語を分母から外しています。実際に自社が表示された回数はSearch Consoleで確認できます。</p>
    ${comparison}<p class="muted">「表示なし」はその時の調査範囲で公式サイトが出なかった場合、「未確認」はその語の調査記録を取得できなかった場合です。</p>
    ${regions.length > 1 ? `<nav aria-label="地域別の順位表">${links}</nav>` : ''}${groups.join('')}`;
}

// 画面検索を止めた時点の順位と、AIへの質問の結果。
export function resultTable(cycle, groups, { title, item, labels = {}, regional = false, watch = [] }) {
  const rows = pick(cycle, groups).filter(row => row.observed > 0);
  if (!rows.length) return '';
  const texts = new Map();
  rows.forEach((row, index) => {
    for (const found of list(row.found)) texts.set(found.text, { ...texts.get(found.text), [index]: found.rank ?? true });
    for (const text of list(row.absent)) texts.set(text, { ...texts.get(text), [index]: false });
  });
  const columns = rows.map(row => labels[row.group] ?? providerName(row.group));
  if (regional) {
    // 旧集計には重点語一覧がない。過去の順位は、地域名と空白を含めて同じ語だけに対応させる。
    const key = term => term.normalize('NFKC').toLowerCase().trim().replace(/\s+/g, ' ');
    const current = new Map(list(watch).map(({ term }) => [key(term), term]));
    if (!current.size) return regionalRanks([...texts], rows, columns, title);
    const history = new Map([...texts].map(([text, results]) => [key(text), results]));
    const entries = [...current].map(([id, term]) => [term, history.get(id) ?? {}]);
    return '<p class="muted">上の集計は当時の全検索語が対象です。以下は現在の重点語に対応する当時の記録です。</p>' +
      regionalRanks(entries, rows, columns, title);
  }
  const cell = value => value === undefined ? '未確認' : value === false ? 'なし' : value === true ? 'あり' : `${value}位`;
  const hits = entry => Object.values(entry).filter(value => value !== false);
  const best = entry => Math.min(...hits(entry).map(value => finite(value) ? value : 999));
  const shown = [...texts].filter(([, entry]) => hits(entry).length).sort(([, a], [, b]) => best(a) - best(b) || hits(b).length - hits(a).length);
  const none = [...texts].filter(([, entry]) => !hits(entry).length).map(([text]) => text);
  const table = dataTable([item, ...columns], shown.map(([text, entry]) => [text, ...rows.map((_, index) => cell(entry[index]))]), { caption: title, empty: `公式サイトが出た${item}はありません。` });
  return `<h3>${escape(title)}</h3>${table}${none.length ? fold(`確認した範囲で公式サイトが出なかった${item}（${number(none.length)}件）`, `<ul class="fact-points">${none.map(text => `<li>${escape(text)}</li>`).join('')}</ul>`) : ''}`;
}

export const resultStyles = `
.region-terms{border-top:1px solid var(--border);padding-top:.75rem;margin-top:1.5rem}
.region-terms h4{font-size:1.1rem;margin:0}
.region-terms p{margin:.45rem 0 .8rem;color:var(--muted)}
.result-cards{list-style:none;margin:14px 0 10px;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(220px,100%),1fr));gap:12px}
.result-card{min-width:0;padding:14px 16px;border:1px solid var(--border);border-radius:10px;background:var(--surface);display:grid;gap:6px;align-content:start}
.admin-workspace .result-card h3{margin:0;font-size:1rem}.result-card p{margin:0}
.result-value{font-size:2.25rem;font-weight:750;line-height:1.15;font-variant-numeric:tabular-nums}.result-value small{margin-left:6px;font-size:.875rem;font-weight:500}
.result-facts{list-style:none;margin:2px 0 0;padding:0;font-size:.875rem;line-height:1.55;color:var(--muted)}.result-card>.muted{font-size:.875rem}
.result-next{margin:14px 0 0;border-top:1px solid var(--border)}.result-next>div{display:grid;grid-template-columns:7.5em minmax(0,1fr);gap:4px 12px;padding:9px 0;border-bottom:1px solid var(--border)}
.result-next dt{font-weight:700}.result-next dd{margin:0;overflow-wrap:anywhere}
.page-summary>h3{margin:22px 0 8px}
@media(min-width:651px){.admin-workspace .page-summary .stacked-table thead .num{white-space:nowrap}.page-summary .stacked-table .num .table-sort-button{white-space:nowrap}}
@media(max-width:520px){.result-next>div{grid-template-columns:1fr}}`;
