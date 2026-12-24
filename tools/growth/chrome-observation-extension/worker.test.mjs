import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';

// サイト側で導入済みのDOM実装を使い、注入する関数を実際の画面と同じ構造で確かめる。
const {parseHTML} = createRequire(new URL('../../../site/package.json', import.meta.url))('linkedom');

const worker = readFileSync(new URL('./worker.js', import.meta.url), 'utf8');
const NO_SOURCE = '回答は確認しましたがWeb検索表示または引用元URLを確認できません';
const SIGNED_OUT_UNCONFIRMED = '未ログインの画面を確認できないため、検索しませんでした';
const body = '公開検索で取得した回答の検査用本文。'.repeat(8);

// 利用者の画面とは別に開く、シークレットウィンドウだけの模擬。通常のタブを開く操作は用意せず、使えば失敗させる。
function browser(observation, {tabError = false, updateError = false, incognito = true, open = [], allowed = true, account, replies = [], build = '1.2.0-0123456789ab'} = {}) {
  let time = 0;
  const [created, removed, updated, positions, sent, reloads, tabReloads] = [[], [], [], [], [], [], []];
  const event = {addListener() {}};
  const context = vm.createContext({
    URLSearchParams,
    Date: {now: () => time},
    setTimeout(callback, ms) { time += ms; callback(); },
    chrome: {
      extension: {async isAllowedIncognitoAccess() { return allowed; }},
      windows: {
        async getAll() { return open; },
        async create(options) {
          if (tabError) throw new Error('private-account@example.com');
          created.push({...options});
          return {id: 7, incognito, tabs: [{id: 42, windowId: 7}]};
        },
        async remove(id) { removed.push(id); },
      },
      tabs: {
        async get() { return {status: 'complete', url: 'https://chatgpt.com/'}; },
        async reload(id) { tabReloads.push(id); },
        async update(id, {url}) { if (updateError) throw new Error('private-account@example.com'); updated.push(url); },
      },
      scripting: {async executeScript({world, args: [operation, argument]}) {
        if (world !== 'MAIN') return [{result: observation(operation, argument)}];
        positions.push({...operation});
        return [{result: null}];
      }},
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
  return {context, created, removed, updated, positions, sent, reloads, tabReloads};
}

async function expectFailure(observation, diagnostic, {provider = 'chatgpt-web', message, ...options} = {}) {
  const target = browser(observation, options);
  await assert.rejects(target.context.runTask({provider, text: '企業の公開質問'}), error => {
    assert.equal(error.diagnostic, diagnostic);
    if (message) assert.equal(error.message, message);
    assert.doesNotMatch(error.message, /private-account@example\.com|公開検索で取得した回答/);
    return true;
  });
  assert.deepEqual(target.removed, options.tabError ? [] : [7]);
  return target;
}

const normalInput = operation => ({'signed-out': {signedOut: true}, input: {filled: true}, send: {sent: true}})[operation] ?? {};
const answering = result => operation => operation === 'answer' ? {signedOut: true, ...result} : normalInput(operation);

test('窓の作成、入力、送信、AIモード遷移の失敗を識別する', async () => {
  const blocked = '本人確認またはアクセス制限が要求されています';
  await expectFailure(normalInput, 'tab-open-unconfirmed', {tabError: true});
  await expectFailure(normalInput, 'tab-open-unconfirmed', {incognito: false});
  await expectFailure(operation => operation === 'signed-out' ? {signedOut: true} : {}, 'input-unconfirmed', {provider: 'gemini-web'});
  await expectFailure(normalInput, 'input-unconfirmed', {updateError: true});
  await expectFailure(operation => operation === 'send' ? {} : normalInput(operation), 'send-unconfirmed');
  await expectFailure(() => ({error: blocked}), 'signed-out-unconfirmed', {message: blocked});
  await expectFailure(operation => operation === 'signed-out' ? {signedOut: true} : {moved: false}, 'ai-mode-navigation-unconfirmed', {provider: 'google-ai-mode'});
});

test('どの媒体も、シークレットの窓だけを開いて最後に閉じる', async () => {
  const links = ['https://example.com/'];
  const pages = {
    'google-signed-out': {signedOut: true, query: '企業の公開質問', results: [{title: '公式', url: links[0]}], footer: ''},
    bing: {signedOut: true, searchConfirmed: true, results: [{title: '公式', url: links[0]}]},
    'ai-mode-link': {moved: true},
    'ai-mode-answer': {signedOut: true, text: body, searchVisible: true, links},
    answer: {signedOut: true, text: body, searchVisible: true, links},
  };
  for (const provider of ['google-incognito', 'bing', 'google-ai-mode', 'chatgpt-web', 'gemini-web', 'grok-web']) {
    const target = browser(operation => pages[operation] ?? normalInput(operation));
    assert.equal((await target.context.runTask({provider, text: '企業の公開質問'})).signedOut, true, provider);
    assert.deepEqual(target.created.map(({incognito, focused}) => [incognito, focused]), [[true, false]], provider);
    assert.deepEqual(target.removed, [7], provider);
  }
  assert.doesNotMatch(worker, /chrome\.tabs\.create|chrome\.cookies/);
});

test('未ログインを確認できない画面には質問を送らず、途中で変わった回答も採用しない', async () => {
  for (const provider of ['chatgpt-web', 'gemini-web', 'grok-web', 'google-ai-mode']) {
    const operations = [];
    const target = await expectFailure(operation => { operations.push(operation); return {signedOut: false}; },
      'signed-out-unconfirmed', {provider, message: SIGNED_OUT_UNCONFIRMED});
    assert.deepEqual([[...new Set(operations)], target.updated], [['signed-out'], []], provider);
  }
  await expectFailure(answering({signedOut: false, text: body, searchVisible: true, links: ['https://example.com/']}),
    'signed-out-unconfirmed', {message: SIGNED_OUT_UNCONFIRMED});
});

test('ログインが必要な媒体は観測しない', async () => {
  for (const provider of ['claude-web', 'copilot-web', 'google']) {
    const target = browser(normalInput);
    await assert.rejects(target.context.runTask({provider, text: '企業の公開質問'}), {message: '観測対象外の媒体です'});
    assert.deepEqual(target.created, []);
  }
});

test('質問をURLで渡せる媒体は、未ログインを確かめた後にURLで渡す', async () => {
  const answer = answering({text: body, searchVisible: true, links: ['https://example.com/']});
  for (const [provider, expected] of [
    ['chatgpt-web', 'https://chatgpt.com/?hints=search&q=A+%26+B'],
    ['grok-web', 'https://grok.com/?q=A+%26+B'],
    ['gemini-web', undefined],
  ]) {
    const operations = [];
    const target = browser(operation => { operations.push(operation); return answer(operation); });
    await target.context.runTask({provider, text: 'A & B'});
    assert.deepEqual(target.updated, expected ? [expected] : []);
    assert.deepEqual([operations[0], operations.includes('input')], ['signed-out', !expected]);
  }
});

test('回答の有無、生成完了、文字数を識別し、いずれも成功にしない', async () => {
  await expectFailure(normalInput, 'answer-unconfirmed');
  await expectFailure(answering({text: body, generating: true}), 'answer-completion-unconfirmed');
  await expectFailure(answering({text: '短い回答', generating: false}), 'answer-length-insufficient');
});

test('検索表示と実リンクの未確認を識別し既存のNO_SOURCE値を保つ', async () => {
  for (const [result, diagnostic] of [
    [{searchVisible: false, links: []}, 'search-and-citation-unconfirmed'],
    [{searchVisible: false, links: ['https://example.com/']}, 'search-display-unconfirmed'],
    [{searchVisible: true, links: []}, 'citation-links-unconfirmed'],
  ]) {
    await expectFailure(answering({text: body, ...result}), diagnostic, {message: NO_SOURCE});
  }
});

test('引用を確認した回答だけ成功し、既存の引用展開も動作する', async () => {
  const source = 'https://example.com/evidence';
  for (const citationPanel of [false, true]) {
    const target = browser(operation => {
      if (operation === 'open-citation') return {domain: 'example.com'};
      if (operation === 'citation-links') return {citationProof: true, links: [source]};
      return answering({text: body, searchVisible: !citationPanel, links: citationPanel ? [] : [source]})(operation);
    });
    const result = await target.context.runTask({provider: 'chatgpt-web', text: '企業の公開質問'});
    assert.equal(result.text, body);
    assert.deepEqual([result.searchVisible, result.signedOut], [true, true]);
    assert.deepEqual(Array.from(result.links), [source]);
    assert.deepEqual(target.removed, [7]);
  }
});

test('ブラウザからの例外文に含まれる情報を返さない', async () => {
  await expectFailure(() => { throw new Error('private-account@example.com'); }, 'signed-out-unconfirmed', {message: '検索画面の操作を確認できません'});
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
  let selected = false;
  document.execCommand = (command, _, text) => {
    const box = document.querySelector('[contenteditable="true"], textarea');
    const name = box.localName === 'textarea' ? 'value' : 'textContent';
    if (command === 'insertText') box[name] = selected ? text : box[name] + text;
    selected = command === 'selectAll';
    return true;
  };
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

test('ログインの案内が見え、アカウントの表示がない画面だけを未ログインとする', () => {
  const login = '<button>ログイン</button>';
  const url = 'https://chatgpt.com/';
  for (const [html, expected] of [
    [login, true], ['<a href="/x">Log in</a>', true], ['<a aria-label="ログイン" href="/x"></a>', true],
    ['', false], ['<button hidden>ログイン</button>', false], ['<p>ログイン</p>', false], ['<button>ログイン方法を見る</button>', false],
    [`${login}<a href="/x" aria-label="Google アカウント: work@example.com">W</a>`, false],
    [`${login}<button aria-label="プロフィール メニューを開く">W</button>`, false],
    [`${login}<div data-testid="accounts-profile-button">W</div>`, false],
  ]) assert.deepEqual(page(url, html)('signed-out'), {signedOut: expected}, html);
  for (const path of ['login', 'auth/login', 'signin']) {
    assert.match(page(`https://chatgpt.com/${path}`, login)('signed-out').error, /ログインを求められた/);
  }
  assert.deepEqual(page('https://www.google.com/search?q=1', '<a>AI モード</a>')('ai-mode-link'), {moved: false});
  assert.deepEqual(page('https://www.google.com/search?q=1', '<a>ログイン</a><a>AI モード</a>')('ai-mode-link'), {moved: true});
});

test('ログイン中の画面では、入力も送信もしない', () => {
  const observe = page('https://gemini.google.com/app', '<textarea></textarea><button aria-label="送信">送信</button>');
  assert.deepEqual([observe('input', '質問'), observe('input', '質問'), observe('send', '質問')], [{}, {}, {}]);
});

test('入力は画面に残ったことを確かめ、消えたり重なったりしたら全体を入れ直す', () => {
  for (const box of ['<textarea></textarea>', '<textarea>前の文字</textarea>', '<div contenteditable="true">前の文字</div>']) {
    const observe = page('https://gemini.google.com/app', `<button>ログイン</button>${box}`);
    assert.deepEqual([observe('input', '明石の AI 相談'), observe('input', '明石の AI 相談')], [{}, {filled: true}], box);
  }
});

test('送信ボタンを押しただけでは送信済みにせず、会話に表示された質問で確かめる', () => {
  const screen = (box, shown = '') => page('https://gemini.google.com/app', `<button>ログイン</button><div contenteditable="true">${box}</div><button aria-label="送信">送信</button>${shown}`);
  assert.deepEqual(screen('明石の相談')('send', '明石の相談'), {});
  assert.deepEqual(screen('', '<p>明石の相談</p>')('send', '明石の相談'), {sent: true});
  assert.deepEqual(screen('')('send', '明石の相談'), {});
});

test('現在地の更新は、Googleのフッターにある操作だけを押す', () => {
  const url = 'https://www.google.com/search?q=1';
  const result = '<div id="search"><a href="https://example.com/"><h3>現在地を更新</h3></a></div>';
  const observe = page(url, `${result}<footer><span>明石市、兵庫県</span> - <span>ソース: あなたの IP アドレス</span><span> - <a id="update">現在地を更新</a></span></footer>`);
  assert.deepEqual(observe('google-location-update'), {requested: true});
  assert.deepEqual(page(url, `${result}<footer>明石市、兵庫県</footer>`)('google-location-update'), {});
});

const AKASHI = '明石市、兵庫県 - ソース: あなたの IP アドレス - 現在地を更新';
const TOKYO = '新宿区、東京都 - お使いのデバイスに基づく - 現在地を更新';
const query = '明石 AI';
const results = [{url: 'https://senpai-lab.com/', title: 'SenpAI Lab'}];
const signedOut = footer => ({signedOut: true, query, results, footer});
const tokyoTask = {provider: 'google-incognito-tokyo', text: query};

test('東京指定は、位置を更新して検索し直した後の結果だけを返す', async () => {
  let updated = false;
  const target = browser(operation => {
    if (operation === 'google-location-update') { updated = true; return {requested: true}; }
    const page = signedOut(updated ? TOKYO : AKASHI);
    // 位置の更新だけでは以前の結果が残る。読み込み直した後の結果と区別する。
    return target.tabReloads.length ? {...page, results: [{url: 'https://example.com/tokyo', title: '再検索'}]} : page;
  });
  const result = await target.context.runTask(tokyoTask);
  assert.equal(result.results[0].title, '再検索');
  assert.equal(result.footer, TOKYO);
  assert.deepEqual(target.positions, [{latitude: 35.689487, longitude: 139.691706}]);
  assert.deepEqual([target.tabReloads, target.removed], [[42], [7]]);
});

test('場所を指定しない検索は、位置の操作も再検索もしない', async () => {
  const target = browser(() => signedOut(AKASHI));
  assert.equal((await target.context.runTask({provider: 'google-incognito', text: query})).footer, AKASHI);
  assert.deepEqual([target.positions, target.tabReloads, target.removed], [[], [], [7]]);
});

test('東京と確認できない結果は、理由を分けて採用しない', async () => {
  const byIp = '新宿区、東京都 - ソース: あなたの IP アドレス';
  for (const observation of [
    operation => operation === 'google-location-update' ? {} : signedOut(AKASHI),
    operation => operation === 'google-location-update' ? {requested: true} : signedOut(AKASHI),
    operation => operation === 'google-location-update' ? {requested: true} : signedOut(byIp),
  ]) {
    const target = browser(observation);
    await assert.rejects(target.context.runTask(tokyoTask), {diagnostic: 'location-unconfirmed', message: /東京・デバイス位置情報/});
    assert.deepEqual(target.removed, [7]);
  }
  let updated = false;
  const reverted = browser(operation => {
    if (operation === 'google-location-update') { updated = true; return {requested: true}; }
    return signedOut(updated && !reverted.tabReloads.length ? TOKYO : AKASHI);
  });
  await assert.rejects(reverted.context.runTask(tokyoTask), {diagnostic: 'location-unconfirmed'});
});

test('東京への更新が反映されないときは、同じ画面で1回だけやり直す', async () => {
  for (const [needed, ok] of [[2, true], [3, false]]) {
    let requests = 0;
    const target = browser(operation => {
      if (operation === 'google-location-update') { requests += 1; return {requested: true}; }
      return signedOut(requests >= needed ? TOKYO : AKASHI);
    });
    const run = target.context.runTask(tokyoTask);
    if (ok) assert.equal((await run).footer, TOKYO);
    else await assert.rejects(run, {diagnostic: 'location-unconfirmed'});
    assert.deepEqual([requests, target.positions.length, target.created.length], [2, 2, 1]);
  }
});

test('本人確認の表示は位置の失敗と混同せず、そのまま停止する', async () => {
  const message = '本人確認またはアクセス制限が要求されています';
  for (const stopAt of ['google-signed-out', 'google-location-update']) {
    const target = browser(operation => operation === stopAt ? {error: message} : signedOut(AKASHI));
    await assert.rejects(target.context.runTask(tokyoTask), {message});
    assert.deepEqual([target.tabReloads, target.removed], [[], [7]]);
  }
});

test('シークレットの許可がないとき、利用者のシークレット画面があるときは検索しない', async () => {
  for (const options of [{allowed: false}, {open: [{incognito: true}]}]) {
    const target = browser(() => signedOut(TOKYO), options);
    await assert.rejects(target.context.runTask(tokyoTask));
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

test('未ログインの検索結果は、中継URLを開かず表示されたサイト名を渡す', () => {
  const html = '<main><button>ログイン</button><div id="search"><div><a href="https://www.google.com/goto?url=A"><h3>公式</h3><cite>https://senpai-lab.com<span> › 支援内容</span></cite></a></div><div><a href="https://www.google.com/goto?url=B"><h3>表示なし</h3></a></div><div><a href="https://www.google.com/goto?url=C"><h3><span>投稿</span></h3><div><span>Instagram</span><cite><span>高評価 2 件 · 10 か月前</span></cite></div></a></div></div></main>';
  const found = page('https://www.google.com/search?q=x&hl=ja&gl=jp&pws=0', html)('google-signed-out');
  assert.deepEqual(found.results, [
    {title: '公式', url: 'https://www.google.com/goto?url=A', site: 'https://senpai-lab.com › 支援内容'},
    {title: '表示なし', url: 'https://www.google.com/goto?url=B'},
    {title: '投稿', url: 'https://www.google.com/goto?url=C', site: '高評価 2 件 · 10 か月前', name: 'Instagram'}
  ]);
});
