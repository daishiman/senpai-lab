import { ADMIN_EMAIL, authFor, emailAdministrator, emailAuthReady, reserveLoginEmail, finishLoginEmail } from '../../tools/admin-analytics/email-auth.mjs';
import { document, response } from '../../tools/admin-analytics/dashboard.mjs';
import { escape } from '../../tools/admin-analytics/charts.mjs';
import { sendAdministratorLoginCode } from '../../tools/admin-analytics/contact-replies.mjs';

const destination = '/admin/analytics/?view=aio';
function loginPage(message = '', status = 200, retryAfter = null) {
  return response(document('管理者ログイン', `<style>.login-panel{max-width:560px;margin:24px auto}.login-panel form{margin:1rem 0 1.5rem}.login-panel label{font-weight:600}.login-panel input{display:block;width:100%;max-width:360px;border:1px solid var(--border);padding:12px;font:inherit;border-radius:6px;background:var(--surface);color:var(--ink)}.login-panel button{margin-top:.6rem;padding:.65rem 1rem;min-height:44px;border:0;border-radius:6px;background:var(--accent);color:#fff;font:inherit;cursor:pointer}.login-panel input:focus-visible,.login-panel button:focus-visible{outline:3px solid var(--accent);outline-offset:3px}.login-panel [role=status]{background:var(--alt);padding:.8rem;border-radius:6px}</style><section class="login-panel"><h1>管理者ログイン</h1><p>登録済みの管理者メールに届く8桁の確認コードでログインします。</p>${message ? `<p role="status">${escape(message)}</p>` : ''}
    <form method="post" action="/admin/login/"><input type="hidden" name="action" value="send"><p><label for="email">管理者メールアドレス</label></p><input id="email" name="email" type="email" autocomplete="email" required><button type="submit">確認コードを送信</button></form>
    <form method="post" action="/admin/login/"><input type="hidden" name="action" value="verify"><p><label for="otp">確認コード（8桁）</label></p><input id="otp" name="otp" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{8}" maxlength="8" required><button type="submit">ログイン</button></form></section>`), status, retryAfter ? {'Retry-After':String(retryAfter)} : {});
}

export async function onRequest({request, env}) {
  const url = new URL(request.url);
  if (!['/admin/login','/admin/login/'].includes(url.pathname) || !emailAuthReady(request, env)) return response('管理者専用', 403);
  if (request.method === 'GET' || request.method === 'HEAD') {
    if (await emailAdministrator(request, env)) {
      if (url.searchParams.get('logout') === '1') return response(document('ログアウト', '<section><h1>管理画面からログアウト</h1><form method="post" action="/admin/login/"><input type="hidden" name="action" value="logout"><button type="submit">ログアウト</button></form><p><a href="/admin/analytics/">管理画面に戻る</a></p></section>'));
      return response(null, 303, { Location: destination });
    }
    return loginPage();
  }
  if (request.method !== 'POST') return response('許可されていない操作です。', 405, { Allow: 'GET, HEAD, POST' });
  if (request.headers.get('Origin') !== url.origin) return response('この画面から操作してください。', 403);
  let form;
  try { form = await request.formData(); } catch { return loginPage('入力内容を確認してください。', 400); }
  const action = form.get('action');
  let reservation;
  try {
    if (action === 'logout') {
      const headers = new Headers({ Origin: url.origin, 'Content-Type': 'application/json' });
      const cookie = request.headers.get('Cookie');
      if (cookie) headers.set('Cookie', cookie);
      const result = await authFor(request, env).handler(new Request(`${url.origin}/api/auth/sign-out`, {method:'POST', headers, body:'{}'}));
      if (!result.ok) return loginPage('ログアウトできませんでした。', 503);
      const redirect = response(null, 303, {Location:'/admin/login/'});
      for (const cookie of result.headers.getSetCookie()) redirect.headers.append('Set-Cookie', cookie);
      return redirect;
    }
    if (action === 'send') {
      if (String(form.get('email') ?? '').trim().toLowerCase() !== ADMIN_EMAIL) return loginPage('管理者メールアドレスを確認してください。', 400);
      reservation = await reserveLoginEmail(env.ADMIN_CONTACTS);
      if (!reservation.allowed) {
        if (reservation.reason === 'daily') return loginPage('本日（日本時間）の確認コード送信受付が10回に達しました。日付が変わってから再送できます。',429);
        const message = reservation.reason === 'sending' ? `確認コードを送信処理中です。あと${reservation.seconds}秒ほどお待ちください。` : `再送まであと${reservation.seconds}秒です。届いた確認コードがある場合はそのまま入力できます。`;
        return loginPage(message,429,reservation.seconds);
      }
    } else if (action !== 'verify' || !/^[0-9]{8}$/.test(String(form.get('otp') ?? ''))) {
      return loginPage('8桁の確認コードを入力してください。', 400);
    }
    const endpoint = action === 'send' ? 'email-otp/send-verification-otp' : 'sign-in/email-otp';
    const headers = new Headers({ 'Content-Type': 'application/json', Origin: url.origin });
    const ip = request.headers.get('CF-Connecting-IP');
    if (ip) headers.set('CF-Connecting-IP', ip);
    const body = action === 'send' ? { email: ADMIN_EMAIL, type: 'sign-in' } : { email: ADMIN_EMAIL, otp: String(form.get('otp')), name: '管理者' };
    let delivered = false;
    let deliveryReason = 'auth-handler';
    const auth = authFor(request, env, async (environment, otp) => {
      delivered = await sendAdministratorLoginCode(environment, otp, reason => { deliveryReason = reason; });
      return delivered;
    });
    const result = await auth.handler(new Request(`${url.origin}/api/auth/${endpoint}`, { method: 'POST', headers, body: JSON.stringify(body) }));
    if (action === 'send') {
      await finishLoginEmail(env.ADMIN_CONTACTS, reservation, delivered, deliveryReason);
      if (!result.ok || !delivered) return loginPage('確認コードを送信できませんでした。10秒後にもう一度お試しください。',503,10);
      return loginPage('確認コードを送信しました。受信トレイをご確認ください。5分以内に入力できます。再送は30秒後から可能です。');
    }
    if (!result.ok) return loginPage('確認コードが一致しないか、有効期限が切れています。', 400);
    const redirect = response(null, 303, { Location: destination });
    for (const cookie of result.headers.getSetCookie()) redirect.headers.append('Set-Cookie', cookie);
    return redirect;
  } catch {
    try { await finishLoginEmail(env.ADMIN_CONTACTS, reservation, false, 'auth-handler'); } catch {}
    return loginPage('認証処理を完了できませんでした。時間をおいてお試しください。',503);
  }
}
