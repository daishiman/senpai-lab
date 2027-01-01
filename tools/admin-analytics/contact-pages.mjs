// 問い合わせ・連絡者のHTMLレンダリング。状態変更はネイティブのフォームで行う。
// 全外部データを escape() でエスケープする。
import { badge, escape, number, statTile, tableFrame } from './charts.mjs';
import { intakeForm, intakeByKey, intakeField, answerValue, answerRecord } from './intake-form.mjs';
import { parsedMetadata } from './contact-http.mjs';
import { CASE_CHOICES } from './case-store.mjs';
import { SOURCE_LABELS, shortDateTime, contactTitle } from './contact-display.mjs';

const STATUS_LABELS = { new: '新規', in_progress: '対応中', resolved: '対応済み', archived: 'アーカイブ' };
const STATUS_TONES = { new: 'warning', in_progress: 'serious', resolved: 'good', archived: 'neutral' };
const metadataKeys = new Set(['timestamp', 'responseId', 'formTitle']);

function statusBadge(status) {
  return badge(STATUS_TONES[status] ?? 'neutral', STATUS_LABELS[status] ?? status ?? '不明');
}

function sourceBadge(source) {
  return badge('neutral', SOURCE_LABELS[source] ?? source ?? '不明');
}

function shortDate(iso) {
  if (!iso) return '—';
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.valueOf())) return '—';
    return d.toLocaleDateString('ja-JP', { timeZone: 'Asia/Tokyo', year: 'numeric', month: 'numeric', day: 'numeric' });
  } catch { return '—'; }
}

function pagination(page, totalPages, baseUrl) {
  if (totalPages <= 1) return '';
  const links = [];
  if (page > 1) links.push(`<a href="${escape(baseUrl)}&page=${page - 1}">前へ</a>`);
  links.push(`<span>${number(page)} / ${number(totalPages)}</span>`);
  if (page < totalPages) links.push(`<a href="${escape(baseUrl)}&page=${page + 1}">次へ</a>`);
  return `<nav class="contact-pagination" aria-label="ページ送り">${links.join('')}</nav>`;
}

function truncate(text, max = 120) {
  if (!text) return '';
  const clean = String(text);
  return clean.length > max ? clean.slice(0, max) + '…' : clean;
}

function choiceList(values, className = 'contact-answer-choices') {
  return `<ul class="${className}">${values.map(value => `<li>${escape(answerValue(value)) || '<span class="contact-answer-empty">（未回答）</span>'}</li>`).join('')}</ul>`;
}

function answerMarkup(value, field) {
  if (Array.isArray(value) && value.length && (field?.type === 'CHECKBOX' || value.every(item => !Array.isArray(item)))) {
    return choiceList(value);
  }
  const text = answerValue(value);
  return text.trim() ? escape(text) : '<span class="contact-answer-empty">（未回答）</span>';
}

function formAnswerGroup(title, records) {
  const answered = records.filter(record => answerValue(record.value).trim());
  const unanswered = records.filter(record => !answerValue(record.value).trim());
  const fields = items => `<dl class="facts contact-answer-fields">${items.map(record =>
    `<div><dt>${escape(record.title)}</dt><dd>${answerMarkup(record.value, record.field)}</dd></div>`).join('')}</dl>`;
  return `<section class="contact-answer-group"><h4>${escape(title)}</h4>${answered.length ? fields(answered) : ''}${unanswered.length ? `<details class="more"><summary>未回答の項目（${number(unanswered.length)}件）</summary>${fields(unanswered)}</details>` : ''}</section>`;
}

function formAnswers(contact) {
  const metadata = parsedMetadata(contact);
  const extra = Object.entries(metadata)
    .filter(([key]) => !metadataKeys.has(key) && (key !== 'answers' || !Array.isArray(metadata.answers)))
    .map(([title, value]) => ({ title, value }));
  if (Array.isArray(metadata.answers) && metadata.answers.length) {
    const groups = intakeForm.sections.map(section => ({ title: section.title, records: [] }));
    const unknown = [];
    for (const answer of metadata.answers) {
      const record = answerRecord(answer);
      if (record.field?.retired && !answerValue(record.value).trim()) continue;
      if (record.field) groups[record.field.sectionIndex].records.push(record);
      else unknown.push(record);
    }
    // 既存4区分の回答で後から追加された質問が欠けている場合も、未回答として表示する。
    const additional = intakeByKey.get('additional_questions');
    const finalRecords = groups[additional.sectionIndex].records;
    if (finalRecords.length && !finalRecords.some(record => record.field.key === additional.key)) {
      finalRecords.push({ title: additional.title, value: '', field: additional });
    }
    return `<div class="contact-answer-groups">${groups.filter(group => group.records.length).map(group =>
      formAnswerGroup(group.title, group.records.sort((a, b) => a.field.itemIndex - b.field.itemIndex))).join('')}
      ${unknown.length ? formAnswerGroup('その他の回答', unknown) : ''}
      ${extra.length ? formAnswerGroup('追加情報', extra) : ''}</div>`;
  }
  return `<p class="muted">フォームの原本項目はまだ同期されていません。保存済みの内容とメールアドレスを表示しています。</p><div class="contact-answer-groups">${formAnswerGroup('保存済みの内容', [
    { title: '相談したいこと', value: contact.body }, { title: '返信用メールアドレス', value: contact.email }, ...extra,
  ])}</div>`;
}

