// 管理者画面の骨格。本文と statusHtml は親が組み立てたHTMLをそのまま入れる。
// それ以外はすべてエスケープする。画面遷移はリンクだけで行い、スクリプトは出さない。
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
    description: '直近7日の成果と、いま優先する施策を確認します。',
  },
  {
    id: 'actions',
    label: '次の施策',
    group: '今日と施策',
    title: '次の施策',
    description: '観測データを根拠に、改善の優先度と次の行動を確認します。',
  },
  {
    id: 'trend',
    label: '過去の推移',
    group: '推移と増減',
    title: '過去の推移',
    description: '指標と期間を切り替え、過去の推移や増減を確認します。',
  },
  {
    id: 'traffic',
    label: '閲覧の増減',
    group: '推移と増減',
    title: '閲覧の増減',
    description: '閲覧されたページと流入元の増減を確認します。',
  },
  {
    id: 'reach',
    label: '認知と相談',
    group: '推移と増減',
    title: '認知と相談',
    description: '認知経路と、有効相談が届いた経路を確認します。',
  },
  {
    id: 'destinations',
    label: 'クリック先',
    group: '検索とクリック',
    title: 'クリック先',
    description: 'どのページから何をクリックし、どこへ進んだかを確認します。',
  },
  {
    id: 'search',
    label: '検索',
    group: '検索とクリック',
    title: '検索',
    description: 'Google検索の表示・クリック・検索語を確認します。',
  },
  {
    id: 'aio',
    label: 'AI引用',
    group: '検索とクリック',
    title: 'AI引用',
    description: '地域の依頼先を探すAI・Web検索の日次観測と、Googleの生成AI面の表示・クリックを確認します。',
  },
  {
    id: 'audience',
    label: '訪問者の傾向',
    group: '閲覧と相談',
    title: '訪問者の傾向',
    description: '地域、時間帯、端末、ブラウザ、流入経路と入口ページから、訪問者の関心を確かめます。',
  },
  {
    id: 'contacts',
    label: '問い合わせ',
    group: '閲覧と相談',
    title: '問い合わせ',
    description: 'LINEやGoogleフォームで受け付けた連絡と対応状況を確認します。',
  },
  {
    id: 'people',
    label: '顧客',
    group: '閲覧と相談',
    title: '顧客',
    description: '連絡者ごとの連絡先と相談履歴を確認します。',
  },
  {
    id: 'essence',
    label: '記事と本質',
    group: '記事と稼働',
    title: '記事と本質',
    description: 'サイトで伝える内容と、週次記事の記録を確認します。',
  },
  {
    id: 'journey',
    label: '情報のつながり',
    group: '記事と稼働',
    title: '情報のつながり',
    description: '検索の入口、関連情報、支援、無料相談までのつながりを確認します。',
  },
  {
    id: 'improvements',
    label: '改善の記録',
    group: '記事と稼働',
    title: '改善の記録',
    description: '改善施策の反映状況と実施後の効果を確認します。',
  },
  {
    id: 'system',
    label: '稼働状況',
    group: '記事と稼働',
    title: '稼働状況',
    description: '収集・同期・データベースの稼働状況を確認します。',
  },
];

const html = value => typeof value === 'string' ? value : '';

function navigation(view, mobile = false, counts = {}) {
  const current = ADMIN_PAGES.find(page => page.id === view);
  const activeGroup = current?.group ?? GROUPS[0];
  return GROUPS.map(group => {
    const pages = ADMIN_PAGES.filter(page => page.group === group);
    const links = pages.map(page => {
      const currentAttr = page.id === view ? ' aria-current="page"' : '';
      return `<li><a href="/admin/analytics/?view=${page.id}"${currentAttr}>${escape(page.label)}${reviewBadge(counts[page.id])}</a></li>`;
    }).join('');
    const groupCount = pages.reduce((total, page) => total + (counts[page.id] ?? 0), 0);
    const open = group === activeGroup ? ' open' : '';
    return mobile ? `<details class="admin-group"${open}><summary>${escape(group)}${reviewBadge(groupCount)}</summary><ul>${links}</ul></details>` : `<div class="admin-group"><p class="group-name">${escape(group)}</p><ul>${links}</ul></div>`;
  }).join('');
}

