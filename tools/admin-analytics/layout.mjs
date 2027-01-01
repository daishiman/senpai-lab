// 管理者画面の骨格。本文と statusHtml は親が組み立てたHTMLをそのまま入れる。
// それ以外はすべてエスケープする。画面遷移はリンクで行う。表の並べ替えは固定の共通処理が担う。
import { escape } from './charts.mjs';
import { reviewBadge } from './review-panel.mjs';
import theme from '../../site/src/data/theme.json' with { type: 'json' };
import site from '../../site/src/data/site.json' with { type: 'json' };

const GROUPS = ['今日と施策', '推移と増減', '検索とクリック', '閲覧と相談', '記事と稼働'];

export const ADMIN_PAGES = [
  {
    id: 'overview',
    label: '今日の要点',
    group: '今日と施策',
    title: '今日の要点',
    description: '直近7日の成果と、次に取り組む改善候補',
  },
  {
    id: 'actions',
    label: '次の施策',
    group: '今日と施策',
    title: '次の施策',
    description: '実績に基づく優先順位と次の行動',
  },
  {
    id: 'trend',
    label: '過去の推移',
    group: '推移と増減',
    title: '過去の推移',
    description: '指標・期間ごとの増減',
  },
  {
    id: 'traffic',
    label: '閲覧の増減',
    group: '推移と増減',
    title: '閲覧の増減',
    description: 'ページ別・流入元別の閲覧数の変化',
  },
  {
    id: 'reach',
    label: '認知と相談',
    group: '推移と増減',
    title: '認知と相談',
    description: 'サイトを知ったきっかけと有効相談の経路',
  },
  {
    id: 'destinations',
    label: 'クリック先',
    group: '検索とクリック',
    title: 'クリック先',
    description: 'クリック元のページ、選んだリンク、移動先',
  },
  {
    id: 'search',
    label: '検索',
    group: '検索とクリック',
    title: '検索',
    description: '自社サイトが載った検索語と順位、訪問数、登録状況、他社の掲載内容',
  },
  {
    id: 'aio',
    label: 'AI引用',
    group: '検索とクリック',
    title: 'AI引用',
    description: '自社の掲載・引用と説明の正確さ、改善の手がかり',
  },
  {
    id: 'audience',
    label: '訪問者の傾向',
    group: '閲覧と相談',
    title: '訪問者の傾向',
    description: '地域・時間帯・端末・ブラウザ別の訪問と、流入元・入口ページ',
  },
  {
    id: 'estimates',
    label: '試算履歴',
    group: '閲覧と相談',
    title: '試算履歴',
    description: '期限を設けずに保存した試算を、全期間または月別に確認できます。集計で短縮したい作業を選ぶと、該当する試算と困りごとを確認できます。',
  },
  {
    id: 'contacts',
    label: '問い合わせ',
    group: '閲覧と相談',
    title: '問い合わせ',
    description: 'LINE・Googleフォームの受信内容と対応状況',
  },
  {
    id: 'people',
    label: '顧客',
    group: '閲覧と相談',
    title: '顧客',
    description: '一人ひとりの連絡先と相談履歴',
  },
  {
    id: 'essence',
    label: '記事と本質',
    group: '記事と稼働',
    title: '記事と本質',
    description: 'サイトの発信内容と週次記事の記録',
  },
  {
    id: 'journey',
    label: '情報のつながり',
    group: '記事と稼働',
    title: '情報のつながり',
    description: '検索から関連情報、支援内容、無料相談までの流れ',
  },
  {
    id: 'youtube',
    label: 'YouTube収録',
    group: '記事と稼働',
    title: 'YouTube収録',
    description: '業種・職種・課題・所要時間で台本を検索。収録状況と実測値を記録できます。',
  },
  {
    id: 'improvements',
    label: '改善の記録',
    group: '記事と稼働',
    title: '改善の記録',
    description: '施策の反映状況と実施後の効果',
  },
  {
    id: 'system',
    label: '稼働状況',
    group: '記事と稼働',
    title: '稼働状況',
    description: 'データ収集・同期の状況とデータベースの状態',
  },
];

const html = value => typeof value === 'string' ? value : '';

