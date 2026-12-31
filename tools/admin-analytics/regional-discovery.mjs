import { dataTable, escape, number } from './charts.mjs';
import { block, fold } from './discovery-summary.mjs';
import { outcomes, providers, todayInJapan } from './regional-checks.mjs';
import { places, cities, focus, county } from './hyogo-areas.mjs';

const fullCity = new RegExp(county + '\\s*(' + cities.join('|') + ')','g');
const areaColumns = places.map((_, index) => index + 1);
const labels = Object.fromEntries(outcomes);

export function regionComparison(terms, days) {
  const map = new Map();
  for (const word of terms) {
    if (!word.topic || !places.includes(word.area)) continue;
    if (!map.has(word.topic)) map.set(word.topic, new Map());
    const region = map.get(word.topic);
    if (!region.has(word.area)) region.set(word.area, []);
    region.get(word.area).push(word);
  }
  if (!map.size) return '';
  function cell(group) {
    if (!days) return '集計待ち';
    const visible = group.filter(row => row.views);
    if (!visible.length) return '表示未確認';
    const views = visible.reduce((sum, row) => sum + row.views, 0);
    const clicks = visible.reduce((sum, row) => sum + row.clicks, 0);
    const complete = visible.every(row => row.ranking?.impressions === row.views && Number.isFinite(row.ranking.position));
    const weighted = complete ? visible.reduce((acc, row) => acc + row.views * row.ranking.position, 0) / views : null;
    return [weighted === null ? '順位未取得' : weighted.toFixed(1) + '位', number(views) + '回表示', number(clicks) + 'クリック'].join('・');
  }
  const rows = [...map].map(([topic, byPlace]) => [topic, ...places.map(place => cell(byPlace.get(place) ?? []))]);
  return `<div id="regional-keywords"><h4>同じ検索語で地域を比較</h4>
    <p class="muted">毎朝、Search Console APIから取得した実績を確認します。${focus}を最優先に、${county}と重点${cities.length}市を比較します。</p>
    <p class="muted">地域名に続く語をそろえた${rows.length}組。平均掲載順位・表示回数・クリック数の順です。順位がわからないときは、表示回数とクリック数だけで比較できます。県名・市名の末尾に「県」「市」を付けた語も合算します。</p>
    ${dataTable(['地域名の後の語', ...places], rows, { caption:'同じ語の地域別平均掲載順位と表示・クリック', text:areaColumns, stacked:true })}
    <p><a href="?view=aio#ai-regions">同じテーマでAIからの引用を比べる →</a></p></div>`;
}

// 公式の根拠語は利用者の質問全文と異なる。市名・県名を含む報告行数だけを見せる。
export function groundingAreas(report) {
  const official = report.grounding_queries;
  if (!Array.isArray(official) || !official.length) return '';
  const buckets = new Map([...places,'複数地域','そのほか'].map(key => [key, []]));
  for (const item of official) {
    if (typeof item.label !== 'string' || !Number.isSafeInteger(item.citations) || item.citations < 0) continue;
    const words = item.label.replaceAll(fullCity, '$1');
    const region = places.filter(name => words.includes(name));
    const group = !region.length ? 'そのほか' : region.length === 1 ? region[0] : '複数地域';
    buckets.get(group).push(item);
  }
  const rows = [...buckets].filter(([name, items]) => items.length || places.includes(name)).map(([name, items]) =>
    [name, items.length || '報告行なし', items.length ? number(items.reduce((total, item) => total + item.citations, 0)) : '—']);
  return `<h4>AIの根拠となった検索語を地域ごとに確認</h4>
    ${dataTable(['語に含まれる地域名', '取得語数','取得行の引用数合計'],rows, {caption: 'BingのAI引用に使われた検索語と引用数'})}
    <p class="muted">Microsoftの公式集計に含まれる語が対象です。質問全文や特定のAIの回答件数とは異なります。</p>`;
}

