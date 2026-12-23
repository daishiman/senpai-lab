export const SOURCE_LABELS = { google_form: 'Googleフォーム', line: 'LINE', gmail:'Gmail', manual: '手動' };

export function contactTitle(contact) {
  return contact.subject || (contact.source === 'google_form' ? 'Googleフォームのご相談' : '（件名なし）');
}

export function shortDateTime(iso) {
  if (!iso) return '—';
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.valueOf())) return '—';
    return d.toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  } catch { return '—'; }
}
