import { createContext, useCallback, useContext, useEffect, useRef, useState, type FocusEvent, type ReactNode } from 'react'
import { CircleAlert, CircleCheck, X } from './icons'
import { CAN_POPOVER } from './page'

interface Toast {
  readonly id: number
  readonly kind: 'done' | 'error'
  readonly text: string
  /** 还要留多少毫秒。不画在页面上，倒数时直接改。 */
  left: number
}

declare global {
  interface Document { ariaNotify?: (text: string, options?: { priority?: 'normal' | 'high' }) => void }
}
const CAN_NOTIFY = 'ariaNotify' in Document.prototype
const TICK_MS = 250

const ToastContext = createContext<(text: string, kind?: Toast['kind']) => void>(() => {})
export const useToast = () => useContext(ToastContext)

/**
 * 一闪而过的提示。只说「做完了」「没成」这种，别处也看得到结果的事。
 *
 * 有弹窗时先压着：那时候人看不见也够不着，等弹窗关了再出来。鼠标停在上面、焦点在里面、窗口不在眼前，都不倒数。
 */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<readonly Toast[]>([])
  const [said, setSaid] = useState('')
  const region = useRef<HTMLDivElement>(null)
  const lastId = useRef(0)
  const lastSaid = useRef(0)
  /** 焦点进来之前在哪儿：关掉最后一条以后回到那里。 */
  const cameFrom = useRef<HTMLElement | null>(null)

  const show = useCallback((text: string, kind: Toast['kind'] = 'done') => {
    const toast = { id: ++lastId.current, kind, text, left: kind === 'error' ? 12_000 : 5_000 }
    setToasts(current => [...current.slice(-3), toast])
  }, [])

  useEffect(() => {
    const element = region.current!
    const look = (passed: number) => {
      const isOpen = () => CAN_POPOVER && element.matches(':popover-open')
      if (toasts.length === 0 || document.querySelector('dialog:modal')) {
        if (isOpen()) element.hidePopover()
        return
      }
      const fresh = toasts.filter(toast => toast.id > lastSaid.current)
      // 每来一条都重新弹一次：画布全屏、后来打开的面板都会把它盖住，重新弹的在最上面
      if (isOpen() && fresh.length > 0 && !element.contains(document.activeElement)) element.hidePopover()
      if (CAN_POPOVER && !isOpen()) element.showPopover()
      for (const { id, kind, text } of fresh) {
        lastSaid.current = id
        if (CAN_NOTIFY) document.ariaNotify?.(text, { priority: kind === 'error' ? 'high' : 'normal' })
        else setSaid(text)
      }
      if (document.hidden || element.matches(':hover, :focus-within')) return
      for (const toast of toasts) toast.left -= passed
      if (toasts.some(toast => toast.left <= 0)) setToasts(current => current.filter(toast => toast.left > 0))
    }
    look(0)
    if (toasts.length === 0) return
    const timer = window.setInterval(() => look(TICK_MS), TICK_MS)
    return () => window.clearInterval(timer)
  }, [toasts])

  function dismiss(id: number) {
    const at = toasts.findIndex(toast => toast.id === id)
    const next = toasts[at + 1] ?? toasts[at - 1]
    if (next) region.current?.querySelector<HTMLElement>(`[data-toast="${next.id}"] button`)?.focus()
    else cameFrom.current?.focus()
    setToasts(current => current.filter(toast => toast.id !== id))
  }

  return <ToastContext.Provider value={show}>
    {children}
    <div ref={region} popover={CAN_POPOVER ? 'manual' : undefined} className="toasts" role="region" aria-label="提示" onFocus={(event: FocusEvent) => {
      const from = event.relatedTarget
      if (from instanceof HTMLElement && !region.current?.contains(from)) cameFrom.current = from
    }}>
      {toasts.map(({ id, kind, text }) => <div key={id} data-toast={id} className={`toast is-${kind}`}>
        {kind === 'error' ? <CircleAlert /> : <CircleCheck />}<span>{text}</span>
        <button type="button" className="icon-button" aria-label="知道了" onClick={() => dismiss(id)}><X /></button>
      </div>)}
    </div>
    {!CAN_NOTIFY && <div className="visually-hidden" role="status">{said}</div>}
  </ToastContext.Provider>
}
