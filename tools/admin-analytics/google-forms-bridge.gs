/**
 * @OnlyCurrentDoc
 * 既存GoogleフォームにバインドするApps Script。回答IDで冪等に同期する。
 * 設定: WEBHOOK_URL, FORM_SECRET, EMAIL_ITEM_ID, MESSAGE_ITEM_ID（任意 NAME_ITEM_ID, SUBJECT_ITEM_ID）。
 * listFormFields を実行してフォームの質問IDを確認し、推定せずに指定する。
 * installSyncTriggers は送信時と毎時の再試行用トリガーを登録する。
 * 参照 https://developers.google.com/apps-script/reference/forms/form-response
 */
function getConfig_() {
  var props = PropertiesService.getScriptProperties();
  var config = { url: props.getProperty('WEBHOOK_URL'), secret: props.getProperty('FORM_SECRET'),
    emailId: props.getProperty('EMAIL_ITEM_ID'), bodyId: props.getProperty('MESSAGE_ITEM_ID'),
    nameId: props.getProperty('NAME_ITEM_ID'), subjectId: props.getProperty('SUBJECT_ITEM_ID'), receiptFrom: props.getProperty('FORM_RECEIPT_FROM') };
  if (config.url !== 'https://senpai-lab.com/api/contact/google-form' || !config.secret || config.secret.length < 32) {
    throw new Error('WEBHOOK_URL と FORM_SECRET を確認してください');
  }
  if (!config.emailId || !config.bodyId) throw new Error('返信用メールと相談内容の質問IDを設定してください');
  return config;
}

function listFormFields() {
  FormApp.getActiveForm().getItems().forEach(function(item) { Logger.log(String(item.getId()) + ' ' + item.getTitle()); });
}

function extractPayload_(response, config) {
  var fields = {}, answers = [], body = [], name = '', email = '', subject = '';
  response.getItemResponses().forEach(function(itemResponse) {
    var item = itemResponse.getItem(), id = String(item.getId()), answer = itemResponse.getResponse();
    var value = Array.isArray(answer) ? answer.join(', ') : String(answer == null ? '' : answer);
    fields[id] = value;
    answers.push({ id: id, title: item.getTitle(), value: answer == null ? '' : answer });
    if (id === config.emailId) email = value;
    else if (id === config.nameId) name = value;
    else if (id === config.subjectId) subject = value;
    else if (id === config.bodyId) body.unshift(value);
    else if (value) body.push(item.getTitle() + '：' + value);
  });
  if (!Object.prototype.hasOwnProperty.call(fields, config.emailId) || !Object.prototype.hasOwnProperty.call(fields, config.bodyId)) throw new Error('フォームの質問IDが変更されています');
  var form = FormApp.getActiveForm();
  // 選択形式の未回答項目は getItemResponses に含まれないことがある。
  form.getItems().forEach(function(item) {
    var id = String(item.getId()), type = String(item.getType());
    if (['PAGE_BREAK', 'SECTION_HEADER', 'IMAGE', 'VIDEO', 'UNSUPPORTED'].indexOf(type) === -1 && !Object.prototype.hasOwnProperty.call(fields, id)) {
      answers.push({ id: id, title: item.getTitle(), value: '' });
    }
  });
  var order = form.getItems().map(function(item) { return String(item.getId()); });
  answers.sort(function(a,b) { return order.indexOf(a.id) - order.indexOf(b.id); });
  return { responseId: response.getId(), timestamp: response.getTimestamp().toISOString(), sendReceipt: Boolean(config.receiptFrom && response.getTimestamp().getTime() >= Date.parse(config.receiptFrom)), name: name, email: email, subject: subject, body: body.join('\n'), metadata: { formTitle: form.getTitle(), answers: answers } };
}

function sendToWebhook_(response, config) {
  var result = UrlFetchApp.fetch(config.url, { method: 'post', contentType: 'application/json',
    headers: { 'X-Form-Secret': config.secret }, payload: JSON.stringify(extractPayload_(response, config)),
    muteHttpExceptions: true, followRedirects: false });
  var status = result.getResponseCode();
  if (status < 200 || status >= 300) throw new Error('Webhook 送信失敗 HTTP ' + status);
  var receipt;
  try { receipt = JSON.parse(result.getContentText()); } catch (error) { throw new Error('Webhook の受付確認に失敗しました'); }
  if (!receipt || receipt.ok !== true || typeof receipt.id !== 'string' || !receipt.id) throw new Error('Webhook の受付確認に失敗しました');
}

function onFormSubmit(e) {
  if (e && e.response) sendToWebhook_(e.response, getConfig_());
}

// 最終成功時刻から重複を含めて再取得。途中で停止しても回答IDで再送できる。
function syncResponses() {
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) return;
  try {
    var props = PropertiesService.getScriptProperties(), config = getConfig_(), form = FormApp.getActiveForm();
    // 旧スクリプトから更新した場合は一度全件再送し、保存済み回答にも原本項目を補完する。
    if (props.getProperty('ANSWER_SCHEMA_VERSION') !== '2') {
      props.deleteProperty('LAST_SYNC_AT');
      props.setProperty('ANSWER_SCHEMA_VERSION', '2');
    }
    var cursor = props.getProperty('LAST_SYNC_AT');
    var responses = cursor ? form.getResponses(new Date(Date.parse(cursor) - 1000)) : form.getResponses();
    responses.sort(function(a,b) { return a.getTimestamp().getTime() - b.getTimestamp().getTime(); });
    var started = Date.now(), count = 0;
    for (var i = 0; i < responses.length; i++) {
      if (Date.now() - started > 240000) break;
      sendToWebhook_(responses[i], config);
      var timestamp = responses[i].getTimestamp().toISOString();
      if (!cursor || timestamp > cursor) { cursor = timestamp; props.setProperty('LAST_SYNC_AT', cursor); }
      count++;
    }
    Logger.log('同期したフォーム回答 ' + count + '件');
  } finally { lock.releaseLock(); }
}

function backfillResponses() { syncResponses(); }

function installSyncTriggers() {
  getConfig_();
  var handlers = ScriptApp.getProjectTriggers().map(function(t) { return t.getHandlerFunction(); });
  if (handlers.indexOf('onFormSubmit') === -1) ScriptApp.newTrigger('onFormSubmit').forForm(FormApp.getActiveForm()).onFormSubmit().create();
  if (handlers.indexOf('syncResponses') === -1) ScriptApp.newTrigger('syncResponses').timeBased().everyHours(1).create();
}

// 受付メールを本番に接続した後、初回のみ開始時刻を保存する。過去回答の再同期で通知を送らない。
function enableFormReceipts() {
  // 案内文・対象フォームの判定には、同じプロジェクトに生成した相談フォーム項目設定.gsを使う。
  var form = activeIntakeForm_();
  getConfig_();
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(10000)) throw new Error('別の設定処理が実行中です。');
  try {
    var props = PropertiesService.getScriptProperties();
    var storedStart = props.getProperty('FORM_RECEIPT_FROM');
    var start = storedStart || new Date().toISOString();
    // 案内の保存に失敗した場合は自動送信を新規有効化しない。
    applyIntakePresentation_(form, true);
    if (!storedStart) props.setProperty('FORM_RECEIPT_FROM', start);
    Logger.log('受付メールを有効化しました。開始時刻: ' + props.getProperty('FORM_RECEIPT_FROM'));
  } finally { lock.releaseLock(); }
}