function pastComparison(sample) {
  const counts = [...providers].filter(([key]) => sample.providers[key]).map(([key,name]) => {
    const values = sample.providers[key];
    const tally = state => values.filter(value => value === state).length;
    const known = values.length - tally('unclear');
    return [name, known ? tally('cited') + ' / ' + known : '判定不能', tally('linked'), tally('named'), tally('absent'), tally('unclear')];
  });
  return `<h4>同じ日時・質問での媒体別の引用</h4>
    <p class="muted">${escape(sample.date)} ${number(sample.slot)}時の非指名質問。5媒体で回答がそろった${number(sample.questions)}問を比較しました。対象には地域名を含まない質問もあります。</p>
    ${dataTable(['媒体','公式引用 / 判定可能','リンクのみ','社名のみ','掲載なし','判定不能'],counts,{caption:'同じ日時と質問でのAI別の公式サイト引用実績',text:[1]})}`;
}

function citationPlan(prompts) {
  const gaps = prompts.filter(row => row.results['grok-web']?.state === 'cited');
  const examples = gaps.map(row => {
    const grok = row.results['grok-web'];
    const missing = [...providers].filter(([key]) => {
      const result = row.results[key];
      return result && result.date === grok.date && result.slot === grok.slot && ['named','absent'].includes(result.state);
    }).map(([,title]) => title);
    if (!missing.length) return null;
    return [row.region + ' ' + row.topic, grok.cited_path || '公式サイト', missing.join('・'), row.path];
  }).filter(Boolean).slice(0, 5);
  if (!examples.length) return '';
  return `<h4>Grokで引用があり、ほかのAIで差があった質問</h4>
    <p>同じ日時と質問で公式サイトの引用に差が出た例です。引用されなかった理由は、この記録だけでは特定できません。</p>
    ${dataTable(['質問のテーマ','Grokの引用先','社名のみ・掲載なしの媒体','確認する公式ページ'], examples,
      {caption:'公式サイトの情報を見直す質問の例', text:[1,2,3], stacked:true})}
    <p>公式ページを開き、どの地域の誰に、何をどこまで支援したかと、根拠となる事例を一緒に確認できるか点検します。ページの変更後は、同じ条件で質問を確かめ直します。</p>`;
}

function showChecks(results) {
  const entries = [...providers].flatMap(([key,name]) => {
    const row = results[key];
    if (!row) return [];
    const path = row.cited_path ? ' ' + row.cited_path : '';
    const named = row.mentioned && ['linked','unclear'].includes(row.state) ? '・社名あり' : '';
    const date = row.checked_on ?? row.date + ' ' + row.slot + '時';
    return [`${name}　${labels[row.outcome ?? row.state]}${named}${path}（${date}）`];
  });
  return entries.length ? entries.map(text => `<li>${escape(text)}</li>`).join('') : '<li>未確認</li>';
}

function entryForm(row, saved) {
  const options = values => [...values].map(([key,text]) => `<option value="${escape(key)}">${escape(text)}</option>`).join('');
  const day = todayInJapan();
  return `<div id="ai-check" class="ai-entry"><h4>${escape(row.region)}　${escape(row.topic)}</h4>
    <p class="ai-prompt" tabindex="0">${escape(row.question)}</p>
    <p><a href="${escape(row.path)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">回答の根拠を確認する公式ページを開く ↗</a></p>
    <p class="muted">上の質問を各AIの新規チャットで同じ条件で確認します。公式サイトが回答の根拠として明記されたときだけ「引用」を選びます。取得できない場合は未確認のまま残します。</p>
    <ul>${showChecks(saved)}</ul>
    <form method="post" action="?view=aio">
      <input type="hidden" name="prompt" value="${escape(row.id)}">
      <label>確認日（日本時間）<input type="date" min="2026-12-26" max="${day}" value="${day}" required name="checked_on"></label>
      <label>AI<select name="provider" required><option value="">選択してください</option>${options(providers)}</select></label>
      <label>確認した結果<select name="outcome" required><option value="">選択してください</option>${options(outcomes)}</select></label>
      <label>引用・リンクがあった場合の公式ページのURL<input type="url" name="page" autocomplete="off" placeholder="https://senpai-lab.com/"></label>
      <button class="ai-record" type="submit">結果を保存</button>
    </form>
    <p class="muted">同じ日・質問・AIの記録は訂正できます。回答本文や個人情報は保存しません。</p></div>`;
}

