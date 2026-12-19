// 問い合わせ・連絡者の HTML レンダリング。CSP で JavaScript を禁止しているため、
// HTML とインライン CSS のみで動作する。全外部データを escape() でエスケープする。
import { badge, change, dataTable, escape, number, statTile } from './charts.mjs';

const STATUS_LABELS = { new: '新規', in_progress: '対応中', resolved: '対応済み', archived: 'アーカイブ' };
const STATUS_TONES = { new: 'warning', in_progress: 'serious', resolved: 'good', archived: 'neutral' };
const SOURCE_LABELS = { google_form: 'Googleフォーム', line: 'LINE', gmail:'Gmail', manual: '手動' };

function statusBadge(status) {
  return badge(STATUS_TONES[status] ?? 'neutral', STATUS_LABELS[status] ?? status ?? '不明');
}

function sourceBadge(source) {
  return badge('neutral', SOURCE_LABELS[source] ?? source ?? '不明');
}

function shortDateTime(iso) {
  if (!iso) return '—';
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.valueOf())) return '—';
    return d.toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo', month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  } catch { return '—'; }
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

function parsedMetadata(contact) {
  try {
    const value = JSON.parse(contact.metadata || '{}');
    return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
  } catch { return {}; }
}

function answerValue(value) {
  if (Array.isArray(value)) return value.map(item => Array.isArray(item) ? item.join('、') : String(item ?? '')).join('\n');
  if (value !== null && typeof value === 'object') return JSON.stringify(value, null, 2);
  return String(value ?? '');
}

function formAnswers(contact) {
  const metadata = parsedMetadata(contact);
  if (Array.isArray(metadata.answers)) {
    return `<dl class="facts contact-answer-fields">${metadata.answers.map(answer => `<div><dt>${escape(answer.title)}</dt><dd>${escape(answerValue(answer.value)) || '（未回答）'}</dd></div>`).join('')}</dl>`;
  }
  const extra = Object.entries(metadata).filter(([key]) => !['timestamp','responseId','formTitle'].includes(key));
  return `<p class="muted">フォームの原本項目はまだ同期されていません。保存済みの内容とメールアドレスを表示しています。</p><dl class="facts contact-answer-fields"><div><dt>相談したいこと</dt><dd>${escape(contact.body) || '—'}</dd></div><div><dt>返信用メールアドレス</dt><dd>${escape(contact.email) || '—'}</dd></div>${extra.map(([key, value]) => `<div><dt>${escape(key)}</dt><dd>${escape(answerValue(value))}</dd></div>`).join('')}</dl>`;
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
    const mode = reply.mode==='self' ? '自分への確認送信' : reply.mode==='both' ? '先方と自分へ送信' : '以前の返信';
    return `<article class="reply-record"><div class="contact-detail-meta">${badge(tone,label)}<time>${shortDateTime(reply.created_at)}</time>${contactLink}${retryLink}</div><h4>${escape(reply.subject)}</h4><p class="muted">${mode}・宛先 ${escape(reply.recipient)}${reply.bcc?`・控え（Bcc） ${escape(reply.bcc)}`:''}</p><details><summary>送信内容を確認</summary><pre class="contact-pre">${escape(reply.body)}</pre>${reply.provider_id ? `<p class="muted">Gmail メッセージID ${escape(reply.provider_id)}</p>` : ''}</details>${['sending','uncertain'].includes(reply.status) ? `<p role="status" class="notice">Gmailの送信済みメールで確認してください。照合用のメールID ${escape(reply.id)}@senpai-lab.com</p>` : ''}</article>`;
  }).join('');
  const totalPages = Math.ceil(replies.total / 50);
  const baseUrl = '/admin/analytics/?' + new URLSearchParams(personId ? {view:'people', id:personId} : {view:'contacts', id:contactId});
  const pager = totalPages > 1 ? `<nav class="contact-pagination" aria-label="返信履歴のページ送り">${replies.page > 1 ? `<a href="${escape(baseUrl)}&reply_page=${replies.page-1}#reply-history">前へ</a>` : ''}<span>${replies.page} / ${totalPages}</span>${replies.page < totalPages ? `<a href="${escape(baseUrl)}&reply_page=${replies.page+1}#reply-history">次へ</a>` : ''}</nav>` : '';
  return rows + pager;
}

