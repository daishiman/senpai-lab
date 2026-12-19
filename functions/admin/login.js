import { ADMIN_EMAIL, authFor, emailAdministrator, emailAuthReady, reserveLoginEmail } from '../../tools/admin-analytics/email-auth.mjs';
import { document, response } from '../../tools/admin-analytics/dashboard.mjs';
import { escape } from '../../tools/admin-analytics/charts.mjs';
import { sendAdministratorLoginCode } from '../../tools/admin-analytics/contact-replies.mjs';

const destination = '/admin/analytics/?view=aio';
function loginPage(message = '', status = 200) {
  return response(document('管理者ログイン', `<section><h1>管理者ログイン</h1><p>登録済みの管理者メールに届く8桁の確認コードでログインします。</p>${message ? `<p role="status">${escape(message)}</p>` : ''}
    <form method="post" action="/admin/login/"><input type="hidden" name="action" value="send"><p><label for="email">管理者メールアドレス</label></p><input id="email" name="email" type="email" autocomplete="email" required><button type="submit">確認コードを送信</button></form>
    <form method="post" action="/admin/login/"><input type="hidden" name="action" value="verify"><p><label for="otp">確認コード（8桁）</label></p><input id="otp" name="otp" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{8}" maxlength="8" required><button type="submit">ログイン</button></form></section>`), status);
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
      if (!await reserveLoginEmail(env.ADMIN_CONTACTS)) return loginPage('送信回数の上限または再送待ちです。しばらく時間をおいてください。', 429);
    } else if (action !== 'verify' || !/^[0-9]{8}$/.test(String(form.get('otp') ?? ''))) {
      return loginPage('8桁の確認コードを入力してください。', 400);
    }
    const endpoint = action === 'send' ? 'email-otp/send-verification-otp' : 'sign-in/email-otp';
    const headers = new Headers({ 'Content-Type': 'application/json', Origin: url.origin });
    const ip = request.headers.get('CF-Connecting-IP');
    if (ip) headers.set('CF-Connecting-IP', ip);
    const body = action === 'send' ? { email: ADMIN_EMAIL, type: 'sign-in' } : { email: ADMIN_EMAIL, otp: String(form.get('otp')), name: '管理者' };
    let delivered = false;
    const auth = authFor(request, env, async (environment, otp) => {
      delivered = await sendAdministratorLoginCode(environment, otp);
      return delivered;
    });
    const result = await auth.handler(new Request(`${url.origin}/api/auth/${endpoint}`, { method: 'POST', headers, body: JSON.stringify(body) }));
    if (!result.ok || (action === 'send' && !delivered)) return loginPage(action === 'send' ? '確認コードを送信できませんでした。再送の間隔をあけてお試しください。' : '確認コードが一致しないか、有効期限が切れています。', 400);
    if (action === 'send') return loginPage('確認コードを送信しました。5分以内に入力してください。');
    const redirect = response(null, 303, { Location: destination });
    for (const cookie of result.headers.getSetCookie()) redirect.headers.append('Set-Cookie', cookie);
    return redirect;
  } catch { return loginPage('認証処理を完了できませんでした。時間をおいてお試しください。', 503); }
}
