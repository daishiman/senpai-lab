// 相談案件の HTML。スクリプトは出さない。値は escape してから出す。
import { badge, escape, number, dataTable, lineChart, rankedBars, statTile, changeCell } from './charts.mjs';
import { factGroup, verdictBand } from './reading-style.mjs';
import { CASE_CHOICES, CASE_POST_ACTION } from './case-store.mjs';
import { formClickMetric } from './analytics-pages.mjs';

const RULE_TEXT = '条件外が1つでもあれば対象外、3つとも適合なら有効、それ以外は判定保留です。判定結果だけを直接選ぶことはできません。';
const GUIDANCE = [
  ['地域と進め方', '初版の公開方針は、明石を拠点に神戸・加古川・姫路など兵庫県内と大阪市周辺の中小企業です。対面とオンラインで、訪問先と日程は個別に調整します。'],
  ['主力サービスの対象', '主力のAI業務自動化支援は業務に合わせたシステム・アプリや自動化の仕組みの開発です。既存ツール・業務手順の改善はAI導入・業務改善支援として扱い、AIの使い方相談・研修も案内します。'],
  ['次のやり取り', '返信、見積もり、訪問の日程調整など、次のやり取りができるかを記録します。'],
];

function ready(context) {
  return Boolean(context?.connected && context.ready && context.current && context.previous && context.windows?.current && context.windows?.previous);
}

function notice(context) {
  const message = context?.message || '相談台帳は未接続です。件数は出していません。';
  return `<section class="case-summary"><h2>相談台帳</h2><p class="case-note">${escape(message)}</p><p class="muted">受信メッセージの件数から実受付件数は推定しません。D1（ADMIN_CONTACTS）に本番用の版管理マイグレーションを適用すると、登録した案件だけを初回受付日で数えます。</p></section>`;
}

function formatWhen(iso) {
  if (!iso) return '未確定';
  const date = new Date(iso);
  if (Number.isNaN(date.valueOf())) return '未確定';
  return date.toLocaleString('ja-JP', {
    timeZone: 'Asia/Tokyo', year: 'numeric', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit',
  });
}

function tiles(counts, period) {
  const items = [
    ['登録済み相談', counts.registered],
    ['有効相談', counts.valid],
    ['判定保留', counts.pending],
    ['対象外', counts.excluded],
  ];
  const cells = items.map(([label, value]) => `<div class="case-tile"><span class="case-tile-label">${escape(label)}</span><strong class="case-tile-value">${number(value)}</strong></div>`).join('');
  return `<div class="case-tiles" data-period="${escape(period)}">${cells}</div>`;
}

function definitionList(definitions) {
  if (!definitions?.length) return '<p class="muted">定義版はまだありません。適用開始日は管理者が入力し、空のまま過去の案件へは適用しません。</p>';
  const items = definitions.map(item => `<li>${escape(item.versionLabel)}（適用開始日 ${escape(item.effectiveFrom)}）</li>`).join('');
  return `<h3>記録済みの定義版</h3><ul class="case-definitions">${items}</ul>`;
}