function navigation(view, mobile = false, counts = {}, sections = ADMIN_PAGES) {
  return GROUPS.map(group => {
    const pages = sections.filter(page => page.group === group);
    if (!pages.length) return ''
    const links = pages.map(page => {
      const currentAttr = page.id === view ? ' aria-current="page"' : '';
      return `<li><a href="/admin/analytics/?view=${page.id}"${currentAttr}>${escape(page.label)}${reviewBadge(counts[page.id])}</a></li>`;
    }).join('');
    const groupCount = pages.reduce((total, page) => total + (counts[page.id] ?? 0), 0);
    return mobile ? `<details class="admin-group"><summary>${escape(group)}${reviewBadge(groupCount)}</summary><ul>${links}</ul></details>` : `<div class="admin-group"><p class="group-name">${escape(group)}</p><ul>${links}</ul></div>`;
  }).join('');
}

export function renderAdminShell({ view, heading, description, updatedLabel, modeHtml, statusHtml, body, emailLogin = false, reviews = null, sections = ADMIN_PAGES } = {}) {
  const counts = reviews?.counts ?? {};
  const total = Object.values(counts).reduce((sum, count) => sum + count, 0);
  const current = sections.find(page => page.id === view);
  const title = escape(heading || current?.title || 'アクセス分析');
  const lead = escape(description || current?.description || '');
  const updated = updatedLabel ? `<p class="admin-updated">最終同期 ${escape(updatedLabel)}</p>` : '';
  const kicker = current ? `<p class="admin-kicker">${escape(current.group)}</p>` : '';
  // 「HPへ戻る」は見た目でブランドの隣（狭い画面）または直下（広い画面）にあるため、
  // フォーカスの順序もブランドの次、メニューの前に置く。
  return `<div class="admin-shell"><a class="admin-skip" href="#admin-content">本文へ</a><aside class="admin-sidebar"><p class="admin-brand"><a href="/admin/analytics/?view=overview">${escape(site.brand)}</a><span>管理者画面</span></p><p class="admin-side-foot"><a href="/">HPへ戻る</a>${emailLogin ? '<br><a href="/admin/login/?logout=1">ログアウト</a>' : ''}</p><nav class="admin-nav-wide" aria-label="管理ページ">${navigation(view, false, counts, sections)}</nav><details class="admin-mobile-menu"><summary>管理メニュー <span>${escape(current?.label ?? '今日の要点')}</span>${reviewBadge(total)}</summary><nav aria-label="管理ページ">${navigation(view, true, counts, sections)}</nav></details></aside><div class="admin-workspace"><header class="admin-header">${kicker}<h1>${title}</h1>${lead ? `<p class="admin-lead">${lead}</p>` : ''}${updated || modeHtml ? `<div class="admin-meta">${updated}${html(modeHtml)}</div>` : ''}${html(statusHtml)}${reviews?.unavailable?.length ? '<p class="muted" role="status">一部の確認状態を取得できません。</p>' : ''}${reviews?.invalid ? `<p class="muted" role="status">確認対象の形式エラー ${reviews.invalid}件。取得できた項目を表示しています。</p>` : ''}${reviews?.syncFailed ? '<p class="muted" role="status">確認待ちの新規保存に失敗しました。既存の確認待ちを表示しています。</p>' : ''}</header><main id="admin-content" class="view-${escape(current?.id ?? 'overview')}">${html(body)}</main></div></div>`;
}

