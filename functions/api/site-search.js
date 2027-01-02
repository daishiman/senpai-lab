import { publicResponse, readLimitedJson, refusePublicPost } from '../../tools/admin-analytics/contact-http.mjs';
import { createSenderLimit, reserveSearch } from '../../tools/admin-analytics/site-search-quota.mjs';
import { callsPerDay, model, searchAnswer, searchQuery, searchRequest } from '../../site/src/lib/site-search-request.mjs';

const maxBytes = 1024;
const maxWaitMs = 3000;
const pauseMs = 60_000;

function response(status, body) {
  const result = publicResponse(status, body);
  if (status === 429) result.headers.set('Retry-After', String(pauseMs / 1000));
  return result;
}

async function readChoices(assets, base) {
  const reply = await assets.fetch(new URL('/search-choices.json', base));
  if (!reply.ok) throw new Error('検索の選択肢を読めません。');
  const { pages } = await reply.json();
  if (!Array.isArray(pages) || !pages.length) throw new Error('検索の選択肢が空です。');
  return pages;
}

async function withinTime(work) {
  let timer;
  const timeout = new Promise((_, reject) => { timer = setTimeout(reject, maxWaitMs, new Error('AIの応答が間に合いません。')); });
  try {
    return await Promise.race([work, timeout]);
  } finally {
    clearTimeout(timer);
  }
}

// 検索した言葉は、AIへ渡すだけで保存も記録もしない。断ったときも、画面では言葉の検索がそのまま使える。
export function createHandler() {
  const allowSender = createSenderLimit();
  let pausedUntil = 0;
  let choices;

  return async function onRequest({ request, env }) {
    const refused = refusePublicPost(request, '/api/site-search');
    if (refused) return response(refused);

    const { body, status } = await readLimitedJson(request, maxBytes);
    if (status) return response(status);
    // ページの一覧や指示を一緒に送られても受け取らない。
    const query = body && typeof body === 'object' && Object.keys(body).length === 1 ? searchQuery(body.query) : '';
    if (!query) return response(400);

    // SITE_SEARCH_AIをoffにすると、AIだけを止められる。画面は503を受け取ると、開いている間は送らない。
    if (env?.SITE_SEARCH_AI === 'off' || !env?.AI || !env.ASSETS || !env.ANALYTICS_HISTORY_DB) return response(503);
    if (!allowSender(request.headers.get('CF-Connecting-IP'))) return response(429);
    // 断り続ける間はデータベースにも問い合わせず、ほかの機能の無料枠を守る。
    if (Date.now() < pausedUntil) return response(429);

    try {
      choices ??= await readChoices(env.ASSETS, request.url);
      // 先に枠を取ってからAIを呼ぶ。失敗しても枠は戻さず、多めに数える。
      if (!await reserveSearch(env.ANALYTICS_HISTORY_DB, callsPerDay(choices))) {
        pausedUntil = (Math.floor(Date.now() / pauseMs) + 1) * pauseMs;
        return response(429);
      }
      const answer = searchAnswer(await withinTime(env.AI.run(model, searchRequest(query, choices))), choices);
      return answer ? response(200, answer) : response(502);
    } catch {
      // 枠やAIが使えない間に、同じ失敗を繰り返さない。一時的な失敗なので、画面にも1分後に送り直してもらう。
      pausedUntil = Date.now() + pauseMs;
      return response(429);
    }
  };
}

export const onRequest = createHandler();
