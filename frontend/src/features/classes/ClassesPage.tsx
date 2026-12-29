import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { addClasses, deleteClass, getClassUsage, renameClass } from '../../entities/api'
import { classColor, parseClassLines } from '../../entities/classes'
import type { ClassUsage } from '../../entities/types'
import { errorMessage, isAbort } from '../../shared/api'
import { SubmitButton } from '../../shared/dialog'
import { formatCount } from '../../shared/format'
import { FileText, Pencil, Tags, Trash2 } from '../../shared/icons'
import { isChoosingWord } from '../../shared/keyboard'
import { TipButton } from '../../shared/tip'
import { useToast } from '../../shared/toast'
import { Banner, Empty, Note, Panel } from '../../shared/ui'
import { useProject } from '../workspace/useProject'

export function ClassesPage() {
  const { project, classes, images, setClasses } = useProject()
  const toast = useToast()
  const [usage, setUsage] = useState<ClassUsage[] | null>(null)
  const [lines, setLines] = useState('')
  const [busy, setBusy] = useState(false)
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
    setBusy(true)
    try {
      setClasses(await action())
      done?.()
    } catch (failure) {
      setError(errorMessage(failure))
    }
    setBusy(false)
  }

  function add(event: FormEvent) {
    event.preventDefault()
    void run(() => addClasses(project.id, added), () => { setLines(''); toast(`加了 ${added.length} 个类别`) })
  }

  const most = Math.max(1, ...(usage ?? []).map(entry => entry.done_boxes))
  return <>
    {error && <Banner kind="error" onDismiss={() => setError(null)}>{error}</Banner>}
    <div className="columns">
      <section className="panel" aria-label="类别">
        {classes.length === 0 ? <Empty icon={Tags} title="还没有类别"><p>要识别什么就加什么，比如 human、head。有了类别才能画框。</p></Empty>
          : <div className="table-scroll"><table className="table classes-table">
            <thead><tr><th>编号</th><th>名字</th><th>标好的框</th><th>没确认、跳过的</th><th>操作</th></tr></thead>
            <tbody>{classes.map((name, id) => <ClassRow key={id} id={id} name={name} most={most} last={id === classes.length - 1}
              usage={usage?.find(entry => entry.id === id)}
              onRename={next => void run(() => renameClass(project.id, id, next))}
              onDelete={() => void run(() => deleteClass(project.id, id))} />)}</tbody>
          </table></div>}
      </section>
      <Panel title="加类别">
        <form className="panel-body" onSubmit={add}>
          <textarea rows={6} value={lines} aria-label="要加的类别，一行一个" placeholder={`一行一个，从 ${classes.length} 开始编号`} spellCheck={false} onChange={event => setLines(event.target.value)} />
          <button type="button" className="text-button" onClick={() => file.current?.click()}><FileText />从标签文件读取</button>
          <input ref={file} type="file" accept=".txt,.names" hidden aria-label="标签文件" onChange={async event => {
            const chosen = event.target.files?.[0]
            event.target.value = ''
            if (!chosen) return
            const have = new Set(classes.map(name => name.toLowerCase()))
            setLines(parseClassLines(await chosen.text()).filter(name => !have.has(name.toLowerCase())).join('\n'))
          }} />
          <SubmitButton busy={busy} disabled={added.length === 0}>{added.length > 1 ? `加这 ${added.length} 个` : '加类别'}</SubmitButton>
        </form>
      </Panel>
    </div>
    <Note>编号就是模型输出的类别编号，标注文件里存的也是它，所以顺序不能调。可以改名、在后面加，和删掉没用过的最后一个。</Note>
  </>
}

function ClassRow({ id, name, usage, most, last, onRename, onDelete }: {
  id: number
  name: string
  /** 还没数出来时没有。 */
  usage: ClassUsage | undefined
  /** 框最多的那一类有多少，条的长短按它比。 */
  most: number
  last: boolean
  onRename: (name: string) => void
  onDelete: () => void
}) {
  /** 正在改成什么；没在改是 null。 */
  const [text, setText] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const why = !usage ? '正在数有多少框在用' : usage.done_boxes + usage.other_boxes > 0 ? '还有框在用，不能删' : null
  return <tr>
    <td>{id}</td>
    <td><span className="class-name"><i className="swatch" style={{ background: classColor(id) }} />
      {/* 点一下就能改：回车或点别处保存，Esc 不改了 */}
      <input ref={input} className="name-input" value={text ?? name} maxLength={64} aria-label={`类别「${name}」的名字`} autoComplete="off" spellCheck={false}
        onChange={event => setText(event.target.value)}
        onBlur={() => { if (text !== null && text.trim() && text.trim() !== name) onRename(text.trim()); setText(null) }}
        onKeyDown={event => {
          if (isChoosingWord(event)) return
          if (event.key === 'Enter') event.currentTarget.blur()
          if (event.key === 'Escape') { setText(null); requestAnimationFrame(() => input.current?.blur()) }
        }} /></span></td>
    <td><span className="class-count"><b>{usage ? formatCount(usage.done_boxes) : '…'}</b>
      <span className="class-track"><span style={{ width: `${((usage?.done_boxes ?? 0) / most) * 100}%`, background: classColor(id) }} /></span></span></td>
    <td>{usage ? formatCount(usage.other_boxes) : '…'}</td>
    <td><span className="row-actions">
      <TipButton className="icon-button" label={`给「${name}」改名`} tip="改名" onClick={() => input.current?.select()}><Pencil /></TipButton>
      {last && <TipButton className="icon-button is-danger" label={`删除「${name}」`} tip="删除" why={why} onClick={onDelete}><Trash2 /></TipButton>}
    </span></td>
  </tr>
}
