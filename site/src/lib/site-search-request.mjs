// サイト内検索でAIに渡す内容と、返ってきた答えの確かめ方。画面・組み立て・受付の3か所で同じ決まりを使う。
export const model = '@cf/cloudflare/clef-flash'
export const maxQueryLength = 100
// 画面側でも、1人の連続入力で枠を使いすぎないようにする。
export const maxPerScreen = 10
const maxAnswers = 10
const minProbability = 0.03

// 公式の単価（100万入力トークンあたり$0.038、1,000 Neuronsあたり$0.011）から求めた、1トークンの消費量。出力は無料。
const neuronsPerToken = 0.038 / 1_000_000 / (0.011 / 1000)
// 無料枠は1日10,000 Neurons。数え方のずれに備えて1割を残す。
const neuronsPerDay = 9000
const maxCallsPerDay = 1200

// メールアドレスや電話番号らしい文字は、AIにも集計にも渡さない。
const personal = /[^\s@]\s*@\s*[^\s@]|(?:\d[-‐–—―−ー・~〜()\s./]*){9,}/u

/** 送ってよい検索語だけを、表記をそろえて返す。送らないものは空文字。 */
export function searchQuery(value) {
  if (typeof value !== 'string' || value.length > maxQueryLength * 2) return ''
  const query = value.normalize('NFKC').replace(/[\p{Cc}\p{Cf}\s]+/gu, ' ').trim()
  const length = [...query].length
  return length < 2 || length > maxQueryLength || personal.test(query) ? '' : query
}

// 検索語は「調べる対象のデータ」としてだけ渡す。指示文・ページの一覧・選び方に利用者の文字を混ぜない。
export function searchRequest(query, pages) {
  return {
    model: 'clef-flash',
    state: { 検索語: query, このサイトのページ: pages.map(page => page.name) },
    questions: {
      page: {
        type: 'choice',
        instructions: '会社向けのAI活用支援サイトの検索窓に「検索語」を入れた人に、最も役立つページを1つ選ぶ。',
        criteria: Object.fromEntries(pages.map(page => [page.name, page.summary])),
      },
      fits: {
        type: 'noul',
        instructions: '「検索語」で知りたいことや頼みたいことは、このサイトのページのどれかで答えられるか。',
        criteria: { true: 'ページのどれかが、その疑問や依頼に直接関係する', false: 'このサイトでは扱っていない依頼や話題' },
      },
    },
  }
}

// 実測（38ページで約2,143トークン）より少なく見積もらないよう、1文字を1トークンと数える。
export function inputTokens(pages) {
  const { state, questions } = searchRequest('', pages)
  const length = value => typeof value === 'object' ? Object.entries(value).reduce((sum, [key, item]) => sum + (Array.isArray(value) ? 0 : key.length) + length(item), 0) : value.length
  return length(state) + length(questions) + maxQueryLength
}

/** 無料枠の中で、1日にAIを呼んでよい回数。ページが増えて1回が長くなると、自動で減る。 */
export function callsPerDay(pages) {
  return Math.min(maxCallsPerDay, Math.floor(neuronsPerDay / (inputTokens(pages) * neuronsPerToken)))
}

const probability = value => typeof value === 'number' && value >= 0 && value <= 1

/** AIの答えのうち、公開ページの一覧にあるものだけを返す。形が違えばnull。 */
export function searchAnswer(reply, pages) {
  const probabilities = reply?.answers?.page?.probabilities
  const fits = reply?.answers?.fits?.noul
  if (!probabilities || typeof probabilities !== 'object' || !probability(fits)) return null
  const ranked = pages
    .filter(({ name }) => Object.hasOwn(probabilities, name) && probability(probabilities[name]) && probabilities[name] >= minProbability)
    .map(({ path, name }) => ({ path, probability: probabilities[name] }))
    .sort((a, b) => b.probability - a.probability)
    .slice(0, maxAnswers)
  return { fits, pages: ranked }
}