function intakeSummary(contact) {
  if (contact.source !== 'google_form') return { company: '', role: '', services: [] };
  const metadata = parsedMetadata(contact);
  const answers = Array.isArray(metadata.answers) ? metadata.answers : [];
  const savedValue = key => {
    const answer = answers.find(item => intakeField(item)?.key === key);
    if (answer) return answer.value;
    const field = intakeByKey.get(key);
    const previous = (field?.previousTitles ?? []).map(oldTitle => metadata[oldTitle]).find(value => value != null);
    return metadata[field?.title] ?? previous ?? (key === 'company' ? metadata['会社名'] : undefined);
  };
  const selectedServices = savedValue('services');
  return {
    company: answerValue(savedValue('company')).trim(),
    role: answerValue(savedValue('role')).trim(),
    services: (Array.isArray(selectedServices) ? selectedServices : [selectedServices]).map(value => answerValue(value)).filter(value => value.trim()),
  };
}

function replyHistory(replies, contactId, personId) {
  if (!replies) return '';
  if (replies.error) return `<p class="muted">${escape(replies.error)}</p>`;
  if (!replies.history.length) return '<p class="muted">返信履歴はありません。</p>';
  const states = { sent: ['good','送信済み'], failed: ['critical','送信失敗'], sending: ['warning','送信処理中・要確認'], uncertain: ['warning','送信結果を要確認'] };
  const rows = replies.history.map(reply => {
    const [tone, label] = states[reply.status] ?? ['neutral','不明'];
    const contactLink = personId ? `<a href="/admin/analytics/?view=contacts&id=${escape(encodeURIComponent(reply.contact_id))}">受信記録へ</a>` : '';
    const retryLink = reply.status === 'failed' ? `<a href="/admin/analytics/?view=contacts&id=${escape(encodeURIComponent(reply.contact_id))}&retry=${escape(encodeURIComponent(reply.id))}#reply">内容を再編集</a>` : '';
    const receipt = reply.id === reply.contact_id;
    const destination = reply.mode==='self' ? '自分への確認送信' : reply.mode==='both' ? '先方と自分へ送信' : '以前の返信';
    const mode = receipt ? '自動受付メール・' + destination : destination;
    const receiptMissing = reply.status==='sent' && !reply.provider_id;
    const labelNote = receiptMissing && reply.mode!=='self' ? '<p class="muted">Gmailの受付IDが未復旧です。フォームの連絡者以外から返信が届いた場合は、そのメールに問い合わせ用ラベル（senpai-lab/お問い合わせ）を付けると同期対象になります。</p>' : '';
    return `<article class="reply-record"><div class="contact-detail-meta">${badge(tone,label)}<time>${shortDateTime(reply.created_at)}</time>${contactLink}${retryLink}</div><h4>${escape(reply.subject)}</h4><p class="muted">${mode}・宛先 ${escape(reply.recipient)}${reply.bcc?`・控え（Bcc） ${escape(reply.bcc)}`:''}</p><details><summary>送信内容を確認</summary><pre class="contact-pre">${escape(reply.body)}</pre>${reply.provider_id ? `<p class="muted">Gmail メッセージID ${escape(reply.provider_id)}</p>` : ''}${receiptMissing?`<p class="muted">送信済みの確認記録 ${shortDateTime(reply.updated_at)}（Gmailの受付IDなし）</p>`:''}</details>${labelNote}${['sending','uncertain'].includes(reply.status) ? `<p role="status" class="notice">Gmailの送信済みメールで確認してください。照合用のメールID ${escape(reply.id)}@senpai-lab.com</p>` : ''}</article>`;
  }).join('');
  const totalPages = Math.ceil(replies.total / 50);
  const baseUrl = '/admin/analytics/?' + new URLSearchParams(personId ? {view:'people', id:personId} : {view:'contacts', id:contactId});
  const pager = totalPages > 1 ? `<nav class="contact-pagination" aria-label="返信履歴のページ送り">${replies.page > 1 ? `<a href="${escape(baseUrl)}&reply_page=${replies.page-1}#reply-history">前へ</a>` : ''}<span>${replies.page} / ${totalPages}</span>${replies.page < totalPages ? `<a href="${escape(baseUrl)}&reply_page=${replies.page+1}#reply-history">次へ</a>` : ''}</nav>` : '';
  return rows + pager;
}

function replyReconciliation(contact, replies) {
  const unresolved = replies.unresolved ?? [];
  if (!unresolved.length) return '';
  const gmail = `https://mail.google.com/mail/?${new URLSearchParams({authuser:replies.sender})}#sent`;
  const rows = unresolved.map(reply => {
    const reconcile = reply.canReconcile ? `<form class="contact-entry reply-entry" method="POST" action="/admin/analytics/?view=contacts">
      <input type="hidden" name="operation" value="reply_reconcile">
      <input type="hidden" name="id" value="${escape(contact.id)}">
      <input type="hidden" name="reply_id" value="${escape(reply.id)}">
      <label>照合結果<select name="reconcile_result" required><option value="">結果を選ぶ</option><option value="sent">送信済みを確認した</option><option value="failed">未送信を確認した</option></select></label>
      <label class="reply-check"><input type="checkbox" name="reconcile_confirm" value="yes" required> 業務Gmailで照合し、結果を確定しました。</label>
      <button type="submit">照合結果を記録する</button>
    </form>` : '<p class="muted">送信処理中です。5分以上経過した場合は、画面を更新して送信済みメールを照合してください。</p>';
    return `<div class="reply-record"><p><strong>${escape(reply.subject)}</strong> ${reply.mode==='self'?'（自分への確認送信）':''}</p>
      <p class="muted">照合用のメールID <code>${escape(reply.id)}@senpai-lab.com</code></p>
      <p class="muted">宛先 ${escape(reply.recipient)}${reply.bcc ? `・控え（Bcc） ${escape(reply.bcc)}` : ''}</p>
      <details><summary>照合する本文を確認</summary><pre class="contact-pre">${escape(reply.body)}</pre></details>${reconcile}</div>`;
  }).join('');
  return `<section class="reply-reconciliation"><h4>送信結果の確認が必要です</h4><p role="alert" class="notice">照合が済むまで、この連絡からの新しいメール送信はできません。<a href="${escape(gmail)}" target="_blank" rel="noopener noreferrer">業務Gmailの送信済みメールを開く</a>。表示されたメールID・宛先・件名・本文を照合してください。結果が確認できない場合は、確定せずに状態を保ってください。</p>${rows}</section>`;
}

