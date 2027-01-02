// 数字の良し悪しを、管理画面のどこでも同じ色・記号・言葉で示すための決まり。
// 各画面は数字を渡すだけにして、色やしきい値を画面ごとに書かない。
//
// 色だけでは見分けにくい人がいるため、必ず記号と言葉を添える。
// mark は線・棒・印の色、text は淡い面の上でも読める文字の色。
export const signals = {
  up: { mark: '#12805a', text: '#0d6b4a', icon: '▲', word: '増えている' },
  flat: { mark: '#586a70', text: '#4b5b61', icon: '＝', word: 'ほぼ同じ' },
  watch: { mark: '#c77700', text: '#8a4e00', icon: '▼', word: '少し減っている' },
  down: { mark: '#c62f3b', text: '#b02532', icon: '▼', word: 'はっきり減っている' },
  info: { mark: '#2b68b8', text: '#235a9f', icon: '・', word: '比べる数字がない' },
};

// しきい値はここだけで変える。外部の基準ではなく、この画面で見落としと騒ぎすぎを減らすための目安。
export const limits = {
  same: 0.1, // 前の期間との差が1割未満なら「ほぼ同じ」。週ごとの小さな揺れに色を付けない。
  clear: 0.2, // 2割以上の低下で、偶然の揺れとも言いにくいときだけ赤にする。
  single: 1, // 1件だけの差には色を付けない。
  noise: 1.96, // 偶然でも起こる揺れの幅（およそ95%）。件数が少ないほど、割合の変化を大きく見せない。
  expected: 5, // 率は、平均どおりなら5件以上の反応が見込める量になってから高低を判断する。
};

export const finite = value => typeof value === 'number' && Number.isFinite(value);

/**
 * 前の期間と比べた良し悪し。返すのは signals の名前。
 * better: 'lower' は、失敗の件数や検索順位のように小さいほど良い数字。
 * trials: 率のときの分母 [今期, 前期]。ないと偶然かどうかを確かめられないので、赤にはしない。
 */
export function judge(current, previous, { kind = 'count', better = 'higher', trials = null } = {}) {
  if (!finite(current) || !finite(previous) || current < 0 || previous < 0) return 'info';
  const diff = current - previous;
  if (!diff || (kind === 'count' && Math.abs(diff) <= limits.single)) return 'flat';
  const share = previous > 0 ? Math.abs(diff) / previous : Infinity;
  if (share < limits.same) return 'flat';
  if ((diff > 0) === (better === 'higher')) return 'up';
  let noise = Infinity;
  if (kind === 'count') noise = limits.noise * Math.sqrt(current + previous);
  else if (kind === 'rate' && trials?.every(value => value > 0)) {
    const pooled = (current * trials[0] + previous * trials[1]) / (trials[0] + trials[1]);
    noise = limits.noise * Math.sqrt(pooled * (1 - pooled) * (1 / trials[0] + 1 / trials[1]));
  }
  return share >= limits.clear && Math.abs(diff) > noise ? 'down' : 'watch';
}

/** 小さいほど良い数字では、色の意味はそのままに、言葉と矢印だけ実際の向きへ合わせる。 */
export function describe(tone, diff, better = 'higher') {
  const { icon, word } = signals[tone];
  if (better !== 'lower' || !['up', 'watch', 'down'].includes(tone)) return { icon, word };
  return { icon: diff > 0 ? '▲' : '▼', word: { up: '良くなっている', watch: '少し悪くなっている', down: 'はっきり悪くなっている' }[tone] };
}

/**
 * 率の高低。よその基準ではなく、同じ表の平均と比べる。
 * 件数が少なく、偶然と区別できないものは null（色を付けない）。
 */
export function judgeRate(actions, views, average) {
  if (![actions, views, average].every(finite) || views <= 0 || average <= 0 || average >= 1) return null;
  if (views * average < limits.expected) return null;
  const rate = actions / views;
  if (Math.abs(rate - average) <= limits.noise * Math.sqrt(average * (1 - average) / views)) return { tone: 'flat', word: '平均なみ' };
  if (rate > average) return { tone: 'up', word: '平均より高い' };
  return rate < average / 2 ? { tone: 'down', word: '平均の半分より低い' } : { tone: 'watch', word: '平均より低い' };
}

