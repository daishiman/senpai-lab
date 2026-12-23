import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const worker = readFileSync(new URL('./worker.js', import.meta.url), 'utf8');
const NO_SOURCE = '回答は確認しましたがWeb検索表示または引用元URLを確認できません';
const body = '公開検索で取得した回答の検査用本文。'.repeat(8);

function browser(observation, {tabError = false, account, replies = [], build = '1.2.0-0123456789ab'} = {}) {
  let time = 0;
  const closed = [];
  const sent = [];
  const reloads = [];
  const event = {addListener() {}};
  const context = vm.createContext({
    URLSearchParams,
    Date: {now: () => time},
    setTimeout(callback, ms) { time += ms; callback(); },
    chrome: {
      tabs: {
        async create() { if (tabError) throw new Error('private-account@example.com'); return {id: 42}; },
        async get() { return {status: 'complete', url: 'https://chatgpt.com/'}; },
        async remove(id) { closed.push(id); },
      },
      scripting: {async executeScript({args: [operation, argument]}) { return [{result: observation(operation, argument)}]; }},
      alarms: {async get() { return true; }, onAlarm: event},
      runtime: {
        onStartup: event, onInstalled: event,
        getManifest: () => ({version_name: build}),
        reload() { reloads.push(sent.length); },
        async sendNativeMessage(host, message) { sent.push(message); return replies.shift() ?? {}; },
      },
      identity: {async getProfileUserInfo() { return account ? {email: account} : {}; }},
    },
  });
  vm.runInContext(worker, context);
  return {context, closed, sent, reloads};
}

async function expectFailure(observation, diagnostic, {provider = 'chatgpt-web', message, tabError = false} = {}) {
  const {context, closed} = browser(observation, {tabError});
  await assert.rejects(context.runTask({provider, text: '企業の公開質問'}, 'private-account@example.com'), error => {
    assert.equal(error.diagnostic, diagnostic);
    if (message) assert.equal(error.message, message);
    assert.doesNotMatch(error.message, /private-account@example\.com|公開検索で取得した回答/);
    return true;
  });
  assert.deepEqual(closed, tabError ? [] : [42]);
}

const normalInput = operation => operation === 'input' ? {filled: true} : operation === 'send' ? {sent: true} : {};

test('タブ作成、入力、送信、認証、AIモード遷移の失敗を識別する', async () => {
  await expectFailure(() => ({}), 'tab-open-unconfirmed', {tabError: true});
  await expectFailure(() => ({}), 'input-unconfirmed');
  await expectFailure(operation => operation === 'input' ? {filled: true} : {}, 'send-unconfirmed');
  await expectFailure(() => ({error: '本人確認またはアクセス制限が要求されています'}), 'input-unconfirmed', {message: '本人確認またはアクセス制限が要求されています'});
  await expectFailure(() => ({accountConfirmed: false}), 'google-account-unconfirmed', {provider: 'google-ai-mode'});
  await expectFailure(() => ({accountConfirmed: true, moved: false}), 'ai-mode-navigation-unconfirmed', {provider: 'google-ai-mode'});
});

test('回答の有無、生成完了、文字数を識別し、いずれも成功にしない', async () => {
  await expectFailure(normalInput, 'answer-unconfirmed');
  await expectFailure(operation => operation === 'answer' ? {text: body, generating: true} : normalInput(operation), 'answer-completion-unconfirmed');
  await expectFailure(operation => operation === 'answer' ? {text: '短い回答', generating: false} : normalInput(operation), 'answer-length-insufficient');
});

test('検索表示と実リンクの未確認を識別し既存のNO_SOURCE値を保つ', async () => {
  for (const [result, diagnostic] of [
    [{searchVisible: false, links: []}, 'search-and-citation-unconfirmed'],
    [{searchVisible: false, links: ['https://example.com/']}, 'search-display-unconfirmed'],
    [{searchVisible: true, links: []}, 'citation-links-unconfirmed'],
  ]) {
    await expectFailure(operation => operation === 'answer' ? {text: body, ...result} : normalInput(operation), diagnostic, {message: NO_SOURCE});
  }
});

test('引用を確認した回答だけ成功し、既存の引用展開も動作する', async () => {
  const source = 'https://example.com/evidence';
  for (const citationPanel of [false, true]) {
    const {context, closed} = browser(operation => {
      if (operation === 'answer') return {text: body, searchVisible: !citationPanel, links: citationPanel ? [] : [source]};
      if (operation === 'open-citation') return {domain: 'example.com'};
      if (operation === 'citation-links') return {citationProof: true, links: [source]};
      return normalInput(operation);
    });
    const result = await context.runTask({provider: 'chatgpt-web', text: '企業の公開質問'}, 'private-account@example.com');
    assert.equal(result.text, body);
    assert.equal(result.searchVisible, true);
    assert.deepEqual(Array.from(result.links), [source]);
    assert.deepEqual(closed, [42]);
  }
});

test('ブラウザからの例外文に含まれる情報を返さない', async () => {
  await expectFailure(() => { throw new Error('private-account@example.com'); }, 'input-unconfirmed', {message: '検索画面の操作を確認できません'});
});

const settle = () => new Promise(resolve => setImmediate(resolve));

test('読み込み時の版を伝え、更新の指示を受けたときだけ質問せずに自分自身を読み込み直す', async () => {
  const updated = browser(() => ({}), {account: 'work@example.com', replies: [{reload: true}, {task: {provider: 'google'}}]});
  await settle();
  assert.deepEqual(updated.sent.map(({action, build}) => [action, build]), [['poll', '1.2.0-0123456789ab']]);
  assert.deepEqual(updated.reloads, [1]);
  for (const reply of [{}, {reload: 'yes'}]) {
    const current = browser(() => ({}), {account: 'work@example.com', replies: [reply]});
    await settle();
    assert.equal(current.sent.length, 1);
    assert.deepEqual(current.reloads, []);
  }
});
