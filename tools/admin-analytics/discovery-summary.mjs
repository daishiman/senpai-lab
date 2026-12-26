// 「検索」「AI引用」画面の骨組みと要点。結論を先頭に置き、根拠は目次から区画ごとに確かめる。
import site from '../../site/src/data/site.json' with { type: 'json' };
import { escape, finite, number, statTile } from './charts.mjs';
import { searchMetrics } from './analytics-pages.mjs';

const object = value => value && typeof value === 'object' && !Array.isArray(value);
const list = value => Array.isArray(value) ? value : [];
const sum = values => values.reduce((total, value) => total + (finite(value) ? value : 0), 0);

const PROVIDERS = {
  claude: 'Claude Code', codex: 'Codex', grok: 'Grok CLI', gemini: 'Gemini CLI', 'claude-web': 'Claude', 'gemini-web': 'Gemini',
  'chatgpt-web': 'ChatGPT', 'grok-web': 'Grok', 'google-ai-mode': 'Google AIモード', 'copilot-web': 'Microsoft Copilot',
  web: 'Web検索（検索ツール）', google: 'Google通常検索', 'google-local': 'Google通常検索（位置指定なし）', 'google-signed-in': 'Google通常検索（ログインあり・終了）', bing: 'Bing通常検索',
};
const LONGEST_FIRST = Object.keys(PROVIDERS).sort((a, b) => b.length - a.length);

export const providerName = value => PROVIDERS[value] ?? String(value ?? '');
// 観測をやめた媒体。過去の記録の表示名だけ残し、現在の不足には数えない。
const RETIRED = new Set(['google-signed-in', 'copilot-web', 'claude', 'codex', 'grok', 'gemini', 'web']);
export const isWebSearch = value => ['web', 'google', 'google-local', 'google-signed-in', 'bing'].includes(value);

// 取得失敗のキーは「媒体」または「媒体-質問ID」。gemini-web と gemini を取り違えないよう、長い媒体名から照合する。
export function failureKey(key) {
  const provider = LONGEST_FIRST.find(name => key === name || key.startsWith(`${name}-`));
  return provider ? { provider, question: key.slice(provider.length + 1) } : { provider: key, question: '' };
}

// 当日の取得失敗。後の時刻に取得できた媒体は、現在の不足として扱わない。
export function currentFailures(cycle) {
  const found = new Map();
  for (const run of list(cycle?.runs).filter(row => row.date === cycle.date).sort((a, b) => a.slot - b.slot)) {
    for (const row of list(run.providers)) if (row.observed > 0 && row.observed >= row.planned) found.delete(row.provider);
    for (const [key, reason] of Object.entries(object(run.failures) ? run.failures : {})) {
      const { provider } = failureKey(key);
      if (!RETIRED.has(provider)) found.set(provider, String(reason));
    }
  }
  return found;
}

function failureText(cycle, providers) {
  const failures = currentFailures(cycle);
  const byReason = new Map();
  for (const provider of providers) {
    const reason = failures.get(provider)?.replace(/（段階別確認[\s\S]*$/, '');
    // 段階ごとの長い記録は「観測の状況と条件」に残し、要点では理由だけを示す。
    if (reason) byReason.set(reason, [...(byReason.get(reason) ?? []), providerName(provider)]);
  }
  return [...byReason].map(([reason, names]) => `${names.join('・')}は${reason.replace(/。$/, '')}`).join('、');
}

// 観測日時は日本時間の分まで示す。日付だけの値と日時でない記録は、原文のまま残す。
export function observedAt(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}.*(?:Z|[+-]\d{2}:\d{2})$/.test(value) || Number.isNaN(Date.parse(value))) return value;
  return new Date(value).toLocaleString('sv-SE', { timeZone: 'Asia/Tokyo' }).slice(0, 16);
}

export const conclusion = text => `<p class="conclusion">${escape(text)}</p>`;
export const fold = (summary, html, open = false) => `<details class="more"${open ? ' open' : ''}><summary>${escape(summary)}</summary>${html}</details>`;

