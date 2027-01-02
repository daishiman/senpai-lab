import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import { intakeForm as schema } from './intake-form.mjs';
import site from '../../site/src/data/site.json' with { type: 'json' };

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
  const active = schema.sections.flatMap(section => section.items);
  const specs = active;
  const spec = key => specs.find(item => item.key === key);
  assert.equal(schema.sections.length, 4);
  assert.equal(active.length, 22);
  assert.equal(schema.retiredItems.length, 3);
  const itemId = spec => spec.verifiedId ?? spec.existingId;
  assert.equal(new Set(specs.map(itemId)).size, 22);
  assert.ok(specs.every(item => Number.isInteger(item.verifiedId)));
  assert.equal(spec('services').options.length, 4);
  assert.equal(spec('services').type, 'CHECKBOX');
  assert.equal(spec('services').other, true);
  assert.equal(spec('message').required, false);
  assert.equal(spec('recognition_paths').options.length, 17);
  assert.deepEqual(spec('recognition_paths').options, ['Google検索','Google AI検索','ChatGPT検索','ChatGPT','Claude','Gemini','Grok','Bing検索','Microsoft Copilot','Yahoo!検索','その他のWeb検索','その他の生成AI','SNS','知人・取引先からの紹介','イベント・勉強会','その他','覚えていない・不明']);
  assert.equal(spec('recognition_paths').required, true);
  assert.equal(spec('tasks').required, true);
  assert.equal(spec('recognition_paths').type, 'CHECKBOX');
  assert.equal(spec('recognition_paths').other, false);
  assert.equal(spec('recognition_paths').verifiedId, 1479018867);
  assert.equal(spec('recognition_paths').introducedAt, '2026-12-21T06:25:02.886Z');
  assert.deepEqual(spec('ai_tools').options, [...site.toolPolicy.tools, '現在AIを利用していない', '分からない']);
  assert.equal(spec('ai_tools').other, true);
  assert.doesNotMatch(site.toolPolicy.tools.join('、'), /\bGroq\b/i);
  assert.equal(active.at(-1).key, 'additional_questions');
  assert.equal(spec('additional_questions').type, 'PARAGRAPH_TEXT');
  assert.equal(spec('additional_questions').required, false);
  assert.equal(spec('additional_questions').verifiedId, 968896357);
  assert.match(spec('meeting').help, /兵庫県内と大阪市周辺の方は、対面でもご相談いただけます/);
  assert.match(spec('meeting').help, /ほかの地域で対面をご希望の場合/);
  assert.doesNotMatch(spec('meeting').help, /伺います/);
  // 相談は対面かオンラインで受ける。メールだけの相談は選択肢でも補足でも案内しない。
  assert.ok(spec('meeting').options.every(option => !option.includes('メール')));
  assert.doesNotMatch(spec('meeting_location').help, /メール/);
  assert.match(spec('meeting').help, /オンラインでのご相談は全国から/);
  assert.ok(spec('meeting').help.includes(site.contact.initialConsultation));
  assert.ok(spec('meeting').help.includes(site.contact.meeting));
  assert.doesNotMatch(spec('meeting').help, /交通費もいただきません|出張費等をご相談/);
  assert.ok(spec('meeting_location').help.includes(site.contact.schedule.locationInstruction));
  assert.ok(spec('candidate_1').help.includes(site.contact.schedule.candidateInstruction));
  assert.equal(active.filter(item => item.validation === 'hour-slot').length, 5);
  const fixture = {
    name: '確認用担当者', company: '確認用事業者', role: 'AI・ITや業務改善の担当',
    email: 'sample@example.invalid', message: '日報の改善について相談したい',
    services: [spec('services').options[1], spec('services').options[2]],
    ai_tools: ['Claude Code', 'Codex', '自社開発ツール'],
    meeting: spec('meeting').options[0], candidate_1: '2026/12/22 10:00〜11:00',
    candidate_3: '2026/12/23 14:00〜15:00', meeting_location: 'JR明石駅周辺', intent: [spec('intent').options[3]],
    ai_stage: '業務で一部利用している',
    recognition_paths: [spec('recognition_paths').options[0], spec('recognition_paths').options[2], spec('recognition_paths').options[12]],
    additional_questions: '社員研修の参加人数について知りたい',
  };
  const items = specs.map(spec => ({
    getId: () => itemId(spec),
    getTitle: () => spec.title,
    getType: () => spec.type,
  }));
  const itemResponses = specs.flatMap((spec, index) => spec.key in fixture ? [{
    getItem: () => items[index], getResponse: () => fixture[spec.key],
  }] : []);
  const sandbox = { FormApp: { getActiveForm: () => ({ getItems: () => items, getTitle: () => '確認用フォーム' }) } };
  vm.runInNewContext(readFileSync(new URL('./google-forms-bridge.gs', import.meta.url), 'utf8'), sandbox);
  const id = key => String(itemId(specs.find(spec => spec.key === key)));
  const extract = () => JSON.parse(JSON.stringify(sandbox.extractPayload_({
    getItemResponses: () => itemResponses, getId: () => 'sample-intake', getTimestamp: () => new Date('2026-12-19T00:00:00Z'),
  }, { emailId: id('email'), bodyId: id('message'), nameId: id('name'), subjectId: id('services') })));
  const payload = extract();
  assert.equal(payload.sendReceipt, false);
  assert.equal(payload.name, fixture.name);
  assert.equal(payload.email, fixture.email);
  assert.equal(payload.subject, fixture.services.join(', '));
  assert.match(payload.body, /日報の改善について相談したい/);
  assert.deepEqual(payload.metadata.answers.map(answer => answer.id), specs.map(spec => id(spec.key)));
  assert.deepEqual(payload.metadata.answers.find(answer => answer.id === id('ai_tools')).value, fixture.ai_tools);
  assert.deepEqual(payload.metadata.answers.find(answer => answer.id === id('recognition_paths')).value, fixture.recognition_paths);
  assert.ok(payload.metadata.answers.every(answer => !schema.retiredItems.some(item => String(item.verifiedId) === answer.id)));
  assert.equal(payload.metadata.answers.find(answer => answer.id === id('candidate_1')).value, fixture.candidate_1);
  assert.equal(payload.metadata.answers.find(answer => answer.id === id('candidate_2')).value, '');
  assert.equal(payload.metadata.answers.find(answer => answer.id === id('candidate_3')).value, fixture.candidate_3);
  assert.equal(payload.metadata.answers.find(answer => answer.id === id('meeting_location')).value, fixture.meeting_location);
  assert.equal(payload.metadata.answers.find(answer => answer.id === id('additional_questions')).value, fixture.additional_questions);
  assert.ok(payload.body.includes(fixture.additional_questions));

  // Apps Scriptは未回答の段落項目を空文字で返す。必須の選択項目から相談本文を生成できる。
  fixture.message = '';
  fixture.additional_questions = '';
  const selectionOnly = extract();
  assert.equal(selectionOnly.subject, fixture.services.join(', '));
  assert.equal(selectionOnly.metadata.answers.find(answer => answer.id === id('message')).value, '');
  assert.equal(selectionOnly.metadata.answers.find(answer => answer.id === id('additional_questions')).value, '');
  assert.ok(selectionOnly.body.trim());
  assert.ok(selectionOnly.body.includes(`${spec('intent').title}：${fixture.intent[0]}`));
  assert.doesNotMatch(selectionOnly.body, /日報の改善について相談したい/);
});


