import { betterAuth } from 'better-auth';
import { emailOTP } from 'better-auth/plugins/email-otp';
import { APIError } from 'better-auth/api';
import { sendAdministratorLoginCode } from './contact-replies.mjs';

export const ADMIN_EMAIL = 'manjumoto.daishi@senpai-lab.com';
const ORIGINS = ['https://senpai-lab.com', 'https://senpai-lab.pages.dev'];

export function emailAuthReady(request, env) {
  return ORIGINS.includes(new URL(request.url).origin) &&
    typeof env.ADMIN_AUTH_SECRET === 'string' && env.ADMIN_AUTH_SECRET.length >= 32 &&
    Boolean(env.ADMIN_CONTACTS?.prepare && env.CONTACT_GMAIL_CLIENT_ID && env.CONTACT_GMAIL_CLIENT_SECRET && env.CONTACT_GMAIL_REFRESH_TOKEN);
}

export function createEmailAuth(database, secret, origin, sendCode = sendAdministratorLoginCode, env = {}) {
  const checkUser = async user => {
    if (user.email !== ADMIN_EMAIL || user.emailVerified !== true) throw new APIError('FORBIDDEN');
  };
  return betterAuth({
    appName: 'senpai-lab 管理画面',
    baseURL: origin,
    secret,
    database,
    trustedOrigins: [origin],
    user: { modelName: 'admin_auth_user' },
    session: { modelName: 'admin_auth_session', expiresIn: 8 * 3600, disableSessionRefresh: true },
    account: { modelName: 'admin_auth_account' },
    verification: { modelName: 'admin_auth_verification' },
    rateLimit: { enabled: true, storage: 'database', modelName: 'admin_auth_rate_limit', window: 60, max: 20 },
    advanced: { useSecureCookies: true, ipAddress: { ipAddressHeaders: ['cf-connecting-ip'] } },
    logger: { disabled: true },
    databaseHooks: { user: { create: { before: checkUser }, update: { before: async user => {
      if (user.email !== undefined && user.email !== ADMIN_EMAIL) throw new APIError('FORBIDDEN');
    } } } },
    plugins: [emailOTP({
      otpLength: 8, expiresIn: 300, allowedAttempts: 5, storeOTP: 'hashed',
      async sendVerificationOTP({ email, otp, type }) {
        if (email !== ADMIN_EMAIL || type !== 'sign-in') throw new APIError('FORBIDDEN');
        if (!await sendCode(env, otp)) throw new APIError('SERVICE_UNAVAILABLE');
      },
    })],
  });
}

export function authFor(request, env, sendCode = sendAdministratorLoginCode) {
  return createEmailAuth(env.ADMIN_CONTACTS, env.ADMIN_AUTH_SECRET, new URL(request.url).origin, sendCode, env);
}

export async function emailAdministrator(request, env) {
  if (!emailAuthReady(request, env) || !request.headers.get('Cookie')) return false;
  try {
    const session = await authFor(request, env).api.getSession({ headers: request.headers });
    return session?.user.email === ADMIN_EMAIL && session.user.emailVerified === true;
  } catch { return false; }
}

// 送信先は1名だけ。IP単位の制限に加え、全リクエスト共通で1分間隔・1日10通までに抑える。
export async function reserveLoginEmail(database, now = Date.now()) {
  const day = Math.floor(now / 86_400_000);
  const row = await database.prepare(`INSERT INTO admin_login_send_limit (name, day, count, sent_at)
    VALUES ('administrator', ?, 1, ?) ON CONFLICT(name) DO UPDATE SET
    day=excluded.day, count=CASE WHEN admin_login_send_limit.day=excluded.day THEN admin_login_send_limit.count+1 ELSE 1 END,
    sent_at=excluded.sent_at WHERE admin_login_send_limit.sent_at<=excluded.sent_at-60000
    AND (admin_login_send_limit.day<>excluded.day OR admin_login_send_limit.count<10) RETURNING count`)
    .bind(day, now).first();
  return Boolean(row);
}