// 観測0件の行は、同じ列のまま件数と理由を添えて分ける。
export function splitObserved(rows, render, cycle) {
  const observed = rows.filter(row => row.observed > 0);
  const missing = rows.filter(row => !(row.observed > 0));
  if (!missing.length) return render(observed);
  const providers = [...new Set(missing.map(row => row.provider))];
  const reason = failureText(cycle, providers);
  return `${observed.length ? render(observed) : '<p class="notice">観測できた行はまだありません。</p>'}${
    fold(`未観測の媒体・質問 ${missing.length}件（${providers.map(providerName).join('・')}）`, `<p class="muted">${escape(reason ? `今日の取得失敗の理由：${reason}。` : '取得失敗の理由は記録されていません。')}</p>${render(missing)}`)}`;
}

export function block(id, title, body) {
  return { id, title, body };
}

export function discoveryPage({ id, summary, groups, related }) {
  const shown = groups.map(group => ({ ...group, blocks: group.blocks.filter(Boolean) })).filter(group => group.blocks.length);
  return `<section id="${id}-summary" class="page-summary"><h2>最新の結果</h2>${summary}</section>
    <p class="page-details-lead"><strong>くわしく見る</strong>　見出しを押すと、記録と根拠が開きます。</p>
    ${shown.map(group => `<details id="${group.id}" class="page-group"><summary><h2>${escape(group.title)}</h2><span>${escape(group.lead)}</span></summary>${group.blocks.map(item => `<section id="${item.id}" class="page-block"><h3>${escape(item.title)}</h3>${item.body}</section>`).join('')}</details>`).join('')}
    <section id="related"><h2>関連する画面</h2><ul class="fact-points">${related.map(([text, href, label]) => `<li>${escape(text)} <a href="/admin/analytics/?view=${href}">${escape(label)} →</a></li>`).join('')}</ul></section>`;
}

function summaryBody(title, tiles, todo, unknown, metricNote = '') {
  const known = tiles.filter(row => finite(row.value)), missing = tiles.filter(row => !finite(row.value));
  const items = (rows, empty) => rows.length ? `<ul class="fact-points">${rows.map(([text, href, label]) => `<li>${escape(text)} <a href="${escape(href)}">${escape(label)}</a></li>`).join('')}</ul>` : `<p>${empty}</p>`;
  return `<h3>${escape(title)}</h3>${known.length ? `<div class="tiles">${known.map(statTile).join('')}</div>` : ''}${missing.length ? `<p class="muted">まだ数字がないもの：${missing.map(row => `${escape(row.label)}（${escape(row.note)}）`).join('、')}</p>` : ''}${metricNote ? `<p class="muted">${escape(metricNote)}</p>` : ''}
    <h3>いま対応すること</h3>${items(todo, '現在のデータから、この画面で対応が必要と判断できる項目はありません。')}
    ${fold(`まだ分からないこと（${number(unknown.length)}件）`, items(unknown, '未取得として記録された項目はありません。'))}`;
}

const received = scope => object(scope) && Array.isArray(scope.missing) && scope.missing.length < 7;
const scopeTotal = (scope, index) => received(scope) ? sum(Object.values(scope.current ?? {}).map(row => row[index])) : null;
const scopeNote = (scope, connected) => received(scope) ? `Search Console・${scope.end}までの7日（${7 - scope.missing.length}/7日取得）` : connected ? 'Search Consoleの確定データ待ち' : 'Search Consoleが未接続';

// ログインや承認など、本人の操作で再開する作業。台帳の記録だけを数える。
function ownerTasks(cycle) {
  const count = list(cycle.open_items?.open).filter(row => row.owner === 'owner').length;
  return count ? [[`検索・改善を進めるために本人の操作が必要な作業 ${count}件`, '/admin/analytics/?view=search#open-items', '操作を見る']] : [];
}