export function renderReachSummary(context, snapshot) {
  const scopes = snapshot?.scopes ?? {};
  const ga = scopes.ga4;
  const search = scopes.overall;
  const got = scope => Array.isArray(scope?.missing) ? 7 - scope.missing.length : 0;
  const sumSearch = index => Object.values(search?.current ?? {}).reduce((sum,row)=>sum+row[index],0);
  const events = Object.entries(ga?.current?.events ?? {}).filter(([key]) => / \/ interest_click_contact_(?:line|form)$/.test(key));
  const clicks = events.reduce((sum,[,value])=>sum+value,0);
  const legacyLinks = got(ga) && events.length ? `<details class="more"><summary>従来のLINE・フォーム案内リンクの計測（${number(clicks)}回）</summary><p class="muted">直近7日の登録済み案内リンクのイベントです。フォームを開く実測とは計測条件が異なります。</p></details>` : '';
  const tiles = [
    {label:'Google検索の表示',value:got(search)?sumSearch(0):null,note:`${got(search)}/7日取得${search?.end? `・${search.end}まで`:''}`},
    {label:'訪問セッション',value:got(ga)?ga.current.sessions:null,note:`${got(ga)}/7日取得${ga?.end? `・${ga.end}まで`:''}`},
    {label:'Googleフォームへのクリック',...formClickMetric(ga)},
    {label:'登録済みの有効相談',value:ready(context)?context.current.valid:null,note:'初回受付日で集計'},
  ];
  let outcomes = `${notice(context)}${renderRecognitionSummary(context)}`;
  if (ready(context)) {
    const rows = context.inflows ?? [];
    const known = rows.filter(row=>row.label!=='不明').reduce((sum,row)=>sum+row.current.registered,0);
    outcomes = `<section><h2>有効相談が届いた認知経路（管理者の聞き取り）</h2><p class="muted">${escape(context.windows.current.start)} ～ ${escape(context.windows.current.end)}・認知経路の確認済み ${number(known)}/${number(context.current.registered)}件</p>${rankedBars(rows.map(row=>({label:row.label,value:row.current.valid,previous:row.previous.valid})),{unit:'件'})}${dataTable(['確認した認知経路','実受付','有効','判定保留','前期の有効','増減'],rows.map(row=>[row.label,number(row.current.registered),number(row.current.valid),number(row.current.pending),number(row.previous.valid),changeCell(row.current.valid,row.current.valid-row.previous.valid)]),{caption:'有効相談が届いた認知経路（今期と前期）'})}<p class="muted">案件台帳の聞き取り記録です。以下のフォーム回答とは別の集計で、足し合わせません。</p><a href="/admin/analytics/?view=contacts">相談案件を確認する →</a></section>${renderRecognitionSummary(context)}`;
  }
  const campaignDays=ga?.current?.campaign_days??0, beforeDays=ga?.previous?.campaign_days??0;
  const compareCampaigns=campaignDays===7&&beforeDays===7;
  const currentCampaigns=ga?.current?.campaigns??{}, priorCampaigns=ga?.previous?.campaigns??{};
  const campaigns=[...new Set([...Object.keys(currentCampaigns),...(compareCampaigns?Object.keys(priorCampaigns):[])])].sort((a,b)=>(currentCampaigns[b]??0)-(currentCampaigns[a]??0));
  const campaignTable=dataTable(['媒体 / 経路 / 発信名','訪問','前の7日','増減'],campaigns.map(name=>{
    const count=currentCampaigns[name]??0;
    const previous=compareCampaigns?(priorCampaigns[name]??0):null;
    return [name,number(count),number(previous),previous===null?'—':changeCell(count,count-previous)];
  }),{caption:'発信ごとのサイト流入（直近7日と前の7日）'});
  return `<section><h2>認知から相談までの観測値</h2><div class="tiles">${tiles.map(statTile).join('')}</div><p class="muted">検索・訪問・リンク操作・相談は取得元と集計期間が異なります。個人単位の追跡や、これらの数値の割り算による成約率は行いません。</p>${legacyLinks}<p><a href="/admin/analytics/?view=traffic">サイトの流入元と増減 →</a>　<a href="/admin/analytics/?view=destinations">リンクのクリック先&nbsp;→</a></p></section>${outcomes}<section><h2>発信ごとのサイト流入</h2><p class="muted">GA4のUTM集計 ${number(campaignDays)}/7日取得・前の7日 ${number(beforeDays)}/7日取得。</p>${campaignDays?campaignTable:'<p class="notice">キャンペーン別の集計を待っています。</p>'}<p>発信リンクに UTM を付けると、動画・記事・投稿ごとの来訪を分析できます。</p></section><section><h2>発信媒体の到達範囲</h2><p>サイトへの流入はGA4で確認します。YouTube・note・Xの媒体内の表示や視聴は、各媒体の管理画面の集計が必要です。現時点でこの管理画面への取り込みは未設定です。</p></section>`;
}

