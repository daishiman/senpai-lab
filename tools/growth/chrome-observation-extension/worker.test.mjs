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
  const updated = browser(() => ({}), {account: 'work@example.com', replies: [{reload: true}, {task: {provider: 'google-incognito'}}]});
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
  document.execCommand = (command, _, text) => { document.querySelector('[contenteditable="true"]').textContent = text; return true; };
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
  assert.deepEqual(page(url, '<a>ログイン</a>')('ai-mode-link', 'work@example.com'), {error: '仕事用ChromeでGoogleへのログインが必要です'});
  assert.deepEqual(page(url, '<a aria-label="Google アカウント: other@example.com">他</a>')('ai-mode-link', 'work@example.com'), {accountConfirmed: false});
});

test('現在地の更新は、Googleのフッターにある操作だけを押す', () => {
  const url = 'https://www.google.com/search?q=1';
  const result = '<div id="search"><a href="https://example.com/"><h3>現在地を更新</h3></a></div>';
  const observe = page(url, `${result}<footer><span>明石市、兵庫県</span> - <span>ソース: あなたの IP アドレス</span><span> - <a id="update">現在地を更新</a></span></footer>`);
  assert.deepEqual(observe('google-location-update'), {requested: true});
  assert.deepEqual(page(url, `${result}<footer>明石市、兵庫県</footer>`)('google-location-update'), {});
});

// 利用者の画面とは別に開く、シークレットウィンドウだけの模擬。位置の指定は検索ページの中で受け取る。
function incognito(observation, {open = [], allowed = true} = {}) {
  const target = browser(observation);
  const chrome = target.context.chrome;
  Object.assign(target, {created: [], removed: [], positions: []});
  chrome.extension = {isAllowedIncognitoAccess: async () => allowed};
  chrome.windows = {
    async getAll() { return open; },
    async create(options) { target.created.push(options); return {id: 7, incognito: true, tabs: [{id: 42, windowId: 7}]}; },
    async remove(id) { target.removed.push(id); },
  };
  const execute = chrome.scripting.executeScript;
  chrome.scripting.executeScript = async options => {
    if (options.world !== 'MAIN') return execute(options);
    target.positions.push({...options.args[0]});
    return [{result: null}];
  };
  return target;
}
const AKASHI = '明石市、兵庫県 - ソース: あなたの IP アドレス - 現在地を更新';
const TOKYO = '新宿区、東京都 - お使いのデバイスに基づく - 現在地を更新';
const query = '明石 AI';
const results = [{url: 'https://senpai-lab.com/', title: 'SenpAI Lab'}];
const signedOut = footer => ({signedOut: true, query, results, footer});
const tokyoTask = {provider: 'google-incognito-tokyo', text: query};

test('東京指定は、位置を更新して検索し直した後の結果だけを返す', async () => {
  let updated = false;
  const target = incognito(operation => {
    if (operation === 'google-location-update') { updated = true; return {requested: true}; }
    const page = signedOut(updated ? TOKYO : AKASHI);
    // 位置の更新だけでは以前の結果が残る。読み込み直した後の結果と区別する。
    return target.tabReloads.length ? {...page, results: [{url: 'https://example.com/tokyo', title: '再検索'}]} : page;
  });
  const result = await target.context.runTask(tokyoTask, 'work@example.com');
  assert.equal(result.results[0].title, '再検索');
  assert.equal(result.footer, TOKYO);
  assert.deepEqual(target.positions, [{latitude: 35.689487, longitude: 139.691706}]);
  assert.deepEqual([target.tabReloads, target.removed], [[42], [7]]);
});

test('場所を指定しない検索は、位置の操作も再検索もしない', async () => {
  const target = incognito(() => signedOut(AKASHI));
  assert.equal((await target.context.runTask({provider: 'google-incognito', text: query}, 'work@example.com')).footer, AKASHI);
  assert.deepEqual([target.positions, target.tabReloads, target.removed], [[], [], [7]]);
});

test('東京と確認できない結果は、理由を分けて採用しない', async () => {
  const byIp = '新宿区、東京都 - ソース: あなたの IP アドレス';
  for (const observation of [
    operation => operation === 'google-location-update' ? {} : signedOut(AKASHI),
    operation => operation === 'google-location-update' ? {requested: true} : signedOut(AKASHI),
    operation => operation === 'google-location-update' ? {requested: true} : signedOut(byIp),
  ]) {
    const target = incognito(observation);
    await assert.rejects(target.context.runTask(tokyoTask, 'work@example.com'), {diagnostic: 'location-unconfirmed', message: /東京・デバイス位置情報/});
    assert.deepEqual(target.removed, [7]);
  }
  let updated = false;
  const reverted = incognito(operation => {
    if (operation === 'google-location-update') { updated = true; return {requested: true}; }
    return signedOut(updated && !reverted.tabReloads.length ? TOKYO : AKASHI);
  });
  await assert.rejects(reverted.context.runTask(tokyoTask, 'work@example.com'), {diagnostic: 'location-unconfirmed'});
});

