/* 現在の仕事用プロファイルで、拡張機能自身が作成した検索タブだけを操作する。 */
const HOST = 'com.senpai.search_observations';
const APPS = {
  'chatgpt-web': ['https://chatgpt.com/', '[data-message-author-role="assistant"], [data-markdown-text-style="assistant-message"]'],
  'gemini-web': ['https://gemini.google.com/app', 'model-response, model-response message-content, [data-test-id="model-response"]'],
  'claude-web': ['https://claude.ai/new', '[data-testid="assistant-message"], [data-is-streaming="false"] .standard-markdown, .font-claude-message'],
  'grok-web': ['https://grok.com/', '[data-message-author-role="assistant"], .response-content-markdown, [data-response-markdown]'],
  'copilot-web': ['https://copilot.com/', '[data-content="ai-message"], [data-message-author-role="assistant"], [data-testid="assistant-message"], [data-testid="copilot-response"], cib-message-group[source="bot"]'],
};
// 背景タブでは会話欄を描かないため、生成の終了後に自分のタブを一度だけ読み込み直す媒体。
const RELOAD_AFTER_ANSWER = new Set(['claude-web']);
// 質問1件の上限。入力・送信・引用確認の待ち時間を足しても、ホスト側の占有期限（190秒）に収める。
const ANSWER_SECONDS = 140;
// 東京指定の検索で、端末の位置として返す値（東京都庁付近）。search_browser.py の TOKYO_GEOLOCATION と同じ値にする。
const TOKYO = {latitude: 35.689487, longitude: 139.691706};
const UNCONFIRMED = '検索画面・回答・アカウントを確認できません';
const TOKYO_UNCONFIRMED = 'Google検索フッターの東京・デバイス位置情報を確認できません';
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

function observationFailure(message, diagnostic) {
  return Object.assign(new Error(message), {diagnostic});
}

// 画面本文、アカウント名、URLを含まない固定の観測段階だけを返す。
function operationDiagnostic(operation, result) {
  if (operation === 'input') return 'input-unconfirmed';
  if (operation === 'send') return 'send-unconfirmed';
  if (operation === 'ai-mode-link') return result.accountConfirmed ? 'ai-mode-navigation-unconfirmed' : 'google-account-unconfirmed';
  if (operation === 'google-signed-out') return 'search-results-unconfirmed';
  if (operation === 'google-location-update') return 'location-unconfirmed';
  if (operation === 'bing') return 'search-results-unconfirmed';
  if (operation === 'citation-links') return 'citation-links-unconfirmed';
  return 'answer-unconfirmed';
}

function answerDiagnostic(result, stable) {
  const text = result.text || '';
  if (!text) return 'answer-unconfirmed';
  if (result.generating || stable < 5) return 'answer-completion-unconfirmed';
  if (text.length < 80) return 'answer-length-insufficient';
  if (!result.searchVisible && !result.links?.length) return 'search-and-citation-unconfirmed';
  if (!result.searchVisible) return 'search-display-unconfirmed';
  return 'citation-links-unconfirmed';
}

