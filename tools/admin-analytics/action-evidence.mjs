import { escape, number, rate } from './charts.mjs';
import { formClickMetric } from './analytics-pages.mjs';
import { contactPeriod } from './contact-journey.mjs';

const measured = scope => Array.isArray(scope?.missing) && scope.missing.length < 7;
const total = (rows, field) => rows.every(row => Number.isFinite(row?.[field]) && row[field] >= 0)
  ? rows.reduce((value,row) => value + row[field], 0) : null;
const count = (value,unit) => Number.isFinite(value) && value >= 0 ? number(value) + unit : '未取得';
const clicks = (value,days) => Number.isFinite(value) && value >= 0 ? `${number(value)}クリック（計測${count(days,'日')}）` : '未取得';
const detail = (view,label) => `<a href="/admin/analytics/?view=${view}">${label} →</a>`;

const YYYYMMDD = /^\d{4}-\d\d-\d\d$/;

function dailyProgress(snapshot) {
  const { system, improvements, aio } = snapshot.insights ?? {};
  const collection = system?.collection;
  const today = typeof snapshot.updated_at === 'string' ? snapshot.updated_at.slice(0,10) : '';
  if (!Array.isArray(improvements) || !YYYYMMDD.test(today)) return '';
  const start = new Date(today);
  if (!Number.isFinite(start.getTime()) || start.toISOString().slice(0,10) !== today) return '';
  start.setUTCDate(start.getUTCDate() - 6);
  const first = start.toISOString().slice(0,10);
  const rows = improvements.filter(row => YYYYMMDD.test(row?.period_end) && row.period_end >= first && row.period_end <= today);
  const days = new Set(rows.map(row => row.period_end)).size;
  const verified = rows.filter(row => row.status === 'updated' && row.publication?.state === 'verified');
  const owner = rows.filter(row => row.status === 'pending' && row.owner_wait === true).length;
  const states = { pending: '保留', skipped: '見送り', rejected: '不合格', updated: '変更', failed: '失敗' };
  const counts = Object.entries(states).map(([state,label]) => {
    const n = rows.filter(row => row.status === state).length;
    return n ? label + number(n) + '件' : '';
  }).filter(Boolean);
  if (owner) counts.push('保留のうち本人確認待ち' + number(owner) + '件');
  const report = aio?.cycle?.top_pages;
  const regional = ['兵庫県','明石市'].map(area => {
    const sites = (Array.isArray(report?.sites) && report.date === today ? report.sites : []).filter(site => site?.area === area && site.devtools);
    const reviewed = sites.filter(site => site.strengths?.Codex && site.strengths?.['Claude Code']);
    return area + ' ' + reviewed.length + '件';
  });
  const status = collection?.exit_code === 0 ? '集計完了' : '集計を確認';
  const last = aio?.cycle?.improvement;
  const failures = Object.entries({evidence:'裏付け',business_alignment:'事業との一致',search_intent:'検索意図',readability:'読みやすさ'})
    .filter(([key]) => rows.find(row => row.cycle_id && row.cycle_id === last?.cycle_id)?.ai?.checks?.[key] === false)
    .map(([,label]) => label);
  return `<section id="daily-progress"><div class="panel-top"><h2>SEO・AI検索の自動改善</h2>${detail('improvements','判断の記録')}</div>
    <p>${first} 〜 ${today}の7日間に、${days}日分の判断を記録しました。</p>
    <dl class="facts action-facts">
      <div><dt>直近の集計</dt><dd>${collection?.date ? escape(collection.date) + ' ' + status : '記録待ち'}</dd></div>
      <div><dt>${detail('search','同業のページを両者が確認')}</dt><dd>${report?.date === today && report.regional ? regional.join('、') : '当日の比較記録待ち'}</dd></div>
      <div><dt>判断 ${number(rows.length)}件</dt><dd>${counts.join('、') || '判断の記録待ち'}</dd></div>
      <div><dt>この期間の判断で本番反映を確認</dt><dd>${number(verified.length)}件</dd></div>
    </dl>
    ${last?.date === today && last.status === 'rejected' && failures.length ? `<p class="notice">${escape(last.path)} の提案は公開保留です。次回このページで「${failures.join('・')}」を再確認します。</p>` : ''}
    <p class="muted">毎朝7時に集計し、7時30分から候補を比較します。本人確認が必要な文は回答まで保留します。検索の効果は本番反映の前後28日で比較します。</p></section>`;
}

