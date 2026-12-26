// 検索とAIの最新の結果。どの画面でも同じ数字を先頭に出し、細かい記録へは後からたどる。
import { badge, dataTable, escape, finite, meter, number } from './charts.mjs';
import { fold, providerName } from './discovery-summary.mjs';

const list = value => Array.isArray(value) ? value : [];
const NAMES = { google: 'Google検索（東京）', 'google-local': 'Google検索（明石）', bing: 'Bing検索', ai: 'AIの回答' };
const SEARCHES = ['google', 'google-local', 'bing'];
const name = group => NAMES[group] ?? providerName(group);
const unit = group => SEARCHES.includes(group) ? '語' : group === 'ai' ? '件' : '問';
const at = row => `${Number(row.date.slice(5, 7))}月${Number(row.date.slice(8, 10))}日 ${row.slot}:00の回`;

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
  return published ? [PUBLICATION[published.state] ?? 'warning', published.label] : Object.hasOwn(DECISIONS, row?.status ?? '') ? DECISIONS[row.status] : null;
}

const pick = (cycle, groups) => groups.map(group => list(cycle?.current_results).find(row => row.group === group)).filter(Boolean);

function headline(rows) {
  const taken = rows.filter(row => row.observed > 0), waiting = rows.filter(row => !(row.observed > 0));
  const parts = taken.map(row => `${name(row.group)}で${number(row.observed)}${unit(row.group)}中${number(row.hits)}${unit(row.group)}`);
  return `${parts.length ? `公式サイトが出たのは、${parts.join('、')}。` : ''}${waiting.length ? `${waiting.map(row => name(row.group)).join('・')}は、直近7日でまだ取れていません。` : ''}`;
}

function change(row) {
  if (!row.compared) return '前回と比べられる記録はまだありません';
  const parts = [['▲', '新しく出た', row.gained], ['▼', '出なくなった', row.lost], ['▲', '順位が上がった', row.up], ['▼', '順位が下がった', row.down]]
    .filter(([, , count]) => count > 0).map(([mark, label, count]) => `${mark}${label} ${number(count)}`);
  return `前回も調べた${number(row.compared)}${unit(row.group)}：${parts.join('・') || '変化なし'}`;
}

function card(cycle, row) {
  const label = name(row.group), size = unit(row.group), hours = list(cycle.google_hours?.[row.group]);
  const schedule = hours.length ? `毎日 ${hours.map(hour => `${hour}:00`).join('・')}に検索` : '';
  if (!(row.observed > 0)) return `<li class="result-card"><h3>${escape(label)}</h3><p class="result-value">—<small>まだ取れていません</small></p><p class="muted">直近7日で確認できた回がありません。出なかったという意味ではありません。${schedule ? `<br>${escape(schedule)}` : ''}</p></li>`;
  const facts = [
    row.first ? `1位 ${number(row.first)}${size}` : '',
    row.unclear > 0 ? `参照先のURLが分からず判定できない ${number(row.unclear)}${size}（掲載なしには数えません）` : '',
    change(row),
    `${at(row)}${row.observed < row.planned ? `・予定${number(row.planned)}${size}のうち${number(row.observed)}${size}まで確認` : ''}`,
    row.missed_since ? 'この後の回は取得できていません' : '',
    schedule,
  ].filter(Boolean);
  return `<li class="result-card"><h3>${escape(label)}</h3><p class="result-value">${number(row.hits)}<small>/ ${number(row.observed)}${size}で掲載</small></p>${meter(row.hits, row.observed, `${label} ${row.observed}${size}中${row.hits}${size}`)}<ul class="result-facts">${facts.map(text => `<li>${escape(text)}</li>`).join('')}</ul></li>`;
}

// 画面の自動検索を止めた日。記録側が止めた日を渡したときだけ、公式の実績を先頭に出す画面へ切り替える。
export const searchStopped = cycle => typeof cycle?.search_stopped_on === 'string' ? cycle.search_stopped_on : '';
const day = value => `${Number(value.slice(5, 7))}月${Number(value.slice(8, 10))}日`;

const KINDS = { query: '検索語', page: 'クリックなし', ai: 'AI検索に表示', rotation: '読み直しの順番' };

// 公式の実績から選んだ改善の候補。実績のある候補と、順番の読み直しを分けて数える。
export function officialBoard(cycle) {
  const official = cycle?.official ?? {}, signals = list(official.signals), measured = signals.filter(row => row.kind !== 'rotation');
  const stopped = `<p class="muted">${escape(day(searchStopped(cycle)))}に、画面での自動検索（Google・Bing・各AI）をすべて止めました。いまはSearch ConsoleとGA4の実績だけで候補を選びます。止める前の結果は、過去の記録として残しています。</p>`;
  if (!official.date) return `<p class="notice">実績から選んだ改善の候補は、次の確認が終わると表示します。</p>${stopped}`;
  const usable = finite(official.days) && official.days > 0
    ? `自分の自動検索が混ざっていない${number(official.days)}日分（${day(official.from)}〜${day(official.end)}）の実績を使いました。`
    : '自分の自動検索が混ざっていない日の集計は、まだ届いていません。届くまでは、答える検索意図が多く、確認した日が古いページから順番に読み直します。';
  return `<p class="conclusion">${escape(measured.length ? `実績に根拠がある改善の候補は${number(measured.length)}件です。` : '実績に根拠がある改善の候補は、まだありません。')}</p>
    ${dataTable(['ページ', '種類', '選んだ理由', '根拠'], signals.map(row => [row.path, KINDS[row.kind] ?? row.kind, row.reason, list(row.evidence).join('／')]), { caption: '改善の候補', text: [1, 2, 3], stacked: true, empty: '候補はありません。' })}
    <p class="muted">${escape(usable)}（${escape(day(official.date))}に確認）</p>${stopped}`;
}