// 施策は順位どおりの先頭を示す。効果測定待ちは、いま行動する対象に含めない。
function firstAction(recs, area) {
  const rec = recs.find(row => row.area === area && !row.waiting && /^[a-z0-9-]+$/i.test(row.id));
  return rec ? [[`優先順${recs.indexOf(rec) + 1}の施策「${rec.title}」`, `/admin/analytics/?view=actions#action-${rec.id}`, '進め方を見る']] : [];
}

// 評価時の料金・契約条件が現在の公開内容と違う判定は、結果として表示しない。
const canonical = value => JSON.stringify(value, (_, item) => object(item) ? Object.fromEntries(Object.keys(item).sort().map(key => [key, item[key]])) : item);
const currentPricing = canonical(site.services.map(service => ({ slug: service.slug, prices: service.prices ?? [], agreement: service.agreement ?? {} })));

export function brandReview(review) {
  if (review?.status === 'reviewed' && canonical(review.pricing_facts) !== currentPricing) return { kind: 'stale', rows: [] };
  if (list(review?.rows).length) return { kind: 'current', rows: review.rows, label: `${review.date ?? '日付未記録'}の判定` };
  const previous = review?.previous_review;
  if (list(previous?.rows).length && (!review.pricing_facts || canonical(review.pricing_facts) === currentPricing)) {
    const at = new Date(previous.reviewed_at);
    return { kind: 'previous', rows: previous.rows, label: `前回合格した判定（${Number.isNaN(at.valueOf()) ? previous.date ?? '日時未記録' : at.toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' })}）` };
  }
  return { kind: 'none', rows: [] };
}

// 過ぎた日の回答を後から評価した結果。今日の判定の件数には混ぜない。
export const lateBrandReviews = review => list(review?.late_reviews).filter(row => list(row.rows).length && canonical(row.pricing_facts) === currentPricing);

