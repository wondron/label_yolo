import { useCallback, useEffect, useSyncExternalStore } from 'react'

export const PRODUCT = 'YOLO 标注'

/** 浏览器标签上的标题。这一页独有的写在最前面：标签窄的时候只看得到开头。 */
export function useTitle(...parts: readonly string[]) {
  const title = [...parts.filter(Boolean), PRODUCT].join(' - ')
  useEffect(() => { document.title = title }, [title])
}

export function useMedia(query: string): boolean {
  const subscribe = useCallback((listener: () => void) => {
    const media = window.matchMedia(query)
    media.addEventListener('change', listener)
    return () => media.removeEventListener('change', listener)
  }, [query])
  return useSyncExternalStore(subscribe, () => window.matchMedia(query).matches)
}

/** 2024 年以前的浏览器可能没有 popover：提示条退成普通的一层，后台任务的面板自己记开没开。 */
export const CAN_POPOVER = 'popover' in HTMLElement.prototype

/** 每一页的内容都放在 <main id="main"> 里。 */
export const MAIN_ID = 'main'

/** 把焦点放到内容区，键盘和读屏软件从那里接着走。 */
export function focusMain() {
  document.getElementById(MAIN_ID)?.focus({ preventScroll: true })
}

/** 根元素上的字有多大，和平常的 16px 比。系统里把字调大了，用脚本算的尺寸也要跟着变。 */
export function textScale(): number {
  return Number.parseFloat(getComputedStyle(document.documentElement).fontSize) / 16 || 1
}