test('受付メールの有効化は開始日時を維持し、開始前の回答は自動送信しない', () => {
  const props = new Map([['WEBHOOK_URL','https://senpai-lab.com/api/contact/google-form'],['FORM_SECRET','x'.repeat(32)],['EMAIL_ITEM_ID','2'],['MESSAGE_ITEM_ID','1']]);
  const fields = [{getId:()=>1,getTitle:()=> '相談内容',getType:()=> 'TEXT'},{getId:()=>2,getTitle:()=> '返信メール',getType:()=> 'TEXT'}];
  const form = {description:'ご相談を受け付けています。',getId:()=> '1aZ7-6BDARS9QaUOMTT6S6hra8FjB6Ts8znByJvmJ78A',getItems:()=>fields,getTitle:()=> 'フォーム',getDescription(){return this.description;},setDescription(value){this.description=value;},setConfirmationMessage(value){this.message=value;}};
  const sandbox = {FormApp:{getActiveForm:()=>form},PropertiesService:{getScriptProperties:()=>({getProperty:key=>props.get(key),setProperty:(key,value)=>props.set(key,value)})},LockService:{getScriptLock:()=>({tryLock:()=>true,releaseLock:()=>{}})},Logger:{log:()=>{}}};
  vm.runInNewContext(readFileSync(new URL('./google-forms-intake.gs', import.meta.url),'utf8').replace('/* INTAKE_SCHEMA */',JSON.stringify(schema)),sandbox);
  vm.runInNewContext(readFileSync(new URL('./google-forms-bridge.gs',import.meta.url),'utf8'),sandbox);
  const setMessage=form.setConfirmationMessage;
  form.setConfirmationMessage=()=>{throw new Error('設定の保存失敗');};
  assert.throws(()=>sandbox.enableFormReceipts(),/設定の保存失敗/);
  assert.equal(props.has('FORM_RECEIPT_FROM'),false);
  form.setConfirmationMessage=setMessage;
  sandbox.enableFormReceipts();
  const started=props.get('FORM_RECEIPT_FROM');
  sandbox.enableFormReceipts();
  assert.equal(props.get('FORM_RECEIPT_FROM'),started);
  assert.equal(form.description.split('回答内容の控え').length,2);
  assert.equal(form.message, schema.confirmation+'\n'+schema.receiptNotice);
  const payload=timestamp=>sandbox.extractPayload_({getItemResponses:()=>fields.map(item=>({getItem:()=>item,getResponse:()=> '回答'})),getId:()=> 'id',getTimestamp:()=>new Date(timestamp)},sandbox.getConfig_());
  assert.equal(payload(Date.parse(started)-1).sendReceipt,false);
  assert.equal(payload(Date.parse(started)).sendReceipt,true);
  assert.equal(payload(Date.parse(started)+1).sendReceipt,true);
  form.getId=()=> 'unrelated';
  assert.throws(()=>sandbox.enableFormReceipts(),/対象の相談フォーム/);
});