function renderReply(contact, replies) {
  if (!replies) return '';
  const { recipient, sender, draft, gmailReady, aiReady, ai, notice, noticeError, sendMode } = replies;
  const compose = (to,copy) => `https://mail.google.com/mail/?${new URLSearchParams({authuser:sender,view:'cm',fs:'1',to,su:draft.subject,...(copy?{bcc:sender}:{})})}`;
  const job=ai?.job;
  const active=job && ['queued','running'].includes(job.status);
  const refresh='/admin/analytics/?'+new URLSearchParams({view:'contacts',id:contact.id,...(job?{ai_job:job.id}:{})})+'#reply';
  const stateLabels={queued:'Codexの作成待ち',running:'Codexで作成中',completed:'AI下書きの作成完了',failed:'AI下書きの作成失敗'};
  const state = job ? `<p role="status" class="notice">${escape(stateLabels[job.status] ?? '確認中')}${job.status==='queued' && job.attempt>0?'（再試行待ち）':''}${job.status==='completed'?'。下の件名と本文を確認・編集してください。':job.status==='failed'?'。必要に応じ、もう一度作成するか手入力してください。':''}</p>${active?`<p><a class="contact-refresh" href="${escape(refresh)}">AI下書きの状況を更新</a></p>`:''}` : '';
  return `<section id="reply" class="contact-reply"><h3>メール返信</h3><dl class="facts"><div><dt>差出人</dt><dd>${escape(sender)}</dd></div><div><dt>先方のメールアドレス</dt><dd>${escape(recipient) || '返信用メールアドレスなし'}</dd></div></dl>
    ${notice ? `<p role="${noticeError ? 'alert' : 'status'}" class="notice">${escape(notice)}</p>` : ''}
    ${state}
    ${recipient ? '' : '<p class="notice">先方へのメールアドレスが登録されていません。自分だけに確認送信できます。</p>'}
    <form class="contact-entry reply-entry" method="POST" action="/admin/analytics/?view=contacts">
      <input type="hidden" name="id" value="${escape(contact.id)}"><input type="hidden" name="nonce" value="${escape(draft.nonce)}"><input type="hidden" name="ai_nonce" value="${escape(ai?.nonce)}">
      <label>件名<input name="subject" required maxlength="200" value="${escape(draft.subject)}"></label>
      <label>本文<textarea name="body" rows="10" required maxlength="10000" placeholder="お問い合わせへの返信を入力してください。">${escape(draft.body)}</textarea></label>
      ${aiReady ? `<div class="reply-ai"><label>AIへの補足指示（任意）<textarea name="guidance" maxlength="1000" rows="2" placeholder="例：オンラインでの打ち合わせを提案する"></textarea></label><label class="reply-check"><input type="checkbox" name="ai_confirm" value="yes">問い合わせ内容の必要部分をMacのCodexへ渡して下書きを作成することを確認しました。</label><button type="submit" name="operation" value="reply_ai" formnovalidate class="reply-secondary"${active?' disabled':''}>AIで返信文を作成（Codex）</button></div>` : '<p class="muted">AI下書きはCodex連携設定後に利用できます。追加のAI API契約は不要です。</p>'}
      ${gmailReady ? `<fieldset class="reply-destinations"><legend>送信先</legend>${recipient?`<label class="reply-check"><input type="radio" name="send_mode" value="both"${sendMode==='both'?' checked':''}>先方へ送信・自分へ控え${recipient.toLowerCase()===sender.toLowerCase()?'（同一アドレスのため1通）':`（Bcc ${escape(sender)}）`}</label>`:''}<label class="reply-check"><input type="radio" name="send_mode" value="self"${sendMode==='self'?' checked':''}>自分だけに確認送信（${escape(sender)}）</label></fieldset><label class="reply-check"><input type="checkbox" name="send_confirm" value="yes" required>宛先と本文を確認しました。</label><button type="submit" name="operation" value="reply_send">Gmailから送信する</button>` : '<p class="muted">管理画面から送信するにはGmailの認証設定が必要です。</p>'}
      </form>${recipient?`<p><a href="${escape(compose(recipient,recipient.toLowerCase()!==sender.toLowerCase()))}" target="_blank" rel="noopener noreferrer">Gmailでメールを作成する（先方と自分へ）</a></p>`:''}<p><a href="${escape(compose(sender,false))}" target="_blank" rel="noopener noreferrer">Gmailで自分宛ての確認メールを作成する</a></p>
    ${ai?.usage ? `<details><summary>AIの今月の利用状況</summary><dl class="facts"><div><dt>作成要求</dt><dd>${number(ai.usage.requests)}</dd></div><div><dt>作成試行回数</dt><dd>${number(ai.usage.attempts)}</dd></div><div><dt>作成完了</dt><dd>${number(ai.usage.completed)}</dd></div></dl></details>` : ''}
    <h3 id="reply-history">返信履歴</h3>${replyHistory(replies, contact.id)}</section>`;
}

