import { useState, type FormEvent } from 'react'
import { openProject } from '../../entities/api'
import type { Project } from '../../entities/types'
import { errorMessage } from '../../shared/api'
import { Banner, Dialog } from '../../shared/ui'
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

  return <Dialog title="打开已有项目" onClose={onClose} busy={busy}>
    <form onSubmit={submit}>
      <div className="field"><label htmlFor="open-path"><span>服务器上的项目文件夹</span></label>
        <div className="input-row">
          <input id="open-path" value={path} required data-autofocus placeholder={example} spellCheck={false} onChange={event => setPath(event.target.value)} />
          <button type="button" className="button" onClick={() => setPicking(true)}>浏览…</button>
        </div>
        <small>从别的机器拷到服务器上的，或者之前移出列表的项目。里面要有 project.json。</small>
      </div>
      {error && <Banner kind="error">{error}</Banner>}
      <footer>
        <button type="button" className="button" disabled={busy} onClick={onClose}>取消</button>
        <button type="submit" className="button button-primary" disabled={busy || !path.trim()}>打开</button>
      </footer>
    </form>
    {picking && <FolderPicker start={path || null} onPick={setPath} onClose={() => setPicking(false)} />}
  </Dialog>
}