// 一つの回答に「リンク」と「引用」を重ねない。未確認の媒体は分母から外す。
function comparisonMatrix(prompts, saved) {
  const topics = new Map();
  for (const prompt of prompts) {
    if (!topics.has(prompt.topic)) topics.set(prompt.topic, {});
    topics.get(prompt.topic)[prompt.region] = prompt;
  }
  function cell(row) {
    if (!row) return '質問未登録';
    const checked = Object.values(saved.get(row.id));
    const history = Object.values(row.results);
    const confirmed = checked.length
      ? checked.filter(value => value.outcome !== 'unclear')
      : history.filter(value => value.state !== 'unclear');
    if (!confirmed.length) return checked.length || history.length ? '引用未判定' : '未確認';
    const cited = confirmed.filter(entry => (entry.outcome ?? entry.state) === 'cited');
    return (checked.length ? '手動 ' : '過去 ') + cited.length + ' / ' + confirmed.length + '媒体';
  }
  const rows = [...topics].map(([topic, index]) => [topic, ...places.map(place => cell(index[place]))]);
  return fold(`テーマ別に${places.length}地域の引用を比較する`, `<p>公式サイトを引用した媒体数を、判定できた媒体数で割っています。手動記録がある質問は手動分を表示します。確認日とAI名は地域別の一覧にあります。</p>
    ${dataTable(['テーマ', ...places], rows, { caption:'同じ質問で引用を確認した媒体数', text:areaColumns, stacked:true })}`);
}

function manualComparison(prompts, saved) {
  const rows = [];
  for (const [key, name] of providers) {
    const regions = places.map(place => prompts.filter(row => row.region === place)
      .map(row => saved.get(row.id)[key]).filter(Boolean));
    const all = regions.flat();
    if (!all.length) continue;
    const counts = regions.map(answers => {
      const eligible = answers.filter(row => row.outcome !== 'unclear');
      return eligible.length ? eligible.filter(row => row.outcome === 'cited').length + ' / ' + eligible.length : '未確認';
    });
    rows.push([name, ...counts, all.map(row => row.checked_on).sort().at(-1)]);
  }
  return !rows.length ? '' : `<h4>手動で調べたAIごとの引用</h4>
    ${dataTable(['AI',...places,'最終確認日'], rows, { text:[...areaColumns,places.length + 1], stacked:true, caption:'手動で確認した公式サイトの引用数と判定可能な回答数' })}`;
}

export function latestChecks(prompts, checks) {
  const saved = new Map(prompts.map(row => [row.id, {}]));
  for (const item of checks ?? []) {
    if (providers.has(item.provider) && outcomes.has(item.outcome) && saved.has(item.prompt_id)) {
      const byAI = saved.get(item.prompt_id);
      if (!byAI[item.provider] || byAI[item.provider].checked_on < item.checked_on) byAI[item.provider] = item;
    }
  }
  return saved;
}

