// 旧contactsの保存形式を維持し、Gmailの受信を専用経路として表示する。
export const sourceExpression = alias => `CASE WHEN ${alias}.source='manual' AND ${alias}.source_id LIKE 'gmail:%' THEN 'gmail' ELSE ${alias}.source END`;
