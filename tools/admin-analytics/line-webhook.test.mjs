import test from 'node:test';
import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import { createContactFixtureDb } from './contact-fixture.mjs';
import { onRequest as webhook } from '../../functions/api/contact/line-webhook.js';

const secret = 'fixture-channel-secret';
const url = 'https://senpai-lab.com/api/contact/line-webhook';
const at = Date.UTC(2026, 11, 19);
function request(body, signature = createHmac('sha256', secret).update(body).digest('base64')) {
  return new Request(url, { method: 'POST', body, headers: signature ? { 'x-line-signature': signature } : {} });
}

test('LINE受信APIは署名・入力形式・DBの前提条件を検証する', async () => {
  const { env } = createContactFixtureDb();
  env.LINE_CHANNEL_SECRET = secret;
  const body = JSON.stringify({ events: [] });
  assert.equal((await webhook({ request: new Request(url), env })).status, 405);
  assert.equal((await webhook({ request: request(body), env: { ...env, LINE_CHANNEL_SECRET: '' } })).status, 503);
  assert.equal((await webhook({ request: request(body), env: { ...env, LINE_CHANNEL_SECRET: 12 } })).status, 503);
  assert.equal((await webhook({ request: request(body), env: { ...env, ADMIN_CONTACTS: undefined } })).status, 503);
  for (const invalid of [null, '!!!', 'YQ==', Buffer.alloc(32).toString('base64')]) {
    assert.equal((await webhook({ request: request(body, invalid), env })).status, 401);
  }
  assert.equal((await webhook({ request: request('x'.repeat(1_000_001)), env })).status, 413);
  for (const invalid of ['not JSON', 'null', '{"events":{}}']) {
    assert.equal((await webhook({ request: request(invalid), env })).status, 400);
  }
  assert.equal((await webhook({ request: request(body), env })).status, 200);
});

test('LINE受信の形式・プロフィール・転送失敗を処理する', async t => {
  const { env, db } = createContactFixtureDb();
  env.LINE_CHANNEL_SECRET = secret;
  env.LINE_CHANNEL_ACCESS_TOKEN = 'fixture-token';
  const send = (events, targetEnv = env) => webhook({ request: request(JSON.stringify({ events })), env: targetEnv });
  const event = (id, msg, userId = 'U-sample') => ({ type: 'message', timestamp: at, webhookEventId: `evt-${id}`,
    source: { type: 'user', userId }, message: { id, ...msg } });
  const formats = [
    [{ type: 'text' }, ''], [{ type: 'image' }, '（画像）'], [{ type: 'video' }, '（動画）'],
    [{ type: 'audio' }, '（音声）'], [{ type: 'file', fileName: '資料.pdf' }, '（ファイル: 資料.pdf）'],
    [{ type: 'file' }, '（ファイル: 不明）'], [{ type: 'sticker' }, '（スタンプ）'],
    [{ type: 'location', title: '事務所', address: '明石市' }, '（位置情報: 事務所 明石市）'],
    [{ type: 'location' }, '（位置情報:  ）'], [{ type: 'custom' }, '（custom）'], [{}, '（不明な形式）'],
  ];
  t.mock.method(globalThis, 'fetch', async input => {
    const user = String(input).split('/').at(-1);
    if (user === 'U-error') throw new Error('fixture error');
    if (user === 'U-denied') return Response.json({}, { status: 403 });
    if (user === 'U-no-name') return Response.json({});
    return Response.json({ displayName: '合成プロフィール' });
  });
  for (const [index, [message, expected]] of formats.entries()) {
    const id = `format-${index}`;
    assert.equal((await send([event(id, message)])).status, 200);
    assert.equal(db.prepare('SELECT body FROM contacts WHERE source_id=?').bind(id).first().body, expected);
  }
  assert.equal(db.prepare('SELECT line_display_name FROM people WHERE line_user_id=?').bind('U-sample').first().line_display_name, '合成プロフィール');
  for (const user of ['U-error', 'U-denied', 'U-no-name']) {
    assert.equal((await send([event(user, { type: 'text', text: 'プロフィール未取得でも受付' }, user)])).status, 200);
    assert.equal(db.prepare('SELECT name FROM contacts WHERE source_id=?').bind(user).first().name, '');
  }
  assert.equal((await send([{ ...event('ignored', { type: 'text' }), source: { type: 'group' } }, { type: 'message', source: { type: 'user' } }])).status, 200);
  assert.equal(db.prepare('SELECT id FROM contacts WHERE source_id=?').bind('ignored').first(), null);
  for (const type of ['follow', 'unfollow']) {
    assert.equal((await send([{ type, source: { type: 'user', userId: 'U-sample' }, timestamp: at, webhookEventId: `sample-${type}` }])).status, 200);
  }
  assert.equal((await send([event('failed', { type: 'text' })], { ...env, ADMIN_CONTACTS: { prepare() { throw new Error('fixture failure'); } } })).status, 503);
});
