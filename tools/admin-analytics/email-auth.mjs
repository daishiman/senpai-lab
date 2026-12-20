import { betterAuth } from 'better-auth';
import { emailOTP } from 'better-auth/plugins/email-otp';
import { APIError } from 'better-auth/api';
import { sendAdministratorLoginCode } from './contact-replies.mjs';
import site from '../../site/src/data/site.json' with { type: 'json' };

export const ADMIN_EMAIL = 'manjumoto.daishi@senpai-lab.com';
const LOGIN_MAIL_KEYS = ['CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN'];
const ORIGINS = ['https://senpai-lab.com', 'https://senpai-lab.pages.dev'];

// 問い合わせ返信用設定を変更せず、管理者認証用に確認済みのGmail資格情報を指定できる。
export function loginGmailEnv(env) {
  const dedicated = LOGIN_MAIL_KEYS.some(key => env[`ADMIN_GMAIL_${key}`]);
  if (!dedicated) return env;
  return { ...env, ...Object.fromEntries(LOGIN_MAIL_KEYS.map(key => [`CONTACT_GMAIL_${key}`, env[`ADMIN_GMAIL_${key}`]])) };
}

export function emailAuthReady(request, env) {
  const mail = loginGmailEnv(env);
  return ORIGINS.includes(new URL(request.url).origin) &&
    typeof env.ADMIN_AUTH_SECRET === 'string' && env.ADMIN_AUTH_SECRET.length >= 32 &&
    Boolean(env.ADMIN_CONTACTS?.prepare && mail.CONTACT_GMAIL_CLIENT_ID && mail.CONTACT_GMAIL_CLIENT_SECRET && mail.CONTACT_GMAIL_REFRESH_TOKEN);
}

export function createEmailAuth(database, secret, origin, sendCode = sendAdministratorLoginCode, env = {}) {
  const checkUser = async user => {
    if (user.email !== ADMIN_EMAIL || user.emailVerified !== true) throw new APIError('FORBIDDEN');
  };
  return betterAuth({
    appName: `${site.brand} 管理画面`,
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
  return createEmailAuth(env.ADMIN_CONTACTS, env.ADMIN_AUTH_SECRET, new URL(request.url).origin, sendCode, loginGmailEnv(env));
}

export async function emailAdministrator(request, env) {
  if (!emailAuthReady(request, env) || !request.headers.get('Cookie')) return false;
  try {
    const session = await authFor(request, env).api.getSession({ headers: request.headers });
    return session?.user.email === ADMIN_EMAIL && session.user.emailVerified === true;
  } catch { return false; }
}

// 送信処理中は再送を競合させない。正常送信後30秒、失敗後10秒、1日10回（日本時間）まで。
const DAILY_LIMIT = 10;
const loginDay = now => Math.floor((now + 9 * 3600_000) / 86_400_000);
const nextAvailable = `CASE last_outcome WHEN 'sending' THEN sent_at+90000
    WHEN 'failed' THEN COALESCE(last_finished_at,sent_at)+10000
    ELSE COALESCE(last_finished_at,sent_at)+30000 END`;

export async function reserveLoginEmail(database, now = Date.now()) {
  const day = loginDay(now);
  const row = await database.prepare(`INSERT INTO admin_login_send_limit (name, day, count, sent_at, last_outcome)
    VALUES ('administrator', ?, 1, ?, 'sending') ON CONFLICT(name) DO UPDATE SET
    day=excluded.day, count=CASE WHEN admin_login_send_limit.day=excluded.day THEN admin_login_send_limit.count+1 ELSE 1 END,
    sent_at=excluded.sent_at,last_outcome='sending',last_reason=NULL,last_finished_at=NULL
    WHERE (${nextAvailable})<=excluded.sent_at AND (admin_login_send_limit.day<>excluded.day OR admin_login_send_limit.count<?) RETURNING count`)
    .bind(day, now, DAILY_LIMIT).first();
  if (row) return { allowed: true, time: now, count: row.count };
  const previous = await database.prepare(`SELECT day,count,last_outcome,(${nextAvailable}) AS next_at FROM admin_login_send_limit WHERE name='administrator'`).first();
  if (previous?.day === day && previous.count >= DAILY_LIMIT) return {allowed:false,reason:'daily',count:previous.count};
  return {allowed:false,reason:previous?.last_outcome === 'sending' ? 'sending' : 'wait',
    seconds:Math.max(1, Math.ceil(((previous?.next_at ?? now+10000)-now)/1000)), count:previous?.count ?? 0};
}

export async function finishLoginEmail(database, reservation, delivered, reason, now = Date.now()) {
  if (!reservation?.allowed) return;
  const safeReason = typeof reason === 'string' && /^[a-z0-9-]{1,60}$/.test(reason) ? reason : 'auth-handler';
  await database.prepare(`UPDATE admin_login_send_limit SET last_outcome=?,last_reason=?,last_finished_at=?
    WHERE name='administrator' AND sent_at=? AND last_outcome='sending'`)
    .bind(delivered ? 'sent' : 'failed',delivered ? null : safeReason,now,reservation.time).run();
}
