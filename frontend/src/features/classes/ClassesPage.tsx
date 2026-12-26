import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { FileText, Trash2 } from 'lucide-react'
import { addClasses, deleteClass, getClassUsage, renameClass } from '../../entities/api'
import { classColor, parseClassLines } from '../../entities/classes'
import type { ClassUsage } from '../../entities/types'
import { errorMessage, isAbort } from '../../shared/api'
import { formatCount } from '../../shared/format'
import { Banner, useToast } from '../../shared/ui'
import { useProject } from '../workspace/useProject'

export function ClassesPage() {
  const { project, classes, images, setClasses } = useProject()
  const toast = useToast()
  const [usage, setUsage] = useState<ClassUsage[] | null>(null)
  const [lines, setLines] = useState('')
  const [error, setError] = useState<string | null>(null)
  const file = useRef<HTMLInputElement>(null)
  const added = parseClassLines(lines)

  // 图片的状态变了，数字也要跟着变
  const settled = images.filter(image => image.status !== 'pending').length
  const count = useCallback((signal?: AbortSignal) => {
    getClassUsage(project.id, signal).then(({ classes: found }) => setUsage(found)).catch(failure => { if (!isAbort(failure)) setError(errorMessage(failure)) })
  }, [project.id])
  useEffect(() => {
    const controller = new AbortController()
    count(controller.signal)
    return () => controller.abort()
  }, [count, settled, classes])

  async function run(action: () => Promise<string[]>, done?: () => void) {
    setError(null)
    try {
      setClasses(await action())
      done?.()
    } catch (failure) {
      setError(errorMessage(failure))
    }
  }

  function add(event: FormEvent) {
    event.preventDefault()
    void run(() => addClasses(project.id, added), () => { setLines(''); toast(`加了 ${added.length} 个类别`) })
  }

  const most = Math.max(1, ...(usage ?? []).map(entry => entry.done_boxes))
  return <>
    <section className="block">
      <h2>类别</h2>
      <p>编号就是模型输出的类别编号，标注文件里存的也是它，所以顺序不能调。可以改名、在后面加，和删掉没用过的最后一个。</p>
      {error && <Banner kind="error">{error}</Banner>}
      {classes.length === 0 ? <p className="muted">还没有类别。</p> : <table className="table classes-table">
        <thead><tr><th>编号</th><th>名字</th><th>标好的框</th><th>没确认、跳过的</th><th /></tr></thead>
        <tbody>{classes.map((name, id) => {
          const used = usage?.find(entry => entry.id === id)
          return <tr key={id}>
            <td className="number">{id}</td>
            <td><span className="class-name"><i style={{ background: classColor(id) }} />
              <NameInput name={name} onRename={next => void run(() => renameClass(project.id, id, next))} /></span></td>
            <td><span className="class-count"><span className="class-track"><span className="class-bar" style={{ width: `${((used?.done_boxes ?? 0) / most) * 100}%`, background: classColor(id) }} /></span>
              <b>{used ? formatCount(used.done_boxes) : '…'}</b></span></td>
            <td className="number">{used ? formatCount(used.other_boxes) : '…'}</td>
            <td>{id === classes.length - 1 && <button type="button" className="icon-button" aria-label={`删除「${name}」`}
              title={used && used.done_boxes + used.other_boxes > 0 ? '还有框在用，不能删' : '删除'} disabled={!used || used.done_boxes + used.other_boxes > 0}
              onClick={() => void run(() => deleteClass(project.id, id))}><Trash2 size={16} /></button>}</td>
          </tr>
        })}</tbody>
      </table>}
    </section>
    <section className="block">
      <h2>加类别</h2>
      <form onSubmit={add}>
        <textarea rows={4} value={lines} aria-label="要加的类别，一行一个" placeholder={'一行一个，接在后面，从 ' + classes.length + ' 开始编号'} spellCheck={false} onChange={event => setLines(event.target.value)} />
        <div className="field-tools">
          <button type="button" className="text-button" onClick={() => file.current?.click()}><FileText size={15} />从标签文件读取</button>
          <input ref={file} type="file" accept=".txt,.names" hidden aria-label="标签文件" onChange={async event => {
            const chosen = event.target.files?.[0]
            event.target.value = ''
            if (!chosen) return
            const have = new Set(classes.map(name => name.toLowerCase()))
            setLines(parseClassLines(await chosen.text()).filter(name => !have.has(name.toLowerCase())).join('\n'))
          }} />
          <button type="submit" className="button button-primary" disabled={added.length === 0}>{added.length > 1 ? `加这 ${added.length} 个` : '加类别'}</button>
        </div>
      </form>
    </section>
  </>
}

/** 点一下就能改的名字：回车或点别处保存，Esc 不改了。 */
function NameInput({ name, onRename }: { name: string; onRename: (name: string) => void }) {
  const [text, setText] = useState<string | null>(null)
  return <input className="name-input" value={text ?? name} maxLength={64} aria-label={`类别「${name}」的名字`} spellCheck={false}
    onChange={event => setText(event.target.value)}
    onBlur={() => { if (text !== null && text.trim() && text.trim() !== name) onRename(text.trim()); setText(null) }}
    onKeyDown={event => {
      if (event.key === 'Enter') event.currentTarget.blur()
      if (event.key === 'Escape') { setText(null); requestAnimationFrame(() => (event.target as HTMLInputElement).blur()) }
    }} />
}