function renderReply(contact, replies) {
  if (!replies) return '';
  const { recipient, sender, draft, gmailReady, aiReady, ai, notice, noticeError, sendMode } = replies;
  const compose = (to,copy) => `https://mail.google.com/mail/?${new URLSearchParams({authuser:sender,view:'cm',fs:'1',to,su:draft.subject,...(copy?{bcc:sender}:{})})}`;
  const job=ai?.job;
  const blocked = Boolean(replies.unresolved?.length || replies.error);
  const active=job && ['queued','running'].includes(job.status);
  const compactSelf = !recipient && !blocked && !job && !notice;
  const refresh='/admin/analytics/?'+new URLSearchParams({view:'contacts',id:contact.id,...(job?{ai_job:job.id}:{})})+'#reply';
  const stateLabels={queued:'Codexの作成待ち',running:'Codexで作成中',completed:'AI下書きの作成完了',failed:'AI下書きの作成失敗'};
  const state = job ? `<p role="status" class="notice">${escape(stateLabels[job.status] ?? '確認中')}${job.status==='queued' && job.attempt>0?'（再試行待ち）':''}${job.status==='completed'?(replies.aiDraftSuppressed?'。この下書きの要求後に先方への返信を送信済みです。新しい返信を作成できます。':'。下の件名と本文を確認・編集してください。'):job.status==='failed'?'。必要に応じ、もう一度作成するか手入力してください。':''}</p>${active?`<p><a class="contact-refresh" href="${escape(refresh)}">AI下書きの状況を更新</a></p>`:''}` : '';
  return `<section id="reply" class="contact-reply"><h3>メール返信</h3><dl class="facts"><div><dt>差出人</dt><dd>${escape(sender)}</dd></div><div><dt>先方のメールアドレス</dt><dd>${escape(recipient) || '返信用メールアドレスなし'}</dd></div></dl>
    ${notice ? `<p role="${noticeError ? 'alert' : 'status'}" class="notice">${escape(notice)}</p>` : ''}
    ${replies.lastSent ? `<p class="muted">直近の先方送信済み　${shortDateTime(replies.lastSent.updated_at)}・${escape(replies.lastSent.subject)} <a href="#reply-history">返信履歴を確認</a></p>` : ''}
    ${replyReconciliation(contact,replies)}
    ${state}
    ${recipient ? '' : '<p class="notice">先方へのメールアドレスが登録されていません。自分だけに確認送信できます。</p>'}
    ${compactSelf ? '<details class="more"><summary>自分宛ての確認メールを作成</summary>' : ''}
    <form class="contact-entry reply-entry" method="POST" action="/admin/analytics/?view=contacts">
      <input type="hidden" name="id" value="${escape(contact.id)}"><input type="hidden" name="nonce" value="${escape(draft.nonce)}"><input type="hidden" name="ai_nonce" value="${escape(ai?.nonce)}">
      <label>件名<input name="subject" required maxlength="200" value="${escape(draft.subject)}"></label>
      <label>本文<textarea name="body" rows="10" required maxlength="10000" placeholder="お問い合わせへの返信を入力してください。">${escape(draft.body)}</textarea></label>
      ${aiReady ? `<details class="reply-ai"><summary>Codexへ渡す問い合わせ内容を確認</summary><div><dl class="facts"><div><dt>件名</dt><dd>${escape(replies.aiInput?.subject) || '—'}</dd></div><div><dt>本文</dt><dd><pre class="contact-pre">${escape(replies.aiInput?.inquiry) || '—'}</pre></dd></div></dl><p class="muted">保存済みの氏名・メール・電話番号などを伏せています。取引先名、住所など、残っている非公開情報を確認してください。個人情報の開示・訂正・利用停止等の請求や本人確認資料はAIに渡さず、手入力で返信してください。</p><label>AIへの補足指示（任意）<textarea name="guidance" maxlength="1000" rows="2" placeholder="例：オンラインでの打ち合わせを提案する"></textarea></label><p class="muted">補足指示もCodexへ渡されます。必要な指示だけを記入してください。</p><label class="reply-check"><input type="checkbox" name="ai_confirm" value="yes">入力内容と補足指示を確認し、個人情報に関する請求や本人確認資料を含まない必要な情報だけをMacのCodexへ渡します。</label><button type="submit" name="operation" value="reply_ai" formnovalidate class="reply-secondary"${active?' disabled':''}>AIで返信文を作成（Codex）</button></div></details>` : `<p class="muted">${escape(replies.aiError || 'AI下書きはCodex連携設定後に利用できます。追加のAI API契約は不要です。')}</p>`}
      ${gmailReady ? `<fieldset class="reply-destinations"><legend>送信先</legend>${recipient?`<label class="reply-check"><input type="radio" name="send_mode" value="both"${sendMode==='both'?' checked':''}>先方へ送信・自分へ控え${recipient.toLowerCase()===sender.toLowerCase()?'（同一アドレスのため1通）':`（Bcc ${escape(sender)}）`}</label>`:''}<label class="reply-check"><input type="radio" name="send_mode" value="self"${sendMode==='self'?' checked':''}>自分だけに確認送信（${escape(sender)}）</label></fieldset><label class="reply-check"><input type="checkbox" name="send_confirm" value="yes" required>宛先と本文を確認しました。</label><button type="submit" name="operation" value="reply_send"${blocked?' disabled':''}>Gmailから送信する</button>` : `<p class="muted">${escape(replies.error || '管理画面から送信するにはGmailの認証設定が必要です。')}</p>`}
      </form>${blocked?'':`${recipient?`<p><a href="${escape(compose(recipient,recipient.toLowerCase()!==sender.toLowerCase()))}" target="_blank" rel="noopener noreferrer">Gmailでメールを作成する（先方と自分へ）</a></p>`:''}<p><a href="${escape(compose(sender,false))}" target="_blank" rel="noopener noreferrer">Gmailで自分宛ての確認メールを作成する</a></p><p class="muted">Gmailの画面から直接送信した内容は、管理画面の返信履歴に保存されません。</p>`}
    ${compactSelf ? '</details>' : ''}
    ${ai?.usage ? `<details><summary>AIの今月の利用状況</summary><dl class="facts"><div><dt>作成要求</dt><dd>${number(ai.usage.requests)}</dd></div><div><dt>作成試行回数</dt><dd>${number(ai.usage.attempts)}</dd></div><div><dt>作成完了</dt><dd>${number(ai.usage.completed)}</dd></div></dl></details>` : ''}
    <h3 id="reply-history">返信履歴</h3>${replyHistory(replies, contact.id)}</section>`;
}

