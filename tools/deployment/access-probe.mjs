// CIと定期監視で、未認証時の管理者ページへのアクセス制限を同じ条件で点検する。
export const ADMIN_ROUTES = ['/admin/analytics', '/admin/analytics/'];

export function isPublicOrigin(origin) {
  return typeof origin === 'string' && /^https:\/\/(?:senpai-lab\.com|[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.pages\.dev)$/.test(origin);
}

export function headRequestOptions(userAgent = 'senpai-lab-cloud-health/1.0') {
  return {
    method: 'HEAD',
    redirect: 'manual',
    signal: AbortSignal.timeout(8000),
    headers: { 'User-Agent': userAgent, 'Cache-Control': 'no-cache' },
  };
}

const redirectStatus = [301, 302, 303, 307, 308];

export async function probeAdminAccess(origin, path, { issuer = '', emailAuth = false, fetcher = fetch, userAgent } = {}) {
  const started = Date.now();
  const customDomain = origin === 'https://senpai-lab.com';
  const result = (ok, httpStatus, detail) => ({
    label: path, status: ok ? 'ok' : 'fail', http_status: httpStatus, elapsed_ms: Date.now() - started, detail,
  });
  if (!isPublicOrigin(origin) || !ADMIN_ROUTES.includes(path) ||
      (issuer !== '' && (typeof issuer !== 'string' || !/^https:\/\/[a-z0-9][a-z0-9-]*\.cloudflareaccess\.com$/.test(issuer)))) {
    return result(false, null, '管理者ページの点検設定が不正です');
  }
  if (customDomain && !issuer && !emailAuth) return result(false, null, '独自ドメインのAccess発行者の設定を確認してください');

  let current = path;
  try {
    for (let attempt = 0; attempt < 2; attempt++) {
      const response = await fetcher(origin + current, headRequestOptions(userAgent));
      if ([401, 403].includes(response.status)) {
        return customDomain || emailAuth
          ? result(false, response.status, '未認証アクセスの拒否を確認済み。Accessログイン要求の確認待ちです')
          : result(true, response.status, '未認証アクセスの拒否を確認済み');
      }
      if (!redirectStatus.includes(response.status)) return result(false, response.status, '未認証アクセスの拒否を確認できません');

      // Locationは認証用の値を含む場合があるため記録せず、許可した転送先だけを判定する。
      const location = response.headers.get('Location');
      let target;
      try {
        if (!location) throw Error('Locationなし');
        target = new URL(location, origin + current);
      } catch {
        return result(false, response.status, '転送先のURLを確認できません');
      }
      if (target.protocol !== 'https:' || target.username || target.password || target.hash) {
        return result(false, response.status, '許可されていない転送先です');
      }
      if (emailAuth && [302, 303].includes(response.status) && target.origin === origin && target.pathname === '/admin/login/' && !target.search) {
        const login = await fetcher(origin + '/admin/login/', headRequestOptions(userAgent));
        const privatePage = login.status === 200 && /no-store/i.test(login.headers.get('Cache-Control') ?? '') && /noindex/i.test(login.headers.get('X-Robots-Tag') ?? '');
        return result(privatePage, response.status, privatePage ? 'メール認証のログイン要求を確認済み' : 'ログイン画面の取得・公開除外を確認できません');
      }
      if (customDomain && [302, 303].includes(response.status) &&
          target.origin === issuer && /^\/cdn-cgi\/access\/login(?:\/|$)/.test(target.pathname)) {
        return result(true, response.status, 'Accessのログイン要求を確認済み');
      }
      if (attempt === 0 && target.origin === origin && ADMIN_ROUTES.includes(target.pathname) &&
          target.pathname !== current && !target.search) {
        current = target.pathname;
        continue;
      }
      return result(false, response.status, '許可されていない転送先です');
    }
  } catch {
    return result(false, null, 'HTTP応答を取得できません');
  }
  return result(false, null, '管理者ページの点検を完了できません');
}