// この関数は検索タブにだけ注入する。外部ページの文言から操作を決めたり、認証情報を読み出したりしない。
function observe(operation, argument) {
  // 背景タブではGeminiの表示演出が進まない。回答内で演出の順番を待つ要素だけは、画面にある内容として扱う。
  const awaitingReveal = element => location.hostname === 'gemini.google.com' && !!element.closest('model-response .pending');
  const visible = element => element && (awaitingReveal(element) || element.getClientRects().length && getComputedStyle(element).visibility !== 'hidden');
  const isCopilot = ['copilot.com', 'copilot.microsoft.com'].includes(location.hostname);
  const elements = (selector, root = document) => {
    const found = [...root.querySelectorAll(selector)].filter(visible);
    if (isCopilot) {
      for (const node of root.querySelectorAll('*')) {
        if (node.shadowRoot) found.push(...elements(selector, node.shadowRoot));
      }
    }
    return found;
  };
  const links = root => elements('a[href^="http"]', root).map(a => a.href).slice(0, 100);
  const label = element => `${element.getAttribute('aria-label') || ''} ${element.getAttribute('title') || ''} ${element.innerText || ''}`.trim();
  // ログイン切れは本人の再ログインで、本人確認は本人の画面操作で解消する。対処が違うため理由を分ける。
  if (/\/login(?:\/|$)|\/signin(?:\/|$)|\/auth\/login/i.test(location.pathname)) return {error: 'ログイン画面に移動しました。仕事用Chromeで再ログインが必要です'};
  const blocked = /\/sorry\/|challenge/i.test(location.pathname)
    || /Just a moment|Access Denied|Verify you are human|異常なトラフィック|本人確認/i.test(document.title)
    || !!document.querySelector('form#captcha-form, iframe[src*="recaptcha/api2/anchor"]');
  if (blocked) return {error: '本人確認またはアクセス制限が要求されています'};
  if (isCopilot && /Sign in|サインイン/i.test(document.title)) return {error: 'Microsoft Copilotへのサインインが必要です'};
  if (operation === 'bing') {
    if (location.hostname !== 'www.bing.com' || location.pathname !== '/search' || new URL(location.href).searchParams.get('q') !== argument) return {};
    const results = elements('#b_results li.b_algo h2 a').filter(a => !a.closest('.b_ad, [data-ad]')).map(a => ({title: a.innerText, url: a.href})).slice(0, 20);
    return {searchConfirmed: results.length > 0, results};
  }
  const googleSearch = () => {
    const results = elements('#search h3').flatMap(h => {
      const a = h.closest('a');
      if (!a || h.closest('#tads, #tadsb, #bottomads, [data-text-ad], [data-ad-client], [data-ad-slot]')) return [];
      // 未ログインではリンク先が中継URLになるため、画面に表示されたサイト名も渡す。中継URLは開かない。
      const site = a.querySelector('cite')?.innerText?.trim();
      // 投稿の結果では、サイト名の欄に「高評価 2 件 · 10 か月前」などだけが入る。サービス名は、題名とその欄の外にある最初の文字を使う。
      const name = [...a.querySelectorAll('span, div')].find(el => !el.childElementCount && !el.closest('h3, cite') && el.innerText?.trim())?.innerText.trim();
      return [{title: h.innerText, url: a.href, ...(site ? {site: site.slice(0, 300)} : {}), ...(name ? {name: name.slice(0, 160)} : {})}];
    }).slice(0, 20);
    const overview = elements('h1,h2,h3,h4, [role="heading"], span').find(el => /^AI\s*による概要$|^AI Overview$/.test(el.innerText?.trim()));
    const region = overview?.closest('section, [role="region"]');
    const params = new URL(location.href).searchParams;
    if (location.hostname !== 'www.google.com' || location.pathname !== '/search' || params.has('udm') || params.has('tbm')) return null;
    const footer = elements('footer, #fbar, [role="contentinfo"]').map(node => node.innerText || '').join('\n');
    return {footer, params, page: {query: params.get('q'), language: params.get('hl'), region: params.get('gl'),
      results, overviewSeen: !!overview, overviewLinks: region ? links(region) : null}};
  };
  if (operation === 'google-signed-out') {
    // ログインボタンがあり、アカウント表示がない画面だけを未ログインの検索として扱う。
    const account = elements('a[aria-label], button[aria-label], [role="button"][aria-label]').some(el => /Google\s*(?:アカウント|Account)\s*[:：]/i.test(el.getAttribute('aria-label')));
    const login = elements('a, button, [role="button"]').some(el => /^(ログイン|Sign in)$/i.test(el.innerText?.trim()));
    const found = googleSearch();
    if (account || !login || !found || found.params.get('pws') !== '0') return {signedOut: false};
    return {...found.page, signedOut: true, footer: found.footer.slice(0, 1000)};
  }
  if (operation === 'google-location-update') {
    // Googleのフッターにある現在地の更新だけを押す。検索結果や広告の文言からは選ばない。
    if (!googleSearch()) return {};
    const update = /^(?:現在地を更新|現在の位置を更新|正確な(?:現在地|位置情報)を使用(?:する)?|Update location|Use precise location)$/i;
    const control = elements('footer *, #fbar *, [role="contentinfo"] *').filter(el => update.test((el.innerText || '').replace(/^[\s\-–—・]+/, '').trim())).at(-1);
    if (!control) return {};
    control.click();
    return {requested: true};
  }
  if (operation === 'ai-mode-link') {
    const account = elements('a[aria-label], button[aria-label], [role="button"][aria-label]').find(el => /Google\s*(?:アカウント|Account)/i.test(el.getAttribute('aria-label')));
    if (!account && elements('a, button, [role="button"]').some(el => /^(ログイン|Sign in)$/i.test(el.innerText?.trim()))) {
      return {error: '仕事用ChromeでGoogleへのログインが必要です'};
    }
    // ChromeプロファイルとGoogle検索画面の両方で仕事用アカウントの一致を要求。
    if (!account || !label(account).toLowerCase().includes(argument.toLowerCase())) return {accountConfirmed: false};
    const item = elements('a, button, [role="link"], [role="button"]').find(el => /^(AI\s*モード|AI Mode)$/i.test(label(el)) || /^(AI\s*モード|AI Mode)$/i.test(el.innerText?.trim()));
    if (!item) return {accountConfirmed: true, moved: false};
    item.click();
    return {accountConfirmed: true, moved: true};
  }
  if (operation === 'ai-mode-answer') {
    if (new URL(location.href).searchParams.get('udm') !== '50') return {};
    const answer = elements('main, [role="main"]')[0];
    if (!answer) return {};
    return {text: answer.innerText?.trim(), links: links(answer), searchVisible: true};
  }
  if (operation === 'input') {
    const box = elements('#prompt-textarea, .ql-editor[contenteditable="true"], .ProseMirror[contenteditable="true"], [contenteditable="true"], textarea').find(el => !el.disabled);
    if (!box) return {};
    const normalize = text => text.replace(/\u200b/gu, '').replace(/\s+/gu, ' ').trim();
    // Copilotは案内文を入力欄の中に文字として置く。案内文と完全に一致するときだけ、空の入力欄とみなす。
    const guide = text => isCopilot && (/^(?:Copilot\s*に(?:メッセージを送信する|メッセージしてください)|Message Copilot|Send a message to Copilot)$/i.test(text)
      || text === normalize(box.getAttribute('aria-label') || ''));
    const value = () => {
      const text = normalize(box.value || box.innerText || '');
      return guide(text) ? '' : text;
    };
    const expected = normalize(argument);
    // サービス固有の段落改行が増えても内容の一致は確認する。
    if (value() === expected) return {filled: true};
    if (value()) return {error: '新規チャットの空の入力欄を確認できません'};
    box.focus();
    if (box.matches('textarea')) {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(box, argument);
      box.dispatchEvent(new InputEvent('input', {bubbles: true, inputType: 'insertText', data: argument}));
    } else {
      // 新規チャットの空の入力欄にのみ書き込む。既存の会話や下書きは操作しない。
      document.execCommand('insertText', false, argument);
    }
    return {filled: value() === expected};
  }
  if (operation === 'send') {
    const buttons = elements('button, [role="button"]');
    const button = buttons.find(el => /^(Send|Send message|Send prompt|Submit|送信|メッセージを送信|プロンプトを送信|質問を送信)$/i.test(el.getAttribute('aria-label') || el.getAttribute('title') || '') || ['send-button', 'send-message', 'send-message-button'].includes(el.getAttribute('data-testid')));
    if (!button || button.disabled || button.getAttribute('aria-disabled') === 'true') return {};
    button.click();
    return {sent: true};
  }
  if (operation === 'answer') {
    const generating = elements('button, [role="button"]').some(el => /生成を停止|(?:応答|回答)を停止|Stop generating|Stop response/i.test(label(el))
      || [el.getAttribute('aria-label'), el.innerText].some(text => /^(?:停止|Stop)$/i.test(text?.trim() || '')));
    const answer = elements(argument).at(-1);
    if (!answer) return {generating};
    const searchMark = /Web検索|ウェブ検索|検索しました|検索したサイト|サイトを検索|検索結果|[0-9]+\s*(?:websites|sites|件のサイト|サイト)|Searched the web|Web search|Search results|Sources|Citations|出典|ソース/i;
    let response = answer.closest('[data-message-author-role="assistant"], model-response, [data-testid="assistant-message"], [data-test-id="model-response"]') || answer;
    // Grokは出典を回答本文の外側に並べる。別の回答や入力欄を含まない範囲だけを、同じ回答として見る。
    const isGrok = location.hostname === 'grok.com';
    while (isGrok && response.parentElement && response.parentElement !== document.body
      && response.parentElement.querySelectorAll(argument).length === 1
      && !response.parentElement.querySelector('textarea, [contenteditable="true"], form')) response = response.parentElement;
    const inResponse = elements('button, [role="button"], [data-testid*="search"], [data-test-id*="search"], [data-testid*="citation"]', response)
      .filter(el => !el.closest('form, [contenteditable="true"], [data-testid*="composer"]') && !el.hasAttribute('aria-pressed'));
    const citationMark = [...response.querySelectorAll('[data-citations], [class*="citation-end-"]')].some(visible);
    const explicitCitation = citationMark || inResponse.some(el => /citation|cite-source|source-citation|引用|出典/i.test(`${el.getAttribute('data-testid') || ''} ${el.getAttribute('aria-label') || ''}`));
    const copilotCitation = isCopilot && elements('[data-testid*="citation" i], [data-testid*="source" i], [aria-label*="citation" i], [aria-label*="source" i], [aria-label*="出典"], [aria-label*="引用"]', response).length > 0;
    const searchVisible = isCopilot ? copilotCitation : explicitCitation || inResponse.some(el => searchMark.test(label(el)));
    let text = answer.innerText;
    if ([...answer.querySelectorAll('*')].some(awaitingReveal)) {
      const copy = answer.cloneNode(true);
      for (const block of copy.querySelectorAll('p, li, h1, h2, h3, h4, h5, h6, tr, br')) block.after('\n');
      text = copy.textContent.replace(/\s*\n\s*/g, '\n');
    }
    return {text: text?.trim(), links: links(isGrok ? response : answer), searchVisible, generating, ...(isCopilot ? {citationProof: copilotCitation} : {})};
  }
  if (operation === 'open-citation') {
    const answer = elements(argument).at(-1);
    if (!answer) return {};
    // 回答内のドメイン＋件数の引用コントロールを開き、表示された出典URLを別の観測で照合する。
    const domainPattern = /(?:[a-z0-9-]+\.)+[a-z]{2,}(?=\s*\+\s*\d+\s*$)/i;
    const button = elements('button, [role="button"]', answer).find(el => domainPattern.test(el.innerText || ''));
    const domain = button?.innerText.match(domainPattern)?.[0];
    if (!domain) return {};
    button.click();
    return {domain: domain.toLowerCase()};
  }
  if (operation === 'citation-links') {
    // ポップアップ内のリンクの実ドメインが、開いた引用コントロールと一致する場合だけ採用する。
    const panels = elements('[role="dialog"], [role="menu"], [data-state="open"][data-side], [data-testid*="citation"], [data-testid*="source"]');
    const sources = [...new Set(panels.flatMap(panel => links(panel)))];
    const confirmed = sources.some(url => {
      const hostname = new URL(url).hostname.toLowerCase();
      return hostname === argument || hostname.endsWith('.' + argument);
    });
    return confirmed ? {links: sources, citationProof: true} : {};
  }
  return {error: '許可されていない観測操作です'};
}