export function aioSummary({ scope, connected, aio, recs }) {
  const cycle = aio.cycle ?? {}, visibility = aio.visibility ?? {};
  const groups = list(cycle.aio_quality?.groups);
  const cited = groups.map(row => row.metrics?.citation).filter(object);
  const positive = sum(cited.map(row => row.positive)), judged = positive + sum(cited.map(row => row.negative));
  const codexQuestions = list(aio.questions);
  const codexJudged = codexQuestions.filter(row => typeof row.cited === 'boolean');
  const review = brandReview(cycle.brand_service_review);
  const correct = review.rows.filter(row => row.status === 'correct').length;
  const bing = aio.bing_webmaster?.ai_performance ?? {};
  // 画面の自動検索を止めた後は、もう増えない観測を「いまの数字」「まだ分からないこと」に並べない。
  const stopped = Boolean(cycle.search_stopped_on);
  const tiles = [
    ...(stopped ? [] : [
    { label: 'Codexの定点質問で引用あり', value: codexJudged.length ? codexJudged.filter(row => row.cited).length : null, note: codexJudged.length ? `判定${number(codexJudged.length)}問中・${aio.end ?? '日付未記録'}の1回の観測（判定不可${number(codexQuestions.length - codexJudged.length)}問）` : '定点質問の判定待ち' },
    { label: 'AI回答で公式サイトが引用された数（複数媒体）', value: judged ? positive : null, note: judged ? `判定できた${number(judged)}回答中・直近7日の定点質問` : '定点質問の判定待ち' },
    { label: '自社サービスの説明が適切だったAI', value: review.rows.length ? correct : null, note: review.rows.length ? `確認した${review.rows.length}媒体中・${review.label}` : '評価待ち' },
    ]),
    { label: 'Googleの生成AI面での表示', value: scopeTotal(scope, 0), note: scopeNote(scope, connected) },
    { label: 'BingなどのAI回答での引用', value: bing.status === 'observed' ? bing.citations : null, note: bing.status === 'observed' ? `Bing公式集計・${bing.start ?? '開始日不明'}〜${bing.end ?? '終了日不明'}` : 'Bing公式集計は未取得' },
  ];
  const checks = review.rows.flatMap(row => list(row.checks)).filter(check => ['incorrect', 'missing'].includes(check.status));
  const fix = checks.filter(check => check.action === 'information').length;
  const todo = [
    ...ownerTasks(cycle),
    ...(fix ? [[`AIによる自社の説明の誤り・不足 ${fix}件に対し、確認先ページの説明を見直す`, '#brand-service', '判定を見る']] : []),
    ...list(visibility.findings?.items).filter(row => row.status === '対応必要').map(row => [`対応が必要な要因「${row.title}」の不足と取り組みを確かめる`, '#search-findings', '内容を見る']),
    ...firstAction(recs, 'aio'),
  ];
  const observed = new Map();
  for (const row of groups) observed.set(row.provider, (observed.get(row.provider) ?? 0) + (row.observed ?? 0));
  const silent = [...observed].filter(([, count]) => !count).map(([provider]) => provider);
  const failed = failureText(cycle, [...currentFailures(cycle).keys()].filter(provider => !isWebSearch(provider)));
  const unknown = [
    ...(stopped ? [] : [
    ...(!groups.length ? [['定点質問の回答はまだ観測されていません。', '#aio-quality', '回答の質を見る']] : []),
    ...(silent.length ? [[`${silent.map(providerName).join('・')}の回答は、直近7日で1件も取得できていません。`, '#aio-quality', '未観測の内訳']] : []),
    ...(failed ? [[`今日の取得失敗：${failed}。`, '#ai-cycle', '時刻別の状況']] : []),
    ...(review.kind === 'previous' ? [[`自社の説明の最新評価は未確定です。${review.label}を表示しています。`, '#brand-service', '判定を見る']]
      : review.kind !== 'current' ? [['自社の説明が正しいかは、評価の完了を待っています。', '#brand-service', '状態を見る']] : []),
    ...(checks.length - fix > 0 ? [[`説明の誤り・不足 ${checks.length - fix}件は、出典の確認か再観測の途中です。`, '#brand-service', '判定を見る']] : []),
    ...(aio.status === 'pending' ? [[`Codexへの定点質問は待機中です（最終観測 ${aio.end ?? 'なし'}）。`, '#aio', '理由を見る']] : []),
    ]),
    ...(bing.status !== 'observed' ? [['BingなどのAI回答での引用数は未取得です。', '#bing-ai', '理由を見る']] : []),
  ];
  return summaryBody('直近の集計', tiles, todo, unknown);
}