// ---- 未接続・エラー表示 ----

function notConnected(context) {
  return `<section class="contact-notice"><h2>問い合わせデータベース</h2><p class="notice">${escape(context.message || 'D1（ADMIN_CONTACTS）が未接続です。')}</p>
    <p>設定手順は <a href="#setup">下記</a> を参照してください。</p>
    <details id="setup"><summary>接続手順</summary><ol>
    <li>Pagesの本番環境に問い合わせ専用D1を <code>ADMIN_CONTACTS</code> として紐付ける</li>
    <li>本番用の版管理マイグレーション（<code>migrations/contacts/</code>）を適用する</li>
    <li>Google フォーム連携: tools/admin-analytics/google-forms-bridge.gs を Apps Script に設置</li>
    <li>LINE 連携: LINE Developers コンソールで Webhook URL を設定</li>
    </ol></details></section>`;
}

function errorDisplay(context) {
  return `<section class="contact-notice"><p class="notice" role="alert">${escape(context.message || 'データの取得に失敗しました。')}</p></section>`;
}

// ---- 問い合わせ一覧ページ ----

export function renderContactPage(context, review = () => '', cases = null) {
  if (!context.connected) return notConnected(context);
  if (context.error) return errorDisplay(context);

  // 詳細ページ
  if (context.view === 'contact_new') return renderManualEntry(context);
  if (context.view === 'contact_detail') {
    return renderContactDetail(context.contact, context.replies, review, cases);
  }

  const { contacts, total, page, totalPages } = context;
  const params = context.params ?? new URLSearchParams();
  const currentStatus = params.get('status') ?? '';
  const currentSource = params.get('source') ?? '';
  const currentQ = params.get('q') ?? '';

  // 検索・絞り込みフォーム（CSP で JS 禁止なので GET フォーム）
  const filterForm = `<form method="GET" action="/admin/analytics/" class="contact-filters">
    <input type="hidden" name="view" value="contacts">
    <label><span>状態</span><select name="status" aria-label="状態">
      <option value="">すべて</option>
      ${Object.entries(STATUS_LABELS).map(([key, label]) => `<option value="${key}"${key === currentStatus ? ' selected' : ''}>${escape(label)}</option>`).join('')}
    </select></label>
    <label><span>経路</span><select name="source" aria-label="経路">
      <option value="">すべて</option>
      ${Object.entries(SOURCE_LABELS).map(([key, label]) => `<option value="${key}"${key === currentSource ? ' selected' : ''}>${escape(label)}</option>`).join('')}
    </select></label>
    <label><span>検索</span><input type="search" name="q" value="${escape(currentQ)}" placeholder="名前・メール・件名・内容"></label>
    <button type="submit">絞り込む</button>
  </form>`;

  const baseUrl = '/admin/analytics/?' + new URLSearchParams({view:'contacts',...(currentStatus?{status:currentStatus}:{}),...(currentSource?{source:currentSource}:{}),...(currentQ?{q:currentQ}:{})});

  const rows = (contacts ?? []).map(row => {
    const { company, role, services } = intakeSummary(row);
    const affiliation = [company, role].filter(Boolean).map(value => escape(truncate(value, 80))).join(' / ');
    const subject = services.length && row.subject === services.join(', ') ? '相談内容を見る' : truncate(row.subject || row.body, 80);
    const link = `<a href="/admin/analytics/?view=contacts&id=${escape(encodeURIComponent(row.id))}">${escape(subject) || '（件名なし）'}</a>`;
    const serviceSummary = services.length ? `<div class="contact-list-services"><span>相談サービス</span>${choiceList(services.map(value => truncate(value, 120)), 'contact-summary-choices')}</div>` : '';
    const confirmation = review('contacts', row.id, 'contact-' + row.id);
    return `<tr id="contact-${escape(row.id)}" role="row">
      <th scope="row" role="rowheader" class="contact-list-subject" data-sort-value="${escape(subject || '')}">${link}${serviceSummary}${row.subject && row.body ? `<small class="contact-list-email muted">${escape(truncate(row.body,120))}</small>` : ''}</th>
      <td role="cell" data-column-label="連絡者" data-sort-value="${escape(row.name || row.person_name || row.line_display_name || row.email || '')}">${escape(truncate(row.name || row.person_name || row.line_display_name || row.email || '連絡者未確認', 80))}${affiliation ? `<small class="contact-list-affiliation">${affiliation}</small>` : ''}${row.email && (row.name || row.person_name || row.line_display_name) ? `<small class="contact-list-email muted">${escape(row.email)}</small>` : ''}</td>
      <td role="cell" data-column-label="受信日時・経路" data-sort-value="${escape(row.received_at)}" class="contact-list-route"><span>${shortDateTime(row.received_at)}</span>${sourceBadge(row.source)}</td>
      <td role="cell" data-column-label="対応・確認" data-sort-value="${escape(STATUS_LABELS[row.status] ?? row.status)}"><span class="record-status-label">対応状態</span>${statusBadge(row.status)}${confirmation ? `<div class="record-review"><span class="record-status-label">確認待ち</span>${confirmation}</div>` : ''}</td>
    </tr>`;
  }).join('');

  const summary = context.summary;
  const statusLink = (status, label, value) => `<a class="summary-filter" href="/admin/analytics/?view=contacts&amp;status=${status}"${currentStatus===status && !currentSource && !currentQ ? ' aria-current="true"' : ''}>${statTile({label,value,note:'全期間・受信一覧へ →'})}</a>`;
  return `${summary ? `<section class="contact-overview"><h2>登録済みの受信記録</h2><div class="tiles">${statTile({label:'直近7日（昨日まで）',value:summary.received,previous:summary.receivedPrevious,comparable:true})}${statusLink('new','新規の連絡',summary.byStatus?.new??0)}${statusLink('in_progress','対応中',summary.byStatus?.in_progress??0)}</div><details class="more contact-source-settings"><summary>受信元の設定（3経路）</summary><p class="muted">Googleフォーム ${context.sourceSettings?.google_form?'設定あり':'未設定'}・LINE ${context.sourceSettings?.line?'設定あり':'未設定'}・Gmail ${context.sourceSettings?.gmail?'設定あり':'未設定'}。集計はDBに登録済みの受信記録です。</p></details></section>` : ''}<section class="contact-records"><h2>受信記録一覧</h2><div class="contact-toolbar"><a class="contact-primary" href="/admin/analytics/?view=contacts&mode=new">受信記録を追加</a><a class="contact-refresh" href="${escape(baseUrl + '&page=' + page)}">最新の受信記録を表示</a></div>${filterForm}
    <p class="muted">${number(total)}件${currentStatus || currentSource || currentQ ? '（絞り込み結果）' : ''}</p>
    ${contacts?.length ? tableFrame('受信記録の一覧', ['件名・相談サービス・内容', '連絡者・所属・返信用メール', '受信日時・経路', '対応・確認'], rows, { className: 'contact-list', stacked: true }) : `<p>${currentStatus || currentSource || currentQ ? '絞り込み条件に一致する受信記録はありません。' : '問い合わせはまだありません。'}</p>`}
    ${pagination(page, totalPages, baseUrl)}</section>`;
}

