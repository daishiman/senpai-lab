import { escape, number, rate } from './charts.mjs';
import { formClickMetric } from './analytics-pages.mjs';

const measured = scope => Array.isArray(scope?.missing) && scope.missing.length < 7;
const total = (rows, field) => rows.every(row => Number.isFinite(row?.[field]) && row[field] >= 0)
  ? rows.reduce((value,row) => value + row[field], 0) : null;
const count = (value,unit) => Number.isFinite(value) && value >= 0 ? number(value) + unit : '未取得';
const detail = (view,label) => `<a href="/admin/analytics/?view=${view}">${label} →</a>`;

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
  const contactLinks = current?.click_destinations;
  const toContact = current?.click_destination_days > 0 && Array.isArray(contactLinks) && contactLinks.every(row => typeof row?.destination === 'string' && typeof row?.source === 'string')
    ? total(contactLinks.filter(row => row.destination === '/contact/' && row.source !== '/contact/'), 'clicks') : null;
  const form = current ? formClickMetric(ga).value : null;
  const inbox = contacts?.connected && !contacts.error ? contacts : null;
  const casesNow = cases?.connected && cases.ready && !cases.error && cases.windows?.current ? cases.current : null;
  const bing = insights.aio?.bing_webmaster?.ai_performance;
  const citations = bing?.status === 'observed' ? bing.citations : null;
  const pending = inbox?.byStatus?.new > 0 || inbox?.byStatus?.in_progress > 0 || casesNow?.pending > 0;
  const steps = [];
  const priority = pending ? '受信内容を確認' :
    casesNow?.valid > 0 ? '相談を生んだ経路を比較' :
    !inbox || !casesNow ? '相談の集計を確認' :
    !current || !Number.isFinite(form) ? '計測を確認' :
    form > 0 ? 'フォームから受付までを照合' : '相談につながる入口を確認';
  if (!inbox || !casesNow) steps.push('未取得の受信・相談台帳の接続を確認し、受付を集計できてから成果を判断します。');
  if (pending) {
    steps.push('新着の連絡と判定保留の相談を確認し、相談を知ったきっかけを台帳に残します。');
  } else if (!current || !Number.isFinite(form)) {
    steps.push('計測設定と取得日を確認し、フォームのクリックを計測できる状態にします。');
  } else if (form > 0 && inbox?.received === 0) {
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
      <div><dt>${detail('destinations','リンクの反応')}</dt><dd>相談ページへ ${count(toContact,'クリック')}（計測${count(current?.click_destination_days,'日')}）、フォームへ ${count(form,'クリック')}。フォームの計測は${count(current?.form_referral_days,'日')}。</dd></div>
      <div><dt>${detail('contacts','問い合わせ')}・${detail('people','顧客')}</dt><dd>昨日までの7日間に受信 ${count(inbox?.received,'件')}。登録者の累計 ${count(inbox?.totalPeople,'人')}。
        ${casesNow ? escape(cases.windows.current.start)+'〜'+escape(cases.windows.current.end)+'の' : ''}登録済み相談 ${count(casesNow?.registered,'件')}、有効相談 ${count(casesNow?.valid,'件')}。</dd></div>
      <div><dt>${detail('search','通常検索・SEO')}</dt><dd>${status}${search ? searchEvidence(seo) : 'Search Console 未接続。'}</dd></div>
      <div><dt>${detail('aio','AI検索・引用')}</dt><dd>Googleの生成AI面：${search ? searchEvidence(scopes.generativeAi,true) : '未接続。'} BingのAI回答での引用は${count(citations,'件')}。</dd></div>
    </dl>
    <p class="muted">クリックは送信前の操作です。受信・相談・顧客は別の集計で、同じ人の行動とは限りません。検索登録、検索表示、AIの引用も別の指標です。</p>
    <h3>次に確かめること｜${priority}</h3><ol class="fact-points">${steps.map(line=>'<li>'+line+'</li>').join('')}</ol></section>`;
}