export function regionalAnswers(report, params, checks, saved = latestChecks(report?.prompts ?? [], checks)) {
  if (!report?.prompts?.length) return null;
  const { prompts, comparison, other, archive_end } = report;
  const picked = prompts.find(row => row.id === params.get('ask'));
  const checking = checks == null ? '<p class="notice">手動記録を読み込めません。過去の観測だけを表示します。</p>'
    : picked ? entryForm(picked, saved.get(picked.id)) : '';
  const summary = [];
  const sections = places.filter(place => prompts.some(row => row.region === place)).map(place => {
    const group = prompts.filter(row => row.region === place);
    const manual = group.flatMap(row => Object.values(saved.get(row.id)));
    const known = group.filter(row => Object.values(row.results).some(value => value.state !== 'unclear'));
    const cited = known.filter(row => Object.values(row.results).some(answer => answer.state === 'cited'));
    const count = outcome => manual.filter(row => row.outcome === outcome).length;
    const confirmed = manual.length - count('unclear');
    summary.push([place, group.length, group.filter(row => Object.keys(saved.get(row.id)).length).length,
      confirmed ? count('cited') + ' / ' + confirmed : '未確認', known.length ? cited.length + ' / ' + known.length : '未確認']);
    const cards = group.map(row => {
      const recent = saved.get(row.id);
      const edit = checks == null ? '' : `<a href="?view=aio&amp;ask=${escape(row.id)}#ai-check">回答を記録</a>`;
      return `<li><div><strong>${escape(row.topic)}</strong>${edit}</div><p>${escape(row.question)}</p>
        <small>手動確認</small><ul>${showChecks(recent)}</ul>
        ${Object.keys(row.results).length ? `<small>自動確認時の回答</small><ul>${showChecks(row.results)}</ul>` : ''}</li>`;
    });
    return fold(`${place}の質問と引用先　${group.length}問`, `<ul class="ai-prompts">${cards.join('')}</ul>`);
  });
  const archive = (comparison?.questions ? pastComparison(comparison) : '') + citationPlan(prompts);
  const previous = !other?.length ? '' : fold('言い回しが異なる過去の質問', other.map(row =>
    `<h4>${escape(row.region)}　${escape(row.question)}</h4><ul>${showChecks(row.results)}</ul>`).join(''));
  return block('ai-regions',`${places[0]}を最優先に${county}と重点${cities.length}市のAI引用を比較`, `
    <p>Googleの生成AI面はページ単位の実績です。質問ごとの引用は手動で確認した結果を記録します。</p>
    <p>地域だけを替えた${new Set(prompts.map(row => row.topic)).size}通りの質問を、媒体別に比べられます。地域は質問文に含まれる地名です。</p>
    ${params.get('saved') === 'yes' && picked && Object.keys(saved.get(picked.id)).length ? '<p role="status">確認結果を保存しました。</p>' : ''}
    ${checking}
    ${dataTable(['地域','対象質問','手動確認済みの質問','手動の引用 / 判定可能回答','参考・引用あり / 判定できた質問'],summary,
      {caption:'地域別のAI質問と公式サイトの引用',text:[3,4]})}
    <p class="muted">手動確認は同じ質問・媒体ごとに最新の回答を使用します。参考欄は${escape(archive_end)}までの7日間に同一の質問文で引用を判定できた質問のうち、1媒体以上で公式引用があった件数です。未取得分を「掲載なし」に含めません。</p>
    <h4 id="ai-same">同じ質問でAI別に比べる</h4>
    ${manualComparison(prompts, saved)}
    ${comparisonMatrix(prompts,saved)}
    <h4>同じテーマで引用先を調べる</h4>
    <p>地域ごとに質問を開き、回答を確認したら「回答を記録」を押してください。媒体ごとに、社名の記載と公式サイトの引用を区別できます。</p>
    ${sections.join('')}${previous}
    <p><a href="?view=search#regional-keywords">地域別のGoogle検索実績を見る →</a></p>
    ${archive ? fold('同じ日時の回答と引用先を確認する（参考）', archive) : ''}`);
}

export const regionalStyles = `
.ai-entry{padding:1rem;border:1px solid var(--border);border-radius:12px;background:var(--alt)}
.ai-entry form{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,15rem),1fr));gap:.75rem;align-items:end}
.ai-entry label{display:grid;gap:.3rem;min-width:0;font-size:.875rem}
.ai-entry :is(input,select,button){font:inherit;min-width:0;width:100%;min-height:44px;border:1px solid var(--border);border-radius:6px;padding:.5rem;color:var(--ink);background:var(--surface)}
.ai-entry .ai-record{cursor:pointer;color:white;background:var(--accent);font-weight:700}
.ai-prompt{user-select:all}
.ai-prompts{list-style:none;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,20rem),1fr));gap:.8rem}
.ai-prompts>li{padding:1rem;border:1px solid var(--border);border-radius:10px;overflow-wrap:anywhere;min-width:0}
.ai-prompts li>div{display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;gap:5px}
.ai-prompts a{min-height:44px;display:inline-flex;align-items:center}
.ai-prompts p{margin:.4rem 0}.ai-prompts ul{padding-left:1.15rem;font-size:.9rem;margin:0 0 .5rem}
.ai-prompts small{color:var(--muted)}
`;