function renderManualEntry(context) {
  const localDate = new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Tokyo',dateStyle:'short',timeStyle:'short'}).format(new Date()).replace(' ','T');
  return `<p><a href="/admin/analytics/?view=contacts">← 受信一覧に戻る</a></p><section><h2>受信記録を手動で追加</h2><p class="muted">電話・メール・対面などで実際に受け付けた内容を登録します。</p><form class="contact-entry" method="POST" action="/admin/analytics/?view=contacts"><input type="hidden" name="operation" value="manual_contact"><input type="hidden" name="nonce" value="${escape(context.nonce)}"><label>受信日時（日本時間）<input required type="datetime-local" name="received_at" value="${escape(localDate)}"></label><label>経路<select name="channel" required>${['電話','メール','LINEの過去の連絡','対面','その他'].map(value=>`<option>${value}</option>`).join('')}</select></label><label>名前<input name="name" maxlength="500" autocomplete="name"></label><label>返信用メール<input name="email" maxlength="500" type="email" autocomplete="email"></label><label>件名<input name="subject" maxlength="500"></label><label>受信した内容（必須）<textarea name="body" maxlength="10000" rows="7" required></textarea></label><button type="submit">受信記録を保存</button></form></section>`;
}

function renderContactDetail(contact, replies, review, cases) {
  if (!contact) return '<p class="notice">問い合わせが見つかりません。</p>';

  const meta = parsedMetadata(contact);
  const extraFields = Object.entries(meta).filter(([key]) => !['timestamp', 'responseId'].includes(key));
  const hasCasePanel = cases?.connected && cases.ready && cases.contact;
  const linked = hasCasePanel ? cases.linkedCase : null;
  const verdictLabel = linked ? CASE_CHOICES.verdicts.find(item => item.value === linked.verdict)?.label ?? '判定状況を確認' : '未紐付け';
  const otherContacts = (linked?.links ?? []).filter(link => !link.current && link.contactId !== contact.id);

  return `<p><a href="/admin/analytics/?view=contacts">← 一覧に戻る</a></p>
    <section class="contact-detail">
      <div class="contact-detail-header">
        <h2>${escape(contactTitle(contact))}</h2>
        <div class="contact-detail-meta">
          ${statusBadge(contact.status)} ${sourceBadge(contact.source)}
          <span class="muted">${shortDateTime(contact.received_at)}</span>
        </div>
      </div>
      <dl class="facts">
        <div><dt>名前</dt><dd>${escape(contact.name) || '—'}</dd></div>
        <div><dt>メール</dt><dd>${escape(contact.email) || '—'}</dd></div>
        ${contact.person_id ? `<div><dt>連絡者</dt><dd><a href="/admin/analytics/?view=people&id=${escape(encodeURIComponent(contact.person_id))}">${escape(contact.person_name || contact.line_display_name || contact.email || '詳細')}</a></dd></div>` : ''}
      </dl>
      ${replies && !replies.recipient ? '<p class="muted">返信用メールアドレスなし。受信経路と連絡先をご確認ください。</p>' : ''}
      <nav class="admin-quicklinks" aria-label="この連絡の内容"><a href="#contact-content">受信内容</a>${replies ? '<a href="#reply">メール返信</a>' : ''}<a href="#contact-status">対応状況の変更</a>${hasCasePanel ? `<a href="#case-panel">相談案件（${escape(verdictLabel)}）</a>` : ''}</nav>
      ${otherContacts.length ? `<p class="muted">同じ案件の関連連絡（${number(otherContacts.length)}件） ${otherContacts.slice(0, 2).map(link => `<a href="/admin/analytics/?view=contacts&amp;id=${escape(encodeURIComponent(link.contactId))}">${escape(link.label)}</a>`).join('・')}${otherContacts.length > 2 ? '・<a href="#case-panel">全連絡を見る</a>' : ''}</p>` : ''}
      ${contact.source === 'google_form' ? `<div id="contact-content" class="contact-body"><h3>Googleフォームの回答</h3>${meta.formTitle ? `<p>${escape(meta.formTitle)}</p>` : ''}${formAnswers(contact)}</div>` : `<div id="contact-content" class="contact-body"><h3>内容</h3><pre class="contact-pre">${escape(contact.body)}</pre></div>${extraFields.length ? `<details><summary>追加フィールド（${extraFields.length}件）</summary><dl class="facts">${extraFields.map(([key, value]) => `<div><dt>${escape(key)}</dt><dd>${escape(answerValue(value))}</dd></div>`).join('')}</dl></details>` : ''}`}
      ${renderReply(contact, replies)}
      ${review('contacts', contact.id, '', contact.id)}
      <div id="contact-status" class="contact-status-form">
        <h3>対応状況の変更</h3>
        <form method="POST" action="/admin/analytics/?view=contacts">
          <input type="hidden" name="id" value="${escape(contact.id)}">
          <select name="status" aria-label="対応状況">
            ${Object.entries(STATUS_LABELS).map(([key, label]) => `<option value="${key}"${key === contact.status ? ' selected' : ''}>${escape(label)}</option>`).join('')}
          </select>
          <button type="submit">変更する</button>
        </form>
      </div>
    </section>`;
}