export function renderRecognitionSummary(context) {
  if (!ready(context) || !context.recognition) {
    return '<section id="recognition-paths"><h2>認知経路（フォームの自己申告）</h2><p class="notice">認知経路の集計は未取得です。</p></section>';
  }
  const { forms, validCases } = context.recognition;
  const row = (label, stats) => [label, number(stats.total), number(stats.answered), number(stats.confirmed),
    number(stats.unknownOnly), number(stats.unanswered), number(stats.unavailable), number(stats.invalid), number(stats.selections)];
  const stats = dataTable(['母集団・期間','件数','選択回答あり','経路確認済','不明のみ','未回答','質問記録なし','形式未確認','延べ選択数'], [
    row('フォーム回答・今期', forms.current), row('フォーム回答・前期', forms.previous),
    row('有効相談案件・今期', validCases.current), row('有効相談案件・前期', validCases.previous),
  ], { caption:'認知経路の回答状況' });
  const ratio = (value, total) => total ? `${number(value)}/${number(total)}（${(value / total * 100).toFixed(1)}%）` : '—';
  const labels = Object.keys(forms.current.channels);
  const populations = [forms.current, forms.previous, validCases.current, validCases.previous];
  const observed = labels.filter(label => populations.some(population => population.channels[label] > 0));
  const remaining = labels.filter(label => !observed.includes(label));
  const pathTable = (items, caption) => dataTable(['認知経路','フォーム回答・今期','フォーム回答・前期','有効相談案件・今期','有効相談案件・前期'],
    items.map(label => [label,
      ratio(forms.current.channels[label], forms.current.total), ratio(forms.previous.channels[label], forms.previous.total),
      ratio(validCases.current.channels[label], validCases.current.total), ratio(validCases.previous.channels[label], validCases.previous.total),
    ]), { caption });
  const paths = `${observed.length ? pathTable(observed, '複数回答の経路別集計') : '<p class="muted">選択件数が記録された経路はありません。</p>'}${remaining.length ? `<details class="more"><summary>その他の経路の内訳（${number(remaining.length)}種類）</summary>${pathTable(remaining, 'その他の経路別集計')}</details>` : ''}`;
  const coverage = `<div class="case-tiles">${[['フォーム回答・今期', forms.current], ['有効相談案件・今期', validCases.current]].map(([label, population]) => `<div class="case-tile"><span class="case-tile-label">${label}の経路確認済み</span><strong class="case-tile-value">${number(population.confirmed)} / ${number(population.total)}件</strong></div>`).join('')}</div>`;
  return `<section id="recognition-paths"><h2>認知経路（フォームの自己申告）</h2><p class="muted">今期 ${escape(context.windows.current.start)} ～ ${escape(context.windows.current.end)}、前期 ${escape(context.windows.previous.start)} ～ ${escape(context.windows.previous.end)}。</p>${coverage}${paths}<details class="more"><summary>母集団別の回答状況と集計条件</summary><p>フォーム回答は保存した回答ID単位で、未案件化・判定保留・対象外も含みます。有効相談は条件に適合した登録済み案件を初回受付日で数え、同じ案件の複数フォーム回答では経路を重複計上しません。</p>${stats}<p>経路別の割合の分母は各母集団の全件数です。複数回答のため経路別の件数や割合の合計は人数・案件数や100%と一致しません。「不明のみ」は不明だけを選んだ回答、「質問記録なし」は旧フォーム・フォーム以外の相談などを含みます。</p></details><p class="muted">自己申告でありAIの引用数・推奨数・流入計測の実数ではありません。</p></section>`;
}

