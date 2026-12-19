import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

test('Webhookは受信APIの受付IDまで確認し、停泊ページや不完全な応答を同期済みにしない', () => {
  const item = (id, title) => ({ getId: () => id, getTitle: () => title, getType: () => 'TEXT' });
  const items = [item(1, '相談内容'), item(2, '返信用メール')];
  const response = {
    getItemResponses: () => items.map((field, index) => ({
      getItem: () => field, getResponse: () => ['確認用相談', 'sample@example.invalid'][index],
    })),
    getId: () => 'sample-response-id', getTimestamp: () => new Date('2026-12-19T00:00:00Z'),
  };
  let status = 200;
  let content = '<html>近日中に公開</html>';
  const sandbox = {
    FormApp: { getActiveForm: () => ({ getItems: () => items, getTitle: () => '確認用フォーム' }) },
    UrlFetchApp: { fetch: () => ({ getResponseCode: () => status, getContentText: () => content }) },
  };
  vm.runInNewContext(readFileSync(new URL('./google-forms-bridge.gs', import.meta.url), 'utf8'), sandbox);
  const config = { url: 'https://senpai-lab.com/api/contact/google-form', secret: 'test-secret', emailId: '2', bodyId: '1' };
  const send = () => sandbox.sendToWebhook_(response, config);
  assert.throws(send, /受付確認に失敗/);
  for (const body of [{}, { ok: true }, { ok: false, id: 'record' }, { ok: true, id: '' }]) {
    content = JSON.stringify(body);
    assert.throws(send, /受付確認に失敗/);
  }
  status = 503;
  assert.throws(send, /HTTP 503/);
  status = 200;
  content = JSON.stringify({ ok: true, id: 'record' });
  assert.doesNotThrow(send);
});
