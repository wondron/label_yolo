import { useMemo, useRef, useState, type FormEvent, type Ref } from 'react'
import { addClasses } from '../../entities/api'
import { classColor, className } from '../../entities/classes'
import { errorMessage } from '../../shared/api'
import { Plus, Search, Trash2 } from '../../shared/icons'
import { isChoosingWord } from '../../shared/keyboard'
import { TipButton } from '../../shared/tip'
import { useToast } from '../../shared/toast'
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
  const boxList = useRef<HTMLUListElement>(null)
  const shown = useMemo(() => classes.map((name, id) => ({ name, id }))
    .filter(({ name }) => name.toLowerCase().includes(query.trim().toLowerCase())), [classes, query])
  const countOf = (id: number) => boxes.filter(box => box.class_id === id).length

  async function add(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    try {
      onAdded(await addClasses(projectId, [adding]))
      setAdding('')
      addInput.current?.blur() // 从输入框里出来，快捷键才管用
    } catch (error) {
      toast(errorMessage(error), 'error')
    }
    setBusy(false)
  }

  /** 删掉的那一行没了，焦点挪到顶上来的那一行：键盘能接着删。 */
  function remove(id: string, index: number) {
    onRemove(id)
    requestAnimationFrame(() => {
      const rest = boxList.current?.querySelectorAll<HTMLElement>('.icon-button') ?? []
      rest[Math.min(index, rest.length - 1)]?.focus()
    })
  }

  return <aside className="side" aria-label="类别和框">
    <section className="classes-section">
      <h2>类别</h2>
      {classes.length > MANY && <div className="search">
        <Search />
        <input ref={searchRef} type="search" value={query} placeholder="找类别，回车选中" aria-label="找类别" aria-keyshortcuts="E" autoComplete="off" spellCheck={false}
          onChange={event => setQuery(event.target.value)}
          onKeyDown={event => {
            if (isChoosingWord(event)) return
            if (event.key === 'Enter' && shown[0]) { onPick(shown[0].id); setQuery(''); event.currentTarget.blur() }
            if (event.key === 'Escape') { event.stopPropagation(); setQuery(''); event.currentTarget.blur() }
          }} />
        <kbd aria-hidden="true">E</kbd>
      </div>}
      <ul className="classes">
        {shown.map(({ name, id }) => <li key={id}><button type="button" aria-pressed={id === activeClassId} aria-keyshortcuts={id < MANY ? `${id + 1}` : undefined} title={name} onClick={() => onPick(id)}>
          <i className="swatch" style={{ background: classColor(id) }} /><span>{name}</span>
          {countOf(id) > 0 && <small>{countOf(id)}</small>}{id < MANY && <kbd aria-hidden="true">{id + 1}</kbd>}
        </button></li>)}
      </ul>
      {classes.length === 0 && <p className="muted">还没有类别，先加一个才能画框。</p>}
      {shown.length === 0 && classes.length > 0 && <p className="muted">没有找到</p>}
      <form className="add-class" onSubmit={add}>
        <input ref={addInput} value={adding} maxLength={64} placeholder="新类别的名字" aria-label="新类别的名字" autoComplete="off" readOnly={busy} onChange={event => setAdding(event.target.value)} />
        <button type="submit" className="button button-small" disabled={!adding.trim()}><Plus />添加</button>
      </form>
    </section>
    <section className="boxes-section">
      <h2>这张图的框{boxes.length > 0 && <span className="pill">{boxes.length}</span>}</h2>
      <ul className="boxes" ref={boxList}>
        {boxes.map((box, index) => <li key={box.id} className={box.id === selectedId ? 'is-selected' : ''}>
          <button type="button" aria-pressed={box.id === selectedId} onClick={() => onSelect(box.id)}>
            <i className="swatch" style={{ background: classColor(box.class_id) }} /><span>{className(classes, box.class_id)}</span>
            {suggested && typeof box.confidence === 'number' && <small>{Math.round(box.confidence * 100)}%</small>}
          </button>
          <TipButton className="icon-button is-danger" label={`删除第 ${index + 1} 个框（${className(classes, box.class_id)}）`} tip="删除" onClick={() => remove(box.id, index)}><Trash2 /></TipButton>
        </li>)}
      </ul>
      {boxes.length === 0 && <p className="muted">在图上按住拖动就能画框。</p>}
    </section>
  </aside>
}
