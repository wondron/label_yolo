import { useId, useLayoutEffect, useRef, useState, type ComponentProps, type FormEvent, type PointerEvent, type ReactNode } from 'react'
import { LoaderCircle, X } from './icons'
import { focusMain } from './page'
import { TipButton, hushTip } from './tip'
import { Banner } from './ui'

/** 不认识 closedby 的浏览器，点外面关掉要自己来。 */
const CAN_CLOSEDBY = 'closedBy' in HTMLDialogElement.prototype

function isOutside({ target, currentTarget, clientX, clientY }: PointerEvent<HTMLDialogElement>): boolean {
  const { left, right, top, bottom } = currentTarget.getBoundingClientRect()
  return target === currentTarget && (clientX < left || clientX > right || clientY < top || clientY > bottom)
}

/** 盖在页面上的一层，挡住后面的。圈住焦点、Esc、关掉以后把焦点还回去，都是浏览器在做，这里只管让页面跟着它变。 */
export function Modal({ closedby, onClose, children, ...rest }: Omit<ComponentProps<'dialog'>, 'open' | 'onClose' | 'onCancel'> & {
  /** any：点外面、按 Esc 都关；closerequest：只认 Esc；none：都不行。 */
  closedby: 'any' | 'closerequest' | 'none'
  onClose: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  /** 在外面按下的，松手也在外面才算点外面：在里面选字、拖到外面才松手的不算。 */
  const pressedOutside = useRef(false)

  // 用 layout effect：从页面上摘掉之前先关上，焦点才还得回打开它的那个按钮
  useLayoutEffect(() => {
    const element = ref.current!
    element.showModal()
    element.querySelector<HTMLElement>('[data-autofocus]')?.focus({ preventScroll: true }) // 内容比窗口长时，还是从开头看起
    return () => {
      element.close()
      hushTip(document.activeElement)
      // 那个按钮也一起没了的时候（删掉的就是那一行），焦点放到内容区
      requestAnimationFrame(() => { if (!document.activeElement || document.activeElement === document.body) focusMain() })
    }
  }, [])

  return <dialog {...rest} ref={ref} closedby={closedby}
    // React 里这两个事件会往外冒：里面又开的那一层关了，不等于这一层也要关
    onCancel={event => {
      if (event.target !== event.currentTarget) return
      event.preventDefault()
      if (closedby !== 'none') onClose()
    }}
    onClose={event => {
      if (event.target !== event.currentTarget || event.currentTarget.open) return
      // 走到这里是浏览器自己关的：连按两次 Esc，第二次拦不住
      if (closedby === 'none') event.currentTarget.showModal()
      else onClose()
    }}
    onPointerDown={event => { pressedOutside.current = !CAN_CLOSEDBY && isOutside(event) }}
    onPointerUp={event => {
      if (pressedOutside.current && closedby === 'any' && isOutside(event)) onClose()
      pressedOutside.current = false
    }}>{children}</dialog>
}

export function Dialog({ title, children, onClose, busy = false, dirty = false, wide = false, describedBy }: {
  title: string
  children: ReactNode
  onClose: () => void
  /** 正在提交：先别让关。 */
  busy?: boolean
  /** 有不是打字填进来的内容，关掉会丢。打字、勾选的这里自己看得到。 */
  dirty?: boolean
  wide?: boolean
  describedBy?: string
}) {
  const titleId = useId()
  /** 填过东西了：点歪在外面不能把它关掉，Esc 和叉还可以。 */
  const [touched, setTouched] = useState(false)
  return <Modal className={`dialog ${wide ? 'dialog-wide' : ''}`} aria-labelledby={titleId} aria-describedby={describedBy}
    closedby={busy ? 'none' : touched || dirty ? 'closerequest' : 'any'} onClose={onClose} onInput={() => setTouched(true)}>
    <header className="dialog-head"><h1 id={titleId}>{title}</h1>
      <TipButton className="icon-button" label="关闭" disabled={busy} onClick={onClose}><X /></TipButton>
    </header>
    <div className="dialog-body">{children}</div>
  </Modal>
}

/** 表单的提交按钮。正在提交时焦点还在它上面，再按也不会交第二遍。 */
export function SubmitButton({ busy, disabled = false, danger = false, children }: {
  busy: boolean
  disabled?: boolean
  danger?: boolean
  children: ReactNode
}) {
  return <button type="submit" className={`button ${danger ? 'button-danger' : 'button-primary'}`} disabled={disabled} aria-disabled={busy || undefined}
    onClick={event => { if (busy) event.preventDefault() }}>{busy && <LoaderCircle className="spin" />}{children}</button>
}

/** 做了就回不来的事，先问一句。 */
export function ConfirmDialog({ title, children, action, onConfirm, onClose }: {
  title: string
  children: ReactNode
  action: string
  onConfirm: () => Promise<void>
  onClose: () => void
}) {
  const textId = useId()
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
  return <Dialog title={title} onClose={onClose} busy={busy} describedBy={textId}>
    <form onSubmit={submit}>
      <div id={textId}>{children}</div>
      {error && <Banner kind="error">{error}</Banner>}
      <footer>
        {/* 焦点先放在不会出事的这个上：顺手一个回车不能把东西删了 */}
        <button type="button" className="button" disabled={busy} onClick={onClose} data-autofocus>取消</button>
        <SubmitButton busy={busy} danger>{action}</SubmitButton>
      </footer>
    </form>
  </Dialog>
}
