import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';

// サイト側で導入済みのDOM実装を使い、注入する関数を実際の画面と同じ構造で確かめる。
const {parseHTML} = createRequire(new URL('../../../site/package.json', import.meta.url))('linkedom');

const worker = readFileSync(new URL('./worker.js', import.meta.url), 'utf8');
const NO_SOURCE = '回答は確認しましたがWeb検索表示または引用元URLを確認できません';
const body = '公開検索で取得した回答の検査用本文。'.repeat(8);

function browser(observation, {tabError = false, account, replies = [], build = '1.2.0-0123456789ab'} = {}) {
  let time = 0;
  const closed = [];
  const sent = [];
  const reloads = [];
  const tabReloads = [];
  const event = {addListener() {}};
  const context = vm.createContext({
    URLSearchParams,
    Date: {now: () => time},
    setTimeout(callback, ms) { time += ms; callback(); },
    chrome: {
      tabs: {
        async create() { if (tabError) throw new Error('private-account@example.com'); return {id: 42}; },
        async get() { return {status: 'complete', url: 'https://chatgpt.com/'}; },
        async reload(id) { tabReloads.push(id); },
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
  return {context, closed, sent, reloads, tabReloads};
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

// linkedomに無い表示判定だけを補う。hidden属性と、背景タブで演出を待つ.pendingを画面に出ていない要素とする。
function page(url, html) {
  const {window, document} = parseHTML(`<html><head><title></title></head><body>${html}</body></html>`);
  const concealed = element => !!element.closest('[hidden], .pending');
  const shownText = node => node.nodeType === 3 ? node.textContent : node.nodeType === 1 && !concealed(node) ? [...node.childNodes].map(shownText).join('') : '';
  Object.defineProperty(window.HTMLElement.prototype, 'getClientRects', {configurable: true, value() { return concealed(this) ? [] : [{}]; }});
  Object.defineProperty(window.HTMLElement.prototype, 'innerText', {configurable: true, get() { return shownText(this); }});
  const {context} = browser(() => ({}));
  Object.assign(context, {document, location: new URL(url), getComputedStyle: () => ({visibility: 'visible'}), URL});
  return (operation, argument) => JSON.parse(JSON.stringify(context.observe(operation, argument)));
}
const selectors = vm.runInContext('Object.fromEntries(Object.entries(APPS).map(([name, app]) => [name, app[1]]))', browser(() => ({})).context);

test('ChatGPTの現在の画面で回答、出典、生成中の表示を読み取る', () => {
  const turn = stop => `<main>${stop}<div data-markdown-text-style="assistant-message"><p>${body}<button aria-label="出典：example.com">example.com</button><a href="https://example.com/a">example.com</a></p></div></main>`;
  const observe = page('https://chatgpt.com/c/1', turn(''));
  const result = observe('answer', selectors['chatgpt-web']);
  assert.ok(result.text.startsWith(body));
  assert.deepEqual([result.searchVisible, result.generating, result.links], [true, false, ['https://example.com/a']]);
  assert.equal(page('https://chatgpt.com/c/1', turn('<button aria-label="停止"></button>'))('answer', selectors['chatgpt-web']).generating, true);
});

test('Grokは検索経過ではなく回答本文だけを読み、検索中は生成中と判定する', () => {
  const turn = (answer, stop = '') => `<main><div data-testid="assistant-message"><button data-testid="tool-call-expand">検索したウェブ, 7ページを閲覧しました 58 ソース</button>${answer}</div>${stop}</main>`;
  assert.deepEqual(page('https://grok.com/c/1', turn('', '<button data-testid="composer-stop" aria-label="停止"></button>'))('answer', selectors['grok-web']), {generating: true});
  const result = page('https://grok.com/c/1', turn(`<div data-response-markdown="true"><p>${body}<a href="https://example.com/g">根拠</a></p></div>`))('answer', selectors['grok-web']);
  assert.equal(result.text, body + '根拠');
  assert.deepEqual([result.searchVisible, result.generating, result.links], [true, false, ['https://example.com/g']]);
});

test('Geminiは回答内で表示演出を待つ本文と引用だけを読み取る', () => {
  const html = `<main><p class="pending">回答の外にある文</p><model-response><message-content><div class="markdown"><p>冒頭。</p><h3 class="pending">見出し</h3>
    <p class="pending"><span class="citation-1 citation-end-1">${body}</span><a href="https://example.com/m">根拠</a></p></div></message-content><div hidden><a href="https://example.com/hidden">隠れた項目</a></div></model-response></main>`;
  const result = page('https://gemini.google.com/app/1', html)('answer', selectors['gemini-web']);
  assert.equal(result.text, `冒頭。\n見出し\n${body}根拠`);
  assert.deepEqual([result.searchVisible, result.generating, result.links], [true, false, ['https://example.com/m']]);
  // 他の媒体では、画面に出ていない要素を読まない。
  assert.equal(page('https://chatgpt.com/c/1', `<div data-markdown-text-style="assistant-message">見える文<p class="pending">${body}</p></div>`)('answer', selectors['chatgpt-web']).text, '見える文');
});

test('Claudeの引用表示を検索の根拠として確認する', () => {
  const html = `<main><div data-testid="assistant-message"><div data-is-streaming="false"><div class="standard-markdown">${body}<span data-citations=""><a href="https://example.com/c">example</a></span></div></div></div></main>`;
  const result = page('https://claude.ai/chat/1', html)('answer', selectors['claude-web']);
  assert.deepEqual([result.searchVisible, result.generating, result.links], [true, false, ['https://example.com/c']]);
  assert.deepEqual(page('https://claude.ai/chat/1', '<main></main><button aria-label="応答を停止"></button>')('answer', selectors['claude-web']), {generating: true});
  assert.equal(page('https://claude.ai/chat/1', html.replace(' data-citations=""', ''))('answer', selectors['claude-web']).searchVisible, false);
});

test('Claudeだけ、生成の終了後も回答が現れない場合に一度だけタブを読み込み直す', async () => {
  for (const [provider, expected] of [['claude-web', [42]], ['chatgpt-web', []]]) {
    let generating = 10;
    const target = browser(operation => {
      if (operation !== 'answer') return normalInput(operation);
      if (generating-- > 0) return {generating: true};
      return target.tabReloads.length ? {text: body, generating: false, searchVisible: true, links: ['https://example.com/c']} : {generating: false};
    });
    const run = target.context.runTask({provider, text: '企業の公開質問'}, 'private-account@example.com');
    if (expected.length) assert.equal((await run).text, body);
    else await assert.rejects(run, {diagnostic: 'answer-unconfirmed'});
    assert.deepEqual(target.tabReloads, expected);
  }
  const silent = browser(operation => operation === 'answer' ? {generating: false} : normalInput(operation));
  await assert.rejects(silent.context.runTask({provider: 'claude-web', text: '企業の公開質問'}, 'private-account@example.com'), {diagnostic: 'answer-unconfirmed'});
  assert.deepEqual(silent.tabReloads, [42]);
});

test('Googleからログアウトしている状態を、アカウントの不一致と区別する', () => {
  const url = 'https://www.google.com/search?q=1';
  for (const operation of ['google', 'ai-mode-link']) {
    assert.deepEqual(page(url, '<a>ログイン</a>')(operation, 'work@example.com'), {error: '仕事用ChromeでGoogleへのログインが必要です'});
    assert.deepEqual(page(url, '<a aria-label="Google アカウント: other@example.com">他</a>')(operation, 'work@example.com'), {accountConfirmed: false});
  }
});
