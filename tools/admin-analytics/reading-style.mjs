// 管理画面の読みやすさの共通ルール。文字の下限・項目と値の並べ方・まとまりの面・残る見出しを、ここだけで決める。
// 各画面のCSSでは、同じ役割の見た目を作り直さない。dashboard.mjs の document() が最後に読み込む。
import { escape, statuses, statusStyle } from './charts.mjs';

/** 画面に出す文字の下限（px）。 */
export const minimumTextSize = 14;

/**
 * 画面の結論を1つだけ大きく示す帯。色・記号・言葉をそろえ、なぜその結論なのかを隣に書く。
 * kind は charts.mjs の statuses の名前。
 */
export function verdictBand(kind, label, value, reason = '') {
  const status = statuses[kind] ?? statuses.neutral;
  return `<div class="verdict-band" style="${statusStyle(status)}"><span class="verdict-icon" aria-hidden="true">${status.icon}</span><p><span class="verdict-label">${escape(label)}</span><strong>${escape(value)}</strong></p>${reason ? `<p class="verdict-reason">${escape(reason)}</p>` : ''}</div>`;
}

/** 同じ種類の項目を1枚の面にまとめる。rows は [項目名, 組み立て済みのHTML]。 */
export function factGroup(title, rows) {
  return `<section class="fact-group"><h3>${escape(title)}</h3><dl class="facts">${rows.map(([label, html]) => `<div><dt>${escape(label)}</dt><dd>${html}</dd></div>`).join('')}</dl></section>`;
}

const facts = ':is(.facts,.case-guidance,.visitor-facts,.result-next,.status-list)';
const head = ':is(main>section>:is(h2,.panel-top,.contact-detail-header):first-child,.estimate-admin>section>:is(h2,.panel-top):first-child,main>.page-group[open]>summary)';

// ログイン、ログアウト、権限エラーは管理メニューのない単独の画面。
const sectionWidth = 'main>section{--block-inline:clamp(14px,3vw,28px)}';

export const signedOutStyles = `
${sectionWidth}
main>section{background:var(--surface);padding:0 var(--block-inline) 20px;border:1px solid var(--block-line);border-radius:16px;margin:24px 0;box-shadow:var(--shadow-rest)}
main>section>h1:first-child{margin:0 calc(var(--block-inline)*-1) 16px;padding:14px var(--block-inline);background:var(--head-face);border-radius:15px 15px 0 0;font-size:clamp(1.35rem,4vw,1.75rem)}
.notice{background:var(--alt);border-left:4px solid var(--accent);padding:12px}
`;

