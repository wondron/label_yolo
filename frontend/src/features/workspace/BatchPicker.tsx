import { useEffect, useRef, type ReactNode } from 'react'
import type { Batch } from '../../entities/types'
import { Panel } from '../../shared/ui'

interface Picking {
  batches: readonly Batch[]
  /** 记的是不要的：后来导入的批次，默认就在里面。 */
  skipped: ReadonlySet<string>
  onChange: (skipped: ReadonlySet<string>) => void
  disabled?: boolean
}

/** 一批的勾选框。 */
export function PickBatch({ batch: { key, name }, skipped, onChange, disabled }: Omit<Picking, 'batches'> & { batch: Batch }) {
  function toggle(wanted: boolean) {
    const next = new Set(skipped)
    if (wanted) next.delete(key)
    else next.add(key)
    onChange(next)
  }
  return <label className="check"><input type="checkbox" checked={!skipped.has(key)} disabled={disabled} onChange={event => toggle(event.target.checked)} /><span>{name}</span></label>
}

/** 只有一批时不用。 */
export function PickAll({ batches, skipped, onChange, disabled }: Picking) {
  const all = useRef<HTMLInputElement>(null)
  const left = batches.filter(batch => skipped.has(batch.key)).length
  useEffect(() => { if (all.current) all.current.indeterminate = left > 0 && left < batches.length })
  return batches.length > 1 && <label className="check">
    <input ref={all} type="checkbox" checked={left === 0} disabled={disabled} onChange={event => onChange(new Set(event.target.checked ? [] : batches.map(batch => batch.key)))} />全选</label>
}

/** 勾选要哪几批。 */
export function BatchPicker({ title, detail, actions, children, ...picking }: Picking & {
  title: string
  /** 每一批右边写什么。 */
  detail: (batch: Batch) => ReactNode
  actions?: (batch: Batch) => ReactNode
  /** 一批也没有时说什么。 */
  children: ReactNode
}) {
  return <Panel title={title} side={<PickAll {...picking} />}>
    {picking.batches.length === 0 ? children : <ul className="checklist">{picking.batches.map(batch => <li key={batch.key}>
      <PickBatch {...picking} batch={batch} />
      <span className="checklist-detail">{detail(batch)}</span>
      {actions?.(batch)}
    </li>)}</ul>}
  </Panel>
}
