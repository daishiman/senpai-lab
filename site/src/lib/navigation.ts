// 別タブ・別ウィンドウ・保存操作のとき、元の画面の開閉状態や絞り込みを変えない。
export function isPlainClick(event: MouseEvent) {
  return !event.defaultPrevented && event.button === 0 &&
    !event.metaKey && !event.ctrlKey && !event.altKey && !event.shiftKey
}