function searchEvidence(scope, ai = false) {
  if (!measured(scope) || !scope.current) {
    if (scope?.comparison_start && scope.end < scope.comparison_start) {
      return `比較開始は${escape(scope.comparison_start)}から。確定分は${escape(scope.end)}まで。`;
    }
    return '比較できる確定データを待っています。';
  }
  const pages = Object.values(scope.current);
  const impressions = total(pages, 0);
  if (ai) return `${escape(scope.end)}までの${7-scope.missing.length}日で表示${count(impressions,'回')}。`;
  const clicks = total(pages, 1);
  const ctr = impressions > 0 && clicks !== null ? '（クリック率'+rate(clicks / impressions)+'）' : '';
  return `${escape(scope.end)}までの${7-scope.missing.length}日で表示${count(impressions,'回')}、クリック${count(clicks,'回')}${ctr}。`;
}

// 本人情報は使わず、期間と由来の異なる各段階を別々に示す。
export function actionEvidence(snapshot, contacts, cases) {
  const scopes = snapshot.scopes;
  const insights = snapshot.insights ?? {};
  const ga = snapshot.configured.includes('GA4') ? scopes.ga4 : null;
  const current = measured(ga) ? ga.current : null;
  const audience = insights.audience?.periods?.['7'];
  function audienceCount(record, key, unit) {
    const days = record?.days?.ok;
    if (!days || !Array.isArray(record.rows)) return '未取得';
    const row = record.rows.find(r => r?.keys?.[0] === key);
    const value = row ? row.sessions : record.row_count === record.rows.length ? 0 : null;
    return count(value,unit) + '（実測' + count(days,'日') + '）';
  }
  const period = contactPeriod(scopes.ga4?.end);
  const contactLinks = current?.click_destinations;
  // 誘導元の集計と同じイベントを使い、イベント内訳がない記録は遷移先で確認する。
  const guides = current?.events && Object.entries(current.events).filter(([key]) => key.endsWith(' / contact_guide_click'));
  const guideDays = guides ? 7 - ga.missing.length : current?.click_destination_days;
  const toContact = guides ? total(guides, 1)
    : current?.click_destination_days > 0 && Array.isArray(contactLinks) && contactLinks.every(row => typeof row?.destination === 'string' && typeof row?.source === 'string')
    ? total(contactLinks.filter(row => row.destination === '/contact/' && row.source !== '/contact/'), 'clicks') : null;
  const form = current ? formClickMetric(ga).value : null;
  const inbox = contacts?.connected && !contacts.error ? contacts : null;
  const received = period && inbox?.receivedEnd === period.end && Number.isInteger(inbox.received) && inbox.received >= 0 ? inbox.received : null;
  const casesNow = cases?.connected && cases.ready && !cases.error && cases.windows?.current ? cases.current : null;
  const bing = insights.aio?.bing_webmaster?.ai_performance;
  const citations = bing?.status === 'observed' ? bing.citations : null;
  const pending = inbox?.byStatus?.new > 0 || inbox?.byStatus?.in_progress > 0 || casesNow?.pending > 0;
  const steps = [];
  const priority = pending ? '受信内容を確認' :
    casesNow?.valid > 0 ? '相談を生んだ経路を比較' :
    received === null || !casesNow ? '相談の集計を確認' :
    !current || !Number.isFinite(form) ? '計測を確認' :
    form > 0 ? 'フォームから受付までを照合' : '相談につながる入口を確認';
  if (received === null || !casesNow) steps.push('受信・相談台帳の接続と集計期間を確認し、受付を集計できてから成果を判断します。');
  if (pending) {
    steps.push('新着の連絡と判定保留の相談を確認し、相談を知ったきっかけを台帳に残します。');
  } else if (!current || !Number.isFinite(form)) {
    steps.push('計測設定と取得日を確認し、フォームのクリックを計測できる状態にします。');
  } else if (form > 0 && received === 0) {
    steps.push('フォームの回答と受信台帳を照合し、送信前に離れたのか、受付に届いていないのかを確かめます。');
  } else if (toContact > 0 && form === 0) {
    steps.push('スマホで相談の記入例と受付の流れを確かめ、ページ別のフォームクリックと実際の受信を別々に追います。');
  } else if (toContact === 0 && form === 0 && current.sessions > 0) {
    steps.push('訪問の多い入口ページから、関連する相談先へ進めるか確認します。');
  }
  if (casesNow?.valid > 0) steps.push('有効相談の流入経路と、相談につながったサービスを照合します。');
  const seo = scopes.overall;
  const indexed = insights.aio?.visibility?.index;
  const status = indexed?.status === 'ok' && Number.isFinite(indexed.indexed_count) && indexed.total > 0 ? `登録確認 ${number(indexed.indexed_count)}/${number(indexed.total)}ページ。` : '';
  const search = snapshot.configured.includes('Search Console');
  steps.push(measured(seo) && search
    ? '表示が多くクリックが少ない検索語とページを照合し、見出しと冒頭が質問に答えているか確認します。'
    : '検索の比較開始日以降に、地域名と業務名を含む検索語の表示数とクリック数を確認します。');
  steps.push(Number.isFinite(citations) && citations > 0
    ? 'AI回答で引用されたページを開き、引用箇所が現行の支援条件と一致するか、相談先が分かるかを確認します。'
    : '「日報の転記をAIに任せるとき、誰が何を確認するか」など一つの質問に対し、公式ページの回答と根拠を照合します。引用の有無は観測できた媒体だけで判断します。');
  return `<section id="action-evidence"><h2>次の施策を決める材料</h2>
    <dl class="facts action-facts">
      <div><dt>${detail('audience','訪問の傾向')}</dt><dd>${current ? escape(ga.end)+'までの'+number(7-ga.missing.length)+'日で'+count(current.sessions,'訪問')+'。' : '訪問は未取得。'}
        ${audience?.ga_end === ga?.end && current ? '自然検索から'+audienceCount(audience?.ga?.channels,'Organic Search','訪問')+'、トップから開始した訪問は'+audienceCount(audience?.ga?.landings,'/','件')+'。' : ''}</dd></div>
      <div><dt>${detail('destinations','リンクの反応')}・${detail('contacts','問い合わせ')}</dt><dd>${period ? period.start+'〜'+period.end+'（日本時間）' : '期間未確認'}<br>
        相談ページへ ${clicks(toContact,guideDays)} → Googleフォームへ ${clicks(form,current?.form_referral_days)} → 受信 ${received === null ? '未確認' : number(received)+'件'}</dd></div>
      <div><dt>${detail('people','顧客')}</dt><dd>登録者の累計 ${count(inbox?.totalPeople,'人')}。
        ${casesNow ? escape(cases.windows.current.start)+'〜'+escape(cases.windows.current.end)+'の' : ''}登録済み相談 ${count(casesNow?.registered,'件')}、有効相談 ${count(casesNow?.valid,'件')}。</dd></div>
      <div><dt>${detail('search','通常検索・SEO')}</dt><dd>${status}${search ? searchEvidence(seo) : 'Search Console 未接続。'}</dd></div>
      <div><dt>${detail('aio','AI検索・引用')}</dt><dd>Googleの生成AI面：${search ? searchEvidence(scopes.generativeAi,true) : '未接続。'} BingのAI回答での引用は${count(citations,'件')}。</dd></div>
    </dl>
    <details class="more"><summary>クリックと受信の数え方</summary><p class="muted">GA4のクリックは送信前の操作です。計測できた日だけを数えます。受信はメールやSNSを含め、テスト用の案件に紐づく連絡を除きます。同じ人の行動とは限りません。</p></details>
    <h3>次に確かめること｜${priority}</h3><ol class="fact-points">${steps.map(line=>'<li>'+line+'</li>').join('')}</ol></section>${dailyProgress(snapshot)}`;
}