// ---- 未接続・エラー表示 ----

function notConnected(context) {
  return `<section class="contact-notice"><h2>問い合わせデータベース</h2><p class="notice">${escape(context.message || 'D1（ADMIN_CONTACTS）が未接続です。')}</p>
    <p>設定手順は <a href="#setup">下記</a> を参照してください。</p>
    <details id="setup"><summary>接続手順</summary><ol>
    <li>wrangler.toml に <code>[[d1_databases]]</code> バインディングを追加<br><code>binding = "ADMIN_CONTACTS"</code></li>
    <li><code>wrangler d1 execute ADMIN_CONTACTS --file=tools/admin-analytics/contact-schema.sql</code> でテーブルを作成</li>
    <li>Google フォーム連携: tools/admin-analytics/google-forms-bridge.gs を Apps Script に設置</li>
    <li>LINE 連携: LINE Developers コンソールで Webhook URL を設定</li>
    </ol></details></section>`;
}

function errorDisplay(context) {
  return `<section class="contact-notice"><p class="notice" role="alert">${escape(context.message || 'データの取得に失敗しました。')}</p></section>`;
}

// ---- 問い合わせサマリ（overview 用） ----

export function renderContactSummary(context) {
  if (!context.connected) return notConnected(context);
  if (context.error) return errorDisplay(context);

  const { totalContacts, totalPeople, byStatus, bySource, recent } = context;
  const statusRows = Object.entries(STATUS_LABELS).map(([key, label]) => [label, number(byStatus?.[key] ?? 0)]);
  const sourceRows = Object.entries(SOURCE_LABELS).map(([key, label]) => [label, number(bySource?.[key] ?? 0)]);

  return `<section><h2>問い合わせの概況</h2>
    <div class="contact-tiles">
      <div class="contact-tile"><span class="contact-tile-label">総問い合わせ数</span><strong class="contact-tile-value">${number(totalContacts)}</strong></div>
      <div class="contact-tile"><span class="contact-tile-label">登録済み連絡者</span><strong class="contact-tile-value">${number(totalPeople)}</strong></div>
      <div class="contact-tile"><span class="contact-tile-label">未対応</span><strong class="contact-tile-value">${number(byStatus?.new ?? 0)}</strong></div>
    </div>
    <div class="split"><div>${dataTable(['ステータス', '件数'], statusRows)}</div><div>${dataTable(['経路', '件数'], sourceRows)}</div></div>
    ${recent?.length ? `<h3>最近の問い合わせ</h3>${dataTable(['日時', '経路', '名前', '件名', '状態'], recent.map(row => [shortDateTime(row.received_at), sourceBadge(row.source), escape(truncate(row.name, 20)), escape(truncate(row.subject, 40)), statusBadge(row.status)]))}` : ''}
    <p><a href="/admin/analytics/?view=contacts">問い合わせ一覧を見る →</a></p>
    <p><a href="/admin/analytics/?view=people">連絡者一覧を見る →</a></p></section>`;
}

// ---- 問い合わせ一覧ページ ----

