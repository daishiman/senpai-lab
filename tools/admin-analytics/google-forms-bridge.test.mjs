import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import schema from './intake-form.json' with { type: 'json' };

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

test('公開フォームの質問IDに対応し、複数選択と未回答を保持して管理画面に送る', () => {
  const specs = schema.sections.flatMap(section => section.items);
  const fixture = {
    name: '確認用担当者', company: '確認用事業者', role: 'AI・DX・IT担当',
    email: 'sample@example.invalid', message: '日報の改善について相談したい',
    services: ['AI導入・業務改善支援', 'AIの使い方相談・研修'],
    ai_tools: ['Claude Code', 'Codex', '自社開発ツール'],
    meeting: 'オンラインで相談したい', intent: ['業務の自動化・仕組み化'],
    ai_stage: '業務で一部利用している',
  };
  const items = specs.map(spec => ({
    getId: () => spec.verifiedId ?? spec.existingId,
    getTitle: () => spec.title,
    getType: () => spec.type,
  }));
  const itemResponses = specs.flatMap((spec, index) => spec.key in fixture ? [{
    getItem: () => items[index], getResponse: () => fixture[spec.key],
  }] : []);
  const sandbox = { FormApp: { getActiveForm: () => ({ getItems: () => items, getTitle: () => '確認用フォーム' }) } };
  vm.runInNewContext(readFileSync(new URL('./google-forms-bridge.gs', import.meta.url), 'utf8'), sandbox);
  const id = key => String(specs.find(spec => spec.key === key).verifiedId ?? specs.find(spec => spec.key === key).existingId);
  const payload = JSON.parse(JSON.stringify(sandbox.extractPayload_({
    getItemResponses: () => itemResponses, getId: () => 'sample-intake', getTimestamp: () => new Date('2026-12-19T00:00:00Z'),
  }, { emailId: id('email'), bodyId: id('message'), nameId: id('name'), subjectId: id('services') })));
  assert.equal(payload.name, fixture.name);
  assert.equal(payload.email, fixture.email);
  assert.equal(payload.subject, fixture.services.join(', '));
  assert.match(payload.body, /日報の改善について相談したい/);
  assert.deepEqual(payload.metadata.answers.map(answer => answer.id), specs.map(spec => id(spec.key)));
  assert.deepEqual(payload.metadata.answers.find(answer => answer.id === id('ai_tools')).value, fixture.ai_tools);
  assert.equal(payload.metadata.answers.find(answer => answer.id === id('schedule')).value, '');
});