export function renderAdminShell({ view, heading, description, updatedLabel, statusHtml, body, emailLogin = false, reviews = null } = {}) {
  const counts = reviews?.counts ?? {};
  const total = Object.values(counts).reduce((sum, count) => sum + count, 0);
  const current = ADMIN_PAGES.find(page => page.id === view);
  const title = escape(heading || current?.title || 'アクセス分析');
  const lead = escape(description || current?.description || '');
  const updated = updatedLabel ? `<p class="admin-updated">最終同期 ${escape(updatedLabel)}</p>` : '';
  const kicker = current ? `<p class="admin-kicker">${escape(current.group)}</p>` : '';
  // 「HPへ戻る」は見た目でブランドの隣（狭い画面）または直下（広い画面）にあるため、
  // フォーカスの順序もブランドの次、メニューの前に置く。
  return `<div class="admin-shell"><a class="admin-skip" href="#admin-content">本文へ</a><aside class="admin-sidebar"><p class="admin-brand"><a href="/admin/analytics/?view=overview">${escape(site.brand)}</a><span>管理者画面</span></p><p class="admin-side-foot"><a href="/">HPへ戻る</a>${emailLogin ? '<br><a href="/admin/login/?logout=1">ログアウト</a>' : ''}</p><nav class="admin-nav-wide" aria-label="管理ページ">${navigation(view, false, counts)}</nav><details class="admin-mobile-menu"><summary>管理メニュー <span>${escape(current?.label ?? '今日の要点')}</span>${reviewBadge(total)}</summary><nav aria-label="管理ページ">${navigation(view, true, counts)}</nav></details></aside><div class="admin-workspace"><header class="admin-header">${kicker}<h1>${title}</h1>${lead ? `<p class="admin-lead">${lead}</p>` : ''}${updated}${html(statusHtml)}${reviews?.unavailable?.length ? '<p class="muted" role="status">一部の確認状態を取得できません。</p>' : ''}${reviews?.invalid ? `<p class="muted" role="status">確認対象の形式エラー ${reviews.invalid}件。取得できた項目を表示しています。</p>` : ''}${reviews?.syncFailed ? '<p class="muted" role="status">確認待ちの新規保存に失敗しました。既存の確認待ちを表示しています。</p>' : ''}</header><main id="admin-content">${html(body)}</main></div></div>`;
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
  color:var(--ink);text-decoration:underline;text-underline-offset:.2em
}
.admin-group a[aria-current="page"]{
  background:var(--alt);font-weight:700;text-decoration:none;box-shadow:inset 4px 0 0 var(--accent)
}
.admin-side-foot{margin:-4px 0 8px}
.admin-side-foot a{display:inline-flex;align-items:center;min-height:44px}
.admin-shell [tabindex="0"]:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.admin-workspace{min-width:0}
.admin-header,.admin-workspace main{
  padding:16px max(16px,env(safe-area-inset-right)) 8px max(16px,env(safe-area-inset-left))
}
.admin-workspace main{padding-top:8px;padding-bottom:max(28px,env(safe-area-inset-bottom))}
.admin-kicker{margin:0 0 4px;color:var(--accent);font-size:.875rem;font-weight:700}
.admin-header h1{margin:0;font-size:clamp(1.6rem,2.5vw,2.2rem);line-height:1.35;font-weight:750}
.admin-lead{max-width:40rem;margin:8px 0 0}
.admin-updated{margin:8px 0 0;color:var(--muted);font-size:.875rem;font-variant-numeric:tabular-nums}
.admin-workspace :where(.num,.tile-value,.metric strong,.delta,.bar-value){font-variant-numeric:tabular-nums lining-nums}
.admin-workspace :where(h2,h3,h4,h5){line-height:1.4;font-weight:700}
.admin-workspace h2{font-size:1.5rem;margin:0 0 .65rem}.admin-workspace section section{margin:16px 0}.admin-workspace main>section{margin:0 0 18px;border-radius:12px;padding:clamp(14px,2.4vw,24px)}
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
  .admin-shell{display:grid;grid-template-columns:16.5rem minmax(0,1fr);align-items:start}
  .admin-sidebar{
    position:sticky;top:0;max-height:100vh;overflow:auto;border-bottom:0;border-right:1px solid var(--border);
    min-height:100vh
  }
  .admin-header,.admin-workspace main{padding-left:clamp(20px,3vw,32px);padding-right:clamp(20px,3vw,32px)}
  .admin-nav-wide{display:block}.admin-mobile-menu{display:none}.admin-group > ul{display:grid}.group-name{font-size:13px;font-weight:700;color:var(--muted);margin:12px 4px 4px}.admin-group a{min-height:38px;padding:7px 10px}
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
