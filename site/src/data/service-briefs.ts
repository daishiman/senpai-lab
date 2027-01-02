// トップの支援カードに出す短い要点。範囲の説明の正本は site.json の guideDescription で、
// 全文は「支援の選び方を開く」・サービス一覧・各サービスのページで読める。
export const serviceBriefs: Record<string, [label: string, text: string][]> = {
  workflows: [
    ['開発', 'あり'],
    ['例', '台帳を検索する、自社の書式で日報を作る'],
  ],
  'ai-adoption': [
    ['開発', 'なし'],
    ['内容', 'AIやツールの設定、指示の出し方、確認手順の見直し'],
  ],
  training: [
    ['形式', '2時間の相談型研修'],
    ['内容', '普段の仕事で質問し、回答をその場で試す'],
  ],
}
