/* 拡張機能自身が新しく開いたタブだけを操作する。
   ChatGPT・Gemini・Claude・Grok は、仕事用Chromeの通常タブ（ログインあり）で、毎回新しい会話を開く。
   Google検索・Google AIモード・Bing は、シークレットウィンドウ（ログインなし）で開く。 */
const HOST = 'com.senpai.search_observations';
// ここにある媒体はログインありで観測する。質問は入力欄に書いて送る。ログインありでは、質問をURLで渡しても送信されない媒体がある。
const APPS = {
  'chatgpt-web': ['https://chatgpt.com/', '[data-message-author-role="assistant"], [data-markdown-text-style="assistant-message"]'],
  'gemini-web': ['https://gemini.google.com/app', 'model-response, model-response message-content, [data-test-id="model-response"]'],
  'claude-web': ['https://claude.ai/new', '[data-testid="assistant-message"], [data-is-streaming="false"] .standard-markdown, .font-claude-message'],
  'grok-web': ['https://grok.com/', '[data-message-author-role="assistant"], .response-content-markdown, [data-response-markdown]'],
};
// 回答の表示が背景タブで止まる媒体は、1回だけ読み込み直す。Claudeは生成が止まっても本文が見えないときに限る。
// Grokは本文の途中で表示が止まり、完了と見分けられない。必ず読み込み直し、その後の本文だけを採用する。
const RELOAD_ANSWER = {'claude-web': 'when-empty', 'grok-web': 'always'};
// 回答を待つ上限と、質問1件の全体の上限。送信の確認に時間がかかっても、ホスト側の占有期限（190秒）に収める。
const ANSWER_SECONDS = 140;
const TASK_SECONDS = 180;
// 東京指定の検索で、端末の位置として返す値（東京都庁付近）。search_browser.py の TOKYO_GEOLOCATION と同じ値にする。
const TOKYO = {latitude: 35.689487, longitude: 139.691706};
const UNCONFIRMED = '検索画面・回答を確認できません';
// ログインを求められても、この拡張機能は入らない。未取得として残す。connection_state.py が次の文言から理由を分ける。
const SIGN_IN_REQUIRED = 'ログイン画面に移動しました。仕事用Chromeで再ログインが必要です';
const SIGNED_OUT_UNCONFIRMED = '未ログインの画面を確認できないため、検索しませんでした';
const TOKYO_UNCONFIRMED = 'Google検索フッターの東京・デバイス位置情報を確認できません';
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

function observationFailure(message, diagnostic) {
  return Object.assign(new Error(message), {diagnostic});
}

// 画面本文、アカウント名、URLを含まない固定の観測段階だけを返す。
function operationDiagnostic(operation, result) {
  if (operation === 'session') return 'session-unconfirmed';
  if (operation === 'input') return 'input-unconfirmed';
  if (operation === 'send') return 'send-unconfirmed';
  if (operation === 'ai-mode-link') return 'ai-mode-navigation-unconfirmed';
  if (operation === 'google-signed-out') return 'search-results-unconfirmed';
  if (operation === 'google-location-update') return 'location-unconfirmed';
  if (operation === 'bing') return !result.searchConfirmed ? (result.hidden ? 'search-results-hidden' : 'search-results-unconfirmed') : result.signedOut ? 'search-results-unconfirmed' : 'session-unconfirmed';
  if (operation === 'citation-links') return 'citation-links-unconfirmed';
  return 'answer-unconfirmed';
}

// Google AIモードの参照先は中継リンクで表示される。行き先が分からなくても、参照先が表示されたことは確認できる。
const hasSource = result => !!(result.links?.length || result.sources?.length);

function answerDiagnostic(result, stable) {
  const text = result.text || '';
  if (!text) return 'answer-unconfirmed';
  if (result.generating || stable < 5) return 'answer-completion-unconfirmed';
  if (text.length < 80) return 'answer-length-insufficient';
  if (!result.searchVisible && !hasSource(result)) return 'search-and-citation-unconfirmed';
  if (!result.searchVisible) return 'search-display-unconfirmed';
  return 'citation-links-unconfirmed';
}