export function renderCaseSummary(context, { compact = false } = {}) {
  if (!ready(context)) return notice(context);
  const current = context.windows.current;
  const previous = context.windows.previous;
  const undated = context.undated > 0 ? `<p>受付日が未確定の登録済み案件が ${number(context.undated)} 件あります。連絡を紐づけると、その最古の受信日時を初回受付日にします。</p>` : '';
  const heldOut = context.heldOut > 0 ? `<p>社内テスト・プレビューとして集計から外している案件が ${number(context.heldOut)} 件あります。</p>` : '';
  const timeline = Array.isArray(context.timeline) ? context.timeline : [];
  const latest = timeline.at(-1)?.date;
  const earliest = timeline[0]?.date;
  const recentLength = latest && earliest ? Math.min(90, Math.round((Date.parse(latest)-Date.parse(earliest))/86400000)+1) : 0;
  const recentDays = Array.from({length:recentLength},(_,index)=>new Date(Date.parse(latest)-(recentLength-1-index)*86400000).toISOString().slice(0,10));
  const byDay = new Map(timeline.map(row=>[row.date,row]));
  const history = timeline.length ? `<h3>有効相談の推移（登録済み）</h3>${lineChart({title:'有効相談数',days:recentDays,values:recentDays.map(day=>byDay.get(day)?.valid??0),showReference:false,note:'最大90日の台帳登録分'})}<details class="more history-records"><summary>全ての受付日の記録</summary>${dataTable(['受付日','登録済み','有効','保留','対象外'],timeline.slice().reverse().map(row=>[row.date,number(row.registered),number(row.valid),number(row.pending),number(row.excluded)]),{caption:'有効相談の受付日別の記録'})}</details>` : '<p class="muted">受付日が記録された相談案件がまだありません。</p>';
  const details = `<h3>前の7日（${escape(previous.start)}〜${escape(previous.end)}）</h3>${tiles(context.previous, 'previous')}${history}${definitionList(context.definitions)}`;
  return `<section class="case-summary"><h2>登録済みの相談</h2><p class="muted">日本時間の初回受付日で、登録した相談案件を数えています。同じ案件への再送や別窓口の連絡は1件です。受信メッセージの件数から実受付件数は推定していません。</p><h3>直近7日（${escape(current.start)}〜${escape(current.end)}）</h3>${tiles(context.current, 'current')}${undated}${heldOut}${compact ? `<details class="more"><summary>前の7日・推移・判定の定義</summary>${details}</details>` : details}</section>`;
}

function hidden(name, value) {
  return `<input type="hidden" name="${escape(name)}" value="${escape(value)}">`;
}

function options(items, current = '', placeholder = '') {
  const head = placeholder ? `<option value="">${escape(placeholder)}</option>` : '';
  return head + items.map(item => `<option value="${escape(item.value)}"${item.value === current ? ' selected' : ''}>${escape(item.label)}</option>`).join('');
}

function form({ operation, contactId, caseId = '', linkContactId = '', title, body, submit, quiet = false }) {
  return `<form method="POST" action="${CASE_POST_ACTION}" class="case-form">${hidden('operation', operation)}${hidden('contact_id', contactId)}${caseId ? hidden('case_id', caseId) : ''}${linkContactId ? hidden('link_contact_id', linkContactId) : ''}<h3>${escape(title)}</h3>${body}<button type="submit"${quiet ? ' class="quiet"' : ''}>${escape(submit)}</button></form>`;
}

function guidance() {
  const rows = GUIDANCE.map(([title, text]) => `<div><dt>${escape(title)}</dt><dd>${escape(text)}</dd></div>`).join('');
  return `<dl class="case-guidance">${rows}</dl><p class="muted">${escape(RULE_TEXT)} 公開方針は目安です。三条件は管理者が選び、自動では判定しません。</p>`;
}