export function renderContactPage(context) {
  if (!context.connected) return notConnected(context);
  if (context.error) return errorDisplay(context);

  // 詳細ページ
  if (context.view === 'contact_new') return renderManualEntry(context);
  if (context.view === 'contact_detail') {
    return renderContactDetail(context.contact, context.replies);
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
    const link = `<a href="/admin/analytics/?view=contacts&id=${escape(encodeURIComponent(row.id))}">${escape(truncate(row.subject || row.body, 80)) || '（件名なし）'}</a>`;
    return `<tr>
      <td>${shortDateTime(row.received_at)}</td>
      <td>${sourceBadge(row.source)}</td>
      <td>${escape(truncate(row.name || row.person_name || row.line_display_name || row.email || '連絡者未確認', 80))}${row.email && (row.name || row.person_name || row.line_display_name) ? `<small class="contact-list-email muted">${escape(row.email)}</small>` : ''}</td>
      <td>${link}${row.subject && row.body ? `<small class="contact-list-email muted">${escape(truncate(row.body,120))}</small>` : ''}</td>
      <td>${statusBadge(row.status)}</td>
    </tr>`;
  }).join('');

  const summary = context.summary;
  return `<div class="contact-toolbar"><a class="contact-refresh" href="${escape(baseUrl + '&page=' + page)}">最新の受信記録を表示</a><a class="contact-primary" href="/admin/analytics/?view=contacts&mode=new">受信記録を追加</a></div>${summary ? `<section><h2>登録済みの受信記録</h2><div class="tiles">${statTile({label:'直近7日（昨日まで）',value:summary.received,previous:summary.receivedPrevious,comparable:true})}${statTile({label:'新規の連絡',value:summary.byStatus?.new??0,note:'対応状況'})}${statTile({label:'対応中',value:summary.byStatus?.in_progress??0,note:'対応状況'})}</div><p class="muted">受信元の設定：Googleフォーム ${context.sourceSettings?.google_form?'設定あり':'未設定'}・LINE ${context.sourceSettings?.line?'設定あり':'未設定'}・Gmail ${context.sourceSettings?.gmail?'設定あり':'未設定'}。集計はDBに登録済みの受信記録です。</p></section>` : ''}${filterForm}
    <p class="muted">${number(total)}件${currentStatus || currentSource || currentQ ? '（絞り込み結果）' : ''}</p>
    ${contacts?.length ? `<div class="table-wrap contact-list"><table><thead><tr><th>日時</th><th>経路</th><th>連絡者・返信用メール</th><th>件名・内容</th><th>状態</th></tr></thead><tbody>${rows}</tbody></table></div>` : '<p>問い合わせはまだありません。</p>'}
    ${pagination(page, totalPages, baseUrl)}`;
}

function renderManualEntry(context) {
  const localDate = new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Tokyo',dateStyle:'short',timeStyle:'short'}).format(new Date()).replace(' ','T');
  return `<p><a href="/admin/analytics/?view=contacts">← 受信一覧に戻る</a></p><section><h2>受信記録を手動で追加</h2><p class="muted">電話・メール・対面などで実際に受け付けた内容を登録します。</p><form class="contact-entry" method="POST" action="/admin/analytics/?view=contacts"><input type="hidden" name="operation" value="manual_contact"><input type="hidden" name="nonce" value="${escape(context.nonce)}"><label>受信日時（日本時間）<input required type="datetime-local" name="received_at" value="${escape(localDate)}"></label><label>経路<select name="channel" required>${['電話','メール','LINEの過去の連絡','対面','その他'].map(value=>`<option>${value}</option>`).join('')}</select></label><label>名前<input name="name" maxlength="500" autocomplete="name"></label><label>返信用メール<input name="email" maxlength="500" type="email" autocomplete="email"></label><label>件名<input name="subject" maxlength="500"></label><label>受信した内容（必須）<textarea name="body" maxlength="10000" rows="7" required></textarea></label><button type="submit">受信記録を保存</button></form></section>`;
}