export function searchSummary({ scope, connected, aio, recs, googleRows }) {
  const cycle = aio.cycle ?? {}, index = aio.visibility?.index ?? {}, bing = aio.bing_webmaster ?? {};
  const judged = googleRows.filter(row => typeof row.official_link_observed === 'boolean');
  const stopped = Boolean(cycle.search_stopped_on);
  const labels = ['Google検索の表示回数', 'Google検索からのクリック', 'Google検索のクリック率'];
  const tiles = [
    ...searchMetrics(scope).map((metric,index) => ({ ...metric, label: labels[index] })),
    // 定点検索の結果が先頭にあるときは、別の日の実画面の件数を並べない（詳細は「検索結果での掲載順」に残る）。
    ...(stopped || list(cycle.current_results).some(row => row.group.startsWith('google') && row.observed > 0 && row.group !== 'google-ai-mode') ? [] : [{ label: 'Google検索の画面で自社が見えた検索語', value: judged.length ? judged.filter(row => row.official_link_observed).length : null, note: judged.length ? `確認した${judged.length}語中・${observedAt(aio.visibility.google_results.observed_at) ?? '日時未記録'}` : '実画面の観測待ち' }]),
    { label: 'Googleに登録済みのページ', value: index.indexed_count, note: index.date ? `対象${number(index.total)}ページ中・${index.date}の検査` : '登録状態の検査待ち' },
  ];
  const failedChecks = list(index.public_checks).filter(row => row.status === 'fail').length;
  const queue = list(cycle.competitor_review_queue).length;
  const connection = bing.api_connection?.status, sitemapFailed = bing.sitemap?.status === 'error', searchFailed = bing.search?.status === 'error';
  const todo = [
    ...ownerTasks(cycle),
    ...(index.status === 'warning' ? [[`検索への登録に要対応の記録があります。${index.detail ?? ''}`, '#search-availability', '登録状態を見る']] : []),
    ...(failedChecks ? [[`公開検査で要対応 ${failedChecks}件`, '#search-availability', '検査結果を見る']] : []),
    ...(index.sitemap_registered === false ? [['サイトマップがSearch Consoleに未登録です。', '#search-availability', '登録状態を見る']] : []),
    ...(connection === 'error' || sitemapFailed || searchFailed ? [[`Bing公式データの取得に失敗しています（${connection === 'error' ? '接続' : [sitemapFailed && 'サイトマップ', searchFailed && '検索実績'].filter(Boolean).join('・')}）。`, '#bing-webmaster', '状態を見る']] : []),
    ...(queue && !stopped ? [[`自社が載らなかった検索の情報源 優先${queue}件の原文を確かめる`, '#competitor-evidence', '情報源を見る']] : []),
    ...firstAction(recs, 'search'),
  ];
  const observed = new Map();
  for (const row of list(cycle.runs).flatMap(run => list(run.providers)).filter(row => isWebSearch(row.provider))) observed.set(row.provider, (observed.get(row.provider) ?? 0) + (row.observed ?? 0));
  const silent = [...observed].filter(([, count]) => !count).map(([provider]) => provider);
  const failed = failureText(cycle, [...currentFailures(cycle).keys()].filter(isWebSearch));
  const regional = list(cycle.regional_gsc);
  const unjudged = finite(index.total) && finite(index.judged_count) ? index.total - index.judged_count : 0;
  const unknown = [
    ...(!received(scope) ? [[connected ? '検索からの訪問は、Search Consoleの確定データを待っています。' : 'Search Consoleが未接続のため、検索からの訪問は分かりません。', '#search-traffic', '状態を見る']] : []),
    ...(silent.length && !stopped ? [[`自動の定点検索では、${silent.map(providerName).join('・')}の結果を直近7日で1件も取得できていません。`, '#search-rounds', '時刻別の状況']] : []),
    ...(failed && !stopped ? [[`今日の取得失敗：${failed}。`, '#search-rounds', '時刻別の状況']] : []),
    ...(bing.search?.status !== 'observed' ? [['Bing検索の表示・クリックは未取得です。', '#bing-webmaster', '理由を見る']] : []),
    ...(unjudged > 0 ? [[`Googleの登録判定が未取得のページが ${unjudged}件あります。`, '#search-availability', '内訳を見る']] : []),
    ...(regional.length && !regional.some(row => finite(row.average_position)) ? [['地域名を含む検索語の平均掲載順位は、取得行がなく未確認です。', '#regional-goals', '集計期間を見る']] : []),
  ];
  return summaryBody('検索から実際に来た数', tiles, todo, unknown, `表示・クリック・クリック率の集計：${scopeNote(scope, connected)}`);
}