// 検索タブの中だけで、端末の位置の問い合わせに東京の座標を返す。Chrome全体の位置設定や利用者の画面は変えない。
function useDeviceLocation({latitude, longitude}) {
  const position = () => ({timestamp: Date.now(), coords: {latitude, longitude, accuracy: 100,
    altitude: null, altitudeAccuracy: null, heading: null, speed: null}});
  const answer = success => { setTimeout(() => success(position()), 0); };
  const define = (target, name, value) => Object.defineProperty(target, name, {configurable: true, value});
  define(navigator.geolocation, 'getCurrentPosition', answer);
  define(navigator.geolocation, 'watchPosition', success => { answer(success); return 1; });
  define(navigator.geolocation, 'clearWatch', () => {});
  const query = navigator.permissions?.query.bind(navigator.permissions);
  if (query) define(navigator.permissions, 'query', request => request?.name === 'geolocation' ? Promise.resolve({state: 'granted', onchange: null, addEventListener() {}, removeEventListener() {}}) : query(request));
}

async function probe(tabId, operation, argument = '') {
  let tab;
  try { tab = await chrome.tabs.get(tabId); }
  catch (_) { throw new Error('検索タブを確認できません'); }
  if (tab.status !== 'complete') return {};
  if (!tab.url || !/^https:\/\/(www\.google\.com|chatgpt\.com|claude\.ai|gemini\.google\.com|grok\.com|www\.bing\.com|copilot\.microsoft\.com|copilot\.com)\//.test(tab.url)) {
    throw new Error('ログイン・本人確認または許可外の画面に移動しました');
  }
  let entry;
  try {
    [entry] = await chrome.scripting.executeScript({target: {tabId}, func: observe, args: [operation, argument]});
  } catch (_) {
    // SPA遷移やタブ破棄による失敗は観測成功にしない。
    throw new Error('検索画面の操作を確認できません');
  }
  const result = entry?.result || {};
  if (result.error) throw new Error(result.error);
  return result;
}