// この関数は検索タブにだけ注入する。外部ページの文言から操作を決めたり、認証情報を読み出したりしない。
function observe(operation, argument) {
  // 背景タブではGeminiの表示演出が進まない。回答内で演出の順番を待つ要素だけは、画面にある内容として扱う。
  const awaitingReveal = element => location.hostname === 'gemini.google.com' && !!element.closest('model-response .pending');
  const visible = element => element && (awaitingReveal(element) || element.getClientRects().length && getComputedStyle(element).visibility !== 'hidden');
  const elements = (selector, root = document) => [...root.querySelectorAll(selector)].filter(visible);
  const links = root => elements('a[href^="http"]', root).map(a => a.href).slice(0, 100);
  const label = element => `${element.getAttribute('aria-label') || ''} ${element.getAttribute('title') || ''} ${element.innerText || ''}`.trim();
  // ログインを求める画面では先へ進まない。未取得とし、ここでログインすることもしない。
  const signInRequired = 'ログイン画面に移動しました。仕事用Chromeで再ログインが必要です';
  const usesAccount = ['chatgpt.com', 'gemini.google.com', 'claude.ai', 'grok.com'].includes(location.hostname);
  if (/\/(?:login|log-in|signin|sign-in)(?:\/|$)|\/auth\/login/i.test(location.pathname)) return {error: usesAccount ? signInRequired : 'ログインを求められたため、検索しませんでした'};
  const blocked = /\/sorry\/|challenge/i.test(location.pathname)
    || /Just a moment|Access Denied|Verify you are human|異常なトラフィック|本人確認/i.test(document.title)
    || !!document.querySelector('form#captcha-form, iframe[src*="recaptcha/api2/anchor"]');
  if (blocked) return {error: '本人確認またはアクセス制限が要求されています'};
  // ログインの案内が見え、アカウントの表示がない画面だけを未ログインとして扱う。シークレットで開いたことだけでは判断しない。
  const controls = elements('a, button, [role="button"]');
  const names = element => [element.innerText, element.getAttribute('aria-label')].map(text => text?.replace(/\s+/g, ' ').trim() || '');
  const signInShown = controls.some(el => names(el).some(name => /^(?:ログイン|サインイン|Log ?in|Sign ?in)$/i.test(name)));
  const accountShown = controls.some(el => /Google\s*(?:アカウント|Account)\s*[:：]|^(?:プロフィール メニューを開く|プロフィールメニューを開く|Open profile menu)$/i.test(el.getAttribute('aria-label') || ''))
    || elements('[data-testid="accounts-profile-button"], [data-testid="profile-button"]').some(el => !names(el).some(name => /ログイン|Log ?in|Sign ?in/i.test(name)));
  // 目印が両方とも見えない画面は「確認できない」とし、どちらの状態とも決めない。
  const loginState = accountShown ? 'signed-in' : signInShown ? 'signed-out' : 'unconfirmed';
  const signedOut = loginState === 'signed-out';
  const inputBox = () => elements('#prompt-textarea, .ql-editor[contenteditable="true"], .ProseMirror[contenteditable="true"], [contenteditable="true"], textarea').find(el => !el.disabled);
  // Grokの通知だけを対象にし、質問や回答に書かれた制限の説明は採用しない。
  if (location.hostname === 'grok.com') {
    const notices = elements('[role="alert"], [role="dialog"], [data-testid="rate-limit"]');
    const blocked = notices.some(el => {
      if (el.closest('[data-message-author-role], [contenteditable="true"], .response-content-markdown, [data-response-markdown]')) return false;
      const message = el.innerText;
      return /(?:you(?:'ve| have)? (?:reached|hit) (?:the |your )?(?:message |usage |rate )?limit|rate limit (?:reached|exceeded)|(?:利用枠|使用量|利用回数|メッセージ数)(?:の上限)?に達しました)/i.test(message)
        || /(?:利用枠|利用率|使用率|使用量)\s*[:：]?\s*100\s*[%％](?!\s*(?:未満|まで|以下))|\b100%\s+of\s+your\s+(?:messages|usage|quota)\s+used\b/i.test(message);
    });
    if (blocked) return {error: 'Grokの利用枠が上限に達したため、残りの質問を保留しました'};
  }
  if (operation === 'session') return {signedOut, loginState, ready: !!inputBox()};
  if (operation === 'bing') {
    if (location.hostname !== 'www.bing.com' || location.pathname !== '/search' || new URL(location.href).searchParams.get('q') !== argument) return {};
    const listed = [...document.querySelectorAll('#b_results li.b_algo h2 a')].filter(a => !a.closest('.b_ad, [data-ad]'));
    // 題名を読めない結果は、画面に表示された結果として数えない。
    const results = listed.filter(visible).map(a => ({title: a.innerText.trim(), url: a.href})).filter(item => item.title).slice(0, 20);
    // Bingの「ログイン」は文字のないアイコンで、リンクの中の要素だけが名前を持つ。アカウント名が出ているときは未ログインとしない。
    const invited = elements('#id_l, #id_l [aria-label], #id_l input').some(el => [...names(el), el.value?.trim() || ''].some(name => /^(?:ログイン|サインイン|Log ?in|Sign ?in)$/i.test(name)));
    const named = elements('#id_n').some(el => el.innerText?.trim());
    const state = named || loginState === 'signed-in' ? 'signed-in' : invited ? 'signed-out' : loginState;
    return {searchConfirmed: results.length > 0, results, hidden: listed.length > 0 && !results.length, signedOut: state === 'signed-out', loginState: state};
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
    const found = googleSearch();
    if (!signedOut || !found || found.params.get('pws') !== '0') return {signedOut: false, loginState};
    return {...found.page, signedOut: true, loginState, footer: found.footer.slice(0, 1000)};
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
    if (!signedOut) return {moved: false};
    const item = elements('a, button, [role="link"], [role="button"]').find(el => /^(AI\s*モード|AI Mode)$/i.test(label(el)) || /^(AI\s*モード|AI Mode)$/i.test(el.innerText?.trim()));
    if (!item) return {moved: false};
    item.click();
    return {moved: true};
  }
  if (operation === 'ai-mode-answer') {
    if (new URL(location.href).searchParams.get('udm') !== '50') return {};
    const answer = elements('main, [role="main"]')[0];
    if (!answer) return {};
    // 地図の規約など、Google自身の案内は参照先に数えない。中継リンクは開かず、画面に出ている名前とサイト名だけを渡す。
    const direct = links(answer).filter(url => { const {hostname, pathname} = new URL(url); return pathname === '/url' || !/(?:^|\.)google\.com$/i.test(hostname); });
    const sources = elements('a[href*="/goto?"]', answer).map(a => {
      const shown = [a.innerText, a.getAttribute('aria-label')].map(text => text?.replace(/\s+/g, ' ').trim() || '');
      const site = shown.find(text => /^(?:[a-z0-9-]+\.)+[a-z]{2,}$/i.test(text));
      return {url: a.href, title: (shown[0] || shown[1]).slice(0, 160), ...(site ? {site} : {})};
    }).slice(0, 100);
    return {text: answer.innerText?.trim(), links: direct, sources, searchVisible: true, signedOut, loginState};
  }
  if (operation === 'input' || operation === 'send') {
    // この2つの操作は、ログインありで観測する媒体だけで使う。ログインの案内が出た画面には送らない。
    if (signedOut) return {error: signInRequired};
    const normalize = text => (text || '').replace(/\u200b/gu, '').replace(/\s+/gu, ' ').trim();
    const box = inputBox();
    const value = normalize(box?.value || box?.innerText);
    const expected = normalize(argument);
    if (operation === 'input') {
      if (!box || value === expected) return {filled: !!box};
      // 表示直後に入れた文字は、画面の準備が終わると消えたり重なったりする。自分が入れた質問の残りだけを入れ直し、本人の下書きは消さない。
      if (value && !value.includes(expected.slice(0, 20)) && !expected.includes(value)) return {error: '新規チャットの空の入力欄を確認できません'};
      box.focus();
      if (value) document.execCommand('selectAll', false);
      document.execCommand('insertText', false, argument);
      return {};
    }
    // 送信ボタンを押しただけでは送れたことにしない。質問が入力欄から出て、会話に表示されたか、会話のURLに変わったことを確かめる。
    // 背景タブでは会話の表示が遅れるため、表示だけには頼らない。
    const head = expected.slice(0, 40);
    const opened = /^\/(?:c|chat|app)\/[\w-]{6,}/.test(location.pathname);
    if (!value.includes(head) && (opened || normalize(document.body.innerText).includes(head))) return {sent: true};
    if (value !== expected) return {};
    const button = elements('button, [role="button"]').find(el => /^(Send|Send message|Send prompt|Submit|送信|メッセージを送信|プロンプトを送信(?:する)?|質問を送信)$/i.test(el.getAttribute('aria-label') || el.getAttribute('title') || '') || ['send-button', 'send-message', 'send-message-button'].includes(el.getAttribute('data-testid')));
    if (button && !button.disabled && button.getAttribute('aria-disabled') !== 'true') button.click();
    return {};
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
    const searchVisible = explicitCitation || inResponse.some(el => searchMark.test(label(el)));
    let text = answer.innerText;
    if ([...answer.querySelectorAll('*')].some(awaitingReveal)) {
      const copy = answer.cloneNode(true);
      for (const block of copy.querySelectorAll('p, li, h1, h2, h3, h4, h5, h6, tr, br')) block.after('\n');
      text = copy.textContent.replace(/\s*\n\s*/g, '\n');
    }
    return {text: text?.trim(), links: links(isGrok ? response : answer), searchVisible, generating, signedOut, loginState};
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
  if (!tab.url || !/^https:\/\/(www\.google\.com|chatgpt\.com|gemini\.google\.com|claude\.ai|grok\.com|www\.bing\.com)\//.test(tab.url)) {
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

async function stableAnswer(tabId, operation, argument, seconds, reload = '') {
  // Google AIモードはログインなし、それ以外の媒体はログインありの画面で得た回答だけを採用する。
  const signedOutExpected = operation === 'ai-mode-answer';
  let previous = '', stable = 0, idle = 0, citationChecked = false, reloaded = false;
  let result = {};
  const deadline = Date.now() + seconds * 1000;
  do {
    try { result = await probe(tabId, operation, argument); }
    catch (error) { throw observationFailure(error.message, answerDiagnostic(result, stable)); }
    const text = result.text || '';
    stable = text && text === previous && !result.generating ? stable + 1 : 0;
    previous = text;
    idle = !text && result.generating === false ? idle + 1 : 0;
    if (!reloaded && (reload === 'when-empty' ? idle >= 5 : reload === 'always' && stable >= 8)) {
      reloaded = true;
      previous = '';
      stable = 0;
      await reloadTab(tabId);
    }
    // 回答した時点でも、媒体の条件と違う画面の結果は採用しない。ログインありの媒体では、ログインの案内が出た画面を指す。
    if (stable >= 5 && text.length >= 80 && result.signedOut === signedOutExpected && (reload !== 'always' || reloaded)) {
      if (result.searchVisible && hasSource(result)) return {...result, reloaded};
      if (operation === 'answer' && !citationChecked) {
        citationChecked = true;
        let opened;
        try { opened = await probe(tabId, 'open-citation', argument); }
        catch (error) { throw observationFailure(error.message, 'citation-links-unconfirmed'); }
        if (opened.domain) {
          try {
            const proof = await until(tabId, 'citation-links', opened.domain, observation => observation.citationProof, 8);
            return {...result, reloaded, searchVisible: true, citationProof: true, links: [...new Set([...(result.links || []), ...proof.links])]};
          } catch (_) {
            // 参照先が見えなければ未確認のまま、通常の出典表示の確認を続ける。
          }
        }
      }
    }
    // 生成完了後、検索操作や出典URLが確認できない状態が続けば取得未確認とする。
    if (stable >= 15 && text.length >= 80) {
      if (result.signedOut !== signedOutExpected) throw observationFailure(signedOutExpected ? SIGNED_OUT_UNCONFIRMED : SIGN_IN_REQUIRED, 'session-unconfirmed');
      throw observationFailure('回答は確認しましたがWeb検索表示または引用元URLを確認できません', answerDiagnostic(result, stable));
    }
    await wait(1000);
  } while (Date.now() < deadline);
  throw observationFailure('検索結果の回答完了または出典URLを確認できません', answerDiagnostic(result, stable));
}

// Cookieと履歴を引き継がず、ログインしない窓を質問ごとに開く。利用者が拡張機能のシークレット許可をオンにした場合だけ使える。
async function openIncognitoTab(url) {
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

// 仕事用Chromeのログイン状態で、質問ごとに新しいタブを前面に出さずに開く。通常の窓がなければ、新しい窓で開く。
async function openAccountTab(url) {
  let tab;
  try { tab = await chrome.tabs.create({url, active: false}); }
  catch (_) {
    try { tab = (await chrome.windows.create({url, focused: false}))?.tabs?.[0]; }
    catch (_) { throw observationFailure('検索タブを開けません', 'tab-open-unconfirmed'); }
  }
  if (!tab || tab.incognito) {
    if (tab) await chrome.tabs.remove(tab.id).catch(() => {});
    throw observationFailure('検索タブを開けません', 'tab-open-unconfirmed');
  }
  return tab;
}

// 検索する前に、未ログインの画面だと確かめる。確かめられなければ終える。
async function confirmSignedOut(tabId) {
  try { await until(tabId, 'session', '', result => result.signedOut, 25); }
  catch (error) {
    throw error.message === UNCONFIRMED ? observationFailure(SIGNED_OUT_UNCONFIRMED, 'session-unconfirmed') : error;
  }
}

// 質問を送る前に、入力欄があり、ログインの案内がない画面だと続けて確かめる。案内が出たままなら、ログインせずに終える。
// アカウントの表示は目印を持たない媒体があるため送信の条件にせず、見えたかどうかを loginState として結果に残す。
async function confirmSignedIn(tabId) {
  let last = {}, stable = 0;
  try {
    await until(tabId, 'session', '', result => {
      last = result;
      stable = result.ready && result.signedOut === false ? stable + 1 : 0;
      return stable >= 3;
    }, 25);
  } catch (error) {
    throw error.message === UNCONFIRMED && last.signedOut ? observationFailure(SIGN_IN_REQUIRED, 'session-unconfirmed') : error;
  }
}

async function runTask(task) {
  const started = Date.now();
  const tokyo = task.provider === 'google-incognito-tokyo';
  const plainGoogle = tokyo || task.provider === 'google-incognito';
  const isGoogle = plainGoogle || task.provider === 'google-ai-mode';
  const isBing = task.provider === 'bing';
  const app = APPS[task.provider];
  if (!isGoogle && !isBing && !app) throw new Error('観測対象外の媒体です');
  const url = isGoogle ? 'https://www.google.com/search?' + new URLSearchParams({q: task.text, hl: 'ja', gl: 'jp', pws: '0'})
    : isBing ? 'https://www.bing.com/search?' + new URLSearchParams({q: task.text, setlang: 'ja-JP', cc: 'JP'}) : app[0];
  const tab = app ? await openAccountTab(url) : await openIncognitoTab(url);
  try {
    // 東京を指定する検索と、場所を指定しない検索は、検索語・位置とあわせて未ログインを確かめる。
    if (tokyo) return await tokyoSearch(tab.id, task.text);
    if (plainGoogle) return await settledSearch(tab.id, task.text);
    if (isBing) {
      let last = '', stable = 0;
      return await until(tab.id, 'bing', task.text, result => {
        const key = JSON.stringify(result.results || []);
        stable = result.signedOut && result.searchConfirmed && result.results?.length && key === last ? stable + 1 : 0;
        last = key;
        return stable >= 4;
      }, 25);
    }
    if (task.provider === 'google-ai-mode') {
      await confirmSignedOut(tab.id);
      await until(tab.id, 'ai-mode-link', '', result => result.moved, 25);
      return await stableAnswer(tab.id, 'ai-mode-answer', '', 85);
    }
    await confirmSignedIn(tab.id);
    await until(tab.id, 'input', task.text, result => result.filled, 20);
    await until(tab.id, 'send', task.text, result => result.sent, 25);
    return await stableAnswer(tab.id, 'answer', app[1], Math.min(ANSWER_SECONDS, TASK_SECONDS - (Date.now() - started) / 1000), RELOAD_ANSWER[task.provider]);
  } finally {
    // この拡張が作ったタブ・窓だけを閉じる。通常タブは利用者の窓に並ぶため、窓ごと閉じない。
    await (app ? chrome.tabs.remove(tab.id) : chrome.windows.remove(tab.windowId)).catch(() => {});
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
      try { result = await runTask(task); }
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
