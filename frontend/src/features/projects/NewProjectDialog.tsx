import { useRef, useState, type FormEvent } from 'react'
import { FileText } from 'lucide-react'
import { createProject } from '../../entities/api'
import { classColor, parseClassLines } from '../../entities/classes'
import type { Project } from '../../entities/types'
import { errorMessage } from '../../shared/api'
import { Banner, Dialog } from '../../shared/ui'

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
        <input value={name} maxLength={60} required data-autofocus placeholder="例如：行人检测" onChange={event => setName(event.target.value)} />
      </label>
      <label className="field"><span>说明 <em>可以不填</em></span>
        <input value={description} maxLength={500} placeholder="给谁用、怎么算标对" onChange={event => setDescription(event.target.value)} />
      </label>
      <div className="field">
        <label htmlFor="new-classes"><span>类别 <em>一行一个，第一行的编号是 0</em></span></label>
        <textarea id="new-classes" rows={5} value={lines} placeholder={'human\nhead'} spellCheck={false} onChange={event => setLines(event.target.value)} />
        <div className="field-tools">
          <button type="button" className="text-button" onClick={() => file.current?.click()}><FileText size={15} />从标签文件读取</button>
          <input ref={file} type="file" accept=".txt,.names" hidden aria-label="标签文件" onChange={async event => {
            const chosen = event.target.files?.[0]
            event.target.value = ''
            if (chosen) setLines(parseClassLines(await chosen.text()).join('\n'))
          }} />
          {classes.length > 0 && <span className="class-preview">{classes.slice(0, 12).map((entry, id) =>
            <span key={entry}><i style={{ background: classColor(id) }} />{id} {entry}</span>)}{classes.length > 12 && `等 ${classes.length} 个`}</span>}
        </div>
        <small>顺序就是编号，开始标注以后不能再调。已经有训练好的模型时，要和它的顺序一样。以后还能加，也能改名。</small>
      </div>
      <label className="field"><span>放在服务器的哪个文件夹 <em>可以不填</em></span>
        <input value={path} placeholder={dataDir} spellCheck={false} onChange={event => setPath(event.target.value)} />
        <small>图片、标注、导出的数据集都存在里面，全是普通文件。不填就放在默认位置。</small>
      </label>
      {error && <Banner kind="error">{error}</Banner>}
      <footer>
        <button type="button" className="button" disabled={busy} onClick={onClose}>取消</button>
        <button type="submit" className="button button-primary" disabled={busy || !name.trim()}>{busy ? '正在新建…' : '新建项目'}</button>
      </footer>
    </form>
  </Dialog>
}