export const adminLayoutStyles = `
.admin-shell{
  --page:${theme.page};--surface:${theme.surface};--alt:${theme.surfaceAlt};--ink:${theme.text};--muted:${theme.muted};
  --accent:${theme.accent};--accent-hover:${theme.accentHover};--on-accent:${theme.accentText};--border:${theme.border};
  --warning:${theme.warning};--danger:${theme.danger};
  color-scheme:light;background:var(--page);color:var(--ink);
  font-family:system-ui,-apple-system,"Hiragino Sans",Meiryo,sans-serif;
  font-size:16px;line-height:1.6;min-height:100vh;position:relative
}
.admin-shell *,.admin-shell *::before,.admin-shell *::after{box-sizing:border-box}
.admin-skip{
  position:absolute;left:12px;top:12px;width:1px;height:1px;overflow:hidden;
  clip-path:inset(50%);white-space:nowrap;background:var(--surface);color:var(--ink);
  z-index:3
}
.admin-skip:focus{
  width:auto;height:auto;clip-path:none;padding:8px 12px;border:2px solid var(--accent);border-radius:10px
}
.admin-shell a{color:var(--accent);text-underline-offset:.2em}
.admin-shell a:hover{color:var(--accent-hover)}
.admin-shell a:focus-visible,.admin-shell summary:focus-visible{
  outline:3px solid var(--accent);outline-offset:3px
}
.admin-nav-wide{display:none}.admin-mobile-menu{display:block}.admin-mobile-menu>summary{min-height:44px;display:flex;justify-content:space-between;align-items:center;gap:8px;font-weight:700;padding:8px 12px;border:1px solid var(--border);border-radius:7px;cursor:pointer}.admin-mobile-menu>summary::after{content:"＋";font-weight:500}.admin-mobile-menu[open]>summary::after{content:"−"}.admin-mobile-menu>summary span{margin-left:auto;font-size:14px;color:var(--muted);font-weight:500}
.admin-sidebar{
  background:var(--surface);border-bottom:1px solid var(--border);
  padding:12px max(16px,env(safe-area-inset-right)) 16px max(16px,env(safe-area-inset-left))
}
.admin-brand{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px;margin:0 0 8px}
.admin-brand a{font-weight:700;text-decoration:none;min-height:44px;display:inline-flex;align-items:center}
.admin-brand span{color:var(--muted);font-size:.875rem}
.admin-group{border-top:1px solid var(--border)}
.admin-group > summary{
  display:flex;align-items:center;min-height:44px;padding:8px 4px;font-weight:700;cursor:pointer
}
.admin-group > summary:focus-visible{outline-offset:2px}
.admin-group ul{list-style:none;margin:0;padding:0 0 8px}
.admin-group a{
  display:flex;align-items:center;min-height:44px;padding:8px 12px;border-radius:10px;
  color:var(--ink);text-decoration:none;text-underline-offset:.2em
}
.admin-group a:hover{text-decoration:underline;background:var(--alt)}
.admin-group a[aria-current="page"]{
  background:var(--alt);font-weight:700;text-decoration:none;box-shadow:inset 4px 0 0 var(--accent)
}
.admin-side-foot{margin:-4px 0 8px}
.admin-side-foot a{display:inline-flex;align-items:center;min-height:44px}
.admin-shell [tabindex="0"]:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.admin-workspace{min-width:0}
.admin-header,.admin-workspace main{
  max-width:1240px;margin-inline:auto;
  padding:16px max(16px,env(safe-area-inset-right)) 8px max(16px,env(safe-area-inset-left))
}
.admin-workspace main{padding-top:0;padding-bottom:max(28px,env(safe-area-inset-bottom))}
.admin-header{border-bottom:0;padding-bottom:16px}
.admin-kicker{margin:0 0 2px;color:var(--muted);font-size:.8125rem;font-weight:650}
.admin-header h1{margin:0;font-size:clamp(1.55rem,2.3vw,2rem);line-height:1.35;font-weight:750}
.admin-lead{max-width:55rem;margin:4px 0 0;color:var(--muted);font-size:.9375rem}
.admin-meta{display:flex;align-items:center;gap:4px 16px;flex-wrap:wrap;margin-top:8px}
.admin-updated{margin:0;color:var(--muted);font-size:.8125rem;font-variant-numeric:tabular-nums}
.admin-header .notice{font-size:.875rem;margin:8px 0 0}
.admin-workspace :where(.num,.tile-value,.metric strong,.delta,.bar-value){font-variant-numeric:tabular-nums lining-nums}
.admin-workspace :where(h2,h3,h4,h5){line-height:1.4;font-weight:700}
.admin-workspace h2{font-size:1.25rem;margin:0 0 .6rem}.admin-workspace section section{margin:16px 0}.admin-workspace main>section{margin:0;padding:20px 0 24px;border:0;border-top:1px solid var(--border);border-radius:0;min-width:0}
.admin-workspace h3{font-size:1.25rem;margin:1rem 0 .45rem}
.admin-workspace h4{font-size:1.125rem;margin:.8rem 0 .4rem}
.admin-workspace h5{font-size:.9375rem;margin:.75rem 0 .35rem}
.admin-workspace p.muted,.admin-workspace .data-empty{font-size:.875rem;color:var(--muted);line-height:1.6}
.admin-workspace .table-wrap table{font-size:.875rem}
.admin-workspace .table-wrap th,.admin-workspace .table-wrap td{padding:.65rem .65rem;vertical-align:top}
.admin-workspace .table-wrap thead th{font-size:.8125rem;line-height:1.45;color:var(--muted);font-weight:700}
.admin-workspace .table-wrap tbody .num{font-size:.9375rem;font-weight:600;color:var(--ink)}
.admin-workspace .more>summary{font-size:.9375rem;min-height:40px;padding-block:8px}
.admin-workspace :where(img,svg,table){max-width:100%}
@media (min-width:960px){
  .admin-shell{display:grid;grid-template-columns:14.5rem minmax(0,1fr);align-items:start}
  .admin-sidebar{
    position:sticky;top:0;max-height:100vh;overflow:auto;border-bottom:0;border-right:1px solid var(--border);
    min-height:100vh
  }
  .admin-header,.admin-workspace main{padding-left:clamp(20px,3vw,32px);padding-right:clamp(20px,3vw,32px)}
  .admin-nav-wide{display:block}.admin-mobile-menu{display:none}.admin-group > ul{display:grid;padding-bottom:5px}.group-name{font-size:12px;font-weight:700;color:var(--muted);margin:8px 4px 2px}.admin-group a{min-height:34px;padding:5px 10px;font-size:15px}
  .admin-group > summary{min-height:32px;padding-top:12px;color:var(--muted);font-size:.875rem;cursor:default}
  .admin-group > summary::-webkit-details-marker{display:none}
  .admin-group > summary::marker{content:""}
}
@media (max-width:959px){.admin-sidebar{position:relative;padding:8px 16px 12px}.admin-brand{padding-right:96px;margin:0 0 6px}.admin-brand a{min-height:38px}.admin-side-foot{position:absolute;right:16px;top:4px;margin:0}.admin-side-foot a{font-size:14px}.admin-kicker{display:none}.admin-header{padding-top:12px}.admin-header h1{font-size:1.6rem}.admin-lead{margin-top:5px}.admin-updated{margin-top:5px}.admin-header .preview-mode{margin-top:8px}.admin-header .notice{margin:8px 0 0}}
@media (forced-colors:active){
  .admin-group a[aria-current="page"]{border:2px solid CanvasText}
  .admin-skip:focus{border:2px solid CanvasText}
}
`;

