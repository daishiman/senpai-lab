import { escape, number } from './charts.mjs';

const array = value => Array.isArray(value) ? value : [];
const pagePath = value => {
  if (typeof value !== 'string') return '';
  try {
    const url = new URL(value, 'https://senpai-lab.com');
    if (url.hostname === 'docs.google.com' && url.pathname.startsWith('/forms/')) return 'google-form';
    if (url.hostname !== 'senpai-lab.com') return '';
    return url.pathname === '/' ? '/' : url.pathname.replace(/\/$/, '') + '/';
  } catch { return ''; }
};

function clickCounts(scope) {
  const counts = new Map();
  for (const row of array(scope?.current?.click_destinations)) {
    const from = pagePath(row.source ?? row.path ?? row.page ?? row.page_path);
    const to = pagePath(row.destination ?? row.destination_path ?? row.target);
    const clicks = row.clicks ?? row.count ?? row.events ?? row.event_count;
    if (!from || !to || !Number.isFinite(clicks)) continue;
    const key = JSON.stringify([from, to]);
    counts.set(key, (counts.get(key) ?? 0) + clicks);
  }
  return counts;
}

export function renderContentJourney(graph, scope) {
  if (graph?.version !== 1 || !Array.isArray(graph.nodes) || !Array.isArray(graph.edges)) {
    return '<section><h2>情報のつながり</h2><p class="notice">現在の公開版の情報を取得できません。公開ビルドの状態をご確認ください。</p></section>';
  }
  const nodes = graph.nodes.filter(node => node?.path === 'google-form' || /^\/(?:[a-z0-9-]+\/)*$/.test(node?.path ?? ''));
  const byPath = new Map(nodes.map(node => [node.path, node]));
  const edges = graph.edges.filter(edge => byPath.has(edge?.from) && byPath.has(edge?.to));
  const counts = clickCounts(scope);
  const measuredDays = scope?.current?.click_destination_days ?? 0;
  const pages = nodes.filter(node => node.path !== 'google-form');
  const accessible = pages.filter(node => node.path === '/contact/' || edges.some(edge => edge.from === node.path && edge.to === '/contact/')).length;
  const stageOrder = ['入口','知る・学ぶ','活動・信頼を確認する','支援を検討する','疑問・条件を確認する','無料相談'];
  const stages = [...new Set([...stageOrder, ...pages.map(node => node.stage)])].filter(stage => pages.some(node => node.stage === stage));
  const timestamp = new Date(graph.builtAt);
  const builtAt = Number.isNaN(timestamp.valueOf()) ? '不明' : timestamp.toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' });
  const clusterData = array(graph.searchIntents?.clusters);
  const names = {
    high: '優先度 高', medium: '優先度 中', low: '優先度 低',
  };
  const clusterSection = clusterData.length ? `<section><h2>検索意図と入口ページ</h2><p class="muted">${escape(graph.searchIntents.source ?? '')}　更新 ${escape(graph.searchIntents.updatedOn ?? '')}</p>${
    clusterData.map(cluster => `<details class="more"><summary>${escape(cluster.intent)}　${escape(cluster.focus ? '重点' : names[cluster.priority] ?? '')}</summary>
      ${cluster.focus ? `<p><strong>伝えること</strong>　${escape(cluster.focus.goal)}</p>` : ''}
      <p><strong>検索候補</strong>　${array(cluster.queries).map(escape).join('、')}</p>
      <p><strong>入口</strong>　${byPath.has(cluster.primaryPath) ? `<a href="${escape(cluster.primaryPath)}">${escape(byPath.get(cluster.primaryPath).title)}</a>` : '未設定'}</p>
      <p><strong>関連ページ</strong>　${array(cluster.relatedPaths).filter(path => byPath.has(path)).map(path => `<a href="${escape(path)}">${escape(byPath.get(path).title)}</a>`).join(' ／ ')}</p>
      <p><strong>次の行動</strong>　${escape(cluster.nextAction ?? '')}</p></details>`).join('')
  }</section>` : '';
  const pageList = stages.map(stage => `<section><h2>${escape(stage)}</h2><div class="journey-pages">${pages.filter(node => node.stage === stage).map(node => {
    const direct = edges.filter(edge => edge.from === node.path);
    const contextual = direct.filter(edge => edge.location === '本文' || edge.to === '/contact/');
    const ordered = [...new Set(contextual.map(edge => edge.to))].map(to => contextual.find(edge => edge.to === to));
    return `<details class="journey-page more"><summary>${escape(node.title)} <small>（${ordered.length}件の導線）</small></summary>
      <p><a href="${escape(node.path)}">公開ページを開く</a> <small>${escape(node.path)}</small></p>
      <ul class="journey-edges">${ordered.map(edge => {
        const target = byPath.get(edge.to);
        const value = counts.get(JSON.stringify([node.path, edge.to]));
        const clicks = value == null ? (measuredDays === 7 ? '記録なし' : '未確認') : `${number(value)}件`;
        const title = escape(target.title);
        const destination = edge.to === 'google-form' ? title : `<a href="${escape(edge.to)}">${title}</a>`;
        return `<li><small>${escape(edge.relation)}</small><div>${destination}</div><span class="muted">直近7日クリック ${clicks}</span></li>`;
      }).join('')}</ul></details>`;
  }).join('')}</div></section>`).join('');
  return `<section><h2>情報のつながりと無料相談への導線</h2><p class="muted">公開ビルドごとに、実際のHTML・検索意図データから自動更新します。最終生成 ${escape(builtAt)}</p>
    <div class="metrics"><div class="metric"><span>公開ページ</span><strong>${number(pages.length)}</strong></div><div class="metric"><span>無料相談に進めるページ</span><strong>${number(accessible)}/${number(pages.length)}</strong></div><div class="metric"><span>本文のつながり</span><strong>${number(edges.filter(edge => edge.location === '本文').length)}</strong></div></div>
    <p>直近7日間の遷移先計測 ${number(measuredDays)}/7日。ページを開くと次の情報と実際のクリック数を確認できます。</p>
    <p>記事から次の記事や支援へ進むクリック、支援から無料相談へのクリックを確認し、閲覧が多くても次へ進めていないページの関連リンク・案内文を見直します。</p>
    <p><a href="/admin/analytics/?view=destinations">クリック先の詳しい計測を見る</a></p></section>${clusterSection}${pageList}`;
}