// ---- 連絡者（顧客）ページ ----

export function renderPeoplePage(context, review = () => '') {
  if (!context.connected) return notConnected(context);
  if (context.error) return errorDisplay(context);

  // 詳細ページ
  if (context.view === 'person_detail') {
    return renderPersonDetail(context.person, context.contacts, context, review);
  }

  const { people, total, page, totalPages } = context;
  const params = context.params ?? new URLSearchParams();
  const currentQ = params.get('q') ?? '';

  const searchForm = `<form method="GET" action="/admin/analytics/" class="contact-filters">
    <input type="hidden" name="view" value="people">
    <label><span>検索</span><input type="search" name="q" value="${escape(currentQ)}" placeholder="名前・メール・LINE名"></label>
    <button type="submit">検索</button>
  </form>`;

  const baseUrl = '/admin/analytics/?' + new URLSearchParams({view:'people',...(currentQ?{q:currentQ}:{})});

  const rows = (people ?? []).map(row => {
    const confirmation = review('people', row.id, 'person-' + row.id);
    return `<tr id="person-${escape(row.id)}" role="row">
    <th scope="row" role="rowheader" class="person-list-name" data-sort-value="${escape(row.name || row.line_display_name || row.email || '')}"><a href="/admin/analytics/?view=people&id=${escape(row.id)}">${escape(row.name || row.line_display_name || row.email || '（名前なし）')}</a><small class="contact-list-email muted">メール ${escape(row.email || '—')}</small><small class="contact-list-email muted">LINE名 ${escape(row.line_display_name || '—')}</small></th>
    <td role="cell" class="num" data-column-label="受信件数">${number(row.contact_count ?? 0)}</td>
    <td role="cell" data-column-label="最終連絡" data-sort-value="${escape(row.last_contact_at)}">${shortDate(row.last_contact_at)}</td>
    <td role="cell" data-column-label="確認待ち" data-sort-value="${confirmation ? 1 : 0}">${confirmation || '—'}</td>
    </tr>`;
  }).join('');

  return `<div class="contact-toolbar"><a class="contact-refresh" href="${escape(baseUrl + '&page=' + page)}">最新の連絡者を表示</a></div>${searchForm}
    <p class="muted">${number(total)}件の連絡者</p>
    ${people?.length ? tableFrame('連絡者の一覧', ['名前・連絡先', '受信件数', '最終連絡', '確認待ち'], rows, { numeric: [1], className: 'person-list', stacked: true }) : '<p>登録された連絡者はまだいません。</p>'}
    ${pagination(page, totalPages, baseUrl)}`;
}

