import { useEffect, useRef, type ReactNode } from 'react'
import type { Batch } from '../../entities/types'
import { Panel } from '../../shared/ui'

/** 勾选要哪几批。记的是不要的：后来导入的批次，默认就在里面。 */
export function BatchPicker({ title, batches, skipped, onChange, detail, actions, children }: {
  title: string
  batches: readonly Batch[]
  skipped: ReadonlySet<string>
  onChange: (skipped: ReadonlySet<string>) => void
  /** 每一批右边写什么。 */
  detail: (batch: Batch) => ReactNode
  actions?: (batch: Batch) => ReactNode
  /** 一批也没有时说什么。 */
  children: ReactNode
}) {
  const all = useRef<HTMLInputElement>(null)
  const left = batches.filter(batch => skipped.has(batch.key)).length
  useEffect(() => { if (all.current) all.current.indeterminate = left > 0 && left < batches.length })

  function toggle(key: string, wanted: boolean) {
    const next = new Set(skipped)
    if (wanted) next.delete(key)
    else next.add(key)
    onChange(next)
  }

  return <Panel title={title} side={batches.length > 1 && <label className="check">
    <input ref={all} type="checkbox" checked={left === 0} onChange={event => onChange(new Set(event.target.checked ? [] : batches.map(batch => batch.key)))} />全选</label>}>
    {batches.length === 0 ? children : <ul className="checklist">{batches.map(batch => <li key={batch.key}>
      <label className="check"><input type="checkbox" checked={!skipped.has(batch.key)} onChange={event => toggle(batch.key, event.target.checked)} /><span>{batch.name}</span></label>
      <span className="checklist-detail">{detail(batch)}</span>
      {actions?.(batch)}
    </li>)}</ul>}
  </Panel>
}