async function until(tabId, operation, argument, predicate, seconds) {
  const end = Date.now() + seconds * 1000;
  let result = {};
  do {
    try { result = await probe(tabId, operation, argument); }
    catch (error) { throw observationFailure(error.message, operationDiagnostic(operation, result)); }
    if (predicate(result)) return result;
    await wait(1000);
  } while (Date.now() < end);
  throw observationFailure(UNCONFIRMED, operationDiagnostic(operation, result));
}

async function reloadTab(tabId, diagnostic = 'answer-unconfirmed') {
  try { await chrome.tabs.reload(tabId); }
  catch (_) { throw observationFailure('検索タブを確認できません', diagnostic); }
}

// ログインしていない同じ検索語の結果と位置表示が、続けて同じ内容になるまで待つ。
function settledSearch(tabId, text) {
  let last = '', stable = 0;
  return until(tabId, 'google-signed-out', '', result => {
    const key = JSON.stringify([result.results || [], result.footer]);
    stable = result.signedOut && result.query === text && result.results?.length && key === last ? stable + 1 : 0;
    last = key;
    return stable >= 4;
  }, 25);
}

// 接続元IPから推定された東京は、端末の位置を指定した結果として扱わない。
const inTokyo = result => /東京|Tokyo/i.test(result.footer || '') && !/IP\s*アドレス|IP address/i.test(result.footer);