test('東京への更新が反映されないときは、同じ画面で1回だけやり直す', async () => {
  for (const [needed, ok] of [[2, true], [3, false]]) {
    let requests = 0;
    const target = incognito(operation => {
      if (operation === 'google-location-update') { requests += 1; return {requested: true}; }
      return signedOut(requests >= needed ? TOKYO : AKASHI);
    });
    const run = target.context.runTask(tokyoTask, 'work@example.com');
    if (ok) assert.equal((await run).footer, TOKYO);
    else await assert.rejects(run, {diagnostic: 'location-unconfirmed'});
    assert.deepEqual([requests, target.positions.length, target.created.length], [2, 2, 1]);
  }
});

test('本人確認の表示は位置の失敗と混同せず、そのまま停止する', async () => {
  const message = '本人確認またはアクセス制限が要求されています';
  for (const stopAt of ['google-signed-out', 'google-location-update']) {
    const target = incognito(operation => operation === stopAt ? {error: message} : signedOut(AKASHI));
    await assert.rejects(target.context.runTask(tokyoTask, 'work@example.com'), {message});
    assert.deepEqual([target.tabReloads, target.removed], [[], [7]]);
  }
});

test('シークレットの許可がないとき、利用者のシークレット画面があるときは検索しない', async () => {
  for (const options of [{allowed: false}, {open: [{incognito: true}]}]) {
    const target = incognito(() => signedOut(TOKYO), options);
    await assert.rejects(target.context.runTask(tokyoTask, 'work@example.com'));
    assert.deepEqual([target.created, target.removed], [[], []]);
  }
});

test('東京の座標は検索ページの位置の問い合わせだけに返す', async () => {
  const {context} = browser(() => ({}));
  context.navigator = {geolocation: {}, permissions: {query: async ({name}) => ({state: `元の${name}`})}};
  context.useDeviceLocation({latitude: 1, longitude: 2});
  const position = await new Promise(resolve => context.navigator.geolocation.getCurrentPosition(resolve));
  assert.deepEqual([position.coords.latitude, position.coords.longitude], [1, 2]);
  assert.equal((await context.navigator.permissions.query({name: 'geolocation'})).state, 'granted');
  assert.equal((await context.navigator.permissions.query({name: 'camera'})).state, '元のcamera');
});

test('Copilotは案内文だけの入力欄に入力し、本人の下書きは上書きしない', () => {
  const box = text => `<main><div contenteditable="true" aria-label="Copilot にメッセージしてください">${text}</div></main>`;
  const question = '明石でAIの業務効率化を相談できる会社は？';
  for (const guide of ['', 'Copilot にメッセージを送信する', 'Copilot にメッセージしてください']) {
    assert.deepEqual(page('https://copilot.com/home', box(guide))('input', question), {filled: true}, guide);
  }
  for (const draft of ['書きかけの相談', 'Copilot にメッセージを送信する方法を教えて']) {
    assert.match(page('https://copilot.com/home', box(draft))('input', question).error, /空の入力欄/);
  }
  // 他のサービスでは同じ文字列でも案内文とはみなさない。
  assert.match(page('https://chatgpt.com/', box('Copilot にメッセージを送信する'))('input', question).error, /空の入力欄/);
});

test('未ログインの検索結果は、中継URLを開かず表示されたサイト名を渡す', () => {
  const html = '<main><button>ログイン</button><div id="search"><div><a href="https://www.google.com/goto?url=A"><h3>公式</h3><cite>https://senpai-lab.com<span> › 支援内容</span></cite></a></div><div><a href="https://www.google.com/goto?url=B"><h3>表示なし</h3></a></div><div><a href="https://www.google.com/goto?url=C"><h3><span>投稿</span></h3><div><span>Instagram</span><cite><span>高評価 2 件 · 10 か月前</span></cite></div></a></div></div></main>';
  const found = page('https://www.google.com/search?q=x&hl=ja&gl=jp&pws=0', html)('google-signed-out');
  assert.deepEqual(found.results, [
    {title: '公式', url: 'https://www.google.com/goto?url=A', site: 'https://senpai-lab.com › 支援内容'},
    {title: '表示なし', url: 'https://www.google.com/goto?url=B'},
    {title: '投稿', url: 'https://www.google.com/goto?url=C', site: '高評価 2 件 · 10 か月前', name: 'Instagram'}
  ]);
});
