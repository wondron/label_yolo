import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import type { Counts } from '../entities/types'
import { formatCount, percent } from './format'
import { CircleAlert, Info, X, type Icon } from './icons'

/** 一块白色的面板：上面一条标题，右边能放按钮或数字。 */
export function Panel({ title, side, className = '', children }: {
  title: ReactNode
  side?: ReactNode
  className?: string
  children: ReactNode
}) {
  const id = useId()
  return <section className={`panel ${className}`} aria-labelledby={id}>
    <header className="panel-head"><h2 id={id}>{title}</h2>{side}</header>
    {children}
  </section>
}

export function Banner({ kind, children, reveal = false, onDismiss }: {
  kind: 'error' | 'info'
  children: ReactNode
  /** 出现时滚到看得见的地方。放在页面最上面的要：手机上按钮在最底下，不然只看到按下去没反应。 */
  reveal?: boolean
  onDismiss?: () => void
}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => { if (reveal) ref.current?.scrollIntoView({ block: 'nearest' }) }, [reveal, children])
  return <div ref={ref} className={`banner banner-${kind}`} role={kind === 'error' ? 'alert' : 'status'}>
    <CircleAlert /><div>{children}</div>
    {onDismiss && <button type="button" className="icon-button" aria-label="知道了" onClick={onDismiss}><X /></button>}
  </div>
}

/** 面板下面的一段说明。 */
export function Note({ children }: { children: ReactNode }) {
  return <p className="note"><Info /><span>{children}</span></p>
}

/** 什么都还没有：说清楚这里会有什么、下一步做什么。 */
export function Empty({ icon: Icon, title, children }: { icon: Icon; title: string; children: ReactNode }) {
  return <div className="empty"><Icon /><h2>{title}</h2>{children}</div>
}

export interface Metric { name: string; value: number; note: string; icon: Icon; waiting?: boolean }

export function Metrics({ items }: { items: readonly Metric[] }) {
  return <dl className="metrics">{items.map(({ name, value, note, icon: Icon, waiting }) => <div key={name} className="metric">
    <dt>{name}</dt><dd className={waiting ? 'is-waiting' : ''}>{formatCount(value)}</dd><dd className="metric-note">{note}</dd><Icon />
  </div>)}</dl>
}

/** 标到哪儿了：蓝的是标好的，琥珀色的等人确认，灰的跳过了，剩下的还没标。 */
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
  return <span className="counts-text">
    <span>已标 <b>{formatCount(counts.done)}</b> / {formatCount(counts.total)}</span>
    <span>{percent(counts.done + counts.skipped, counts.total)}%</span>
  </span>
}

export function Progress({ value, label }: { /** 0 到 1；null 是还不知道。 */ value: number | null; label: string }) {
  return <progress className="progress" aria-label={label} {...(value === null ? {} : { value, max: 1 })} />
}

/** 能拖也能直接填的数字。正在填的时候不说错，填完离开了还不对才说。 */
export function NumberField({ label, unit, text, min, max, step, integer = false, note, onChange }: {
  label: string
  unit?: string
  /** 输入框里现在的字，可能还没填完。 */
  text: string
  min: number
  max: number
  /** 拖一格是多少。范围太大、拖不准的不写，就只能填。 */
  step?: number
  /** 只能是整数。 */
  integer?: boolean
  note: string
  onChange: (text: string) => void
}) {
  const id = useId()
  const [editing, setEditing] = useState(false)
  const valid = text.trim() !== '' && Number(text) >= min && Number(text) <= max && (!integer || Number.isInteger(Number(text)))
  const wrong = !valid && !editing
  return <div className="number-field">
    <div className="number-head">
      <label htmlFor={id}>{label}</label>
      <input id={id} type="text" inputMode={integer ? 'numeric' : 'decimal'} autoComplete="off" value={text} aria-invalid={wrong} aria-describedby={`${id}-note`}
        onFocus={() => setEditing(true)} onBlur={() => setEditing(false)} onChange={event => onChange(event.target.value)} />
      {unit && <span aria-hidden="true">{unit}</span>}
    </div>
    {step !== undefined && <input type="range" min={min} max={max} step={step} value={valid ? Number(text) : min} aria-label={`${label}（拖动）`} onChange={event => onChange(event.target.value)} />}
    <p id={`${id}-note`} className={wrong ? 'is-error' : 'muted'}>{wrong ? `要${integer ? '填' : '在'} ${min} 到 ${max} ${integer ? '的整数' : '之间'}` : note}</p>
  </div>
}