export const readingStyles = `
/* 公開サイトと同じ白い面と淡い緑の見出し。操作中は面を動かさない。 */
.admin-shell{--block-inline:clamp(16px,2vw,24px);--block-radius:16px;--block-gap:18px}
.admin-sidebar{box-shadow:var(--shadow-rest);z-index:1}
.admin-header{background:transparent}
/* 本文直下の章だけは画面幅で左右の余白を決める。ほかの面は外枠の値を引き継ぐ。 */
${sectionWidth}
.admin-workspace main>:is(section,.page-group,.person-list,.contact-filters,.visitor-index),
.admin-workspace .estimate-admin>section{
  margin:0 0 var(--block-gap);padding:0 var(--block-inline) 18px;min-width:0;
  border:1px solid var(--block-line);border-radius:var(--block-radius);box-shadow:var(--shadow-rest);
  background:var(--surface)
}
.admin-workspace main>section>:is(h2,.panel-top):first-child,
.admin-workspace .estimate-admin>section>:is(h2,.panel-top):first-child,
.admin-workspace main>.page-group>summary{
  margin:0 calc(var(--block-inline)*-1) 14px;padding:11px var(--block-inline);
  background:var(--head-face);border-radius:calc(var(--block-radius) - 1px) calc(var(--block-radius) - 1px) 0 0
}
.admin-workspace main>section>h2:first-child,.admin-workspace main>section>.panel-top:first-child h2,
.admin-workspace main>.page-group>summary h2{margin:0;font-size:1.1875rem}
/* 文字が緑の見出しは、押して開くものだけ。 */
.admin-workspace main>.page-group>summary h2{color:var(--accent-hover)}
.admin-workspace main>section>.panel-top:first-child{align-items:center;justify-content:space-between}
.admin-workspace main>section>.panel-top:first-child .muted{color:var(--ink)}
/* 開閉する章は、閉じているときは見出しだけを1枚の面として見せる。 */
.admin-workspace main>.page-group{padding-bottom:0}
.admin-workspace main>.page-group>summary{margin-bottom:0;padding-block:12px;border-radius:calc(var(--block-radius) - 1px)}
.admin-workspace main>.page-group[open]>summary{border-radius:calc(var(--block-radius) - 1px) calc(var(--block-radius) - 1px) 0 0}
.admin-workspace main>.page-group>summary span{color:var(--ink)}
.admin-workspace main>.page-group>summary+.page-block{border-top:0}
.admin-workspace main>:is(.person-list,.contact-filters,.visitor-index){padding-block:14px}
/* 数字は1つずつ白い面に置く。見出しと同じ淡い緑にすると、気にする数字の色が埋もれる。 */
.admin-workspace .tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(144px,100%),1fr));gap:10px;margin:12px 0;border:0}
.tile{display:grid;align-content:start;min-width:0;gap:4px;overflow-wrap:anywhere}
.admin-workspace .tiles .tile{padding:12px 14px}
.tile-label{color:var(--muted)}
.admin-workspace .tile-label{font-size:.875rem;line-height:1.5;word-break:auto-phrase}
.admin-workspace .tile-value{font-size:clamp(1.6rem,2.3vw,2rem);line-height:1.15;font-weight:750}
.admin-workspace .tile .spark{height:24px;margin-top:2px;max-width:180px}
.admin-workspace .chart{padding:10px 0}
.admin-workspace :is(.tiles .tile,.metric,.case-tile,.history-kpis>div){border:1px solid var(--border);border-radius:10px;background:var(--surface)}
@media(min-width:1100px){.overview-focus .tiles{grid-template-columns:repeat(5,minmax(0,1fr))}}
@media(max-width:650px){
  /* 携帯でも囲いを残す。面を画面の端の手前まで広げ、その分だけ内側の余白を減らす。 */
  .admin-shell{--block-inline:12px;--block-radius:14px;--block-gap:12px}
  .admin-workspace main>:is(section,.page-group,.person-list,.contact-filters,.visitor-index),
  .admin-workspace .estimate-admin>section{margin-inline:-8px}
  .admin-workspace main>.admin-quicklinks{margin-bottom:8px}
  .admin-workspace .tiles{gap:8px;grid-template-columns:repeat(2,minmax(0,1fr))}
  .admin-workspace .overview-focus .tiles{grid-template-columns:1fr}
  .admin-workspace .tiles .tile{padding:10px}
}
@media(forced-colors:active){
  .admin-logo-text{forced-color-adjust:none;background:#fff}
  .admin-shell{--head-face:Canvas}
}

/* 項目名は左、値は右。1行ごとに細い線で区切り、どの名前の値かを目で追えるようにする。 */
.admin-workspace ${facts}{display:grid;gap:0;margin:8px 0;border:0}
.admin-workspace ${facts}>div{display:grid;grid-template-columns:minmax(0,11rem) minmax(0,1fr);gap:2px 16px;align-items:baseline;padding:10px 0;border:0;border-top:1px solid var(--border)}
.admin-workspace ${facts}>div:first-child{border-top:0}
.admin-workspace ${facts}>div>dt{font-size:.875rem;font-weight:650;line-height:1.6;color:var(--muted);overflow-wrap:anywhere}
.admin-workspace ${facts}>div>dd{margin:0;min-width:0;font-size:1rem;line-height:1.65;overflow-wrap:anywhere}
/* 同じ種類の項目を1枚の面にまとめる。地は白。 */
.fact-groups{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(24rem,100%),1fr));gap:12px;margin:12px 0;align-items:start}
.admin-workspace :is(.fact-group,.contact-body,.contact-reply,.contact-status-form){margin:12px 0;padding:14px 16px;border:1px solid var(--block-line);border-radius:12px;background:var(--surface);min-width:0}
.admin-workspace .fact-groups>.fact-group{margin:0}
.admin-workspace :is(.fact-group,.contact-body,.contact-reply,.contact-status-form)>h3:first-child{margin:0 0 4px;padding-bottom:8px;border-bottom:1px solid var(--block-line);font-size:1.0625rem}
.fact-note{margin:0;font-size:.875rem;color:var(--muted);overflow-wrap:anywhere}
/* 結論の帯。画面に1つだけ置く。 */
.verdict-band{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;margin:0 0 12px;padding:14px 16px;border:1px solid var(--status);border-radius:12px;background:var(--status-face)}
.verdict-band p{margin:0}
.verdict-icon{display:grid;place-items:center;flex:none;width:36px;height:36px;border-radius:50%;background:var(--status);color:var(--on-accent);font-size:1.125rem;font-weight:700}
.verdict-label{display:block;font-size:.875rem;line-height:1.4}
.verdict-band strong{display:block;font-size:1.375rem;line-height:1.35}
.verdict-reason{flex:1 1 16rem}
/* 連絡の詳細では、件名と対応状態を同じ見出しの行に置く。 */
.admin-workspace main>section>.contact-detail-header:first-child{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:4px 16px;margin:0 calc(var(--block-inline)*-1) 14px;padding:11px var(--block-inline);background:var(--head-face);border-radius:calc(var(--block-radius) - 1px) calc(var(--block-radius) - 1px) 0 0}
.admin-workspace .contact-detail-header h2{margin:0;font-size:1.1875rem;overflow-wrap:anywhere}
.admin-workspace .contact-detail-header .contact-detail-meta{margin:0}
.contact-detail>:is(.contact-body,.contact-reply,.contact-status-form){scroll-margin-top:40px}
/* 表は本文と同じ大きさに近づけ、見出しの行を淡い面で本文の行と分ける。 */
.admin-workspace .table-wrap table{font-size:.9375rem}
.admin-workspace .table-wrap thead th{font-size:.875rem;word-break:keep-all;overflow-wrap:break-word;line-height:1.45;color:var(--muted);font-weight:700}
/* グラフの真下の表や、並んだ表どうしは、別のまとまりと分かるだけの間をあける。 */
.admin-workspace :is(.bars,.table-wrap)+:is(.table-wrap,.more){margin-top:16px}
/* 補足や注意の面は白地にして、左の線の色で種類を分ける。淡い緑は見出しだけに使う。 */
.admin-workspace .notice{padding:10px 12px}
.admin-workspace :is(.notice,.case-note,.next-step,.core,.reply-ai,.contact-pre,.ai-entry,.admin-comparison),.source-facts>div{background:var(--surface);border:1px solid var(--border);border-radius:10px}
.admin-workspace :is(.notice,.case-note,.core){border-inline-start:4px solid var(--info-mark)}
.admin-workspace .next-step{border-inline-start:4px solid var(--accent)}
/* 面の最後の余白は面の内側の余白に任せる。 */
.admin-workspace :is(main>section,.fact-group,.contact-body,.contact-reply,.contact-status-form)>:last-child{margin-bottom:0}
.contact-list-route>span:first-child{display:block}
/* small と button は指定がなければブラウザー標準の大きさ（13px台）になる。個別の指定がある所は上書きしない。 */
:where(.admin-workspace) small,:where(.admin-workspace .case-form) button{font-size:${minimumTextSize / 16}rem}
/* 読んでいるまとまりの見出しを、画面の上に残す。次のまとまりに入ると、次の見出しに入れ替わる。 */
@media screen and (min-height:37.5em){
  .admin-workspace ${head}{position:sticky;top:0;z-index:2}
}
@media(max-width:650px){
  .admin-workspace ${facts}>div{grid-template-columns:minmax(0,1fr)}
  /* 短い値が並ぶ項目は、携帯でも左右に置いて高さを抑える。 */
  .admin-workspace :is(.fact-groups .facts,.visitor-facts)>div{grid-template-columns:minmax(0,8.5rem) minmax(0,1fr);gap:2px 10px}
  .admin-workspace :is(.fact-group,.contact-body,.contact-reply,.contact-status-form){padding:12px}
  /* 4列までの表は、右端の増減や率まで横に動かさずに読めるよう詰める。縦に積む表には当てない。 */
  .admin-workspace .table-wrap:not(.stacked-table) :is(th,td){padding-inline:5px;min-width:0}
  .admin-workspace .table-wrap:not(.stacked-table) :is(th,td):not(.num){min-width:4.5em;overflow-wrap:anywhere}
  .admin-workspace .table-wrap:not(.stacked-table) thead th{word-break:auto-phrase;white-space:normal}
}
@media(forced-colors:active){.verdict-band{border:2px solid CanvasText}}
`;
