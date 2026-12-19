import type { APIRoute } from 'astro'
import { articlePath, articles } from '../data/articles'
import { canonicalUrl, servicePath, servicesInDisplayOrder, site } from '../lib/site-data'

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
    `- [代表 ${site.profile.name}](${canonicalUrl('/about/profile/')}): 経験・専門領域・公開発信`,
    `- [事業紹介](${canonicalUrl('/about/')}): 提供内容・対応地域`,
    `- [ご相談](${canonicalUrl('/contact/')}): 相談方法・費用の目安`,
    `- [よくある質問](${canonicalUrl('/faq/')}): 各サービスの質問と回答`,
    `- [活動・公開実践](${canonicalUrl('/works/')}): 地域活動・実践事例と出典`,
    '',
    '## 読みもの',
    ...articles.map(article => `- [${article.title}](${canonicalUrl(articlePath(article.slug))}): ${article.description}`),
    '',
    '## サイトの方針',
    `- [AI活用方針](${canonicalUrl('/ai-policy/')})`,
    `- [プライバシーポリシー](${canonicalUrl('/privacy/')})`,
    '',
  ]
  return new Response(links.join('\n'), { headers })
}
