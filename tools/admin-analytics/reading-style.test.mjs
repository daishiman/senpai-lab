import test from 'node:test';
import assert from 'node:assert/strict';
import { adminDashboard, document as adminDocument } from './dashboard.mjs';
import { snapshotV2 } from './fixture.mjs';
import { ADMIN_PAGES } from './layout.mjs';
import { createContactFixtureDb } from './contact-fixture.mjs';
import { getContactContext } from './contact-store.mjs';
import { youtubePage } from './youtube-page.mjs';
import { factGroup, minimumTextSize, readingStyles, verdictBand } from './reading-style.mjs';

const page = view => adminDocument('確認', adminDashboard(structuredClone(snapshotV2), new URLSearchParams({ view })), true);
const styles = html => {
  const css = [...html.matchAll(/<style>([^]*?)<\/style>/g)].map(match => match[1]).join('\n');
  assert.ok(css.length > 1000, 'CSSを取り出せている');
  return css;
};

function smallText(css) {
  const small = [];
  for (const [, selectors, body] of css.matchAll(/([^{}]*)\{([^{}]*)\}/g)) {
    for (const [, size, unit] of body.matchAll(/font-size\s*:\s*(\d*\.?\d+)(px|rem)/g)) {
      if (Number(size) * (unit === 'rem' ? 16 : 1) >= minimumTextSize) continue;
      for (const selector of selectors.split(',')) {
        if (!/\.chart \.(axis|value)$|-icon$/.test(selector.trim())) small.push(selector.trim());
      }
    }
  }
  return small;
}

test('本文は14px以上とし、図の中の文字と記号だけを除く', () => {
  assert.equal(minimumTextSize, 14);
  assert.deepEqual(smallText('.a{font-size:.75rem}.b{font-size:12px}@media print{.c{font-size:13px}}'), ['.a', '.b', '.c']);
  assert.deepEqual(smallText('.a{font-size:1rem}.b{font-size:14px}.chart .axis,.chart .value{font-size:6px}.badge-icon{font-size:.6875rem}'), []);
  assert.deepEqual(smallText('.chart .axis,.chart small{font-size:6px}'), ['.chart small']);
});

test('管理画面全体と収録画面で追加するCSSに下限未満の指定がない', async t => {
  const { env, sqliteDb } = createContactFixtureDb();
  t.after(() => sqliteDb.close());
  const contacts = await getContactContext(env, new URLSearchParams(), 'contacts');
  for (const { id } of ADMIN_PAGES) {
    const params = new URLSearchParams({ view: id });
    let html;
    if (id === 'youtube') {
      const response = await youtubePage(new Request('https://example.org/'));
      html = await response.text();
      assert.match(html, /<style>#studioYt/);
    } else {
      html = adminDocument('確認', adminDashboard(structuredClone(snapshotV2), params, contacts), true);
    }
    const css = styles(html);
    assert.deepEqual(smallText(css), [], id);
  }
  assert.deepEqual(smallText(styles(adminDocument('ログイン', ''))), []);
  assert.match(readingStyles, /:where\(\.admin-workspace\) small/, 'ブラウザー標準で小さくなる small も下限にそろえる');
});

test('見出しは読んでいるまとまりの間だけ残し、スクロールに合わせた動きは付けない', () => {
  const css = styles(page('overview'));
  assert.match(css, /@media screen and \(min-height:37\.5em\)\{[^]*?position:sticky;top:0/);
  assert.doesNotMatch(css, /animation-timeline|view-timeline|scroll-timeline/);
});

test('結論は色・記号・言葉で示し、項目は名前と値の組でまとめる', () => {
  const band = verdictBand('good', '判定', '<有効>', '理由&根拠');
  assert.match(band, /--status-face:[^]*✓[^]*判定[^]*&lt;有効&gt;[^]*理由&amp;根拠/);
  assert.doesNotMatch(verdictBand('good', '判定', '有効'), /verdict-reason/);
  assert.equal(factGroup('相談<1>', [['項目', '<b>値</b>']]), '<section class="fact-group"><h3>相談&lt;1&gt;</h3><dl class="facts"><div><dt>項目</dt><dd><b>値</b></dd></div></dl></section>');
});

test('色の見方は、色の札がある画面にだけ1度出す', () => {
  const count = view => (page(view).match(/class="signal-guide"/g) ?? []).length;
  assert.equal(count('traffic'), 1);
  assert.equal(count('system'), 0);
});
