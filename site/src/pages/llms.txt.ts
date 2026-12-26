import type { APIRoute } from 'astro'
import { articlePath, articles } from '../data/articles'
import { supplementedQuestions } from '../data/faq'
import { canonicalUrl, policyPages, servicePath, servicesInDisplayOrder, site } from '../lib/site-data'

// 公開本文と同じデータからAIエージェント向けの参照先を案内する。
export const GET: APIRoute = () => {
  const headers = { 'Content-Type': 'text/plain; charset=utf-8' }
  if (site.preview) return new Response('確認用プレビュー\n', { headers: { ...headers, 'X-Robots-Tag': 'noindex' } })
  const links = [
    `# ${site.brand}`,
    '',
    `> ${site.profile.description}`,
    '',
    '## サービス',
    ...servicesInDisplayOrder.map(service => `- [${service.searchName}](${canonicalUrl(servicePath(service.slug))}): ${service.guideDescription}`),
    '',
    '## 運営者・相談・活動',
    `- [代表 ${site.profile.name}](${canonicalUrl('/about/profile/')}): 経験・専門領域・所属団体・公開発信`,
    `- [事業紹介](${canonicalUrl('/about/')}): 提供内容・対応地域`,
    `- [ご相談](${canonicalUrl('/contact/')}): 相談方法・費用の目安`,
    `- [よくある質問](${canonicalUrl('/faq/')}): 初回相談、支援内容・料金、事業、地域活動、読みもの、情報管理の質問と回答`,
    ...supplementedQuestions.map(entry => `  - ${entry.question} ${entry.answer}`),
    `- [活動・公開実践](${canonicalUrl('/works/')}): 地域活動・実践事例と出典`,
    `- [AI勉強会・登壇・実践活動](${canonicalUrl('/works/practice/')}): 業務の仕組みと改善、明石商工会議所でのAI勉強会・質問会、活動写真・明石じゃーなるの開催案内`,
    `- [YouTube・noteの発信](${canonicalUrl('/works/publishing/')}): 業務改善、AIの仕組みづくり、AI活用の学びと地域活動のおすすめ・新着`,
    `- [明石AIラボ](${canonicalUrl('/works/akashi-ai-lab/')}): AI勉強会・質問会`,
    `- [Hyogo AI](${canonicalUrl('/works/hyogo-ai/')}): 明石でのAI交流会`,
    '',
    '## 読みもの',
    ...articles.map(article => `- [${article.title}](${canonicalUrl(articlePath(article.slug))}): ${article.description}`),
    '',
    '## サイトの方針',
    ...policyPages.map(policy => `- [${policy.title}](${canonicalUrl(policy.path)}): ${policy.description}`),
    '',
  ]
  return new Response(links.join('\n'), { headers })
}