// 位置の操作が確認できないときだけ、東京の位置が未確認だと示す。本人確認やアクセス制限は元の理由のまま停止する。
async function locationStep(step) {
  try { return await step; }
  catch (error) {
    if (error.message !== UNCONFIRMED) throw error;
    throw observationFailure(TOKYO_UNCONFIRMED, 'location-unconfirmed');
  }
}

// 端末の位置を東京にして、Google自身の「現在地を更新」を使う。更新後に検索し直した結果だけを採用する。
async function tokyoSearch(tabId, text) {
  await until(tabId, 'google-signed-out', '', result => result.signedOut && result.query === text && result.results?.length, 25);
  const update = async () => {
    try { await chrome.scripting.executeScript({target: {tabId}, world: 'MAIN', func: useDeviceLocation, args: [TOKYO]}); }
    catch (_) { throw observationFailure(TOKYO_UNCONFIRMED, 'location-unconfirmed'); }
    await until(tabId, 'google-location-update', '', result => result.requested, 10);
    await until(tabId, 'google-signed-out', '', result => result.signedOut && inTokyo(result), 20);
  };
  // 開いた直後は更新が反映されないことがある。表示の確認だけが間に合わなかったときに限り、同じ画面で1回だけやり直す。
  try { await update(); }
  catch (error) {
    if (error.message !== UNCONFIRMED) throw error;
    await locationStep(update());
  }
  await reloadTab(tabId, 'location-unconfirmed');
  const result = await settledSearch(tabId, text);
  if (!inTokyo(result)) throw observationFailure(TOKYO_UNCONFIRMED, 'location-unconfirmed');
  return result;
}