function renderPersonDetail(person, contacts, context, review) {
  if (!person) return '<p class="notice">連絡者が見つかりません。</p>';

  return `<p><a href="/admin/analytics/?view=people">← 一覧に戻る</a></p>
    <section class="contact-detail">
      <h2>${escape(person.name || person.line_display_name || person.email || '（名前なし）')}</h2>
      <dl class="facts">
        <div><dt>メール</dt><dd>${escape(person.email) || '—'}</dd></div>
        <div><dt>電話</dt><dd>${escape(person.phone) || '—'}</dd></div>
        <div><dt>LINE</dt><dd>${escape(person.line_display_name) || '—'}${person.line_user_id ? `<small class="muted">（${escape(person.line_user_id.slice(0, 8))}…）</small>` : ''}</dd></div>
        <div><dt>初回連絡</dt><dd>${shortDate(person.first_contact_at)}</dd></div>
        <div><dt>最終連絡</dt><dd>${shortDate(person.last_contact_at)}</dd></div>
        ${person.note ? `<div><dt>メモ</dt><dd>${escape(person.note)}</dd></div>` : ''}
      </dl>
      <h3>受信履歴</h3>
      ${contacts?.length ? `${tableFrame('受信履歴', ['日時', '経路', '件名・内容', '状態'], contacts.map(row=>`<tr><td data-sort-value="${escape(row.received_at)}">${shortDateTime(row.received_at)}</td><td>${sourceBadge(row.source)}</td><td><a href="/admin/analytics/?view=contacts&id=${escape(encodeURIComponent(row.id))}">${escape(truncate(row.subject || row.body,80)) || '（件名なし）'}</a>${row.source === 'google_form' ? `<details><summary>フォーム回答の詳細</summary>${formAnswers(row)}</details>` : ''}</td><td>${statusBadge(row.status)}</td></tr>`).join(''), { className: 'contact-history' })}${pagination(context.historyPage,context.historyTotalPages,'/admin/analytics/?'+new URLSearchParams({view:'people',id:person.id}))}` : '<p class="muted">受信履歴はありません。</p>'}
      <h3 id="reply-history">返信履歴</h3>${replyHistory(context.replies, null, person.id)}${review('people', person.id, '', person.id)}
    </section>`;
}

// ---- スタイル（既存の dashboard/charts スタイルと共存する） ----

