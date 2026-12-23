import { escape } from './charts.mjs';
import { shortDateTime } from './contact-display.mjs';

const reviewDate = value => /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : shortDateTime(value);

export function reviewBadge(count) {
  return count > 0 ? `<span class="review-badge" aria-label="未確認 ${count}件">${count}</span>` : '';
}

export function reviewKey(kind, key) {
  return `${kind}:${key}`;
}

export function findReview(reviews, kind, key) {
  return reviews?.groups?.[kind]?.find(item => item.key === key);
}

// 確認対象の詳細・根拠を表示する場所から直接操作する。複数ページの同じ項目も同一の版を使う。
export function renderReviewControl(item, view, anchor = '', returnId = '') {
  if (!item) return '';
  return `<form class="review-control" method="post" action="/admin/analytics/?view=contacts"><input type="hidden" name="operation" value="review_ack"><input type="hidden" name="kind" value="${escape(item.kind)}"><input type="hidden" name="item_key" value="${escape(item.key)}"><input type="hidden" name="revision" value="${escape(item.revision)}"><input type="hidden" name="return_view" value="${escape(view)}"><input type="hidden" name="return_anchor" value="${escape(anchor)}"><input type="hidden" name="return_id" value="${escape(returnId)}"><button type="submit">確認済みにする</button></form>`;
}

export function renderReviews(reviews, view, params = new URLSearchParams(), inline = new Set(), detailFor = () => '') {
  if (!reviews) return '';
  const selected = ['contacts','people'].includes(view) ? params.get('id') : null;
  const items = (reviews.groups[view] ?? []).filter(item => (!selected || item.key === selected) && !inline.has(reviewKey(item.kind, item.key)));
  const unavailable = reviews.unavailable.includes(view);
  const completed = (reviews.completed?.[view] ?? []).slice().sort((a, b) => b.resolution.verified_at.localeCompare(a.resolution.verified_at));
  const resolved = completed.length ? `<section class="review-panel" aria-label="根拠を確認した完了記録"><h2>根拠を確認した完了記録</h2><details class="more"><summary>完了した項目 ${completed.length}件の根拠を見る</summary><p class="muted">取得・点検・公開等の結果から対応を完了した項目です。</p><ul>${completed.map(item => `<li><div><strong>${escape(item.title)}</strong><small>${escape(reviewDate(item.resolution.verified_at))}・対応済み</small><p>${escape(item.resolution.evidence)}</p></div></li>`).join('')}</ul></details></section>` : '';
  if (!items.length && !unavailable) return resolved;
  const rows = items.map(item => {
    const href = ['contacts','people'].includes(view) ? '/admin/analytics/?' + new URLSearchParams({view,id:item.key}) : null;
    const title = href ? `<a href="${escape(href)}" aria-label="${escape(item.title)}（確認待ち）">${escape(item.title)}</a>` : escape(item.title);
    return `<li><div><strong>${title}</strong><small>${escape(reviewDate(item.observed_on))}${item.source_label ? `・${escape(item.source_label)}` : ''}${item.active === false ? '・過去の確認待ち' : ''}</small>${item.description ? `<p>${escape(item.description)}</p>` : ''}${detailFor(item)}</div>${renderReviewControl(item, view)}</li>`;
  }).join('');
  return `<section id="other-reviews" class="review-panel" aria-label="未確認の項目"><h2>その他の確認待ち ${reviewBadge(items.length)}</h2>${unavailable ? '<p class="notice" role="status">確認状態を取得できません。稼働状況を確認してください。</p>' : ''}${rows ? `<p class="muted">現在の一覧に表示されていない項目の記録です。</p><ul>${rows}</ul>` : ''}</section>${resolved}`;
}

export const reviewStyles = `
.review-badge{display:inline-flex;align-items:center;justify-content:center;min-width:1.55em;height:1.55em;padding:0 .35em;border-radius:999px;background:var(--danger);color:#fff;font-size:.8em;font-weight:700;line-height:1;font-variant-numeric:tabular-nums;flex-shrink:0;margin-inline-start:.45em;vertical-align:middle}
.admin-mobile-menu>summary .review-badge{margin-left:0;color:#fff;font-weight:700}
.review-panel ul{padding:0;list-style:none;margin:0}.review-panel li{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 0;border-top:1px solid var(--border)}
.review-panel li>div{min-width:0;overflow-wrap:anywhere}.review-panel small{display:block}.review-panel p{margin:4px 0}.review-control{margin:0;display:flex;align-items:center;justify-content:flex-end;gap:8px;flex-wrap:wrap}.review-control button{min-height:44px;padding:8px 14px;border:1px solid var(--accent);border-radius:6px;background:var(--surface);color:var(--accent);font:inherit;font-weight:600;white-space:nowrap;cursor:pointer}.review-control button:hover{background:var(--alt)}
.review-control button:focus-visible{outline:3px solid var(--accent);outline-offset:3px}@media(max-width:540px){.review-panel li{align-items:flex-start;flex-direction:column}.review-control{justify-content:flex-start}}
`;