// 日本時間の次の定点。検索中の回があれば、その回を示す。
export function nextSearch(cycle, now = Date.now()) {
  const running = list(cycle.runs).find(row => row.date === cycle.date && row.status === 'running');
  if (running) return `${running.slot}:00の回を検索中`;
  const hours = list(searchStopped(cycle) ? cycle.review_hours : cycle.scheduled_hours);
  if (!hours.length) return '';
  const hour = new Date(now + 9 * 3600000).getUTCHours();
  const next = hours.find(value => value > hour);
  return next === undefined ? `明日 ${hours[0]}:00` : `今日 ${next}:00`;
}

export function resultFacts(cycle, owner = null, now = Date.now()) {
  const row = (label, html) => html ? `<div><dt>${label}</dt><dd>${html}</dd></div>` : '';
  const decided = list(cycle?.round_evaluations).filter(decision)
    .sort((a, b) => `${b.date ?? ''}`.localeCompare(`${a.date ?? ''}`) || (b.slot ?? 0) - (a.slot ?? 0))[0];
  const changed = decided ? `${badge(...decision(decided))} ${decided.date && finite(decided.slot) ? `${escape(at(decided))} ` : ''}<a href="/admin/analytics/?view=search#improvement-cycle">理由と方針を見る →</a>` : '';
  const html = row('サイトの変更', changed) + row('次にすること', decided && list(decided.policy).length ? escape(decided.policy[0]) : '') + row(searchStopped(cycle) ? '次の確認' : '次の検索', cycle?.date ? escape(nextSearch(cycle, now)) : '') + row('本人の操作', owner);
  return html ? `<dl class="result-next">${html}</dl>` : '';
}

export function resultBoard(cycle, groups) {
  const rows = pick(cycle, groups);
  if (!rows.length) return '<p class="notice">検索とAIの最新の結果は、次の集計が終わると表示します。</p>';
  const places = rows.some(row => row.group.startsWith('google') && row.group !== 'google-ai-mode');
  return `<p class="conclusion">${escape(headline(rows))}</p><ul class="result-cards">${rows.map(row => card(cycle, row)).join('')}</ul>
    <p class="muted">${places ? '東京は端末の位置を東京に指定した検索、明石は場所を指定しない検索です。' : ''}${cycle.signed_out_since ? `${Number(cycle.signed_out_since.slice(5, 7))}月${Number(cycle.signed_out_since.slice(8, 10))}日からは、Google検索・Google AIモード・Bingはログインしていない状態、ChatGPT・Gemini・Claude・Grokは仕事用アカウントの新しい会話で行います。` : ''}1回の結果は揺れるため、1回の増減だけで良し悪しを決めません。</p>`;
}

// 検索語（質問）ごとの結果。どれか1つでも出たものを先に見せ、どこにも出なかったものは畳む。
export function resultTable(cycle, groups, { title, item, labels = {} }) {
  const rows = pick(cycle, groups).filter(row => row.observed > 0);
  if (!rows.length) return '';
  const texts = new Map();
  rows.forEach((row, index) => {
    for (const found of list(row.found)) texts.set(found.text, { ...texts.get(found.text), [index]: found.rank ?? true });
    for (const text of list(row.absent)) texts.set(text, { ...texts.get(text), [index]: false });
  });
  const cell = value => value === undefined ? '未確認' : value === false ? 'なし' : value === true ? 'あり' : `${value}位`;
  const hits = entry => Object.values(entry).filter(value => value !== false);
  const best = entry => Math.min(...hits(entry).map(value => finite(value) ? value : 999));
  const shown = [...texts].filter(([, entry]) => hits(entry).length).sort(([, a], [, b]) => best(a) - best(b) || hits(b).length - hits(a).length);
  const none = [...texts].filter(([, entry]) => !hits(entry).length).map(([text]) => text);
  const table = dataTable([item, ...rows.map(row => labels[row.group] ?? name(row.group))], shown.map(([text, entry]) => [text, ...rows.map((_, index) => cell(entry[index]))]), { caption: title, empty: `公式サイトが出た${item}はありません。` });
  return `<h3>${escape(title)}</h3>${table}${none.length ? fold(`確認した範囲で公式サイトが出なかった${item}（${number(none.length)}件）`, `<ul class="fact-points">${none.map(text => `<li>${escape(text)}</li>`).join('')}</ul>`) : ''}`;
}

export const resultStyles = `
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