function classifyForm(context, linked) {
  const conditions = linked.conditions ?? {};
  const definitions = context.definitions ?? [];
  const definitionOptions = definitions.map(item => ({
    value: item.id,
    label: `${item.versionLabel}（${item.effectiveFrom}〜）`,
  }));
  return form({
    operation: 'case_classify',
    contactId: context.contactId,
    caseId: linked.id,
    title: '三条件を記録する',
    submit: '判定を記録する',
    body: `<p class="muted">${escape(RULE_TEXT)}</p><div class="case-conditions"><label>地域と進め方<select name="condition_region">${options(CASE_CHOICES.conditions, conditions.region)}</select></label><label>主力サービスの対象<select name="condition_service">${options(CASE_CHOICES.conditions, conditions.service)}</select></label><label>次のやり取り<select name="condition_next">${options(CASE_CHOICES.conditions, conditions.next)}</select></label></div><label>既存の定義版<select name="definition_id">${options(definitionOptions, linked.definitionId || '', '新しい定義版を記録する')}</select></label><details class="more"${linked.definitionId && definitions.length ? '' : ' open'}><summary>新しい定義版で記録するとき</summary><div class="case-new-definition"><p class="muted">上の欄で「新しい定義版を記録する」を選び、名前と適用開始日の両方を入力します。開始日は空欄のまま保存しません。</p><label>新しい定義版の名前<input name="version_label" maxlength="80" autocomplete="off"></label><label>適用開始日<input type="date" name="effective_from" autocomplete="off"></label></div></details>`,
  });
}

function updateForm(context, linked) {
  return form({
    operation: 'case_update',
    contactId: context.contactId,
    caseId: linked.id,
    title: '受付の記録を修正する',
    submit: '修正を保存する',
    body: `<label>窓口<select name="channel">${options(CASE_CHOICES.channels, linked.channel)}</select></label><label>サービス分類<select name="service_class">${options(CASE_CHOICES.services, linked.serviceClass)}</select></label><label>確認できた流入元<input name="inflow" maxlength="120" value="${escape(linked.inflow || '不明')}"></label><label>メモ<textarea name="note" maxlength="2000">${escape(linked.note || '')}</textarea></label><label>集計<select name="countable"><option value="1"${linked.countable ? ' selected' : ''}>実受付に含める</option><option value="0"${linked.countable ? '' : ' selected'}>社内テスト・プレビューとして外す</option></select></label>`,
  });
}

function linkActions(context, linked) {
  const others = (context.cases ?? []).filter(item => item.id !== linked.id);
  const transfer = others.length ? `<label>付け替え先<select name="case_id" required>${options(others.map(item => ({ value: item.id, label: item.label })), '', '案件を選ぶ')}</select></label>` : '<p class="muted">付け替え先の案件はまだありません。</p>';
  const rows = (linked.links ?? []).map(link => {
    const detach = form({
      operation: 'case_detach',
      contactId: context.contactId,
      caseId: linked.id,
      linkContactId: link.contactId,
      title: '紐付けを外す',
      submit: '外す',
      quiet: true,
      body: '',
    });
    const move = others.length ? form({
      operation: 'case_transfer',
      contactId: context.contactId,
      linkContactId: link.contactId,
      title: '別の案件へ付け替える',
      submit: '付け替える',
      quiet: true,
      body: transfer,
    }) : '';
    return `<li class="case-link"><a href="/admin/analytics/?view=contacts&id=${escape(link.contactId)}">${escape(link.label)}</a>${link.current ? ' <span class="muted">この連絡</span>' : ''}${detach}${move}</li>`;
  }).join('');
  return `<h3>紐づいている連絡</h3><ul class="case-links">${rows}</ul>`;
}

function attachAnother(context, linked) {
  const choices = context.unlinked ?? [];
  if (!choices.length) return '';
  return form({
    operation: 'case_attach',
    contactId: context.contactId,
    caseId: linked.id,
    title: '同じ案件に別の受信を紐づける',
    submit: 'この案件に紐づける',
    body: `<label>未紐付けの連絡<select name="link_contact_id" required>${options(choices.map(item => ({ value: item.id, label: item.label })), '', '連絡を選ぶ')}</select></label>`,
  });
}

const labelOf = (choices, value) => choices.find(item => item.value === value)?.label;
const CONDITIONS = [['region', '地域と進め方'], ['service', '主力サービスの対象'], ['next', '次のやり取り']];
const CONDITION_TONES = { fit: 'good', out: 'critical', unknown: 'warning' };
const VERDICT_TONES = { valid: 'good', pending: 'warning', excluded: 'neutral' };