async function stableAnswer(tabId, operation, argument, seconds, reloadable = false) {
  let previous = '', stable = 0, citationChecked = false, idle = 0;
  let result = {};
  const deadline = Date.now() + seconds * 1000;
  do {
    try { result = await probe(tabId, operation, argument); }
    catch (error) { throw observationFailure(error.message, answerDiagnostic(result, stable)); }
    const text = result.text || '';
    // 生成が終わっても会話欄が現れない状態が5回続いたときだけ、一度読み込み直す。
    idle = !text && result.generating === false ? idle + 1 : 0;
    if (reloadable && idle >= 5) {
      reloadable = false;
      await reloadTab(tabId);
    }
    stable = text && text === previous && !result.generating ? stable + 1 : 0;
    previous = text;
    if (stable >= 5 && text.length >= 80) {
      if (result.searchVisible && result.links?.length) return result;
      if (operation === 'answer' && !citationChecked) {
        citationChecked = true;
        let opened;
        try { opened = await probe(tabId, 'open-citation', argument); }
        catch (error) { throw observationFailure(error.message, 'citation-links-unconfirmed'); }
        if (opened.domain) {
          try {
            const proof = await until(tabId, 'citation-links', opened.domain, observation => observation.citationProof, 8);
            return {...result, searchVisible: true, citationProof: true, links: [...new Set([...(result.links || []), ...proof.links])]};
          } catch (_) {
            // 参照先が見えなければ未確認のまま、通常の出典表示の確認を続ける。
          }
        }
      }
    }
    // 生成完了後、検索操作や出典URLが確認できない状態が続けば取得未確認とする。
    if (stable >= 15 && text.length >= 80) {
      throw observationFailure('回答は確認しましたがWeb検索表示または引用元URLを確認できません', answerDiagnostic(result, stable));
    }
    await wait(1000);
  } while (Date.now() < deadline);
  throw observationFailure('検索結果の回答完了または出典URLを確認できません', answerDiagnostic(result, stable));
}

// Cookieと履歴を引き継がない検索。利用者が拡張機能のシークレット許可をオンにした場合だけ使える。
async function openTab(url, incognito) {
  if (!incognito) {
    try { return await chrome.tabs.create({url, active: false}); }
    catch (_) { throw observationFailure('検索タブを開けません', 'tab-open-unconfirmed'); }
  }
  if (!await chrome.extension.isAllowedIncognitoAccess()) throw new Error('検索観測の拡張機能のシークレット許可の設定待ち');
  // シークレットウィンドウ同士はCookieを共有する。利用者が開いているときは独立した検索にならない。
  const occupied = async () => (await chrome.windows.getAll()).some(item => item.incognito);
  // 直前の質問で閉じた窓の終了を少しだけ待つ。
  for (let attempt = 0; attempt < 5 && await occupied(); attempt += 1) await wait(500);
  if (await occupied()) throw new Error('シークレットウィンドウが開いているため、独立した検索環境を確認できません');
  let opened;
  try { opened = await chrome.windows.create({url, incognito: true, focused: false}); }
  catch (_) { throw observationFailure('検索タブを開けません', 'tab-open-unconfirmed'); }
  const tab = opened?.tabs?.[0];
  if (!opened?.incognito || !tab) {
    if (opened?.id !== undefined) await chrome.windows.remove(opened.id).catch(() => {});
    throw observationFailure('検索タブを開けません', 'tab-open-unconfirmed');
  }
  return tab;
}

