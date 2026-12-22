import { escape } from './charts.mjs';

export function reviewBadge(count) {
  return count > 0 ? `<span class="review-badge" aria-label="未確認 ${count}件">${count}</span>` : '';
}

export function renderReviews(reviews, view, params = new URLSearchParams()) {
  if (!reviews) return '';
  const selected = ['contacts','people'].includes(view) ? params.get('id') : null;
  const items = (reviews.groups[view] ?? []).filter(item => !selected || item.key === selected);
  const unavailable = reviews.unavailable.includes(view);
  if (!items.length && !unavailable) return '';
  const rows = items.map(item => {
    const href = ['contacts','people'].includes(view) ? '/admin/analytics/?' + new URLSearchParams({view,id:item.key}) : null;
    const title = href ? `<a href="${escape(href)}" aria-label="${escape(item.title)}（確認待ち）">${escape(item.title)}</a>` : escape(item.title);
    return `<li><div><strong>${title}</strong><small>${escape(item.observed_on)}${item.active === false ? '・過去の確認待ち' : ''}</small>${item.description ? `<p>${escape(item.description)}</p>` : ''}</div><form method="post" action="/admin/analytics/?view=contacts"><input type="hidden" name="operation" value="review_ack"><input type="hidden" name="kind" value="${escape(item.kind)}"><input type="hidden" name="item_key" value="${escape(item.key)}"><input type="hidden" name="revision" value="${escape(item.revision)}"><button type="submit">確認済みにする</button></form></li>`;
  }).join('');
  return `<section class="review-panel" aria-label="未確認の項目"><h2>確認待ち ${reviewBadge(items.length)}</h2>${unavailable ? '<p class="notice" role="status">確認状態を取得できません。稼働状況を確認してください。</p>' : ''}${rows ? `<p class="muted">内容を確認してから確認済みにしてください。${view === 'contacts' ? '問い合わせの対応状況もこの画面で管理できます。' : ''}</p><ul>${rows}</ul>` : ''}</section>`;
}

export const reviewStyles = `
.review-badge{display:inline-flex;align-items:center;justify-content:center;min-width:1.55em;height:1.55em;padding:0 .35em;border-radius:999px;background:var(--danger);color:#fff;font-size:.8em;font-weight:700;line-height:1;font-variant-numeric:tabular-nums;flex-shrink:0;margin-inline-start:.45em;vertical-align:middle}
.admin-mobile-menu>summary .review-badge{margin-left:0;color:#fff;font-weight:700}
.review-panel ul{padding:0;list-style:none;margin:0}.review-panel li{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 0;border-top:1px solid var(--border)}
.review-panel li>div{min-width:0;overflow-wrap:anywhere}.review-panel small{display:block}.review-panel p{margin:4px 0}.review-panel button{min-height:44px;padding:8px 12px;border:1px solid var(--accent);border-radius:6px;background:var(--surface);color:var(--accent);font:inherit;white-space:nowrap;cursor:pointer}
.review-panel button:focus-visible{outline:3px solid var(--accent);outline-offset:3px}@media(max-width:540px){.review-panel li{align-items:flex-start;flex-direction:column}}
`;
