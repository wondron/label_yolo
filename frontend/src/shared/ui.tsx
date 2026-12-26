import {
  createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type FormEvent, type ReactNode,
} from 'react'
import { CircleAlert, CircleCheck, X } from 'lucide-react'
import type { Counts } from '../entities/types'
import { formatCount, percent } from './format'

// -- 对话框 ------------------------------------------------------------------------------------

export function Dialog({ title, children, onClose, busy = false, wide = false }: {
  title: string
  children: ReactNode
  onClose: () => void
  /** 正在提交：先别让关。 */
  busy?: boolean
  wide?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  useEffect(() => {
    const element = ref.current!
    element.showModal()
    element.querySelector<HTMLElement>('[data-autofocus]')?.focus()
    return () => { if (element.open) element.close() }
  }, [])
  return <dialog ref={ref} className={`dialog ${wide ? 'dialog-wide' : ''}`} aria-labelledby={titleId}
    onCancel={event => { event.preventDefault(); if (!busy) onClose() }}
    onPointerDown={event => { if (event.target === event.currentTarget && !busy) onClose() }}>
    <div className="dialog-inner">
      <header><h2 id={titleId}>{title}</h2>
        <button type="button" className="icon-button" aria-label="关闭" disabled={busy} onClick={onClose}><X size={18} /></button>
      </header>
      {children}
    </div>
  </dialog>
}

/** 做了就回不来的事，先问一句。 */
export function ConfirmDialog({ title, children, action, onConfirm, onClose }: {
  title: string
  children: ReactNode
  action: string
  onConfirm: () => Promise<void>
  onClose: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      await onConfirm()
      onClose()
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '操作没成功，请重试')
      setBusy(false)
    }
  }
  return <Dialog title={title} onClose={onClose} busy={busy}>
    <form onSubmit={submit}>
      <div className="dialog-text">{children}</div>
      {error && <Banner kind="error">{error}</Banner>}
      <footer>
        <button type="button" className="button" disabled={busy} onClick={onClose}>取消</button>
        <button type="submit" className="button button-danger" disabled={busy} data-autofocus>{action}</button>
      </footer>
    </form>
  </Dialog>
}

// -- 小零件 ------------------------------------------------------------------------------------

export function Banner({ kind, children }: { kind: 'error' | 'info'; children: ReactNode }) {
  return <div className={`banner banner-${kind}`} role={kind === 'error' ? 'alert' : 'status'}>
    <CircleAlert size={16} /><div>{children}</div>
  </div>
}

export function Empty({ title, children }: { title: string; children: ReactNode }) {
  return <div className="empty"><h2>{title}</h2>{children}</div>
}

/** 标到哪儿了：黑的是标好的，琥珀色的等人确认，浅灰的还没标。 */
export function CountsBar({ counts }: { counts: Counts }) {
  const parts = [['done', counts.done], ['skipped', counts.skipped], ['suggested', counts.suggested]] as const
  return <div className="counts-bar" role="img"
    aria-label={`共 ${counts.total} 张，已标 ${counts.done}，跳过 ${counts.skipped}，待确认 ${counts.suggested}`}>
    {parts.map(([name, count]) => count > 0 && <span key={name} className={`is-${name}`} style={{ flexGrow: count }} />)}
    {counts.pending > 0 && <span style={{ flexGrow: counts.pending }} />}
  </div>
}

export function CountsText({ counts }: { counts: Counts }) {
  if (counts.total === 0) return <span className="muted">还没有图片</span>
  const settled = counts.done + counts.skipped
  return <span className="counts-text">
    <b>{percent(settled, counts.total)}%</b>
    <span>{formatCount(counts.done)} / {formatCount(counts.total)} 张已标</span>
    {counts.suggested > 0 && <span className="is-waiting">{formatCount(counts.suggested)} 张等你确认</span>}
  </span>
}

export function Progress({ value, label }: { /** 0 到 1；null 是还不知道。 */ value: number | null; label: string }) {
  return <progress className="progress" aria-label={label} {...(value === null ? {} : { value, max: 1 })} />
}

// -- 一闪而过的提示 ----------------------------------------------------------------------------

type Toast = { id: number; kind: 'done' | 'error'; text: string }
const ToastContext = createContext<(text: string, kind?: Toast['kind']) => void>(() => {})
export const useToast = () => useContext(ToastContext)

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([])
  const last = useRef(0)
  const dismiss = useCallback((id: number) => setToasts(current => current.filter(toast => toast.id !== id)), [])
  const show = useCallback((text: string, kind: Toast['kind'] = 'done') => {
    const id = ++last.current
    setToasts(current => [...current.slice(-3), { id, kind, text }])
    window.setTimeout(() => dismiss(id), kind === 'error' ? 12_000 : 5_000)
  }, [dismiss])
  return <ToastContext.Provider value={useMemo(() => show, [show])}>
    {children}
    <div className="toasts" role="status" aria-live="polite">
      {toasts.map(({ id, kind, text }) => <div key={id} className={`toast is-${kind}`}>
        {kind === 'error' ? <CircleAlert size={16} /> : <CircleCheck size={16} />}<span>{text}</span>
        <button type="button" className="icon-button" aria-label="知道了" onClick={() => dismiss(id)}><X size={15} /></button>
      </div>)}
    </div>
  </ToastContext.Provider>
}