async function runTask(task, account) {
  // Googleの通常検索は未ログインだけ。場所を指定しない検索と、東京を指定する検索の2通り。
  const tokyo = task.provider === 'google-incognito-tokyo';
  const incognito = tokyo || task.provider === 'google-incognito';
  const isGoogle = incognito || task.provider === 'google-ai-mode';
  const isBing = task.provider === 'bing';
  const app = APPS[task.provider];
  if (!isGoogle && !isBing && !app) throw new Error('観測対象外の媒体です');
  const url = isGoogle ? 'https://www.google.com/search?' + new URLSearchParams({q: task.text, hl: 'ja', gl: 'jp', ...(incognito ? {pws: '0'} : {})})
    : isBing ? 'https://www.bing.com/search?' + new URLSearchParams({q: task.text, setlang: 'ja-JP', cc: 'JP'}) : app[0];
  const tab = await openTab(url, incognito);
  try {
    if (tokyo) return await tokyoSearch(tab.id, task.text);
    if (incognito) return await settledSearch(tab.id, task.text);
    if (isBing) {
      let last = '', stable = 0;
      return await until(tab.id, 'bing', task.text, result => {
        const key = JSON.stringify(result.results || []);
        stable = result.searchConfirmed && result.results?.length && key === last ? stable + 1 : 0;
        last = key;
        return stable >= 4;
      }, 25);
    }
    if (task.provider === 'google-ai-mode') {
      await until(tab.id, 'ai-mode-link', account, result => result.accountConfirmed && result.moved, 25);
      return await stableAnswer(tab.id, 'ai-mode-answer', '', 85);
    }
    await until(tab.id, 'input', task.text, result => result.filled, 20);
    await until(tab.id, 'send', '', result => result.sent, 15);
    return await stableAnswer(tab.id, 'answer', app[1], ANSWER_SECONDS, RELOAD_AFTER_ANSWER.has(task.provider));
  } finally {
    // この拡張が作ったタブだけを閉じる。利用者が元から開いていたタブに触れない。
    await (incognito ? chrome.windows.remove(tab.windowId) : chrome.tabs.remove(tab.id)).catch(() => {});
  }
}

let running = false;
async function poll() {
  if (running) return;
  running = true;
  try {
    const profile = await chrome.identity.getProfileUserInfo({accountStatus: 'ANY'});
    if (!profile.email) return;
    // 読み込み時の版を伝える。ファイルだけが新しくなった場合は、ホストの指示で自分自身を読み込み直す。
    const build = chrome.runtime.getManifest().version_name || '';
    while (true) {
      const reply = await chrome.runtime.sendNativeMessage(HOST, {action: 'poll', account: profile.email, build});
      if (reply?.reload === true) {
        chrome.runtime.reload();
        break;
      }
      if (!reply?.task) break;
      const task = reply.task;
      let result;
      try { result = await runTask(task, profile.email); }
      catch (error) { result = {error: error.message || '仕事用Chromeの検索未確認', diagnostic: error.diagnostic}; }
      if (result.text) result.text = result.text.slice(0, 40000);
      await chrome.runtime.sendNativeMessage(HOST, {action: 'result', account: profile.email, job: task.job, token: task.token, result});
    }
  } catch (error) {
    console.warn('検索連携待機中', error.message);
  } finally { running = false; }
}

async function start() {
  if (!(await chrome.alarms.get('observation'))) await chrome.alarms.create('observation', {periodInMinutes: 0.5});
  await poll();
}
chrome.alarms.onAlarm.addListener(alarm => { if (alarm.name === 'observation') void poll(); });
chrome.runtime.onStartup.addListener(() => { void start(); });
chrome.runtime.onInstalled.addListener(() => { void start(); });
void start();
