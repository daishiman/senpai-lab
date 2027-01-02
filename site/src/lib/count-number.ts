// 数字を動かす共通の処理。正しい値は[data-count-value]に残し、途中の値は読み上げない欄の属性にだけ入れる。
const numberFormat = new Intl.NumberFormat('ja-JP')
// 下げるときは、開始の額が目に入る間だけ止めてから素早く下げる。
const timing = {
  down: { hold: 170, duration: 800 },
  up: { hold: 0, duration: 700 },
}

interface CountOptions {
  to: number
  from: number
  step: number
  format: (value: number) => string
}

/** HTMLに書いた開始値・刻み・単位から、数え方を読み取る。 */
function readOptions(number: HTMLElement): CountOptions {
  const { countTo, countFrom, countStep, countUnit = '' } = number.dataset
  return { to: Number(countTo), from: Number(countFrom), step: Number(countStep), format: value => numberFormat.format(value) + countUnit }
}

const timingFor = ({ from, to }: CountOptions) => from > to ? timing.down : timing.up

function show(number: HTMLElement, text: string) {
  const display = number.querySelector<HTMLElement>('[data-count-display]')!
  if (display.dataset.shown === text) return
  display.dataset.shown = text
  // 下げ始めの額は桁が1つ多い。隣の単位に重ならないよう、正しい額の幅に収める。
  const long = number.hasAttribute('data-count-from') && text.length > number.querySelector('[data-count-value]')!.textContent!.length
  display.style.scale = ''
  if (long) display.style.scale = String(Math.min(1, number.offsetWidth / display.offsetWidth))
}

/** 画面の外にあるうちに開始の値へ替えておく。見えてから値が跳ね上がるのを防ぐ。 */
export function armCount(number: HTMLElement) {
  const { from, format } = readOptions(number)
  number.setAttribute('data-counting', '')
  show(number, format(from))
}

export function settleCount(number: HTMLElement) {
  number.removeAttribute('data-counting')
  number.querySelector('[data-count-display]')?.removeAttribute('data-shown')
}

export function countTime(number: HTMLElement) {
  const { hold, duration } = timingFor(readOptions(number))
  return hold + duration
}

/** 途中で見せる値。刻みに丸めても、正しい値を通り過ぎて戻ることはない。 */
export function countAt({ from, to, step }: Omit<CountOptions, 'format'>, progress: number) {
  const value = from + Math.round((to - from) * (1 - (1 - progress) ** 2) / step) * step
  return from > to ? Math.max(to, value) : Math.min(to, value)
}

export function playCount(number: HTMLElement, options = readOptions(number)) {
  const { from, format } = options
  const { hold, duration } = timingFor(options)
  const start = performance.now() + hold
  number.setAttribute('data-counting', '')
  show(number, format(from))
  const tick = (now: number) => {
    if (!number.isConnected || !number.hasAttribute('data-counting')) return
    const progress = Math.min(1, Math.max(0, now - start) / duration)
    if (progress === 1) {
      settleCount(number)
      number.setAttribute('data-landed', '')
      return
    }
    show(number, format(countAt(options, progress)))
    requestAnimationFrame(tick)
  }
  requestAnimationFrame(tick)
}
