import { useMemo, useRef, useState, type FormEvent, type Ref } from 'react'
import { Plus, X } from 'lucide-react'
import { addClasses } from '../../entities/api'
import { classColor, className } from '../../entities/classes'
import { errorMessage } from '../../shared/api'
import { useToast } from '../../shared/ui'
import type { EditorBox } from './editor'

/** 类别多到数字键不够用时，才显示查找的框。 */
const MANY = 9

export function ClassPanel({
  projectId, classes, boxes, suggested, activeClassId, selectedId, searchRef, onPick, onAdded, onSelect, onRemove,
}: {
  projectId: string
  classes: readonly string[]
  boxes: readonly EditorBox[]
  suggested: boolean
  activeClassId: number | null
  selectedId: string | null
  searchRef: Ref<HTMLInputElement>
  onPick: (id: number) => void
  onAdded: (names: string[]) => void
  onSelect: (id: string) => void
  onRemove: (id: string) => void
}) {
  const toast = useToast()
  const [query, setQuery] = useState('')
  const [adding, setAdding] = useState('')
  const [busy, setBusy] = useState(false)
  const addInput = useRef<HTMLInputElement>(null)
  const shown = useMemo(() => classes.map((name, id) => ({ name, id }))
    .filter(({ name }) => name.toLowerCase().includes(query.trim().toLowerCase())), [classes, query])
  const countOf = (id: number) => boxes.filter(box => box.class_id === id).length

  async function add(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    try {
      onAdded(await addClasses(projectId, [adding]))
      setAdding('')
    } catch (error) {
      toast(errorMessage(error), 'error')
    }
    setBusy(false)
    addInput.current?.blur()
  }

  return <aside className="side" aria-label="类别和框">
    <section className="classes-section">
      <h2>类别</h2>
      {classes.length > MANY && <input ref={searchRef} className="class-search" value={query} placeholder="找类别（E），回车选中" aria-label="找类别"
        spellCheck={false} onChange={event => setQuery(event.target.value)}
        onKeyDown={event => {
          if (event.key === 'Enter' && shown[0]) { onPick(shown[0].id); setQuery(''); event.currentTarget.blur() }
          if (event.key === 'Escape') { event.stopPropagation(); setQuery(''); event.currentTarget.blur() }
        }} />}
      <ul className="classes">
        {shown.map(({ name, id }) => <li key={id}><button type="button" aria-pressed={id === activeClassId} onClick={() => onPick(id)}>
          <i style={{ background: classColor(id) }} /><span>{name}</span>
          {countOf(id) > 0 && <small>{countOf(id)}</small>}{id < MANY && <kbd>{id + 1}</kbd>}
        </button></li>)}
      </ul>
      {classes.length === 0 && <p className="muted">还没有类别，先加一个才能画框。</p>}
      <form className="add-class" onSubmit={add}>
        <input ref={addInput} value={adding} maxLength={64} placeholder="加一个类别" aria-label="新类别的名字" disabled={busy} onChange={event => setAdding(event.target.value)} />
        <button type="submit" className="icon-button" aria-label="加类别" disabled={busy || !adding.trim()}><Plus size={16} /></button>
      </form>
    </section>
    <section className="boxes-section">
      <h2>这张图的框{boxes.length > 0 && <small>{boxes.length}</small>}</h2>
      <ul className="boxes">
        {boxes.map(box => <li key={box.id} className={box.id === selectedId ? 'is-selected' : ''}>
          <button type="button" onClick={() => onSelect(box.id)}>
            <i style={{ background: classColor(box.class_id) }} /><span>{className(classes, box.class_id)}</span>
            {suggested && typeof box.confidence === 'number' && <small>{Math.round(box.confidence * 100)}%</small>}
          </button>
          <button type="button" className="icon-button" aria-label={`删除这个「${className(classes, box.class_id)}」框`} onClick={() => onRemove(box.id)}><X size={14} /></button>
        </li>)}
      </ul>
      {boxes.length === 0 && <p className="muted">在图上按住拖动就能画框。</p>}
    </section>
  </aside>
}