/** なぜその判定なのかを、判定を左右している条件の名前で示す。 */
function verdictReason(conditions) {
  const named = value => CONDITIONS.filter(([key]) => conditions[key] === value).map(([, label]) => `「${label}」`).join('');
  if (named('out')) return `${named('out')}が条件外です。`;
  if (named('unknown')) return `${named('unknown')}が未確認です。確かめて記録すると判定が決まります。`;
  return CONDITIONS.every(([key]) => conditions[key] === 'fit') ? '3つの条件がすべて適合しています。' : '';
}

function linkedPanel(context, linked) {
  const conditions = linked.conditions ?? {};
  const verdict = labelOf(CASE_CHOICES.verdicts, linked.verdict) ?? linked.verdict;
  const definition = linked.definitionVersion
    ? `${linked.definitionVersion}（適用開始日 ${linked.definitionEffectiveFrom || '未記録'}）`
    : '未記録';
  const held = linked.countable ? '' : '<p class="case-note">この案件は社内テスト・プレビューとして集計に入っていません。</p>';
  const withdraw = form({
    operation: 'case_withdraw',
    contactId: context.contactId,
    caseId: linked.id,
    title: '案件の登録を解除する',
    submit: '登録を解除する',
    quiet: true,
    body: '<label class="case-check"><input type="checkbox" name="confirm" value="yes" required> 紐付けをすべて外し、集計から外す</label>',
  });
  const judged = factGroup('三条件の判定', CONDITIONS.map(([key, label]) => {
    const value = labelOf(CASE_CHOICES.conditions, conditions[key]);
    return [label, value ? badge(CONDITION_TONES[conditions[key]], value) : '—'];
  }));
  const received = factGroup('受付の記録', [
    ['初回受付', escape(formatWhen(linked.firstReceivedAt))],
    ['窓口', escape(labelOf(CASE_CHOICES.channels, linked.channel) ?? linked.channel)],
    ['サービス分類', escape(labelOf(CASE_CHOICES.services, linked.serviceClass) ?? linked.serviceClass)],
    ['流入元', escape(linked.inflow || '不明')],
  ]);
  // 判定が済んだ案件では記録の入力欄を閉じ、未確認が残る案件だけ開いた状態で出す。
  const settled = ['valid', 'excluded'].includes(linked.verdict);
  const classify = settled ? `<details class="more"><summary>三条件の判定を変更</summary>${classifyForm(context, linked)}</details>` : classifyForm(context, linked);
  return `${verdictBand(VERDICT_TONES[linked.verdict], '相談案件の現状', verdict, verdictReason(conditions))}${held}<div class="fact-groups">${judged}${received}</div><p class="fact-note">受付ID <code>${escape(linked.id)}</code>　判定に使った定義版 ${escape(definition)}</p>${classify}<details class="more"><summary>同じ案件の連絡履歴・紐付け</summary>${linkActions(context, linked)}${attachAnother(context, linked)}</details><details class="more"><summary>受付情報を変更・案件登録を解除</summary>${updateForm(context, linked)}${withdraw}</details>`;
}

function unlinkedPanel(context) {
  const cases = (context.cases ?? []).filter(item => item.id);
  const attach = cases.length ? form({
    operation: 'case_attach',
    contactId: context.contactId,
    title: '既存の案件に紐づける',
    submit: '選んだ案件に紐づける',
    body: `<label>案件<select name="case_id" required>${options(cases.map(item => ({ value: item.id, label: item.label })), '', '案件を選ぶ')}</select></label>`,
  }) : '<p class="muted">紐づけ先にできる案件はまだありません。</p>';
  const create = form({
    operation: 'case_create',
    contactId: context.contactId,
    title: 'この連絡で案件を登録する',
    submit: '案件として登録する',
    body: `<label>窓口<select name="channel" required>${options(CASE_CHOICES.channels, '', '窓口を選ぶ')}</select></label><label>サービス分類<select name="service_class" required>${options(CASE_CHOICES.services, '', 'サービスを選ぶ')}</select></label><label>確認できた流入元<input name="inflow" maxlength="120" value="不明"></label><label>メモ<textarea name="note" maxlength="2000"></textarea></label>`,
  });
  return `<p>この連絡は、まだ相談案件に紐づいていません。メッセージ1件を1案件とは数えません。</p>${create}${attach}`;
}

