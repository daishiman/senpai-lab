import { noteAdminScreen } from '../../tools/admin-analytics/pages-health.mjs';
import { readEstimateInsights, readEstimates } from '../../tools/admin-analytics/estimate-store.mjs';
import { readChecks, recordCheck } from '../../tools/admin-analytics/regional-checks.mjs';
import { isAdministrator } from '../../tools/admin-analytics/access.mjs';
import { youtubePage } from '../../tools/admin-analytics/youtube-page.mjs';
import { emailAdministrator, emailAuthReady } from '../../tools/admin-analytics/email-auth.mjs';
import { adminDashboard, validAnalyticsSnapshot, document, response } from '../../tools/admin-analytics/dashboard.mjs';
import { escape } from '../../tools/admin-analytics/charts.mjs';
import { loadCaseContext, handleCaseAction } from '../../tools/admin-analytics/case-store.mjs';
import { getContactContext, handleContactStatus, handleManualContact } from '../../tools/admin-analytics/contact-store.mjs';
import { handleContactReply } from '../../tools/admin-analytics/contact-replies.mjs';
import { loadReviews, acknowledgeReview } from '../../tools/admin-analytics/review-store.mjs';
import { loadOperationHistory } from '../../tools/admin-analytics/operation-history.mjs';
import { loadHourlyTraffic } from '../../tools/admin-analytics/hourly-traffic.mjs';
import { loadImprovementRecords } from '../../tools/admin-analytics/improvement-records.mjs';