const sum = values => values.reduce((total, value) => total + value, 0);

/**
 * まとまりの平均。率は weights（日ごとの分母）を渡し、「反応の合計 ÷ 分母の合計」と同じ値にする。
 * 日ごとの率をそのまま平均すると、表示が数回しかない日に引きずられて増減が逆に見えることがある。
 */
export function middle(values, weights = null) {
  const known = values.map((value, index) => [value, weights ? weights[index] : 1]).filter(([value, weight]) => finite(value) && finite(weight) && weight > 0);
  const total = sum(known.map(([, weight]) => weight));
  return { value: total ? sum(known.map(([value, weight]) => value * weight)) / total : null, count: known.length, total };
}

/**
 * 折れ線の傾向。最後に取得できた日から window 分と、その前の同じ長さを比べる。
 * 1回ごとの差は小さくても、4回続けて下がり続けていれば「だんだん減っている」として気づけるようにする。
 * 欠測が3割を超える区間は比べない。late は、末尾で値がまだない日数。表示では「直近」と呼ばない。
 */
export function trend(values, { window = 7, kind = 'count', better = 'higher', weights = null } = {}) {
  const end = values.findLastIndex(finite) + 1;
  const late = values.length - end;
  const parts = [];
  for (let stop = end; stop - window >= 0 && parts.length < 4; stop -= window) {
    const part = middle(values.slice(stop - window, stop), weights?.slice(stop - window, stop));
    if (part.count < window * 0.7) break;
    parts.unshift(part);
  }
  const start = Math.max(0, end - window);
  if (parts.length < 2) return { tone: 'info', start, end, late, share: null, steady: false };
  const [before, now] = parts.slice(-2).map(part => part.value);
  const first = parts[0].value;
  // 件数は合計で、率は平均のまま比べる。
  const scale = kind === 'count' ? window : 1;
  let tone = judge(now * scale, before * scale, { kind, better, trials: weights && parts.slice(-2).map(part => part.total).reverse() });
  const worse = (left, right) => better === 'lower' ? right > left : right < left;
  // 1件だけの差と、反応がほとんど見込めない少ない分母の率では、続けて下がっても騒がない。
  const enough = kind === 'count' ? Math.abs(now - first) * scale > limits.single : !weights || parts.at(-1).total * first >= limits.expected;
  const steady = parts.length === 4 && parts.every((part, index) => !index || worse(parts[index - 1].value, part.value))
    && enough && Math.abs(now - first) >= first * limits.same;
  if (steady && tone === 'flat') tone = 'watch';
  return { tone, start, end, late, share: before > 0 ? (now - before) / before : null, diff: now - before, steady };
}

export const signalStyles = `
.admin-shell{${Object.entries(signals).map(([name, tone]) => `--${name}-mark:${tone.mark};--${name}-text:${tone.text}`).join(';')}}
${Object.keys(signals).map(name => `.signal-${name}{--mark:var(--${name}-mark);--tone:var(--${name}-text)}`).join('')}
.signal{display:inline-flex;align-items:center;gap:4px;padding:1px 8px;border-radius:999px;background:color-mix(in srgb,var(--mark) 11%,var(--surface));color:var(--tone);font-weight:700;line-height:1.55;font-variant-numeric:tabular-nums lining-nums;white-space:nowrap}
.signal-icon{color:var(--mark);font-size:.8em}
.signal-flat,.signal-info{font-weight:600}
.signal-guide{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;margin:10px 0 0;font-size:.875rem}
.signal-guide>strong{margin-inline-end:2px}
.signal-guide details[open]{flex-basis:100%}.signal-guide summary{cursor:pointer;color:var(--accent);width:max-content;min-height:32px;display:flex;align-items:center}
.signal-guide ul{margin:0;padding-inline-start:1.2em;line-height:1.7}
@media print{.signal{border:1px solid var(--mark)}}
@media(forced-colors:active){.signal{border:1px solid CanvasText}}
`;