function renderContactDetail(contact, replies) {
  if (!contact) return '<p class="notice">問い合わせが見つかりません。</p>';

  const meta = parsedMetadata(contact);
  const extraFields = Object.entries(meta).filter(([key]) => !['timestamp', 'responseId'].includes(key));

  return `<p><a href="/admin/analytics/?view=contacts">← 一覧に戻る</a></p>
    <section class="contact-detail">
      <div class="contact-detail-header">
        <h2>${escape(contact.subject || (contact.source === 'google_form' ? 'Googleフォームのご相談' : '（件名なし）'))}</h2>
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
      ${contact.source === 'google_form' ? `<div class="contact-body"><h3>Googleフォームの回答</h3>${meta.formTitle ? `<p>${escape(meta.formTitle)}</p>` : ''}${formAnswers(contact)}</div>` : `<div class="contact-body"><h3>内容</h3><pre class="contact-pre">${escape(contact.body)}</pre></div>${extraFields.length ? `<details><summary>追加フィールド（${extraFields.length}件）</summary><dl class="facts">${extraFields.map(([key, value]) => `<div><dt>${escape(key)}</dt><dd>${escape(answerValue(value))}</dd></div>`).join('')}</dl></details>` : ''}`}
      ${renderReply(contact, replies)}
      <div class="contact-status-form">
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

export function renderPeoplePage(context) {
  if (!context.connected) return notConnected(context);
  if (context.error) return errorDisplay(context);

  // 詳細ページ
  if (context.view === 'person_detail') {
    return renderPersonDetail(context.person, context.contacts, context);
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

  const rows = (people ?? []).map(row => `<tr>
    <td><a href="/admin/analytics/?view=people&id=${escape(row.id)}">${escape(row.name || row.line_display_name || row.email || '（名前なし）')}</a></td>
    <td>${escape(row.email || '—')}</td>
    <td>${escape(row.line_display_name || '—')}</td>
    <td class="num">${number(row.contact_count ?? 0)}</td>
    <td>${shortDate(row.last_contact_at)}</td>
  </tr>`).join('');

  return `<div class="contact-toolbar"><a class="contact-refresh" href="${escape(baseUrl + '&page=' + page)}">最新の連絡者を表示</a></div>${searchForm}
    <p class="muted">${number(total)}件の連絡者</p>
    ${people?.length ? `<div class="table-wrap"><table><thead><tr><th>名前</th><th>メール</th><th>LINE名</th><th class="num">件数</th><th>最終連絡</th></tr></thead><tbody>${rows}</tbody></table></div>` : '<p>登録された連絡者はまだいません。</p>'}
    ${pagination(page, totalPages, baseUrl)}`;
}

function renderPersonDetail(person, contacts, context) {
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
      ${contacts?.length ? `<div class="table-wrap contact-history"><table><thead><tr><th>日時</th><th>経路</th><th>件名・内容</th><th>状態</th></tr></thead><tbody>${contacts.map(row=>`<tr><td>${shortDateTime(row.received_at)}</td><td>${sourceBadge(row.source)}</td><td><a href="/admin/analytics/?view=contacts&id=${escape(encodeURIComponent(row.id))}">${escape(truncate(row.subject || row.body,80)) || '（件名なし）'}</a>${row.source === 'google_form' ? `<details><summary>フォーム回答の詳細</summary>${formAnswers(row)}</details>` : ''}</td><td>${statusBadge(row.status)}</td></tr>`).join('')}</tbody></table></div>${pagination(context.historyPage,context.historyTotalPages,'/admin/analytics/?'+new URLSearchParams({view:'people',id:person.id}))}` : '<p class="muted">受信履歴はありません。</p>'}
      <h3 id="reply-history">返信履歴</h3>${replyHistory(context.replies, null, person.id)}
    </section>`;
}

// ---- スタイル（既存の dashboard/charts スタイルと共存する） ----

