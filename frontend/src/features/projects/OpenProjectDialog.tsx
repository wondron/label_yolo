import { useId, useState, type FormEvent } from 'react'
import { openProject } from '../../entities/api'
import type { Project } from '../../entities/types'
import { errorMessage } from '../../shared/api'
import { Dialog, SubmitButton } from '../../shared/dialog'
import { Banner } from '../../shared/ui'
import { FolderPicker } from '../images/FolderPicker'

export function OpenProjectDialog({ example, onOpened, onClose }: {
  /** 服务器上的路径长什么样。 */
  example: string
  onOpened: (project: Project) => void
  onClose: () => void
}) {
  const [path, setPath] = useState('')
  const [picking, setPicking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const id = useId()

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      onOpened(await openProject(path))
    } catch (failure) {
      setError(errorMessage(failure))
      setBusy(false)
    }
  }

  return <Dialog title="打开已有项目" onClose={onClose} busy={busy} dirty={path !== ''}>
    <form onSubmit={submit}>
      <div className="field"><label htmlFor={id}><span>服务器上的项目文件夹</span></label>
        <div className="input-row">
          <input id={id} value={path} required data-autofocus placeholder={example} autoComplete="off" spellCheck={false} aria-describedby={`${id}-note`} onChange={event => setPath(event.target.value)} />
          <button type="button" className="button" onClick={() => setPicking(true)}>浏览…</button>
        </div>
        <p id={`${id}-note`}>从别的机器拷到服务器上的，或者之前移出列表的项目。里面要有 project.json。</p>
      </div>
      {error && <Banner kind="error">{error}</Banner>}
      <footer>
        <button type="button" className="button" disabled={busy} onClick={onClose}>取消</button>
        <SubmitButton busy={busy} disabled={!path.trim()}>打开</SubmitButton>
      </footer>
    </form>
    {picking && <FolderPicker start={path || null} onPick={setPath} onClose={() => setPicking(false)} />}
  </Dialog>
}