export async function onRequest(context) {
  const { request, env } = context;
  const url = new URL(request.url);
  const view = url.searchParams.get('view') ?? 'overview';
  const statusUpdate = request.method === 'POST' && view === 'contacts';
  const aiUpdate = request.method === 'POST' && view === 'aio';
  if (!['GET', 'HEAD'].includes(request.method) && !statusUpdate && !aiUpdate && !(request.method === 'POST' && view === 'youtube')) {
    return response('許可されていない操作です。', 405, { Allow: 'GET, HEAD' });
  }
  const emailLogin = await emailAdministrator(request, env);
  if (!emailLogin && !await isAdministrator(request, env)) {
    if (emailAuthReady(request, env) && ['GET','HEAD'].includes(request.method)) return response(null, 303, {Location: '/admin/login/'});
    return response(document('管理者専用', '<h1>管理者専用</h1><p>許可された管理者アカウントでアクセスしてください。</p>'), 403);
  }
  if (!['/admin/analytics', '/admin/analytics/'].includes(url.pathname)) {
    return response('管理者画面のページが見つかりません。', 404);
  }
  // 認証・経路確認後のみ。障害の調査自体が表示を止めないようにする。
  if (request.method === 'GET' && context.waitUntil) {
    context.waitUntil(noteAdminScreen(env.ANALYTICS_HISTORY_DB, view, request.headers.get('CF-Ray')).catch(() => {}));
  }
  // 試算は管理者認証後にだけ取得する。アクセス分析の同期・障害には依存しない。
  if (view === 'estimates') {
    try {
      const estimates = url.searchParams.get('tab') === 'insights'
        ? await readEstimateInsights(env.ADMIN_CONTACTS, url.searchParams)
        : await readEstimates(env.ADMIN_CONTACTS, url.searchParams);
      const body = adminDashboard(null, url.searchParams, null, '', null, null, emailLogin, null, null, { estimates });
      return response(request.method === 'HEAD' ? null : document('試算履歴', body, true));
    } catch {
      return response(document('試算履歴', adminDashboard(null, url.searchParams, null, '', null, null, emailLogin), true), 503);
    }
  }
  if (view === 'youtube') return youtubePage(request, env.ANALYTICS_HISTORY_DB, emailLogin);
  if (aiUpdate) {
    if (request.headers.get('Origin') !== url.origin) return response('この画面から操作してください。', 403);
    let form;
    try { form = await request.formData(); } catch { return response('入力内容を確認してください。', 400); }
    try {
      const latest = await env.ADMIN_ANALYTICS.get('latest', 'json');
      const prompts = latest?.regional_ai?.prompts;
      if (!validAnalyticsSnapshot(latest) || !Array.isArray(prompts)) return response('質問の同期を待っています。', 503);
      const status = await recordCheck(form, env.ANALYTICS_HISTORY_DB, prompts, latest.origin);
      if (status !== 303) return response('質問・媒体・確認日を確認し、引用やリンクのあるときだけ公式ページのURLを入力してください。', status);
      const query = new URLSearchParams({ view, ask: form.get('prompt'), saved: 'yes' });
      return response(null, 303, { Location: '/admin/analytics/?' + query + '#ai-check' });
    } catch {
      return response('確認結果を保存できませんでした。集計の稼働状況を確認してください。', 503);
    }
  }
  if (statusUpdate) {
    if (request.headers.get('Origin') !== url.origin) {
      return response('この画面から操作してください。', 403);
    }
    let submitted;
    try { submitted = await request.clone().formData(); } catch { return response('入力内容を読み取れません。', 400); }
    const operation = submitted.get('operation');
    if (operation === 'review_ack') {
      try {
        const result = await acknowledgeReview(submitted, env);
        return result.status === 303 ? response(null, 303, { Location: result.location }) :
          response('確認状態を更新できません。管理画面を開き直してください。', result.status);
      } catch {
        return response('確認状態を保存できません。時間をおいて再試行してください。', 503);
      }
    }
    const replyOperation = ['reply_send', 'reply_ai', 'reply_reconcile'].includes(operation);
    let result;
    try {
      result = replyOperation ? await handleContactReply(submitted, env) : typeof operation === 'string' && operation.startsWith('case_') ? await handleCaseAction(request,env,submitted) : operation === 'manual_contact' ? await handleManualContact(submitted,env) : await handleContactStatus(request, env);
    } catch {
      result = { ok:false, error: replyOperation ? '返信処理を完了できませんでした。送信履歴を確認してください。' : '変更を保存できませんでした。' };
    }
    if (operation === 'reply_ai' && result?.ok) {
      const params = new URLSearchParams({view:'contacts',id:result.id,ai_job:result.jobId});
      return response(null,303,{Location:`/admin/analytics/?${params}#reply`});
    }
    if (replyOperation && !result?.ok) {
      // 下書きやエラーの本文をURLや外部保存先に載せず、同じ管理者画面に戻す。
      const id = submitted.get('id');
      const params = new URLSearchParams({view:'contacts', id: typeof id === 'string' ? id : ''});
      const contacts = await getContactContext(env, params, 'contacts');
      if (contacts.replies) {
        const draft = contacts.replies.draft;
        for (const key of ['subject', 'body']) {
          const value = submitted.get(key);
          if (typeof value === 'string') draft[key] = value.slice(0, key === 'subject' ? 200 : 10000);
        }
        // 送信済み・結果不明の可能性がある操作の識別子は更新しない。
        if (operation === 'reply_send' && typeof submitted.get('nonce') === 'string') draft.nonce = submitted.get('nonce').slice(0, 36);
        if (['both','self'].includes(submitted.get('send_mode'))) contacts.replies.sendMode=submitted.get('send_mode');
        contacts.replies.notice = result?.error;
        contacts.replies.noticeError = true;
      }
      const cases = await loadCaseContext(env, params.get('id'), new Date(Date.now()-86400000));
      return response(document('問い合わせへの返信', adminDashboard(null, params, contacts, '', cases, null, emailLogin, null, await loadReviews(env)), true), 400);
    }
    if (result instanceof Response) {
      const location = result.headers.get('Location');
      return response(await result.text(), result.status, location ? { Location: location } : {});
    }
    if (!result?.ok) return response(document('変更を保存できません', `<h1>変更を保存できませんでした</h1><p>${escape(result?.error || '問い合わせ画面を開き直してお試しください。')}</p><p><a href="/admin/analytics/?view=contacts">問い合わせに戻る</a></p>`), 400);
    const destination = '/admin/analytics/?' + new URLSearchParams({ view: 'contacts', ...(result.id ? { id: result.id } : {}) });
    return response(null, 303, { Location: destination });
  }
  const contactView = ['contacts', 'people', 'journey'].includes(view);
  let snapshot = null;
  let status = 200;
  let message = '';
  if (!env.ADMIN_ANALYTICS) {
    status = contactView ? 200 : 503;
    message = '集計の保存先が未設定です。';
  } else {
    try {
      snapshot = await env.ADMIN_ANALYTICS.get('latest', 'json');
      if (snapshot == null) message = '初回の日次集計を待っています。';
      else if (!validAnalyticsSnapshot(snapshot)) {
        snapshot = null;
        status = contactView ? 200 : 503;
        message = '分析データの形式が不正です。集計の稼働状況を確認してください。';
      }
    } catch {
      status = contactView ? 200 : 503;
      message = '集計を読み込めません。時間をおいてもう一度お試しください。';
    }
  }
  try {
    const contacts = ['overview', 'contacts', 'people', 'actions'].includes(view) ? await getContactContext(env, url.searchParams, view === 'actions' ? 'overview' : view) : null;
    const cases = ['overview','actions','contacts','reach','search','aio'].includes(view) ? await loadCaseContext(env, view === 'contacts' ? url.searchParams.get('id') : null, new Date(Date.now()-86400000)) : null;
    const operations = view === 'system' ? await loadOperationHistory(env) : null;
    let journey = null;
    if (['overview', 'traffic', 'journey', 'audience', 'destinations', 'search'].includes(view) && env.ASSETS) {
      try {
        const asset = await env.ASSETS.fetch(new Request(new URL('/content-journey.json', url)));
        if (asset.ok) journey = await asset.json();
      } catch { /* 公開側が未更新の場合も管理画面は利用できる。 */ }
    }
    const [reviews, hourlyTraffic, improvementRecords] = await Promise.all([
      loadReviews(env),
      ['overview', 'traffic'].includes(view) ? loadHourlyTraffic(env) : null,
      view === 'improvements' ? loadImprovementRecords(env) : null,
    ]);
    reviews.syncFailed = snapshot?.review_state === 'unavailable';
    const aiChecks = view === 'aio' && snapshot?.regional_ai ? await readChecks(env.ANALYTICS_HISTORY_DB) : null;
    const body = adminDashboard(snapshot, url.searchParams, contacts, message, cases, operations, emailLogin, journey, reviews, { hourlyTraffic, improvementRecords, aiChecks });
    return response(request.method === 'HEAD' ? null : document('管理者ダッシュボード', body, true), status);
  } catch {
    return response(document('アクセス分析', '<h1>アクセス分析</h1><p role="alert">集計を読み込めません。時間をおいてもう一度お試しください。</p>'), 503);
  }
}
