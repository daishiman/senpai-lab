import { createHash } from 'node:crypto';

// 固定の処理だけをCSPのハッシュで許可する。表の値はDOMのテキストとして読み、行を移動するだけ。
// 閉じた見出しの中へのリンクは、先に見出しを開いてから移動する。
export const tableSortScript = String.raw`(() => {
  'use strict';
  const collator = new Intl.Collator('ja', { numeric: true, sensitivity: 'base' });
  const missing = /^(?:[-—–―]|未取得|未確認|未観測|未記録|未反映|未確定|不明|比較待ち|記録なし|データなし|対象外|なし|)$/;
  function sortKey(cell) {
    const text = (cell.dataset.sortValue ?? cell.textContent).trim().normalize('NFKC');
    if (missing.test(text.replace(/\s*\([^)]*\)$/, ''))) return null;
    const date = text.match(/^(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)(?:\s*(Z|JST|[+-]\d{2}:\d{2}))?)?$/);
    if (date) {
      const zone = date[3] === 'JST' || !date[3] ? '+09:00' : date[3];
      const stamp = Date.parse(date[1] + 'T' + (date[2] || '00:00') + zone);
      if (Number.isFinite(stamp)) return { number: stamp, text };
    }
    const amount = text.match(/^(?:実測)?([+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*(?:\/\s*[\d,]+)?\s*(?:%|pt|回|件|人|日|秒|分|円|時間|位|行|ページ|語)?(?:\s*\([^)]*\))?$/);
    if (amount) return { number: Number(amount[1].replace(/,/g, '').replace('−', '-')), text };
    return { number: null, text };
  }
  for (const table of document.querySelectorAll('.table-wrap > table')) {
    const headers = Array.from(table.tHead?.rows[0]?.cells ?? []);
    const body = table.tBodies[0];
    const original = Array.from(body?.rows ?? []);
    if (headers.length < 1 || original.length < 2 || original.some(row => row.cells.length !== headers.length)) continue;
    const values = original.map((row, index) => ({ row, index, keys: Array.from(row.cells, sortKey) }));
    const numeric = headers.map((_, index) => {
      const keys = values.map(value => value.keys[index]).filter(key => key !== null);
      return keys.length > 0 && keys.every(key => Number.isFinite(key.number));
    });
    const controls = document.createElement('div');
    controls.className = 'table-sort-mobile';
    const label = document.createElement('label');
    label.textContent = '並べ替え';
    const select = document.createElement('select');
    select.setAttribute('aria-label', (table.caption?.textContent || '表') + 'の並べ替え');
    select.add(new Option('元の順序', ''));
    label.append(select); controls.append(label);
    table.before(controls);
    const buttons = [];
    const icons = [];
    let active = -1, descending = false;
    function apply(column, reverse) {
      active = column; descending = reverse;
      const ordered = column < 0 ? values : values.slice().sort((a, b) => {
        const left = a.keys[column], right = b.keys[column];
        // 未取得・不明は常に末尾。同じ値は元の順序を維持する。
        if (left === null || right === null) return left === right ? a.index - b.index : left === null ? 1 : -1;
        const comparison = numeric[column] ? left.number - right.number : collator.compare(left.text, right.text);
        return (reverse ? -comparison : comparison) || a.index - b.index;
      });
      for (const value of ordered) body.append(value.row);
      headers.forEach((header, index) => {
        if (index === column) header.setAttribute('aria-sort', reverse ? 'descending' : 'ascending');
        else header.removeAttribute('aria-sort');
        icons[index].textContent = index !== column ? '↕' : reverse ? '▼' : '▲';
        buttons[index].title = index === column && reverse ? '昇順にする' : index === column ? '降順にする' : '並べ替える';
      });
      select.value = column < 0 ? '' : column + ':' + Number(reverse);
    }
    headers.forEach((header, index) => {
      const text = header.textContent.trim();
      const staticLabel = document.createElement('span');
      staticLabel.className = 'table-sort-label'; staticLabel.textContent = text;
      const button = document.createElement('button');
      button.type = 'button'; button.className = 'table-sort-button';
      button.textContent = text;
      const icon = document.createElement('span');
      icon.className = 'table-sort-icon'; icon.setAttribute('aria-hidden', 'true'); icon.textContent = '↕';
      button.append(icon); button.title = '並べ替える';
      header.replaceChildren(staticLabel, button);
      buttons.push(button); icons.push(icon);
      button.addEventListener('click', () => apply(index, active === index ? !descending : numeric[index]));
      select.add(new Option(text + '（昇順）', index + ':0'));
      select.add(new Option(text + '（降順）', index + ':1'));
    });
    select.addEventListener('change', () => {
      if (!select.value) apply(-1, false);
      else { const [column, order] = select.value.split(':'); apply(Number(column), order === '1'); }
    });
  }
  // 入力は画面内の照合だけに使う。絞り込みと並べ替えは同じ行に対して行う。
  const filter = document.getElementById('keyword-filter');
  if (filter) {
    const rows = document.querySelectorAll('#keyword-list tbody tr');
    const count = document.querySelector('output[for="keyword-filter"]');
    const normalize = text => text.normalize('NFKC').toLowerCase().replace(/\s+/g, '');
    filter.addEventListener('input', () => {
      const query = normalize(filter.value);
      let shown = 0;
      for (const row of rows) {
        row.hidden = !normalize(row.cells[0].textContent).includes(query);
        if (!row.hidden) shown++;
      }
      count.textContent = shown ? shown + '件' : '一致する重点検索語がありません';
    });
  }
  function reveal() {
    let id;
    try { id = decodeURIComponent(location.hash.slice(1)); } catch { return; }
    const target = id && document.getElementById(id);
    if (!target) return;
    let opened = false;
    for (let node = target; node; node = node.parentElement) {
      if (node.tagName === 'DETAILS' && !node.open) { node.open = true; opened = true; }
    }
    if (opened) target.scrollIntoView();
  }
  addEventListener('hashchange', reveal);
  document.addEventListener('click', event => {
    const link = event.target.closest?.('a[href]');
    if (link && link.hash && link.hash === location.hash && link.pathname === location.pathname && link.search === location.search) reveal();
  });
  reveal();
})();`;