export function relatedPages(view, { aio, cases }) {
  const cycle = aio.cycle ?? {}, index = aio.visibility?.index ?? {}, bing = aio.bing_webmaster ?? {};
  const forms = cases?.ready ? cases.recognition?.forms?.current : null;
  const recognition = [forms ? `認知経路の自己申告：今期の回答 ${number(forms.total)}件・経路確認済み ${number(forms.confirmed)}件。` : '認知経路の自己申告：集計は未取得です。', 'reach#recognition-paths', '認知と相談で見る'];
  const today = web => {
    const rows = list(cycle.runs).filter(run => run.date === cycle.date).flatMap(run => list(run.providers)).filter(row => isWebSearch(row.provider) === web);
    return rows.length ? `${cycle.date}の確認 ${number(sum(rows.map(row => row.observed)))}/${number(sum(rows.map(row => row.planned)))}件` : '記録待ち';
  };
  const bingValue = (report, text) => report?.status === 'observed' ? text(report) : '未取得';
  if (view === 'aio') return [
    ...(cycle.date ? [['各回の評価結果と今後の方針：検索とAIの回答をまとめて記録しています。', 'search#improvement-cycle', '検索で見る']] : []),
    [list(cycle.competitor_candidates).length ? `他社情報と自社の不足点：候補 ${number(cycle.competitor_candidates_total ?? cycle.competitor_candidates.length)}件・未照合 ${number(cycle.competitor_pending_total)}件。` : '他社情報と自社の不足点：比較対象を収集中です。', 'search#competitor-evidence', '検索で見る'],
    [index.date ? `公開・登録状態：Googleに登録済み ${number(index.indexed_count)}/${number(index.total)}ページ（${index.date}）。` : '公開・登録状態：初回検査待ちです。', 'search#search-availability', '検索で見る'],
    [`Bing検索：${bingValue(bing.search, row => `表示 ${number(row.impressions)}回・クリック ${number(row.clicks)}回`)}。`, 'search#bing-webmaster', '検索で見る'],
    [`通常検索の定点観測：${today(true)}。`, 'search#search-rounds', '検索で見る'],
    recognition,
  ];
  return [
    [`AI回答の質と比較：${list(cycle.aio_quality?.groups).length ? `直近7日の完全な回答 ${number(sum(cycle.aio_quality.groups.map(row => row.observed)))}件` : '観測待ち'}。`, 'aio#aio-quality', 'AI引用で見る'],
    [`BingなどのAI回答での引用：${bingValue(bing.ai_performance, row => `${number(row.citations)}件`)}。`, 'aio#bing-ai', 'AI引用で見る'],
    [`AI媒体の定点観測：${today(false)}。`, 'aio#ai-cycle', 'AI引用で見る'],
    recognition,
  ];
}

export const discoveryStyles = `
.page-details-lead{margin:24px 0 8px}
.page-group{border-top:1px solid var(--border)}.page-group:last-of-type{border-bottom:1px solid var(--border)}
.page-group>summary{cursor:pointer;list-style:none;display:grid;grid-template-columns:1.25em minmax(0,1fr);gap:0 8px;padding:14px 4px;min-height:44px}
.page-group>summary::-webkit-details-marker{display:none}.page-group>summary::before{content:"＋";color:var(--accent);font-weight:700;line-height:1.5}.page-group[open]>summary::before{content:"−"}
.admin-workspace .page-group>summary h2{margin:0;font-size:1.125rem;color:var(--accent)}.page-group>summary span{grid-column:2;font-size:.875rem;color:var(--muted)}
.page-group>summary:hover h2{text-decoration:underline}.page-group>summary:focus-visible{outline:3px solid var(--accent);outline-offset:2px}.page-group+#related{margin-top:24px}
.admin-workspace .page-block{margin:0;padding:18px 0;border-top:1px solid var(--border)}.admin-workspace .page-block>h3{margin-top:0}.page-block>*+.table-wrap{margin-top:12px}
.page-block :is(td,th):not(:has(a)){overflow-wrap:break-word;word-break:auto-phrase}.page-block tbody th{min-width:9em}.page-block thead .num{white-space:normal;min-width:5em}
#recognition-paths :is(td,th){word-break:auto-phrase}#recognition-paths :is(td,th):not(.num){min-width:9em}#recognition-paths thead .num{min-width:6.5em}
.conclusion{font-weight:700;font-size:1.0625rem;margin:.4rem 0;overflow-wrap:anywhere}
.page-summary .fact-points a{white-space:nowrap}`;
