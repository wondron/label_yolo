import { useId, useRef, useState, type FormEvent } from 'react'
import { createProject } from '../../entities/api'
import { classColor, parseClassLines } from '../../entities/classes'
import type { Project } from '../../entities/types'
import { errorMessage } from '../../shared/api'
import { Dialog, SubmitButton } from '../../shared/dialog'
import { FileText } from '../../shared/icons'
import { Banner } from '../../shared/ui'

export function NewProjectDialog({ dataDir, onCreated, onClose }: {
  /** 不填位置时放在哪儿。 */
  dataDir: string
  onCreated: (project: Project) => void
  onClose: () => void
}) {
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [lines, setLines] = useState('')
  const [path, setPath] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const file = useRef<HTMLInputElement>(null)
  const id = useId()
  const classes = parseClassLines(lines)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      onCreated(await createProject({ name, description, classes, path: path.trim() || null }))
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy(false)
    }
  }

  return <Dialog title="新建项目" onClose={onClose} busy={busy} wide>
    <form onSubmit={submit}>
      <label className="field"><span>名字</span>
        <input value={name} maxLength={60} required autoComplete="off" data-autofocus placeholder="例如：行人检测" onChange={event => setName(event.target.value)} />
      </label>
      <label className="field"><span>说明 <em>可以不填</em></span>
        <input value={description} maxLength={500} autoComplete="off" placeholder="给谁用、怎么算标对" onChange={event => setDescription(event.target.value)} />
      </label>
      <div className="field">
        <label htmlFor={`${id}-classes`}><span>类别 <em>一行一个，第一行的编号是 0</em></span></label>
        <textarea id={`${id}-classes`} rows={5} value={lines} placeholder={'human\nhead'} spellCheck={false} aria-describedby={`${id}-classes-note`} onChange={event => setLines(event.target.value)} />
        <div className="field-tools">
          <button type="button" className="text-button" onClick={() => file.current?.click()}><FileText />从标签文件读取</button>
          <input ref={file} type="file" accept=".txt,.names" hidden aria-label="标签文件" onChange={async event => {
            const chosen = event.target.files?.[0]
            event.target.value = ''
            if (chosen) setLines(parseClassLines(await chosen.text()).join('\n'))
          }} />
          {classes.length > 0 && <ul className="tags" aria-label="读到的类别">
            {classes.slice(0, 12).map((entry, index) => <li key={entry}><i className="swatch" style={{ background: classColor(index) }} />{index} {entry}</li>)}
            {classes.length > 12 && <li>等 {classes.length} 个</li>}
          </ul>}
        </div>
        <p id={`${id}-classes-note`}>顺序就是编号，开始标注以后不能再调。已经有训练好的模型时，要和它的顺序一样。以后还能加，也能改名。</p>
      </div>
      <div className="field">
        <label htmlFor={`${id}-path`}><span>放在服务器的哪个文件夹 <em>可以不填</em></span></label>
        <input id={`${id}-path`} value={path} placeholder={dataDir} autoComplete="off" spellCheck={false} aria-describedby={`${id}-path-note`} onChange={event => setPath(event.target.value)} />
        <p id={`${id}-path-note`}>图片、标注、导出的数据集都存在里面，全是普通文件。不填就放在默认位置。</p>
      </div>
      {error && <Banner kind="error">{error}</Banner>}
      <footer>
        <button type="button" className="button" disabled={busy} onClick={onClose}>取消</button>
        <SubmitButton busy={busy} disabled={!name.trim()}>新建项目</SubmitButton>
      </footer>
    </form>
  </Dialog>
}