export const contactStyles = `
.reply-destinations{display:grid;gap:10px;border:1px solid var(--border);border-radius:8px;padding:12px;min-width:0}.reply-destinations legend{font-weight:700}.reply-check input[type=radio]{width:20px;min-height:20px;flex:0 0 20px;margin-top:3px;accent-color:var(--accent)}.reply-entry button:disabled{opacity:.55;cursor:default}
.contact-toolbar{gap:8px;flex-wrap:wrap}.contact-refresh{display:inline-flex;align-items:center;min-height:44px;border:1px solid var(--border);border-radius:8px;padding:9px 16px;text-decoration:none;font-weight:600;background:var(--surface)}
.contact-list-email{display:block;margin-top:5px;font-size:13px;overflow-wrap:anywhere}.contact-answer-fields dd{white-space:pre-wrap;overflow-wrap:anywhere}.contact-answer-fields dt{overflow-wrap:anywhere}.contact-reply{margin-top:24px;padding-top:16px;border-top:1px solid var(--border)}.reply-entry{grid-template-columns:1fr!important}.reply-entry p{margin:0}.reply-ai{display:grid;gap:10px;background:var(--alt);padding:12px;border-radius:10px}.reply-entry .reply-check{display:flex;align-items:start;gap:8px;font-weight:400}.reply-check input[type=checkbox]{width:20px;min-height:20px;flex:0 0 20px;margin-top:3px;accent-color:var(--accent)}.reply-entry button.reply-secondary{background:var(--surface);color:var(--accent)!important}.reply-record{padding:12px 0;border-top:1px solid var(--border);overflow-wrap:anywhere}.reply-record h4,.reply-record p{margin:8px 0}.reply-record details summary{min-height:44px;display:flex;align-items:center}
.contact-notice{margin:20px 0}
.contact-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(140px,100%),1fr));gap:12px;margin:16px 0}
.contact-tile{display:grid;gap:4px;padding:16px;border:1px solid var(--border);border-radius:14px;background:var(--surface)}
.contact-tile-label{font-size:14px;color:var(--muted)}.contact-tile-value{font-size:28px;line-height:1.2;font-variant-numeric:tabular-nums}
.contact-filters{display:flex;flex-wrap:wrap;gap:12px;align-items:end;margin:0 0 16px;padding:16px;background:var(--surface);border:1px solid var(--border);border-radius:12px}
.contact-filters label{display:grid;gap:4px;font-size:13px;font-weight:600;color:var(--muted)}
.contact-filters select,.contact-filters input[type="search"]{padding:8px 12px;border:1px solid var(--border);border-radius:8px;font-size:15px;background:var(--page);color:var(--ink);min-height:44px}
.contact-filters button{padding:8px 20px;border:none;border-radius:8px;background:var(--accent);color:var(--on-accent,#fff);font-size:15px;font-weight:600;cursor:pointer;min-height:44px}
.contact-filters button:hover{opacity:.9}
.contact-pagination{display:flex;gap:12px;align-items:center;justify-content:center;padding:16px 0;font-variant-numeric:tabular-nums}
.contact-pagination a{padding:8px 16px;border:1px solid var(--border);border-radius:8px;text-decoration:none;min-height:44px;display:inline-flex;align-items:center}
.contact-detail{background:var(--surface);padding:clamp(14px,3vw,24px);border:1px solid var(--border);border-radius:16px;margin:12px 0}
.contact-detail-header{margin-bottom:16px}.contact-detail-meta{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:8px}
.contact-body{margin:16px 0}.contact-pre{white-space:pre-wrap;word-wrap:break-word;padding:14px;background:var(--alt);border-radius:10px;font-size:14px;line-height:1.6;max-height:400px;overflow:auto}
.contact-status-form{margin-top:20px;padding-top:16px;border-top:1px solid var(--border)}
.contact-status-form form{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.contact-status-form select{padding:8px 12px;border:1px solid var(--border);border-radius:8px;font-size:15px;min-height:44px}
.contact-filters label:has(input[type=search]){flex:1 1 240px}.contact-filters input[type=search]{width:100%}.contact-status-form button{padding:8px 20px;border:none;border-radius:8px;background:var(--accent);color:var(--on-accent,#fff);font-size:15px;font-weight:600;cursor:pointer;min-height:44px}
.contact-toolbar{display:flex;justify-content:flex-end;margin-bottom:14px}.contact-primary,.contact-entry button{display:inline-flex;background:var(--accent);color:var(--on-accent,#fff)!important;padding:9px 16px;border:1px solid var(--accent);border-radius:8px;text-decoration:none;min-height:44px;font-weight:600;align-items:center;cursor:pointer}.contact-entry{display:grid;grid-template-columns:1fr 1fr;gap:15px;max-width:760px}.contact-entry label{display:grid;gap:5px;font-weight:600}.contact-entry label:has(textarea){grid-column:1/-1}.contact-entry input,.contact-entry select,.contact-entry textarea{background:var(--surface);border:1px solid var(--border);border-radius:8px;min-height:42px;padding:10px;font:inherit;color:var(--ink);min-width:0;width:100%}.contact-entry button{justify-self:start}@media(max-width:650px){.contact-entry{grid-template-columns:1fr}.contact-list table{min-width:0}.contact-list thead{position:absolute;clip-path:inset(100%);width:1px;height:1px;overflow:hidden}.contact-list tbody{display:grid;gap:9px}.contact-list tr{display:grid;grid-template-columns:1fr auto;gap:5px;padding:12px;border:1px solid var(--border);border-radius:8px;background:var(--surface)}.contact-list td{padding:0;border:0;overflow-wrap:anywhere}.contact-list td:nth-child(1){grid-column:1;grid-row:1;color:var(--muted);font-size:13px}.contact-list td:nth-child(2){grid-column:2;grid-row:2}.contact-list td:nth-child(3){grid-column:1;grid-row:2;font-weight:600}.contact-list td:nth-child(4){grid-column:1/-1;grid-row:3}.contact-list td:nth-child(5){grid-column:2;grid-row:1}.contact-list td:nth-child(4) a{display:block;padding:5px 0}}
`;