// 数字・補足・操作を近づけ、本文を同じ左端から読めるようにする。
export const adminReadingStyles = `
.admin-meta :is(.local-mode,.preview-mode){display:inline-flex;align-items:center;margin:0;padding:3px 8px;border-radius:4px;font-size:.8125rem;line-height:1.5;font-weight:650}
.admin-meta .local-mode{background:var(--alt);color:var(--accent)}
.admin-meta .preview-mode{background:color-mix(in srgb,var(--warning) 8%,var(--surface));color:var(--warning);border:1px solid var(--warning)}
.admin-comparison{margin-top:8px;padding:5px 10px;background:var(--alt);border-radius:4px;font-size:.875rem;color:var(--ink)}
.admin-comparison summary{cursor:pointer;font-weight:650;padding-block:4px}
.admin-comparison p{margin:6px 0}
.operation-alert{margin:12px 0;padding:12px 14px;background:color-mix(in srgb,var(--warning) 8%,var(--surface));border-inline-start:4px solid var(--warning);border-radius:4px}
.operation-alert>strong{color:var(--warning);font-size:1rem}
.operation-alert p{margin:4px 0 0;line-height:1.6}
.operation-alert a{display:inline-flex;align-items:center;min-height:44px}
.admin-quicklinks{display:flex;align-items:center;flex-wrap:wrap;gap:4px 18px;padding:6px 0 12px;font-size:.875rem}
.admin-quicklinks a{display:inline-flex;align-items:center;min-height:32px}
.admin-workspace .panel-top{align-items:baseline;gap:4px 16px;justify-content:flex-start;margin-bottom:8px}
.admin-workspace .panel-top>a{font-size:.875rem;display:inline-flex;align-items:center;min-height:32px;overflow-wrap:anywhere}
.admin-workspace .panel-top h2{margin:0 0 4px}
.admin-workspace .tiles{gap:0;margin:10px 0 8px;border-block:1px solid var(--border);grid-template-columns:repeat(auto-fit,minmax(min(144px,100%),1fr))}
.admin-workspace .tile{min-width:0;gap:4px;padding:12px 14px 12px 0;border:0;border-radius:0;background:transparent;overflow-wrap:anywhere}
.admin-workspace .tile-label{font-size:.875rem;line-height:1.5;word-break:auto-phrase}
.admin-workspace .tile-value{font-size:clamp(1.6rem,2.3vw,2rem);font-weight:750}
.admin-workspace .tile .spark{height:24px;margin-top:2px;max-width:180px}
.admin-workspace .chart{border:0;border-radius:0;padding:10px 0}
.admin-workspace .notice{border-left:0;border-radius:4px;padding:10px 12px}
.admin-workspace .split{gap:24px}
.admin-workspace .page-summary .split{grid-template-columns:1fr;gap:0}
.admin-workspace .page-summary .split>div{padding-top:8px}
.admin-workspace .page-summary .split h3{margin:0 0 6px;font-size:1rem}
.admin-workspace .page-summary .split p{margin:0}
.admin-workspace .page-summary .split .fact-points{margin:0}
.admin-workspace .page-summary .split>div+div{margin-top:12px;padding-top:12px;border-top:1px solid var(--border)}
.page-summary .tile-label{min-height:3em}
.admin-workspace .overview-contacts{padding-block:14px 16px}
.overview-contact-counts{display:flex;flex-wrap:wrap;gap:4px 28px;margin:0 0 4px;align-items:baseline}
.overview-contact-counts>div{display:flex;align-items:baseline;gap:8px}
.overview-contact-counts dt{font-size:.875rem;color:var(--muted)}
.overview-contact-counts dd{margin:0;font-size:1.5rem;font-weight:750;line-height:1.4;font-variant-numeric:tabular-nums}
.overview-contact-counts small{font-size:.75rem;font-weight:500;margin-left:2px}
.overview-contacts>p{margin:4px 0 0}
.overview-focus .tile:first-child .tile-value{color:var(--accent)}
.overview-focus .tile-label{min-height:3em}
.overview-focus .overview-period{margin:0}
.admin-workspace .overview-focus .panel-top{margin-bottom:3px}
.overview-priority .hero{padding:14px 16px;margin-top:8px;background:var(--alt);border:0;border-radius:6px}
.overview-priority .hero-label{display:none}
.overview-priority .hero h3{margin:0 0 6px}
.overview-priority .hero .priority{background:var(--surface)}
.overview-priority .hero .next-step{background:var(--surface)}
.overview-priority .hero-reason{margin:4px 0}
.overview-priority .hero-reason p{margin:0 0 6px;font-size:.875rem}
.admin-workspace .contact-toolbar{justify-content:flex-start;margin-bottom:10px}
.admin-workspace .contact-filters{padding:10px 0;border:0;border-radius:0;border-bottom:1px solid var(--border);margin:0 0 8px}
.admin-workspace .contact-filters button{border:1px solid var(--accent);background:var(--surface);color:var(--accent)}
.admin-workspace .contact-source-settings{margin-top:4px}
.admin-workspace .contact-source-settings p{margin:0 0 8px}
.admin-workspace .contact-action>p{margin:4px 0}
.admin-workspace .contact-action>ul{margin:8px 0;display:flex;flex-wrap:wrap;gap:2px 24px;list-style:none;padding:0}
.admin-workspace .contact-action>.more{margin-top:4px}
.admin-workspace .contact-records>p.muted{margin:8px 0}
/* 同じ行の指標を共通の高さで組み、長い項目名でも数値の基準線を揃える。 */
@supports (grid-template-rows:subgrid){
  .admin-workspace .tiles>.tile,.admin-workspace .tiles>.summary-filter{display:grid;grid-row:span 4;grid-template-rows:subgrid;grid-template-columns:minmax(0,1fr);row-gap:4px}
  .admin-workspace .tiles>.summary-filter>.tile{display:grid;grid-row:1/-1;grid-template-rows:subgrid;grid-template-columns:minmax(0,1fr);row-gap:4px}
  .admin-workspace .tiles .tile-label{grid-row:1;min-height:0}
  .admin-workspace .tiles .tile-value{grid-row:2}
  .admin-workspace .tiles .delta{grid-row:3}
  .admin-workspace .tiles :is(.spark,.spark-empty){grid-row:4}
  .admin-workspace :is(.metrics,.history-kpis)>div{display:grid;grid-row:span 3;grid-template-rows:subgrid;grid-template-columns:minmax(0,1fr);row-gap:4px}
  .admin-workspace .case-tiles>.case-tile{display:grid;grid-row:span 2;grid-template-rows:subgrid;grid-template-columns:minmax(0,1fr);row-gap:4px}
  .admin-workspace .case-tiles .case-tile-label{min-height:0}
  @media(max-width:650px){
    .admin-workspace .overview-focus .tiles>.tile{grid-row:auto;grid-template-rows:auto auto auto;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);row-gap:2px}
    .admin-workspace .overview-focus .tiles .tile-label{grid-row:1/span 2}
    .admin-workspace .overview-focus .tiles .tile-value{grid-row:1}
    .admin-workspace .overview-focus .tiles .delta{grid-row:2}
    .admin-workspace .overview-focus .tiles :is(.spark,.spark-empty){grid-row:3}
  }
}
@media(min-width:1100px){.overview-focus .tiles{grid-template-columns:repeat(5,minmax(0,1fr))}}
@media(max-width:650px){
  .admin-workspace main>section{padding:16px 0 20px}
  .admin-workspace .tiles{grid-template-columns:repeat(2,minmax(0,1fr))}
  .admin-workspace .tile{padding:10px 8px 10px 0}
  .admin-workspace .overview-focus .tiles{grid-template-columns:1fr}
  .overview-focus .tile{grid-template-columns:minmax(0,1.25fr) minmax(0,1fr);gap:2px 10px;align-items:baseline;border-bottom:1px solid var(--border)}
  .overview-focus .tile:last-child{border-bottom:0}
  .overview-focus .tile-label{min-height:0;grid-column:1;grid-row:1/span 2}
  .overview-focus .tile-value{grid-column:2;grid-row:1}
  .overview-focus .tile .delta{grid-column:2;grid-row:2}
  .overview-focus .tile .spark,.overview-focus .tile .spark-empty{grid-column:2;grid-row:3}
  .overview-focus .tile .spark{height:16px}
  .overview-focus .tile .delta{font-size:.8125rem;gap:2px}
  .overview-focus .tile{padding-block:8px}
  .overview-contact-counts{gap:8px 14px}
  .overview-contact-counts>div{display:grid;gap:0;min-width:0}
  .overview-contact-counts dt{font-size:.8125rem}
  .overview-priority .hero{padding:12px}
  .overview-priority .hero-body{grid-template-columns:auto minmax(0,1fr);gap:8px}
  .overview-priority .hero .priority{min-width:42px;padding:6px}
  .overview-priority .hero .priority strong{font-size:24px}
  .admin-workspace .contact-toolbar a{font-size:.875rem;padding-inline:10px}
  .admin-workspace .contact-overview .tiles{grid-template-columns:repeat(3,minmax(0,1fr))}
  .contact-overview .tile-label{min-height:3em}
  .contact-overview .tile .delta{font-size:.75rem}
  .admin-workspace .contact-records .contact-filters{display:grid;grid-template-columns:minmax(0,1.4fr) minmax(0,1fr);gap:8px}
  .admin-workspace .contact-records .contact-filters :is(label,select,input){min-width:0;width:100%}
  /* 比較項目の多い表では、狭い画面で各行の項目名と値を同時に読めるようにする。 */
  .admin-workspace .stacked-table table,.admin-workspace .stacked-table tbody{display:block;min-width:0;width:100%}
  .admin-workspace .stacked-table thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
  .admin-workspace .stacked-table tbody tr{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px 14px;padding:12px 0;border-bottom:1px solid var(--border)}
  .admin-workspace .stacked-table tbody :is(th,td){min-width:0;border:0;padding:0;overflow-wrap:anywhere;white-space:normal;text-align:left}
  .admin-workspace .stacked-table tbody th{grid-column:1/-1;font-size:.9375rem;font-weight:700}
  .admin-workspace .stacked-table tbody td:not(.num){grid-column:1/-1}
  .admin-workspace .stacked-table tbody td::before{content:attr(data-column-label);display:block;color:var(--muted);font-size:.75rem;font-weight:500;line-height:1.45;margin-bottom:2px;word-break:auto-phrase}
}
`;
