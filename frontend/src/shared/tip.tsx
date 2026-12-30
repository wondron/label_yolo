import { useCallback, useId, useRef, type ComponentProps, type PointerEvent, type ReactNode } from 'react'

// React 的类型里还没有这个新属性
declare module 'react' {
  interface ButtonHTMLAttributes<T> { interestfor?: string }
  interface AnchorHTMLAttributes<T> { interestfor?: string }
}

/** 不认识 interestfor 的浏览器，退回系统自带的 title。 */
const CAN_HINT = 'interestForElement' in HTMLButtonElement.prototype

/** 浏览器要弹说明了，发在气泡上。source 是哪个按钮的。 */
interface InterestEvent extends Event { readonly source: Element | null }

/** 鼠标最后一次移动到了哪儿。 */
let mouse = { x: NaN, y: NaN }
if (CAN_HINT) document.addEventListener('pointermove', event => { if (event.pointerType === 'mouse') mouse = { x: event.clientX, y: event.clientY } }, true)

/** 焦点刚自动还到它上面的按钮。visited：后来人把鼠标移上来了，现在还在上面。 */
interface Hushed { readonly button: Element; visited: boolean }
let hushed: Hushed | null = null

/**
 * 弹窗关掉，焦点自动还给了打开它的按钮。在浏览器看来和人走过去的一样，过半秒就弹它的说明，所以先拦着，
 * 等人真的来看：鼠标移上来停住，或者焦点走开以后再走回来。
 */
export function hushTip(button: Element | null) {
  if (!(button instanceof HTMLElement && 'interestForElement' in button)) return // 焦点在别的上面，比如那个按钮也没了
  const state: Hushed = hushed = { button, visited: false }
  const listening = new AbortController()
  const { signal } = listening
  // 鼠标没动、只是盖在上面的弹窗没了，也会发 pointerenter，坐标和最后一次移动时一样：不算人移上来的
  button.addEventListener('pointerenter', event => { state.visited = event.clientX !== mouse.x || event.clientY !== mouse.y }, { signal })
  button.addEventListener('pointerleave', () => { state.visited = false }, { signal })
  button.addEventListener('blur', () => {
    if (hushed === state) hushed = null
    listening.abort()
  }, { signal })
}

interface Tip {
  text: string
  /** 快捷键，写法和 aria-keyshortcuts 一样：Control+Z。 */
  keys?: string
  /** 说的不是名字，是名字以外的事：读屏软件也要念。和名字一样的念了就重复了。 */
  extra?: boolean
  /** 出现在旁边，不是下面。 */
  beside?: boolean
}

/** 鼠标停上去、键盘走到、手指长按时弹出来的一句说明。attrs 放在按钮或链接上，tip 放在它后面。 */
export function useTip(content: Tip | null): { attrs: ComponentProps<'button'> & ComponentProps<'a'>; tip: ReactNode } {
  const id = useId()
  const bubble = useRef<HTMLSpanElement>(null)
  /** 鼠标点过了，还没走开：不用再说它是做什么的，气泡会盖住刚点开的东西。 */
  const clicked = useRef(false)
  const setBubble = useCallback((element: HTMLSpanElement | null) => {
    bubble.current = element
    element?.addEventListener('interest', event => {
      const returned = hushed !== null && hushed.button === (event as InterestEvent).source && !hushed.visited
      if (clicked.current || returned) event.preventDefault()
    })
  }, [])
  if (!content) return { attrs: {}, tip: null }
  const { text, keys, extra = false, beside = false } = content
  const shortcut = keys?.replace('Control', 'Ctrl')
  if (!CAN_HINT) return { attrs: { title: shortcut ? `${text}（${shortcut}）` : text }, tip: null }
  return {
    attrs: {
      interestfor: id, 'aria-describedby': extra ? id : undefined,
      onPointerDown: ({ pointerType }: PointerEvent) => {
        if (pointerType !== 'mouse') return // 手指长按就是要看说明
        clicked.current = true
        bubble.current?.hidePopover()
      },
      onPointerLeave: () => { clicked.current = false },
    },
    tip: <span ref={setBubble} id={id} popover="hint" className={`tip ${beside ? 'tip-beside' : ''}`} {...(extra ? { role: 'tooltip' } : { 'aria-hidden': true })}>
      {text}{shortcut && <kbd aria-hidden="true">{shortcut}</kbd>}
    </span>,
  }
}

/**
 * 带说明的按钮。不能用的时候焦点照样走得到，看得见为什么；正用着它突然不能用了，焦点也不会丢。
 *
 * label：读屏软件念的名字，只有图标时一定要有。tip：名字写得长（「删除「照片」」）时，气泡里写的短的。
 * hint：名字以外还要说的。why：现在为什么不能用。
 */
export function TipButton({ label, tip: short, hint, keys, why, disabled, onClick, children, ...rest }: Omit<ComponentProps<'button'>, 'title'> & {
  label?: string
  tip?: string
  hint?: string
  keys?: string
  why?: string | null
}) {
  const text = why || hint || short || label
  const off = Boolean(disabled || why)
  const { attrs, tip } = useTip(text ? { text, keys: why ? undefined : keys, extra: Boolean(why || hint) } : null)
  return <>
    <button type="button" {...rest} {...attrs} aria-label={label} aria-keyshortcuts={keys} aria-disabled={off || undefined}
      onClick={event => { if (off) event.preventDefault(); else onClick?.(event) }}>{children}</button>
    {tip}
  </>
}