export const contactStyles = `
.reply-destinations{display:grid;gap:10px;border:1px solid var(--border);border-radius:8px;padding:12px;min-width:0}.reply-destinations legend{font-weight:700}.reply-check input[type=radio]{width:20px;min-height:20px;flex:0 0 20px;margin-top:3px;accent-color:var(--accent)}.reply-entry button:disabled{opacity:.55;cursor:default}
.contact-toolbar{gap:8px;flex-wrap:wrap}.contact-refresh{display:inline-flex;align-items:center;min-height:44px;border:1px solid var(--border);border-radius:8px;padding:9px 16px;text-decoration:none;font-weight:600;background:var(--surface)}
.contact-list-email{display:block;margin-top:5px;font-size:13px;font-weight:400;overflow-wrap:anywhere}.contact-answer-fields dd{white-space:pre-wrap;overflow-wrap:anywhere}.contact-answer-fields dt{overflow-wrap:anywhere}.contact-reply{margin-top:24px;padding-top:16px;border-top:1px solid var(--border)}.reply-entry{grid-template-columns:1fr!important}.reply-entry p{margin:0}.reply-ai{background:var(--alt);padding:12px;border-radius:10px}.reply-ai>div{display:grid;gap:10px}.reply-entry .reply-check{display:flex;align-items:start;gap:8px;font-weight:400}.reply-check input[type=checkbox]{width:20px;min-height:20px;flex:0 0 20px;margin-top:3px;accent-color:var(--accent)}.reply-entry button.reply-secondary{background:var(--surface);color:var(--accent)!important}.reply-record{padding:12px 0;border-top:1px solid var(--border);overflow-wrap:anywhere}.reply-record h4,.reply-record p{margin:8px 0}.reply-record details summary{min-height:44px;display:flex;align-items:center}
.contact-notice{margin:20px 0}
.contact-filters{display:flex;flex-wrap:wrap;gap:12px;align-items:end;margin:0 0 16px;padding:16px;background:var(--surface);border:1px solid var(--border);border-radius:12px}
.contact-filters label{display:grid;gap:4px;font-size:13px;font-weight:600;color:var(--muted)}
.contact-filters select,.contact-filters input[type="search"]{padding:8px 12px;border:1px solid var(--border);border-radius:8px;font-size:15px;background:var(--page);color:var(--ink);min-height:44px}
.contact-filters button{padding:8px 20px;border:none;border-radius:8px;background:var(--accent);color:var(--on-accent);font-size:15px;font-weight:600;cursor:pointer;min-height:44px}
.contact-filters button:hover{opacity:.9}
.contact-pagination{display:flex;gap:12px;align-items:center;justify-content:center;padding:16px 0;font-variant-numeric:tabular-nums}
.contact-pagination a{padding:8px 16px;border:1px solid var(--border);border-radius:8px;text-decoration:none;min-height:44px;display:inline-flex;align-items:center}
@media(max-width:400px){
  #change-history .contact-pagination{gap:6px}
  #change-history .contact-pagination a{padding-inline:6px}
  #change-history .contact-pagination span{white-space:nowrap}
}
.contact-detail{background:var(--surface);padding:clamp(14px,3vw,24px);border:1px solid var(--border);border-radius:16px;margin:12px 0}
.contact-detail-header{margin-bottom:16px}.contact-detail-meta{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:8px}
.contact-body{margin:16px 0}.contact-pre{white-space:pre-wrap;word-wrap:break-word;padding:14px;background:var(--alt);border-radius:10px;font-size:14px;line-height:1.6;max-height:400px;overflow:auto}
.contact-answer-groups{display:grid;gap:12px;margin-top:12px;min-width:0}
.admin-workspace .contact-answer-group{margin:0;padding:14px 16px;border:1px solid var(--border);border-radius:10px;background:var(--page);min-width:0}
.admin-workspace .contact-answer-group>h4{margin:0 0 8px;font-size:1.125rem;color:var(--accent)}
.contact-answer-group .contact-answer-fields{gap:0;min-width:0}
.contact-answer-group .contact-answer-fields>div{display:grid;grid-template-columns:minmax(0,13rem) minmax(0,1fr);align-items:start;gap:8px 16px;padding:9px 0;border-top:1px solid var(--border)}
.contact-answer-group .contact-answer-fields dt{font-size:.875rem;font-weight:650;line-height:1.55;color:var(--muted)}
.contact-answer-group .contact-answer-fields dd{font-size:.9375rem;line-height:1.65;font-weight:500}
.contact-answer-empty{font-size:.8125rem;color:var(--muted);font-weight:400}
.contact-answer-choices,.contact-summary-choices{display:flex;flex-wrap:wrap;gap:6px;list-style:none;padding:0;margin:0;white-space:normal;min-width:0}
.contact-answer-choices li,.contact-summary-choices li{max-width:100%;padding:3px 9px;border:1px solid var(--border);border-radius:7px;background:var(--surface);color:var(--ink);overflow-wrap:anywhere;line-height:1.5}
.contact-answer-choices li{font-size:.875rem}
.contact-list-affiliation{display:block;margin-top:4px;font-size:.8125rem;font-weight:600;color:var(--ink);overflow-wrap:anywhere}
.contact-list-services{margin-top:5px;min-width:0;font-weight:400}
.contact-list-services>span{display:block;font-size:.75rem;font-weight:650;color:var(--muted);margin-bottom:3px}
.contact-summary-choices li{font-size:.75rem;font-weight:500}
.contact-history .contact-answer-group{padding:12px}
.contact-history .contact-answer-group .contact-answer-fields>div{grid-template-columns:minmax(0,1fr)}
.contact-history td:nth-child(3){min-width:18rem}
@media(max-width:650px){
  .admin-workspace .contact-answer-group{padding:12px}
  .contact-answer-group .contact-answer-fields>div{grid-template-columns:minmax(0,1fr);gap:3px}
  .contact-history table{min-width:0}
  .contact-history thead{position:absolute;clip-path:inset(100%);width:1px;height:1px;overflow:hidden}
  .contact-history tbody{display:grid;gap:10px}
  .contact-history tr{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:5px;padding:12px;border:1px solid var(--border);border-radius:8px;background:var(--surface)}
  .admin-workspace .contact-history td{padding:0;border:0;min-width:0;overflow-wrap:anywhere}
  .contact-history td:nth-child(1){grid-column:1;grid-row:1;color:var(--muted);font-size:.8125rem}
  .contact-history td:nth-child(2){grid-column:1;grid-row:2}
  .contact-history td:nth-child(3){grid-column:1/-1;grid-row:3;min-width:0}
  .contact-history td:nth-child(4){grid-column:2;grid-row:1}
}
.contact-status-form{margin-top:20px;padding-top:16px;border-top:1px solid var(--border)}
.contact-status-form form{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.contact-status-form select{padding:8px 12px;border:1px solid var(--border);border-radius:8px;font-size:15px;min-height:44px}
.contact-filters label:has(input[type=search]){flex:1 1 240px}.contact-filters input[type=search]{width:100%}.contact-status-form button{padding:8px 20px;border:none;border-radius:8px;background:var(--accent);color:var(--on-accent);font-size:15px;font-weight:600;cursor:pointer;min-height:44px}
.contact-toolbar{display:flex;justify-content:flex-end;margin-bottom:14px}.contact-primary,.contact-entry button{display:inline-flex;background:var(--accent);color:var(--on-accent)!important;padding:9px 16px;border:1px solid var(--accent);border-radius:8px;text-decoration:none;min-height:44px;font-weight:600;align-items:center;cursor:pointer}.contact-entry{display:grid;grid-template-columns:1fr 1fr;gap:15px;max-width:760px}.contact-entry label{display:grid;gap:5px;font-weight:600}.contact-entry label:has(textarea){grid-column:1/-1}.contact-entry input,.contact-entry select,.contact-entry textarea{background:var(--surface);border:1px solid var(--border);border-radius:8px;min-height:42px;padding:10px;font:inherit;color:var(--ink);min-width:0;width:100%}.contact-entry button{justify-self:start}
.contact-list-subject>a,.person-list-name>a{font-size:1rem;font-weight:700;overflow-wrap:anywhere}
.contact-list-route>.badge{margin-top:5px}
.record-status-label{display:block;color:var(--muted);font-size:.75rem;font-weight:600;margin-bottom:3px}
.record-review{margin-top:8px}
.record-review .review-control{justify-content:flex-start}
.summary-filter{display:block;color:var(--ink)!important;text-decoration:none;min-width:0}
.summary-filter .tile-label{color:var(--accent);text-decoration:underline}
.summary-filter[aria-current=true],.summary-filter:hover{background:var(--alt)}
@media(max-width:650px){
  .contact-entry{grid-template-columns:1fr}
  .admin-workspace .contact-list.stacked-table tbody td:nth-child(3){grid-column:1;color:var(--muted);font-size:.8125rem}
  .contact-list td:nth-child(3)>span{display:block;width:fit-content}
  .admin-workspace .contact-list.stacked-table tbody td:nth-child(4){grid-column:2}
  .admin-workspace .contact-list.stacked-table tbody td:nth-child(4)::before{display:none}
  .contact-list-subject>a,.person-list-name>a{display:inline-flex;align-items:center;min-height:44px}
  .record-review .review-control button{font-size:.8125rem;padding-inline:8px}
  .admin-workspace .person-list.stacked-table tbody td:nth-child(3){grid-column:2}
  .admin-workspace .person-list.stacked-table tbody td:nth-child(4){grid-column:1/-1}
  .person-list td:nth-child(4) .review-control{justify-content:flex-start}
}
`;
