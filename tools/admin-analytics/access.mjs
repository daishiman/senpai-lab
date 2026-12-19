// Access が発行したアプリ用 JWT を毎回検証する。ヘッダーの存在だけでは認可しない。
function decode(segment) {
  if (!/^[A-Za-z0-9_-]+$/.test(segment)) throw new Error('不正な JWT');
  return Uint8Array.from(atob(segment.replace(/-/g, '+').replace(/_/g, '/')), char => char.charCodeAt(0));
}

function parse(segment) {
  return JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(decode(segment)));
}

export async function isAdministrator(request, env, fetchKeys = fetch, now = Date.now() / 1000) {
  const issuer = env.ADMIN_ACCESS_ISSUER;
  const origin = new URL(request.url).origin;
  const audience = origin === 'https://senpai-lab.com' ? env.ADMIN_ACCESS_AUD
    : origin === 'https://senpai-lab.pages.dev' ? env.ADMIN_ACCESS_PAGES_AUD : undefined;
  const allowed = typeof env.ADMIN_EMAILS === 'string'
    ? env.ADMIN_EMAILS.split(',').map(email => email.trim().toLowerCase()).filter(Boolean) : [];
  if (!/^https:\/\/[a-z0-9][a-z0-9-]*\.cloudflareaccess\.com$/.test(issuer ?? '') ||
      typeof audience !== 'string' || !audience.trim() || !allowed.length ||
      allowed.some(email => !/^[^\s@*]+@[^\s@*]+\.[^\s@*]+$/.test(email))) return false;
  // 本番の2ホストのみ、各Accessアプリに明示的に設定されたAUDで認可する。
  // 任意の別名・プレビューURLにはAUDが存在せず、上の検証で拒否される。
  const token = request.headers.get('Cf-Access-Jwt-Assertion');
  if (!token || token.length > 16_384) return false;
  try {
    const parts = token.split('.');
    if (parts.length !== 3) return false;
    const [header, payload, signature] = parts;
    const metadata = parse(header);
    const claims = parse(payload);
    if (metadata.alg !== 'RS256' || typeof metadata.kid !== 'string' ||
        claims.iss !== issuer || !Array.isArray(claims.aud) || !claims.aud.includes(audience) ||
        claims.type !== 'app' || typeof claims.exp !== 'number' || claims.exp <= now ||
        typeof claims.iat !== 'number' || claims.iat > now + 60 ||
        (claims.nbf !== undefined && (typeof claims.nbf !== 'number' || claims.nbf > now)) ||
        typeof claims.email !== 'string' || !allowed.includes(claims.email.toLowerCase())) return false;
    const result = await fetchKeys(`${issuer}/cdn-cgi/access/certs`, {
      // 本番の互換日付でも認証用HTTPSリクエストの転送を追わない。
      redirect: 'manual', signal: AbortSignal.timeout(5000),
      cf: { cacheEverything: true, cacheTtl: 300 },
    });
    if (!result.ok) return false;
    const { keys } = await result.json();
    const key = keys.find(item => item.kid === metadata.kid && item.kty === 'RSA' && item.alg === 'RS256');
    if (!key) return false;
    const publicKey = await crypto.subtle.importKey('jwk', key,
      { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' }, false, ['verify']);
    return await crypto.subtle.verify('RSASSA-PKCS1-v1_5', publicKey, decode(signature),
      new TextEncoder().encode(`${header}.${payload}`));
  } catch {
    return false;
  }
}
