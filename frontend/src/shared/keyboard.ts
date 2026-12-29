import type { KeyboardEvent, MouseEvent } from 'react'

/** 输入法正在选字：这时的回车是选字，Esc 是不要这个字，都不是按给页面的。 */
export function isChoosingWord({ nativeEvent, keyCode }: KeyboardEvent): boolean {
  return nativeEvent.isComposing || keyCode === 229 // Safari 里选字的那一下回车，isComposing 已经是 false 了
}

/** 普通的一下点击：带着 Ctrl、Shift 的是要开新标签页、新窗口，留给浏览器。 */
export function isPlainClick(event: MouseEvent): boolean {
  return event.button === 0 && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey
}
