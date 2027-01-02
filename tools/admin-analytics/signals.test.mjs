import test from 'node:test';
import assert from 'node:assert/strict';
import { average, averageRate, changeCell, dataTable, lineChart, rate, rateCell, signal, signalGuide, sparkline } from './charts.mjs';
import { describe, judge, judgeRate, signals, trend } from './signals.mjs';

test('増減は、差の大きさと偶然の揺れの両方を見て色を決める', () => {
  assert.equal(judge(212, 223), 'flat', '1割未満の差は騒がない');
  assert.equal(judge(0, 1), 'flat', '1件だけの差は、割合が大きくても騒がない');
  assert.equal(judge(93, 64), 'up');
  assert.equal(judge(8, 12), 'watch', '3割減でも件数が少なければ赤にしない');
  assert.equal(judge(300, 500), 'down', '件数が十分で、はっきり減ったときだけ赤');
  for (const [now, before] of [[null, 5], [5, null], [undefined, 5], [NaN, 5], [-1, 5]]) assert.equal(judge(now, before), 'info', '欠測を0として比べない');
});

test('小さいほど良い数字は、増えたときを悪化として扱い、矢印は実際の向きのまま示す', () => {
  assert.equal(judge(300, 500, { better: 'lower' }), 'up');
  assert.equal(judge(500, 300, { better: 'lower' }), 'down');
  assert.deepEqual(describe('down', 200, 'lower'), { icon: '▲', word: 'はっきり悪くなっている' });
  assert.deepEqual(describe('up', -200, 'lower'), { icon: '▼', word: '良くなっている' });
});

test('率の悪化は、分母が分からない・少ないときに赤と言い切らない', () => {
  assert.equal(judge(.02, .05, { kind: 'rate' }), 'watch');
  assert.equal(judge(.02, .05, { kind: 'rate', trials: [100, 100] }), 'watch');
  assert.equal(judge(.02, .05, { kind: 'rate', trials: [2000, 2000] }), 'down');
});

test('表の率は同じ表の平均と比べ、件数が足りないものには色を付けない', () => {
  const average = averageRate([[14, 39], [14, 171], [9, 171], [8, 39], [3, null]]);
  assert.ok(Math.abs(average - 45 / 420) < 1e-9, '閲覧数のない行は平均に入れない');
  assert.equal(judgeRate(0, 10, .1), null);
  assert.equal(judgeRate(100, 1000, .1).tone, 'flat');
  assert.equal(judgeRate(70, 1000, .1).tone, 'watch');
  assert.equal(judgeRate(30, 1000, .1).tone, 'down');
  assert.equal(judgeRate(150, 1000, .1).tone, 'up');
  assert.equal(rateCell(0, 10, .1), '0%');
  assert.match(rateCell(30, 1000, .1).html, /signal-down[^]*3%[^]*平均の半分より低い/);
});

test('1回ごとの差が小さくても、4回続けて下がっていれば気づける', () => {
  const weeks = (...values) => values.flatMap(value => Array(7).fill(value));
  assert.deepEqual([trend(weeks(100, 95, 91, 87)).tone, trend(weeks(100, 95, 91, 87)).steady], ['watch', true]);
  assert.equal(trend(weeks(87, 100, 91, 90)).tone, 'flat');
  assert.equal(trend(weeks(100, 50)).tone, 'down');
  assert.equal(trend([...weeks(100), ...Array(5).fill(null), 1, 1]).tone, 'info', '欠測の多い週とは比べない');
  assert.equal(trend([null, null]).tone, 'info');
});

test('率は分母をそろえて比べ、表示が少ない日の率で増減が逆にならない', () => {
  const rates = [...Array(7).fill(.01), .9, ...Array(6).fill(0)];
  const views = [...Array(7).fill(100), 10, ...Array(6).fill(1000)];
  assert.ok(trend(rates, { kind: 'rate' }).share > 0, '分母なしの平均では増えて見える');
  const judged = trend(rates, { kind: 'rate', weights: views });
  assert.ok(Math.abs(judged.diff - (9 / 6010 - .01)) < 1e-9);
  assert.equal(judged.tone, 'down');
  assert.ok(Math.abs(average(rates, 7, views) - 9 / 6010) < 1e-9);
  const chart = lineChart({ title: 'クリック率', days: views.map((_, index) => `2026-12-${String(index + 1).padStart(2, '0')}`), values: rates, format: rate, weights: views });
  assert.match(chart, /signal-down[^]*直近7日 -0\.9pt[^]*直近7日平均 0\.1%/);
});

test('率も4回続けて下がれば気づけ、分母が少ないときは騒がない', () => {
  const weeks = (...values) => values.flatMap(value => Array(7).fill(value));
  const falling = weeks(.5, .48, .46, .44);
  assert.equal(trend(falling, { kind: 'rate' }).tone, 'watch');
  assert.equal(trend(falling, { kind: 'rate', weights: Array(28).fill(100) }).tone, 'watch');
  assert.equal(trend(falling, { kind: 'rate', weights: Array(28).fill(1) }).tone, 'flat');
});

test('末尾が未取得のグラフは「直近7日」と呼ばず、いつまでの7日かを示す', () => {
  const values = [...Array(7).fill(100), ...Array(7).fill(75), ...Array(7).fill(null)];
  const days = values.map((_, index) => `2026-12-${String(index + 1).padStart(2, '0')}`);
  const chart = lineChart({ title: '閲覧', days, values });
  assert.match(chart, /12\/14までの7日 -25%/);
  assert.doesNotMatch(chart, /直近7日/);
  assert.match(sparkline(values, '閲覧'), /取得済みの最後の7日は/);
  assert.match(lineChart({ title: '閲覧', days: days.slice(0, 14), values: values.slice(0, 14) }), /直近7日 -25%/);
});

test('取得したデータにHTMLの形をした値が混ざっても、文字として表示する', () => {
  const table = dataTable(['項目', '値'], [['a', { html: '<b>偽の表示</b>', sort: 1 }], [{ html: '<i>x</i>' }, '<u>y</u>']]);
  assert.doesNotMatch(table, /<[biu]>/);
});

test('色の札は記号と言葉を必ず伴い、表では元の数字で並べ替えられる', () => {
  for (const tone of Object.keys(signals)) {
    const html = signal(tone, '<5>');
    assert.match(html, new RegExp(`signal-${tone}"><span class="signal-icon" aria-hidden="true">${signals[tone].icon}</span>&lt;5&gt;`));
    assert.ok(html.includes(signals[tone].word));
  }
  const table = dataTable(['ページ', '増減'], [['/a/', changeCell(300, -200)], ['/b/', changeCell(null, null)]]);
  assert.match(table, /data-sort-value="-200"[^>]*><span class="signal signal-down">/);
  assert.equal(table.match(/class="signal /g).length, 1, '比べられない行には色を付けない');
  const guide = signalGuide();
  assert.doesNotMatch(guide, /visually-hidden/, '凡例は見えている説明をそのまま読む');
  assert.equal(signal('up', '+3').split(signals.up.word).length - 1, 1, '数字に増減の説明を1つだけ添える');
  assert.equal((signal('down', '-5', { word: '比較対象より下', visible: true }).match(/比較対象より下/g) ?? []).length, 1);
  for (const tone of Object.keys(signals)) assert.ok(guide.includes(`signal-${tone}`));
  assert.match(guide, /<details><summary>色を付ける目安/);
});