export const tableSortHash = createHash('sha256').update(tableSortScript).digest('base64');

export const tableSortStyles = `
.keyword-links{display:flex;gap:.5rem 1.4rem;flex-wrap:wrap;margin-bottom:1rem}
.keyword-filter{display:inline-flex;align-items:center;flex-wrap:wrap;gap:.5rem;margin:.5rem .75rem .8rem 0;max-width:100%}
.keyword-filter input{font:inherit;color:inherit;max-width:100%;min-height:44px;border:1px solid var(--border);border-radius:6px;padding:.5rem .75rem}
#keyword-list tr[hidden]{display:none!important}
.table-sort-button{display:flex;width:100%;align-items:center;justify-content:space-between;gap:.35rem;margin:0;padding:0;min-height:32px;text-align:inherit;white-space:normal;border:0;background:transparent;color:inherit;font:inherit;cursor:pointer}
.num .table-sort-button{justify-content:flex-end}
.table-sort-button:hover{color:var(--accent);text-decoration:underline}
.table-sort-button:focus-visible,.table-sort-mobile select:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.table-sort-icon{flex:none;color:var(--muted);font-size:.78em}
th[aria-sort] .table-sort-icon{color:var(--accent)}
.table-sort-label,.table-sort-mobile{display:none}
@media(max-width:650px){
 .stacked-table .table-sort-button{display:none}.stacked-table .table-sort-label{display:inline}
 .stacked-table .table-sort-mobile{display:block;margin:0 0 .5rem}
 .table-sort-mobile label{display:flex;align-items:center;flex-wrap:wrap;gap:.4rem;font-size:.8125rem;color:var(--muted);font-weight:600}
 .table-sort-mobile select{min-width:0;max-width:100%;flex:1;min-height:44px;border:1px solid var(--border);border-radius:6px;padding:.35rem .5rem;background:var(--surface);color:var(--ink);font:inherit}
}
`;
