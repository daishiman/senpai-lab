import { caseWindows } from './case-store.mjs';

// 画面を開いた日ではなく、GA4の集計最終日までの7日間にそろえる。
export function contactPeriod(end) {
  if (typeof end !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(end)) return null;
  const period = caseWindows(end).current;
  return period.end === end ? period : null;
}

export async function receivedForPeriod(d1, end) {
  const period = contactPeriod(end);
  if (!period) return null;
  try {
    // 案件に登録する前の連絡も含め、テストとして外した案件の連絡だけを除く。
    const row = await d1.prepare(`SELECT COUNT(*) AS count FROM contacts c
      WHERE date(c.received_at, '+9 hours') BETWEEN ? AND ?
        AND NOT EXISTS (SELECT 1 FROM case_links l JOIN consultation_cases k ON k.id=l.case_id
                        WHERE l.contact_id=c.id AND k.countable=0)`)
      .bind(period.start, period.end).first();
    return Number.isInteger(row?.count) && row.count >= 0 ? row.count : null;
  } catch {
    return null;
  }
}