function defineForm(context) {
  return form({
    operation: 'case_define',
    contactId: context.contactId,
    title: '定義版だけを登録する',
    submit: '定義版を登録する',
    quiet: true,
    body: '<p class="muted">登録だけでは既存の案件に適用しません。</p><label>定義版の名前<input name="version_label" maxlength="80" autocomplete="off"></label><label>適用開始日<input type="date" name="effective_from" autocomplete="off"></label>',
  });
}

export function renderCasePanel(context) {
  if (!context?.connected || !context.ready) return notice(context);
  if (!context.contact && !context.message) {
    return '<section class="case-panel"><h2>相談案件</h2><p>問い合わせを開くと、案件の登録と紐付けができます。</p><p><a href="/admin/analytics/?view=contacts">問い合わせ一覧</a></p></section>';
  }
  if (!context.contact) {
    return `<section class="case-panel"><h2>相談案件</h2><p class="case-note">${escape(context.message || '問い合わせが見つかりません。')}</p></section>`;
  }
  const body = context.linkedCase ? linkedPanel(context, context.linkedCase) : unlinkedPanel(context);
  return `<section id="case-panel" class="case-panel"><h2>この連絡の相談案件</h2>${body}<details class="more"><summary>有効相談の3条件と判定ルール</summary>${guidance()}</details><details class="more"><summary>判定基準の定義版を管理</summary>${defineForm(context)}</details></section>`;
}

export const caseStyles = `
.case-summary,.case-panel{margin:20px 0}
.case-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(140px,100%),1fr));gap:12px;margin:12px 0 20px}
.case-tile{display:grid;gap:4px;padding:16px}
.case-tile-label{font-size:14px;color:var(--muted)}
.case-tile-value{font-size:28px;line-height:1.2;font-variant-numeric:tabular-nums}
.case-note{padding:12px}
.case-form{display:grid;grid-template-columns:minmax(0,1fr);gap:12px;margin:16px 0;padding:16px;border:1px solid var(--border);border-radius:12px;background:var(--page)}
.case-form h3{margin:0}
.case-form label{display:grid;gap:4px;font-size:14px;font-weight:600;min-width:0}
.case-form input,.case-form select,.case-form textarea{padding:8px 12px;border:1px solid var(--border);border-radius:8px;font:inherit;background:var(--surface);color:var(--ink);min-height:44px;min-width:0}
.case-form select{width:100%;max-width:100%}
.case-form textarea{min-height:88px}
.case-form button{justify-self:start;padding:8px 20px;border:0;border-radius:8px;background:var(--accent);color:var(--on-accent);font-weight:700;min-height:44px}
.case-form button.quiet{background:transparent;color:var(--ink);border:1px solid var(--border)}
.case-form label.case-check{display:flex;align-items:flex-start;gap:10px;font-weight:500}
.case-form .case-check input{flex:0 0 20px;width:20px;height:20px;min-height:20px;margin:2px 0 0}
.case-conditions{display:grid;gap:12px}
.case-links{display:grid;gap:12px;padding:0;list-style:none}
.case-link{padding:12px;border:1px solid var(--border);border-radius:10px}
.case-form .more{margin:0}.case-new-definition{display:grid;gap:12px;padding-block:4px}.case-new-definition p{margin:0}
.case-panel>.more{margin:0;border-top:1px solid var(--border)}.case-panel>.fact-note+.more{margin-top:14px}.case-panel>.more>summary{min-height:48px;padding-block:11px}
.case-definitions{padding-left:1.2em}
@media (min-width:720px){.case-conditions{grid-template-columns:repeat(3,minmax(0,1fr))}}
`;
